"""Replay saved explicit GovInfo scope questions and diagnose paragraph ranking."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from read_govinfo_scoped import open_one, resolve_request, search


def compare_passage(case, sections, section_pass):
    scoped, _, error, query, _ = resolve_request(sections, case["query"], case["part"], None)
    if error is not None:
        raise ValueError(f'Unresolvable labeled case {case["id"]}: {error}')
    passages = {}
    locators = {}
    for section, (_, node) in scoped.items():
        for number, node_p in enumerate(node.findall("P"), 1):
            key = f"{section}:p{number}"
            prose = search.element_text(node_p)
            if prose:
                passages[key] = {"title": "", "text": prose}
                locators[key] = {"section": section, "p": number, "text": prose}
    ranked = search.lexical.retrieve(query, search.lexical.build_index(passages), "bm25") if passages else []
    selected = locators[ranked[0]] if ranked else {}
    same_section = selected.get("section") == case["expected"]
    return {
        "case": case["id"],
        "expected": {"section": case["expected"], "p": case["paragraph"]},
        "section_bm25_pass": section_pass,
        "passage_bm25_section_pass": same_section,
        "passage_bm25_exact_locator_pass": same_section and selected["p"] == case["paragraph"],
        "selected": selected or None,
        "top_5": ranked[:5],
    }


def evaluate(design, archive):
    if hashlib.sha256(archive).hexdigest() != design["archive_sha256"]:
        raise ValueError("GovInfo archive does not match the question design.")
    sections = search.volume_sections(archive)
    answers = []
    diagnostic = []
    for case in design["cases"]:
        actual = open_one(sections, query=case["query"], part=case["part"])
        expected = case["expected"]
        if case["paragraph"] is None:
            passed = actual["reads"] == 0 and actual.get("reason") == expected
        else:
            passed = actual["reads"] == 1 and actual["source"]["section"] == expected
            diagnostic.append(compare_passage(case, sections, passed))
        answers.append({"case": case["id"], "pass": passed, "expected": expected, "actual": actual})
    return {
        "explicit_query": {"passed": sum(row["pass"] for row in answers), "cases": answers},
        "passage_diagnostic": {
            "summary": {
                field: sum(row[field] for row in diagnostic)
                for field in ("section_bm25_pass", "passage_bm25_section_pass", "passage_bm25_exact_locator_pass")
            },
            "cases": diagnostic,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", type=Path, required=True)
    parser.add_argument("--xml", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(json.loads(args.design.read_text(encoding="utf-8")), args.xml.read_bytes())
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
