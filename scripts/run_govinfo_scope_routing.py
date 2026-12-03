"""Evaluate a real first search hit, user-provided Part scope and bounded rank fusion."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import run_govinfo_followup_pilot as pilot


search = pilot.search
ARMS = ("inherit_first_part", "global_bm25", "provided_scope_bm25",
        "provided_scope_rrf", "provided_scope_bounded_rrf")
BOUNDED_TOP = 5
PART = re.compile(r"^part\s+(\d+[a-z]?)\s*[—–-]\s*(.+)$", re.I)


def part_name(value):
    headings, _ = value
    return headings[0] if headings and PART.fullmatch(headings[0]) else None


def scope_normal(text):
    return " ".join(search.lexical.tokens(text))


def scope_catalog(sections):
    aliases = {}
    for value in sections.values():
        heading = part_name(value)
        if heading is None:
            continue
        match = PART.fullmatch(heading)
        for alias in ("part " + match[1], match[2], heading):
            aliases.setdefault(scope_normal(alias), set()).add(heading)
    return aliases


def bounded_choice(merged, full, depth):
    if merged in full[:depth]:
        return merged
    return next(iter(full), None)


def choices(case, available, catalog):
    question = case["query"]
    # The first hit always comes from the same full-volume search for all arms.
    first_rank = search.lexical.retrieve(question, search.build_search_index(available), "bm25")
    lead = next(iter(first_rank), None)
    inherited = part_name(available[lead]) if lead is not None else None
    hint = case.get("scope")
    matches = catalog.get(scope_normal(hint), set()) if hint is not None else set()
    resolved = next(iter(matches)) if len(matches) == 1 else None
    scope_unknown = hint is not None and resolved is None
    exact = case.get("required_section")
    base_note = {"first_hit": lead, "first_part": inherited, "scope_hint": hint, "resolved_part": resolved,
                 "global_rank": first_rank, "scoped_text_rank": [], "scoped_title_rank": []}

    if scope_unknown:
        return base_note, (lead, lead, None, None, None), "scope_not_resolved"
    if exact is not None:
        selected = exact if exact in available else None
        scoped = selected if selected and (resolved is None or part_name(available[selected]) == resolved) else None
        reason = "exact_source_unavailable" if selected is None else "scope_conflict" if scoped is None else None
        return base_note, (selected, selected, scoped, scoped, scoped), reason

    inherited_docs = {key: value for key, value in available.items() if part_name(value) == inherited}
    inherited_rank, _ = pilot.scoped_rankings(question, inherited_docs) if inherited is not None else (first_rank, [])
    scoped_docs = available if resolved is None else {
        key: value for key, value in available.items() if part_name(value) == resolved}
    text_rank, title_rank = pilot.scoped_rankings(question, scoped_docs)
    fusion = pilot.choose(None, None, scoped_docs, text_rank, title_rank)["scoped_rrf"]
    base_note.update(scoped_text_rank=text_rank, scoped_title_rank=title_rank)
    final = (next(iter(inherited_rank), None), lead, next(iter(text_rank), None),
             fusion, bounded_choice(fusion, text_rank, BOUNDED_TOP))
    return base_note, final, None


def evaluate(design, raw):
    protocol = design["protocol"]
    if (tuple(protocol["arms"]) != ARMS or protocol["rrf_k"] != pilot.RRF_K
            or protocol["bounded_top"] != BOUNDED_TOP or protocol["exact_source_reads"] != 1
            or sha256(raw).hexdigest() != design["input"]["sha256"]):
        raise ValueError("Protocol or archive bytes differ from the frozen study.")
    sections = search.volume_sections(raw)
    if len(sections) != design["input"]["indexed_sections"]:
        raise ValueError("Unexpected number of indexed sections.")
    catalog = scope_catalog(sections)
    result = []
    ids = set()
    for case in design["cases"]:
        if case["id"] in ids:
            raise ValueError("Duplicate case ID.")
        ids.add(case["id"])
        gold = case["expected"]
        expected_section = gold.get("section")
        if expected_section is not None:
            paras = search.read_section(expected_section, sections).get("paragraphs", [])
            if not gold["paragraphs"] or not all(1 <= p <= len(paras) for p in gold["paragraphs"]):
                raise ValueError(f"Invalid original paragraph locator for {case['id']}.")
        withheld = set(case.get("withheld", []))
        available = {k: v for k, v in sections.items() if k not in withheld}
        trace, selected, wait_reason = choices(case, available, catalog)
        expected_part = part_name(sections[expected_section]) if expected_section is not None else None
        row = {"case": case["id"], "query": case["query"], "expected": gold, "expected_part": expected_part,
               "first_wrong_part": bool(expected_part and trace["first_hit"] and trace["first_part"] != expected_part),
               "trace": trace, "arms": {}}
        for arm, section in zip(ARMS, selected, strict=True):
            if section is None:
                ok = wait_reason is not None and gold.get("wait") == wait_reason
                row["arms"][arm] = {"action": "wait", "reads": 0, "reason": wait_reason or "no_hit", "pass": ok}
                continue
            opened = search.read_section(section, available)
            row["arms"][arm] = {"action": "read", "reads": 1, "evidence": opened,
                                "pass": opened["status"] == "found" and section == expected_section,
                                "wrong_part": bool(expected_part and part_name(available[section]) != expected_part),
                                "read_when_should_wait": "wait" in gold}
        result.append(row)
    summary = {}
    for arm in ARMS:
        items = [item["arms"][arm] for item in result]
        summary[arm] = {"passed": sum(item["pass"] for item in items),
                        "wrong_part_reads": sum(item.get("wrong_part", False) for item in items),
                        "read_when_should_wait": sum(item.get("read_when_should_wait", False) for item in items),
                        "total_reads": sum(item["reads"] for item in items)}
    return {"study_id": design["study_id"], "archive_sha256": design["input"]["sha256"],
            "first_wrong_part_count": sum(item["first_wrong_part"] for item in result),
            "summary": summary, "cases": result}


def compare_fusion(fresh, prior=None):
    """Replay a fixed top-5 bound separately from the original scope study."""
    panels = {"fresh": []}
    for row in fresh["cases"]:
        entry = {"case": row["case"], "expected": row["expected"]}
        for label, arm in (("full", "provided_scope_bm25"), ("rrf", "provided_scope_rrf"),
                           ("bounded_rrf", "provided_scope_bounded_rrf")):
            record = row["arms"][arm]
            entry[label] = {"section": record.get("evidence", {}).get("section"), "pass": record["pass"]}
        panels["fresh"].append(entry)
    if prior is not None:
        if prior["protocol"]["rrf_k"] != pilot.RRF_K or prior["protocol"]["followup_reads"] != 1:
            raise ValueError("Unexpected prior pilot protocol.")
        panels["prior_development"] = []
        for row in prior["cases"]:
            arms = row["arms"]
            rrf, full = arms["scoped_rrf"], arms["scoped_bm25"]
            rank = row["text_rank"]
            winner = rrf if row["question_requires"] is not None or rrf.get("section") in rank[:BOUNDED_TOP] else full
            outputs = {name: {"section": data.get("section"), "pass": data["success"]}
                       for name, data in (("rrf", rrf), ("full", full), ("bounded_rrf", winner))}
            panels["prior_development"].append({"case": row["case"], **outputs})
    summary = {key: {label: sum(row[label]["pass"] for row in rows) for label in ("rrf", "full", "bounded_rrf")}
               for key, rows in panels.items()}
    return {"bounded_top": BOUNDED_TOP, "summary": summary, "panels": panels}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", type=Path, required=True)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fusion-output", type=Path)
    parser.add_argument("--prior", type=Path)
    args = parser.parse_args()
    design = args.design.read_bytes()
    result = evaluate(json.loads(design), args.xml.read_bytes())
    result["design_sha256"] = sha256(design).hexdigest()
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(result["summary"], indent=2))
    if args.fusion_output is not None:
        comparison = compare_fusion(result, json.loads(args.prior.read_bytes()) if args.prior else None)
        with args.fusion_output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(comparison, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps(comparison["summary"], indent=2))


if __name__ == "__main__":
    main()
