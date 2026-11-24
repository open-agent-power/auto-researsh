"""Index the headings of an exact public CFR volume and verify a requested coordinate."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unicodedata
from xml.etree import ElementTree

from . import govinfo_public_ingest as public
from .contracts import ResearchError
from .research_project import require, safe_path
from .source_evidence_adapter import _read_file


SCHEMA = "local-oks-govinfo-volume-heading-v1"
FOLDER = "govinfo-volume-headings-v1"
COUNT = 733
SECTION = re.compile(r"[0-9]{1,4}\.[0-9]{1,12}\Z")
COORD = re.compile(r"(?:§\s*|\bsection\s+|第\s*)([0-9]{1,4}\.[0-9]{1,12})(?![.\d])(?:\s*条)?", re.I)
METHODS = {
    "tabular-quality-audit": "Audit the original section inventory and recorded paragraph counts.",
    "cited-document-source-review": "Verify the requested section heading against its exact annual XML coordinate.",
}


def requested_section(question):
    """An automatically selected title needs both a public corpus and a single unambiguous coordinate."""
    if _TITLE_INTENT.fullmatch(_tidy_question(_PUBLIC_CONTEXT.sub(" ", question))):
        return None  # Coordinates inside title wording are not the section being requested.
    if not re.search(r"\b(?:title\s*17|17\s*c\.?\s*f\.?\s*r\.?)\b|(?:CFR\s*)?第\s*17\s*篇", question, re.I):
        return None
    if not re.search(r"\b(?:heading|reserved)\b|标题|保留", question, re.I):
        return None
    matches = list(COORD.finditer(question))
    if len(matches) != 1 or re.match(r"\s*(?:\(|[–—-]\s*\d)", question[matches[0].end():]):
        return None
    checks = (
        (r"(?<![.0-9])((?:19|20)[0-9]{2})(?![.0-9])", "2025"),
        (r"\btitle\s*([0-9]+)\b|第\s*([0-9]+)\s*篇|(?<![0-9])([0-9]{1,3})\s*c\.?f\.?r\.?(?![a-z])", "17"),
        (r"\bvol(?:ume)?\.?\s*([0-9]+)\b|第\s*([0-9]+)\s*卷", "1"),
        (r"\bpart\s*([0-9]+)\b|第\s*([0-9]+)\s*部分", matches[0][1].split(".", 1)[0]),
    )
    for pattern, expected in checks:
        if any(next(value for value in match.groups() if value is not None) != expected
               for match in re.finditer(pattern, question, re.I)):
            return None
    # Reject an additional unmarked section number in a range or a combined objective.
    if set(re.findall(r"(?<![0-9.])([0-9]{1,4}\.[0-9]{1,12})(?![0-9.])", question)) != {matches[0][1]}:
        return None
    return matches[0][1]



_PUBLIC_CONTEXT = re.compile(
    r"(?:\bin\s+|\bof\s+|\bfrom\s+)?(?:the\s+)?(?:2025\s+)?(?:GovInfo\s+)?"
    r"(?:(?:CFR\s+)?Title\s+17(?:,?\s+Vol(?:ume)?\.?\s+1)?|17\s+CFR)\b"
    r"|(?:在|根据|按)?(?:2025年版?)?(?:GovInfo\s*)?(?:CFR\s*)?第\s*17\s*篇第\s*1\s*卷(?:中|里)?", re.I)
_TITLE_INTENT = re.compile(
    r"(?:which|what) section (?P<english_intent>has (?:the |a )?(?:original )?(?:heading|title)(?: (?:that )?(?:mentions|contains))?|"
    r"is (?:titled|headed)|(?:heading|title) (?:mentions|contains)) (?P<english_title>.+)"
    r"|(?P<chinese_intent>哪一?条(?:的(?:原文)?标题(?:为|是|提到|包含|含有)|题为)|"
    r"哪个条文的标题(?:为|是|提到|包含|含有))(?P<chinese_title>.+)", re.I)
_CONTAINS_HEADING = re.compile(r"(?:mentions|contains|提到|包含|含有)$", re.I)


_QUOTES = (("“", "”"), ('"', '"'), ("‘", "’"), ("'", "'"), ("「", "」"), ("『", "』"))
_QUOTE_VARIANTS = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_QUOTED_TITLE = "\x00"


def _tidy_question(question):
    return " ".join(question.strip(" ,，。?.？").split()).strip(" ,，")


def _title_intent(question):
    outside, count = _PUBLIC_CONTEXT.subn(" ", question)
    if count != 1 or COORD.search(outside):
        return None
    return _TITLE_INTENT.fullmatch(_tidy_question(outside))


def _intent_parts(match):
    phrase = match["english_title"] or match["chinese_title"]
    intent = match["english_intent"] or match["chinese_intent"]
    return phrase, "contains" if _CONTAINS_HEADING.search(intent) else "exact"


def _literal_title(text):
    normalized = unicodedata.normalize("NFKC", text).translate(_QUOTE_VARIANTS).casefold()
    return " ".join(normalized.split()).removesuffix(".").rstrip()


def _quote_bounds(question, left, right):
    start = question.find(left)
    if start < 0:
        return None
    depth = 1
    for index in range(start + 1, len(question)):
        char = question[index]
        if char == right:
            if right in ("'", "’") and question[index-1].isalnum() and question[index+1:index+2].isalnum():
                continue  # An apostrophe within a word belongs to the title.
            depth -= 1
            if depth == 0:
                return start, index
        elif char == left:
            depth += 1
    return None


def _heading_request(question):
    if _QUOTED_TITLE in question:
        return None
    for left, right in _QUOTES:
        span = _quote_bounds(question, left, right)
        if span is None:
            continue
        start, end = span
        match = _title_intent(question[:start] + _QUOTED_TITLE + question[end+1:])
        if match is None:
            continue
        phrase, rule = _intent_parts(match)
        if phrase != _QUOTED_TITLE:
            continue
        title = question[start+1:end].strip()
        if 1 <= len(title) <= 256 and title.isprintable() and any(char.isalnum() for char in title):
            return _literal_title(title), rule, "literal"
        return None
    match = _title_intent(question)
    if match is None:
        return None
    phrase, rule = _intent_parts(match)
    phrase = phrase.strip().strip(" .")
    if phrase.startswith(tuple(left for left, _ in _QUOTES)):
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z ,’'&/-]{2,149}", phrase) or re.search(r"\b(?:and (?:does|do|what|why|how|who|when|where|which|whether|is|are|can|must|will)|is this|explain)\b", phrase, re.I):
        return None
    return _word_sequence(phrase), rule, "words"


def requested_heading(question, *, with_rule=False):
    """Interpret a title lookup within one corpus, allowing literal punctuation only inside a complete quotation."""
    parsed = _heading_request(question)
    return (parsed[:2] if with_rule else parsed[0]) if parsed else None


def _word_sequence(text, *, legacy=False):
    return " ".join(re.findall(r"[a-z]+" if legacy else r"[a-z0-9]+", text.lower()))


def _title_text(quote, normalization):
    title = quote.split(" ", 3)[-1]
    if normalization == "literal":
        return _literal_title(title)
    return _word_sequence(title, legacy=normalization == "legacy")


def _matches_title(phrase, title, rule):
    return title == phrase if rule == "exact" else bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", title))


def _matching_headings(phrase, headings, *, rule, normalization="words"):
    return [number for number, raw in headings.items() if _matches_title(phrase, _title_text(raw.decode(), normalization), rule)]


def key(section):
    return "cfr17s" + section.replace(".", "p")


def path_for(section):
    return "raw/" + key(section) + ".md"


def _cards():
    from .oks_source_entry import RecipeCard
    assets = {}
    cards = []
    for method, use in METHODS.items():
        path = f"wiki/legal/strategies/{method}.md"
        raw = (f'---\ntitle: GovInfo section heading {method}\ntype: strategy\narea: legal\n'
               f'status: provisional\nsource_type: auto\ncreated: "2026-11-24"\n---\n'
               f'Reviewed native recipe {method} for public GovInfo annual section heading questions. {use}\n').encode()
        assets[path] = raw
        cards.append(RecipeCard(method, path, sha256(raw).hexdigest()))
    return cards, assets


def projection(archive):
    from .oks_source_entry import _text
    document = ElementTree.fromstring(public._archive(archive))
    headings = {}
    for node in document.iter("SECTION"):
        label = _text(node.find("SECTNO"))
        number = label.removeprefix("§ ")
        if not label.startswith("§ ") or not SECTION.fullmatch(number):
            continue
        heading = _text(node.find("SUBJECT")) or _text(node.find("RESERVED"))
        require(heading and number not in headings, "GOVINFO_VOLUME_INDEX_MISMATCH", "The heading is empty or ambiguous.")
        headings[number] = f"# {label} {heading}\n".encode()
    require(len(headings) == COUNT, "GOVINFO_VOLUME_INDEX_MISMATCH", "The pinned volume's section inventory changed.")
    return headings


def _open_index(catalog, files):
    # Stage the complete public collection before publication. A cache is never shared with private OKS.
    folder = safe_path(catalog.root / FOLDER)
    with public._locked(catalog.root, ".govinfo-volume-headings.lock"):
        if not folder.exists():
            with TemporaryDirectory(prefix=".govinfo-volume-", dir=catalog.root) as temporary:
                stage = Path(temporary) / FOLDER
                for name, data in files.items():
                    dest = stage / name
                    dest.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
                    dest.write_bytes(data)
                stage.rename(folder)
                public._sync_directory(catalog.root)
        # All ranks are meaningful only when the matching collection is intact.
        for name, data in files.items():
            require(_read_file(folder / name, len(data)) == data, "GOVINFO_VOLUME_INDEX_MISMATCH",
                    "A published heading or reviewed recipe differs from the original projection.")
    from .oks_source_entry import LocalOKSSourceCatalog
    return LocalOKSSourceCatalog(kb_root=folder, executable=catalog.executable,
                                 executable_sha256=catalog.executable_sha256, entries={})


def resolve(catalog, base, section, request, public_intake, *, heading=None):
    from .oks_source_entry import Resolution, _hit
    from .tabular_quality_adapter import MAX_PACKET_BYTES
    entry_id = public.ENTRY_ID
    receipt = {**request, "schema_version": SCHEMA, "entry_id": entry_id}
    recall = None
    try:
        title_query = _heading_request(request["question"]) if heading is not None else None
        require((section is not None and requested_section(request["question"]) == section)
                or (title_query is not None and title_query[0] == heading), "OKS_QUESTION_SCOPE_MISMATCH",
                "The requested coordinate is outside this volume.")
        if public_intake is not None:
            receipt["public_acquisition"] = public_intake(catalog, entry_id, base)
        archive = catalog._file(base.archive_path, public.ARCHIVE_SHA256, public.ARCHIVE_BYTES)
        headings = projection(archive)
        if heading is None and section not in headings:
            return Resolution({**receipt, "status": "waiting", "code": "GOVINFO_SECTION_NOT_FOUND",
                               "missing_evidence": [f"A uniquely numbered heading for § {section} in the 2025 Title 17 volume 1 XML."]})
        cards, files = _cards()
        files.update({path_for(number): raw for number, raw in headings.items()})
        index = _open_index(catalog, files)
        receipt["lookup_count"] = 1
        query = f"{heading} GovInfo" if heading is not None else f"{key(section)} {section} GovInfo"
        recall = index._recall(query)
        first_uris = []
        if heading is not None:
            first_uris = [hit.get("uri") for hit in recall["episodic"] if hit.get("type") == "raw"]
            matching = _matching_headings(heading, headings, rule=title_query[1], normalization=title_query[2])
            if len(matching) != 1:
                candidates = [{"section": number, "heading": headings[number].decode().rstrip()} for number in matching[:8]]
                code = "GOVINFO_HEADING_AMBIGUOUS" if matching else "GOVINFO_HEADING_NOT_FOUND"
                missing = ("More distinctive heading wording or a section number in the reviewed volume." if matching
                           else "Wording from an original heading in the reviewed volume.")
                return Resolution({**receipt, "status": "waiting", "code": code, "matching_count": len(matching),
                                   "public_heading_candidates": candidates, "missing_evidence": [missing]}, raw_recall=recall)
            section = matching[0]
            if "oks://" + path_for(section) not in first_uris:
                # The reviewed XML has a unique literal match outside the semantic window. Verify it in a second local recall.
                receipt["lookup_count"] += 1
                recall = index._recall(f"{key(section)} {section} GovInfo")
        path = path_for(section)
        raw = headings[section]
        quote = raw.decode().rstrip("\n")
        hits = [hit for hit in recall["episodic"] if _hit("episodic", hit, path) and hit.get("type") == "raw"
                and hit.get("source_path") == path and quote.casefold() in str(hit.get("snippet", "")).casefold()]
        require(len(hits) == 1, "OKS_SOURCE_MISSING", "OKS did not return the exact original heading.")
        refs = index._matched_recipes(cards, recall, next(iter(METHODS)))
        packet = catalog._file(base.native_packet_path, public.PACKET_SHA256, MAX_PACKET_BYTES)
        entry = replace(base, section=section, raw_path=path, raw_sha256=sha256(raw).hexdigest(), recipe_cards=tuple(cards))
        receipt["heading_collection"] = {"count": COUNT, "section": section, "raw_rank": hits[0]["rank"]}
        if heading is not None:
            receipt["heading_collection"].update(unique_heading_words=heading, initial_raw_uris=first_uris,
                                                matching_rule=title_query[1], title_normalization=title_query[2])
        return catalog._govinfo_result(entry, receipt, recall, raw, quote, packet, refs, hits[0]["uri"])
    except (OSError, ValueError, ResearchError) as error:
        return Resolution({**receipt, "status": "waiting", "code": getattr(error, "code", "OKS_ENTRY_UNAVAILABLE")}, raw_recall=recall)


def valid_selection(receipt):
    source = receipt.get("source")
    selected = receipt.get("heading_collection")
    coordinate_fields = {"count", "section", "raw_rank"}
    heading_fields = coordinate_fields | {"unique_heading_words", "initial_raw_uris"}
    if not (isinstance(source, dict) and isinstance(selected, dict)
            and set(selected) in (coordinate_fields, heading_fields, heading_fields | {"matching_rule"},
                                  heading_fields | {"matching_rule", "title_normalization"})
            and selected["count"] == COUNT
            and type(selected["raw_rank"]) is int and 1 <= selected["raw_rank"] <= 4
            and isinstance(source.get("section"), str) and SECTION.fullmatch(source["section"])):
        return False
    section = source["section"]
    if "unique_heading_words" in selected:
        title_query = _heading_request(receipt["question"])
        initial = selected["initial_raw_uris"]
        if not (title_query and isinstance(initial, list) and len(initial) <= 4
                and all(isinstance(uri, str) and re.fullmatch(r"oks://raw/cfr17s[0-9]{1,4}p[0-9]{1,12}\.md", uri) for uri in initial)):
            return False
        phrase, expected_rule, expected_normalization = title_query
        rule = selected.get("matching_rule", "contains")
        normalization = selected.get("title_normalization", "legacy")
        if "title_normalization" not in selected:
            phrase = _word_sequence(phrase, legacy=True)
        expected_lookups = 1 if source.get("uri") in initial else 2
        bound = (receipt.get("lookup_count") == expected_lookups and phrase == selected["unique_heading_words"]
                 and ("matching_rule" not in selected or rule == expected_rule)
                 and ("title_normalization" not in selected or normalization == expected_normalization)
                 and isinstance(source.get("quote"), str) and _matches_title(phrase, _title_text(source["quote"], normalization), rule))
    else:
        bound = requested_section(receipt["question"]) == section
    cards, _ = _cards()
    recipes = receipt.get("reviewed_recipes")
    if not (type(recipes) is list and len(recipes) == len(cards) and all(type(item) is dict for item in recipes)):
        return False
    return (receipt["entry_id"] == public.ENTRY_ID and selected["section"] == section and bound
            and source["archive_url"] == public.URL and source["archive_sha256"] == public.ARCHIVE_SHA256
            and source["native_packet_sha256"] == public.PACKET_SHA256 and source["uri"] == "oks://" + path_for(section)
            and source["quote"].startswith(f"# § {section} ") and "\n" not in source["quote"]
            and sha256((source["quote"] + "\n").encode()).hexdigest() == source["source_sha256"]
            and all(item.get("uri") == "oks://" + card.wiki_path and item.get("card_sha256") == card.sha256
                    for item, card in zip(receipt["reviewed_recipes"], cards, strict=True)))
