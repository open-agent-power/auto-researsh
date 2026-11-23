"""Check an explicit numeric claim against a saved Workbench text selection."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import search_govinfo as search
from score_govinfo_condition_claim import MAX_CANDIDATES, QUANTITY, candidates, scoped_pool
from autoresearch import tabular_source
from autoresearch.contracts import ResearchError, fingerprint
from autoresearch.source_evidence_adapter import GENERIC_TOOL_ID


class UnconfirmedReadback(ValueError):
    """The supplied identities do not bind the claim to a completed source selection."""


def require(condition, name):
    if not condition:
        raise UnconfirmedReadback(name)


def unique(items, key, value):
    hits = [item for item in items if item.get(key) == value]
    require(len(hits) == 1, key)
    return hits[0]


def bind_source(project, artifact, source_bytes, binding):
    """Confirm a registered immutable action, captured source, locator and full selection."""
    require(project["schema_version"] == "active-project-view-v1", "project_schema")
    for key, field in (("project_id", "id"), ("snapshot_ref", "snapshot_ref")):
        require(binding[key] == project[field], key)
    action = unique(project["evidence_actions"], "id", binding["action_id"])
    require(action["status"] == "completed" and action["command"] == GENERIC_TOOL_ID
            and action["project_id"] == binding["project_id"], "action")
    require(action["receipt_snapshot_sha256"] == binding["receipt_snapshot_sha256"], "receipt_snapshot_sha256")
    require(artifact["sha256"] == action["result_sha256"]
            and artifact["sha256"] == fingerprint({key: value for key, value in artifact.items() if key != "sha256"})
            and artifact["action_id"] == action["id"], "artifact")
    for key in ("request_sha256", "code_identity", "source_snapshot_sha256"):
        require(artifact[key] == action[key], key)
    result = artifact["tool_result"]
    require(result["schema_version"] == "project-source-evidence-result-v1" and result["status"] == "completed"
            and result["tool_id"] == GENERIC_TOOL_ID, "tool_result")
    state_observation = unique(action["observations"], "selection_id", binding["selection_id"])
    observation = unique(result["observations"], "selection_id", binding["selection_id"])
    require(state_observation["action_id"] == action["id"]
            and {key: value for key, value in state_observation.items() if key not in {"id", "action_id"}} == observation
            and observation["kind"] == "source_observed" and observation["producer"] == "source_extractor"
            and observation["interpretation_status"] == "extraction_only_not_scientific_approval", "observation")
    require(len(observation["evidence_refs"]) == 1, "evidence_ref")
    evidence = observation["evidence_refs"][0]
    for key in ("receipt_snapshot_sha256", "source_id", "source_sha256", "selection_id", "locator"):
        require(evidence[key] == binding[key], key)
    require(sha256(source_bytes).hexdigest() == evidence["source_sha256"], "source_bytes")
    require(evidence["locator"].get("kind") == "text_lines", "text_lines_only")
    extraction = tabular_source.extract_selection(source_bytes, evidence["locator"])
    exact_text = observation["exact_text"]
    require(extraction["text"] == exact_text
            and sha256(exact_text.encode()).hexdigest() == binding["exact_text_sha256"], "exact_text_sha256")
    return extraction, state_observation["id"]


def verify_quantity(extraction, request):
    """Return an exact source span only when the matched occurrence is unique."""
    text = extraction["text"]
    proposal = request["proposal"]
    if (not isinstance(proposal, list) or len(proposal) != 2 or type(proposal[0]) is not int
            or proposal[0] < 0 or proposal[1] not in {"day", "business day", "calendar day", "workweek", "week",
                                                       "month", "year", "hour"}):
        raise ValueError("Proposal requires a nonnegative integer and a supported singular duration unit.")
    for key in ("conditions", "claim_anchors"):
        anchors = request[key]
        if (not isinstance(anchors, list) or not 1 <= len(anchors) <= 8
                or any(not isinstance(item, str) or len(item) > 1000 or not search.lexical.tokens(item) for item in anchors)):
            raise ValueError(f"{key} requires one to eight nonempty literal phrases.")
    if "after_quantity" in request:
        after = request["after_quantity"]
        if not isinstance(after, str) or len(after) > 1000 or not search.lexical.tokens(after):
            raise ValueError("after_quantity requires a nonempty literal phrase.")

    result = {"status": "waiting", "quantity_matches_proposal": None, "span": None}
    if any(index == MAX_CANDIDATES for index, _ in enumerate(QUANTITY.finditer(text))):
        return {**result, "reason": "candidate_budget_exceeded", "candidate_limit": MAX_CANDIDATES}
    pool = candidates(text)
    matched = scoped_pool(request, text, pool)
    result.update(candidate_count=len(pool), eligible_candidate_ids=[item["id"] for item in matched])
    if not matched:
        return {**result, "reason": "no_scoped_occurrence"}
    quantities = {tuple(item["quantity"]) for item in matched}
    result["quantity_matches_proposal"] = tuple(proposal) in quantities if len(quantities) == 1 else None
    if len(matched) != 1:
        return {**result, "reason": "ambiguous_occurrence", "distinct_scoped_quantity_count": len(quantities)}
    item = matched[0]
    start, stop = item["quantity_span"]
    origin = extraction["start_char"]
    return {**result, "status": "supported" if result["quantity_matches_proposal"] else "rejected",
            "reason": "precise_occurrence", "quantity": item["quantity"], "raw": item["raw"],
            "span": [start, stop], "source_span": [origin + start, origin + stop]}


def verify(project, artifact, source_bytes, binding, request):
    try:
        extraction, observation_id = bind_source(project, artifact, source_bytes, binding)
    except UnconfirmedReadback as error:
        return {"status": "waiting", "reason": "identity_unconfirmed", "field": str(error), "span": None}
    except (KeyError, TypeError, ValueError, AttributeError, ResearchError):
        return {"status": "waiting", "reason": "invalid_readback", "span": None}
    return {"binding": binding, "observation_id": observation_id,
            **verify_quantity(extraction, request), "new_source_actions": 0,
            "interpretation_status": "literal_phrase_match_only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for path in ("project", "artifact", "source", "binding", "request"):
        parser.add_argument(f"--{path}", type=Path, required=True)
    args = parser.parse_args()
    value = verify(json.loads(args.project.read_bytes()), json.loads(args.artifact.read_bytes()),
                   args.source.read_bytes(), json.loads(args.binding.read_bytes()), json.loads(args.request.read_bytes()))
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
