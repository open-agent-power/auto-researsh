"""Compare fixed lexical selection and the installed verifier on held-out notice clauses."""

import argparse
from hashlib import sha256
from itertools import chain
import json
from pathlib import Path

from search_govinfo import read_section, volume_sections
from workbench_evidence_requests import encode, save, selection, source
from autoresearch import retrieval_lexical as lexical, source_claim_verification as verifier
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


DESIGN = Path(__file__).resolve().parents[1] / "examples/research-designs/govinfo-fmla-notice-exceptions-holdout.json"
ARMS = ("fixed_candidate_window_bm25", "saved_source_literal")
WINDOW = 8
SOURCE_ID = "fmla-825-300-notice-clauses"


def digest(raw):
    return sha256(raw).hexdigest()


def source_material(design, raw):
    archive, rules = design["source"], design["protocol"]
    if (digest(raw) != archive["sha256"] or len(raw) != archive["bytes"] or tuple(rules["arms"]) != ARMS
            or rules["maximum_candidates"] != verifier.MAX_CANDIDATES or rules["maximum_source_reads_per_case"] != 1
            or rules["bm25_neighbor_tokens"] != WINDOW):
        raise ValueError("Source or preregistered comparison differs.")
    sections = volume_sections(raw)
    if len(sections) != archive["sections"] or {item["citation"][0] for item in design["case_sources"].values()} != {"§ 825.300"}:
        raise ValueError("Exact held-out section or official volume index differs.")
    section = read_section("§ 825.300", sections)
    paragraphs = {item["p"]: item["text"] for item in section["paragraphs"]}
    document = (section["section"] + " " + section["title"] + "\n" + "".join(row + "\n" for row in paragraphs.values())).encode()
    return document, paragraphs


def capture(manager, design, document):
    table = b"file,sections\nnotice-source.txt,1\n"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "notice-inventory.csv", "dataset_label": "Frozen FMLA section inventory",
            "source_url": design["source"]["url"], "license_note": "Official U.S. federal regulation text.",
            "sample_unit": "One original section.", "group_columns": [], "key_columns": ["file"], "numeric_columns": ["sections"],
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": design["source"]["sha256"], "description": "Verify the original section inventory."}}
    manager.create({"request_id": "fmla-notice-study", "goal": "Check exact duration scope within the frozen FMLA notice section.",
                    "max_tool_calls": 1, "budget_ref": "local:fmla-notice-clauses",
                    "input": {"file_name": spec["file"], "csv_base64": encode(table), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    audit = ProjectController(project.root).advance(request_id="notice-inventory", expected_state_version=project.status()["state_version"])
    if audit["status"] != "completed":
        raise ValueError("The project inventory did not complete.")
    state = project.status()
    sections = [selection(key, SOURCE_ID, value["citation"][1] + 1, value["citation"][1] + 1,
                          "Preserve the original paragraph. Verify conditions and claim separately.")
                for key, value in design["case_sources"].items()]
    registered = manager.register_evidence({"request_id": "register-notice-section", "project_id": state["id"],
        "expected_state_version": state["state_version"], "task_ref": project.evidence_task()["task_ref"],
        "contributor": {"role": "operator_assistant", "label": "Frozen GovInfo annual source"},
        "sources": [source(SOURCE_ID, "notice-source.txt", document, design["source"]["url"],
                           "Whitespace-normalized section from the official U.S. CFR annual XML.")],
        "selections": sections, "remaining_questions": ["Review duration scope and exceptions in each exact selected paragraph."]})
    project.read_evidence(request_id="read-notice-section", receipt_snapshot_sha256=registered["registration"]["receipt_snapshot_sha256"],
                          expected_state_version=project.status()["state_version"])


def candidates(text):
    """Use the installed verifier's exact bounded integer-duration grammar for both arms."""
    items = []
    cursor = 0
    for marker in chain(verifier._SENTENCE_END.finditer(text), (None,)):
        stop = len(text) if marker is None else marker.start()
        sentence = text[cursor:stop]
        for match in verifier._QUANTITY.finditer(sentence):
            if len(items) == verifier.MAX_CANDIDATES:
                return None
            low, high = match.span()
            prefix, suffix = lexical.tokens(sentence[:low]), lexical.tokens(sentence[high:])
            items.append({"id": f"{len(items) + 1:02d}", "span": [cursor + low, cursor + high], "raw": match.group(),
                          "quantity": verifier._read_amount(match, sentence[:low]),
                          "window": " ".join(prefix[-WINDOW:] + lexical.tokens(match.group()) + suffix[:WINDOW])})
        if marker is not None:
            cursor = marker.end()
    return items


def wait(reason):
    return {"status": "waiting", "reason": reason, "span": None}


def fixed_bm25(case, pool):
    if pool is None:
        return wait("candidate_budget_exceeded")
    claim = case["claim"]
    query = " ".join([case["question"], *claim["conditions"], *claim["claim_anchors"], claim.get("after_quantity", "")])
    docs = {item["id"]: {"title": "", "text": item["window"]} for item in pool}
    ranked = lexical.retrieve(query, lexical.build_index(docs), "bm25") if docs else []
    if not ranked:
        return wait("no_ranked_candidate")
    candidate = next(item for item in pool if item["id"] == ranked[0])
    if candidate["quantity"] is None:
        return wait("unsupported_quantity_form")
    return {**candidate, "ranked_candidate_ids": ranked, "reason": "fixed_window_bm25",
            "status": "supported" if candidate["quantity"] == claim["proposal"] else "rejected"}


def label_span(case, text):
    label = case["label"]
    clause = label["clause"]
    if text.count(clause) != 1:
        raise ValueError(f"Frozen source clause is absent or repeated: {case['id']}.")
    if label["status"] == "waiting":
        return None
    quantity = label["needle"]
    if clause.count(quantity) != 1 or (case["claim"]["proposal"] == label["quantity"]) != (label["status"] == "supported"):
        raise ValueError(f"Frozen quantity and proposal differ: {case['id']}.")
    start = text.index(clause) + clause.index(quantity)
    return [start, start + len(quantity)]


def grade(outcome, label, span, text):
    status = outcome["status"]
    found = outcome["span"]
    if found is not None and text[found[0]:found[1]] != outcome["raw"]:
        raise ValueError("A reported span does not refer to the exact extracted original.")
    correct = status == label["status"]
    strict = correct and (status == "waiting" or (found == span and outcome["quantity"] == label["quantity"]))
    return {**outcome, "status_correct": correct, "strict_pass": strict, "false_support": status == "supported" and not strict,
            "wait": status == "waiting", "wait_on_known": status == "waiting" and label["status"] != "waiting",
            "non_wait_on_unresolved": status != "waiting" and label["status"] == "waiting"}


def evaluate(manager, design, document, paragraphs):
    project, _ = manager.binding()
    state = project.status()
    action, = state["evidence_actions"]
    receipt, assets, _ = project._load_evidence_input(state, action["receipt_snapshot_sha256"], input_receipt=action["input_receipt"])
    stored = assets[SOURCE_ID]
    if stored != document or len(state["actions"]) != 1 or state["budget"]["evidence_reads_used"] != 1:
        raise ValueError("Use the same completed native source action for each arm.")
    artifact = json.loads((project.root / action["artifact"]).read_bytes())
    outputs = []
    for case in design["cases"]:
        source_id = case["case_source"]
        entry = design["case_sources"][source_id]
        number = entry["citation"][1]
        expected = paragraphs[number] + "\n"
        label = case["label"]
        target_span = label_span(case, expected)
        if case.get("withhold_source"):
            pool, text = [], ""
            decisions = {arm: wait("exact_paragraph_withheld") for arm in ARMS}
        else:
            observation, = [item for item in action["observations"] if item["selection_id"] == source_id]
            text = observation["exact_text"]
            if text != expected:
                raise ValueError("The installed source action differs from the independently read official paragraph.")
            binding = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "action_id": action["id"],
                       "receipt_snapshot_sha256": receipt["snapshot_sha256"], "selection_id": source_id, "source_id": SOURCE_ID,
                       "source_sha256": digest(document), "exact_text_sha256": digest(expected.encode()),
                       "locator": {"kind": "text_lines", "value": str(number + 1)}}
            pool = candidates(text)
            lite = verifier.verify_saved_source_claim(state, artifact, receipt, stored, binding=binding, claim=case["claim"])
            if ((pool is None and lite["reason"] != "candidate_budget_exceeded")
                    or (pool is not None and lite.get("candidate_count") != len(pool))):
                raise ValueError("The fixed candidate budget or native readback does not match.")
            if target_span is not None and not any(item["span"] == target_span for item in (pool or [])):
                raise ValueError(f"Frozen quantity absent from the shared cap: {case['id']}.")
            decisions = {ARMS[0]: fixed_bm25(case, pool), ARMS[1]: lite}
        outputs.append({"case": case["id"], "citation": entry["paragraph"], "source_available": bool(text),
                        "original_sha256": digest(text.encode()) if text else None, "logical_reads_per_arm": int(bool(text)),
                        "gold_span": target_span, "label": label, "shared_candidates": pool,
                        "arms": {arm: grade(result, label, target_span, text) for arm, result in decisions.items()}})
    if project.status() != state:
        raise ValueError("Read-only evaluation changed the original project state.")
    metrics = ("status_correct", "strict_pass", "false_support", "wait", "wait_on_known", "non_wait_on_unresolved")
    return {"design": design["id"], "source_sha256": design["source"]["sha256"], "section_capture_sha256": digest(document),
            "project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "artifact_sha256": artifact["sha256"],
            "native_source_actions": len(state["evidence_actions"]), "logical_reads_per_arm": sum(row["logical_reads_per_arm"] for row in outputs),
            "model_calls": 0, "paid_calls": 0, "network_reads": 0,
            "summary": {arm: {key: sum(row["arms"][arm][key] for row in outputs) for key in metrics} for arm in ARMS},
            "cases": outputs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    design_data = DESIGN.read_bytes()
    design = json.loads(design_data)
    document, paragraphs = source_material(design, args.xml.read_bytes())
    if not args.replay:
        args.output.mkdir(parents=True)
    manager = LocalWorkbench(args.output / "native")
    if not args.replay:
        capture(manager, design, document)
    result = {**evaluate(manager, design, document, paragraphs), "design_sha256": digest(design_data)}
    if args.replay and json.loads((args.output / "verification.json").read_bytes()) != result:
        raise ValueError("Reopened source receipts produced different decisions or usage.")
    save(args.output / ("replay.json" if args.replay else "verification.json"), result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
