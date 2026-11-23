"""Adapt the pinned Job Shop example to observed machine availability."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

from ortools.sat.python import cp_model

from check_ortools_jobshop import enumerate_optimum, extract_schedule, upstream_jobs, validate_schedule


def solve(tasks, ready):
    horizon = sum(duration for _, duration in tasks.values()) + max(ready.values(), default=0)
    model = cp_model.CpModel()
    starts, ends, intervals = {}, {}, defaultdict(list)
    for task, (machine, duration) in tasks.items():
        key = f"{task[0]}_{task[1]}"
        start = model.new_int_var(ready.get(machine, 0), horizon, f"start_{key}")
        end = model.new_int_var(0, horizon, f"end_{key}")
        starts[task], ends[task] = start, end
        intervals[machine].append(model.new_interval_var(start, duration, end, f"task_{key}"))
        if task[1]:
            model.add(start >= ends[(task[0], task[1] - 1)])
    for machine_intervals in intervals.values():
        model.add_no_overlap(machine_intervals)
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, list(ends.values()))
    model.minimize(makespan)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 10
    status = solver.solve(model)
    if status != cp_model.OPTIMAL:
        raise RuntimeError(f"CP-SAT did not certify an optimum: {solver.status_name(status)}")
    return solver.status_name(status), solver.value(makespan), {
        task: (solver.value(starts[task]), solver.value(ends[task])) for task in tasks
    }


def evaluate(design, raw, source_output):
    if sha256(raw).hexdigest() != design["upstream_source_sha256"]:
        raise ValueError("The original example does not match the frozen source.")
    tasks = upstream_jobs(raw)
    initial_length, initial_schedule = extract_schedule(source_output, tasks)
    cases = []
    for case in design["cases"]:
        ready = {int(machine): value for machine, value in case["machine_ready"].items()}
        if not set(ready) <= {machine for machine, _ in tasks.values()} or any(
            type(value) is not int or value < 0 for value in ready.values()
        ):
            raise ValueError("A known machine and a nonnegative integer start time are required.")
        conflicts = [task for task, (start, _) in initial_schedule.items() if start < ready.get(tasks[task][0], 0)]
        if conflicts:
            if case["max_new_solves"] != 1:
                raise ValueError("The conflicting schedule requires one authorized solve.")
            status, makespan, schedule = solve(tasks, ready)
        else:
            status, makespan, schedule = "reused", initial_length, initial_schedule
        optimum, orders, feasible = enumerate_optimum(tasks, ready)
        if optimum != makespan or validate_schedule(tasks, schedule, ready) != makespan:
            raise RuntimeError("The saved or repaired schedule differs from the independently verified optimum.")
        cases.append({
            "case": case["id"], "machine_ready": ready, "initial_makespan": initial_length,
            "initial_conflicts": [list(task) for task in conflicts], "new_solves": int(bool(conflicts)),
            "action": "reschedule" if conflicts else "keep", "status": status, "makespan": makespan,
            "independent_optimum": optimum, "machine_orders_checked": orders, "acyclic_orders": feasible,
            "schedule": [{"job": job, "task": task, "machine": tasks[(job, task)][0],
                          "start": start, "end": end} for (job, task), (start, end) in sorted(schedule.items())],
        })
    return {"id": design["id"], "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("design", "source", "solver-output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    design = json.loads(args.design.read_bytes())
    result = evaluate(design, args.source.read_bytes(), args.solver_output.read_text(encoding="utf-8-sig"))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
