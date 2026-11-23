"""Compare an evidence-triggered CP-SAT solve with always re-solving on OR-Library."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from check_ortools_jobshop import validate_schedule
from run_ortools_jobshop_availability import solve


def instance(archive, spec):
    name = spec["id"]
    marker = re.search(rf"^[ \t]*instance {re.escape(name)}[ \t]*$", archive, re.M)
    if marker is None:
        raise ValueError(f"OR-Library is missing {name}.")
    lines = archive[marker.end():].splitlines()
    offset = next(i for i, line in enumerate(lines) if re.fullmatch(r"\s*\d+\s+\d+\s*", line))
    jobs, machines = map(int, lines[offset].split())
    if (jobs, machines) != (spec["jobs"], spec["machines"]):
        raise ValueError(f"Benchmark dimensions changed: {name}.")
    tasks = {}
    for job, line in enumerate(lines[offset+1:offset+1+jobs]):
        values = list(map(int, line.split()))
        operations = list(zip(values[::2], values[1::2], strict=True))
        if len(operations) != machines or {machine for machine, _ in operations} != set(range(machines)):
            raise ValueError(f"Unexpected machine coverage: {name}, job {job}.")
        for step, (machine, duration) in enumerate(operations):
            if duration <= 0:
                raise ValueError(f"Nonpositive job duration: {name}, job {job}.")
            tasks[job, step] = (machine, duration)
    if len(tasks) != jobs * machines:
        raise ValueError(f"Benchmark is truncated: {name}.")
    return tasks


def checked_result(tasks, schedule, ready, makespan, status, new_solves):
    if validate_schedule(tasks, schedule, ready) != makespan:
        raise ValueError("Schedule intervals do not support the claimed makespan.")
    return {"status": status, "makespan": makespan, "new_solves": new_solves,
            "schedule": [{"job": job, "step": step, "machine": tasks[(job, step)][0],
                          "start": start, "end": end} for (job, step), (start, end) in sorted(schedule.items())]}


def compare(spec, tasks):
    status, initial_length, initial = solve(tasks, {})
    if initial_length != spec["reference_optimum"]:
        raise ValueError(f'{spec["id"]} did not reproduce its catalog optimum.')
    initial_result = checked_result(tasks, initial, {}, initial_length, status, 1)
    loads = Counter()
    for machine, duration in tasks.values():
        loads[machine] += duration
    bottleneck = min(loads, key=lambda machine: (-loads[machine], machine))
    outage = {bottleneck: spec["reference_optimum"] - loads[bottleneck] + 1}
    cases = []
    for name, ready in (("unchanged", {}), ("bottleneck-delayed", outage)):
        conflicts = [[job, step] for (job, step), (start, _) in sorted(initial.items())
                     if start < ready.get(tasks[job, step][0], 0)]
        fixed_status, fixed_length, fixed_schedule = solve(tasks, ready)
        fixed = checked_result(tasks, fixed_schedule, ready, fixed_length, fixed_status, 1)
        if conflicts:
            status, actual, adopted = solve(tasks, ready)
            adaptive = checked_result(tasks, adopted, ready, actual, status, 1)
        else:
            adaptive = checked_result(tasks, initial, ready, initial_length, "reused_optimal", 0)
        bound = max(ready.get(machine, 0) + load for machine, load in loads.items())
        if fixed["makespan"] != adaptive["makespan"] or adaptive["makespan"] < bound:
            raise ValueError("Policies differ in quality or violate the independent machine bound.")
        cases.append({"scenario": name, "machine_ready": ready, "initial_conflicts": conflicts,
                      "machine_load_lower_bound": bound, "on_conflict": adaptive, "always_solve": fixed})
    return {"instance": spec["id"], "operations": len(tasks), "reference": spec["reference_optimum"],
            "initial": initial_result, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--design", type=Path, required=True)
    args = parser.parse_args()
    design = json.loads(args.design.read_bytes())
    raw = args.archive.read_bytes()
    if sha256(raw).hexdigest() != design["source_archive_sha256"]:
        raise ValueError("OR-Library archive differs from the frozen inputs.")
    archive = raw.decode("utf-8-sig")
    benchmarks = [compare(spec, instance(archive, spec)) for spec in design["instances"]]
    print(json.dumps({"id": design["id"], "benchmarks": benchmarks}, indent=2))


if __name__ == "__main__":
    main()
