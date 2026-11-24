"""Plan a bounded Ridge comparison on a captured numeric table and follow its observations."""

import re

from . import method_registry as registry, project_design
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
    r"(?P<english>[^.!?;。！？；]+?)(?=\s+(?:to (?:predict|estimate|model)|on |under |with |against |and (?:check|test|compare))|[.!?;。！？；]|$)"
    r"|(?:用|使用)(?P<chinese>[^。；！？,.]{1,80}?)(?:为特征|作为特征|预测)", re.I)
_UNSUPPORTED_PROTOCOL = re.compile(r"\b(?:leave[- ]one[- ]out|time[- ]series split|forward[- ]chaining|"
                                   r"logistic regression|random forest|classification accuracy)\b|"
                                   r"\b(\d+)[- ]fold\b|留一法|时间序列划分", re.I)


def _features(question, scope):
    excluded = set(scope["group_columns"]) | set(scope["key_columns"]) | {scope["target_column"]}
    pool = [column for column in scope["numeric_columns"] if column not in excluded]
    clause = _FEATURE_CLAUSE.search(question)
    if clause is None:
        return pool
    named = (clause["english"] or clause["chinese"]).strip()
    if re.fullmatch(r"(?:all (?:declared )?numeric (?:features|predictors)|全部数值特征)", named, re.I):
        return pool
    def normalize(name):
        return re.sub(r"[_\s-]+", " ", name.strip(" `'\"")).casefold()

    requested = {normalize(name) for name in re.split(r"\s*(?:,|、|和|与|\band\b|&)\s*", named, flags=re.I) if name.strip()}
    matches = [name for name in pool if normalize(name) in requested]
    if not matches or len(requested) != len(matches) or {normalize(name) for name in matches} != requested:
        raise ResearchError("UNSUPPORTED_SCOPE", "The requested predictors must identify distinct numeric feature columns in the captured table.")
    return matches


def plan(question, grant, packet):
    """Convert an explicit fitting grant and compatible question into a frozen project design."""
    if (not grant.get("max_fit_attempts") or METHODS["random_cv"] not in grant["effective_methods"]
            or not _INTENT.search(question) or _NO_FITS.search(question)):
        return None
    scope = packet["scope"]
    for protocol in _UNSUPPORTED_PROTOCOL.finditer(question):
        if protocol.group(1) != "5":
            raise ResearchError("UNSUPPORTED_SCOPE", "This experiment supports five-fold random Ridge regression with optional declared-group validation.")
    training = {"feature_columns": _features(question, scope),
                "split_group_columns": list(scope["group_columns"]), "fit_limit": grant["max_fit_attempts"]}
    # Reuse the adapter's role, row and group checks before any project or request is published.
    project_design._training(packet, training)
    checks = [check for check, method in METHODS.items() if method in grant["effective_methods"]]
    resource = {"schema_version": "research-design-resource-v1", "id": DESIGN, "version": 1,
                "title": "Out-of-fold Ridge validation against the training-fold mean",
                "question": question, "claim": "Ridge reduces held-out mean absolute error on this captured table.",
                "alternatives": ["The training-fold mean performs as well or better.",
                                 "The random-split advantage does not transfer across the declared groups.",
                                 "The observed predictions have no advantage over within-fold shuffled pairings."],
                "checks": checks, "sources": [packet["snapshot_sha256"]], "parent_version": None,
                "change_reason": "Audit the frozen table, then run random validation. If Ridge beats the fold mean, "
                                 "check transfer by holding out groups when authorized. Otherwise retain the adverse result "
                                 "and test the saved OOF pairings when authorized. Use no extra fits for the permutation control."}
    return {"resource": resource, "training": training}


def bind(project, design, digest):
    state = project.status()
    return project_design.bind(project, request_id="research-start-design-" + digest[:32],
                               expected_state_version=state["state_version"], resource=design["resource"],
                               training=design["training"], prediction_column=None, reason=design["resource"]["change_reason"])


def is_active(state):
    design = project_design.current(state)
    return bool(design and design["resource"]["id"] == DESIGN and design["request_id"].startswith("research-start-design-"))


def outcome(state):
    """Project the numerical evidence for this exact design, including partial and adverse outcomes."""
    if not is_active(state):
        return None
    design = project_design.current(state)
    measures = {}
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
    random = measures.get("random_cv", {})
    required = [check for check in design["resource"]["checks"]
                if check != "group_cv" or random.get("outperforms_reference") is True]
    complete = all(measures.get(check, {}).get("status") == "computed" for check in required)
    return {"status": "checks_complete" if complete else "checks_incomplete",
            "scope": {"source_snapshot_sha256": design["source_snapshot_sha256"], "target": design["target_column"],
                      "target_unit": state["source_scope"]["target_unit"], "target_status": state["source_scope"]["target_status"],
                      "features": design["training"]["feature_columns"], "split_groups": design["training"]["split_group_columns"]},
            "checks": measures, "action_ids": [entry["action_id"] for entry in measures.values()],
            "fit_attempts": state["budget"]["fit_attempts_used"], "scientific_validation": False,
            "limitations": ["Scores cover only the captured complete rows and declared splits.",
                            "The within-fold negative control tests saved pairings. External transfer requires independent observations."]}


def _read_requested_source(state, record):
    from .workbench_recipe_batch import allowed_sources
    scope = record["body"].get("knowledge_scope") or {}
    authorized = allowed_sources(record)
    return any(action["status"] == "completed" and action["command"] == registry.SOURCE
               and action["receipt_snapshot_sha256"] in authorized
               and (not scope.get("source_sha256") or any(
                   ref["source_sha256"] == scope["source_sha256"] for observation in action["observations"]
                   for ref in observation.get("evidence_refs", [])))
               for action in state["evidence_actions"])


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
        transfer = "group_cv" in checks and summary["outperforms_reference"] is True
        if "group_cv" in checks and not transfer:
            result += " An advantage was not established, so the conditional group-transfer fit is skipped."
        if transfer and grouped is None:
            check = "group_cv"
            reason = result + " Test whether this observed advantage transfers to held-out groups."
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
            # A numerical result never closes outstanding source questions or an entire free-text research goal.
            if ((record["body"].get("evidence") or record["body"].get("knowledge_scope") or record["body"]["source_receipt_sha256s"])
                    and not _read_requested_source(state, record)):
                return registry.SOURCE, "cited-document-source-review", result + " Read the specified original for the interpretation."
            return {"status": "completed", "code": "EXPERIMENT_CHECKS_COMPLETE", "reason": result, "outcome": outcome(state)}
    method = METHODS[check]
    conditions = next((item for item in context["conditions"] if item["method_id"] == method), {})
    blockers = conditions.get("execution_blockers", [])
    if "FIT_BUDGET_EXHAUSTED" in blockers:
        return {"status": "blocked", "code": "FIT_BUDGET_EXHAUSTED", "reason": reason + " Remaining estimator allowance cannot cover this fold protocol."}
    if not project_design.check_eligible(state, check):
        return {"status": "waiting", "code": "EXPERIMENT_NOT_COMPUTABLE", "reason": reason + " This table cannot support the planned fold protocol."}
    return method, "ridge-" + check.replace("_", "-"), reason
