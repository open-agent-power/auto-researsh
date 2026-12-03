"""Discover a bounded numerical table from UCI's public energy catalog."""

from base64 import b64encode
import csv
from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser
from io import StringIO
from math import isfinite
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from . import numeric_association_adapter, oks_source_entry as oks, tabular_quality_adapter as tabular, workbench_private_csv as questions
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require
from .research_recipe import parse_json


HOST = "archive.ics.uci.edu"
BASE = f"https://{HOST}"
DIRECTORY = "/datasets?search=energy&skip=0&take=25&sort=desc&orderBy=NumHits"
PROVIDER = "uci-energy-directory"
SCHEMA = "local-oks-uci-topic-resolution-v1"
LICENSE = "https://creativecommons.org/licenses/by/4.0/legalcode"
MAX_PAGE_BYTES = 1024 * 1024
MAX_TABLE_BYTES = 256 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 32
_DIRECTORY_DATA = "/api/trpc/donated_datasets.search"
_DATASET_DATA = "/api/trpc/donated_datasets.findById"
_CREATOR_DATA = ("/api/trpc/keywords.findByDatasetId,variables.findTableByDatasetId,variableInfo.findTupleByDatasetId,"
                 "edits.findByDatasetId,edits.findByDatasetId,creators.findByDatasetId,descriptive.findTupleByDatasetId,"
                 "evals.findByDatasetId,citation.findByDatasetId,files.findByDatasetId,files.findTableByDatasetId,"
                 "notes.findByDatasetId,papers.findByDatasetId,papers.findSummariesByDatasetId")
_SLUG = re.compile(r"[a-z0-9]+(?:[+_-][a-z0-9]+)*\Z")
_DOI = re.compile(r"10\.24432/C[A-Z0-9]{5}\Z")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_ /()-]{0,63}\Z")
_NUMERIC_TYPES = {"Continuous", "Integer", "Real"}


def digest(raw):
    return sha256(raw).hexdigest()


def _problem(code, message):
    return ResearchError("UCI_DIRECTORY_" + code, message)


class _PublicPage(HTMLParser):
    def __init__(self, raw, paths):
        super().__init__(convert_charrefs=True)
        require(type(raw) is bytes and 0 < len(raw) <= MAX_PAGE_BYTES,
                "UCI_DIRECTORY_PAGE_INVALID", "The official metadata page exceeds its allowed size.")
        self.paths = set(paths)
        self.bodies = {}
        self.active = None
        self.anchor = False
        self.license_titles = []
        try:
            self.feed(raw.decode("utf-8"))
            self.close()
        except (UnicodeError, ValueError, RecursionError):
            raise _problem("PAGE_INVALID", "The official metadata page is not valid UTF-8 listing data.") from None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and "data-sveltekit-fetched" in attrs and attrs.get("type") == "application/json":
            path = urlsplit(attrs.get("data-url", "")).path
            if path in self.paths:
                require(path not in self.bodies, "UCI_DIRECTORY_PAGE_INVALID", "Duplicate official dataset metadata block.")
                self.active = path
                self.bodies[path] = []
        elif tag == "a" and attrs.get("href") == LICENSE:
            self.anchor = True

    def handle_data(self, data):
        if self.active is not None:
            self.bodies[self.active].append(data)
        if self.anchor:
            self.license_titles.append(data.strip())

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = None
        elif tag == "a":
            self.anchor = False

    def result(self, path):
        code = "UCI_DIRECTORY_PAGE_INVALID"
        require(path in self.bodies, code, "The required official metadata block is missing.")
        wrapped = parse_json("".join(self.bodies[path]).encode(), maximum=MAX_PAGE_BYTES, code=code)
        require(type(wrapped) is dict and wrapped.get("status") == 200 and type(wrapped.get("body")) is str,
                code, "The embedded official publication record is unavailable.")
        # This trusted publisher is a SvelteKit page. Parse only the known non-executable JSON block.
        try:
            import json
            values = json.loads(wrapped["body"])
            require(type(values) is list and 0 < len(values) <= 32, code, "Unexpected official catalog record shape.")
            return [item["result"]["data"]["json"] for item in values]
        except (ValueError, KeyError, TypeError, RecursionError):
            raise _problem("PAGE_INVALID", "Unexpected official catalog record shape.") from None


@dataclass(frozen=True)
class Variable:
    name: str
    description: str
    role: str
    kind: str
    unit: str


@dataclass(frozen=True)
class Candidate:
    dataset_id: int
    slug: str
    title: str
    abstract: str
    context: str
    doi: str
    rows: int
    variables: tuple[Variable, ...]

    @property
    def page_path(self):
        return f"/dataset/{self.dataset_id}/{self.slug}"

    @property
    def csv_path(self):
        return f"/static/public/{self.dataset_id}/data.csv"


def _clean(value, limit):
    return type(value) is str and 0 < len(value.strip()) <= limit and not any(c < " " and c not in "\r\n\t" for c in value)


def _candidate(row):
    if type(row) is not dict or row.get("Status") != "APPROVED" or row.get("isAvailablePython") is not True or row.get("isTabular") is not True:
        return None
    dataset_id, slug, title, abstract, doi = (row.get(key) for key in ("ID", "slug", "Name", "Abstract", "DOI"))
    context_info = row.get("descriptive_questions")
    context = (context_info or {}).get("otherInfo") if type(context_info) is dict else None
    context = context.strip() if _clean(context, 4500) else ""
    rows, fields = row.get("NumInstances"), row.get("variables")
    if not (type(dataset_id) is int and 0 < dataset_id <= 100_000 and type(slug) is str and len(slug) <= 100 and _SLUG.fullmatch(slug)
            and _clean(title, 160) and _clean(abstract, 3500) and type(doi) is str and _DOI.fullmatch(doi)
            and type(rows) is int and 3 <= rows <= MAX_ROWS and type(fields) is list and 2 <= len(fields) <= MAX_COLUMNS):
        return None
    output = []
    for field in fields:
        if type(field) is not dict or field.get("datasetID") != dataset_id or field.get("demographic"):
            return None
        name, text, role, kind, unit = (field.get(key) for key in ("name", "description", "role", "type", "units"))
        if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(text, str) and len(text) <= 500
                and role in {"Feature", "Target"} and kind in _NUMERIC_TYPES and isinstance(unit, str) and len(unit) <= 48):
            return None
        output.append(Variable(name, text.strip(), role, kind, unit.strip()))
    if len({item.name for item in output}) != len(output):
        return None
    return Candidate(dataset_id, slug, title, abstract, context, doi, rows, tuple(output))


def directory(raw):
    rows, = _PublicPage(raw, {_DIRECTORY_DATA}).result(_DIRECTORY_DATA)
    require(type(rows) is dict and type(rows.get("count")) is int and type(rows.get("datasets")) is list
            and 0 < len(rows["datasets"]) <= 25 and rows["count"] == len(rows["datasets"]),
            "UCI_DIRECTORY_PAGE_INVALID", "The approved energy directory is incomplete or exceeds its approved 25-row scope.")
    ids = [row.get("ID") if type(row) is dict else None for row in rows["datasets"]]
    require(all(type(value) is int for value in ids) and len(set(ids)) == len(ids),
            "UCI_DIRECTORY_PAGE_INVALID", "The official directory contains duplicate or missing dataset identities.")
    return rows["datasets"]


def _search_text(row):
    # Index every safely bounded publisher record, including plausible alternatives.
    title, abstract, fields = (row.get(key) for key in ("Name", "Abstract", "variables"))
    require(_clean(title, 160) and _clean(abstract, 3500) and type(fields) is list and len(fields) <= 256,
            "UCI_DIRECTORY_PAGE_INVALID", "A catalog title, abstract or variable list is unavailable or too large.")
    descriptions = [item.get("description", "").strip() for item in fields if type(item) is dict and _clean(item.get("description"), 80)]
    return (title + "\n\n" + abstract + "\n\n" + "\n".join(descriptions) + "\n").encode("utf-8")


_EN_PUBLIC_SCOPE = re.compile(r"^(?:in|on) (?:a |the )?public (?:data|dataset|sample),\s*", re.I)
_EN_LINEAR = re.compile(
    r"(?:how strong is|what is) (?:the )?(?:sample )?linear (?:association|relationship|correlation) between "
    r"([A-Za-z][\w -]{0,69}?) and ([A-Za-z][\w -]{0,69}?)"
    r"(?: in (?:(?:a|the) )?(?:public dataset|public data|dataset|sample))?[?.]?", re.I)
_ZH_LINEAR = re.compile(
    r"(?:(?:在)?(?:公开数据集?(?:的样本)?|公开样本|样本)(?:中|里)?[，,]\s*)?"
    r"([\w -]{1,70}?)(?:和|与)([\w -]{1,70}?)的(?:样本)?线性(?:关联|关系|相关(?:性)?)"
    r"(?:有多强|强度如何|是多少)[？?。]?", re.I)
# Bilingual terms for the publisher's continuous Energy Efficiency variables.
# OKS still has to recall the publication and confirm both documented column roles.
_PUBLISHER_TERMS = {
    "相对紧凑度": "Relative Compactness",
    "表面积": "Surface Area",
    "墙面积": "Wall Area",
    "墙体面积": "Wall Area",
    "屋顶面积": "Roof Area",
    "整体高度": "Overall Height",
    "建筑整体高度": "Overall Height",
    "玻璃面积": "Glazing Area",
    "窗玻璃面积": "Glazing Area",
    "供暖负荷": "Heating Load",
    "采暖负荷": "Heating Load",
    "制冷负荷": "Cooling Load",
    "冷负荷": "Cooling Load",
}


def select_linear_method(question):
    """Interpret only a bounded sample linear-association objective."""
    match = _EN_LINEAR.fullmatch(_EN_PUBLIC_SCOPE.sub("", question)) or _ZH_LINEAR.fullmatch(question)
    if not match:
        return None
    named = [name.strip() for name in match.groups()]
    if any(not name or re.search(r"\band\b|(?:以及|和|与)", name, re.I) for name in named):
        return None
    terms = [_PUBLISHER_TERMS.get(name, name) for name in named]
    if questions._key(terms[0]) == questions._key(terms[1]):
        return None
    return {"method_id": numeric_association_adapter.TOOL_ID, "statistic": "pearson_r",
            "basis": "sample_linear_association", "terms": terms}


def supports_question(question):
    return questions._pearson_names(_EN_PUBLIC_SCOPE.sub("", question)) is not None or select_linear_method(question) is not None


def question_pair(question, names):
    linear = select_linear_method(question)
    return questions._match_pearson_columns(linear["terms"], names) if linear else questions.pearson_pair(_EN_PUBLIC_SCOPE.sub("", question), names)


def resolve_question(raw, question, catalog):
    rows = directory(raw)
    linear = select_linear_method(question)
    query = " ".join(linear["terms"]) if linear else question
    catalog._check_executable()
    sources = {f"raw/uci-{row['ID']}.md": _search_text(row) for row in rows}
    with TemporaryDirectory(prefix="autoresearch-uci-directory-") as name:
        root = Path(name)
        (root / "raw").mkdir()
        for path, content in sources.items():
            (root / path).write_bytes(content)
        command = [str(catalog.executable), "recall", "--search-backend", "native", "--goal", "none",
                   "--limit", str(oks.RECALL_LIMIT), "--format", "json", "--", query]
        reply = parse_json(oks._bounded_command(command, root, byte_limit=oks.MAX_RECALL_BYTES), maximum=oks.MAX_RECALL_BYTES,
                           code="UCI_DIRECTORY_RECALL_FAILED")
    hits = reply.get("episodic") if type(reply) is dict else None
    require(type(hits) is list and len(hits) <= oks.RECALL_LIMIT and reply.get("schema_version") == "recall-response/v1"
            and reply.get("query") == query and reply.get("knowledge") == [] and type(reply.get("goal")) is dict
            and reply["goal"].get("mode") == "none"
            and reply.get("limit") == oks.RECALL_LIMIT, "UCI_DIRECTORY_RECALL_FAILED", "The local publisher directory recall is invalid.")
    verified = []
    for rank, hit in enumerate(hits, 1):
        path = hit.get("source_path") if type(hit) is dict else None
        snippet = hit.get("snippet") if type(hit) is dict else None
        require(path in sources and oks._hit("episodic", hit, path) and hit.get("type") == "raw" and hit["rank"] == rank
                and type(snippet) is str and bool(snippet) and snippet in sources[path].decode().lower(),
                "UCI_DIRECTORY_RECALL_FAILED", "A local recall excerpt is not tied to its official directory record.")
        verified.append({"uri": hit["uri"], "rank": rank, "source_sha256": digest(sources[path])})
    eligible = {}
    pairs = []
    for row in rows:
        fields = row.get("variables", [])
        names = [item["description"].strip() for item in fields
                 if type(item) is dict and _clean(item.get("description"), 80)
                 and item.get("type") in _NUMERIC_TYPES and item.get("role") in {"Feature", "Target"}]
        if question_pair(question, names):
            pairs.append(row["ID"])
        if (candidate := _candidate(row)) is not None:
            eligible[row["ID"]] = candidate
    outcome = "UCI_DIRECTORY_NO_MATCH"
    result = None
    if len(pairs) > 1:
        outcome = "UCI_DIRECTORY_AMBIGUOUS"
    elif pairs:
        candidate = eligible.get(pairs[0])
        pair = _named_pair(candidate, question) if candidate else None
        if pair is None or "simulat" not in (candidate.abstract + candidate.context).casefold():
            outcome = "UCI_DIRECTORY_SCOPE_UNSUPPORTED"
        elif any(x["uri"] == f"oks://raw/uci-{candidate.dataset_id}.md" for x in verified):
            outcome, result = "UCI_DIRECTORY_SELECTED", (candidate, pair)
    receipt = {"code": outcome, "directory_sha256": digest(raw), "candidate_count": len(rows),
               "numeric_publication_candidates": len(eligible), "exact_pairs": pairs, "recall": verified}
    return result, receipt


def _named_pair(candidate, question):
    declared = [item for item in candidate.variables if item.description]
    names = question_pair(question, [item.description for item in declared])
    if not names:
        return None
    pair = tuple(next(item for item in declared if item.description == name) for name in names)
    if select_linear_method(question) and any(item.kind not in {"Continuous", "Real"} for item in pair):
        return None
    return pair if {item.role for item in pair} == {"Feature", "Target"} else None


def primary_publication(raw, candidate=None):
    page = _PublicPage(raw, {_DATASET_DATA, _CREATOR_DATA})
    single = page.result(_DATASET_DATA)
    require(len(single) == 1, "UCI_DIRECTORY_METADATA_CHANGED", "The official item does not uniquely identify a publication.")
    current = _candidate(single[0])
    require(current is not None and (candidate is None or all(getattr(current, attr) == getattr(candidate, attr) for attr in (
        "dataset_id", "slug", "title", "abstract", "doi", "rows", "variables"))),
        "UCI_DIRECTORY_METADATA_CHANGED", "The selected dataset now differs from its official directory metadata.")
    require("Creative Commons Attribution 4.0 International" in page.license_titles,
            "UCI_DIRECTORY_LICENSE_REQUIRED", "The official dataset page does not establish CC BY 4.0 reuse.")
    lines = re.split(r"\r\n|\r|\n", raw.decode("utf-8"))
    license_lines = [idx for idx, line in enumerate(lines, 1) if len(line) <= 3000 and f'href="{LICENSE}"' in line
                     and "Creative Commons Attribution 4.0 International" in line]
    require(len(license_lines) == 1 and license_lines[0] < len(lines) and "(CC BY 4.0) license." in lines[license_lines[0]],
            "UCI_DIRECTORY_LICENSE_REQUIRED", "The official license occurrence cannot be located in the original.")
    details = page.result(_CREATOR_DATA)
    require(len(details) >= 7 and type(details[5]) is list and 0 < len(details[5]) <= 8,
            "UCI_DIRECTORY_METADATA_CHANGED", "The selected publication does not identify its dataset creators.")
    sections = details[6]
    simulation = [item[1] for item in sections if type(item) is list and len(item) == 2
                  and item[0] == "Additional Information" and type(item[1]) is str] if type(sections) is list else []
    require(len(simulation) == 1 and "simulat" in simulation[0].casefold(),
            "UCI_DIRECTORY_SCOPE_UNSUPPORTED", "The selected publication does not establish a simulation source.")
    authors = []
    for item in details[5]:
        require(type(item) is dict and _clean(item.get("firstName"), 60) and _clean(item.get("lastName"), 60),
                "UCI_DIRECTORY_METADATA_CHANGED", "The dataset creator name is unavailable.")
        authors.append(item["firstName"] + " " + item["lastName"])
    return current, {"authors": authors, "doi": current.doi, "license": LICENSE, "publication_sha256": digest(raw),
                     "publication_url": BASE + current.page_path, "csv_url": BASE + current.csv_path,
                     "publication_locator": {"kind": "text_lines", "value": str(license_lines[0])}}


def _label(value):
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def materials(raw, candidate, pair, publication, publication_raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_TABLE_BYTES,
            "UCI_DIRECTORY_TABLE_INVALID", "The official CSV is missing or exceeds its 256 KiB bound.")
    try:
        rows = csv.reader(StringIO(raw.decode("utf-8"), newline=""), strict=True)
        header = next(rows)
        require(len(header) == len(candidate.variables) and set(header) == {item.name for item in candidate.variables},
                "UCI_DIRECTORY_TABLE_INVALID", "The official CSV does not contain the exact published columns.")
        locations = [header.index(item.name) for item in pair]
        selected = []
        for row in rows:
            require(len(row) == len(header) and len(selected) < candidate.rows and all(0 < len(value) <= 64 and isfinite(float(value)) for value in row),
                    "UCI_DIRECTORY_TABLE_INVALID", "A retained source row is outside the finite numerical table contract.")
            selected.append([row[index] for index in locations])
        require(len(selected) == candidate.rows, "UCI_DIRECTORY_TABLE_INVALID", "The original row count does not match the official publication.")
    except (csv.Error, ValueError, UnicodeError, OverflowError, StopIteration):
        raise _problem("TABLE_INVALID", "The official CSV does not match the bounded numerical source.") from None
    labels = [_label(item.description) for item in pair]
    require(len(set(labels)) == 2 and all(labels), "UCI_DIRECTORY_TABLE_INVALID", "The published variables do not have distinct names.")
    table = StringIO()
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(labels)
    writer.writerows(selected)
    attrib = ", ".join(publication["authors"]) + ". " + candidate.title + ". DOI " + candidate.doi + ". CC BY 4.0."
    original_id = f"uci-dataset-{candidate.dataset_id}-original"
    source = {"id": original_id, "file_name": f"uci-{candidate.dataset_id}-original.csv", "bytes_base64": b64encode(raw).decode("ascii"),
              "url": publication["csv_url"], "media_type": "text/plain", "license_note": attrib}
    selection = {"id": original_id, "source_id": original_id, "locator": {"kind": "text_lines", "value": "1-2"},
                 "claim": "Verify the published CSV header and first record against the exact dataset file."}
    target = next(item for item in pair if item.role == "Target")
    spec = {"schema_version": "tabular-quality-spec-v1", "file": f"uci-{candidate.dataset_id}-projection.csv", "dataset_label": candidate.title,
            "source_url": publication["csv_url"], "license_note": attrib, "sample_unit": "One bounded row of the official UCI source CSV.",
            "group_columns": [], "key_columns": [], "numeric_columns": labels, "target_column": _label(target.description),
            "target_unit": target.unit or "Unit not specified by the publisher", "missing_tokens": [""], "delimiter": ",",
            "provenance": {"origin_sha256": digest(raw), "description": "Kept every source row in order and projected only the two named columns: " +
                           ", ".join(f"{item.name} = {label}" for item, label in zip(pair, labels)) + ". No units inferred."}}
    with TemporaryDirectory(prefix="autoresearch-uci-topic-") as name:
        root = Path(name)
        (root / "spec.json").write_text(canonical(spec), encoding="utf-8")
        (root / spec["file"]).write_text(table.getvalue(), encoding="utf-8", newline="")
        captured = tabular.capture_source(root)
        packet = canonical(captured).encode()
    page_id = f"uci-dataset-{candidate.dataset_id}-license"
    page_source = {"id": page_id, "file_name": f"uci-{candidate.dataset_id}-publication.html",
                   "bytes_base64": b64encode(publication_raw).decode("ascii"), "url": publication["publication_url"],
                   "media_type": "text/html", "license_note": attrib}
    page_selection = {"id": page_id, "source_id": page_id, "locator": publication["publication_locator"],
                      "claim": "Read the official dataset-specific CC BY 4.0 citation at the saved line."}
    evidence = {"sources": [source, page_source], "selections": [selection, page_selection],
                "remaining_questions": ["Association is descriptive for the recorded simulation. External building measurements and causal claims need separate evidence."]}
    facts = {**publication, "dataset_id": candidate.dataset_id, "title": candidate.title, "rows": candidate.rows,
             "raw_sha256": digest(raw), "source_snapshot_sha256": captured["snapshot_sha256"],
             "packet_sha256": digest(packet), "original_locator": selection["locator"],
             "columns": [{"source_name": item.name, "name": label, "description": item.description, "role": item.role, "unit": item.unit or None}
                         for item, label in zip(pair, labels)]}
    return packet, evidence, facts
