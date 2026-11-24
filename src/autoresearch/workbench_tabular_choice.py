"""Rank reviewed, equally priced table checks from a committed quality observation."""
import re

from . import grouped_quality_adapter as grouped, method_registry as registry
from .contracts import fingerprint
from .research_recipe import compile_recipe, match_method_card


POLICY = "tabular-observed-coverage-v1"
SCOPE = "captured_tabular_followup_priority"
FIXED_SCOPE = "captured_tabular_fixed_group_then_association"
METHODS = (grouped.TOOL_ID, registry.NUMERIC)
COST = {"local_tool_calls": 1, "evidence_reads": 0, "estimator_fits": 0}
QUESTION = re.compile(
    r"are the two measured values related (?:in|on) this (?:captured |frozen )?table\?\s*"
    r"check (?:the )?data quality first and investigate missing values if they could limit the comparison[.]?"
    r"|这份(?:封存)?表里(?:的)?两项测量值有(?:关联|关系)吗[？?]\s*"
    r"先核查数据质量[，,]\s*如果缺失值可能影响比较[，,]\s*先定位缺失值[。]?", re.I)


def _card(card_id, method, evaluation, rationale, requires, observation, investigation):
    return {"schema_version": "research-method-card-v1", "id": card_id, "version": 1,
            "scope_match": {"domain": "data", "contract": "tabular-quality-v1"},
            "question": "Which eligible check can address more recorded rows after the quality audit?",
            "rationale": rationale, "evaluation": "Bounded descriptive evaluation over retained physical table rows.",
            "method_refs": [{"method_id": method, "evaluation_ref": evaluation}],
            "applicability": {"requires": [requires], "not_applicable": ["The bound audit or method is unavailable."],
                              "uncertain": ["The table does not establish causal effects or source independence."]},
            "feedback_branches": [{"id": "compare-coverage-after-audit", "observed": observation,
                                   "suggested_next": investigation, "evidence_required": ["The committed table-quality profile."]}],
            "sources": [{"id": evaluation, "url": "urn:autoresearch:evaluation:" + evaluation,
                         "locator": evaluation, "note": "Installed Workbench method and evaluation pairing."}]}


_CARDS = {
    grouped.TOOL_ID: _card("tabular-group-first", grouped.TOOL_ID, "grouped-quality-profile-v1",
                          "Localize unusable values against the observed groups.", "At least two observed groups and an affected row.",
                          "The audit found values that cannot support the comparison.", "Read the grouped quality profile."),
    registry.NUMERIC: _card("tabular-numeric-association", registry.NUMERIC, "numeric-association-v1",
                            "Compare the two measured columns descriptively with pairwise finite observations.",
                            "Two numeric columns with different finite values and at least three guaranteed pairs.",
                            "Both columns retain usable finite observations.", "Measure the captured pairwise association."),
}


def requested(question):
    return QUESTION.fullmatch(question) is not None


def _coverage(scope, profile):
    rows = profile["rows"]
    columns = {column["name"]: column for column in profile["numeric_columns"]}
    target = scope.get("target_column")
    if not rows or len(columns) != 2 or target not in columns:
        return None, {}, "Provide exactly two measured numeric columns and designate the outcome column."
    predictor = next(name for name in columns if name != target)
    first, second = columns[target], columns[predictor]
    target_finite, predictor_finite = first["counts"]["finite"], second["counts"]["finite"]
    group = profile["group_columns"]
    unpaired = max(rows - target_finite, rows - predictor_finite)
    grouped_lower = max(0, unpaired - (group["incomplete_group_rows"] or 0)) if (group["group_count"] or 0) >= 2 else 0
    paired_lower = max(0, target_finite + predictor_finite - rows)
    evidence = {"rows": rows, "target": target, "predictor": predictor, "target_finite": target_finite,
                "predictor_finite": predictor_finite, "groups": list(scope["group_columns"]),
                "observed_group_count": group["group_count"], "incomplete_group_rows": group["incomplete_group_rows"]}
    numeric_ready = paired_lower >= 3 and first["min"] != first["max"] and second["min"] != second["max"]
    measures = {grouped.TOOL_ID: {"numerator": grouped_lower, "denominator": rows,
                                  "basis": "minimum_grouped_rows_with_an_unusable_value", "ready": grouped_lower > 0},
                registry.NUMERIC: {"numerator": paired_lower, "denominator": rows,
                                   "basis": "minimum_rows_with_both_numeric_values_finite", "ready": numeric_ready}}
    return evidence, measures, None


def choose(state, record, context, first):
    observation = next(item for item in first["observations"] if item["kind"] == "tabular_quality_audit")
    evidence, measures, gap = _coverage(state["source_scope"], observation["profile"])
    plan = record["research_plan"]
    recalled = plan.get("private_adaptive_cards")
    candidates = []
    eligible = []
    for method in METHODS:
        card = _CARDS.get(method)
        if card is None:
            candidates.append({"method_id": method, "status": "blocked", "reasons": ["REVIEWED_CARD_MISSING"]})
            continue
        recovered = match_method_card(card, context)
        checks = recovered["method_matches"][0]
        host = checks["host_conditions"][0] if checks["host_conditions"] else {}
        blockers = list(host.get("execution_blockers", []))
        exact_hit = next((hit for hit in recalled if hit["id"] == card["id"]), None) if recalled is not None else None
        if recalled is not None:
            if exact_hit is None:
                blockers.append("PRIVATE_OKS_CARD_NOT_RECALLED")
            elif exact_hit["verdict"] != "applicable":
                blockers.append("PRIVATE_OKS_CARD_NOT_APPLICABLE")
        if len(checks["matching_candidate_ids"]) != 1:
            blockers.append("NO_UNIQUE_REVIEWED_HOST_CANDIDATE")
        if method not in record["body"]["allowed_methods"]:
            blockers.append("METHOD_NOT_AUTHORIZED")
        if host.get("budget_cost") != COST:
            blockers.append("COST_SCOPE_MISMATCH")
        rate = measures.get(method)
        if rate is None or not rate["ready"]:
            blockers.append("AUDIT_COVERAGE_INSUFFICIENT")
        row = {"method_id": method, "evaluation_ref": card["method_refs"][0]["evaluation_ref"],
               "card_id": card["id"], "card_sha256": fingerprint(card), "card_status": recovered["status"],
               "host_candidate_ids": checks["matching_candidate_ids"], "budget_cost": host.get("budget_cost"),
               "coverage": {key: val for key, val in rate.items() if key != "ready"} if rate else None,
               "status": "blocked" if blockers else "eligible", "reasons": blockers}
        if exact_hit:
            row["private_oks_hit"] = {key: exact_hit[key] for key in ("rank", "uri", "card_sha256", "verdict")}
        candidates.append(row)
        if not blockers:
            eligible.append(row)
    eligible.sort(key=lambda row: -row["coverage"]["numerator"])
    tie = len(eligible) > 1 and eligible[0]["coverage"]["numerator"] == eligible[1]["coverage"]["numerator"]
    selected = eligible[0] if eligible and not tie else None
    for item in eligible:
        chosen = item is selected
        item["status"] = "selected" if chosen else "not_selected"
        item["reasons"] = ["EQUAL_OBSERVED_COVERAGE" if tie else "HIGHEST_OBSERVED_COVERAGE" if chosen else "LOWER_OBSERVED_COVERAGE"]
    audit = {"action_id": first["id"], "result_sha256": first["result_sha256"],
             "source_snapshot_sha256": context["source_snapshot_sha256"], "citation": observation["evidence_refs"][0]}
    proof = {"schema_version": "workbench-method-selection-v1", "policy": POLICY, "scope": SCOPE,
             "card_lookup": "project_private_oks" if recalled is not None else "installed_reviewed_method_cards",
             "context_sha256": context["context_sha256"],
             "candidate_budget": COST,
             "audit": audit, "observations": evidence, "candidates": candidates,
             "chosen_method_id": selected["method_id"] if selected else None,
             "limitations": ["Priority compares lower bounds on rows each check can address. It does not measure scientific information gain or establish an association."]}
    if recalled is not None:
        proof["private_oks_receipt_sha256"] = plan["private_recipe"]["receipt_sha256"]
    if selected is None:
        reason = gap or ("The two candidates have equal conservative coverage. Additional recorded evidence is needed to prioritize them."
                         if tie else "The audit did not leave an eligible, authorized reviewed follow-up for these recorded columns.")
        return None, {"status": "waiting", "code": "METHOD_SELECTION_WAITING", "reason": reason,
                      "missing_evidence": [reason], "outcome": {"schema_version": "workbench-study-outcome-v1",
                      "status": "selection_waiting", "scope": SCOPE, "action_ids": [first["id"]],
                      "findings": {"method_selection": proof}, "limitations": proof["limitations"]}}
    count, rows = selected["coverage"]["numerator"], selected["coverage"]["denominator"]
    reason = (f"The committed audit supports at least {count} of {rows} captured rows for this check; "
              "it has the highest available conservative coverage in the authorized card match.")
    recipe = {"schema_version": "research-recipe-v1", "id": POLICY, "version": 1, "question": record["body"]["question"],
              "scope_match": {key: context["domain_scope"][key] for key in ("domain", "contract")}, "need": "next_check",
              "on_no_match": "wait", "ordered_methods": [{key: row[key] for key in ("method_id", "evaluation_ref")} for row in eligible]}
    return {"decision": compile_recipe(recipe, context), "reason": reason, "selection_evaluation": proof}, None
