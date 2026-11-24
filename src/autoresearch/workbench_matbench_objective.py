"""Answer only literal Citrine fields after the current Matbench score and source read."""

import re

from . import matbench_field_verification as verification, matbench_original_locator as locator
from . import matbench_steels_adapter as matbench, method_registry as registry
from .research_project import require
from .source_evidence_adapter import _read_file


SCOPE = "matbench_largest_error_archive_fields"
DIRECTIONAL_SCOPE = "matbench_directional_error_archive_fields"
INTERPRETATION_REQUIRED = "MATBENCH_ORIGINAL_INTERPRETATION_REQUIRED"
_EN = re.compile(
    r"what (?:are |is )?(?:the )?(?P<fields>.+?) "
    r"(?:(?:are |is )?(?:recorded|reported|listed) )?(?:in|from) (?:the )?(?:original |archived )?"
    r"citrine(?: v3)? (?:record|archive) (?:for|matching|corresponding to) (?:the )?"
    r"(?:largest|greatest|maximum|worst) (?:absolute )?held[ -]out (?:absolute )?matbench[ _-]steels? "
    r"(?:(?:yield[ -]strength )?prediction )?(?:absolute )?error(?: row)?[?.]?", re.I)
_ZH = re.compile(
    r"(?:请(?:核对|报告|给出))?matbench[_-]?钢材(?:的|中)?[，,]?"
    r"(?:屈服强度)?(?:预测)?(?:的)?最大(?:留出|测试集)(?:预测)?(?:绝对)?误差(?:那一行|样本|条目)?"
    r"(?:所)?(?:匹配|对应)(?:的)?citrine(?:v3)?(?:的)?(?:原档|原始记录)(?:中|里)?(?:记录的|的)?"
    r"(?P<fields>.+?)(?:是什么|是多少|为多少|为几行)?[？?。]?", re.I)
_EN_TWO_SENTENCES = re.compile(
    r"for matbench[ _-]steels?,? (?:use|take) the (?:largest|greatest|maximum|worst) (?:absolute )?"
    r"held[ -]out (?:absolute )?(?:prediction )?error(?: row)? to (?:find|locate|identify) the "
    r"(?:matching |corresponding )?citrine(?: v3)? original (?:record|archive)\. "
    r"what (?P<fields>.+?) (?:appear(?:s)?|is recorded|are recorded|is reported|are reported) "
    r"(?:there|in (?:that|the) record)(?P<details>,? including (?:their )?units?(?: and (?:the )?"
    r"(?:original (?:record )?lines?(?: range| numbers?)?|archive lines?(?: range| numbers?)?))?)?[?.]?")
_ZH_TWO_SENTENCES = re.compile(
    r"(?:请)?(?:对(?:于)?|在)?matbench[_-]?钢材(?:中|的)?[，,]?(?:请)?(?:用|按|根据|以)"
    r"(?:最大(?:留出|测试集)(?:预测)?(?:绝对)?|(?:留出|测试集)(?:预测)?(?:绝对)?最大)误差(?:样本|条目|行)?"
    r"(?:来)?(?:查找|找到|定位|核对)(?:所)?(?:匹配|对应)(?:的)?citrine(?:v3)?(?:的)?(?:原档|原始记录)[。.]"
    r"(?:请(?:给出|核对|报告))?(?:该|这份)?(?:记录|原档)?(?:中|里)?(?:记录的|的)?(?P<fields>.+?)"
    r"(?:分别)?(?:是什么|是多少|为多少|为几行)?"
    r"(?P<details>[，,](?:包括|含)(?:数值[和及与、])?单位(?:[和及与、](?:原档|原文|原始记录)?行(?:号|范围))?)?"
    r"(?:分别)?(?:是什么|是多少|为多少|为几行)?[？?。]?")
_SIGNED_EN = re.compile(
    r"what (?:are |is )?(?:the )?(?P<fields>.+?) "
    r"(?:(?:are |is )?(?:recorded|reported|listed) )?(?:in|from) (?:the )?(?:original |archived )?"
    r"citrine(?: v3)? (?:record|archive) (?:for|matching|corresponding to) (?:the )?"
    r"(?:largest|greatest|maximum) held[ -]out matbench[ _-]steels? "
    r"(?P<direction>overprediction|underprediction)(?: row)?(?: in (?:official )?fold[ _](?P<fold>[0-4]))?[?.]?")
_SIGNED_ZH = re.compile(
    r"(?:请(?:核对|报告|给出))?matbench[_-]?钢材(?:的|中)?[，,]?"
    r"(?:第(?P<fold>[0-4])折(?:的)?)?"
    r"(?:屈服强度)?最大(?:留出|测试集)(?:预测)?(?P<direction>高估|低估)(?:误差)?(?:那一行|样本|条目)?"
    r"(?:所)?(?:匹配|对应)(?:的)?citrine(?:v3)?(?:的)?(?:原档|原始记录)(?:中|里)?(?:记录的|的)?"
    r"(?P<fields>.+?)(?:是什么|是多少|为多少|为几行)?[？?。]?")
_DIRECTION = {"overprediction": locator.OVERPREDICTION, "高估": locator.OVERPREDICTION,
              "underprediction": locator.UNDERPREDICTION, "低估": locator.UNDERPREDICTION}
_DIRECTIONAL_TERMS = re.compile(
    r"\b(?:over|under)[ -]?(?:predict\w*|estimat\w*)\b"
    r"|\b(?:signed|positive|negative) (?:prediction )?(?:errors?|residuals?)\b"
    r"|\b(?:prediction|predicted)\b[^.!?]{0,36}\b(?:above|below|higher|lower|greater|less)\b[^.!?]{0,28}\b(?:actual|measured|observed)\b"
    r"|高估|低估|有符号|[正负](?:向|号|的)?(?:预测)?(?:残差|误差)", re.I)
_FOLD_SCOPE = re.compile(
    r"\bfolds?[ _-]+(?:[0-9]+|zero|one|two|three|four|five)\b"
    r"|\b(?:first|second|third|fourth|fifth|last|training|validation|test|each) folds?\b"
    r"|\bin (?:a single|one|that|this) fold\b|\bper[ -]fold\b"
    r"|第\s*(?:[0-9]+|[零一二三四五六七八九十]+)\s*折|训练折|验证折|逐折|每折|单折", re.I)
_EN_FIELDS = {"temperature": "temperature", "yield strength": "yield_strength", "yield-strength": "yield_strength",
              "archive line range": "locator", "original line range": "locator", "archive line numbers": "locator",
              "original line numbers": "locator", "line range": "locator", "line numbers": "locator"}
_ZH_FIELDS = {"温度": "temperature", "屈服强度": "yield_strength", "原档行号": "locator", "原文行号": "locator",
              "原档行范围": "locator", "行号": "locator", "行范围": "locator"}
_COORDINATE = re.compile(r"\b(?:lines?|rows?|records?)\s+(?:no\.?\s*)?\d|第\s*\d+\s*行|行号\s*\d", re.I)
_EXPLANATION = re.compile(r"\b(?:why|caus\w*|explain|explanation)\b|为什么|原因|解释", re.I)


def mentions_direction(question):
    return _DIRECTIONAL_TERMS.search(question) is not None


def mentions_fold_scope(question):
    return _FOLD_SCOPE.search(question) is not None


def requested_archive_fields(question):
    if _COORDINATE.search(question) or _EXPLANATION.search(question):
        return None, [], None
    spaced = " ".join(question.casefold().split())
    compact = re.sub(r"\s+", "", spaced)
    signed = mentions_direction(question)
    english_followup = None if signed else _EN_TWO_SENTENCES.fullmatch(spaced)
    chinese_followup = None if signed else _ZH_TWO_SENTENCES.fullmatch(compact)
    english = _SIGNED_EN.fullmatch(spaced) if signed else _EN.fullmatch(spaced) or english_followup
    chinese = _SIGNED_ZH.fullmatch(compact) if signed else _ZH.fullmatch(compact) or chinese_followup
    if english:
        selected = re.sub(r"(?: values? (?:and|with) units?|,? including (?:their )?units?)$", "", english["fields"])
        fields = re.split(r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)", selected)
        names = [_EN_FIELDS.get(re.sub(r" (?:fields?|values?|units?)(?: and units)?$", "", field.removeprefix("the ")))
                 for field in fields]
        if english_followup and "line" in (english_followup["details"] or ""):
            names.append("locator")
    elif chinese:
        fields = re.sub(r"(?:的)?(?:值及单位|数值及单位|数值和单位|字面值及单位|数值|字面值|值|单位)$", "", chinese["fields"])
        names = [_ZH_FIELDS.get(field) for field in re.split(r"[、，,]|以及|和|与|及", fields)]
        if chinese_followup and "行" in (chinese_followup["details"] or ""):
            names.append("locator")
    else:
        return None, [], None
    if not all(names) or len(set(names)) != len(names):
        return None, [], None
    if not signed:
        return locator.ABSOLUTE_ERROR, names, None
    match = english or chinese
    return _DIRECTION[match["direction"]], names, ("fold_" + match["fold"] if match["fold"] is not None else None)


def requested_fields(question):
    return requested_archive_fields(question)[1]


def _artifact(project, state, action_id):
    matches = [action for action in [*state["actions"], *state["evidence_actions"]] if action["id"] == action_id]
    require(len(matches) == 1 and matches[0]["status"] == "completed", "EVIDENCE_CHANGED",
            "The Matbench conclusion requires the original committed action.")
    return _read_file(project._artifact(matches[0]), locator.MAX_ARTIFACT_BYTES)


def _receipt(project, state, receipt_sha):
    matches = [item for item in state["evidence_sources"] if item["receipt_snapshot_sha256"] == receipt_sha]
    require(len(matches) == 1, "EVIDENCE_CHANGED", "The matched original receipt is unavailable.")
    receipt, assets, _ = project._load_evidence_input(state, receipt_sha, input_receipt=matches[0].get("input_receipt"),
                                                       task_ref=matches[0].get("task_ref"))
    return receipt, assets


def assess(manager, project, state, record):
    if record["body"]["mode"] != "adaptive" or "deferred_matbench" not in record["intent"] or len(record["steps"]) != 2:
        return None
    first, second = record["steps"]
    if (first["method_id"], second["method_id"]) != (matbench.TOOL_ID, registry.SOURCE) or any(
            step["status"] != "completed" for step in (first, second)):
        return None
    _, score = manager._batch_core_step(project, state, record, first)
    _, source = manager._batch_core_step(project, state, record, second)
    located = record.get("original_resolution")
    question = record["body"]["question"]
    basis, requested, fold = requested_archive_fields(question)
    basis = basis or locator.ABSOLUTE_ERROR
    signed = basis in locator.DIRECTIONAL_BASES
    require(score and source and located and located["selection_basis"] == basis and located.get("requested_fold") == fold
            and second["based_on_action_id"] == score["id"],
            "EVIDENCE_CHANGED", "The original read must follow this batch's completed score and error objective.")
    companion = manager._deferred_matbench_assets(record).companion if signed else None
    verified = verification.read_project_fields(project, state, source["id"], artifact_reader=_artifact,
                                                receipt_reader=_receipt, locator_receipt=located, companion_bytes=companion,
                                                error_basis=basis, held_out_fold=fold)
    outcome = {"schema_version": "workbench-study-outcome-v1", "scope": DIRECTIONAL_SCOPE if signed else SCOPE, "status": "checkpoint",
               "action_ids": [score["id"], source["id"]], "findings": {},
               "limitations": ["归档字段的字面值只描述所匹配的 Citrine 记录。温度条件所处的试验或加工阶段和独立试样编号仍待核实。"]}
    if verified["status"] != "supported":
        reason = "Reconcile the saved score artifact, exact Citrine selection and committed source receipt."
        return outcome, {"status": "waiting", "code": "MATBENCH_ORIGINAL_FIELD_UNCONFIRMED", "reason": reason,
                         "missing_evidence": [reason]}
    cite = verified["citation"]
    require(cite["score_action_id"] == score["id"] and cite["action_id"] == source["id"], "EVIDENCE_CHANGED",
            "The verified fields must bind this exact score and original source read.")
    fields = {key: value for key, value in verified["fields"].items() if not requested or key in requested}
    outcome["findings"]["matbench_original_fields"] = {"requested": requested, "fields": fields, "citation": cite}
    if signed:
        outcome["findings"]["matbench_original_fields"].update(selection_basis=basis, signed_error_mpa=locator.signed_error(located["row"]))
        if fold is not None:
            outcome["findings"]["matbench_original_fields"]["requested_fold"] = fold
        missing_fields = set(requested) - {*fields, "locator"}
        if missing_fields:
            missing = [f"Supply the original document stating {field} for this scored row." for field in sorted(missing_fields)]
            return outcome, {"status": "waiting", "code": "MATBENCH_ORIGINAL_FIELD_UNCONFIRMED", "reason": missing[0],
                             "missing_evidence": missing}
    if requested:
        outcome["status"] = "answered"
        return outcome, {"status": "completed", "code": "RESEARCH_OBJECTIVE_MET",
                         "reason": "The requested Citrine archive details were verified against the committed original."}
    missing = [item["missing_evidence"] for item in verified["interpretation"].values()]
    if _COORDINATE.search(question):
        missing.insert(0, "Provide an independently verified crosswalk for the requested coordinate, or ask for the line range bound to the largest error.")
    if _EXPLANATION.search(question):
        missing.insert(0, "Provide specimen-level measurement records and documented model diagnostics for an explanation of the error.")
    return outcome, {"status": "waiting", "code": INTERPRETATION_REQUIRED,
                     "reason": "The literal archive fields are available. Supply a bounded field question or original evidence for further interpretation.",
                     "missing_evidence": missing}
