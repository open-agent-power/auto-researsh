"""Resolve approved source entries with real local OKS before native research start."""

from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
import os
import re
import selectors
import subprocess
from time import monotonic
from xml.etree import ElementTree

from . import matbench_citrine as citrine, matbench_original_locator as locator, matbench_steels_adapter as matbench
from . import govinfo_public_ingest as govinfo_public, fairlearn_hmda_catalog as fairlearn
from . import jobshop_catalog as jobshop
from . import tabular_quality_adapter as tabular, uci_auto_mpg as uci, workbench_recipe_batch as recipes
from . import workbench_matbench_objective as matbench_objective
from .contracts import ResearchError, fingerprint, identifier
from .research_project import require
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


OKS_VERSION = "oks 0.6.23"
RECALL_LIMIT = 4
MAX_RECALL_BYTES = 256 * 1024
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
MAX_EXCERPT_BYTES = 60_000
MAX_CARD_BYTES = 32_768
MAX_CATALOG_BYTES = 128 * 1024
TIMEOUT_SECONDS = 20
_SCHEMA = "local-oks-source-resolution-v1"
MATBENCH_SCHEMA = "local-oks-matbench-source-resolution-v1"
MATBENCH_RAW_HEADING = "# Matbench steels published score and original Citrine record"
MATBENCH_PACKET_LIMIT = 5_100_000
_SECTION = re.compile(r"(?<![\w.])\d{1,4}\.\d+(?![\d.])(?:[ \t]*\([a-z0-9]+\))*", re.I)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_TITLE = re.compile(r"\btitle\s+(\d+)\b", re.I)
_CFR_TITLE = re.compile(r"\b(\d{1,3})\s+C\.?\s*F\.?\s*R\.?(?=\W|$)", re.I)
_PART = re.compile(r"\bpart\s+(\d+)\b", re.I)
_VOLUME = re.compile(r"\b(?:vol\.?|volume)\s*(\d+)\b", re.I)


def _sha(raw):
    return sha256(raw).hexdigest()


def _encode(raw):
    return b64encode(raw).decode("ascii")


def _text(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


@dataclass(frozen=True)
class RecipeCard:
    recipe_id: str
    wiki_path: str
    sha256: str


@dataclass(frozen=True)
class GovInfoEntry:
    edition: int
    title: int
    volume: int
    section: str
    archive_path: str
    archive_sha256: str
    raw_path: str
    raw_sha256: str
    native_packet_path: str
    native_packet_sha256: str
    recipe_cards: tuple[RecipeCard, ...]

    @property
    def archive_url(self):
        return (f"https://www.govinfo.gov/bulkdata/CFR/{self.edition}/title-{self.title}/"
                f"CFR-{self.edition}-title{self.title}-vol{self.volume}.xml")


@dataclass(frozen=True)
class MatbenchEntry:
    native_packet_path: str
    native_packet_sha256: str
    original_path: str
    original_sha256: str
    companion_path: str
    companion_sha256: str
    raw_reference_path: str
    raw_reference_sha256: str
    recipe_cards: tuple[RecipeCard, ...]


@dataclass(frozen=True)
class MatbenchOriginalAssets:
    original: bytes
    companion: bytes


@dataclass(frozen=True)
class Resolution:
    receipt: dict
    materials: dict | None = None
    raw_recall: dict | None = None
    matbench_assets: MatbenchOriginalAssets | None = None

    def start_body(self, request_id, authorization):
        """Prepare the existing start contract for an explicit caller-supplied grant."""
        identifier(request_id)
        require(self.materials is not None, "OKS_ENTRY_UNRESOLVED", "Resolve the approved source before starting research.")
        return {"request_id": request_id, "question": self.receipt["question"],
                "authorization": authorization, **self.materials}


def _check_scope(question, entry):
    sections = {re.sub(r"\s+", "", match.group()) for match in _SECTION.finditer(question)}
    explicit = ((_YEAR, entry.edition), (_TITLE, entry.title), (_CFR_TITLE, entry.title),
                (_VOLUME, entry.volume), (_PART, entry.section.split(".")[0]))
    return sections == {entry.section} and all(set(pattern.findall(question)) <= {str(value)} for pattern, value in explicit)


def _matbench_scope(question):
    if matbench_objective.mentions_direction(question) or matbench_objective.mentions_fold_scope(question):
        basis, _, _ = matbench_objective.requested_archive_fields(question)
        return basis in locator.DIRECTIONAL_BASES
    if re.search(r"最小|最少|平均|(?:不要|不查|排除|忽略)[^。？！；，,.;!?]{0,32}(?:最大|最远)|"
                 r"\b(?:smallest|lowest|least|mean|average)\b|\b(?:not|ignore|exclude)\b[^.,;!?]{0,40}\b(?:greatest|largest|maximum|worst)\b", question, re.I):
        return False
    return (re.search(r"\bmatbench[_ -](?:steels?\b|钢材)", question, re.I) is not None
            and re.search(r"\b(?:maximum|largest|greatest|worst)\b|最大|最远", question, re.I) is not None
            and re.search(r"\berror\b|误差|偏离|相差", question, re.I) is not None
            and re.search(r"\bmb-steels-[0-9]+\b", question, re.I) is None)


def _bounded_command(args, cwd, *, byte_limit):
    deadline = monotonic() + TIMEOUT_SECONDS
    env = {"OKS_ROOT": str(cwd), "PYTHONUTF8": "1"}
    with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process, selectors.DefaultSelector() as output:
        output.register(process.stdout, selectors.EVENT_READ)
        raw = bytearray()
        try:
            while output.select(timeout=max(0, deadline - monotonic())):
                block = os.read(process.stdout.fileno(), min(8192, byte_limit - len(raw) + 1))
                if not block:
                    break
                raw.extend(block)
                require(len(raw) <= byte_limit, "OKS_RESPONSE_TOO_LARGE", "Local OKS exceeded its output ceiling.")
            else:
                raise ResearchError("OKS_TIMEOUT", "Local OKS exceeded its time ceiling.")
            status = process.wait(timeout=max(0, deadline - monotonic()))
            require(status == 0, "OKS_FAILED", "Local OKS returned an error.")
            return bytes(raw)
        except subprocess.TimeoutExpired:
            raise ResearchError("OKS_TIMEOUT", "Local OKS exceeded its time ceiling.") from None
        finally:
            if process.poll() is None:
                process.kill()


def _hit(channel, item, default):
    return (item.get("schema_version") == "recall-hit/v1" and item.get("channel") == channel
            and type(item.get("rank")) is int and 1 <= item["rank"] <= RECALL_LIMIT
            and item.get("uri") == "oks://" + default)


class LocalOKSSourceCatalog:
    """Trusted startup configuration. Lookup callers provide an entry ID and question."""

    def __init__(self, *, kb_root, executable, executable_sha256, entries):
        require(os.name == "posix", "OKS_HOST_UNSUPPORTED", "Use the reviewed POSIX host for local OKS.")
        self.root = Path(kb_root).absolute()
        self.executable = Path(executable).absolute()
        self.executable_sha256 = executable_sha256
        self.entries = dict(entries)
        self.volume_headings_enabled = False
        self._check_executable()
        require(_bounded_command([str(self.executable), "--version"], self.root, byte_limit=128).strip()
                == OKS_VERSION.encode(), "OKS_VERSION_MISMATCH", "Select the reviewed local OKS version.")

    @classmethod
    def open(cls, catalog_path, executable):
        """Load an administrator-selected manifest. Asset paths are relative to it."""
        catalog = Path(catalog_path).absolute()
        record = parse_json(_read_file(catalog, MAX_CATALOG_BYTES), maximum=MAX_CATALOG_BYTES,
                            code="OKS_INVALID_CATALOG")
        fields = {"schema_version", "executable_sha256", "entries"}
        require(type(record) is dict and set(record) in (fields, fields | {"features"})
                and record["schema_version"] == "local-oks-source-catalog-v1"
                and type(record["entries"]) is dict and 1 <= len(record["entries"]) <= 32,
                "OKS_INVALID_CATALOG", "Use a bounded, administrator-approved catalog.")
        try:
            entries = {}
            for name, item in record["entries"].items():
                identifier(name, "entry_id")
                cards = tuple(RecipeCard(**card) for card in item["recipe_cards"])
                fields = {**item, "recipe_cards": cards}
                kind = fields.pop("kind", "govinfo")
                if kind == "matbench-steels":
                    entry = MatbenchEntry(**fields)
                    require(entry.original_sha256 == citrine.CITRINE_SHA and entry.companion_sha256 == citrine.COMPANION_SHA,
                            "OKS_INVALID_CATALOG", "Matbench only admits the exact reviewed original and companion.")
                elif kind == "uci-auto-mpg":
                    entry = uci.Entry(**fields)
                    require(name == uci.ENTRY_ID and uci.configured(entry), "OKS_INVALID_CATALOG",
                            "UCI Auto MPG requires the exact reviewed archive, original reference and Ridge recipe cards.")
                elif kind == "fairlearn-hmda":
                    entry = fairlearn.Entry(**fields)
                    require(name == fairlearn.ENTRY_ID and fairlearn.configured(entry), "OKS_INVALID_CATALOG", "Use the pinned Fairlearn holdout materials and cards.")
                elif kind == "ortools-jobshop":
                    entry = jobshop.Entry(**fields)
                    require(name == jobshop.ENTRY_ID and jobshop.configured(entry), "OKS_INVALID_CATALOG",
                            "Use the pinned OR-Tools original and local recipe cards.")
                else:
                    require(kind == "govinfo", "OKS_INVALID_CATALOG", "Choose a reviewed catalog entry kind.")
                    entry = GovInfoEntry(**fields)
                    require(all(type(value) is int and 1 <= value <= 2099 for value in (entry.edition, entry.title, entry.volume))
                            and type(entry.section) is str and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,12}", entry.section) is not None,
                            "OKS_INVALID_CATALOG", "The approved GovInfo coordinate is malformed.")
                entries[name] = entry
        except (KeyError, TypeError, ValueError):
            raise ResearchError("OKS_INVALID_CATALOG", "Malformed approved catalog entry.") from None
        enabled = "features" in record
        if enabled:
            features = record["features"]
            base = entries.get(govinfo_public.ENTRY_ID)
            require(type(features) is dict and set(features) == {"govinfo_volume_headings"}
                    and features["govinfo_volume_headings"] is True and isinstance(base, GovInfoEntry)
                    and govinfo_public.supported(govinfo_public.ENTRY_ID, base),
                    "OKS_INVALID_CATALOG", "Volume heading lookup requires its exact approved GovInfo catalog entry.")
        approved = cls(kb_root=catalog.parent, executable=executable, executable_sha256=record["executable_sha256"], entries=entries)
        approved.volume_headings_enabled = enabled
        return approved

    def _check_executable(self):
        require(_sha(_read_file(self.executable, MAX_CARD_BYTES)) == self.executable_sha256,
                "OKS_EXECUTABLE_CHANGED", "The host-approved OKS launcher changed.")

    def _file(self, path, expected_sha256, limit, prefix=None):
        relative = PurePosixPath(path)
        require(relative.parts and not relative.is_absolute() and ".." not in relative.parts and "\\" not in path and ":" not in path
                and relative.as_posix() == path and (prefix is None or relative.parts[0] == prefix),
                "OKS_UNSAFE_PATH", "The configured asset path is outside the approved catalog.")
        raw = _read_file(self.root.joinpath(*relative.parts), limit)
        require(_sha(raw) == expected_sha256, "OKS_ASSET_CHANGED", "The configured source or recipe digest changed.")
        return raw

    def _recall(self, question):
        self._check_executable()
        arguments = [str(self.executable), "recall", "--search-backend", "native", "--goal", "none",
                     "--limit", str(RECALL_LIMIT), "--format", "json", "--", question]
        raw = _bounded_command(arguments, self.root, byte_limit=MAX_RECALL_BYTES)
        value = parse_json(raw, maximum=MAX_RECALL_BYTES, code="OKS_INVALID_RESPONSE")
        require(value.get("schema_version") == "recall-response/v1" and value.get("query") == question
                and value.get("limit") == RECALL_LIMIT and type(value.get("goal")) is dict
                and value["goal"].get("mode") == "none", "OKS_INVALID_RESPONSE", "Unexpected local OKS response identity.")
        for channel in ("episodic", "knowledge"):
            rows = value.get(channel)
            require(type(rows) is list and len(rows) <= RECALL_LIMIT and all(type(item) is dict for item in rows),
                    "OKS_INVALID_RESPONSE", "Unexpected local OKS result channels.")
        return value

    def _original(self, entry, raw_hit):
        archive = self._file(entry.archive_path, entry.archive_sha256, MAX_ARCHIVE_BYTES)
        document = ElementTree.fromstring(archive)
        title = _text(document.find("./FMTR/TITLEPG/TITLENUM"))
        date = _text(document.find("./FMTR/TITLEPG/DATE"))
        require(title == f"Title {entry.title}" and str(entry.edition) in _YEAR.findall(date),
                "OKS_WRONG_ARCHIVE", "The fixed GovInfo title or annual edition differs.")
        number = f"§ {entry.section}"
        sections = [node for node in document.iter("SECTION") if _text(node.find("SECTNO")) == number]
        require(len(sections) == 1, "OKS_SOURCE_MISSING", "The archive does not uniquely identify the approved section.")
        section = sections[0]
        heading = _text(section.find("SUBJECT")) or _text(section.find("RESERVED"))
        raw = self._file(entry.raw_path, entry.raw_sha256, MAX_EXCERPT_BYTES, "raw")
        quote = f"# {number} {heading}"
        require(bool(heading) and raw == (quote + "\n").encode() and type(raw_hit.get("snippet")) is str
                and quote.casefold() in raw_hit["snippet"].casefold(), "OKS_WRONG_SOURCE", "OKS Raw differs from the exact original heading.")
        return raw, quote

    def resolve(self, *, question, entry_id=None, allowed_entry_ids=None, public_intake=None):
        if entry_id is not None:
            identifier(entry_id, "entry_id")
        require(type(question) is str and 1 <= len(question) <= 512 and question.strip() == question
                and not any(ord(char) < 32 for char in question), "INVALID_REQUEST", "Provide one bounded research question.")
        receipt = {"schema_version": _SCHEMA, "entry_id": entry_id, "question": question,
                   "oks_version": OKS_VERSION, "lookup_limit_per_channel": RECALL_LIMIT, "lookup_count": 0}
        if entry_id is not None and entry_id not in self.entries:
            return Resolution({**receipt, "status": "waiting", "code": "OKS_ENTRY_UNKNOWN"})
        # A configured volume collection expands automatic coordinates. Saved explicit entries keep their scope.
        if getattr(self, "volume_headings_enabled", False) and entry_id is None:
            from . import govinfo_volume_headings as volume
            base = self.entries.get(govinfo_public.ENTRY_ID)
            heading = volume.requested_heading(question)
            section = volume.requested_section(question) if heading is None else None
            if base and govinfo_public.supported(govinfo_public.ENTRY_ID, base) and (heading or section and section != base.section):
                if allowed_entry_ids is not None and govinfo_public.ENTRY_ID not in allowed_entry_ids:
                    return Resolution({**receipt, "status": "waiting", "code": "METHOD_NOT_AUTHORIZED"})
                return volume.resolve(self, base, section, receipt, public_intake, heading=heading)
        entries = self.entries if entry_id is None else {entry_id: self.entries[entry_id]}
        scoped = {}
        unsupported_uci_target = None
        for key, entry in entries.items():
            if isinstance(entry, MatbenchEntry):
                in_scope = _matbench_scope(question)
                detail = {"schema_version": MATBENCH_SCHEMA, "required_dataset": matbench.SCOPE["dataset"]}
            elif isinstance(entry, uci.Entry):
                requested_study = uci.requests_ridge_study(question)
                in_scope = requested_study and uci.matches_target(question)
                detail = {"schema_version": uci.SCHEMA, "required_dataset": "uci_auto_mpg", "required_target": "mpg"}
                if requested_study and not in_scope:
                    unsupported_uci_target = detail
            elif isinstance(entry, fairlearn.Entry):
                in_scope = fairlearn.matches(question)
                detail = {"schema_version": fairlearn.SCHEMA, "required_dataset": "hmda_delaware_2019"}
            elif isinstance(entry, jobshop.Entry):
                in_scope = jobshop.scenario(question) is not None
                detail = {"schema_version": jobshop.SCHEMA, "required_dataset": jobshop.ENTRY_ID}
            else:
                in_scope = _check_scope(question, entry)
                detail = {"required_section": entry.section}
            if in_scope:
                scoped[key] = entry
            elif entry_id is not None:
                return Resolution({**receipt, **detail, "status": "waiting", "code": "OKS_QUESTION_SCOPE_MISMATCH"})
        if not scoped:
            if unsupported_uci_target:
                return Resolution({**receipt, **unsupported_uci_target, "status": "waiting", "code": "OKS_QUESTION_SCOPE_MISMATCH"})
            return Resolution({**receipt, "status": "waiting", "code": "OKS_NO_MATCH"})
        if allowed_entry_ids is not None:
            scoped = {key: entry for key, entry in scoped.items() if key in allowed_entry_ids}
            if not scoped:
                return Resolution({**receipt, "status": "waiting", "code": "METHOD_NOT_AUTHORIZED"})
        if entry_id is not None and isinstance(scoped[entry_id], MatbenchEntry):
            receipt["schema_version"] = MATBENCH_SCHEMA
        recall = None
        try:
            if public_intake is not None and len(scoped) == 1:
                key, candidate = next(iter(scoped.items()))
                if isinstance(candidate, GovInfoEntry) and govinfo_public.supported(key, candidate):
                    self._check_executable()
                    require(tuple(card.recipe_id for card in candidate.recipe_cards) ==
                            (recipes.PRIMARY_RECIPES[tabular.TOOL_ID], recipes.SOURCE_REVIEW),
                            "OKS_RECIPE_UNREVIEWED", "Only the two reviewed native dispatch references may be used.")
                    for card in candidate.recipe_cards:
                        self._file(card.wiki_path, card.sha256, MAX_CARD_BYTES, "wiki")
                    receipt["public_acquisition"] = public_intake(self, key, candidate)
            receipt["lookup_count"] = 1
            query = question
            if any(isinstance(entry, uci.Entry) for entry in scoped.values()) and uci.topic_roles(question):
                query = uci.TOPIC_QUERY
                receipt["local_query"] = query
            if any(isinstance(entry, jobshop.Entry) for entry in scoped.values()):
                query = jobshop.TOPIC_QUERY
                receipt["local_query"] = query
            recall = self._recall(query)
            if entry_id is None:
                matches = []
                for key, entry in scoped.items():
                    path = entry.raw_path if isinstance(entry, GovInfoEntry) else entry.raw_reference_path
                    if (any(_hit("episodic", hit, path) and hit.get("type") == "raw" for hit in recall["episodic"])
                            and all(any(_hit("knowledge", hit, card.wiki_path) and hit.get("slug") == card.recipe_id
                                        for hit in recall["knowledge"]) for card in entry.recipe_cards)):
                        matches.append(key)
                if len(matches) != 1:
                    code = "OKS_ENTRY_AMBIGUOUS" if matches else "OKS_NO_MATCH"
                    return Resolution({**receipt, "status": "waiting", "code": code}, raw_recall=recall)
                entry_id = matches[0]
            entry = scoped[entry_id]
            receipt["entry_id"] = entry_id
            if isinstance(entry, MatbenchEntry):
                receipt["schema_version"] = MATBENCH_SCHEMA
                return self._resolved_matbench(entry, receipt, recall)
            if isinstance(entry, uci.Entry):
                receipt["schema_version"] = uci.SCHEMA
                return self._resolved_uci(entry, receipt, recall, public_intake=public_intake)
            if isinstance(entry, fairlearn.Entry):
                receipt["schema_version"] = fairlearn.SCHEMA
                return self._resolved_fairlearn(entry, receipt, recall)
            if isinstance(entry, jobshop.Entry):
                receipt["schema_version"] = jobshop.SCHEMA
                return self._resolved_jobshop(entry, receipt, recall)
            return self._resolved(entry, receipt, recall)
        except ResearchError as error:
            return Resolution({**receipt, "status": "waiting", "code": error.code}, raw_recall=recall)
        except (OSError, ValueError, ElementTree.ParseError):
            return Resolution({**receipt, "status": "waiting", "code": "OKS_ENTRY_UNAVAILABLE"}, raw_recall=recall)

    def _resolved(self, entry, receipt, recall):
        from .workbench_research_start import MAX_PACKET_BYTES

        matches = [item for item in recall["episodic"] if _hit("episodic", item, entry.raw_path)
                   and item.get("type") == "raw" and item.get("source_path") == entry.raw_path]
        require(len(matches) == 1, "OKS_SOURCE_MISSING", "OKS did not return the exact authorized Raw excerpt.")
        raw, quote = self._original(entry, matches[0])
        packet = self._file(entry.native_packet_path, entry.native_packet_sha256, MAX_PACKET_BYTES)
        native = tabular.load_source(packet)
        require(native["spec"]["source_url"] == entry.archive_url
                and native["spec"]["provenance"]["origin_sha256"] == entry.archive_sha256,
                "OKS_WRONG_PACKET", "The native source packet belongs to a different archive.")
        primary = recipes.PRIMARY_RECIPES[tabular.TOOL_ID]
        references = self._matched_recipes(entry.recipe_cards, recall, primary)
        return self._govinfo_result(entry, receipt, recall, raw, quote, packet, references, matches[0]["uri"])

    @staticmethod
    def _govinfo_result(entry, receipt, recall, raw, quote, packet, references, raw_uri):
        source_id = receipt["entry_id"]
        locator = {"kind": "text_lines", "value": "1"}
        material = {"source": {"sha256": entry.native_packet_sha256, "packet_base64": _encode(packet)},
                    "knowledge_scope": {"document_id": None, "source_sha256": entry.raw_sha256},
                    "evidence": {"sources": [{"id": source_id, "file_name": PurePosixPath(entry.raw_path).name,
                        "bytes_base64": _encode(raw), "url": entry.archive_url, "media_type": "text/plain",
                        "license_note": "Public annual GovInfo CFR. The excerpt projects the exact section heading."}],
                        "selections": [{"id": "oks-govinfo-heading", "source_id": source_id,
                            "locator": locator, "claim": "Read the original heading for the approved section."}],
                        "remaining_questions": []}}
        ready = {**receipt, "status": "ready", "source": {"archive_url": entry.archive_url, "archive_sha256": entry.archive_sha256,
                    "section": entry.section, "quote": quote, "source_sha256": entry.raw_sha256, "uri": raw_uri,
                    "locator": locator, "native_packet_sha256": entry.native_packet_sha256},
                 "reviewed_recipes": references}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, material, recall)

    def _matched_recipes(self, cards, recall, primary, *, experiment=None):
        expected = (primary, experiment, recipes.SOURCE_REVIEW) if experiment else (primary, recipes.SOURCE_REVIEW)
        require(tuple(card.recipe_id for card in cards) == expected,
                "OKS_RECIPE_UNREVIEWED", "Only the reviewed native dispatch references may be used.")
        references = []
        for card in cards:
            hits = [hit for hit in recall["knowledge"] if _hit("knowledge", hit, card.wiki_path)
                    and hit.get("type") == "strategy" and hit.get("slug") == card.recipe_id]
            require(len(hits) == 1, "OKS_RECIPE_MISSING", "OKS did not return the reviewed native recipe reference.")
            content = self._file(card.wiki_path, card.sha256, MAX_CARD_BYTES, "wiki").decode()
            require(card.recipe_id in content and type(hits[0].get("body_preview")) is str
                    and card.recipe_id in hits[0]["body_preview"] and hits[0]["body_preview"].strip() in content,
                    "OKS_RECIPE_CHANGED", "The returned recipe text differs from its approved local card.")
            references.append({"recipe_id": card.recipe_id, "uri": hits[0]["uri"], "card_sha256": card.sha256, "rank": hits[0]["rank"]})
        return references

    def _resolved_uci(self, entry, receipt, recall, *, public_intake=None):
        matches = [hit for hit in recall["episodic"] if _hit("episodic", hit, entry.raw_reference_path)
                   and hit.get("type") == "raw" and hit.get("source_path") == entry.raw_reference_path]
        require(len(matches) == 1, "OKS_SOURCE_MISSING", "OKS did not return the approved UCI archive reference.")
        reference = self._file(entry.raw_reference_path, entry.raw_reference_sha256, MAX_CARD_BYTES, "raw")
        snippet = matches[0].get("snippet")
        require(reference == uci.RAW_REFERENCE and type(snippet) is str and uci.RAW_HEADING.casefold() in snippet.casefold(),
                "OKS_WRONG_SOURCE", "OKS Raw differs from the approved UCI Auto MPG reference.")
        cards = self._matched_recipes(entry.recipe_cards, recall, uci.RECIPES[0], experiment=uci.RIDGE_RECIPE)
        if public_intake is not None:
            receipt["public_acquisition"] = public_intake(self, receipt["entry_id"], entry)
        packet, names = uci.capture(self._file(entry.archive_path, entry.archive_sha256, uci.ARCHIVE_BYTES, "assets"))
        ready = {**receipt, "status": "ready", "source": uci.source_reference(matches[0]["uri"]), "reviewed_recipes": cards}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, uci.materials(packet, names), recall)

    def _resolved_fairlearn(self, entry, receipt, recall):
        hits = [hit for hit in recall["episodic"] if _hit("episodic", hit, entry.raw_reference_path)
                and hit.get("type") == "raw" and hit.get("source_path") == entry.raw_reference_path]
        require(len(hits) == 1 and fairlearn.HEADING.casefold() in str(hits[0].get("snippet", "")).casefold(),
                "OKS_SOURCE_MISSING", "The approved Fairlearn scope did not produce one verified source hit.")
        self._file(entry.raw_reference_path, entry.raw_reference_sha256, MAX_CARD_BYTES, "raw")
        refs = self._matched_recipes(entry.recipe_cards, recall, fairlearn.RECIPES[0])
        packet = self._file(entry.native_packet_path, entry.native_packet_sha256, fairlearn.PACKET_BYTES, "assets")
        prior = self._file(entry.prior_path, entry.prior_sha256, fairlearn.PRIOR_BYTES, "assets")
        ready = {**receipt, "status": "ready", "source": fairlearn.reference(prior), "reviewed_recipes": refs}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, fairlearn.materials(packet, prior), recall)

    def _resolved_jobshop(self, entry, receipt, recall):
        hits = [hit for hit in recall["episodic"] if _hit("episodic", hit, entry.raw_reference_path)
                and hit.get("type") == "raw" and hit.get("source_path") == entry.raw_reference_path]
        require(len(hits) == 1 and jobshop.TOPIC_QUERY.casefold() in str(hits[0].get("snippet", "")).casefold(),
                "OKS_SOURCE_MISSING", "The local OR-Tools reference did not match its reviewed source.")
        self._file(entry.raw_reference_path, entry.raw_reference_sha256, MAX_CARD_BYTES, "raw")
        cards = self._matched_recipes(entry.recipe_cards, recall, jobshop.RECIPES[0])
        raw = self._file(entry.archive_path, entry.archive_sha256, jobshop.ARCHIVE_BYTES, "assets")
        study = jobshop.materials(receipt["question"], raw)
        ready = {**receipt, "status": "ready", "source": jobshop.reference(receipt["question"]), "reviewed_recipes": cards}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, study, recall)

    def _resolved_matbench(self, entry, receipt, recall):
        matches = [item for item in recall["episodic"] if _hit("episodic", item, entry.raw_reference_path)
                   and item.get("type") == "raw" and item.get("source_path") == entry.raw_reference_path]
        require(len(matches) == 1, "OKS_SOURCE_MISSING", "OKS did not return the approved full archive reference.")
        reference = self._file(entry.raw_reference_path, entry.raw_reference_sha256, MAX_CARD_BYTES, "raw").decode()
        snippet = matches[0].get("snippet")
        require(reference.splitlines()[0] == MATBENCH_RAW_HEADING and type(snippet) is str
                and MATBENCH_RAW_HEADING.casefold() in snippet.casefold(), "OKS_WRONG_SOURCE",
                "OKS Raw differs from the approved Matbench archive reference.")
        cards = self._matched_recipes(entry.recipe_cards, recall, recipes.PRIMARY_RECIPES[matbench.TOOL_ID])
        packet = self._file(entry.native_packet_path, entry.native_packet_sha256, MATBENCH_PACKET_LIMIT, "assets")
        frozen = matbench.load_source(packet)
        require(frozen["snapshot_sha256"] == locator.NATIVE_SOURCE_SNAPSHOT_SHA256,
                "OKS_WRONG_PACKET", "The source differs from the exact reviewed Matbench scoring packet.")
        original = self._file(entry.original_path, entry.original_sha256, citrine.CITRINE_BYTES, "assets")
        companion = self._file(entry.companion_path, entry.companion_sha256, citrine.COMPANION_BYTES, "assets")
        try:
            citrine.require_originals(companion, original)
        except ValueError:
            raise ResearchError("OKS_ASSET_CHANGED", "The full Citrine original or companion differs.") from None
        ready = {**receipt, "status": "ready", "raw_reference": {"uri": matches[0]["uri"], "sha256": entry.raw_reference_sha256},
                 "native_packet": {"sha256": entry.native_packet_sha256, "source_snapshot_sha256": frozen["snapshot_sha256"], "bytes": len(packet)},
                 "original": {"sha256": citrine.CITRINE_SHA, "url": citrine.CITRINE, "bytes": len(original)},
                 "companion": {"sha256": citrine.COMPANION_SHA, "url": citrine.COMPANION, "bytes": len(companion)},
                 "reviewed_recipes": cards}
        materials = {"source": {"sha256": entry.native_packet_sha256, "packet_base64": _encode(packet)},
                     "knowledge_scope": {"document_id": None, "source_sha256": citrine.CITRINE_SHA}, "evidence": None}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, materials, recall,
                          MatbenchOriginalAssets(original, companion))
