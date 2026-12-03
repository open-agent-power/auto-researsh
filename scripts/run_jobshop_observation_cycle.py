"""Run or replay one FT06 project as observed machine availability changes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import jobshop_adapter
from autoresearch.contracts import canonical
from autoresearch.project_controller import ProjectController
from autoresearch.project_report import export_report
from autoresearch.research_project import ResearchProject

RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/jobshop-observation-continuation.json"


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    raw = canonical(value).encode("utf-8")
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"Saved inputs differ: {path.name}")
    else:
        with path.open("xb") as out:
            out.write(raw)


def advance(root, controller, name, expected_status="completed"):
    path = root / "requests" / (name + ".json")
    request = read(path) if path.exists() else {"request_id": name, "recipe": read(RECIPE),
                                               "expected_state_version": controller.project.status()["state_version"]}
    save(path, request)
    result = controller.advance_recipe(**request)
    if result["status"] != expected_status:
        raise RuntimeError(f"{name} ended {result['status']}: {result.get('blockers', [])}")
    return result


def capture(root, project, name, task_action, bound_action, ready):
    bundle = root / "bundles" / name
    sources = bundle / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": "jobshop-machine-observation-v1", "schedule_action_id": bound_action["id"],
            "schedule_result_sha256": bound_action["result_sha256"], "machine_available_at": ready}
    file = sources / "machine-availability.json"
    save(file, data)
    task = {"project_id": task_action["project_id"], "based_on_action_id": task_action["id"],
            "method_id": "research.source-selection"}
    manifest = {"schema_version": "project-evidence-bundle-v1", "task_ref": task,
                "contributor": {"role": "operator_assistant", "label": "FT06 constructed resource observation"},
                "sources": [{"id": "machine-availability", "path": "sources/machine-availability.json",
                             "sha256": sha256(file.read_bytes()).hexdigest(), "url": "local:ft06-jobshop-cycle",
                             "media_type": "application/json", "license_note": "Constructed device availability fixture."}],
                "selections": [{"id": jobshop_adapter.OBSERVATION_SELECTION, "source_id": "machine-availability",
                                "locator": {"kind": "text_lines", "value": "1"},
                                "claim": "本次构造的设备可用时刻观察。"}], "remaining_questions": []}
    save(bundle / "manifest.json", manifest)
    request_path = root / "requests" / (name + "-register.json")
    request = read(request_path) if request_path.exists() else {
        "request_id": name + "-register", "expected_state_version": project.status()["state_version"],
    }
    save(request_path, request)
    return project.register_evidence(bundle=bundle, **request)


def action_for(project, controller_result, collection="actions"):
    return next(a for a in project.status()[collection] if a["request_id"] == controller_result["child_request_id"])


def verify_saved(root):
    workspace = root / "project"
    project = ResearchProject(workspace)
    controller = ProjectController(workspace)
    before = project.status()
    executed = read(root / "result.json")
    with patch.object(jobshop_adapter, "_solve", side_effect=AssertionError("Replay attempted a new solve.")):
        for item in executed["requests"]:
            path = root / "requests" / (item["id"] + ".json")
            request = read(path)
            if item["kind"] == "register":
                registration = project.register_evidence(bundle=root / "bundles" / item["observation"], **request)
                assert registration["replayed"]
            else:
                response = controller.advance_recipe(**request)
                assert response["replayed"] and response["status"] == item["status"]
    if project.status() != before:
        raise RuntimeError("Cross-process replay changed the original Project snapshot.")
    return {"project_id": before["id"], "snapshot_ref": before["snapshot_ref"],
            "replay_matches": True, "replayed_requests": len(executed["requests"])}


def run(initial_path, root):
    for label in ("requests", "inputs"):
        (root / label).mkdir(parents=True, exist_ok=True)
    source = root / "inputs" / "ft06.source.json"
    saved_input = read(initial_path)
    if saved_input["machine_ready"] or saved_input["instance"] != "ft06-unchanged":
        raise ValueError("Use the previously checked FT06 initial schedule with empty availability changes.")
    save(source, jobshop_adapter.capture_source(initial_path))
    project = ResearchProject(root / "project")
    project.create(source=source, goal="用同一项目跟踪机床可用时刻变化对 FT06 排程的影响。",
                   budget_ref="local:ft06-observation-cycle", method_id=jobshop_adapter.TOOL_ID, max_tool_calls=4)
    controller = ProjectController(project.root)
    first = action_for(project, advance(root, controller, "baseline"))
    trace = [{"id": "baseline", "kind": "advance", "status": "completed"}]
    predecessor = first
    for label, available_at, stale in (("delay", 13, False), ("stale", 0, True),
                                      ("confirm", 13, False), ("release", 0, False)):
        registration = capture(root, project, label, predecessor, first if stale else predecessor, {"5": available_at})
        read_action = action_for(project, advance(root, controller, label + "-read"), "evidence_actions")
        if read_action["receipt_snapshot_sha256"] != registration["receipt_snapshot_sha256"]:
            raise RuntimeError("Controller read a receipt different from the current resource observation.")
        trace.extend([{"id": label + "-register", "observation": label, "kind": "register"},
                      {"id": label + "-read", "kind": "advance", "status": "completed"}])
        result = advance(root, controller, label + "-decide", "waiting" if stale else "completed")
        trace.append({"id": label + "-decide", "kind": "advance", "status": "waiting" if stale else "completed"})
        if not stale:
            predecessor = action_for(project, result)
            params = predecessor["method_instance"]["parameters"]
            if params["availability_action_id"] != read_action["id"] or params["availability_result_sha256"] != read_action["result_sha256"]:
                raise RuntimeError("Continuation lost its observed availability binding.")
    state = project.status()
    decisions = []
    for action in state["actions"]:
        artifact = read(project.root / action["artifact"])["tool_result"]["result"]
        decisions.append({"action_id": action["id"], "action": artifact["action"], "makespan": artifact["makespan"],
                          "solver_calls": artifact["solver_calls"], "conflicts": len(artifact["conflicts"]),
                          "relaxed_machines": artifact["relaxed_machines"],
                          "bindings": action["method_instance"]["parameters"]})
    if ([(a["makespan"], a["solver_calls"]) for a in decisions] != [(55, 0), (56, 1), (56, 0), (55, 1)]
            or state["budget"]["local_tool_calls_used"] != 4 or state["budget"]["evidence_reads_used"] != 4):
        raise RuntimeError("Unexpected FT06 outcomes or action counts.")
    output = root / "report"
    if not output.exists():
        export_report(workspace=project.root, output=output)
    receipt = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "decisions": decisions,
               "requests": trace, "project_tool_actions": state["budget"]["local_tool_calls_used"],
               "source_reads": state["budget"]["evidence_reads_used"], "report": str(output)}
    save(root / "result.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    if (args.root / "result.json").is_file():
        result = verify_saved(args.root)
    else:
        if args.initial is None:
            parser.error("--initial is required for a new FT06 project")
        result = run(args.initial, args.root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
