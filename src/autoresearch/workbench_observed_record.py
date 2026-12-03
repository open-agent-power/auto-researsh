"""Resolve an observed winning group against the original private corpus with one authorized local search."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import grouped_quality_adapter as grouped, method_registry as registry, private_document_collection as collection
from . import private_passage_recall as passages, private_zero_objective, project_private_oks as notes, tabular_quality_adapter as tabular
from .contracts import canonical, fingerprint
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


SCOPE = "private_observed_group_record"
SOURCE = "project-private-observed-record"
RECEIPT = "observed_record_evidence"
_MARKER = re.compile(r"^\s*(?:#{1,6}\s*)?(?:(?:original )?(?:instrument|experiment|experimental) (?:record|log)\b"
                     r"(?!\s+(?:is )?(?:missing|unavailable|absent|not\b))|(?:原始)?(?:仪器|实验)记录(?!缺失|不存在|未提供))", re.I)


def bind(plan, intent):
    if "private_zero_objective" not in plan or not private_zero_objective.followup(plan["question"]):
        return
    private = intent.get("private_source") or {}
    plan["observed_record"] = {"intake_sha256": intent["request_sha256"], "manifest_sha256": private.get("manifest_sha256"),
                               "method_sha256": private.get("sha256"), "launcher_sha256": intent.get("private_followup_launcher_sha256"),
                               "max_lookups": intent["authorization"].get("max_private_followup_lookups", 0)}


def _stop(status, code, reason):
    return {"status": status, "code": code, "reason": reason, **({"missing_evidence": [reason]} if status == "waiting" else {}),
            **({"incomplete": True} if status == "needs_review" else {})}


def _basis(project, state, zero):
    action = next((a for a in state["actions"] if a["id"] == zero["group_action_id"]
                   and a["status"] == "completed" and a["command"] == grouped.TOOL_ID), None)
    require(action is not None, "EVIDENCE_CHANGED", "The observed group requires its completed original action.")
    obs = next(o for o in action["observations"] if o["kind"] == "grouped_quality_profile")
    col = next(c for c in obs["summary"]["numeric_columns"] if c["name"] == zero["field"])
    ranked = col["concentration"]["zero"]["top_groups"]
    require(zero["zero_count"] == col["totals"]["zero"] and zero["unassigned_zero_count"] == 0 and ranked,
            "EVIDENCE_CHANGED", "The grouped zeros must reconcile to the audited CSV.")
    basis = {"action_id": action["id"], "result_sha256": action["result_sha256"], "observation_sha256": fingerprint(obs),
             "csv_sha256": zero["csv_sha256"], "field": zero["field"], "group_column": zero["group_column"],
             "top_groups": ranked, "affected_group_count": col["concentration"]["zero"]["affected_groups"]}
    if len(ranked) > 1 and ranked[0]["count"] == ranked[1]["count"]:
        return basis, None
    packet = project._source(state)
    spec, _, (header, rows, _) = tabular._checked(packet)
    require(packet["source"]["sha256"] == zero["csv_sha256"] and spec["group_columns"] == [zero["group_column"]],
            "EVIDENCE_CHANGED", "The group coordinate must come from the registered CSV.")
    index = header.index(zero["group_column"])
    labels = {row[index] for row, _ in rows if "group-" + fingerprint([row[index]]) == ranked[0]["group_id"]}
    require(len(labels) == 1, "EVIDENCE_CHANGED", "The native group identifier could not be resolved to the original CSV.")
    label = next(iter(labels))
    return {**basis, "group_id": ranked[0]["group_id"], "zero_count": ranked[0]["count"]}, label


def _corpus(manager, plan):
    from . import workbench_research_start as intake
    folder = intake._input_folder(manager, plan["intake_sha256"])
    saved = parse_json(_read_file(safe_path(folder / notes.FOLDER / "receipt.json"), 8192), maximum=8192, code="EVIDENCE_CHANGED")
    require(collection.valid(saved) and saved["manifest_sha256"] == plan["manifest_sha256"]
            and saved["status"] == "selected" and saved["sha256"] == plan["method_sha256"],
            "EVIDENCE_CHANGED", "The original method and record collection changed.")
    docs = [notes.Attachment(row["file_name"], collection.original(folder, saved, row["sha256"]), None, None)
            for row in saved["documents"] if row["sha256"] != plan["method_sha256"]]
    return folder, docs, collection._candidates(docs)


def _anchor(text, column, label):
    # Only a record's declared coordinate can identify it. A mention of another lot in prose cannot.
    if not _MARKER.search(text):
        return False
    heading = (r"(?:^|[.!?。！？;；]\s+|[\r\n]+)\s*(?:#{1,6}\s*)?"
               r"(?:(?:instrument|experiment|experimental) (?:record|log)(?: for)?[ \t:：-]+|(?:仪器|实验)记录[ \t:：-]+)?")
    field = re.escape(column) + r"(?:[ \t]*[:=：][ \t]*|[ \t]+)"
    value = r"([^\r\n,，;；。]{1,100}?)(?=[ \t]*(?:[,，;；。\r\n]|\.(?:\s|$)|$))"
    declared = {match[1].strip() for match in re.finditer(heading + field + value, text, re.I)}
    return declared == {label}


def _resolve(native, candidates, column, label):
    matching = {path for path, (content, _) in candidates.items() if _anchor(content.decode(), column, label)}
    rows = [{**hit, "matches_observed_group": hit["uri"].removeprefix("oks://") in matching} for hit in native["hits"]]
    qualified = [hit for hit in rows if hit["matches_observed_group"]]
    code = ("PRIVATE_RECORD_AMBIGUOUS" if len(matching) > 1 else
            "PRIVATE_RECORD_SELECTED" if len(qualified) == 1 else "PRIVATE_RECORD_NOT_FOUND")
    inventory = {}
    for path, (_, span) in candidates.items():
        digest = span.get("document_sha256")
        if digest is None:
            continue
        entry = inventory.setdefault(digest, {"document_sha256": digest, "passages": 0, "eligible_passages": 0, "best_native_rank": None})
        entry["passages"] += 1
        entry["eligible_passages"] += path in matching
    for hit in rows:
        entry = inventory.get(hit.get("document_sha256"))
        if entry is not None and entry["best_native_rank"] is None:
            entry["best_native_rank"] = hit["rank"]
    return {"code": code, "eligible_count": len(matching), "candidates": list(inventory.values()), "hits": rows,
            "selected": qualified[0] if code == "PRIVATE_RECORD_SELECTED" else None}


def _upload(docs, selected):
    doc = next((d for d in docs if notes._sha(d.raw) == selected["document_sha256"]), None)
    require(doc is not None, "EVIDENCE_CHANGED", "The selected record is outside the original collection.")
    attached = notes.parse_attachment({**doc.wire(), "locator": selected["locator"]}, native_lines=True)
    require(notes._sha(attached.excerpt) == selected["selection_sha256"]
            and doc.raw[selected["start_byte"]:selected["end_byte"]] == attached.excerpt,
            "EVIDENCE_CHANGED", "The selected record passage differs from the frozen original bytes.")
    source, selection = attached.evidence()
    source["id"] = selection["id"] = selection["source_id"] = SOURCE
    selection["claim"] = "Read the original instrument record corresponding to the unique group identified by the measured zeros."
    return {"evidence": {"sources": [source], "selections": [selection], "remaining_questions": []}}


@dataclass
class Decision:
    state: dict
    outcome: dict | None
    stop: dict | None = None


def advance(manager, project, state, record, outcome, launcher):
    """Called only after a verified zero-threshold result; no new authorization can enter here."""
    plan = record["research_plan"]["observed_record"]
    zero = outcome["findings"].get("zero_threshold")
    if not zero:
        return Decision(state, outcome)
    detail = {"lookup_count": 0, "max_lookups": plan["max_lookups"], "manifest_sha256": plan["manifest_sha256"],
              "method_source_sha256": plan["method_sha256"], "scope": "original_project_collection"}
    outcome["scope"] = SCOPE
    outcome["findings"]["group_record"] = detail
    if not zero["exceeds"]:
        detail["status"] = "not_required"
        return Decision(state, outcome)
    outcome["status"] = "checkpoint"
    if not zero["grouped"] or zero["unassigned_zero_count"]:
        detail["status"] = "group_evidence_incomplete"
        return Decision(state, outcome)
    basis, label = _basis(project, state, zero)
    detail["basis"] = basis
    def halt(status, code, reason):
        detail["status"] = code
        return Decision(state, outcome, _stop(status, code, reason))
    if label is None:
        return halt("waiting", "PRIVATE_RECORD_GROUP_TIE", "The observed largest zero counts are tied. No unique group identifies a second original.")
    if not (0 < len(label) <= 100 and label.strip() == label and not any(ord(char) < 32 for char in label)):
        return halt("waiting", "PRIVATE_RECORD_GROUP_COORDINATE_REQUIRED", "The observed group label cannot be used as a bounded original-record coordinate.")
    detail["group_label"] = label
    if not plan["max_lookups"]:
        return halt("not_authorized", "PRIVATE_FOLLOWUP_NOT_AUTHORIZED", "The original grant contains no additional project-private lookup.")
    if not plan["manifest_sha256"]:
        return halt("waiting", "PRIVATE_RECORD_COLLECTION_REQUIRED", "Supply the original method and instrument records together in the private collection.")
    saved = record.get("observed_lookup")
    if not saved:
        budget = state["budget"]
        if len(record["steps"]) >= record["body"]["max_actions"]:
            return halt("completed", "ACTION_LIMIT", "The grant has no remaining action for a second original.")
        if (registry.SOURCE not in record["body"]["allowed_methods"] or
                budget["evidence_reads_used"] + budget["evidence_reads_reserved"] >= budget["evidence_read_limit"]):
            return halt("blocked", "PRIVATE_FOLLOWUP_READ_LIMIT", "The original grant has no available second evidence read.")
        if launcher is None or launcher.executable_sha256 != plan["launcher_sha256"]:
            return halt("needs_review", "PRIVATE_FOLLOWUP_LAUNCHER_REQUIRED", "Restore the original approved local OKS launcher before dispatch.")
    folder, docs, candidates = _corpus(manager, plan)
    query = f"instrument record {zero['group_column']} {label}"
    binding = {"query": query, "basis_sha256": fingerprint(basis), "manifest_sha256": plan["manifest_sha256"], "group_label": label}
    spool = safe_path(folder / notes.FOLDER / ("lookup-" + record["intent"]["request_sha256"] + ".json"))
    if not saved:
        launcher._check_executable()
        saved = {"binding": binding, "status": "dispatched"}
        record["observed_lookup"] = saved
        manager._save_batch(record)
        try:
            with TemporaryDirectory(prefix="autoresearch-observed-record-") as temporary:
                _, native = passages.rank_candidates(launcher, Path(temporary), candidates, plan["manifest_sha256"], query)
        except (OSError, notes.ResearchError) as failure:
            native = None
            error = getattr(failure, "code", "PROJECT_PRIVATE_RECALL_FAILED")
        else:
            error = None
        write_bytes_once(spool, canonical({"binding": binding, "native": native, "error": error}).encode())
    require(saved["binding"] == binding, "EVIDENCE_CHANGED", "The second search must retain its original question and observed group.")
    detail.update(lookup_count=1, query=query)
    if not spool.exists():
        return halt("needs_review", "PRIVATE_FOLLOWUP_LOOKUP_UNKNOWN", "The private lookup was dispatched without a durable answer. No repeat is authorized.")
    raw = _read_file(spool, 16384)
    envelope = parse_json(raw, maximum=16384, code="EVIDENCE_CHANGED")
    require(envelope.get("binding") == binding and canonical(envelope).encode() == raw, "EVIDENCE_CHANGED", "The observed search receipt changed.")
    digest = sha256(raw).hexdigest()
    if saved["status"] == "dispatched":
        saved.update(status="returned", result_sha256=digest)
        manager._save_batch(record)
    require(saved.get("result_sha256") == digest, "EVIDENCE_CHANGED", "The saved lookup result changed.")
    native = envelope["native"]
    if envelope.get("error") is not None:
        detail.update(failure_code=envelope["error"], result_sha256=digest)
        return halt("waiting", "PRIVATE_FOLLOWUP_RECALL_FAILED", "The dispatched local search failed. Its lookup allowance was consumed.")
    generic = next((hit for hit in native["hits"] if native.get("uri") == hit["uri"]), {})
    passages.verify_candidates(candidates, plan["manifest_sha256"], {"sha256": plan["manifest_sha256"], "automatic_selection": native, **generic}, query)
    result = _resolve(native, candidates, zero["group_column"], label)
    detail.update(result, result_sha256=digest, candidate_count=len(candidates), query_sha256=native["query_sha256"])
    hit = result["selected"]
    if hit is None:
        reason = ("More than one original passage describes the observed group." if result["code"] == "PRIVATE_RECORD_AMBIGUOUS"
                  else "No verified instrument record for the observed group was recovered from the original collection.")
        return halt("waiting", result["code"], reason)
    evidence = _upload(docs, hit)
    slot = record.get(RECEIPT)
    if not slot or slot["status"] == "prepared":
        state = manager._register_recipe_upload(project, state, record, evidence, RECEIPT, "-observed-record")
        slot = record[RECEIPT]
    action = next((a for a in state["evidence_actions"] if a["status"] == "completed" and a["receipt_snapshot_sha256"] == slot["receipt_sha256"]), None)
    if not action:
        return Decision(state, None)
    observed = next((o for o in action["observations"] if o.get("kind") == "source_observed" and o["selection_id"] == SOURCE), None)
    require(observed is not None and sha256(observed["exact_text"].encode()).hexdigest() == hit["selection_sha256"]
            and any(ref["source_sha256"] == hit["document_sha256"] and ref["locator"] == hit["locator"] for ref in observed["evidence_refs"]),
            "EVIDENCE_CHANGED", "The second read did not extract the original observed-group record.")
    step = next((step for step in record["steps"] if step["status"] == "completed"
                 and step["parent"]["result"]["child"]["id"] == action["id"]), None)
    require(step is not None and step["method_id"] == registry.SOURCE
            and step["parameters"]["receipt_snapshot_sha256"] == slot["receipt_sha256"],
            "EVIDENCE_CHANGED", "The extracted source must match this grant's actual recipe and candidates.")
    decision = step["recipe_decision"]
    detail["method_selection"] = {key: decision[key] for key in ("recipe_id", "context_sha256", "selected_candidate_id",
                                                                 "method_decisions", "candidate_decisions")}
    detail.update(status="original_read", evidence_action_id=action["id"], evidence_result_sha256=action["result_sha256"],
                  exact_text=observed["exact_text"], locator=hit["locator"], source_sha256=hit["document_sha256"])
    outcome["action_ids"] = list(dict.fromkeys([*outcome["action_ids"], action["id"]]))
    outcome["status"] = "answered"
    outcome["limitations"].append("The attached record reports what was documented for the observed group. It does not establish the cause of zero readings.")
    return Decision(state, outcome)
