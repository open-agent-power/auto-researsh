"""Check the pinned upstream Job Shop example output and independently verify the optimum."""

import argparse
import ast
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
from itertools import pairwise, permutations, product
import json
from pathlib import Path
import re


def upstream_jobs(source):
    tree = ast.parse(source)
    assignment = next(node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "jobs_data" for target in node.targets))
    jobs = ast.literal_eval(assignment.value)
    return {(job_id, task_id): tuple(task) for job_id, job in enumerate(jobs)
            for task_id, task in enumerate(job)}


def extract_schedule(output, tasks):
    actual = {}
    objective = re.search(r"^Optimal Schedule Length:[ \t]+(\d+(?:\.0+)?)[ \t]*$", output, re.M)
    if not objective:
        raise ValueError("The upstream output did not contain a solved schedule.")
    blocks = re.findall(r"^Machine\s+(\d+):([^\r\n]+)\r?\n([^\r\n]+)", output, re.M)
    for machine, labels, line in blocks:
        jobs = re.findall(r"job_(\d+)_task_(\d+)", labels)
        times = re.findall(r"\[(\d+),(\d+)\]", line)
        for label, interval in zip(jobs, times, strict=True):
            task = tuple(map(int, label))
            start, end = map(int, interval)
            if task in actual or tasks[task][0] != int(machine):
                raise ValueError(f"Invalid task assignment: {task}")
            actual[task] = (start, end)
    reported = int(float(objective[1]))
    if reported != validate_schedule(tasks, actual):
        raise ValueError("The reported makespan does not match the saved intervals.")
    return reported, actual


def validate_schedule(tasks, schedule, machine_ready=None):
    machine_ready = machine_ready or {}
    if set(tasks) != set(schedule):
        raise ValueError("The output did not schedule every task once.")
    by_machine = defaultdict(list)
    for task, (start, end) in schedule.items():
        machine, duration = tasks[task]
        if end - start != duration or start < machine_ready.get(machine, 0):
            raise ValueError(f"Task violates duration or machine availability: {task}")
        job, index = task
        if index > 0 and start < schedule[(job, index - 1)][1]:
            raise ValueError(f"Task starts before its own predecessor ends: {task}")
        by_machine[machine].append((start, end))
    for machine, intervals in by_machine.items():
        if any(start < prior_end for (_, prior_end), (start, _) in pairwise(sorted(intervals))):
            raise ValueError(f"Overlapping tasks on machine {machine}.")
    return max(end for _, end in schedule.values())


def enumerate_optimum(tasks, machine_ready=None):
    machine_ready = machine_ready or {}
    machines = defaultdict(list)
    for task, (machine, _) in tasks.items():
        machines[machine].append(task)
    tried, feasible, best = 0, 0, None
    for orders in product(*(permutations(group) for group in machines.values())):
        tried += 1
        parents = {task: ([(task[0], task[1] - 1)] if task[1] else []) for task in tasks}
        for order in orders:
            for first, second in pairwise(order):
                parents[second].append(first)
        try:
            indices = tuple(TopologicalSorter(parents).static_order())
        except CycleError:
            continue
        end = {}
        for task in indices:
            machine, duration = tasks[task]
            start = max([machine_ready.get(machine, 0), *(end[key] for key in parents[task])])
            end[task] = start + duration
        length = max(end.values())
        feasible += 1
        best = length if best is None else min(best, length)
    return best, tried, feasible


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "upstream", "solver-output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    raw = args.source.read_bytes()
    upstream = json.loads(args.upstream.read_bytes())
    if sha256(raw).hexdigest() != upstream["sha256"]:
        raise ValueError("Source differs from the pinned upstream blob.")
    tasks = upstream_jobs(raw)
    makespan, schedule = extract_schedule(args.solver_output.read_text(encoding="utf-8-sig"), tasks)
    optimum, orders, feasible = enumerate_optimum(tasks)
    if makespan != optimum or makespan != upstream["reference_makespan"]:
        raise ValueError("Reference, actual and independently verified makespan disagree.")
    print(json.dumps({"reference_makespan": upstream["reference_makespan"], "actual_makespan": makespan,
                      "independent_optimum": optimum, "machine_orders_checked": orders, "acyclic_orders": feasible,
                      "schedule": [{"job": job, "task": task, "machine": tasks[(job, task)][0],
                                    "start": start, "end": end} for (job, task), (start, end) in sorted(schedule.items())]},
                     indent=2))


if __name__ == "__main__":
    main()
