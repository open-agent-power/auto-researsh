"""Compare field-based retrieval and title ranking with the same one-read candidate pool."""

import argparse
from pathlib import Path
import re
import sys
import json

from run_govinfo_followup_decisions import prepare, read_json, save_json
from read_govinfo_scoped import resolve_request, search


NUMBER = r"(?:\d[\d,.]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|sixty|ninety)"
FIELD = {
    "duration": re.compile(rf"\b{NUMBER}\s+(?:(?:calendar|business|working|consecutive|fiscal)\s+)?(?:hours?|days?|weeks?|months?|years?)\b", re.I),
    "date": re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?=\b)", re.I),
    "percentage": re.compile(rf"\b{NUMBER}\s*(?:percent\b|%)", re.I),
    "amount": re.compile(rf"\$\s*\d|\b{NUMBER}\s+(?:(?:thousand|million|billion)\s+)?dollars?\b", re.I),
    "recipient": re.compile(r"\b(?:to|by)\s+(?:the\s+)?(?:(?:[A-Z][\w-]*|of|for|and|the)\s+){0,9}(?:[A-Z][\w-]{1,}|Administrator|Director)\b"),
}


def first_rank(query, docs):
    ranked = search.lexical.retrieve(query, search.lexical.build_index(docs), "bm25") if docs else []
    return ranked[0] if ranked else None


def paragraph_choices(query, candidates, field):
    passages, locators = {}, {}
    for section, (_, node) in candidates.items():
        for number, paragraph in enumerate(node.findall("P"), 1):
            text = search.element_text(paragraph)
            if text:
                key = f"{section}:p{number}"
                passages[key] = {"title": "", "text": text}
                locators[key] = {"section": section, "paragraph": number}
    signaled = {key: row for key, row in passages.items() if FIELD[field].search(row["text"])}
    plain, filtered = first_rank(query, passages), first_rank(query, signaled)
    return locators.get(plain), locators.get(filtered), len(signaled)


def course_of_action(case, scoped, observed, proposed, cache):
    missing = case.get("required_section") in case.get("withheld", [])
    if proposed is None:
        return {"action": "wait", "reads": 0, "success": missing, "selected": None, "evidence": None}
    if proposed == observed:
        return {"action": "keep", "reads": 0, "success": not missing and observed == case["expected"],
                "selected": proposed, "evidence": None}
    if proposed not in cache:
        cache[proposed] = search.read_section(proposed, scoped)
    evidence = cache[proposed]
    target_in_followup = proposed == case["expected"] and any(p["p"] == case["paragraph"] for p in evidence["paragraphs"])
    return {"action": "read", "reads": 1, "success": not missing and (observed == case["expected"] or target_in_followup),
            "selected": proposed, "evidence": evidence}


def evaluate(design, xml):
    packet, evaluation = prepare(design, xml)
    rows = []
    for item, (case, scope, fixed) in zip(packet["cases"], evaluation, strict=True):
        field = case["field"]
        _, _, error, query, _ = resolve_request(scope, item["query"], None, None)
        if error or field not in FIELD:
            raise ValueError("An explicitly bounded query and supported evidence field are required.")
        available = {row["section"]: scope[row["section"]] for row in item["candidates"]}
        observed = item["observed"]["section"]
        titles = {row["section"]: {"title": row["title"], "text": ""} for row in item["candidates"]}
        plain, filtered, matches = paragraph_choices(query, available, field)
        label = case["expected"]
        proposed = {"fixed_rrf": fixed}
        if item["required_section"] is not None:
            proposed.update(title_only=fixed, paragraph=fixed, field=fixed)
        else:
            proposed.update(title_only=first_rank(query, titles) or fixed,
                            paragraph=plain["section"] if plain else fixed,
                            field=filtered["section"] if filtered else fixed)
        cache = {}
        outcomes = {arm: course_of_action(case, scope, observed, section, cache)
                    for arm, section in proposed.items()}
        rows.append({"case": item["case"], "field": field, "initial": item["observed"],
                     "target": label, "target_paragraph": case["paragraph"],
                     "target_in_candidates": label in available, "candidate_pool": item["candidates"],
                     "initial_covers_target": observed == label, "withheld": bool(case.get("withheld")),
                     "highest_paragraph": plain, "highest_field_match": filtered, "matching_paragraphs": matches,
                     "arms": outcomes})
    return {"design": design["id"], "cases": rows,
            "summary": {arm: {key: sum(row["arms"][arm][key] for row in rows) for key in ("success", "reads")}
                        for arm in ("fixed_rrf", "title_only", "paragraph", "field")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("design", "xml", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(read_json(args.design), args.xml.read_bytes())
    save_json(args.output, result)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
