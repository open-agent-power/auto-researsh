"""Run frozen GovInfo controls through a local Workbench's normal HTTP actions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import search_govinfo as search
from autoresearch.tabular_quality_adapter import TOOL_ID
from autoresearch.method_registry import evaluation_ref
from autoresearch.source_claim_verification import CLAIM_FIELDS, verify_saved_source_claim
from workbench_evidence_requests import Workbench, encode, save, selection, source


ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/research-designs/govinfo-workbench-condition-claim-controls.json"
RECIPE = ROOT / "examples/research-recipes/cited-document-source-review.json"
PROJECT = "/api/project"
SOURCE_ID = "fmla-overtime-and-minimum-increments"
GOAL = "Review exact quantity occurrences in the 2025 annual FMLA text."


def source_material(raw, design):
    if sha256(raw).hexdigest() != design["source"]["sha256"]:
        raise ValueError("The frozen GovInfo XML digest differs.")
    section_ids = {item["citation"][0] for item in design["case_sources"].values()}
    section_id, = section_ids
    section = search.read_section(section_id, search.volume_sections(raw))
    header = f"{section['section']} {section['title']}\n"
    paragraphs = {item["p"]: item["text"] for item in section["paragraphs"]}
    captured = (header + "".join(text + "\n" for text in paragraphs.values())).encode()
    return captured, paragraphs


def execute(workbench, output, design, captured, replay):
    def post(command, name, **fields):
        path = output / (name + "-request.json")
        if replay:
            request = json.loads(path.read_bytes())
        else:
            request = {"request_id": name, **fields}
            if command != "create":
                state = workbench.get(PROJECT)
                request.update(project_id=state["id"], expected_state_version=state["state_version"])
            save(path, request)
        response = workbench.post(command, request)
        if replay:
            original = json.loads((output / (name + "-result.json")).read_bytes())
            if response != {**original, "replayed": True}:
                raise ValueError(f"Original action did not replay exactly: {name}.")
        else:
            save(output / (name + "-result.json"), response)
        return response

    csv = b"file,sections\nfmla.txt,1\n"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "fmla-inventory.csv",
            "dataset_label": "One captured normalized FMLA section from the frozen annual GovInfo XML",
            "source_url": design["source"]["url"], "license_note": "Annual U.S. federal regulation text.",
            "sample_unit": "One captured section excerpt.", "group_columns": [], "key_columns": ["file"],
            "numeric_columns": ["sections"], "target_column": None, "target_unit": None,
            "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": design["source"]["sha256"], "description": "One section inventory."}}
    post("create", "numeric-check-create", goal=GOAL, max_tool_calls=1, budget_ref="local:numeric-source-readback-control",
         input={"file_name": spec["file"], "csv_base64": encode(csv), "spec_base64": encode(json.dumps(spec).encode())})
    post("plan", "numeric-check-plan", plan={"question": GOAL, "basis": "Frozen 2025 annual source archive.",
         "steps": "Audit the inventory, read the registered original text, then check the exact claim scope.",
         "expected_feedback": "Persist a source selection with paragraph text and capture identity."},
         reason="One paragraph can contain both the claimed number and the different applicable value.")
    source_recipe = json.loads(RECIPE.read_bytes())
    primary = {**source_recipe, "id": "source-inventory-check", "question": "Confirm the captured section inventory.",
               "ordered_methods": [{"method_id": TOOL_ID, "evaluation_ref": evaluation_ref(TOOL_ID)}]}
    if post("advance-recipe", "numeric-check-inventory", recipe=primary)["status"] != "completed":
        raise ValueError("The inventory audit did not complete.")
    task = workbench.get(PROJECT + "/evidence-task.json")["task_ref"] if not replay else None
    records = [selection(name, SOURCE_ID, item["citation"][1] + 1, item["citation"][1] + 1,
                         "Capture the complete cited paragraph. Numeric applicability awaits exact verification.")
               for name, item in design["case_sources"].items()]
    post("evidence", "numeric-check-register", task_ref=task,
         contributor={"role": "operator_assistant", "label": "Pinned GovInfo text"},
         sources=[source(SOURCE_ID, "fmla.txt", captured, design["source"]["url"],
                         "Whitespace-normalized paragraphs from the pinned annual XML section.")], selections=records,
         remaining_questions=["Which exact quantities answer the specified case conditions?"])
    if post("advance-recipe", "numeric-check-read", recipe=source_recipe)["status"] != "completed":
        raise ValueError("The registered source action did not complete.")


def check(workbench, output, design, captured, paragraphs, replay):
    state = workbench.get(PROJECT)
    action, = state["evidence_actions"]
    if len(state["actions"]) != 1:
        raise ValueError("The receipt must contain one audit and one source read action.")
    action_id, receipt = action["id"], action["receipt_snapshot_sha256"]
    artifact = workbench.get(f"{PROJECT}/artifact/{quote(action_id)}")
    evidence_receipt = workbench.get(f"{PROJECT}/evidence-receipt/{receipt}.json")
    with urlopen(f"{workbench.base}{PROJECT}/evidence-source/{receipt}/{SOURCE_ID}", timeout=60) as response:
        raw = response.read()
    if captured != raw:
        raise ValueError("The readback source differs from the deterministic frozen-XML capture.")

    def record(name, value):
        path = output / name
        if replay:
            if json.loads(path.read_bytes()) != value:
                raise ValueError(f"Original readback does not replay: {name}.")
        else:
            save(path, value)

    record("project.json", state)
    record("artifact.json", artifact)
    record("receipt.json", evidence_receipt)
    if not replay:
        with (output / "source.txt").open("xb") as stream:
            stream.write(raw)
    bindings = {}
    for selection_id, item in design["case_sources"].items():
        number = item["citation"][1]
        paragraph = paragraphs[number] + "\n"
        bindings[selection_id] = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "action_id": action_id,
                                  "receipt_snapshot_sha256": receipt, "selection_id": selection_id, "source_id": SOURCE_ID,
                                  "source_sha256": sha256(captured).hexdigest(), "exact_text_sha256": sha256(paragraph.encode()).hexdigest(),
                                  "locator": {"kind": "text_lines", "value": str(number + 1)}}
    record("bindings.json", bindings)

    outcomes = {}
    for case in design["cases"]:
        selection_id = case["case_source"]
        claim = {key: value for key, value in case.items() if key in CLAIM_FIELDS | {"after_quantity"}}
        result = verify_saved_source_claim(state, artifact, evidence_receipt, raw, binding=bindings[selection_id], claim=claim)
        fields = [result[key] for key in ("status", "reason", "quantity_matches_proposal")]
        if fields != case["expected"]:
            raise ValueError(f"{case['id']} expected {case['expected']}, got {fields}.")
        item = design["case_sources"][selection_id]
        if result["span"] is not None:
            paragraph = paragraphs[item["citation"][1]]
            prefix = item.get("explicit_needle_prefix", "")
            needle = prefix + item["needle"]
            if paragraph.count(needle) != 1:
                raise ValueError(f"Frozen occurrence is not unique: {case['id']}.")
            start = paragraph.index(needle) + len(prefix)
            stop = start + len(item["needle"])
            source_start, source_stop = result["source_span"]
            if result["span"] != [start, stop] or raw.decode()[source_start:source_stop] != item["needle"]:
                raise ValueError(f"Reported offsets do not reference original source: {case['id']}.")
        if case["id"] == "two-identical-leave-increments" and (result.get("distinct_scoped_quantity_count") != 1
                                                               or len(result.get("eligible_candidate_ids", [])) != 2):
            raise ValueError("Expected two same-value occurrences without any other value.")
        outcomes[case["id"]] = {"citation": item["citation_label"], **result}
    wrong_identity = {}
    target = design["cases"][0]
    claim = {key: value for key, value in target.items() if key in CLAIM_FIELDS | {"after_quantity"}}
    binding = bindings[target["case_source"]]
    changes = {"locator": {"kind": "text_lines", "value": "2"},
               **{field: "0" * 64 for field in ("snapshot_ref", "source_sha256", "exact_text_sha256")}}
    for field in design["wrong_identity_controls"]:
        suspect = {**binding, field: changes.get(field, "unconfirmed")} if field != "source_bytes" else binding
        candidate_raw = raw + b"wrong source" if field == "source_bytes" else raw
        result = verify_saved_source_claim(state, artifact, evidence_receipt, candidate_raw, binding=suspect, claim=claim)
        if (result["status"], result["reason"], result.get("field"), result["span"]) != ("waiting", "identity_unconfirmed", field, None):
            raise ValueError(f"Wrong identity could be used: {field} returned {result}.")
        wrong_identity[field] = result
    if workbench.get(PROJECT) != state:
        raise ValueError("The verifier and readbacks changed the project state or budgets.")
    summary = {"xml_sha256": design["source"]["sha256"], "project_id": state["id"], "snapshot_ref": state["snapshot_ref"],
               "analysis_actions": len(state["actions"]), "source_read_actions": len(state["evidence_actions"]),
               "budget": state["budget"], "paid_calls": 0, "model_calls": 0, "external_http_calls": 0,
               "wrong_identity_controls": wrong_identity, "cases": outcomes}
    record("verification.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("run", "replay"))
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    replay = args.stage == "replay"
    if not replay:
        args.output.mkdir(parents=True)
    design = json.loads(DESIGN.read_bytes())
    captured, paragraphs = source_material(args.xml.read_bytes(), design)
    workbench = Workbench(args.port)
    execute(workbench, args.output, design, captured, replay)
    value = check(workbench, args.output, design, captured, paragraphs, replay)
    print(json.dumps({"replayed": replay, **value}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
