"""Compare scope-blind and scoped evidence selection within one shared GovInfo candidate pool."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from read_govinfo_scoped import select_scope
from run_govinfo_followup_decisions import MAX_CANDIDATES, REFERENCE, save_json
from run_govinfo_followup_pilot import RRF_K, choose, scoped_rankings, search
from score_govinfo_field_routing import FIELD, paragraph_choices


ARMS = ("fixed_rrf", "field", "scope_field")


def find_paragraph(section, number, sections):
    return next((item for item in search.read_section(section, sections).get("paragraphs", [])
                 if item["p"] == number), None)


def validate_cases(cases, sections):
    ids = set()
    for case in cases:
        request, label = case["request"], case["label"]
        if case["id"] in ids or request["field"] not in FIELD:
            raise ValueError(f"Duplicate ID or unsupported field in {case['id']}.")
        ids.add(case["id"])
        members, _, error = select_scope(sections, request["part"], request["subpart"])
        if error or not members:
            raise ValueError(f"Invalid user scope in {case['id']}.")
        withheld = case.get("withheld", [])
        if any(section not in sections for section in withheld):
            raise ValueError(f"Withheld source does not exist in {case['id']}.")
        if "wait" in label:
            expected_reason = "exact_source_unavailable" if request["required_section"] in withheld else (
                "exact_source_outside_scope" if request["required_section"] not in members else None)
            if label["wait"] != expected_reason:
                raise ValueError(f"Control does not match the original source and scope in {case['id']}.")
        else:
            source = find_paragraph(label["section"], label["paragraph"], sections)
            if label["section"] not in members or source is None or label["quote_needle"] not in source["text"]:
                raise ValueError(f"Frozen target paragraph is outside scope or does not match in {case['id']}.")
        for item in case["distractors"]:
            if item["section"] not in sections or ("paragraph" in item and
                    find_paragraph(item["section"], item["paragraph"], sections) is None):
                raise ValueError(f"Unverifiable distractor in {case['id']}.")


def rrf(alternatives, text_rank, title_rank):
    return choose(None, None, alternatives, [key for key in text_rank if key in alternatives],
                  [key for key in title_rank if key in alternatives])["scoped_rrf"]


def field_choice(request, eligible, lead, text_rank, title_rank):
    if not eligible:
        return None, None, "no_eligible_shared_candidate", 0
    _, typed, matches = paragraph_choices(request["query"], eligible, request["field"])
    if typed is not None:
        return typed["section"], typed["paragraph"], "field_paragraph", matches
    rest = {key: value for key, value in eligible.items() if key != lead}
    fallback = rrf(rest, text_rank, title_rank)
    if fallback is not None:
        return fallback, None, "fallback_rrf", matches
    if lead in eligible:
        return lead, None, "eligible_lead_without_typed_paragraph", matches
    return None, None, "no_eligible_ranked_candidate", matches


def actions(request, available):
    declared, path, error = select_scope(available, request["part"], request["subpart"])
    if error:
        raise ValueError(f"User scope is unavailable in the evaluation archive: {error}.")
    text_rank, _ = scoped_rankings(request["query"], available)
    lead = next(iter(text_rank), None)
    initial = search.read_section(lead, available) if lead else None
    alternatives = {key: value for key, value in available.items() if key != lead}
    rest_text, rest_title = scoped_rankings(request["query"], alternatives)
    fixed = rrf(alternatives, rest_text, rest_title)
    order = [fixed, *rest_text[:3], *rest_title[:3]]
    if initial:
        order.extend("§ " + match for item in initial["paragraphs"] for match in REFERENCE.findall(item["text"]))
    followup_ids = [key for key in dict.fromkeys(order) if key in alternatives][:MAX_CANDIDATES]
    required = request.get("required_section")
    if required is not None:
        if required not in available:
            proposal = (None, None, "exact_source_unavailable", 0)
        elif required not in declared:
            proposal = (None, None, "exact_source_outside_scope", 0)
        else:
            if required != lead and required not in followup_ids:
                followup_ids = [required, *followup_ids[:MAX_CANDIDATES - 1]]
            proposal = (required, None, "exact_source", 0)
        choices = dict.fromkeys(ARMS, proposal)
    else:
        candidates = {key: available[key] for key in ([lead] if lead else []) + followup_ids}
        scoped = {key: value for key, value in candidates.items() if key in declared}
        choices = {"fixed_rrf": (fixed, None, "fixed_rrf", 0),
                   "field": field_choice(request, candidates, lead, rest_text, rest_title),
                   "scope_field": field_choice(request, scoped, lead, rest_text, rest_title)}
    pool = [search.describe(key, available) for key in followup_ids]
    trace = {"initial": initial, "scope": list(path), "shared_candidates": pool,
             "lead_in_scope": lead in declared, "eligible_followup_count": sum(key in declared for key in followup_ids)}
    return initial, declared, trace, choices


def measure(proposal, initial, scope, available, label):
    selected, paragraph, reason, matching_count = proposal
    observed = initial["section"] if initial else None
    if selected is None:
        action, evidence = "wait", None
    elif selected == observed:
        action, evidence = "keep", None
    else:
        action, evidence = "read", search.read_section(selected, available)
    cite = next((row for row in (evidence or initial or {}).get("paragraphs", [])
                 if row["p"] == label.get("paragraph")), None)
    correct = selected == label.get("section") and cite is not None and (
        action == "read" or (action == "keep" and paragraph == label["paragraph"]))
    result = {"action": action, "followup_reads": int(action == "read"), "reason": reason,
              "selected_section": selected, "selected_paragraph": paragraph, "field_signal_paragraphs": matching_count,
              "out_of_scope_read": bool(action == "read" and selected not in scope), "evidence": evidence,
              "retained_original_section": label.get("section") in {observed, selected} if "section" in label else None}
    if "wait" in label:
        result["success"] = action == "wait" and reason == label["wait"]
    else:
        result["success"] = correct
        result["evidence_paragraph"] = cite if correct else None
    return result


def evaluate(design, archive):
    protocol, source = design["protocol"], design["source"]
    if (tuple(protocol["arms"]) != ARMS or protocol["rrf_k"] != RRF_K or protocol["max_followup_reads"] != 1
            or protocol["followup_candidates"] != MAX_CANDIDATES or source["bytes"] != len(archive)
            or source["sha256"] != sha256(archive).hexdigest()):
        raise ValueError("The archive or retrieval protocol differs from the frozen input.")
    sections = search.volume_sections(archive)
    if len(sections) != source["sections"]:
        raise ValueError("Unexpected number of indexed sections.")
    validate_cases(design["cases"], sections)
    rows = []
    for case in design["cases"]:
        request, label = case["request"], case["label"]
        available = {key: value for key, value in sections.items() if key not in case.get("withheld", [])}
        observed, declared, trace, choices = actions(request, available)
        identity = json.dumps({"input": source["sha256"], "case": case["id"], "request": request,
                               "withheld": case.get("withheld", [])}, sort_keys=True, ensure_ascii=False)
        rows.append({"case": case["id"], "request_sha256": sha256(identity.encode()).hexdigest(),
                     "request": request, "label": label, "distractors": case["distractors"], **trace,
                     "target_in_pool": bool(label.get("section") and label["section"] in {
                         (observed or {}).get("section"), *(row["section"] for row in trace["shared_candidates"])}),
                     "arms": {arm: measure(choices[arm], observed, declared, available, label) for arm in ARMS}})
    positive = [row for row in rows if "section" in row["label"]]
    controls = [row for row in rows if "wait" in row["label"]]
    summary = {arm: {"positive_pass": sum(row["arms"][arm]["success"] for row in positive),
                     "positive_retained_section": sum(row["arms"][arm]["retained_original_section"] for row in positive),
                     "controls_pass": sum(row["arms"][arm]["success"] for row in controls),
                     "followup_reads": sum(row["arms"][arm]["followup_reads"] for row in rows),
                     "out_of_scope_reads": sum(row["arms"][arm]["out_of_scope_read"] for row in rows)} for arm in ARMS}
    return {"design": design["id"], "source": source, "summary": summary,
            "positives": len(positive), "controls": len(controls), "coverage_of_shared_pool": sum(r["target_in_pool"] for r in positive),
            "initial_reads_per_arm": sum(bool(r["initial"]) for r in rows), "models_used": 0, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("design", "xml", "output"):
        parser.add_argument("--" + argument, type=Path, required=True)
    args = parser.parse_args()
    design = args.design.read_bytes()
    result = evaluate(json.loads(design), args.xml.read_bytes())
    result["design_sha256"] = sha256(design).hexdigest()
    save_json(args.output, result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
