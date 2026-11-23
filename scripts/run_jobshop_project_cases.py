"""Exercise the registered Job Shop adapter on saved OR-Library benchmark cases."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

from check_ortools_jobshop import validate_schedule
from run_ortools_jobshop_orlib import instance

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import jobshop_adapter
from autoresearch.contracts import canonical
from autoresearch.project_controller import ProjectController
from autoresearch.project_report import export_report
from autoresearch.research_project import ResearchProject

RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/jobshop-availability.json"


def save_once(path, value):
    raw = canonical(value).encode("utf-8")
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"Reopen requires the original input for {path.name}.")
    else:
        with path.open("xb") as out:
            out.write(raw)


def input_for(spec, tasks, design, benchmark, case):
    jobs = [[list(tasks[job, step]) for step in range(spec["machines"])] for job in range(spec["jobs"])]
    initial = {(row["job"], row["step"]): row["start"] for row in benchmark["initial"]["schedule"]}
    starts = [[initial[job, step] for step in range(spec["machines"])] for job in range(spec["jobs"])]
    return {"schema_version": "jobshop-availability-input-v1", "instance": spec["id"] + "-" + case["scenario"],
            "origin": {"url": design["source_url"], "archive_sha256": design["source_archive_sha256"]},
            "jobs": jobs, "initial_starts": starts, "machine_ready": case["machine_ready"]}


def run_case(root, source, expected, tasks, recipe, make_report):
    name = source["instance"]
    input_path = root / "sources" / (name + ".input.json")
    source_path = root / "sources" / (name + ".source.json")
    workspace = root / "projects" / name
    save_once(input_path, source)
    save_once(source_path, jobshop_adapter.capture_source(input_path))
    project = ResearchProject(workspace)
    created = project.create(source=source_path, goal="按设备实际可用时刻核对原排程并记录必要的求解。",
                             budget_ref="local:" + name, max_tool_calls=1, method_id=jobshop_adapter.TOOL_ID)
    request_path = root / "requests" / (name + ".json")
    request = (json.loads(request_path.read_bytes()) if request_path.exists() else
               {"request_id": name + "-availability", "expected_state_version": created["state_version"], "recipe": recipe})
    save_once(request_path, request)
    controller = ProjectController(workspace)
    decision = controller.advance_recipe(**request)
    if decision["status"] != "completed":
        raise RuntimeError(f"The real recipe request ended {decision['status']}.")
    state = project.status()
    if len(state["actions"]) != 1 or state["budget"]["local_tool_calls_used"] != 1:
        raise RuntimeError("Expected exactly one native project tool action.")
    action = state["actions"][0]
    artifact = json.loads((workspace / action["artifact"]).read_bytes())["tool_result"]["result"]
    ready = {int(machine): at for machine, at in source["machine_ready"].items()}
    schedule = {(r["job"], r["operation"]): (r["start"], r["end"]) for r in artifact["schedule"]}
    if (validate_schedule(tasks, schedule, ready) != expected["makespan"]
            or (artifact["makespan"], artifact["solver_calls"]) != (expected["makespan"], expected["new_solves"])):
        raise RuntimeError("Native schedule and independent benchmark differ.")
    with patch.object(jobshop_adapter, "_solve", side_effect=AssertionError("Replay called CP-SAT.")):
        if controller.advance_recipe(**request)["status"] != "completed" or project.status() != state:
            raise RuntimeError("The original request changed saved state on replay.")
    report = root / "reports" / name
    if make_report and not report.exists():
        export_report(workspace=workspace, output=report)
    return {"instance": name, "project_id": state["id"], "snapshot_ref": state["snapshot_ref"],
            "operation_count": len(tasks), "initial_makespan": artifact["initial_makespan"], "makespan": artifact["makespan"],
            "solver_calls": artifact["solver_calls"], "action": artifact["action"],
            "project_tool_calls": state["budget"]["local_tool_calls_used"], "replay_matches": True,
            "workspace": str(workspace), "request": str(request_path),
            "report": str(report) if make_report else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("design", "archive", "results", "root"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    design = json.loads(args.design.read_bytes())
    raw = args.archive.read_bytes()
    if sha256(raw).hexdigest() != design["source_archive_sha256"]:
        raise ValueError("OR-Library archive differs from the original inputs.")
    results = json.loads(args.results.read_bytes())
    if results["id"] != design["id"]:
        raise ValueError("The results do not belong to the frozen design.")
    for directory in ("sources", "projects", "requests", "reports"):
        (args.root / directory).mkdir(parents=True, exist_ok=True)
    recipe = json.loads(RECIPE.read_bytes())
    runs = []
    for index, (spec, benchmark) in enumerate(zip(design["instances"], results["benchmarks"], strict=True)):
        if spec["id"] != benchmark["instance"] or spec["reference_optimum"] != benchmark["initial"]["makespan"]:
            raise ValueError("The baseline does not match the declared benchmark.")
        tasks = instance(raw.decode("utf-8-sig"), spec)
        for case in benchmark["cases"]:
            source = input_for(spec, tasks, design, benchmark, case)
            runs.append(run_case(args.root, source, case["on_conflict"], tasks, recipe, make_report=index == 0))
    print(json.dumps({"cases": runs}, indent=2))


if __name__ == "__main__":
    main()
