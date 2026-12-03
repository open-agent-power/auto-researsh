"""Compare exact-citation, lexical, and condition-bound numeric verification on real text."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import search_govinfo as search
from run_govinfo_followup_decisions import save_json


ARMS = ("paragraph_presence", "fixed_sentence_bm25", "condition_claim")
MAX_CANDIDATES = 8
WORD_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
    range(21), strict=True))
WORD_NUMBERS.update(thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
QUANTITY = re.compile(
    r"\b(?P<number>\d[\d,]*|" + "|".join(WORD_NUMBERS) + r")"
    r"(?:\s*\(\d+\))?[\s-]+(?P<unit>(?:(?:business|calendar)\s+)?days?|workweeks?|weeks?|months?|years?|hours?)\b",
    re.I,
)
SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bU\.S\.)\s+(?=[A-Z(])")


def duration(match):
    number = match["number"].lower()
    amount = WORD_NUMBERS[number] if number in WORD_NUMBERS else int(number.replace(",", ""))
    return [amount, match["unit"].lower().rstrip("s")]


def candidates(paragraph):
    """Keep the paragraph-level offsets of each actual number-plus-unit occurrence."""
    ends = list(SENTENCE_END.finditer(paragraph))
    starts = [0, *(marker.end() for marker in ends)]
    stops = [*(marker.start() for marker in ends), len(paragraph)]
    result = []
    for start, stop in zip(starts, stops, strict=True):
        sentence = paragraph[start:stop]
        for match in QUANTITY.finditer(sentence):
            if len(result) == MAX_CANDIDATES:
                return result
            lo, hi = start + match.start(), start + match.end()
            result.append({"id": len(result) + 1, "quantity": duration(match), "raw": paragraph[lo:hi],
                           "quantity_span": [lo, hi], "sentence_span": [start, stop], "sentence": sentence})
    return result


def fixed_choice(question, pool):
    sentences = {f"{item['sentence_span'][0]:08d}": {"title": "", "text": item["sentence"]} for item in pool}
    ranking = search.lexical.retrieve(question, search.lexical.build_index(sentences), "bm25") if sentences else []
    return next((item for item in pool if item["sentence_span"][0] == int(ranking[0])), None) if ranking else None


def scoped_pool(request, paragraph, pool):
    anchors = request["conditions"] + request["claim_anchors"]
    token_anchors = [" " + " ".join(search.lexical.tokens(anchor)) + " " for anchor in anchors]
    after = search.lexical.tokens(request.get("after_quantity", ""))
    matched = []
    for item in pool:
        sentence = " " + " ".join(search.lexical.tokens(item["sentence"])) + " "
        if all(anchor in sentence for anchor in token_anchors):
            continued = search.lexical.tokens(paragraph[item["quantity_span"][1]:item["sentence_span"][1]])
            if not after or continued[:len(after)] == after:
                matched.append(item)
    return matched


def outcome(request, item, reason, matched=()):
    status = "waiting" if item is None else "supported" if item["quantity"] == request["proposal"] else "rejected"
    return {"status": status, "reason": reason, "selected": item, "eligible_candidate_ids": [i["id"] for i in matched]}


def decide(request, original):
    if original is None:
        return [], {arm: outcome(request, None, "exact_paragraph_unavailable") for arm in ARMS}
    paragraph = original["text"]
    pool = candidates(paragraph)
    existing = next((item for item in pool if item["quantity"] == request["proposal"]), None)
    fixed = fixed_choice(request["question"], pool)
    if not request["conditions"] or not request["claim_anchors"]:
        scoped = outcome(request, None, "condition_not_supplied")
    else:
        matched = scoped_pool(request, paragraph, pool)
        distinct = {tuple(item["quantity"]) for item in matched}
        if len(distinct) == 1:
            scoped = outcome(request, matched[0], "condition_and_claim_match", matched)
        else:
            scoped = outcome(request, None, "multiple_scoped_quantities" if matched else "no_scoped_quantity", matched)
    return pool, {"paragraph_presence": outcome(request, existing, "quantity_in_paragraph" if existing else "quantity_absent"),
                  "fixed_sentence_bm25": outcome(request, fixed, "sentence_bm25" if fixed else "no_ranked_candidate"),
                  "condition_claim": scoped}


def read_citation(sections, citation):
    section, paragraph = citation
    read = search.read_section(section, sections)
    return next((item for item in read["paragraphs"] if item["p"] == paragraph), None)


def labels(cases, sections):
    expected = {}
    for case in cases:
        req, label = case["request"], case["label"]
        original = read_citation(sections, req["citation"])
        if case["id"] in expected or original is None:
            raise ValueError(f"Duplicate case or invalid source locator: {case['id']}.")
        anchor = label.get("needle", label.get("source_context"))
        text = original["text"]
        if anchor and text.count(anchor) != 1:
            raise ValueError(f"Frozen source anchor is absent or not unique: {case['id']}.")
        if ("quantity" in label and label["status"] != ("supported" if label["quantity"] == req["proposal"] else "rejected")):
            raise ValueError(f"Frozen proposal and expected status disagree: {case['id']}.")
        expected[case["id"]] = text.index(anchor) if "quantity" in label else None
    return expected


def grade(result, label, position):
    selected = result["selected"]
    status = result["status"] == label["status"]
    if label["status"] == "waiting":
        exact = status and result["reason"] == label["reason"]
    else:
        exact = bool(status and selected and selected["quantity"] == label["quantity"] and selected["quantity_span"][0] == position)
    return {**result, "status_correct": status, "strict_pass": exact,
            "false_support": result["status"] == "supported" and label["status"] != "supported",
            "wrong_occurrence_on_correct_status": bool(status and selected and not exact)}


def evaluate(design, raw):
    source, protocol = design["source"], design["protocol"]
    if (source["sha256"] != sha256(raw).hexdigest() or source["bytes"] != len(raw)
            or tuple(protocol["arms"]) != ARMS or protocol["maximum_source_reads"] != 1
            or protocol["maximum_candidates"] != MAX_CANDIDATES):
        raise ValueError("Archive or protocol differs from the frozen design.")
    sections = search.volume_sections(raw)
    if len(sections) != source["sections"]:
        raise ValueError("Unexpected number of indexed sections.")
    positions = labels(design["cases"], sections)
    rows = []
    for case in design["cases"]:
        request, label = case["request"], case["label"]
        original = None if request.get("withhold_citation") else read_citation(sections, request["citation"])
        pool, decisions = decide(request, original)
        receipt = json.dumps({"source_sha256": source["sha256"], "request": request}, ensure_ascii=False, sort_keys=True).encode()
        position = positions[case["id"]]
        rows.append({"case": case["id"], "request": request, "label": label, "request_sha256": sha256(receipt).hexdigest(),
                     "original": original, "paragraph_sha256": sha256(original["text"].encode()).hexdigest() if original else None,
                     "actual_source_reads": int(original is not None), "shared_candidates": pool,
                     "label_quantity_in_pool": any(item["quantity_span"][0] == position for item in pool) if position is not None else None,
                     "arms": {arm: grade(result, label, position) for arm, result in decisions.items()}})
    summary = {arm: {key: sum(row["arms"][arm][key] for row in rows)
                    for key in ("status_correct", "strict_pass", "false_support", "wrong_occurrence_on_correct_status")} for arm in ARMS}
    return {"design": design["id"], "source": source, "cases": rows, "summary": summary,
            "source_reads_per_arm": sum(row["actual_source_reads"] for row in rows), "model_calls": 0,
            "labeled_numeric_cases_in_pool": sum(row["label_quantity_in_pool"] is True for row in rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("design", "xml", "output"):
        parser.add_argument("--" + argument, type=Path, required=True)
    args = parser.parse_args()
    design = args.design.read_bytes()
    result = evaluate(json.loads(design), args.xml.read_bytes())
    save_json(args.output, {**result, "design_sha256": sha256(design).hexdigest()})
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
