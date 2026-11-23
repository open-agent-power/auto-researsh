"""Replay a one-read follow-up decision on frozen GovInfo development cases."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import search_govinfo as search


ARMS = ("citation_first_then_bm25", "scoped_bm25", "scoped_rrf")
RRF_K = 60


def scoped_rankings(question, candidates):
    if not candidates:
        return [], []
    text_rank = search.lexical.retrieve(question, search.build_search_index(candidates), "bm25")
    titles = {section: {"title": search.describe(section, candidates)["title"], "text": ""}
              for section in candidates}
    heading_rank = search.lexical.retrieve(question, search.lexical.build_index(titles), "bm25")
    return text_rank, heading_rank


def choose(required, reference, candidates, text_rank, heading_rank):
    if required is not None:
        exact = required if required in candidates else None
        return dict.fromkeys(ARMS, exact)
    scores = Counter()
    for ranking in (text_rank, heading_rank):
        for rank, section in enumerate(ranking, 1):
            scores[section] += 1 / (RRF_K + rank)
    top_text = next(iter(text_rank), None)
    top_merged = min(scores, key=lambda section: (-scores[section], section), default=None)
    return dict(zip(ARMS, (reference if reference in candidates else top_text, top_text, top_merged), strict=True))


def outcome(section, reference, available, case):
    if section is None:
        return {"action": "wait", "reads": 0, "success": case.get("required_section") in case.get("withheld", [])}
    evidence = search.read_section(section, available)
    gold = section == case["gold"]
    return {"action": "follow" if section == reference else "search", "section": section, "reads": 1,
            "success": gold and case["gold"] not in case.get("withheld", []),
            "evidence": evidence}


def evaluate(design, raw_archives):
    protocol = design["protocol"]
    if (tuple(protocol["arms"]) != ARMS or protocol["rrf_k"] != RRF_K
            or protocol["followup_reads"] != 1 or set(raw_archives) != set(design["archives"])):
        raise ValueError("Expected the frozen one-read protocol and exactly its declared volumes.")
    volumes = {}
    for key, raw in raw_archives.items():
        if sha256(raw).hexdigest() != design["archives"][key]["sha256"]:
            raise ValueError(f"Archive bytes differ from the frozen design: {key}")
        volumes[key] = search.volume_sections(raw)
    rows = []
    ids = set()
    for case in design["cases"]:
        sections = volumes[case["archive"]]
        gold, lead = case["gold"], case["lead"]
        if (case["id"] in ids or lead == gold or lead not in sections or gold not in sections
                or not case["paragraphs"] or not all(0 < p <= len(search.read_section(gold, sections)["paragraphs"])
                                                    for p in case["paragraphs"])):
            raise ValueError(f"Bad lead, gold or paragraph for {case['id']}")
        ids.add(case["id"])
        part = sections[lead][0][0]
        required = case.get("required_section")
        if sections[gold][0][0] != part or (required is not None and sections[required][0][0] != part):
            raise ValueError(f"The label or requested exact source is outside the declared Part: {case['id']}")
        available = {key: value for key, value in sections.items() if key not in case.get("withheld", [])}
        scoped = {key: value for key, value in available.items() if key != lead and value[0][:1] == (part,)}
        trace = search.follow_first_citation(lead, available)
        reference = trace.get("target")
        text_rank, heading_rank = scoped_rankings(case["question"], scoped) if required is None else ([], [])
        choices = choose(required, reference, scoped, text_rank, heading_rank)
        rows.append({"case": case["id"], "archive": case["archive"], "question": case["question"], "part": part,
                     "lead": {key: val for key, val in trace.items() if key != "record"},
                     "question_requires": required, "withheld": case.get("withheld", []),
                     "gold": {"section": gold, "paragraphs": case["paragraphs"]},
                     "text_rank": text_rank, "heading_rank": heading_rank,
                     "arms": {name: outcome(choice, reference, scoped, case) for name, choice in choices.items()}})
    summary = {arm: dict(Counter(("success" if row["arms"][arm]["success"] else "miss") for row in rows))
               for arm in ARMS}
    return {"study_id": design["study_id"], "protocol": protocol, "archives": design["archives"],
            "cases": rows, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", type=Path, required=True)
    parser.add_argument("--archive", action="append", nargs=2, metavar=("KEY", "XML"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    design = args.design.read_bytes()
    archives = {key: Path(path).read_bytes() for key, path in args.archive}
    result = evaluate(json.loads(design), archives)
    result["design_sha256"] = sha256(design).hexdigest()
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
