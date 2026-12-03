"""Check whether paragraph agreement can safely avoid a fixed follow-up evidence read."""

import argparse
from pathlib import Path
import sys
import json

from run_govinfo_followup_decisions import prepare, read_json, save_json, score
from read_govinfo_scoped import resolve_request, search


def paragraph_top(item, scope):
    _, _, error, query, _ = resolve_request(scope, item["query"], None, None)
    if error:
        raise ValueError(f'Cannot recover original query scope: {item["case"]}')
    passages = {f"{section}:p{number}": {"title": "", "text": search.element_text(paragraph)}
                for section, (_, node) in scope.items()
                for number, paragraph in enumerate(node.findall("P"), 1)
                if search.element_text(paragraph)}
    ranked = search.lexical.retrieve(query, search.lexical.build_index(passages), "bm25") if passages else []
    return ranked[0] if ranked else None


def evaluate(packet, evaluation, receipts):
    rows = score(packet, evaluation, receipts)["cases"]
    for item, (case, scope, _), row in zip(packet["cases"], evaluation, rows, strict=True):
        top = paragraph_top(item, scope)
        agent = row["agent"]
        observed = item["observed"]["section"]
        accepted = agent["action"] == "keep" and f'{observed}:p{agent["decision"]["paragraph"]}' == top
        row.update(paragraph_top=top, accepted_agent_keep=accepted, guarded=agent if accepted else row["fixed"],
                   first_labeled_evidence_present=observed == case["expected"])
    summary = {arm: {field: sum(row[arm][field] for row in rows) for field in ("success", "reads")}
               for arm in ("fixed", "agent", "guarded")}
    summary["first_labeled_evidence_present"] = sum(row["first_labeled_evidence_present"] for row in rows)
    summary["accepted_agent_keep"] = sum(row["accepted_agent_keep"] for row in rows)
    return {"design": packet["design"], "summary": summary, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("design", "xml", "packet", "receipts", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    packet, evaluation = prepare(read_json(args.design), args.xml.read_bytes())
    if read_json(args.packet) != packet:
        raise ValueError("The inference packet differs from the original observations.")
    scored = evaluate(packet, evaluation, args.receipts)
    save_json(args.output, scored)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(scored["summary"]))


if __name__ == "__main__":
    main()
