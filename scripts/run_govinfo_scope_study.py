"""Compare fixed GovInfo search methods against source-reviewed development questions."""

import argparse
import json
from pathlib import Path
from statistics import mean

import run_w05_govinfo_pilot as pilot
import search_govinfo as search


def rank_of(ranking, section):
    return ranking.index(section) + 1 if section in ranking else None


def evaluate(raw, design):
    if pilot.sha(raw) != design["source_sha256"]:
        raise ValueError("The XML differs from the source used to review the questions.")
    sections = search.volume_sections(raw)
    docs = pilot.corpus(raw)
    if set(sections) != set(docs) or len(docs) != design["sections"]:
        raise ValueError("Section identities differ between search methods.")
    rows = design["questions"]
    if not rows or len({q["id"] for q in rows}) != len(rows):
        raise ValueError("Unique question IDs required.")
    judgments = {}
    for q in rows:
        paragraphs = search.read_section(q["direct"], sections).get("paragraphs", [])
        if (q["direct"] == q["wrong_scope"] or q["wrong_scope"] not in sections
                or not q["paragraphs"] or not all(0 < p <= len(paragraphs) for p in q["paragraphs"])):
            raise ValueError(f"Missing or conflicting source judgment for {q['id']}")
        judgments[q["id"]] = {"direct": [q["direct"]], "wrong_scope": [q["wrong_scope"]], "supporting": []}

    protocol = {**pilot.rm3.PROTOCOL, "original_term_policy": "always_retain"}
    frozen = {"queries": [{"query_id": q["id"], "query": q["query"]} for q in rows],
              "judgments": judgments, "protocol": protocol}
    pairs = pilot.compare(docs, frozen)["queries"]
    index = search.build_search_index(sections)
    results = []
    for q, pair in zip(rows, pairs, strict=True):
        ranks = {"section_bm25": pair["bm25"]["ranking"], "section_rm3_always_retain": pair["rm3"]["ranking"],
                 "hierarchy_bm25": search.lexical.retrieve(q["query"], index, "bm25")}
        if q["id"] != pair["query_id"] or list(ranks) != design["arms"]:
            raise ValueError("Rankings do not match the declared comparison.")
        scores = {}
        for arm, ranking in ranks.items():
            direct = rank_of(ranking, q["direct"])
            wrong = rank_of(ranking, q["wrong_scope"])
            scores[arm] = {"ranking": ranking, "direct_rank": direct, "wrong_scope_rank": wrong,
                           "rr10": 1 / direct if direct and direct <= 10 else 0,
                           "wrong_before_direct": bool(wrong and (not direct or wrong < direct))}
        results.append({"id": q["id"], "arms": scores})

    summary = {}
    for arm in design["arms"]:
        values = [row["arms"][arm] for row in results]
        summary[arm] = {"mrr10": mean(v["rr10"] for v in values),
                        "first_correct": sum(v["direct_rank"] == 1 for v in values),
                        "wrong_before_direct": sum(v["wrong_before_direct"] for v in values)}
    return {"source_sha256": design["source_sha256"], "sections": len(sections),
            "questions": len(rows), "protocol": protocol, "summary": summary, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--design", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    design_bytes = args.design.read_bytes()
    result = evaluate(args.xml.read_bytes(), json.loads(design_bytes))
    result["design_sha256"] = pilot.sha(design_bytes)
    pilot.write_once(args.output, result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
