"""Run and restart a pinned Matbench native score-to-source study over Workbench HTTP."""

import argparse
from hashlib import sha256
import json
from math import isclose
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import quote

from check_matbench_steels_citrine import CITRINE, CITRINE_SHA, COMPANION_SHA, execute as trace_sources
from run_matbench_recipe_pair import Workbench, artifact_path, records_with_lines
from workbench_evidence_requests import save, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.contracts import canonical
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.matbench_steels_adapter import TOOL_ID, capture_source, load_source
from autoresearch.project_workbench import create_project_server
from autoresearch.research_project import ResearchProject


BENCHMARK = Path(__file__).resolve().parents[1] / "src/autoresearch/data/matbench_steels.json.gz"
CASE = "mb-steels-101"
QUESTION = "What yield strength and Temperature does the original Citrine record support for the greatest Matbench steels prediction error?"
MISSING = "Find original processing or testing documentation defining which stage the Temperature field describes."
METHODS = [TOOL_ID, "research.source-selection"]
ARMS = ("available", "withheld")


def prepare(args):
    captured = capture_source(args.inputs)
    trace = trace_sources(BENCHMARK, args.companion, args.original, [CASE])
    archive = args.original.read_bytes()
    if sha256(archive).hexdigest() != CITRINE_SHA:
        raise ValueError("The Citrine original changed during preparation.")
    match, = trace["cases"][CASE]["exact_citrine_matches"]
    index = match["json_index"]
    _, start, end, text = next(records_with_lines(archive, {index}))
    if args.source_mode == "archive":
        raw, first, last = archive, start, end
        name = "citrine-v3-original.txt"
    else:
        raw = text.encode("utf-8")
        first, last = 1, len(text.splitlines())
        name = "citrine-v3-exact-record.txt"
    claim = f"Citrine version 3 JSON /{index}, original lines {start}–{end}. Registered as an archive match for {CASE}."
    evidence = {"sources": [source("citrine", name, raw, CITRINE, f"Public original, archive SHA-256 {CITRINE_SHA}. {claim}")],
                "selections": [selection("original-steel-property", "citrine", first, last, claim)],
                "remaining_questions": [MISSING]}
    packet = canonical(captured).encode("utf-8")
    load_source(packet)
    args.output.mkdir(parents=True)
    (args.output / "capture").mkdir()
    (args.output / "capture/source.json").write_bytes(packet)
    save(args.output / "design.json", {"question": QUESTION, "case": CASE, "source_mode": args.source_mode,
         "archive_sha256": CITRINE_SHA, "companion_sha256": COMPANION_SHA,
         "source_packet_sha256": sha256(packet).hexdigest(), "evidence_source_sha256": sha256(raw).hexdigest(),
         "original_json_index": index, "original_lines": [start, end], "property": match["yield_strength"],
         "evidence": evidence, "methods": METHODS, "max_actions": 2})


def verify(server, record, design, arm):
    batch = record["batch"]
    expected = METHODS if arm == "available" else METHODS[:1]
    if [step["method_id"] for step in batch["steps"] if step["status"] == "completed"] != expected:
        raise ValueError(f"The original workbench actions differ for {arm}: {batch['stop']}.")
    first_step = batch["steps"][0]
    first = server.get(artifact_path(record["request_id"], first_step))
    score = first["tool_result"]["result"]["summary"]
    largest = score["worst_rows"][0]
    mae = score["aggregates"]["mae"]["mean"]
    if (score["rows"] != 312 or score["verified_scores"] != 20 or largest["row_id"] != design["case"]
            or not isclose(mae, 97.49287253856669, rel_tol=1e-12)):
        raise ValueError("Published score or largest-error sample differs from the pinned task.")
    observed_source = None
    if arm == "available":
        second_step = batch["steps"][1]
        second = server.get(artifact_path(record["request_id"], second_step))
        observed, = second["tool_result"]["result"]["selections"]
        record_text = observed["extraction"]["text"].strip().removesuffix(",")
        property_, = (prop for prop in json.loads(record_text)["properties"] if prop["name"] == "Yield strength, YS")
        if (record["status"] != "completed" or batch["usage"] != {"local_tool_calls": 1, "evidence_reads": 1}
                or property_ != design["property"] or observed["source"]["sha256"] != design["evidence_source_sha256"]
                or second_step["based_on_action_id"] != first["action_id"] or design["case"] not in second_step["reason"]
                or MISSING not in batch["remaining_questions"]):
            raise ValueError("Native follow-up did not preserve the original source or bind to the score result.")
        temperature, = (condition for condition in property_["conditions"] if condition["name"] == "Temperature")
        observed_source = {"action_id": second["action_id"], "artifact_sha256": second["sha256"],
                           "temperature": temperature, "yield_strength_mpa": float(property_["scalars"]),
                           "remaining_questions": batch["remaining_questions"]}
    elif (record["status"] != "waiting" or batch["usage"] != {"local_tool_calls": 1, "evidence_reads": 0}
          or batch["stop"]["code"] != "MISSING_EVIDENCE"
          or not any(design["case"] in item for item in batch["stop"]["missing_evidence"])):
        raise ValueError("The withheld original must yield a concrete gap before another action.")
    return {"project_id": record["project_id"], "request_id": record["request_id"], "status": record["status"],
            "methods": expected, "usage": batch["usage"], "stop": batch["stop"], "rows": score["rows"],
            "published_scores_verified": score["verified_scores"], "mean_mae_mpa": mae, "highest_error": largest,
            "snapshot_ref": batch["snapshot_ref"], "score_artifact_sha256": first["sha256"], "observed_source": observed_source}


def run(output, port, replay):
    design = json.loads((output / "design.json").read_bytes())
    packet = output / "capture/source.json"
    if sha256(packet.read_bytes()).hexdigest() != design["source_packet_sha256"]:
        raise ValueError("The original scorer packet changed.")
    if not replay and ((output / "workbench").exists() or any(output.glob("*-request.json"))):
        raise ValueError("An existing run is preserved. Use replay for a completed study, or a new prepared directory for a new study.")
    if replay:
        initial = json.loads((output / "verification.json").read_bytes())
        if initial["server_pid"] == os.getpid():
            raise ValueError("Replay must run in a different process.")
    manager = LocalWorkbench(output / "workbench")
    http = create_project_server(local_workspace=manager, allow_local_actions=True, port=port)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        server = Workbench(http.server_port)
        arms = {}
        for arm in ARMS:
            path = output / (arm + "-request.json")
            result_path = output / (arm + "-response.json")
            if replay:
                body = json.loads(path.read_bytes())
                before = json.loads(result_path.read_bytes())
                server.post("select", {"request_id": "replay-select-" + arm, "project_id": body["project_id"]})
                project_before = server.get("/api/project")
                result = server.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
                after = server.get("/api/project")
                if result != {**before, "replayed": True} or after != project_before:
                    raise ValueError(f"Restart changed the saved {arm} result or the project state.")
            else:
                project = ResearchProject(output / ("intake-" + arm))
                state = project.create(source=packet, goal=design["question"], budget_ref="local:matbench-native-source",
                                       max_tool_calls=1, method_id=TOOL_ID)
                manager.import_project(request_id="import-" + arm, workspace=project.root)
                server.post("select", {"request_id": "select-" + arm, "project_id": state["id"]})
                body = {"request_id": "matbench-native-" + arm, "project_id": state["id"],
                        "expected_state_version": state["state_version"], "question": design["question"],
                        "allowed_methods": design["methods"], "max_actions": design["max_actions"], "mode": "adaptive",
                        "source_receipt_sha256s": [], "knowledge_scope": {"document_id": None, "source_sha256": design["evidence_source_sha256"]}}
                if arm == "available":
                    body["evidence"] = design["evidence"]
                save(path, body)
                result = save(result_path, server.post("recipe-batch", body))
                after = server.get("/api/project")
                if after["id"] != body["project_id"] or after["snapshot_ref"] != result["batch"]["snapshot_ref"]:
                    raise ValueError("The actual actions were not saved on the original project.")
            saved = server.get(f"/api/local-workbench/recipe-batch/{quote(body['request_id'])}.json")
            if (saved["result"] != {**result, "replayed": False} or saved["body"]["project_id"] != body["project_id"]
                    or "evidence" in saved["body"]):
                raise ValueError("The normal workbench reader did not return the original redacted request and result.")
            arms[arm] = verify(server, result, design, arm)
            if arm == "available" and not replay:
                state = server.get("/api/project")
                report = server.post("report", {"request_id": "matbench-native-report", "project_id": body["project_id"],
                                                "expected_state_version": state["state_version"]})
                if report["status"] != "exported":
                    raise ValueError("The original workbench report did not export.")
                save(output / "report.json", report)
        if replay and arms != initial["arms"]:
            raise ValueError("Verified artifact identities changed across the restart.")
        summary = {"server_pid": os.getpid(), "port": http.server_port, "replay": replay, "source_mode": design["source_mode"],
                   "archive_sha256": design["archive_sha256"], "source_sha256": design["evidence_source_sha256"],
                   "original_json_index": design["original_json_index"], "original_lines": design["original_lines"], "arms": arms}
        save(output / ("verification-replay.json" if replay else "verification.json"), summary)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    planned = commands.add_parser("prepare", help="Capture pinned inputs and freeze original or excerpt evidence.")
    for name in ("inputs", "companion", "original", "output"):
        planned.add_argument("--" + name, type=Path, required=True)
    planned.add_argument("--source-mode", choices=("archive", "excerpt"), default="archive")
    for name in ("run", "replay"):
        command = commands.add_parser(name, help="Open the normal workbench server over loopback and verify actual actions.")
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--port", type=int, default=0, help="Loopback port, or 0 to choose a free port.")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args)
    else:
        run(args.output, args.port, replay=args.command == "replay")


if __name__ == "__main__":
    main()
