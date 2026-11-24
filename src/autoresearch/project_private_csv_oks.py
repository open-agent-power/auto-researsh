"""Project-local OKS schema evidence for a sealed private CSV original."""

from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import oks_source_entry as oks, project_private_oks as privacy, tabular_quality_adapter as tabular
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


FOLDER = "private-csv-oks"
RAW = "raw/native-csv-header.md"
RECIPE_ID = "tabular-quality-audit"
PEARSON_RECIPE = "tabular-numeric-association"
CARD = f"wiki/tabular/strategies/{RECIPE_ID}.md"
RIDGE_DESIGN = "workbench-ridge-validation-v1"


def _card_path(recipe_id):
    require(recipe_id in (RECIPE_ID, RIDGE_DESIGN, PEARSON_RECIPE), "EVIDENCE_CHANGED", "No private CSV recipe card matches this design.")
    return f"wiki/tabular/strategies/{recipe_id}.md"

_SHA = re.compile(r"[a-f0-9]{64}\Z")
_METADATA_LIMIT = 32 * 1024
_MAX_CSV_BYTES = 256 * 1024
_SCOPE = "project_private"
_SOURCE = "project-private-csv-v1"
_RECEIPT = "project-private-csv-oks-v1"


def _sha(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class Launcher:
    executable: Path
    executable_sha256: str

    @classmethod
    def open(cls, path, executable_sha256):
        require(os.name == "posix" and type(executable_sha256) is str and _SHA.fullmatch(executable_sha256),
                "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Private CSV OKS needs a pinned POSIX host launcher.")
        launcher = cls(Path(path).absolute(), executable_sha256)
        launcher._check_executable()
        with TemporaryDirectory(prefix="autoresearch-private-csv-version-") as folder:
            version = oks._bounded_command([str(launcher.executable), "--version"], Path(folder), byte_limit=128)
            require(version.strip() == oks.OKS_VERSION.encode(), "OKS_VERSION_MISMATCH", "Use the reviewed local OKS version.")
        return launcher

    def _check_executable(self):
        actual = _read_file(safe_path(self.executable), oks.MAX_CARD_BYTES)
        require(_sha(actual) == self.executable_sha256, "OKS_EXECUTABLE_CHANGED", "The approved private OKS launcher changed.")


@dataclass(frozen=True)
class Capture:
    receipt: dict
    files: dict


def _header_reference(profile):
    return {"field_names": profile["header"], "declared_roles": profile["roles"],
            "original_sha256": profile["sha256"], "original_bytes": profile["bytes"],
            "locator": {"kind": "csv_record", "value": "1"}, "role_claims_verified": False}


def _documents(profile, recipe_id):
    require(recipe_id in (RECIPE_ID, RIDGE_DESIGN, PEARSON_RECIPE) and type(profile) is dict and type(profile["header"]) is list
            and type(profile["roles"]) is dict and type(profile["bytes"]) is int
            and 1 <= profile["bytes"] <= _MAX_CSV_BYTES and type(profile["sha256"]) is str and _SHA.fullmatch(profile["sha256"]),
            "EVIDENCE_CHANGED", "Bind the approved native CSV profile and its reviewed primary recipe.")
    reference = _header_reference(profile)
    source = ("# Project-private CSV header\n\n" + canonical(reference) + "\n").encode("utf-8")
    require(len(source) <= _METADATA_LIMIT, "PROJECT_PRIVATE_OKS_UNAVAILABLE", "The private CSV header is too large for its bounded view.")
    card = f'''---
title: Project-private CSV tabular quality audit
type: strategy
area: tabular
status: provisional
source_type: auto
created: "2026-11-24"
---
Reviewed native recipe {RECIPE_ID}. Compare the actual local CSV header and the explicit target, feature and group roles before using the first allowed quality tool. Preserve missing roles and use the original project-bound dataset only.
'''.encode("utf-8")
    if recipe_id == RIDGE_DESIGN:
        card = (f'---\ntitle: Project-private CSV Ridge validation\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {RIDGE_DESIGN}. '
                'Use the owner-declared features and target, compute random-split Ridge validation, conditionally hold out '
                'declared groups, and test saved predictions under the original cumulative allowance.\n').encode()
    if recipe_id == PEARSON_RECIPE:
        card = (f'---\ntitle: Project-private CSV Pearson correlation\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {PEARSON_RECIPE}. '
                'Audit the two named columns. Compute the overall Pearson correlation for complete pairs, '
                'reporting the denominator, missing pairs and reasons for an undefined result.\n').encode()
    return {RAW: source, _card_path(recipe_id): card}


def unavailable():
    return {"schema_version": _RECEIPT, "scope": _SCOPE, "status": "unavailable", "lookup_count": 0,
            "code": "PROJECT_PRIVATE_OKS_DISABLED"}


def _hit(recall, channel, path, identity):
    rows = recall.get(channel)
    require(type(rows) is list and len(rows) <= oks.RECALL_LIMIT and all(type(item) is dict for item in rows),
            "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Unexpected native private CSV OKS result.")
    hits = [item for item in rows if oks._hit(channel, item, path) and identity(item)]
    require(len(hits) == 1, "PROJECT_PRIVATE_OKS_NO_MATCH", "The registered private CSV header or its matching recipe was not recalled.")
    return {key: hits[0][key] for key in ("uri", "rank")}


def prepare(launcher, profile, question, recipe_id):
    """Perform a true native recall in an empty per-request OKS root."""
    if launcher is None:
        return Capture(unavailable(), {})
    launcher._check_executable()
    files = _documents(profile, recipe_id)
    with TemporaryDirectory(prefix="autoresearch-private-csv-oks-") as directory:
        root = Path(directory)
        for name, raw in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        # The registry supplies material/recipe tags; the question never leaves this local process.
        query = f"Project-private CSV header {recipe_id} {question}"
        command = [str(launcher.executable), "recall", "--search-backend", "native", "--goal", "none",
                   "--limit", str(oks.RECALL_LIMIT), "--format", "json", "--", query]
        response = parse_json(oks._bounded_command(command, root, byte_limit=oks.MAX_RECALL_BYTES), maximum=oks.MAX_RECALL_BYTES,
                              code="PROJECT_PRIVATE_OKS_UNAVAILABLE")
        require(response.get("schema_version") == "recall-response/v1" and response.get("query") == query
                and response.get("limit") == oks.RECALL_LIMIT and type(response.get("goal")) is dict
                and response["goal"].get("mode") == "none", "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Unexpected private CSV OKS response.")
        raw = _hit(response, "episodic", RAW,
                   lambda item: item.get("type") == "raw" and item.get("source_path") == RAW and type(item.get("snippet")) is str
                   and bool(item["snippet"]) and item["snippet"] in files[RAW].decode().lower())
        card = _hit(response, "knowledge", _card_path(recipe_id),
                    lambda item: item.get("type") == "strategy" and item.get("slug") == recipe_id
                    and type(item.get("body_preview")) is str and recipe_id in item["body_preview"]
                    and item["body_preview"].strip() in files[_card_path(recipe_id)].decode())
    receipt = {"schema_version": _RECEIPT, "scope": _SCOPE, "status": "recalled", "oks_version": oks.OKS_VERSION,
               "lookup_count": 1, "source": {**raw, "sha256": profile["sha256"], "header_view_sha256": _sha(files[RAW]),
                                              "locator": _header_reference(profile)["locator"]},
               "recipe": {**card, "id": recipe_id, "card_sha256": _sha(files[_card_path(recipe_id)])}}
    return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files)


def _verify(receipt, files, profile, recipe_id):
    if receipt == unavailable():
        require(files == {}, "EVIDENCE_CHANGED", "Unavailable private CSV OKS must have no captured view.")
        return
    require(type(receipt) is dict and set(receipt) == {"schema_version", "scope", "status", "oks_version", "lookup_count", "source", "recipe", "receipt_sha256"}
            and receipt["schema_version"] == _RECEIPT and receipt["scope"] == _SCOPE and receipt["status"] == "recalled"
            and receipt["oks_version"] == oks.OKS_VERSION and receipt["lookup_count"] == 1
            and receipt["receipt_sha256"] == fingerprint({key: value for key, value in receipt.items() if key != "receipt_sha256"})
            and files == _documents(profile, recipe_id), "EVIDENCE_CHANGED", "The saved private CSV schema view or receipt differs.")
    for entry in (receipt["source"], receipt["recipe"]):
        require(type(entry) is dict and type(entry.get("rank")) is int and 1 <= entry["rank"] <= oks.RECALL_LIMIT,
                "EVIDENCE_CHANGED", "Saved private CSV recall rank is invalid.")
    require(receipt["source"] == {"uri": "oks://" + RAW, "rank": receipt["source"]["rank"], "sha256": profile["sha256"],
                                  "header_view_sha256": _sha(files[RAW]), "locator": _header_reference(profile)["locator"]}
            and receipt["recipe"] == {"uri": "oks://" + _card_path(recipe_id), "rank": receipt["recipe"]["rank"], "id": recipe_id,
                                       "card_sha256": _sha(files[_card_path(recipe_id)])}, "EVIDENCE_CHANGED", "The saved private CSV binding differs.")


def persist(folder, capture, profile, recipe_id):
    _verify(capture.receipt, capture.files, profile, recipe_id)
    if not capture.files:
        return
    root = safe_path(folder / FOLDER)
    root.mkdir(mode=0o700, exist_ok=True)
    for name, raw in capture.files.items():
        path = safe_path(root / name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_bytes_once(path, raw)


def verify_saved(folder, receipt, profile, recipe_id):
    try:
        files = {} if receipt == unavailable() else {name: _read_file(safe_path(folder / FOLDER / name), _METADATA_LIMIT)
                                                     for name in (RAW, _card_path(recipe_id))}
    except (OSError, ResearchError):
        raise ResearchError("EVIDENCE_CHANGED", "The captured private CSV schema view is unavailable.") from None
    _verify(receipt, files, profile, recipe_id)


def read_original(manager, request_id):
    """Return only the original CSV of the active project owning this native start."""
    from . import workbench_research_start as native

    record = native.read_record(manager, request_id)
    intent = record["intent"]
    project_id = intent["project_id"]
    profile = intent["selection"].get("project_private_csv")
    require(type(profile) is dict and project_id is not None, "ARTIFACT_NOT_FOUND", "No active project-private CSV original matches this request.")
    with manager._connect(readonly=True) as con:
        require(privacy.is_private_project(con, project_id), "EVIDENCE_CHANGED", "The private CSV project scope changed.")
        privacy.require_active_project(con, project_id)
        _, project = manager._project(con, project_id)
    raw = _read_file(safe_path(project.root / "source.json"), 2 * _MAX_CSV_BYTES)
    require(_sha(raw) == intent["selection"]["source_sha256"], "EVIDENCE_CHANGED", "The sealed private CSV packet changed.")
    value = tabular.load_source(raw)
    spec = value["spec"]
    require(spec["source_url"] == "urn:autoresearch:project-private-csv:" + intent["request_sha256"]
            and spec["provenance"]["origin_sha256"] == value["source"]["sha256"] == profile["sha256"],
            "EVIDENCE_CHANGED", "The sealed private CSV reference changed.")
    original = b64decode(value["source"]["bytes_base64"], validate=True)
    require(len(original) == profile["bytes"] and _sha(original) == profile["sha256"],
            "EVIDENCE_CHANGED", "The private CSV original differs from its recorded identity.")
    return original
