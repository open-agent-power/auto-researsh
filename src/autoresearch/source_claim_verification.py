"""Opt-in literal duration verification on a completed, saved source selection."""

from hashlib import sha256
from itertools import chain
import re

from . import retrieval_lexical, source_evidence_adapter, tabular_source
from .contracts import ResearchError, fingerprint, identifier


MAX_CANDIDATES = 8
MAX_AMOUNT = 999_999_999
SCHEMA_VERSION = "source-claim-verification-v1"
BINDING_FIELDS = {"project_id", "snapshot_ref", "action_id", "receipt_snapshot_sha256", "source_id", "source_sha256",
                  "selection_id", "locator", "exact_text_sha256"}
CLAIM_FIELDS = {"proposal", "conditions", "claim_anchors"}
_UNITS = {"day", "business day", "calendar day", "workweek", "week", "month", "year", "hour"}
_WORD_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
    range(21), strict=True))
_WORD_NUMBERS.update(thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
_NUMERAL = r"[0-9][0-9,]*|" + "|".join(_WORD_NUMBERS)
_QUANTITY = re.compile(
    rf"\b(?P<number>{_NUMERAL})(?:\s*\((?P<repeat>[0-9]+)\))?[ \t-]+"
    r"(?P<unit>(?:(?:business|calendar)[ \t]+)?days?|workweeks?|weeks?|months?|years?|hours?)\b", re.I,
)
_NUMERAL_FRAGMENT = re.compile(
    rf"(?:[+±−\-\u2010-\u2015]\s*|[0-9]\s*[./,]\s*|\b(?:{_NUMERAL})\s+(?:to|through|or|and)\s+)$", re.I,
)
_INTEGER = re.compile(r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})\Z")
_SENTENCE_END = re.compile(r"\r\n|[\r\n]|(?<=[.!?])(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bU\.S\.)[^\S\r\n]+(?=[A-Z(])")
_EXCEPTION_BRANCH = re.compile(r"\b(?:unless|in\s+which\s+case)\b", re.I)
_RELATIONS = {
    "no later than": "lte", "not later than": "lte", "not to exceed": "lte", "does not exceed": "lte",
    "no more than": "lte", "not more than": "lte", "at most": "lte", "within": "lte",
    "no greater than": "lte", "not greater than": "lte", "no longer than": "lte", "not longer than": "lte",
    "no less than": "gte", "not less than": "gte", "at least": "gte",
    "no fewer than": "gte", "not fewer than": "gte", "no shorter than": "gte", "not shorter than": "gte",
    "less than": "lt", "fewer than": "lt", "shorter than": "lt",
    "more than": "gt", "longer than": "gt", "greater than": "gt", "exceeds": "gt",
}
_RELATION_PREFIX = re.compile(r"\b(" + "|".join(r"\s+".join(phrase.split()) for phrase in _RELATIONS) + r")\s+$", re.I)
# Preserve explicit negation; an unrecognized nearby negation leaves the relation unresolved.
_NEGATED_RELATION_CONTEXT = re.compile(r"\b(?:no|not|never|cannot|without)(?:[ \t]+[a-z]+){0,3}[ \t]+$", re.I)
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


class _UnconfirmedReadback(ValueError):
    pass


def _require(condition, field):
    if not condition:
        raise _UnconfirmedReadback(field)


def _one(items, key, value, field):
    matches = [(index, item) for index, item in enumerate(items) if item.get(key) == value]
    _require(len(matches) == 1, field)
    return matches[0]


def _hash_without(record, field):
    return fingerprint({key: value for key, value in record.items() if key != field})


def _bound_extraction(project, artifact, receipt, source_bytes, binding):
    _require(project["schema_version"] in {"local-research-project-v3", "active-project-view-v1"}, "project_schema")
    _require(project["id"] == binding["project_id"], "project_id")
    _require(project["snapshot_ref"] == binding["snapshot_ref"], "snapshot_ref")
    action_id, digest = binding["action_id"], binding["receipt_snapshot_sha256"]
    _, action = _one(project["evidence_actions"], "id", action_id, "action_id")
    method = action["command"]
    _require(action["status"] == "completed" and method == source_evidence_adapter.GENERIC_TOOL_ID
             and action["project_id"] == project["id"], "action")
    _require(action["receipt_snapshot_sha256"] == digest, "receipt_snapshot_sha256")
    request = {"project_id": project["id"], "command": method, "receipt_snapshot_sha256": digest,
               "source_snapshot_sha256": action["source_snapshot_sha256"]}
    _require(action["request_sha256"] == fingerprint(request)
             and action_id == "action-" + fingerprint({"request_id": action["request_id"], **request})[:32], "action_id")
    _require(artifact["sha256"] == action["result_sha256"] == _hash_without(artifact, "sha256")
             and artifact["action_id"] == action_id, "artifact")
    for field in ("request_sha256", "code_identity", "source_snapshot_sha256"):
        _require(artifact[field] == action[field], field)

    result = artifact["tool_result"]
    _require(result["schema_version"] == "project-source-evidence-result-v1" and result["status"] == "completed"
             and result["tool_id"] == method, "tool_result")
    task = receipt["task_ref"]
    _require(receipt["schema_version"] == "project-evidence-receipt-v1"
             and receipt["snapshot_sha256"] == result["result"]["receipt_snapshot_sha256"] == digest
             and digest == _hash_without(receipt, "snapshot_sha256"), "receipt")
    registered = project["evidence_sources"] if "evidence_sources" in project else project["registered_evidence"]
    _one(registered, "receipt_snapshot_sha256", digest, "receipt_registration")
    _require(task == action["method_instance"]["task_ref"] == result["result"]["task_ref"]
             and task["method_id"] == method and task["project_id"] == project["id"], "task_ref")
    _, source = _one(receipt["sources"], "id", binding["source_id"], "source_id")
    _require(source["sha256"] == source["asset_sha256"] == binding["source_sha256"], "source_sha256")
    _require(type(source_bytes) is bytes and 1 <= len(source_bytes) <= source_evidence_adapter.MAX_SOURCE_BYTES
             and source["sha256"] == sha256(source_bytes).hexdigest(), "source_bytes")

    selection_id = binding["selection_id"]
    _, selection = _one(receipt["selections"], "id", selection_id, "selection_id")
    _require(selection["source_id"] == source["id"], "source_id")
    locator = binding["locator"]
    _require(selection["locator"] == locator and locator["kind"] == "text_lines", "locator")
    _, saved = _one(result["result"]["selections"], "id", selection_id, "selection_id")
    _require(saved["source"] == source and saved["locator"] == locator, "saved_selection")
    _, state_observation = _one(action["observations"], "selection_id", selection_id, "selection_id")
    index, observation = _one(result["observations"], "selection_id", selection_id, "selection_id")
    observation_id = f"{action_id}:observation:{index}"
    _require(dict(observation, id=observation_id, action_id=action_id) == state_observation
             and observation["kind"] == "source_observed" and observation["producer"] == "source_extractor"
             and observation["interpretation_status"] == "extraction_only_not_scientific_approval", "observation")
    ref = {key: binding[key] for key in ("receipt_snapshot_sha256", "source_id", "source_sha256", "selection_id", "locator")}
    ref.update({key: source[key] for key in ("url", "media_type", "license_note")})
    _require(observation["evidence_refs"] == [ref], "evidence_ref")
    extraction = tabular_source.extract_selection(source_bytes, locator)
    _require(extraction == saved["extraction"] and extraction["text"] == observation["exact_text"]
             and sha256(extraction["text"].encode()).hexdigest() == binding["exact_text_sha256"], "exact_text_sha256")
    return extraction, observation_id


def _binding_valid(value):
    if type(value) is not dict or set(value) != BINDING_FIELDS:
        return False
    try:
        for key in ("project_id", "action_id", "source_id", "selection_id"):
            identifier(value[key], key)
    except ResearchError:
        return False
    for key in ("snapshot_ref", "receipt_snapshot_sha256", "source_sha256", "exact_text_sha256"):
        if type(value[key]) is not str or _SHA256.fullmatch(value[key]) is None:
            return False
    locator = value["locator"]
    return (type(locator) is dict and set(locator) == {"kind", "value"} and locator["kind"] == "text_lines"
            and type(locator["value"]) is str and re.fullmatch(r"[1-9][0-9]{0,5}(?:-[1-9][0-9]{0,5})?", locator["value"]) is not None)


def _phrase(value):
    return type(value) is str and len(value) <= 1000 and "\x00" not in value and bool(retrieval_lexical.tokens(value))


def _claim_valid(claim):
    if type(claim) is not dict or not CLAIM_FIELDS <= set(claim) <= CLAIM_FIELDS | {"after_quantity", "relation"}:
        return False
    proposal = claim["proposal"]
    return (type(proposal) is list and len(proposal) == 2 and type(proposal[0]) is int
            and 0 <= proposal[0] <= MAX_AMOUNT and type(proposal[1]) is str and proposal[1] in _UNITS
            and all(type(claim[key]) is list and 1 <= len(claim[key]) <= 8 and all(map(_phrase, claim[key]))
                    for key in ("conditions", "claim_anchors"))
            and ("relation" not in claim or type(claim["relation"]) is str and claim["relation"] in _RELATIONS.values())
            and ("after_quantity" not in claim or _phrase(claim["after_quantity"])))


def _read_amount(match, preceding):
    number, repeat = match["number"].lower(), match["repeat"]
    if _NUMERAL_FRAGMENT.search(preceding) or (number not in _WORD_NUMBERS and not _INTEGER.fullmatch(number)):
        return None
    amount = _WORD_NUMBERS[number] if number in _WORD_NUMBERS else int(number.replace(",", ""))
    if repeat is not None and (len(repeat) > 9 or int(repeat) != amount):
        return None
    return [amount, " ".join(match["unit"].lower().rstrip("s").split())]


def _wait(reason):
    return {"schema_version": SCHEMA_VERSION, "status": "waiting", "reason": reason, "span": None,
            "quantity_matches_proposal": None, "new_source_actions": 0,
            "interpretation_status": "literal_phrase_match_only"}


def _words(text):
    return " " + " ".join(retrieval_lexical.tokens(text)) + " "


def _unresolved_exception(words, sentence, quantity, conditions, claims):
    for condition in conditions:
        absence = " absent" + condition
        if (absence in words and not any(absence in explicit for explicit in conditions)
                and condition not in words.replace(absence, " ")):
            return True

    before = None
    for marker in _EXCEPTION_BRANCH.finditer(sentence):
        branch = marker.group().lower()
        if marker.end() <= quantity.start():
            before = branch
            continue
        if marker.start() >= quantity.end() and before == "unless" and branch != "unless":
            trigger, consequent = _words(sentence[:marker.start()]), _words(sentence[marker.end():])
            return any(anchor in consequent and anchor not in trigger for anchor in claims)
        break
    return False


def _verify_quantity(extraction, claim):
    text = extraction["text"]
    candidates = []
    start = 0
    for stop in chain(_SENTENCE_END.finditer(text), (None,)):
        end = len(text) if stop is None else stop.start()
        sentence = text[start:end]
        for match in _QUANTITY.finditer(sentence):
            if len(candidates) == MAX_CANDIDATES:
                return {**_wait("candidate_budget_exceeded"), "candidate_limit": MAX_CANDIDATES}
            candidates.append((start, sentence, match))
        if stop is not None:
            start = stop.end()
    conditions = list(map(_words, claim["conditions"]))
    claims = list(map(_words, claim["claim_anchors"]))
    anchors = conditions + claims
    suffix = retrieval_lexical.tokens(claim.get("after_quantity", ""))
    eligible = []
    exception_uncertain = False
    for index, (start, sentence, match) in enumerate(candidates, 1):
        words = _words(sentence)
        if all(anchor in words for anchor in anchors) and retrieval_lexical.tokens(sentence[match.end():])[:len(suffix)] == suffix:
            if _unresolved_exception(words, sentence, match, conditions, claims):
                exception_uncertain = True
                continue
            amount = _read_amount(match, sentence[:match.start()])
            eligible.append((index, start, sentence, match, amount))
    decision = {"candidate_count": len(candidates), "eligible_candidate_ids": [item[0] for item in eligible]}
    if exception_uncertain:
        return {**_wait("exception_scope_unresolved"), **decision}
    if not eligible:
        return {**_wait("no_scoped_occurrence"), **decision}
    if any(item[-1] is None for item in eligible):
        return {**_wait("unsupported_quantity_form"), **decision}
    quantities = {tuple(item[-1]) for item in eligible}
    agrees = tuple(claim["proposal"]) in quantities if len(quantities) == 1 else None
    if len(eligible) != 1:
        return {**_wait("ambiguous_occurrence"), **decision, "quantity_matches_proposal": agrees,
                "distinct_scoped_quantity_count": len(quantities)}
    _, start, sentence, match, amount = eligible[0]
    comparison = {}
    origin = extraction["start_char"]
    if "relation" in claim:
        marker = _RELATION_PREFIX.search(sentence[:match.start()])
        if marker is None or _NEGATED_RELATION_CONTEXT.search(sentence[:marker.start()]):
            return {**_wait("duration_relation_unstated"), **decision}
        phrase = " ".join(marker[1].casefold().split())
        observed = _RELATIONS[phrase]
        comparison = {"source_relation": observed, "relation_phrase": phrase, "relation_matches_proposal": observed == claim["relation"],
                      "relation_text": sentence[marker.start():match.end()],
                      "relation_source_span": [origin + start + marker.start(), origin + start + match.end()]}
    relation_matches = comparison.get("relation_matches_proposal", True)
    lo, hi = start + match.start(), start + match.end()
    return {**_wait("precise_occurrence" if relation_matches else "duration_relation_mismatch"), **decision, **comparison,
            "status": "supported" if agrees and relation_matches else "rejected",
            "quantity_matches_proposal": agrees, "quantity": amount, "raw": match.group(), "span": [lo, hi],
            "source_span": [origin + lo, origin + hi]}


def verify_saved_source_claim(project, artifact, receipt, source_bytes, *, binding, claim):
    """Verify explicit integer-duration anchors in one trusted native text selection.

    Load project state and its saved source artifact, receipt and bytes from the
    host, never from the claim author. The binding is a requested selector whose
    fields must agree with those authoritative inputs. The decisions describe
    literal proximity and exact locations only. No project state is changed.
    """
    if not _claim_valid(claim):
        return _wait("invalid_claim")
    try:
        _require(_binding_valid(binding), "binding")
        extraction, observation_id = _bound_extraction(project, artifact, receipt, source_bytes, binding)
    except _UnconfirmedReadback as error:
        return {**_wait("identity_unconfirmed"), "field": str(error)}
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ResearchError, RecursionError):
        return _wait("invalid_readback")
    return {"binding": binding, "observation_id": observation_id, **_verify_quantity(extraction, claim)}
