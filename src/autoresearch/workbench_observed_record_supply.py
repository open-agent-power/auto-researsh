"""Read a researcher-confirmed candidate from a completed, ambiguous project-only lookup."""
from copy import deepcopy
from hashlib import sha256

from . import method_registry as registry, project_private_oks as notes, workbench_observed_record as observed
from .contracts import canonical, fingerprint
from .research_project import require, safe_path
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


KIND = "private_observed_record"
STOP = "PRIVATE_RECORD_AMBIGUOUS"


def parent_inputs(record):
    result = record.get("result") or {}
    batch, grant = result.get("batch") or {}, result.get("authorization") or {}
    outcome = batch.get("outcome") or {}
    detail = (outcome.get("findings") or {}).get("group_record") or {}
    require(record["status"] == "completed" and record["intent"].get("mode", "adaptive") == "adaptive"
            and result.get("status") == "waiting" and (batch.get("stop") or {}).get("code") == STOP
            and outcome.get("scope") == observed.SCOPE and detail.get("status") == detail.get("code") == STOP
            and detail.get("lookup_count") == grant.get("max_private_followup_lookups") == 1 and detail.get("selected") is None
            and len(batch["steps"]) < grant["max_actions"] and all(step["status"] == "completed" for step in batch["steps"])
            and registry.SOURCE in grant["effective_methods"] and batch["usage"]["evidence_reads"] < grant["max_evidence_reads"],
            "SUPPLY_NOT_AVAILABLE", "The original project must have an ambiguous observed-group lookup and a remaining read and action.")
    return result, detail["manifest_sha256"]


def select(manager, parent, body, project):
    record = manager._read_batch_record(parent["batch_request_id"], expect_recipe=True)
    outcome = parent["batch"]["outcome"]
    detail, zero = outcome["findings"]["group_record"], outcome["findings"]["zero_threshold"]
    require(record["result"]["batch"] == parent["batch"] and record.get("outcome") == outcome
            and body["source_sha256"] == detail["manifest_sha256"] and body["lookup_result_sha256"] == detail["result_sha256"],
            "EVIDENCE_CHANGED", "The selection must refer to the original collection and second lookup.")
    plan = record["research_plan"]["observed_record"]
    folder, docs, candidates = observed._corpus(manager, plan)
    saved = record["observed_lookup"]
    spool = safe_path(folder / notes.FOLDER / ("lookup-" + record["intent"]["request_sha256"] + ".json"))
    raw = _read_file(spool, 16384)
    envelope = parse_json(raw, maximum=16384, code="EVIDENCE_CHANGED")
    basis, label = observed._basis(project, project.status(), zero)
    binding = saved["binding"]
    require(saved["status"] == "returned" and sha256(raw).hexdigest() == saved["result_sha256"] == body["lookup_result_sha256"]
            and envelope["binding"] == binding and canonical(envelope).encode() == raw and envelope.get("error") is None
            and basis == detail["basis"] and binding["basis_sha256"] == fingerprint(basis)
            and label == binding["group_label"] == detail["group_label"] and binding["manifest_sha256"] == detail["manifest_sha256"]
            and binding["query"] == detail["query"], "EVIDENCE_CHANGED", "The retained group, lookup receipt or original bytes changed.")
    resolved = observed._resolve(envelope["native"], candidates, zero["group_column"], label)
    require(all(resolved[key] == detail[key] for key in resolved), "EVIDENCE_CHANGED", "The recorded candidate set changed.")
    matches = [hit for hit in resolved["hits"] if hit["matches_observed_group"] and hit["document_sha256"] == body.get("document_sha256")
               and hit["locator"] == body["locator"]]
    require(len(matches) == 1, "INVALID_SELECTION", "Choose a matching file and passage from the original OKS lookup.")
    hit = matches[0]
    evidence = observed._upload(docs, hit)["evidence"]
    doc = next(doc for doc in docs if notes._sha(doc.raw) == hit["document_sha256"])
    attachment = notes.parse_attachment({**doc.wire(), "locator": hit["locator"]}, native_lines=True)
    return attachment, evidence, {"lookup_result_sha256": saved["result_sha256"], "candidate": hit,
                                 "parent_outcome_sha256": fingerprint(outcome)}


def bind(manager, con, record, request_id, parent_id, state):
    from . import workbench_research_start as intake, workbench_research_supply as supply
    supplement = supply._load(con, request_id)["intent"]
    original = intake._load(con, parent_id, linked=True)[0]
    outcome = original["result"]["batch"]["outcome"]
    declaration = supplement["observed_declaration"]
    require(supplement["kind"] == KIND and supplement["project_id"] == state["id"] == original["result"]["project_id"]
            and supplement["adaptive_request_id"] == parent_id and supplement["batch_request_id"] == record["body"]["request_id"]
            and fingerprint(outcome) == declaration["parent_outcome_sha256"], "EVIDENCE_CHANGED", "The held research and continuation changed.")
    record["observed_parent_outcome"] = deepcopy(outcome)
    record["research_plan"] = {"schema_version": "workbench-study-plan-v1", "question": record["body"]["question"],
                               "scope": observed.SCOPE, "primary": registry.primary_id(state), "checks": [registry.SOURCE],
                               "observed_declaration": {**declaration, "request_id": request_id, "original_request_id": parent_id}}


def assessment(record, reads):
    declaration = record["research_plan"]["observed_declaration"]
    outcome = deepcopy(record["observed_parent_outcome"])
    hit = declaration["candidate"]
    require(fingerprint(outcome) == declaration["parent_outcome_sha256"], "EVIDENCE_CHANGED", "The original result changed.")
    if not reads:
        return None
    action = reads[0]
    extracted = next((row for row in action["observations"] if row.get("kind") == "source_observed"
                      and row.get("selection_id") == observed.SOURCE), None)
    require(len(reads) == 1 and extracted is not None and sha256(extracted["exact_text"].encode()).hexdigest() == hit["selection_sha256"]
            and any(ref["source_sha256"] == hit["document_sha256"] and ref["locator"] == hit["locator"] for ref in extracted["evidence_refs"]),
            "EVIDENCE_CHANGED", "The source action did not read the confirmed original record.")
    step = next((step for step in record["steps"] if step["status"] == "completed" and step["parent"]["result"]["child"]["id"] == action["id"]), None)
    require(step is not None and step["method_id"] == registry.SOURCE and step["parameters"]["receipt_snapshot_sha256"] == action["receipt_snapshot_sha256"],
            "EVIDENCE_CHANGED", "The cited observation does not belong to this continuation.")
    detail = outcome["findings"]["group_record"]
    detail.update(status="original_read", selected=hit, exact_text=extracted["exact_text"], locator=hit["locator"],
                  source_sha256=hit["document_sha256"], evidence_action_id=action["id"], evidence_result_sha256=action["result_sha256"],
                  manual_selection={"original_request_id": declaration["original_request_id"], "request_id": declaration["request_id"],
                                    "lookup_result_sha256": declaration["lookup_result_sha256"], "new_lookups": 0})
    outcome["action_ids"] = list(dict.fromkeys([*outcome["action_ids"], action["id"]]))
    outcome["limitations"].append("The selected record documents the observed group. The source does not establish the cause of zero readings.")
    outcome["status"] = "answered"
    return outcome
