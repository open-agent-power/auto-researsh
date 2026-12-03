"""Apply one machine-availability observation to a registered Job Shop schedule."""

from collections import defaultdict
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise
from pathlib import Path
import re

from .contracts import ResearchError, fingerprint
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file

TOOL_ID = "scheduling.jobshop-availability"
FOLLOWUP_TOOL_ID = "scheduling.jobshop-observed-availability"
ADAPTER_VERSION = "1"
EVALUATION_REF = "jobshop-machine-availability-v1"
FOLLOWUP_EVALUATION_REF = "jobshop-observed-availability-v1"
OBSERVATION_SELECTION = "jobshop-machine-observation"
SOLVER_VERSION = "9.14.6206"
MAX_OPERATIONS = 100
MAX_SOURCE_BYTES = 64000


def code_identity():
    return sha256(Path(__file__).read_bytes()).hexdigest()


def _require(condition, message, code="INVALID_SOURCE"):
    if not condition:
        raise ResearchError(code, message)


def _integer(value, minimum=0, maximum=1_000_000):
    return type(value) is int and minimum <= value <= maximum


def _inputs(document):
    fields = {"schema_version", "instance", "origin", "jobs", "initial_starts", "machine_ready"}
    _require(type(document) is dict and set(document) == fields
             and document["schema_version"] == "jobshop-availability-input-v1", "Expected a Job Shop availability input.")
    instance, origin = document["instance"], document["origin"]
    _require(type(instance) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", instance) is not None
             and type(origin) is dict and set(origin) == {"url", "archive_sha256"}
             and type(origin["url"]) is str and origin["url"].startswith("https://") and len(origin["url"]) <= 1000
             and type(origin["archive_sha256"]) is str and re.fullmatch(r"[a-f0-9]{64}", origin["archive_sha256"]),
             "Expected an instance and upstream archive identity.")
    jobs, supplied_starts = document["jobs"], document["initial_starts"]
    _require(type(jobs) is list and type(supplied_starts) is list and 0 < len(jobs) == len(supplied_starts) <= MAX_OPERATIONS,
             "Expected matching job routes and saved starts.")
    tasks, starts = {}, {}
    for job, (route, initial) in enumerate(zip(jobs, supplied_starts, strict=True)):
        _require(type(route) is list and type(initial) is list and 0 < len(route) == len(initial) <= MAX_OPERATIONS,
                 "Expected one start for each operation in its original order.")
        for step, (operation, start) in enumerate(zip(route, initial, strict=True)):
            _require(type(operation) is list and len(operation) == 2 and _integer(operation[0], maximum=99)
                     and _integer(operation[1], minimum=1) and _integer(start),
                     "Operations require integer machine, duration and start values.")
            tasks[job, step] = tuple(operation)
            starts[job, step] = start
    _require(len(tasks) <= MAX_OPERATIONS, "Source exceeds the supported Job Shop workload.")
    supplied_ready = document["machine_ready"]
    machines = {machine for machine, _ in tasks.values()}
    _require(type(supplied_ready) is dict and set(supplied_ready) <= {str(key) for key in machines}
             and all(_integer(ready) for ready in supplied_ready.values()),
             "Availability must be a nonnegative time for a known machine.")
    ready = {int(machine): time for machine, time in supplied_ready.items()}
    _check_schedule(tasks, starts, {})
    return tasks, starts, ready


def _check_schedule(tasks, starts, ready):
    by_machine, ends = defaultdict(list), {}
    for task, (machine, duration) in tasks.items():
        start = starts[task]
        _require(start >= ready.get(machine, 0), "An operation starts before its machine is available.", "INVALID_SCHEDULE")
        job, step = task
        _require(not step or start >= ends[job, step - 1], "An operation starts before its predecessor ends.", "INVALID_SCHEDULE")
        ends[task] = start + duration
        by_machine[machine].append((start, ends[task]))
    for intervals in by_machine.values():
        _require(all(start >= prior_end for (_, prior_end), (start, _) in pairwise(sorted(intervals))),
                 "Operations overlap on one machine.", "INVALID_SCHEDULE")
    return max(ends.values())


def _scope(document, tasks):
    return {"domain": "scheduling", "contract": EVALUATION_REF, "instance": document["instance"],
            "operations": len(tasks), "solver_version": SOLVER_VERSION}


def capture_source(path):
    document = parse_json(_read_file(Path(path).absolute(), MAX_SOURCE_BYTES), maximum=MAX_SOURCE_BYTES,
                          code="INVALID_SOURCE")
    tasks, _, _ = _inputs(document)
    body = {"input": document, "scope": _scope(document, tasks)}
    return {**body, "snapshot_sha256": fingerprint(body)}


def load_source(raw):
    packet = parse_json(raw, maximum=MAX_SOURCE_BYTES * 2, code="INVALID_SOURCE")
    _require(type(packet) is dict and set(packet) == {"input", "scope", "snapshot_sha256"},
             "Expected the captured Job Shop source.")
    tasks, _, _ = _inputs(packet["input"])
    _require(packet["scope"] == _scope(packet["input"], tasks) and packet["snapshot_sha256"] ==
             fingerprint({"input": packet["input"], "scope": packet["scope"]}), "Job Shop source identity changed.", "EVIDENCE_CHANGED")
    return packet


def _solve(tasks, ready):
    try:
        installed = version("ortools")
        from ortools.sat.python import cp_model
    except (ImportError, PackageNotFoundError):
        raise ResearchError("JOBSHOP_SOLVER_UNAVAILABLE", f"Use an isolated environment with OR-Tools {SOLVER_VERSION}.") from None
    _require(installed == SOLVER_VERSION, f"OR-Tools {SOLVER_VERSION} is required.", "JOBSHOP_SOLVER_UNAVAILABLE")
    horizon = sum(duration for _, duration in tasks.values()) + max(ready.values(), default=0)
    model = cp_model.CpModel()
    starts, ends, machines = {}, {}, defaultdict(list)
    for task, (machine, duration) in tasks.items():
        job, step = task
        start = model.new_int_var(ready.get(machine, 0), horizon, f"start_{job}_{step}")
        end = model.new_int_var(0, horizon, f"end_{job}_{step}")
        starts[task], ends[task] = start, end
        machines[machine].append(model.new_interval_var(start, duration, end, f"operation_{job}_{step}"))
        if step:
            model.add(start >= ends[job, step - 1])
    for intervals in machines.values():
        model.add_no_overlap(intervals)
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, list(ends.values()))
    model.minimize(makespan)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 10
    status = solver.solve(model)
    _require(status == cp_model.OPTIMAL, f"CP-SAT did not certify an optimum: {solver.status_name(status)}.",
             "JOBSHOP_OPTIMUM_UNCERTIFIED")
    return {task: solver.value(start) for task, start in starts.items()}, solver.value(makespan)


def _evaluate(payload, tasks, initial, ready, *, previous_ready=None, binding=None):
    initial_length = _check_schedule(tasks, initial, {})
    conflicts = [{"job": job, "operation": step, "machine": machine, "start": initial[job, step], "available_at": ready[machine]}
                 for (job, step), (machine, _) in tasks.items() if initial[job, step] < ready.get(machine, 0)]
    relaxed = sorted(machine for machine, time in (previous_ready or {}).items() if ready.get(machine, 0) < time)
    needs_solve = bool(conflicts or relaxed)
    schedule, makespan = _solve(tasks, ready) if needs_solve else (initial, initial_length)
    _require(_check_schedule(tasks, schedule, ready) == makespan, "Solver output did not match its reported makespan.",
             "INVALID_SCHEDULE")
    method_id = FOLLOWUP_TOOL_ID if binding else TOOL_ID
    outcome = "reschedule" if needs_solve else "keep"
    values = {"initial_makespan": initial_length, "makespan": makespan, "solver_calls": int(needs_solve)}
    rows = [{"job": job, "operation": step, "machine": machine, "start": schedule[job, step],
             "end": schedule[job, step] + duration} for (job, step), (machine, duration) in tasks.items()]
    evidence = {"source_snapshot_sha256": payload["snapshot_sha256"], "origin": payload["input"]["origin"]}
    availability = {str(machine): time for machine, time in sorted(ready.items())}
    if binding:
        evidence.update(binding)
    feedback = {**values, "conflicts": conflicts, "machines": sorted({machine for machine, _ in tasks.values()}),
                "relaxed_machines": relaxed}
    return {"tool_id": method_id, "adapter_version": ADAPTER_VERSION, "status": "completed",
            "observations": [{"producer": method_id, "kind": "machine_availability", "outcome": outcome,
                              "values": feedback, "evidence_refs": [evidence]}],
            "metrics": [{"name": name, "value": value, "unit": "calls" if name == "solver_calls" else "time units"}
                        for name, value in values.items()],
            "evidence_refs": [evidence], "result": {"schema_version": "jobshop-result-v1", "action": outcome, **values,
                          "availability": availability, "conflicts": conflicts, "relaxed_machines": relaxed,
                          "solver_status": "OPTIMAL" if needs_solve else None, "schedule": rows},
            "failure": None, "new_fits": 0, "scientific_validation": False}


def execute(payload, dimension=None):
    _require(dimension is None, "Job Shop has no dimension override.", "INVALID_REQUEST")
    return _evaluate(payload, *_inputs(payload["input"]))


def _observation(observations, predecessor):
    selections = [item for item in observations if item.get("kind") == "source_observed"
                  and item.get("selection_id") == OBSERVATION_SELECTION]
    if len(selections) != 1 or type(selections[0].get("exact_text")) is not str:
        return None
    try:
        contents = parse_json(selections[0]["exact_text"].encode("utf-8"), maximum=4096, code="INVALID_OBSERVATION")
    except (ResearchError, UnicodeError):
        return None
    return _observation_updates(contents, predecessor)


def _observation_updates(contents, predecessor):
    fields = {"schema_version", "schedule_action_id", "schedule_result_sha256", "machine_available_at"}
    if (set(contents) != fields or contents["schema_version"] != "jobshop-machine-observation-v1"
            or contents["schedule_action_id"] != predecessor["id"]
            or contents["schedule_result_sha256"] != predecessor["result_sha256"]):
        return None
    machines = next((item.get("values", {}).get("machines", []) for item in predecessor["observations"]
                     if item.get("kind") == "machine_availability"), [])
    updates = contents["machine_available_at"]
    if (type(updates) is not dict or not updates or not set(updates) <= {str(machine) for machine in machines}
            or not all(_integer(value) for value in updates.values())):
        return None
    return {int(machine): time for machine, time in updates.items()}


def latest_binding(project):
    predecessor = next((action for action in reversed(project["actions"]) if action["status"] == "completed"
                        and action["command"] in (TOOL_ID, FOLLOWUP_TOOL_ID)), None)
    if predecessor is None:
        return {}
    for action in reversed(project["evidence_actions"]):
        task = action.get("method_instance", {}).get("task_ref", {})
        if (action["status"] == "completed" and task.get("based_on_action_id") == predecessor["id"]
                and _observation(action["observations"], predecessor) is not None):
            return {"based_on_action_id": predecessor["id"], "based_on_result_sha256": predecessor["result_sha256"],
                    "availability_action_id": action["id"], "availability_result_sha256": action["result_sha256"]}
    return {}


def execute_followup(payload, predecessor, original, observation, binding):
    updates = _observation(observation["observations"], predecessor)
    _require(updates is not None, "The captured availability observation does not bind this schedule.", "EVIDENCE_CHANGED")
    tasks, _, _ = _inputs(payload["input"])
    saved = original["result"]
    initial = {}
    for row in saved["schedule"]:
        task = (row["job"], row["operation"])
        _require(task in tasks and task not in initial and tasks[task] == (row["machine"], row["end"] - row["start"]),
                 "A saved schedule operation differs from its registered route.", "EVIDENCE_CHANGED")
        initial[task] = row["start"]
    _require(initial.keys() == tasks.keys(), "The saved schedule is incomplete.", "EVIDENCE_CHANGED")
    previous_ready = {int(machine): time for machine, time in saved["availability"].items()}
    _require(_check_schedule(tasks, initial, previous_ready) == saved["makespan"],
             "The saved schedule does not support its reported makespan.", "EVIDENCE_CHANGED")
    return _evaluate(payload, tasks, initial, {**previous_ready, **updates}, previous_ready=previous_ready, binding=binding)


def next_decision(tool_result):
    reason = "如有新的设备可用时刻，先核对已保存的原排程约束再决定是否重排。"
    return {"project_status": "waiting", "next_action": {"method_id": "research.source-selection",
            "kind": "evidence_task", "required_evidence": [reason], "execution_status": "not_executed"},
            "reason": reason, "scientific_validation": False}


class Followup:
    TOOL_ID = FOLLOWUP_TOOL_ID
    ADAPTER_VERSION = ADAPTER_VERSION
    code_identity = staticmethod(code_identity)
    next_decision = staticmethod(next_decision)
