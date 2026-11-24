"""Index the headings of an exact public CFR volume and verify a requested coordinate."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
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


def resolve(catalog, base, section, request, public_intake):
    from .oks_source_entry import Resolution, _hit
    from .tabular_quality_adapter import MAX_PACKET_BYTES
    entry_id = public.ENTRY_ID
    receipt = {**request, "schema_version": SCHEMA, "entry_id": entry_id}
    recall = None
    try:
        require(requested_section(request["question"]) == section, "OKS_QUESTION_SCOPE_MISMATCH",
                "The requested coordinate is outside this volume.")
        if public_intake is not None:
            receipt["public_acquisition"] = public_intake(catalog, entry_id, base)
        archive = catalog._file(base.archive_path, public.ARCHIVE_SHA256, public.ARCHIVE_BYTES)
        headings = projection(archive)
        if section not in headings:
            return Resolution({**receipt, "status": "waiting", "code": "GOVINFO_SECTION_NOT_FOUND",
                               "missing_evidence": [f"A uniquely numbered heading for § {section} in the 2025 Title 17 volume 1 XML."]})
        cards, files = _cards()
        files.update({path_for(number): raw for number, raw in headings.items()})
        index = _open_index(catalog, files)
        receipt["lookup_count"] = 1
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
        return catalog._govinfo_result(entry, receipt, recall, raw, quote, packet, refs, hits[0]["uri"])
    except (OSError, ValueError, ResearchError) as error:
        return Resolution({**receipt, "status": "waiting", "code": getattr(error, "code", "OKS_ENTRY_UNAVAILABLE")}, raw_recall=recall)


def valid_selection(receipt):
    source = receipt.get("source")
    selected = receipt.get("heading_collection")
    if not (isinstance(source, dict) and isinstance(selected, dict)
            and set(selected) == {"count", "section", "raw_rank"} and selected["count"] == COUNT
            and type(selected["raw_rank"]) is int and 1 <= selected["raw_rank"] <= 4
            and isinstance(source.get("section"), str) and SECTION.fullmatch(source["section"])):
        return False
    section = source["section"]
    cards, _ = _cards()
    recipes = receipt.get("reviewed_recipes")
    if not (type(recipes) is list and len(recipes) == len(cards) and all(type(item) is dict for item in recipes)):
        return False
    return (receipt["entry_id"] == public.ENTRY_ID and selected["section"] == section == requested_section(receipt["question"])
            and source["archive_url"] == public.URL and source["archive_sha256"] == public.ARCHIVE_SHA256
            and source["native_packet_sha256"] == public.PACKET_SHA256 and source["uri"] == "oks://" + path_for(section)
            and source["quote"].startswith(f"# § {section} ") and "\n" not in source["quote"]
            and sha256((source["quote"] + "\n").encode()).hexdigest() == source["source_sha256"]
            and all(item.get("uri") == "oks://" + card.wiki_path and item.get("card_sha256") == card.sha256
                    for item, card in zip(receipt["reviewed_recipes"], cards, strict=True)))
