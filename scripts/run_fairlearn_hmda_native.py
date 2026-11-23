"""Capture and reopen native HMDA score-to-source receipts using the original local archives."""

import argparse
import base64
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.request import urlopen

from workbench_evidence_requests import request, save, selection, source

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from autoresearch import fairlearn_hmda_adapter as hmda
from autoresearch.contracts import ResearchError, canonical, fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController
from autoresearch.project_workbench import create_project_server
from autoresearch.research_project import ResearchProject


QUESTION = "在固定的 Delaware HMDA 留出集，验证集选定方案的组间误差差距与女性组漏判率各如何变化？"
BUDGET = "local:hmda-native-saved-score-20261123"
PRIOR = REPO / "docs/project/workbuddy/w04-fairlearn-credit-loan-20261122.md"
PRIOR_SHA = "de0cfe6230c3f8c3c20ef391ec787e89687152d25cbac9e29b4161b414a6ec19"
UCI_SHA = "30c6be3abd8dcfd3e6096c828bad8c2f011238620f5369220bd60cfc82700933"
PRIOR_URL = f"https://github.com/open-agent-power/auto-research-agentarts/blob/{hmda.STUDY_GIT}/{PRIOR.relative_to(REPO)}"
VALIDATION_URI = "local:fairlearn-hmda-20261123/primary/validation.json"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def rejected(code, action):
    try:
        action()
    except ResearchError as error:
        if error.code == code:
            return error.code
        raise
    raise RuntimeError(f"Expected {code}.")


def prepare(args):
    packet = hmda.capture_source(args.archive, args.disclosure)
    raw = canonical(packet).encode("utf-8")
    hmda.load_source(raw)
    validation = args.archive / hmda.VALIDATION_FILE
    raw_validation = validation.read_bytes()
    check(sha256(raw_validation).hexdigest() == hmda.VALIDATION_SHA, "The original validation file changed.")
    prior_data = args.uci_disclosure.read_bytes()
    check(sha256(prior_data).hexdigest() == UCI_SHA, "The negative control must be the original UCI XLS.")
    prior_validation = args.uci_validation.read_bytes()
    credit = json.loads(prior_validation)
    check(credit["selected_inner"]["epsilon"] == 0.01 and credit["selected_inner"]["index"] == 4,
          "Use the restored UCI holdout seed as the cross-population control.")
    wrong_data = rejected("EVIDENCE_CHANGED", lambda: hmda.capture_source(args.archive, args.uci_disclosure))
    # Preserve the fixed packet length and reseal its outer hash. The original asset hash is still required.
    other = deepcopy(packet)
    name = hmda.VALIDATION_FILE
    wrong_bytes = prior_validation[:hmda.ARCHIVE[name]["bytes"]].ljust(hmda.ARCHIVE[name]["bytes"], b" ")
    other["archive_base64"][name] = base64.b64encode(wrong_bytes).decode("ascii")
    del other["snapshot_sha256"]
    other["snapshot_sha256"] = fingerprint(other)
    wrong_validation = rejected("EVIDENCE_CHANGED", lambda: hmda.load_source(canonical(other).encode("utf-8")))
    args.output.mkdir(parents=True)
    (args.output / "capture").mkdir()
    (args.output / "capture/source.json").write_bytes(raw)
    (args.output / "capture/validation.txt").write_bytes(raw_validation)
    save(args.output / "design.json", {
        "question": QUESTION, "grant": BUDGET, "local_tool_call_limit": 1, "source_packet_sha256": sha256(raw).hexdigest(),
        "scope": packet["scope"], "origins": packet["origins"],
        "negative_controls": {"wrong_data": wrong_data, "wrong_validation_asset": wrong_validation,
                              "uci_data_sha256": UCI_SHA, "uci_validation_sha256": sha256(prior_validation).hexdigest()},
    })


def verify_download(manager, receipt_sha, original):
    route = f"/api/project/evidence-source/{receipt_sha}/hmda-validation"
    server = create_project_server(local_workspace=manager, port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}{route}", timeout=15) as response:
            check(response.read() == original, "The workbench download must return the original validation bytes.")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    return route


def verified_source(project, read, validation_bytes, prior):
    proof_id = f"{read['id']}:hmda-selection"
    prior_id = f"{read['id']}:prior-context"
    hit = project.knowledge(need="equalized_odds_difference epsilon 0.02", document_id=proof_id,
                            source_sha256=hmda.VALIDATION_SHA, limit=1)
    historical = project.knowledge(need="ExponentiatedGradient 0.702545", document_id=prior_id,
                                   source_sha256=PRIOR_SHA, limit=1)
    check(len(hit["evidence"]) == len(historical["evidence"]) == 1, "Scoped retrieval must return each single original.")
    check("0.02" in hit["evidence"][0]["quote"] and "0.702545" in historical["evidence"][0]["quote"],
          "The scoped citations must preserve different population results.")
    rejected_pair = rejected("INVALID_SOURCE_SELECTION", lambda: project.knowledge(
        need="equalized_odds_difference epsilon 0.02", document_id=prior_id, source_sha256=hmda.VALIDATION_SHA))
    envelope = json.loads((project.root / read["artifact"]).read_bytes())
    found = {item["id"]: item for item in envelope["tool_result"]["result"]["selections"]}
    quotes = [("hmda-selection", hmda.VALIDATION_SHA, validation_bytes, 2, 19),
              ("hmda-inner", hmda.VALIDATION_SHA, validation_bytes, 166, 172),
              ("prior-context", PRIOR_SHA, prior, 44, 44)]
    for selection_id, digest, raw, first, last in quotes:
        observed = found[selection_id]
        expected = "".join(raw.decode("utf-8").splitlines(keepends=True)[first - 1:last])
        check(observed["source"]["sha256"] == digest and observed["extraction"]["text"] == expected,
              f"{selection_id} must contain the byte-identified original selection.")
    return {"exact_hmda": hit["evidence"][0], "historical_context": historical["evidence"][0],
            "rejected_document_digest_pair": rejected_pair, "artifact_sha256": envelope["sha256"]}


def run(output, replay):
    design = json.loads((output / "design.json").read_bytes())
    packet = output / "capture/source.json"
    check(sha256(packet.read_bytes()).hexdigest() == design["source_packet_sha256"], "Captured source changed.")
    validation = (output / "capture/validation.txt").read_bytes()
    prior = PRIOR.read_bytes()
    check(sha256(validation).hexdigest() == hmda.VALIDATION_SHA and sha256(prior).hexdigest() == PRIOR_SHA,
          "Original source documents changed.")
    if replay:
        initial = json.loads((output / "verification.json").read_bytes())
        check(initial["pid"] != os.getpid(), "Use a separate process for replay.")
    else:
        check(not (output / "workbench").exists(), "Preserve existing workbench. Use replay or a new prepared directory.")
    manager = LocalWorkbench(output / "workbench")
    if not replay:
        intake = ResearchProject(output / "intake")
        state = intake.create(source=packet, goal=design["question"], budget_ref=design["grant"],
                              max_tool_calls=design["local_tool_call_limit"], method_id=hmda.TOOL_ID)
        manager.import_project(request_id="hmda-native-import", workspace=intake.root)
        manager.select({"request_id": "hmda-native-select", "project_id": state["id"]})
        check(manager.binding()[0].status()["id"] == state["id"], "The imported workbench must preserve the original project.")
    project, _ = manager.binding()
    before_replay = project.status() if replay else None
    controller = ProjectController(project.root)
    score_request = request(output, project, "hmda-native-score")
    primary = controller.advance(request_id=score_request["request_id"],
                                 expected_state_version=score_request["expected_state_version"])
    check(primary["status"] == "completed", "The primary native score did not complete.")
    score, = project.status()["actions"]
    score_task = score["next_decision"]
    check(score_task["next_action"]["required_evidence"] == [hmda.FOLLOWUP, hmda.REMAINING]
          and "+0.021277" in score_task["reason"], "The native result must lead to the matching validation read.")
    score_envelope = json.loads((project.root / score["artifact"]).read_bytes())
    result = score_envelope["tool_result"]
    summary = result["result"]["summary"]
    check(result["new_fits"] == 0 and result["scientific_validation"] is False
          and summary["confusion_cells"] == 24 and summary["test_rows"] == 13481
          and summary["archived_selection"]["validation_sha256"] == hmda.VALIDATION_SHA,
          "The score scope or independent recount changed.")
    uploads = request(output, project, "hmda-native-upload", task_ref={
        "method_id": "research.source-selection", "project_id": project.status()["id"], "based_on_action_id": score["id"]},
        contributor={"role": "operator_assistant", "label": "HMDA archived validation"},
        sources=[{**source("hmda-validation", hmda.VALIDATION_FILE, validation, VALIDATION_URI,
                           "Unmodified local validation artifact from the fixed CFPB HMDA study."),
                  "media_type": "application/json"},
                 source("old-credit", "old-credit.txt", prior, PRIOR_URL, "Historical Taiwan credit context.")],
        selections=[selection("hmda-selection", "hmda-validation", 2, 19, "三臂验证结果及原准确率门槛。"),
                    selection("hmda-inner", "hmda-validation", 166, 172, "原冻结的验证集选中内部项。"),
                    selection("prior-context", "old-credit", 44, 44, "旧 UCI 研究的同数据复验。")],
        remaining_questions=[hmda.REMAINING])
    if sha256(validation).hexdigest() != hmda.VALIDATION_SHA or json.loads(validation)["selected_inner"] != summary["archived_selection"]["inner"]:
        raise RuntimeError("Only the exact archived validation supports the native selection context.")
    upload_reply = manager.register_evidence(uploads)
    read_request = request(output, project, "hmda-native-read")
    read_reply = controller.advance(request_id=read_request["request_id"],
                                    expected_state_version=read_request["expected_state_version"])
    after = project.status()
    read, = after["evidence_actions"]
    check(read_reply["status"] == "completed" and read["receipt_snapshot_sha256"] == upload_reply["registration"]["receipt_snapshot_sha256"]
          and uploads["task_ref"]["based_on_action_id"] == score["id"]
          and after["next_decision"]["remaining_questions"] == [hmda.REMAINING], "The exact read must attach to the original scoring task.")
    scoped = verified_source(project, read, validation, prior)
    scoped["download_route"] = verify_download(manager, read["receipt_snapshot_sha256"], validation)
    report_request = request(output, project, "hmda-native-report")
    exported = manager.export(report_request)
    check(exported["status"] == "exported" and after == project.status(), "The report must export without research actions.")
    usage = after["budget"]
    check(usage["local_tool_calls_used"] == 1 and usage["evidence_reads_used"] == 1
          and usage["new_fits"] == 0 and usage["new_model_requests"] == 0, "Expected one score, one read and zero fitting or model requests.")
    summary = {"project_id": after["id"], "run_id": after["run_id"], "snapshot_ref": after["snapshot_ref"],
               "budget": usage, "source_snapshot_sha256": after["source_snapshot_sha256"],
               "score_artifact_sha256": score_envelope["sha256"], "score_action_id": score["id"],
               "evidence_action_id": read["id"], "evidence_receipt_sha256": read["receipt_snapshot_sha256"],
               "report": exported["manifest"], "score": summary, "scoped_read": scoped,
               "remaining_questions": after["next_decision"]["remaining_questions"]}
    if replay:
        check(after == before_replay and initial["summary"] == summary
              and all(reply["replayed"] for reply in (primary, upload_reply, read_reply, exported)),
              "A different process changed an original receipt or dispatched additional work.")
    save(output / ("verification-replay.json" if replay else "verification.json"),
         {"pid": os.getpid(), "replayed": replay, "summary": summary})
    print(json.dumps({key: summary[key] for key in ("project_id", "score_artifact_sha256", "evidence_receipt_sha256", "remaining_questions")},
                     ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("prepare")
    for name in ("archive", "disclosure", "uci-disclosure", "uci-validation", "output"):
        plan.add_argument("--" + name, type=Path, required=True)
    for name in ("run", "replay"):
        commands.add_parser(name).add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args)
    else:
        run(args.output, args.command == "replay")


if __name__ == "__main__":
    main()
