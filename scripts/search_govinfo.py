"""Look up sections in a fixed GovInfo CFR XML volume, then read a chosen section."""

import argparse
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import retrieval_lexical as lexical


def element_text(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def volume_sections(raw):
    sections = {}

    def visit(node, headings):
        if node.tag in {"PART", "SUBPART", "SUBJGRP"}:
            heading = element_text(node.find("HD"))
            if heading:
                headings = (*headings, heading)
        if node.tag == "SECTION":
            section = element_text(node.find("SECTNO"))
            if not section or section in sections:
                raise ValueError(f"Missing or duplicate section identity: {section!r}")
            sections[section] = (headings, node)
        else:
            for child in node:
                visit(child, headings)

    visit(ET.fromstring(raw), ())
    return sections


def build_search_index(sections):
    docs = {}
    for section, (headings, node) in sections.items():
        body = " ".join(element_text(child) for child in node if child.tag not in {"SECTNO", "SUBJECT"})
        docs[section] = {"title": " ".join((*headings, element_text(node.find("SUBJECT")))), "text": body}
    return lexical.build_index(docs)


def describe(section, sections):
    headings, node = sections[section]
    return {"section": section, "scope": list(headings),
            "title": element_text(node.find("SUBJECT")) or element_text(node.find("RESERVED"))}


def read_section(section, sections):
    section = section.strip()
    if section not in sections and not section.startswith("§§"):
        section = "§ " + section.removeprefix("§").strip()
    if section not in sections:
        return {"status": "missing_section", "section": section}
    _, node = sections[section]
    paragraphs = [{"p": i, "text": element_text(p)} for i, p in enumerate(node.findall("P"), 1)]
    return {"status": "found", **describe(section, sections), "paragraphs": paragraphs}


def follow_first_citation(hit, sections):
    """Read one explicit local section referenced by the first paragraph of the top hit."""
    source = read_section(hit, sections)
    paragraphs = source.get("paragraphs", [])
    first = paragraphs[0] if paragraphs else None
    trace = {"source": hit, "paragraph": first, "status": "waiting"}
    if not first:
        return {**trace, "reason": "no_first_paragraph"}
    prose = first["text"]
    # Resolve only a single unqualified reference. Ranges, lists and foreign titles
    # need source review. Opening a section does not establish that it answers the query.
    if (prose.count("§") != 1 or re.search(r"\b(?:CFR\b|C\.F\.R\.|title\s+\d+\b)", prose, re.I)
            or re.search(r",\s*(?:(?:and|or)\s+)?\d+[a-z]?\.\d", prose, re.I)):
        return {**trace, "reason": "no_unambiguous_local_reference"}
    match = re.search(r"\b(?:under|in|see|to|by|with|at|from)\s+§\s*"
                      r"(\d+[a-z]?\.\d+[a-z]?(?:-\d+[a-z]?)?)(?:\([a-zA-Z0-9]+\))*"
                      r"(?:\s+of\s+this\s+part)?(?=\s*[,;:.](?:\s|$)|\s*$)", prose, re.I)
    if not match:
        return {**trace, "reason": "no_unambiguous_local_reference"}
    target = "§ " + match[1]
    if target.split(".")[0] != hit.split(".")[0] or target == hit:
        return {**trace, "reason": "outside_part_or_self_reference", "target": target}
    if target not in sections:
        return {**trace, "reason": "cited_section_missing", "target": target}
    return {**trace, "status": "source_opened", "target": target, "record": read_section(target, sections)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--query")
    action.add_argument("--read", metavar="SECTION")
    parser.add_argument("--follow-citation", action="store_true",
                        help="With --query, inspect one local citation from the first hit's opening paragraph.")
    args = parser.parse_args()
    if args.follow_citation and args.query is None:
        parser.error("--follow-citation requires --query")
    sections = volume_sections(args.xml.read_bytes())
    if args.read is not None:
        result = read_section(args.read, sections)
    else:
        hits = lexical.retrieve(args.query, build_search_index(sections), "bm25")
        result = {"query": args.query, "hits": [describe(doc, sections) for doc in hits]}
        if args.follow_citation:
            result["followup"] = (follow_first_citation(hits[0], sections) if hits else
                                  {"status": "waiting", "reason": "no_hits"})
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
