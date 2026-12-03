"""Use identical saved excerpts before and after an installed scope safeguard."""

import argparse
import json
from pathlib import Path

from score_govinfo_notice_scope_holdout import ARMS, WINDOW, candidates, digest, fixed_bm25, grade, label_span, wait
from search_govinfo import read_section, volume_sections
from workbench_evidence_requests import encode, save, selection, source
from autoresearch import source_claim_verification as verifier
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


DESIGN = Path(__file__).resolve().parents[1] / "examples/research-designs/govinfo-prospective-clause-scope.json"


def clips(design, paths):
    policy = design["protocol"]
    if (tuple(policy["arms"]) != ARMS or policy["maximum_source_reads_per_case"] != 1
            or policy["maximum_candidates"] != verifier.MAX_CANDIDATES or policy["bm25_neighbor_tokens"] != WINDOW):
        raise ValueError("The comparison bounds differ from the freeze.")
    documents, excerpts = {}, {}
    for title, path in paths.items():
        raw = path.read_bytes()
        checked = design["source"][title]
        if len(raw) != checked["bytes"] or digest(raw) != checked["sha256"]:
            raise ValueError(f"The official XML bytes differ for {title}.")
        index = volume_sections(raw)
        if len(index) != checked["sections"]:
            raise ValueError(f"The official XML section index differs for {title}.")
        rows = []
        for key, spec in design["case_sources"].items():
            if spec["source"] == title:
                line = read_section(spec["section"], index)["paragraphs"][spec["xml_paragraph"] - 1]["text"] + "\n"
                rows.append(line)
                excerpts[key] = {"expected": line, "source_id": title, "line": len(rows)}
        documents[title] = "".join(rows).encode()
    return documents, excerpts


def capture(manager, design, documents, excerpts):
    inventory = b"volume,sections\ntitle17,3\ntitle29,1\n"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "notice-inventory.csv", "dataset_label": "Frozen annual CFR paragraph inventory",
            "source_url": "https://www.govinfo.gov/app/collection/cfr/2025/", "license_note": "Official U.S. federal regulation text.",
            "sample_unit": "One reviewed annual volume with selected paragraphs.", "group_columns": [], "key_columns": ["volume"],
            "numeric_columns": ["sections"], "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": digest(inventory), "description": "Count selected sections grouped by official volume."}}
    manager.create({"request_id": "prospective-clause-study", "goal": "Verify quoted qualifiers and conditional consequences in exact annual CFR clauses.",
                    "max_tool_calls": 1, "budget_ref": "local:prospective-clause-scope",
                    "input": {"file_name": spec["file"], "csv_base64": encode(inventory), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    audit = ProjectController(project.root).advance(request_id="clause-inventory", expected_state_version=project.status()["state_version"])
    if audit["status"] != "completed":
        raise ValueError("The source inventory action did not complete.")
    state = project.status()
    sources = [source(title, title + "-paragraphs.txt", raw, design["source"][title]["url"],
                      "Exact normalized paragraphs from a cached official annual CFR XML volume.") for title, raw in documents.items()]
    selected = [selection(key, entry["source_id"], entry["line"], entry["line"], "Quote complete original paragraph for exact duration scope review.")
                for key, entry in excerpts.items()]
    result = manager.register_evidence({"request_id": "register-prospective-clauses", "project_id": state["id"],
             "expected_state_version": state["state_version"], "task_ref": project.evidence_task()["task_ref"],
             "contributor": {"role": "operator_assistant", "label": "Pinned published originals"}, "sources": sources,
             "selections": selected, "remaining_questions": ["Check the exact clauses and numeric scope."]})
    project.read_evidence(request_id="read-prospective-clauses", receipt_snapshot_sha256=result["registration"]["receipt_snapshot_sha256"],
                          expected_state_version=project.status()["state_version"])


def evaluate(manager, design, documents, excerpts):
    project, _ = manager.binding()
    state = project.status()
    action, = state["evidence_actions"]
    receipt, stored, _ = project._load_evidence_input(state, action["receipt_snapshot_sha256"], input_receipt=action["input_receipt"])
    if stored != documents or len(state["actions"]) != 1 or state["budget"]["evidence_reads_used"] != 1:
        raise ValueError("Use the exact same native source read and inventory for all stages.")
    artifact = json.loads((project.root / action["artifact"]).read_bytes())
    rows = []
    for case in design["cases"]:
        key = case["case_source"]
        selection_data = excerpts[key]
        source_id = selection_data["source_id"]
        target = label_span(case, selection_data["expected"])
        if target != case["label"].get("span"):
            raise ValueError(f"The exact frozen source span differs for {case['id']}.")
        if case.get("withhold_source"):
            pool, text = [], ""
            answers = {arm: wait("exact_paragraph_withheld") for arm in ARMS}
        else:
            observation, = [item for item in action["observations"] if item["selection_id"] == key]
            text = observation["exact_text"]
            if text != selection_data["expected"]:
                raise ValueError("Native selected text differs from the exact cached official paragraph.")
            binding = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "action_id": action["id"],
                       "receipt_snapshot_sha256": receipt["snapshot_sha256"], "selection_id": key, "source_id": source_id,
                       "source_sha256": digest(stored[source_id]), "exact_text_sha256": digest(text.encode()),
                       "locator": {"kind": "text_lines", "value": str(selection_data["line"])}}
            pool = candidates(text)
            literal = verifier.verify_saved_source_claim(state, artifact, receipt, stored[source_id], binding=binding, claim=case["claim"])
            if (literal["reason"] in {"identity_unconfirmed", "invalid_readback", "invalid_claim"} or pool is None
                    or literal.get("candidate_count", len(pool)) != len(pool)):
                raise ValueError("Native evidence validation or shared integer-duration candidate budget differs.")
            if target is not None and not any(item["span"] == target for item in pool):
                raise ValueError(f"The frozen span is absent from the shared pool: {case['id']}.")
            answers = {ARMS[0]: fixed_bm25(case, pool), ARMS[1]: literal}
        rows.append({"case": case["id"], "control": case["control"], "citation": design["case_sources"][key]["citation"],
                     "question": case["question"], "claim": case["claim"], "label": case["label"], "candidates": pool,
                     "logical_reads_per_arm": int(bool(text)), "original_paragraph_sha256": digest(text.encode()) if text else None,
                     "arms": {arm: grade(answer, case["label"], target, text) for arm, answer in answers.items()}})
    if project.status() != state:
        raise ValueError("The comparison changed the original project state or consumed a tool.")
    keys = ("status_correct", "strict_pass", "false_support", "wait", "wait_on_known", "non_wait_on_unresolved")
    return {"study": design["id"], "project_id": state["id"], "native_source_action_id": action["id"], "snapshot_ref": state["snapshot_ref"],
            "artifact_sha256": artifact["sha256"], "source_action_count": len(state["evidence_actions"]),
            "logical_reads_per_arm": sum(case["logical_reads_per_arm"] for case in rows),
            "verifier_code_sha256": digest(Path(verifier.__file__).read_bytes()), "paid_calls": 0, "model_calls": 0, "network_reads": 0,
            "summary": {arm: {key: sum(case["arms"][arm][key] for case in rows) for key in keys} for arm in ARMS}, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("baseline", "after"))
    for flag in ("title17", "title29", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    design_bytes = DESIGN.read_bytes()
    design = json.loads(design_bytes)
    documents, excerpts = clips(design, {"title17": args.title17, "title29": args.title29})
    if args.stage == "baseline":
        args.output.mkdir(parents=True)
    manager = LocalWorkbench(args.output / "native")
    if args.stage == "baseline":
        capture(manager, design, documents, excerpts)
    result = {**evaluate(manager, design, documents, excerpts), "design_sha256": digest(design_bytes)}
    if args.stage == "after":
        old = json.loads((args.output / "baseline.json").read_bytes())
        for key in ("project_id", "native_source_action_id", "snapshot_ref", "artifact_sha256", "design_sha256", "logical_reads_per_arm"):
            if old[key] != result[key]:
                raise ValueError(f"The prospective comparison changed a frozen identity: {key}.")
        for earlier, later in zip(old["cases"], result["cases"], strict=True):
            if (earlier["candidates"], earlier["arms"][ARMS[0]]) != (later["candidates"], later["arms"][ARMS[0]]):
                raise ValueError(f"The original material, candidate pool, or fixed baseline changed: {earlier['case']}.")
    save(args.output / (args.stage + ".json"), result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
