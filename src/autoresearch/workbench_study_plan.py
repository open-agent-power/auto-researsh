"""Evidence-driven decisions for a longer native study on a reviewed source."""

import copy
import re

from . import fairlearn_hmda_catalog as fairlearn, jobshop_catalog as jobshop

from . import grouped_quality_adapter as grouped, method_registry as registry, tabular_quality_adapter as tabular
from hashlib import sha256
from .contracts import fingerprint
from . import project_private_oks, uci_topic_discovery
from . import project_design, project_private_csv_oks, workbench_prediction_experiment as prediction
from . import workbench_private_csv as private_csv, workbench_source_protocol as protocol, private_zero_objective as zero_objective
from . import private_csv_screening as screening, workbench_tabular_choice as tabular_choice


UCI_FIXED_PROTOCOL = "uci-audit-pearson-original-v1"


_GROUP = re.compile(r"\b(?:groups?|grouped|grouping|batches|batch|concentrat\w*)\b|分组|组别|批次|集中", re.I)
_ASSOCIATION = re.compile(r"\b(?:correlat\w*|associations?|pearson)\b|相关|关联", re.I)
# Certify only questions whose *entire* objective can be checked by the two registered observations.
# Other phrasings can still run all the relevant checks and return a checkpoint.
_CATALOG_CONTEXT = re.compile(r"\b(?:in|of|from) (?:the )?(?:20\d{2} )?(?:govinfo )?(?:cfr |code of federal regulations )?"
                              r"title \d+[, ]+(?:vol(?:ume)?\.? )\d+(?: xml)?", re.I)
_HEADING_CLAUSE = re.compile(r"(?:is section (?:marked |listed as )?reserved|"
                             r"(?:what is|verify|confirm|check|find) (?:the )?(?:original |recorded |official )?heading (?:of|for) section|"
                             r"(?:verify|confirm|check) (?:that |whether )?section is (?:marked )?reserved|what heading does section (?:show|carry)|"
                             r"does section carry a reserved heading)")
_GROUP_CLAUSE = re.compile(r"(?:where do|in which (?:recorded )?groups do) (?:the )?(?:direct )?paragraph counts? zeros "
                           r"concentrate(?: (?:in|by|among) (?:the )?(?:pinned volume s |volume s )?(?:recorded )?group labels)?|"
                           r"in which (?:recorded )?groups? are zero (?:direct )?paragraph counts? concentrated")
_ZH_HEADING = re.compile(r"(?:请)?(?:(?:核对|核实|验证|确认)?(?:第)?section(?:条)?(?:的原文标题|的标题)?"
                         r"(?:是否|是不是)(?:标(?:为|记为|注为))?(?:reserved|保留(?:条款)?)|(?:第)?section(?:条)?的(?:原文)?标题是什么)")
_ZH_GROUP = re.compile(r"(?:直接)?段落计数为(?:零|0)的(?:条目|章节|记录)?(?:在(?:本卷)?(?:记录的)?组别标签中)?"
                       r"(?:集中|分布)在(?:哪些|哪几个)(?:记录的)?(?:组别标签|分组|组别|组)")
_ZERO = re.compile(r"\bzeros?\b|零值|零计数", re.I)


def _structural_scope(question, source):
    if not source or not source.get("section"):
        return False
    normalized = _CATALOG_CONTEXT.sub(" ", question.lower())
    if source.get("archive_url", "").endswith("/2025/title-17/CFR-2025-title17-vol1.xml"):
        normalized = re.sub(r"\b17\s*c\.?f\.?r\.?\s+(?=§|section)", "", normalized)
    normalized, count = re.subn(r"(?:§+\s*|\b(?:section|sec\.)\s+)" + re.escape(source["section"]) + r"(?!\d|\.\d)",
                                 "section", normalized)
    normalized, chinese_count = re.subn(r"第\s*" + re.escape(source["section"]) + r"\s*条", "section", normalized)
    if count + chinese_count != 1:
        return False
    if re.search(r"[\u3400-\u9fff]", normalized):
        normalized = re.sub(r"\s+", "", normalized)
        archive = re.search(r"/CFR/(\d{4})/title-(\d+)/CFR-\1-title\2-vol(\d+)\.xml$", source.get("archive_url", ""))
        if archive:
            year, title, volume = archive.groups()
            normalized = re.sub(rf"(?:在|按|根据)?{year}年(?:版)?govinfo(?:的)?cfr第{title}篇第{volume}卷(?:xml)?(?:中|里)?[，,：:]?",
                                "", normalized)
        clauses = re.split(r"(?:[，,]?(?:并(?:且)?|以及)|[，,？?])", normalized.strip("。？?，,"))
        clauses = [c for c in clauses if c]
        return bool(clauses and _ZH_HEADING.fullmatch(clauses[0]) and
                    (len(clauses) == 1 or (len(clauses) == 2 and _ZH_GROUP.fullmatch(clauses[1]))))
    normalized = re.sub(r"[^\w]+", " ", normalized).strip()
    clauses = normalized.split(" and ")
    return bool(_HEADING_CLAUSE.fullmatch(clauses[0]) and
                (len(clauses) == 1 or (len(clauses) == 2 and _GROUP_CLAUSE.fullmatch(clauses[1]))))


_CONDITIONAL_QUALITY = re.compile(
    r"(?:(?P<intro>[^.?!;]+)\?\s*)?if (?P<condition>[^,.!?;]+),\s*"
    r"(?P<group>[^.?!;,]+)[.;,]\s*otherwise (?P<association>[^.?!;]+)[.?!]?", re.I)


def conditional_quality(body, state):
    """Recognize the explicit, exclusive branches that the captured schema can answer."""
    scope = state["source_scope"]
    columns = scope.get("numeric_columns", [])
    groups = scope.get("group_columns", [])
    if (body["mode"] != "adaptive" or body.get("max_actions", 0) < 2 or registry.primary_id(state) != tabular.TOOL_ID
            or body.get("evidence") or body.get("knowledge_scope") or body.get("source_receipt_sha256s")
            or len(columns) != 2 or len(groups) != 1 or scope.get("target_column") not in columns):
        return None
    match = _CONDITIONAL_QUALITY.fullmatch(body["question"].strip())
    if match is None:
        return None
    condition, group, association = (private_csv._key(match[key]) for key in ("condition", "group", "association"))
    first, second = map(private_csv._key, columns)
    if intro := match["intro"]:
        pair = rf"(?:{re.escape(first)} and {re.escape(second)}|{re.escape(second)} and {re.escape(first)})"
        if not re.fullmatch(rf"are {pair} associated(?: in this (?:captured |sealed )?table)?", private_csv._key(intro)):
            return None
    if not re.fullmatch(r"(?:estimate|calculate|compute|report) (?:their |the )?(?:pearson (?:correlation(?: coefficient)?|r)|association)", association):
        return None
    group_name = re.escape(private_csv._key(groups[0]))
    for column in columns:
        field = re.escape(private_csv._key(column))
        if re.fullmatch(rf"(?:{field} values are missing|missing {field}(?: values)?(?: occur)?)", condition):
            event, kinds = "missing", ["empty", "declared_missing"]
        elif re.fullmatch(rf"(?:zero {field}(?: values)?(?: occur)?|{field} values are zero)", condition):
            event, kinds = "zero", ["zero"]
        else:
            continue
        if re.fullmatch(rf"(?:profile groups|(?:first )?investigate how the {event} values concentrate by {group_name} groups)", group):
            return {"column": column, "group_column": groups[0], "events": kinds, "pair": columns}
    return None


def create(body, state, library, private=None):
    question = body["question"]
    primary = registry.primary_id(state)
    source = (library or {}).get("source")
    if library is None and private is None and (conditional := conditional_quality(body, state)):
        return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": "conditional_group_or_pearson", "conditional_quality": conditional,
                "pearson_pair": conditional["pair"], "checks": [primary, grouped.TOOL_ID, registry.NUMERIC],
                "group_requested": False, "verify_source": False, "catalog_source": None,
                "source_snapshot_sha256": state["source_snapshot_sha256"]}
    if (library or {}).get("schema_version") == fairlearn.SCHEMA:
        objective = fairlearn.bounded.objective(question) if not private else None
        return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": fairlearn.SCOPE, "verify_source": True, "catalog_source": source,
                **({"holdout_objective": objective} if objective else {}),
                "checks": [primary, registry.SOURCE], "source_snapshot_sha256": state["source_snapshot_sha256"]}
    uci_library = (library or {}).get("schema_version") == uci_topic_discovery.SCHEMA
    if (library or {}).get("schema_version") == jobshop.SCHEMA:
        return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": jobshop.SCOPE, "verify_source": True, "catalog_source": source,
                "checks": [primary, registry.SOURCE], "source_snapshot_sha256": state["source_snapshot_sha256"]}
    inferred = library.get("method_selection") if uci_library else None
    group_requested = primary == tabular.TOOL_ID and inferred is None and bool(_GROUP.search(question))
    association_requested = primary == tabular.TOOL_ID and bool(inferred or _ASSOCIATION.search(question))
    verify_source = bool(library or body["evidence"] or body["knowledge_scope"] or body["source_receipt_sha256s"])
    private_gap = None
    if private and private.get("status") == "waiting":
        original = repr(private["file_name"]) if private.get("file_name") else "the retained private originals"
        private_gap = {"code": private["automatic_selection"]["code"], "source_sha256": private["sha256"],
                       "reason": f"Project-private search did not identify a unique relevant passage in {original}. Supply the exact passage."}
    design = project_design.current(state)
    if design and design["resource"]["id"] == "workbench-ridge-validation-v1" and body["mode"] == "adaptive":
        plan = {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": "out_of_fold_ridge_validation", "design_ref": design["request_id"],
                "checks": [primary] + [project_design.CHECK_METHODS[check] for check in design["resource"]["checks"]]
                          + ([registry.SOURCE] if verify_source else []),
                "verify_source": verify_source, "source_snapshot_sha256": state["source_snapshot_sha256"]}
        objective = prediction.bounded_objective(design)
        if objective:
            plan["objective"] = objective
        if private_gap:
            plan["private_gap"] = private_gap
        return plan
    if primary == tabular.TOOL_ID and private is None and not verify_source and tabular_choice.requested(question):
        adaptive = body["mode"] == "adaptive"
        return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": tabular_choice.SCOPE if adaptive else tabular_choice.FIXED_SCOPE,
                "group_requested": False, "association_requested": True, "verify_source": False,
                "catalog_source": None, "checks": [primary, *tabular_choice.METHODS],
                **({"selection_policy": tabular_choice.POLICY} if adaptive else {}),
                "source_snapshot_sha256": state["source_snapshot_sha256"]}
    base_question, rule = protocol.request(question, private) if primary == tabular.TOOL_ID else (question, None)
    if private_gap:
        rule = None
    heading_goal = _structural_scope(base_question, source) or bool((library or {}).get("heading_collection", {}).get("unique_heading_words"))
    fixed_tabular = body["mode"] == "fixed" and primary == tabular.TOOL_ID
    match_pair = uci_topic_discovery.question_pair if inferred or (uci_library and fixed_tabular) else private_csv.pearson_pair
    pair = match_pair(question, state["source_scope"].get("numeric_columns", [])) if association_requested else None
    pair = pair if pair and state["source_scope"]["target_column"] in pair else None
    mixed_uci = private is not None and uci_library
    private_passage = mixed_uci and private.get("selection_sha256") is not None
    fixed_uci_pair = bool(fixed_tabular and uci_library and private is None and pair
                          and state["source_scope"].get("group_columns") == [])
    if fixed_uci_pair:
        group_requested = False
    checks = [primary]
    if group_requested or (fixed_tabular and not fixed_uci_pair):
        checks.append(grouped.TOOL_ID)
    if association_requested and (not fixed_tabular or fixed_uci_pair):
        checks.append(registry.NUMERIC)
    if verify_source:
        checks.append(registry.SOURCE)
    return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
            "scope": "govinfo_heading_and_observed_counts" if heading_goal else "captured_pearson_pair" if pair else "reviewed_research_checks",
            **({"pearson_pair": pair} if pair else {}),
            **({"uci_public_originals": True} if mixed_uci or inferred or fixed_uci_pair else {}),
            **({"fixed_protocol": UCI_FIXED_PROTOCOL} if fixed_uci_pair else {}),
            **({"method_selection": inferred} if inferred else {}),
            **({"uci_private_passage": {key: private[key] for key in ("sha256", "locator", "selection_sha256")}} if private_passage else {}),
            **({"source_protocol": rule} if rule else {}),
            **({"private_gap": private_gap} if private_gap else {}),
            "group_requested": group_requested, "association_requested": association_requested,
            "verify_source": verify_source, "catalog_source": source,
            "checks": checks,
            "source_snapshot_sha256": state["source_snapshot_sha256"]}


def _completed(state, method):
    return next((a for a in state["actions"] if a["command"] == method and a["status"] == "completed"), None)


def bind_private_recipe(plan, receipt, profile):
    if not project_private_csv_oks.is_candidate_receipt(receipt):
        return
    selection = receipt["selection"]
    plan["private_recipe"] = {**selection, "receipt_sha256": receipt["receipt_sha256"]}
    if selection["selected"] == selection["requested"] == project_private_csv_oks.RECIPE_ID:
        zero_objective.bind(plan, profile)
    if project_private_csv_oks.is_screening_receipt(receipt):
        if selection["selected"] == screening.RECIPE:
            contract = profile["pearson_screening"]
            checks = [plan["primary"], registry.NUMERIC]
            if contract["comparison_basis"] == screening.COMMON_BASIS:
                checks.append(registry.COMMON_NUMERIC)
            plan.update(scope=screening.SCOPE, pearson_screening=contract,
                        association_requested=True, group_requested=False, checks=checks)
        else:
            plan.update(scope="private_csv_audit_checkpoint", association_requested=False, verify_source=False,
                        checks=[plan["primary"]])
        return
    if project_private_csv_oks.is_adaptive_receipt(receipt):
        plan.update(scope=tabular_choice.SCOPE, selection_policy=tabular_choice.POLICY, group_requested=False,
                    association_requested=True, private_adaptive_cards=receipt["candidates"],
                    checks=[plan["primary"], *tabular_choice.METHODS, *([registry.SOURCE] if plan["verify_source"] else [])])
        return
    if selection["requested"] == project_private_csv_oks.RIDGE_DESIGN:
        _, textual_gaps = private_csv._roles(plan["question"], profile["header"])
        plan["private_role_clarification"] = bool(textual_gaps)
    if selection["selected"] != project_private_csv_oks.RIDGE_DESIGN:
        plan["group_requested"] = False
        plan["checks"] = [method for method in plan["checks"] if method != grouped.TOOL_ID]
    if selection["selected"] == project_private_csv_oks.RECIPE_ID and selection["selected"] != selection["requested"]:
        # The actually recalled fallback card only warrants the original audit.
        plan.update(scope="private_csv_audit_checkpoint", association_requested=False, verify_source=False, checks=[plan["primary"]])
        plan.pop("pearson_pair", None)


def private_recipe_stop(state, record, receipts):
    plan = record.get("research_plan", {})
    selection = plan.get("private_recipe")
    if selection is None or selection["selected"] == selection["requested"] \
            or ("private_adaptive_cards" in plan and selection["selected"] == project_private_csv_oks.RECIPE_ID):
        return None
    audited = _completed(state, plan["primary"])
    if selection["selected"] is not None and audited is None:
        return None
    needs_roles = audited and plan.get("private_role_clarification")
    code = "PRIVATE_CSV_INPUT_REQUIRED" if needs_roles else "PRIVATE_CSV_RECIPE_REQUIRED"
    reason = ("The original CSV audit is saved. The requested analysis still needs an applicable local recipe."
              if audited else "The local project has no verified applicable recipe. No research tool has been run.")
    if audited:
        record["outcome"] = assessment(state, record, receipts)
    return {"status": "waiting", "code": code, "reason": reason, "missing_evidence": selection["missing_evidence"]}


def _audit(state, plan):
    first = _completed(state, plan["primary"])
    return next((obs for obs in first["observations"] if obs.get("kind") == "tabular_quality_audit"), {}) if first else {}


def _has_group_event(audit, question):
    columns = audit.get("profile", {}).get("numeric_columns", [])
    words = " " + re.sub(r"[\W_]+", " ", question.casefold()).strip() + " "
    words = re.sub(r"\bcounts\b", "count", words)
    named = [col for col in columns if " " + re.sub(r"[\W_]+", " ", col["name"].casefold()) + " " in words]
    if "段落计数" in question:
        named += [col for col in columns if col["name"] == "paragraph_count"]
    asks_about_zeros = _ZERO.search(question) or re.search("计数为[零0]", question)
    kinds = ("zero",) if asks_about_zeros else ("zero", "empty", "declared_missing", "invalid_numeric", "nonfinite")
    return any(col["counts"].get(kind, 0) > 0 for col in (named or columns) for kind in kinds)


def _conditional_branch(plan, audit):
    condition = plan["conditional_quality"]
    counts = next(column["counts"] for column in audit["profile"]["numeric_columns"] if column["name"] == condition["column"])
    matched = {event: counts[event] for event in condition["events"]}
    method = grouped.TOOL_ID if any(matched.values()) else registry.NUMERIC
    return method, matched


def _observed_sources(state, receipts):
    return [a for a in state["evidence_actions"] if a["status"] == "completed" and a["receipt_snapshot_sha256"] in receipts]


def private_passage_observation(declaration, reads):
    return next(({"action_id": action["id"], "result_sha256": action["result_sha256"], "citation": ref}
                 for action in reads for obs in action["observations"]
                 if obs.get("kind") == "source_observed" and obs.get("selection_id") == project_private_oks.SOURCE_ID
                 and sha256(obs["exact_text"].encode("utf-8")).hexdigest() == declaration["selection_sha256"]
                 for ref in obs["evidence_refs"] if ref["source_sha256"] == declaration["sha256"]
                 and ref["locator"] == declaration["locator"]), None)


def next_check(state, record, context, receipts):
    plan = record["research_plan"]
    if "observed_declaration" in plan:
        return registry.SOURCE, "cited-document-source-review", "Read the confirmed original passage from the retained observed-group lookup."
    declared = plan.get("private_passage_declaration")
    if declared and not private_passage_observation(declared, _observed_sources(state, receipts)):
        return registry.SOURCE, "cited-document-source-review", "Read the newly identified passage from the original private source."
    if plan["scope"] == jobshop.SCOPE and not _observed_sources(state, receipts):
        score = _completed(state, plan["primary"])
        if score:
            observation = next(item for item in score["observations"] if item["kind"] == "machine_availability")
            observed = observation["values"]
            return (registry.SOURCE, "cited-document-source-review",
                    f"The availability check recorded {len(observed['conflicts'])} conflicts and a makespan of {observed['makespan']}. "
                    "Read the official job routes for the resulting schedule.")
    if plan["primary"] != tabular.TOOL_ID:
        return None
    audit = _audit(state, plan)
    if "conditional_quality" in plan:
        method, counts = _conditional_branch(plan, audit)
        if method == grouped.TOOL_ID:
            return method, "tabular-group-first", f"The audit recorded {sum(counts.values())} matching values. Check their groups."
        return method, "tabular-numeric-association", "The audit found no values matching the condition. Calculate Pearson correlation."
    if contract := plan.get("pearson_screening"):
        if not _completed(state, registry.NUMERIC):
            return screening.after_audit(plan, audit)
        if contract["comparison_basis"] == screening.COMMON_BASIS:
            return registry.COMMON_NUMERIC, screening.COMMON_RECIPE, (
                "The saved pairwise screen used different original row sets. Recompute once on the rows "
                "complete across the target and every declared numeric comparison field.")
    if "source_protocol" in plan:
        rule = protocol.evaluate(plan["source_protocol"], _observed_sources(state, receipts), audit)
        if contract := plan.get("private_zero_objective"):
            reason = zero_objective.gap(contract, rule, state)
            if reason:
                return {"status": "waiting", "code": "PRIVATE_PROTOCOL_SCOPE_REQUIRED", "reason": reason, "missing_evidence": [reason]}
        if rule["status"] in ("missing", "unsupported"):
            return {"status": "waiting", "code": "PRIVATE_PROTOCOL_REQUIRED", "reason": rule["reason"],
                    "missing_evidence": [rule["reason"]]}
        if rule["status"] == "awaiting_source":
            return registry.SOURCE, "cited-document-source-review", rule["reason"]
        if rule["group_check_required"] and not _completed(state, grouped.TOOL_ID):
            reason = (f"Original selection in {rule['source_action_id']} sets a threshold of {rule['threshold_percent']:g}%. "
                      f"The audit found {rule['zero_count']} zeros in {rule['rows']} rows of {rule['field']}. Compare their recorded groups.")
            return grouped.TOOL_ID, "tabular-group-first", reason

    if plan["group_requested"] and _has_group_event(audit, plan["question"]) and not _completed(state, grouped.TOOL_ID):
        return grouped.TOOL_ID, "tabular-group-first", "The audit found zero or missing values. Check their distribution across the recorded groups."
    if plan["association_requested"] and not _completed(state, registry.NUMERIC):
        return registry.NUMERIC, "tabular-numeric-association", "The question asks for an association. Test it against the saved numeric observations."
    if plan["verify_source"] and not _observed_sources(state, receipts):
        return registry.SOURCE, "cited-document-source-review", "Check the outstanding source claim in the authorized original after the numerical work."
    return None


def assessment(state, record, receipts, *, partial_zero=False):
    plan = record["research_plan"]
    if "observed_declaration" in plan:
        from . import workbench_observed_record_supply
        return workbench_observed_record_supply.assessment(record, _observed_sources(state, receipts))
    if plan["scope"] == jobshop.SCOPE:
        return jobshop.outcome(state, plan, _observed_sources(state, receipts))
    if plan["scope"] == fairlearn.SCOPE:
        return fairlearn.outcome(state, plan, _observed_sources(state, receipts))
    primary = _completed(state, plan["primary"])
    if primary is None:
        return None
    checked = [primary]
    audit = _audit(state, plan)
    if contract := plan.get("pearson_screening"):
        action = _completed(state, registry.NUMERIC)
        if action is None:
            return None
        observation = next(item for item in action["observations"] if item.get("kind") == "numeric_association")
        if contract["comparison_basis"] == screening.COMMON_BASIS:
            grant, budget = record["body"], state["budget"]
            can_recompute = (registry.COMMON_NUMERIC in grant["allowed_methods"]
                             and len(record["steps"]) < grant["max_actions"]
                             and budget["local_tool_calls_used"] + budget["local_tool_calls_reserved"]
                             < budget["local_tool_call_limit"]
                             and not plan.get("private_gap"))
            result = screening.common_assessment(contract, audit, observation, primary, action,
                                                 _completed(state, registry.COMMON_NUMERIC), can_recompute)
        else:
            result = screening.outcome(contract, audit, observation, primary, action)
        if result and plan.get("private_gap"):
            result["status"] = "checkpoint"
            result["findings"]["pearson_screening"]["missing_evidence"].append(plan["private_gap"]["reason"])
            result["findings"]["pearson_screening"]["winners"] = []
        return result
    reads = _observed_sources(state, receipts)
    declared = plan.get("private_passage_declaration")
    if declared:
        if not private_passage_observation(declared, reads):
            return None
        prior = set(declared["prior_source_action_ids"])
        reads = [action for action in state["evidence_actions"] if action["status"] == "completed" and action["id"] in prior] + reads
    rule = protocol.evaluate(plan["source_protocol"], reads, audit) if "source_protocol" in plan else None
    if rule and rule["status"] != "evaluated":
        return None
    conditional = plan.get("conditional_quality")
    selected_method, matched_counts = _conditional_branch(plan, audit) if conditional else (None, {})
    fixed_group = record["body"]["mode"] == "fixed" and grouped.TOOL_ID in plan["checks"]
    zero_contract = plan.get("private_zero_objective")
    grouped_rule = rule and rule["group_check_required"] and (
        not zero_contract or state["source_scope"]["group_columns"] == [zero_contract["group_column"]])
    if selected_method == grouped.TOOL_ID or fixed_group or (plan["group_requested"] and _has_group_event(audit, plan["question"])) or grouped_rule:
        result = _completed(state, grouped.TOOL_ID)
        if result is None:
            if conditional or not partial_zero:
                return None
        else:
            checked.append(result)
    if registry.NUMERIC in plan["checks"] and selected_method != grouped.TOOL_ID:
        result = _completed(state, registry.NUMERIC)
        if result is None:
            return None
        checked.append(result)
    if plan["verify_source"] and not reads:
        return None
    checked.extend(reads)
    source = plan["catalog_source"]
    cited = None
    if source and {"section", "quote", "source_sha256", "locator"} <= source.keys():
        for action in reads:
            for obs in action["observations"]:
                if obs.get("kind") != "source_observed" or obs.get("exact_text", "").strip() != source["quote"].strip():
                    continue
                cited = next((ref for ref in obs["evidence_refs"]
                              if ref["source_sha256"] == source["source_sha256"] and ref["locator"] == source["locator"]), None)
                if cited:
                    break
            if cited:
                break
    complete = bool(cited and plan["scope"] == "govinfo_heading_and_observed_counts")
    findings = {"source_protocol": rule} if rule else {}
    association = _completed(state, registry.NUMERIC)
    if association is not None:
        obs = next((item for item in association["observations"] if item.get("kind") == "numeric_association"), None)
        if obs is not None:
            requested_pair = plan.get("pearson_pair")
            pairs = [pair for pair in obs["overall"] if not requested_pair or
                     {pair["predictor"], obs["target_column"]} == set(requested_pair)]
            findings["pearson"] = {"target": obs["target_column"], "overall": pairs,
                                   "action_id": association["id"], "citation": obs["evidence_refs"][0]}
            if requested_pair and len(pairs) == 1 and pairs[0]["n"] + pairs[0]["excluded"] == obs["summary"]["rows"]:
                complete = True
                if inferred := plan.get("method_selection"):
                    findings["method_selection"] = {**inferred, "action_id": association["id"]}
    if conditional:
        selected = _completed(state, selected_method)
        outcome = {"column": conditional["column"], "group_column": conditional["group_column"],
                   "observed_counts": matched_counts, "selected_method_id": selected_method, "action_id": selected["id"]}
        if selected_method == grouped.TOOL_ID:
            obs = selected["observations"][0]
            column = next(item for item in obs["summary"]["numeric_columns"] if item["name"] == conditional["column"])
            outcome["concentration"] = {event: column["concentration"][event] for event in matched_counts}
            outcome["ungrouped_counts"] = {event: column["incomplete_group_totals"][event] for event in matched_counts}
            complete = all(column["totals"][event] == count and outcome["ungrouped_counts"][event] == 0
                           for event, count in matched_counts.items())
        else:
            complete = complete and findings["pearson"]["overall"][0]["pearson_r"] is not None
        findings["conditional_quality"] = outcome
    if cited:
        findings["heading"] = {"section": source["section"], "text": source["quote"], "citation": cited}
    if audit:
        profile = audit["profile"]
        findings["rows"] = profile["rows"]
        findings["numeric_zero_counts"] = {item["name"]: item["counts"]["zero"] for item in profile["numeric_columns"]}
    group = _completed(state, grouped.TOOL_ID)
    if group is not None:
        observed_group = group["observations"][0]
        columns = observed_group["summary"]["numeric_columns"]
        findings["grouped_zeros"] = {col["name"]: copy.deepcopy(col["concentration"]["zero"]) for col in columns}
        if plan["scope"] in (tabular_choice.SCOPE, tabular_choice.FIXED_SCOPE):
            checked.append(group)
            findings["grouped_unusable_values"] = {"action_id": group["id"], "citation": observed_group["evidence_refs"][0],
                "counts": {col["name"]: {event: col["concentration"][event] for event in grouped.EVENTS if event != "zero"} for col in columns}}
    if contract := plan.get("private_zero_objective"):
        result = zero_objective.answer(contract, rule, state, audit, primary, group, partial=partial_zero)
        if result is None:
            return None
        findings["zero_threshold"] = result
        complete = not result["unassigned_zero_count"] and (not result["exceeds"] or result["grouped"])
    if plan.get("uci_public_originals") or plan.get("uci_mixed_sources"):
        expected = ((f"uci-dataset-{source['dataset_id']}-original", source["raw_sha256"], source["original_locator"]),
                    (f"uci-dataset-{source['dataset_id']}-license", source["publication_sha256"], source["publication_locator"]))
        findings["uci_public_originals"] = [
            {"action_id": action["id"], "citation": ref}
            for selection_id, source_sha, locator in expected
            for action in reads for obs in action["observations"] if obs.get("kind") == "source_observed"
            for ref in obs["evidence_refs"] if ref["selection_id"] == selection_id
            and ref["source_sha256"] == source_sha and ref["locator"] == locator
        ]
        complete = complete and len(findings["uci_public_originals"]) == len(expected)
    if private_passage := plan.get("uci_private_passage"):
        observed = private_passage_observation(private_passage, reads)
        if observed is None:
            findings["private_gap"] = {"code": "PRIVATE_PASSAGE_UNVERIFIED", "source_sha256": private_passage["sha256"],
                                       "reason": "The numerical result is saved. The selected private passage has not been verified."}
            complete = False
        else:
            findings["uci_private_passage"] = {**observed, "selection_sha256": private_passage["selection_sha256"]}
    if plan.get("private_gap"):
        findings["private_gap"] = plan["private_gap"]
        complete = False
    relevant = {action["id"] for action in checked}
    action_ids = [step["parent"]["result"]["child"]["id"] for step in record["steps"] if step["status"] == "completed"]
    if declared:
        action_ids = [*declared["prior_action_ids"], *action_ids]
    return {"schema_version": "workbench-study-outcome-v1", "status": "answered" if complete else "checkpoint",
            "scope": plan["scope"], "action_ids": [action_id for action_id in action_ids if action_id in relevant], "findings": findings,
            "limitations": (["Counts refer to recorded fields and group labels. Interpreting their meaning requires independent evidence."] if audit else ["These checks cover the registered dataset and cited originals. Broader conclusions require additional evidence."])}


def add_catalog_labels(project, state, outcome):
    # Only decode aggregate IDs for the verified public catalog source. Generic and private groups remain opaque.
    if not outcome["findings"].get("grouped_zeros") or outcome["scope"] != "govinfo_heading_and_observed_counts":
        return
    packet = project._source(state)
    spec, _, (header, rows, _) = tabular._checked(packet)
    positions = [header.index(name) for name in spec["group_columns"]]
    labels = {}
    for row, _ in rows:
        key = tuple(row[i] for i in positions)
        if key not in labels:
            labels[key] = "group-" + fingerprint(list(key))
    by_id = {group_id: list(key) for key, group_id in labels.items()}
    for summary in outcome["findings"]["grouped_zeros"].values():
        summary["top_groups"] = [dict(item, recorded_labels=by_id[item["group_id"]]) for item in summary["top_groups"]]
