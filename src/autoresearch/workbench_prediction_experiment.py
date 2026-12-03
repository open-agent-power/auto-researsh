"""Plan a bounded Ridge comparison on a captured numeric table and follow its observations."""

from base64 import b64decode
from hashlib import sha256
from math import isfinite
import re

from . import method_registry as registry, project_design, uci_auto_mpg as uci
from .contracts import ResearchError


DESIGN = "workbench-ridge-validation-v1"
METHODS = {check: project_design.CHECK_METHODS[check] for check in project_design.RAW_CHECKS}
_INTENT = re.compile(
    r"\bcross[- ]validat(?:e|ion|ed|ing)\b|\b(?:train|fit|evaluate|test) (?:an? |the )?"
    r"(?:(?:ridge|regression|predictive|prediction)\b|model\b)|"
    r"\b(?:predict\w*|generaliz\w*)\b[^.?!]{0,80}\bheld[- ]out\b|"
    r"交叉验证|(?:训练|拟合|检验|评估).{0,8}(?:回归|模型)|预测.{0,24}(?:留出|留组)", re.I)
_NO_FITS = re.compile(
    r"\b(?:do not|don['’]t|without|never|no|avoid|skip)\s+(?:\w+\s+){0,3}"
    r"(?:train(?:ing)?|(?:re)?fit\w*|cross[- ]validat\w*|ridge)(?:\b|$)|"
    r"\b(?:review|inspect|read|report|recalculate|rescore)\s+(?:only\s+)?(?:the\s+)?(?:saved|archived|existing|previously fitted)\s+(?:ridge\s+)?(?:predictions?|model|coefficients?)\b|"
    r"(?:不要|不需要|禁止|无需|不允许|不应|不进行|不做).{0,6}(?:训练|拟合|交叉验证|岭回归)|"
    r"(?:已保存|已有|过去的|原有).{0,4}(?:模型|预测|系数)", re.I)
_FEATURE_CLAUSE = re.compile(
    r"(?:\busing\s+|\bwith (?:the )?(?:features|predictors)\s+)(?:only\s+)?"
    r"(?P<english>[^.!?;。！？；]+?)(?=\s+(?:to (?:predict|estimate|model)|on |under |with |against |and (?:check|test|compare))|"
    r",\s*(?:(?:then|and)\s+)?(?:compare|report|check|verify|test|evaluate|validate)"
    r"(?=\s+[^\s,.!?;。！？；])|[.!?;。！？；]|$)"
    r"|(?:用|使用)(?P<chinese>[^。；！？,.]{1,80}?)(?:为特征|作为特征|预测)", re.I)
_UNSUPPORTED_PROTOCOL = re.compile(r"\b(?:leave[- ]one[- ]out|time[- ]series split|forward[- ]chaining|"
                                   r"logistic regression|random forest|classification accuracy)\b|"
                                   r"\b(\d+)[- ]fold\b|留一法|时间序列划分", re.I)
_GROUP_COLUMN = r"[`'\"]?[\w -]{1,48}?[`'\"]?"
_SCOPE_EN = re.compile(
    r"on (?:this|the) (?:frozen |captured )?(?:(?P<uci>uci auto[- ]mpg) )?table,? does ridge "
    r"(?:using|with) (?P<features>[^.!?;]{1,100}?) "
    r"(?:to predict (?P<target>[^.!?;]{1,48}?) )?have lower mae than the training[- ]fold mean "
    r"(?:under|in) random (?:five|5)[- ]fold(?: (?:cv|cross[- ]validation))?"
    rf"(?: and (?:under |in )?held[- ]out (?P<group>{_GROUP_COLUMN}) groups)?[?]?", re.I)
_SCOPE_ZH = re.compile(
    r"在(?:这份|此|这张|冻结|已封存)\s*(?:(?P<uci>uci auto[- ]mpg)\s*)?表(?:上|中)[，,]\s*"
    r"(?:使用|用)\s*(?P<features>[^。！？；，,]{1,100}?)"
    r"\s*的\s*(?:ridge|岭回归)(?:\s*预测\s*(?P<target>[^。！？；，,]{1,48}?))?\s*在随机(?:五|5)折"
    rf"(?:[、，,]\s*按\s*(?P<group>{_GROUP_COLUMN})\s*留组)?(?:时|中)?[，,]?\s*mae\s*是否(?:优于|低于)训练折均值[?？]?", re.I)
_GROUP_REQUIRED = re.compile(
    rf"(?:^|[.!?;。！？；])\s*(?:also )?(?:perform|run) (?:a )?held[- ]out group validation (?:by|on) (?P<en>{_GROUP_COLUMN})[.!?]?$|"
    rf"(?:^|[.!?;。！？；])\s*(?:同时|还要|另做)\s*按\s*(?P<zh>{_GROUP_COLUMN})\s*留组验证[。！？]?$", re.I)


def _bounded_question(question):
    return _SCOPE_EN.fullmatch(question) or _SCOPE_ZH.fullmatch(question)


def _normalize_column(name):
    return re.sub(r"[_\s-]+", " ", name.strip(" `'\"")).casefold()


def _column_names(names):
    return [_normalize_column(name) for name in re.split(r"\s*(?:,|、|和|与|\band\b|&)\s*", names, flags=re.I) if name.strip()]


def uci_objective_roles(question):
    """Resolve a named, frozen UCI comparison with precisely the reviewed two predictors and group."""
    match = _bounded_question(question)
    if not match or not match["uci"] or not match["group"]:
        return None
    aliases = {"engine displacement": "displacement", "发动机排量": "displacement", "排量": "displacement",
               "vehicle weight": "weight", "车辆重量": "weight", "车重": "weight", "重量": "weight"}
    named = _column_names(match["features"])
    features = [aliases.get(name, name) for name in named]
    groups = {"model year", "车型年份", "车型年", "型号年份"}
    targets = {"mpg", "city cycle mpg", "miles per gallon", "city cycle miles per gallon", "city cycle fuel economy",
               "燃油经济性", "每加仑英里", "市区每加仑行驶里程", "城市油耗"}
    if (len(features) != len(uci.FEATURES) or set(features) != set(uci.FEATURES) or _normalize_column(match["group"]) not in groups
            or (match["target"] and _normalize_column(match["target"]) not in targets)):
        return None
    return {"target": "mpg", "features": list(uci.FEATURES), "groups": list(uci.GROUPS)}


def _requested_group(question, objective=None, *, source_snapshot=None):
    if source_snapshot == uci.SOURCE_SNAPSHOT and uci.topic_roles(question):
        return uci.GROUPS[0]
    objective = objective or _bounded_question(question)
    if objective is not None:
        return objective["group"]
    clause = _GROUP_REQUIRED.search(question)
    return (clause["en"] or clause["zh"]) if clause else None


def bounded_objective(design):
    """Expose only objectives accepted against the named roles when binding the design."""
    if design["resource"]["version"] < 2:
        return None
    title = _bounded_question(design["resource"]["question"])
    if title is None:
        return None
    objective = {"scope": "captured_table", "source_snapshot_sha256": design["source_snapshot_sha256"],
            "target": design["target_column"], "features": design["training"]["feature_columns"],
            "checks": ["random_cv", "group_cv"] if title["group"] else ["random_cv"],
            "split_groups": design["training"]["split_group_columns"] if title["group"] else [],
            "metric": "MAE", "reference": "training_fold_mean"}
    if title["uci"]:
        if (design["source_snapshot_sha256"] != uci.SOURCE_SNAPSHOT or not uci_objective_roles(design["resource"]["question"])):
            return None
        objective.update(dataset="uci_auto_mpg", required_original={"source_id": uci.NAMES_ID, "source_sha256": uci.NAMES_SHA256,
                         "locator": uci.LOCATOR})
    return objective


def _features(question, scope, *, named=None):
    excluded = set(scope["group_columns"]) | set(scope["key_columns"]) | {scope["target_column"]}
    pool = [column for column in scope["numeric_columns"] if column not in excluded]
    if named is None:
        clause = _FEATURE_CLAUSE.search(question)
        if clause is None:
            return pool
        named = (clause["english"] or clause["chinese"]).strip()
    if re.fullmatch(r"(?:all (?:declared )?numeric (?:features|predictors)|全部数值特征)", named, re.I):
        return pool
    requested = set(_column_names(named))
    matches = [name for name in pool if _normalize_column(name) in requested]
    if not matches or len(requested) != len(matches) or {_normalize_column(name) for name in matches} != requested:
        raise ResearchError("UNSUPPORTED_SCOPE", "The requested predictors must identify distinct numeric feature columns in the captured table.")
    return matches


def plan(question, grant, packet, *, private_roles=None, role_event=None):
    """Convert an explicit fitting grant and compatible question into a frozen project design."""
    objective = _bounded_question(question)
    if (not grant.get("max_fit_attempts") or METHODS["random_cv"] not in grant["effective_methods"]
            or not (objective or _INTENT.search(question) or private_roles and private_roles["target"] and private_roles["features"])
            or _NO_FITS.search(question)):
        return None
    scope = packet["scope"]
    uci_roles = None
    if objective and objective["uci"]:
        uci_roles = uci_objective_roles(question)
        if not uci_roles or private_roles or packet["snapshot_sha256"] != uci.SOURCE_SNAPSHOT:
            raise ResearchError("UNSUPPORTED_SCOPE", "The named UCI comparison requires the reviewed public table and its exact target, features and model year.")
    for protocol in _UNSUPPORTED_PROTOCOL.finditer(question):
        if protocol.group(1) != "5":
            raise ResearchError("UNSUPPORTED_SCOPE", "This experiment supports five-fold random Ridge regression with optional declared-group validation.")
    group = uci_roles["groups"][0] if uci_roles else _requested_group(question, objective, source_snapshot=packet["snapshot_sha256"])
    groups = list(private_roles["groups"] if private_roles else scope["group_columns"])
    target = private_roles["target"] if private_roles else scope["target_column"]
    if group:
        matching = [name for name in groups if _normalize_column(name) == _normalize_column(group)]
        if len(matching) != 1 or (private_roles and matching != groups):
            raise ResearchError("UNSUPPORTED_SCOPE", "The explicitly requested split column must match the declared group role.")
        groups = matching
    requested_target = uci_roles["target"] if uci_roles else objective["target"] if objective else None
    if requested_target and _normalize_column(requested_target) != _normalize_column(target or ""):
        raise ResearchError("UNSUPPORTED_SCOPE", "The explicitly requested target must match the captured table's target.")
    if private_roles:
        features = private_roles["features"]
        if objective:
            effective_scope = {**scope, "target_column": target, "numeric_columns": [*features, target], "group_columns": groups}
            if set(_features(question, effective_scope, named=objective["features"])) != set(features):
                raise ResearchError("UNSUPPORTED_SCOPE", "The requested predictors must match the original private feature declaration.")
    else:
        named_features = ", ".join(uci_roles["features"]) if uci_roles else objective["features"] if objective else None
        features = _features(question, scope, named=named_features)
    training = {"feature_columns": features, "split_group_columns": groups, "fit_limit": grant["max_fit_attempts"]}
    checks = [check for check, method in METHODS.items() if method in grant["effective_methods"]
              and (check != "group_cv" or groups)]
    if objective:
        checks = [check for check in checks if check != "negative_control" and (check != "group_cv" or group)]
    project_design._training(packet, training, require_groups="group_cv" in checks, private_roles=role_event)
    resource = {"schema_version": "research-design-resource-v1", "id": DESIGN, "version": 2 if objective or group else 1,
                "title": "Out-of-fold Ridge validation against the training-fold mean",
                "question": question, "claim": "Ridge reduces held-out mean absolute error on this captured table.",
                "alternatives": ["The training-fold mean performs as well or better.",
                                 "The random-split advantage does not transfer across the declared groups.",
                                 "The observed predictions have no advantage over within-fold shuffled pairings."],
                "checks": checks, "sources": [packet["snapshot_sha256"]], "parent_version": None,
                "change_reason": "Audit the frozen table, then run random validation. If Ridge beats the fold mean, "
                                 "check transfer by holding out groups when authorized. Otherwise retain the adverse result "
                                 "and test the saved OOF pairings when authorized. Use no extra fits for the permutation control."}
    if objective or group:
        resource["change_reason"] = ("Audit the captured table and compare Ridge MAE with the training-fold mean. "
                                     "An explicitly requested group validation is required even if the random split is adverse. "
                                     "Only verified comparisons on the captured table can answer a bounded question.")
    return {"resource": resource, "training": training}


def bind(project, design, digest, *, role_event=None, expected_version=None):
    version = project.status()["state_version"] if expected_version is None else expected_version
    return project_design.bind(project, request_id="research-start-design-" + digest[:32],
                               expected_state_version=version, resource=design["resource"],
                               training=design["training"], prediction_column=None, private_roles=role_event, reason=design["resource"]["change_reason"])


def is_active(state):
    design = project_design.current(state)
    return bool(design and design["resource"]["id"] == DESIGN and design["request_id"].startswith("research-start-design-"))


def outcome(state, record=None):
    """Project the numerical evidence for this exact design, including partial and adverse outcomes."""
    if not is_active(state):
        return None
    design = project_design.current(state)
    objective = bounded_objective(design)
    measures, answers = {}, {}
    for check in design["resource"]["checks"]:
        action = project_design.action_for_check(state, check)
        if action is None:
            continue
        observation = action["observations"][0]
        summary = observation["summary"]
        keys = ("conditional_rank", "permutation_median", "alignment_supported") if check == "negative_control" else ("outperforms_reference",)
        measures[check] = {key: summary[key] for key in ("status", "reason", "n", "excluded", "candidate_mae", "reference_mae", *keys)}
        measures[check].update(action_id=action["id"], result_sha256=action["result_sha256"])
        if check == "negative_control":
            measures[check]["prediction_source"] = observation["evidence_refs"][0]["generated_prediction_ref"]
        else:
            provenance = observation.get("split_provenance", observation.get("protocol", {}).get("split_provenance"))
            if provenance is not None:
                measures[check]["split_provenance"] = provenance
        if objective and check in objective["checks"]:
            answer = _comparison_answer(objective, check, measures[check], observation)
            if answer:
                answers[check] = answer
    random = measures.get("random_cv", {})
    required_group = design["resource"]["version"] >= 2 and _requested_group(design["resource"]["question"], source_snapshot=design["source_snapshot_sha256"])
    required = objective["checks"] if objective else [check for check in METHODS if (check == "group_cv" and required_group)
                or (check in design["resource"]["checks"] and (check != "group_cv" or random.get("outperforms_reference") is True))]
    complete = all(measures.get(check, {}).get("status") == "computed" for check in required)
    result = {"status": "checks_complete" if complete else "checks_incomplete",
            "scope": {"source_snapshot_sha256": design["source_snapshot_sha256"], "target": design["target_column"],
                      "target_unit": state["source_scope"]["target_unit"] or "unspecified source units", "target_status": state["source_scope"]["target_status"],
                      "features": design["training"]["feature_columns"], "split_groups": design["training"]["split_group_columns"]},
            "checks": measures, "action_ids": [entry["action_id"] for entry in measures.values()],
            "fit_attempts": state["budget"]["fit_attempts_used"], "scientific_validation": False,
            "limitations": ["Scores cover only the captured complete rows and declared splits.",
                            "The within-fold negative control tests saved pairings. External transfer requires independent observations."]}
    plan = (record or {}).get("research_plan", {})
    private_gap, declared = plan.get("private_gap"), plan.get("private_passage_declaration")
    if private_gap:
        result["private_gap"] = private_gap
    private_observation = _private_passage_observation(state, record, declared) if declared else None
    private_pending = bool(private_gap or (declared and not private_observation))
    if declared:
        result["private_passage"] = {"source_sha256": declared["sha256"], "locator": declared["locator"],
                                     "observation": private_observation}
    if objective:
        expected = objective.get("required_original")
        original = _source_observations(state, record, expected=expected) if record else []
        pending = [check for check in required if check not in answers]
        original_pending = bool(record and (_source_requested(record) or expected) and not original)
        result["objective"] = {**objective,
                               "status": "answers_pending" if pending or original_pending or private_pending or record is None else "answered",
                               "answers": answers, "missing_checks": pending,
                               "original_evidence_pending": original_pending, "original_evidence": original}
        if private_pending:
            result["objective"]["private_evidence_pending"] = True
    return result


def _comparison_answer(objective, check, measure, observation):
    protocol = observation.get("protocol", {})
    group = check == "group_cv"
    if (protocol.get("splitter") != ("GroupKFold" if group else "KFold")
            or protocol.get("shuffle") != (not group) or protocol.get("reference") != "training-fold target mean"
            or protocol.get("feature_columns") != objective["features"]
            or (group and protocol.get("split_group_columns") != objective["split_groups"])
            or (not group and protocol.get("n_splits") != 5)):
        return None
    candidate, reference = measure["candidate_mae"], measure["reference_mae"]
    if (measure["status"] != "computed" or measure["n"] < 1
            or not all(type(value) in (float, int) and isfinite(value) and value >= 0 for value in (candidate, reference))):
        return None
    citation = next((ref for ref in observation.get("evidence_refs", [])
                     if ref.get("source_snapshot_sha256") == objective["source_snapshot_sha256"]), None)
    if citation is None:
        return None
    relation = "lower" if candidate < reference else "higher" if candidate > reference else "equal"
    return {"result": relation, "candidate_mae": candidate, "reference_mae": reference, "n": measure["n"],
            "action_id": measure["action_id"], "result_sha256": measure["result_sha256"], "citation": citation}


def _source_requested(record):
    body = record["body"]
    return bool(body.get("evidence") or body.get("knowledge_scope") or body["source_receipt_sha256s"])


def _source_observations(state, record, *, expected=None):
    from .workbench_recipe_batch import allowed_sources

    scope = (record["body"].get("knowledge_scope") or {}).get("source_sha256")
    authorized = allowed_sources(record)
    prior = set((record.get("research_plan", {}).get("private_passage_declaration") or {}).get("prior_source_action_ids", []))
    return [{"action_id": action["id"], "result_sha256": action["result_sha256"], "citation": ref}
            for action in state["evidence_actions"]
            if action["status"] == "completed" and action["command"] == registry.SOURCE
            for observation in action["observations"] for ref in observation.get("evidence_refs", [])
            if ((action["receipt_snapshot_sha256"] in authorized and (not scope or ref.get("source_sha256") == scope))
                or (expected is not None and action["id"] in prior))
            and (expected is None or all(ref.get(key) == value for key, value in expected.items()))]


def _private_passage_observation(state, record, declared):
    from .workbench_recipe_batch import allowed_sources
    from .workbench_study_plan import private_passage_observation

    authorized = allowed_sources(record)
    reads = [action for action in state["evidence_actions"] if action["status"] == "completed"
             and action["command"] == registry.SOURCE and action["receipt_snapshot_sha256"] in authorized]
    return private_passage_observation(declared, reads)


def _read_requested_source(state, record):
    return bool(_source_observations(state, record))


def _original_is_authorized(state, record, expected):
    from .workbench_recipe_batch import allowed_sources
    body = record["body"]
    scope = body.get("knowledge_scope")
    if scope:
        return scope["source_sha256"] == expected["source_sha256"]
    evidence = body.get("evidence") or {}
    if any(item["source_id"] == expected["source_id"] and item["locator"] == expected["locator"]
           for item in evidence.get("selections", [])):
        return any(src["id"] == expected["source_id"]
                   and sha256(b64decode(src["bytes_base64"])).hexdigest() == expected["source_sha256"]
                   for src in evidence["sources"])
    authorized = allowed_sources(record)
    return any(src["id"] == expected["source_id"] and src["sha256"] == expected["source_sha256"]
               for entry in state.get("evidence_sources", []) if entry["receipt_snapshot_sha256"] in authorized
               for src in entry["source_metadata"])


def choose_step(state, record, context):
    """Return an existing sealed candidate to compile, or the bounded experiment's terminal state."""
    binding = project_design.current(state)
    checks = binding["resource"]["checks"]
    random = project_design.action_for_check(state, "random_cv")
    grouped = project_design.action_for_check(state, "group_cv")
    control = project_design.action_for_check(state, "negative_control")
    if random is None:
        check = "random_cv"
        reason = "The frozen design first measures Ridge against the training-fold mean on held-out rows."
    else:
        summary = random["observations"][0]["summary"]
        result = (f"Random validation {random['id']} returned MAE {summary['candidate_mae']} against the "
                  f"training-fold mean MAE {summary['reference_mae']}.")
        if summary["status"] != "computed":
            return {"status": "waiting", "code": "EXPERIMENT_NOT_COMPUTABLE", "reason": result,
                    "missing_evidence": [summary.get("reason") or "computable out-of-fold comparison"]}
        required_group = binding["resource"]["version"] >= 2 and _requested_group(binding["resource"]["question"], source_snapshot=binding["source_snapshot_sha256"])
        if required_group and "group_cv" not in checks:
            return {"status": "waiting", "code": "METHOD_NOT_AUTHORIZED",
                    "reason": result + " The question requires held-out groups, which this grant does not authorize.",
                    "missing_evidence": ["The requested held-out group MAE compared with its training-fold mean."]}
        transfer = "group_cv" in checks and (required_group or summary["outperforms_reference"] is True)
        if "group_cv" in checks and not transfer:
            result += " An advantage was not established, so the conditional group-transfer fit is skipped."
        if transfer and grouped is None:
            check = "group_cv"
            reason = result + (" Compare MAE on the held-out groups required by the question." if required_group else
                               " Test whether this observed advantage transfers to held-out groups.")
        elif grouped is not None and grouped["observations"][0]["summary"]["status"] != "computed":
            return {"status": "waiting", "code": "EXPERIMENT_NOT_COMPUTABLE",
                    "reason": result + f" Group validation {grouped['id']} did not yield a computable comparison.",
                    "missing_evidence": [grouped["observations"][0]["summary"].get("reason") or "computable held-out groups"]}
        elif "negative_control" in checks and control is None:
            check = "negative_control"
            producer = grouped or random
            reason = result + f" Test saved prediction pairings from {producer['id']} against 199 within-fold permutations."
        else:
            if grouped is not None:
                observation = grouped["observations"][0]["summary"]
                result += f" Group validation {grouped['id']} returned MAE {observation['candidate_mae']} against {observation['reference_mae']}."
            if control is not None:
                control_summary = control["observations"][0]["summary"]
                result += f" The within-fold permutation control {control['id']} reported alignment_supported={control_summary['alignment_supported']}."
                if control_summary["status"] != "computed":
                    return {"status": "waiting", "code": "EXPERIMENT_NOT_COMPUTABLE", "reason": result,
                            "missing_evidence": [control_summary.get("reason") or "informative within-fold pairings"]}
            saved = outcome(state, record)
            objective = saved.get("objective") or {}
            expected = objective.get("required_original")
            if expected and objective["original_evidence_pending"]:
                if not _original_is_authorized(state, record, expected) or _read_requested_source(state, record):
                    return {"status": "waiting", "code": "MISSING_EVIDENCE", "reason": result,
                            "missing_evidence": ["The official UCI auto-mpg.names record, lines 24–26, bound to the reviewed archive."]}
            source_read = _read_requested_source(state, record)
            if (_source_requested(record) or expected) and not source_read:
                return registry.SOURCE, "cited-document-source-review", result + " Read the specified original for the interpretation."
            passage = saved.get("private_passage")
            if passage and passage["observation"] is None:
                return {"status": "waiting", "code": "PRIVATE_PASSAGE_UNVERIFIED", "reason": result,
                        "missing_evidence": ["A saved extraction matching the authorized exact private passage is still needed."]}
            if gap := saved.get("private_gap"):
                return {"status": "waiting", "code": gap["code"], "reason": result,
                        "missing_evidence": [gap["reason"]]}
            answered = (saved.get("objective") or {}).get("status") == "answered"
            return {"status": "completed", "code": "RESEARCH_OBJECTIVE_MET" if answered else "EXPERIMENT_CHECKS_COMPLETE",
                    "reason": result, "outcome": saved}
    method = METHODS[check]
    conditions = next((item for item in context["conditions"] if item["method_id"] == method), {})
    blockers = conditions.get("execution_blockers", [])
    if "FIT_BUDGET_EXHAUSTED" in blockers:
        reason += " Remaining estimator allowance cannot cover this fold protocol."
        if check == "group_cv" and "negative_control" in checks and control is None:
            return (METHODS["negative_control"], "ridge-negative-control",
                    reason + f" Test the available random-split predictions from {random['id']} with no additional fits.")
        from .workbench_recipe_batch import allowed_sources
        if (registry.SOURCE in record["body"]["allowed_methods"] and not _read_requested_source(state, record)
                and any(item["method_id"] == registry.SOURCE and item["parameters"].get("receipt_snapshot_sha256") in allowed_sources(record)
                        for item in context["candidates"])):
            return registry.SOURCE, "cited-document-source-review", reason + " Read the authorized original with the remaining evidence allowance."
        if control is not None:
            reason += f" The saved-prediction control {control['id']} was completed without further fits."
        return {"status": "blocked", "code": "FIT_BUDGET_EXHAUSTED", "reason": reason}
    if not project_design.check_eligible(state, check):
        return {"status": "waiting", "code": "EXPERIMENT_NOT_COMPUTABLE", "reason": reason + " This table cannot support the planned fold protocol."}
    return method, "ridge-" + check.replace("_", "-"), reason
