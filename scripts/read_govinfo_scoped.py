"""Open one GovInfo source selected by BM25 within an explicitly supplied scope."""

import argparse
import json
from pathlib import Path
import re
import sys

from run_govinfo_scope_routing import scope_catalog, scope_normal, search


SUBPART = re.compile(r"^subpart\s+([a-z0-9]+)\s*[—–-]\s*(.+)$", re.I)
LEADING_SCOPE = re.compile(r"^\s*(?:under|within)\s+((?:subpart|part)\b[^,:?]*?)\s*[:,]\s*(.+)$", re.I | re.S)
EXPLICIT_SCOPE = re.compile(r"(?:(subpart\s+[a-z0-9]+)\s+of\s+)?(part\s+\d+[a-z]?)", re.I)


def describe_first(query, sections):
    if not query or not sections:
        return None
    ranked = search.lexical.retrieve(query, search.build_search_index(sections), "bm25")
    return ranked[0] if ranked else None


def select_scope(sections, part, subpart):
    if part is None and subpart is None:
        return sections, (), None
    known_parts = scope_catalog(sections)
    if part is None:
        candidates = sections
    else:
        found = known_parts.get(scope_normal(part), set())
        if len(found) != 1:
            return {}, (), "ambiguous_part" if found else "unknown_part"
        heading = next(iter(found))
        candidates = {key: value for key, value in sections.items() if value[0][:1] == (heading,)}
        if subpart is None:
            return candidates, (heading,), None

    wanted = scope_normal(subpart)
    matches = set()
    for headings, _ in candidates.values():
        path = headings[:2]
        if len(path) != 2:
            continue
        match = SUBPART.fullmatch(path[1])
        if match is None:
            continue
        aliases = (path[1], "Subpart " + match[1], match[2])
        if wanted in map(scope_normal, aliases):
            matches.add(path)
    if len(matches) != 1:
        return {}, (), "ambiguous_subpart" if matches else "unknown_subpart"
    path = next(iter(matches))
    return {key: value for key, value in candidates.items() if value[0][:2] == path}, path, None


def resolve_request(sections, query, part, subpart):
    explicit_docs, explicit_scope, error = select_scope(sections, part, subpart)
    origin = "argument" if part is not None or subpart is not None else "unspecified"
    clause = LEADING_SCOPE.fullmatch(query) if query else None
    if clause is None or error is not None:
        return explicit_docs, explicit_scope, error, query, origin
    requested = EXPLICIT_SCOPE.fullmatch(clause[1])
    origin = "query_and_argument" if origin == "argument" else "query"
    if requested is None:
        return {}, (), "ambiguous_query_scope", query, origin
    query_docs, query_scope, error = select_scope(sections, requested[2], requested[1])
    if error is not None:
        return {}, (), error, clause[2], origin
    shorter = min(len(explicit_scope), len(query_scope))
    if explicit_scope[:shorter] != query_scope[:shorter]:
        return {}, (), "scope_conflict", clause[2], origin
    if len(explicit_scope) >= len(query_scope):
        return explicit_docs, explicit_scope, None, clause[2], origin
    return query_docs, query_scope, None, clause[2], origin


def open_one(sections, *, query=None, part=None, subpart=None, section=None):
    first = describe_first(query, sections)
    scoped, path, error, retrieval_query, origin = resolve_request(sections, query, part, subpart)
    result = {"first": search.describe(first, sections) if first else None,
              "resolved_scope": list(path), "scope_origin": origin, "method": "hierarchy_bm25", "reads": 0}
    if error is not None:
        return {**result, "status": "waiting", "reason": error}
    if section is not None:
        requested = section.strip()
        if not requested.startswith("§§"):
            requested = "§ " + requested.removeprefix("§").strip()
        if requested not in scoped:
            reason = "outside_scope" if requested in sections else "exact_source_unavailable"
            return {**result, "status": "waiting", "reason": reason, "requested": requested}
        selected = requested
    else:
        selected = first if scoped is sections else describe_first(retrieval_query, scoped)
        if selected is None:
            return {**result, "status": "waiting", "reason": "no_hit"}
    return {**result, "status": "opened", "reads": 1, "source": search.read_section(selected, scoped)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--query")
    parser.add_argument("--part")
    parser.add_argument("--subpart")
    parser.add_argument("--section")
    args = parser.parse_args()
    if not (args.query or args.section):
        parser.error("Provide --query or --section.")
    sections = search.volume_sections(args.xml.read_bytes())
    result = open_one(sections, query=args.query, part=args.part, subpart=args.subpart, section=args.section)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
