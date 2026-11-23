"""Attach independently verified Job Shop decisions to one resumable project."""

import argparse
from base64 import b64encode
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from check_ortools_jobshop import enumerate_optimum, extract_schedule, upstream_jobs, validate_schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController

RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/jobshop-evidence-review.json"
QUESTION = "机器可用时刻变化后，原排程还能继续使用吗？"


def encode(value):
    return b64encode(value).decode("ascii")


def check_cases(design, payload, tasks, initial, initial_length):
    if payload["id"] != design["id"]:
        raise ValueError("The solver receipt belongs to another design.")
    for case, result in zip(design["cases"], payload["cases"], strict=True):
        ready = {int(machine): time for machine, time in case["machine_ready"].items()}
        conflicts = [list(task) for task, (start, _) in initial.items() if start < ready.get(tasks[task][0], 0)]
        schedule = {}
        for entry in result["schedule"]:
            task = (entry["job"], entry["task"])
            if task in schedule or entry["machine"] != tasks[task][0]:
                raise ValueError("The receipt repeats or reassigns an operation.")
            schedule[task] = (entry["start"], entry["end"])
        optimum, tried, feasible = enumerate_optimum(tasks, ready)
        if (result["case"] != case["id"] or result["machine_ready"] != case["machine_ready"]
                or result["initial_makespan"] != initial_length or result["initial_conflicts"] != conflicts
                or result["action"] != ("reschedule" if conflicts else "keep")
                or result["status"] != ("OPTIMAL" if conflicts else "reused")
                or result["new_solves"] != int(bool(conflicts)) or result["new_solves"] > case["max_new_solves"]
                or (not conflicts and schedule != initial)
                or result["makespan"] != validate_schedule(tasks, schedule, ready)
                or (result["independent_optimum"], result["machine_orders_checked"], result["acyclic_orders"])
                != (optimum, tried, feasible) or result["makespan"] != optimum):
            raise ValueError(f'The saved schedule or feedback differs from the frozen case {case["id"]}.')


def evidence(source_output, design_raw, result_raw, url):
    def source(identifier, filename, raw, location, note):
        return {"id": identifier, "file_name": filename, "bytes_base64": encode(raw), "url": location,
                "media_type": "text/plain", "license_note": note}

    sources = [
        source("jobshop-upstream", "official-run.txt", source_output, url, "Output of the pinned Apache-2.0 OR-Tools example."),
        source("jobshop-design", "availability-design.json", design_raw, "local:jobshop-availability-design",
               "Frozen local scenario definitions. Machine delay is a constructed scenario."),
        source("jobshop-result", "availability-results.json", result_raw, "local:jobshop-availability-results",
               "Local CP-SAT run and checked schedule, with the unchanged control."),
    ]
    claims = (
        ("upstream-plan", "jobshop-upstream", source_output, "Optimal Schedule Length", "原版运行给出总工期 11。"),
        ("machine-constraint", "jobshop-design", design_raw, "machine-1-starts-at-2", "变化情境规定机器 1 在时刻 2 才可用。"),
        ("keep-observation", "jobshop-result", result_raw, '"case": "no-change"', "原条件仍满足约束，沿用原排程，新求解为零。"),
        ("changed-observation", "jobshop-result", result_raw, '"case": "machine-1-starts-at-2"',
         "原排程违反可用时刻，一次 CP-SAT 求解取得工期 12。"),
    )
    selections = []
    for selection_id, identifier, raw, anchor, claim in claims:
        lines = raw.decode("utf-8-sig").splitlines()
        location = next(i for i, line in enumerate(lines, 1) if anchor in line)
        extent = min(location + (14 if identifier == "jobshop-result" else 0), len(lines))
        selections.append({"id": selection_id, "source_id": identifier, "claim": claim,
                           "locator": {"kind": "text_lines", "value": f"{location}-{extent}"}})
    return sources, selections


def request(root, project, suffix, **fields):
    path = root / f"jobshop-{suffix}.json"
    immutable = {"request_id": "jobshop-" + suffix, "project_id": project.status()["id"], **fields}
    if path.exists():
        body = json.loads(path.read_bytes())
        if {key: value for key, value in body.items() if key != "expected_state_version"} != immutable:
            raise ValueError(f"The saved {suffix} request has different evidence or scope.")
        return body
    body = {**immutable, "expected_state_version": project.status()["state_version"]}
    with path.open("x", encoding="utf-8") as output:
        json.dump(body, output, ensure_ascii=False, indent=2)
    return body


def register(run, design_path, root):
    source = (run / "minimal_jobshop_sat.py").read_bytes()
    upstream = json.loads((run / "upstream.json").read_bytes())
    design_raw = design_path.read_bytes()
    design = json.loads(design_raw)
    if sha256(source).hexdigest() != upstream["sha256"] or upstream["sha256"] != design["upstream_source_sha256"]:
        raise ValueError("The source is different from the upstream and design pins.")
    tasks = upstream_jobs(source)
    original = (run / "official-run.txt").read_bytes()
    result_raw = (run / "availability-0.json").read_bytes()
    initial_length, initial = extract_schedule(original.decode("utf-8-sig").replace("\r\n", "\n"), tasks)
    if initial_length != upstream["reference_makespan"] or initial_length != enumerate_optimum(tasks)[0]:
        raise ValueError("The original makespan disagrees with the verified reference.")
    check_cases(design, json.loads(result_raw), tasks, initial, initial_length)
    sources, selections = evidence(original, design_raw, result_raw, upstream["official"])
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(["job", "operation", "machine", "duration", "initial_start", "initial_end"])
    for (job, operation), (machine, duration) in sorted(tasks.items()):
        writer.writerow([job, operation, f"Machine {machine}", duration, *initial[job, operation]])
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "jobshop-operations.csv",
            "dataset_label": "OR-Tools Job Shop official example",
            "source_url": upstream["official"], "license_note": "Derived from the Apache-2.0 OR-Tools sample.",
            "sample_unit": "One operation from the original jobs_data and initial schedule.",
            "group_columns": ["machine"], "key_columns": ["job", "operation"],
            "numeric_columns": ["duration", "initial_start", "initial_end"],
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": upstream["sha256"],
                           "description": "Pinned OR-Tools example operations combined with its checked CP-SAT run."}}
    manager = LocalWorkbench(root)
    created = manager.create({"request_id": "jobshop-intake", "goal": QUESTION, "max_tool_calls": 2,
                              "budget_ref": "local:jobshop-evidence-review",
                              "input": {"file_name": spec["file"], "csv_base64": encode(table.getvalue().encode()),
                                        "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    plan = request(root, project, "plan", plan={
        "question": QUESTION, "basis": "固定上游原版工序和初始工期。检查机器最早可用时刻。",
        "steps": "先核原表。若原计划违反新的可用时刻，绑定重排结果并验算，否则保留原计划。",
        "expected_feedback": "保留原方案与真实冲突，给出各情境的求解次数、排程和总工期。",
    }, reason="沿用原版 Job Shop 输出与事前封存的两个资源条件。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    if not project.status()["actions"]:
        controller.advance(request_id="jobshop-input-audit", expected_state_version=project.status()["state_version"])
    task = project.evidence_task()
    upload = request(root, project, "sources", task_ref=task["task_ref"],
                     contributor={"role": "operator_assistant", "label": "Verified Job Shop evidence"},
                     sources=sources, selections=selections, remaining_questions=[])
    manager.register_evidence(upload)
    read = request(root, project, "review-v2", recipe=json.loads(RECIPE.read_bytes()))
    if manager.advance_recipe(read)["status"] != "completed":
        raise RuntimeError("The registered evidence was not read.")
    state = project.status()
    report = request(root, project, "report")
    if manager.export(report)["status"] != "exported":
        raise RuntimeError("The evidence report was not exported.")
    for method, body in ((manager.save_plan, plan), (manager.register_evidence, upload),
                         (manager.advance_recipe, read), (manager.export, report)):
        if not method(body)["replayed"]:
            raise RuntimeError(f"Original request did not replay: {body['request_id']}")
    if project.status() != state or len(state["evidence_actions"]) != 1 or len(state["actions"]) != 1:
        raise RuntimeError("Replay changed the project ledger.")
    return {"project_id": created["project_id"], "snapshot_ref": state["snapshot_ref"],
            "report": str(manager.binding()[1]), "input_operations": len(tasks),
            "evidence_actions": len(state["evidence_actions"]), "replayed_requests": 4}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "design", "root"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.run, args.design, args.root), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
