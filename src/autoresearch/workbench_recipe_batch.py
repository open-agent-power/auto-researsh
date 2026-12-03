"""Select a bounded local study recipe from the live, sealed project candidates."""

from . import method_registry as registry, project_knowledge, workbench_study_plan as study_plan, workbench_prediction_experiment as experiment
from . import grouped_quality_adapter as grouped, tabular_quality_adapter as tabular, workbench_observed_record as observed_record
from . import fairlearn_hmda_adapter, jobshop_adapter, m4_hourly_adapter, matbench_steels_adapter
from .contracts import fingerprint
from .research_recipe import compile_recipe


PRIMARY_RECIPES = {
    tabular.TOOL_ID: "tabular-quality-audit",
    jobshop_adapter.TOOL_ID: "jobshop-availability",
    m4_hourly_adapter.TOOL_ID: "m4-hourly-official-score",
    matbench_steels_adapter.TOOL_ID: "matbench-steels-published-score",
    fairlearn_hmda_adapter.TOOL_ID: "fairlearn-hmda-saved-score",
}
SOURCE_REVIEW = "cited-document-source-review"


def evidence_requirements(state):
    decision = state.get("next_decision") or {}
    return list(dict.fromkeys([*decision.get("next_action", {}).get("required_evidence", []),
                              *decision.get("remaining_questions", [])]))


def usage(steps, state):
    parent_ids = {step["request_id"] for step in steps}
    child_ids = {parent["child_request_id"] for parent in state.get("controller_requests", [])
                 if parent["request_id"] in parent_ids}
    return {label: sum(action["request_id"] in child_ids and action["status"] in ("completed", "failed")
                       for action in state[key])
            for label, key in (("local_tool_calls", "actions"), ("evidence_reads", "evidence_actions"))}


def allowed_sources(record):
    authorized = set(record["body"]["source_receipt_sha256s"])
    inline = record.get("inline_evidence")
    if inline is not None:
        authorized.add(inline["receipt_sha256"])
    followup = record.get(observed_record.RECEIPT)
    if followup is not None and followup["status"] == "registered":
        authorized.add(followup["receipt_sha256"])
    return authorized


def comparison(project, state, body, inline_receipt, *, runtime, deferred_matbench=None):
    """A conservative pairing key for equivalent fresh projects only."""
    scope = body["knowledge_scope"]
    if (state["actions"] or state["evidence_actions"] or state.get("evidence_sources")
            or state.get("controller_requests") or state.get("plan_revisions") or state.get("recipe_revisions")
            or state.get("design_revisions") or state.get("hypothesis_registrations")
            or state.get("tabular_quality_registrations") or (scope and scope["document_id"] is not None)):
        return None
    project._source(state)
    budget = state["budget"]
    pair = {"question": body["question"], "goal": state["registration"]["goal"],
                        "method": registry.primary_id(state), "scope": state["source_scope"],
                        "source_snapshot_sha256": state["source_snapshot_sha256"], "knowledge_scope": scope,
                        "evidence": {key: inline_receipt[key] for key in ("sources", "selections", "remaining_questions")}
                        if inline_receipt else None,
                        "runtime": runtime, "allowed_methods": sorted(body["allowed_methods"]),
                        "max_actions": body["max_actions"],
                        "budget": {key: budget.get(key) for key in ("local_tool_call_limit", "evidence_read_limit",
                                      "fit_limit", "model_requests_allowed", "new_model_requests", "model_requests_reserved",
                                      "fit_attempts_used", "fits_reserved", "local_tool_calls_used", "local_tool_calls_reserved",
                                      "evidence_reads_used", "evidence_reads_reserved")}}
    if deferred_matbench is not None:
        pair["deferred_matbench"] = {key: deferred_matbench[key] for key in ("original_sha256", "companion_sha256")}
    return fingerprint(pair)


def lookup(project, state, record):
    """Use the project index and preserve the exact underlying source identity."""
    body = record["body"]
    scope = body["knowledge_scope"]
    if scope is None or scope["document_id"] is not None:
        return project_knowledge.query(project.root, state, need=body["question"], limit=3, **(scope or {}))
    docs = [action["id"] + ":" + item["selection_id"]
            for action in state["evidence_actions"] if action["status"] == "completed"
            for item in action.get("observations", [])
            if item.get("kind") == "source_observed" and any(ref.get("source_sha256") == scope["source_sha256"]
                                                          for ref in item["evidence_refs"])]
    hits = [hit for doc in docs for hit in project_knowledge.query(project.root, state, need=body["question"], limit=3,
            document_id=doc, source_sha256=scope["source_sha256"])["evidence"]]
    return {"need": body["question"], "source_scope": scope, "evidence": hits[:3],
            "omitted_hits": max(0, len(hits) - 3), "scientific_validation": False}


def step_choice(state, record, context):
    body = record["body"]
    primary = registry.primary_id(state)
    source = registry.source_id(state)
    scope = body["knowledge_scope"]
    allowed_receipts = allowed_sources(record)
    sources = {row["receipt_snapshot_sha256"]: row for row in state.get("evidence_sources", [])}
    if scope:
        allowed_receipts = {digest for digest in allowed_receipts if scope["document_id"] is None
                            and {s["sha256"] for s in sources[digest]["source_metadata"]} == {scope["source_sha256"]}}
    first_analysis = next((action for action in state["actions"] if action["command"] == primary
                           and action["status"] == "completed"), None)
    if (first_analysis is not None and record.get("research_plan", {}).get("scope") == study_plan.tabular_choice.SCOPE
            and not any(action["command"] == registry.NUMERIC and action["status"] == "completed" for action in state["actions"])):
        return study_plan.tabular_choice.choose(state, record, context, first_analysis)
    following = None
    if first_analysis is not None and "research_plan" in record and body["mode"] == "adaptive":
        following = (experiment.choose_step(state, record, context) if experiment.is_active(state)
                     else study_plan.next_check(state, record, context, allowed_receipts))
    if first_analysis is not None and record.get("research_plan", {}).get("fixed_protocol") == study_plan.UCI_FIXED_PROTOCOL:
        if not any(action["command"] == registry.NUMERIC and action["status"] == "completed" for action in state["actions"]):
            following = (registry.NUMERIC, "tabular-numeric-association",
                         "The fixed UCI protocol measures Pearson correlation after the mandatory audit.")
        else:
            following = (source, SOURCE_REVIEW,
                         "The fixed UCI protocol reads the authorized originals after the Pearson calculation.")
    if (first_analysis is not None and body["mode"] == "fixed"
            and record.get("research_plan", {}).get("scope") == study_plan.tabular_choice.FIXED_SCOPE
            and any(action["command"] == grouped.TOOL_ID and action["status"] == "completed" for action in state["actions"])):
        following = (registry.NUMERIC, "tabular-numeric-association",
                     "The fixed workflow measures the association after its scheduled grouped missingness review.")
    followup = record.get(observed_record.RECEIPT)
    if followup and followup["status"] == "registered":
        allowed_receipts = {followup["receipt_sha256"]}
        following = registry.SOURCE, SOURCE_REVIEW, "Read the original record identified by the observed grouped zero counts and the second project-only OKS lookup."
    if first_analysis is None:
        wanted = primary
        recipe_id = PRIMARY_RECIPES[primary]
        private_recipe = record.get("research_plan", {}).get("private_recipe")
        reason = ("Start by auditing the sealed table as required by the reviewed local OKS recipe selection. " + private_recipe["reason"]
                  if private_recipe else "The source packet and project's registered evaluation identify the initial analysis.")
    elif following is not None:
        if isinstance(following, dict):
            return None, following
        wanted, recipe_id, reason = following
    elif body["mode"] == "fixed" and primary == tabular.TOOL_ID and not any(
            a["command"] == grouped.TOOL_ID and a["status"] == "completed" for a in state["actions"]):
        wanted = grouped.TOOL_ID
        recipe_id = "tabular-group-first"
        reason = "The fixed workflow requests the predefined grouped review after its initial audit."
    elif (body["mode"] == "adaptive" and primary == tabular.TOOL_ID
          and scope is None and body.get("evidence") is None and not allowed_receipts
          and grouped.TOOL_ID in body["allowed_methods"]
          and context["baseline_decision"]["next_action"].get("method_id") == grouped.TOOL_ID):
        wanted = grouped.TOOL_ID
        recipe_id = "tabular-group-first"
        reason = context["baseline_decision"]["reason"]
    elif body["mode"] == "adaptive" and primary == jobshop_adapter.TOOL_ID and any(
            candidate["method_id"] == registry.JOBSHOP_FOLLOWUP for candidate in context["candidates"]):
        wanted = registry.JOBSHOP_FOLLOWUP
        recipe_id = "jobshop-observation-continuation"
        reason = "An extracted observation matches the latest schedule and permits its follow-up."
    else:
        wanted = source
        recipe_id = SOURCE_REVIEW
        reason = (first_analysis.get("next_decision") or {}).get("reason") or (
            "The initial result requests an original source to address its recorded evidence gap.")
    condition = next((item for item in context["conditions"] if item["method_id"] == wanted), {})
    if wanted not in body["allowed_methods"]:
        return None, {"status": "not_authorized", "code": "NOT_AUTHORIZED", "reason": "The planned method was outside the authorized tools."}
    candidate = next((item for item in context["candidates"] if item["method_id"] == wanted
                      and (wanted != source or item["parameters"].get("receipt_snapshot_sha256") in allowed_receipts)), None)
    if candidate is None:
        if "BUDGET_EXHAUSTED" in condition.get("execution_blockers", []):
            return None, {"status": "blocked", "code": "BUDGET_EXHAUSTED", "reason": "The project allowance for the planned action is exhausted."}
        missing = evidence_requirements(state) or condition.get("missing_information", [])
        if wanted == source:
            if scope and scope["document_id"] is not None and record["knowledge"]["evidence"]:
                return None, {"status": "waiting", "code": "SOURCE_ALREADY_EXTRACTED",
                              "reason": "The selected extraction is already available for review; no redundant read was authorized.",
                              "missing_evidence": missing}
            gap = ("An authorized project receipt with exact selections from original SHA-256 " + scope["source_sha256"]
                   if scope else "An authorized project receipt containing the original source and exact selections.")
            return None, {"status": "waiting", "code": "MISSING_EVIDENCE", "reason": "The result requires original evidence before another action.",
                          "missing_evidence": [gap, *missing]}
        return None, {"status": "waiting", "code": "CONDITION_NOT_MET", "reason": "The selected recipe has no eligible action for the saved result.",
                      "missing_evidence": missing}
    recipe = {"schema_version": "research-recipe-v2", "id": recipe_id, "version": 1, "question": body["question"],
              "scope_match": {key: context["domain_scope"][key] for key in ("domain", "contract")},
              "need": "next_check", "candidate_id": candidate["id"], "on_no_match": "wait",
              "ordered_methods": [{key: candidate[key] for key in ("method_id", "evaluation_ref")}]}
    return {"decision": compile_recipe(recipe, context), "reason": reason}, None
