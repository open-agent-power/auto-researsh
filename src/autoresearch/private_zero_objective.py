"""Verify a table-specific zero threshold and the conditional grouped count requested by its owner."""
from decimal import Decimal
import re
import unicodedata


SCOPE = "private_csv_zero_threshold_by_group"
_NAME = r"[`'\"“‘]?[\w][\w -]{0,79}?[`'\"”’]?"
_EN = re.compile(r"(?:in (?:this|the) (?:private )?(?:table|csv),?\s*)?does the (?:zero (?:rate|share) (?:of|for)|"
                 r"(?:share|proportion|percentage) of zero (?:rows|values) (?:in|for)) (?P<field>" + _NAME + r") "
                 r"exceed (?:the threshold (?:in|from) the attached (?:method|protocol)|the attached (?:method|protocol)(?:'s)? threshold)"
                 r"[?.,;]\s*(?:if (?:so|it does)|if exceeded),?\s*(?:count|summarize) (?:the )?zeros by (?P<group>" + _NAME + r")[.?]?", re.I)
_ZH = re.compile(r"(?:(?:这份|本|此)(?:私密|私有)?表(?:格)?(?:中|里)?[，,]?\s*)?(?P<field>" + _NAME + r")\s*(?:列)?的零值(?:比例|占比)"
                 r"是否超过附件(?:方法|方案)?(?:规定的|中的|的)?阈值[？?，,；;。]\s*(?:若|如|如果)超过[，,]?\s*按\s*(?P<group>" + _NAME +
                 r")\s*(?:列)?(?:分组)?统计零值(?:数|行数)?[？?。.]?")


_FOLLOW_EN = re.compile(r"(?:in (?:this|the) (?:private )?(?:table|csv),?\s*)?if the zero (?:rate|share) of (?P<field>" + _NAME +
                        r") exceeds (?:the attached (?:method|protocol)(?:'s)? threshold|the threshold in the attached (?:method|protocol)),? "
                        r"(?:find|identify) the (?P<group>" + _NAME + r") with the most zeros and (?:read|check) its (?:original )?(?:instrument|experiment) record[.?]?", re.I)
_FOLLOW_ZH = re.compile(r"(?:若|如果)\s*(?P<field>" + _NAME + r")\s*(?:列)?的零值(?:比例|占比)超过附件(?:方法|方案)?(?:规定的|中的|的)?阈值[，,]?\s*"
                        r"(?:找出|确定)零值最多的\s*(?P<group>" + _NAME + r")\s*(?:并|，并|,并)(?:核对|查阅|读取)其(?:原始)?(?:仪器|实验)记录[。.]?")


def followup(question):
    return _FOLLOW_EN.fullmatch(question) or _FOLLOW_ZH.fullmatch(question)

def terms(question):
    match = _EN.fullmatch(question) or _ZH.fullmatch(question) or followup(question)
    if match is None:
        return None
    return {key: value.strip(" '\"`“”‘’") for key, value in match.groupdict().items()}


def _key(name):
    return re.sub(r"[\s_-]+", " ", unicodedata.normalize("NFKC", name).strip()).casefold()


def fields(question, header):
    request = terms(question)
    if request is None:
        return None
    result = {}
    for key, value in request.items():
        matches = [column for column in header if _key(column) == _key(value)]
        result[key] = matches[0] if len(matches) == 1 else None
    return result


def bind(plan, profile):
    columns = fields(plan["question"], profile["header"])
    if columns is None or "source_protocol" not in plan:
        return
    plan.update(scope=SCOPE, group_requested=False, association_requested=False, checks=[plan["primary"], "research.source-selection"],
                private_zero_objective={
        "field": columns["field"], "group_column": columns["group"] or terms(plan["question"])["group"], "csv_sha256": profile["sha256"],
        "conditional_group_method": "data.grouped-quality-profile"})


def gap(contract, rule, state):
    if not contract["field"] or contract["field"] not in state["source_scope"]["numeric_columns"]:
        return "Identify the requested numeric column in the uploaded CSV for the threshold question."
    if rule["status"] == "evaluated" and rule["field"] != contract["field"]:
        return "The private procedure applies to a different field. Provide the threshold for the requested CSV column."
    return None


def answer(contract, rule, state, audit, primary, group, *, partial=False):
    if not rule or rule["status"] != "evaluated" or gap(contract, rule, state):
        return None
    digest = contract["csv_sha256"]
    field = contract["field"]
    measured = next((item for item in audit["profile"]["numeric_columns"] if item["name"] == field), None)
    zeros, rows = rule["zero_count"], rule["rows"]
    if (not measured or rows <= 0 or rows != audit["profile"]["rows"] or zeros != measured["counts"]["zero"]
            or state["source_scope"]["source_sha256"] != digest or not any(ref.get("source_sha256") == digest for ref in audit["evidence_refs"])):
        return None
    exceeds = 100 * zeros > Decimal(str(rule["threshold_percent"])) * rows
    group_available = state["source_scope"]["group_columns"] == [contract["group_column"]]
    pending = bool(exceeds and group_available and group is None)
    if exceeds != rule["group_check_required"] or (bool(group) != (exceeds and group_available) and not (partial and pending)):
        return None
    group_count = unassigned = None
    if group:
        obs = group["observations"][0]
        result = obs["summary"]
        col = next((item for item in result["numeric_columns"] if item["name"] == field), None)
        if (not col or result["rows"] != rows or obs["scope"]["group_columns"] != [contract["group_column"]]
                or not any(ref.get("source_sha256") == digest for ref in obs["evidence_refs"])
                or zeros != col["totals"]["zero"] or zeros != col["complete_group_totals"]["zero"] + col["incomplete_group_totals"]["zero"]):
            return None
        group_count, unassigned = result["group_count"], col["incomplete_group_totals"]["zero"]
    return {"field": field, "group_column": contract["group_column"], "zero_count": zeros, "rows": rows,
            "observed_percent": 100 * zeros / rows, "threshold_percent": rule["threshold_percent"], "exceeds": exceeds,
            "grouped": bool(group), "group_column_present": group_available, "group_count": group_count,
            **({"pending_method": contract["conditional_group_method"]} if pending else {}), "unassigned_zero_count": unassigned,
            "csv_sha256": digest, "protocol_sha256": rule["source_sha256"], "protocol_locator": rule["locator"],
            "audit_action_id": primary["id"], "source_action_id": rule["source_action_id"], "group_action_id": group["id"] if group else None}
