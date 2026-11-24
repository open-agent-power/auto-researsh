"""Interpret an explicitly requested zero-rate rule from a verified project-only source selection."""

from decimal import Decimal
from hashlib import sha256
import re

from . import project_private_oks, private_zero_objective


_REQUEST = re.compile(r"(?:[.?!。？！,，;；]\s*(?:and |并(?:且)?)?|\s+and )"
                      r"(?:apply (?:the |my )?attached zero[- ]rate protocol|按(?:附件|附带)(?:的)?零值比例方案(?:检查|执行)?)"
                      r"[.?!。？！]?$", re.I)
_FIELD = r"(?P<field>[\w -]{1,80}?)"
_PERCENT = r"(?P<percent>\d{1,3}(?:\.\d{1,4})?)"
_ENGLISH = re.compile(r"if (?:the )?zero (?:share|rate) (?:of|for|in) " + _FIELD +
                      r" (?:exceeds|is greater than) " + _PERCENT +
                      r"% of all rows,? (?:compare|count|profile) (?:the )?zeros by (?:recorded )?group[.]?", re.I)
_CHINESE = re.compile(r"如果\s*" + _FIELD + r"\s*的零值(?:数|比例)?超过(?:全部|所有)(?:记录|行)的\s*" + _PERCENT +
                      r"\s*[%％][，,]?(?:则|就)?按(?:原表|记录的)?分组统计零值[。.]?")


def request(question, private):
    match = _REQUEST.search(question)
    if match is None and private_zero_objective.terms(question) is None:
        return question, None
    binding = {key: private[key] for key in ("sha256", "locator", "selection_sha256")} if private else None
    return (question[:match.start()].strip() if match else question), {"kind": "zero_share_threshold_by_group", "source": binding}


def evaluate(rule, reads, audit):
    source = rule["source"]
    if source is None:
        return {"status": "missing", "reason": "Attach the project protocol with its original lines and percentage threshold."}
    for action in reads:
        for obs in action["observations"]:
            if obs.get("kind") != "source_observed" or obs.get("selection_id") != project_private_oks.SOURCE_ID:
                continue
            text = obs["exact_text"]
            refs = [ref for ref in obs["evidence_refs"] if ref["source_sha256"] == source["sha256"] and ref["locator"] == source["locator"]]
            if not refs or sha256(text.encode("utf-8")).hexdigest() != source["selection_sha256"]:
                continue
            origin = {"source_action_id": action["id"], "source_sha256": source["sha256"], "locator": source["locator"]}
            match = _ENGLISH.fullmatch(text.strip()) or _CHINESE.fullmatch(text.strip())
            if match:
                column = next((col for col in audit.get("profile", {}).get("numeric_columns", [])
                               if col["name"].casefold() == match["field"].strip().casefold()), None)
                threshold = Decimal(match["percent"])
                rows = audit.get("profile", {}).get("rows", 0)
                if column is not None and rows > 0 and threshold <= 100:
                    zeros = column["counts"]["zero"]
                    return {**origin, "status": "evaluated", "field": column["name"], "rows": rows, "zero_count": zeros,
                            "threshold_percent": float(threshold), "measure": "zero_count_over_all_rows",
                            "group_check_required": 100 * zeros > rows * threshold}
            return {**origin, "status": "unsupported", "reason": "Identify a recorded numeric field, a zero-rate threshold from 0 to 100%, and the grouping check in the selected passage."}
    return {"status": "awaiting_source", "reason": "Read the authorized project-private protocol selection."}
