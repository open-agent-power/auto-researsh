"""Capture and recall one exact project-private text or PDF selection with local OKS."""

from __future__ import annotations

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import oks_source_entry as oks, private_passage_recall as passages
from . import private_pdf, private_pdf_capture as pdf_capture, private_document_collection as collections
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file
from .tabular_quality_adapter import _filename


MAX_BYTES = 16 * 1024
MAX_LINES = 256
SOURCE_ID = "project-private-note"
SOURCE_URI = "urn:autoresearch:project-private:"
FOLDER = "private-oks"
PROJECT_MARKER = ".project-private.json"
ORIGINAL = "bundle/source/original.txt"
BUNDLE = "bundle/bundle.json"
EXCERPT = "raw/selection.md"
_FIELDS = {"file_name", "bytes_base64", "locator"}
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_LINE = re.compile(r"([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?\Z")
_RUNTIME = {"runtime": "autoresearch-local-workbench"}
_FILES = {BUNDLE, EXCERPT, ORIGINAL, "bundle/content.md", "bundle/derived/fragments/private-lines.json",
          "bundle/evidence-manifest.json", "bundle/evidence.jsonl", "bundle/processing-runs.jsonl",
          "bundle/quality-report.json", "bundle/raw.md", "bundle/source-envelope.json"}


def _sha(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class Attachment:
    file_name: str
    raw: bytes
    locator: dict | None
    excerpt: bytes | None

    def summary(self):
        return {"file_name": self.file_name, "sha256": _sha(self.raw), "bytes": len(self.raw),
                "locator": self.locator, "selection_sha256": _sha(self.excerpt) if self.excerpt is not None else None}

    def wire(self):
        return {"file_name": self.file_name, "bytes_base64": b64encode(self.raw).decode("ascii"), **({"locator": self.locator} if self.locator else {})}

    def evidence(self):
        source = {"id": SOURCE_ID, **{key: value for key, value in self.wire().items() if key != "locator"},
                  "url": SOURCE_URI + _sha(self.raw), "media_type": "text/plain",
                  "license_note": "Project-private user-supplied source; rights and scientific claims unverified."}
        selection = {"id": SOURCE_ID, "source_id": SOURCE_ID, "locator": self.locator,
                     "claim": "Read the exact user-authorized project-private passage as separate context."}
        return source, selection


def parse_attachment(value, *, native_lines=False):
    require(type(value) is dict and set(value) in (_FIELDS, _FIELDS - {"locator"}), "INVALID_PROJECT_PRIVATE", "Submit one private text or PDF file and an optional locator.")
    name = _filename(value["file_name"])
    if pdf_capture.is_upload(value):
        require(len(name) <= 100, "INVALID_PROJECT_PRIVATE", "Use a bounded private PDF file name.")
        return pdf_capture.parse_attachment(value, file_name=name)
    require(len(name) <= 100 and Path(name).suffix.lower() in {".txt", ".md"}, "INVALID_PROJECT_PRIVATE",
            "Use one UTF-8 .txt or .md original with a bounded file name.")
    encoded = value["bytes_base64"]
    require(type(encoded) is str and 0 < len(encoded) <= 4 * ((MAX_BYTES + 2) // 3), "SOURCE_TOO_LARGE",
            "The project-private original is limited to 16 KiB.")
    try:
        raw = b64decode(encoded, validate=True)
        original = raw.decode("utf-8")
    except (Base64Error, ValueError, UnicodeError):
        raise ResearchError("INVALID_PROJECT_PRIVATE", "Use standard Base64 and UTF-8 text for the private original.") from None
    require(0 < len(raw) <= MAX_BYTES and b64encode(raw).decode("ascii") == encoded
            and not any(char < " " and char not in "\t\r\n" for char in original), "INVALID_PROJECT_PRIVATE",
            "Use bounded text without binary controls or altered Base64.")
    if "locator" not in value:
        return Attachment(name, raw, None, None)
    locator = value["locator"]
    require(type(locator) is dict and set(locator) == {"kind", "value"} and locator["kind"] == "text_lines"
            and type(locator["value"]) is str and (lines := _LINE.fullmatch(locator["value"])) is not None,
            "INVALID_LOCATOR", "Use exact one-based physical lines for the private source.")
    start = int(lines[1])
    end = int(lines[2] or lines[1])
    physical = ([line for line in re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", raw.decode("utf-8-sig")) if line]
                if native_lines else original.splitlines(keepends=True))
    require(start <= end <= len(physical) and end - start < MAX_LINES, "INVALID_LOCATOR",
            "The private selection must fit the original and at most 256 physical lines.")
    excerpt = "".join(physical[start - 1:end])
    require(bool(excerpt.strip()), "INVALID_LOCATOR", "The private selection does not contain any source text.")
    return Attachment(name, raw, dict(locator), excerpt.encode("utf-8"))


def _write_json(path, value):
    path.write_text(canonical(value), encoding="utf-8")


def _stage_manifest(root, attachment):
    manifest = root / "manifest"
    (manifest / "artifacts").mkdir(parents=True)
    (manifest / "fragments").mkdir()
    (manifest / "artifacts/original.txt").write_bytes(attachment.raw)
    digest = _sha(attachment.raw)
    artifact = {"artifact_id": "original.txt", "kind": "primary_text", "path": "original.txt", "sha256": digest,
                "media_type": "text/plain"}
    source = {"schema_version": "oks-source-envelope/v0.1", "source_id": SOURCE_ID, "source_uri": SOURCE_URI + digest,
              "source_modality": "text", "access_mode": "local_file", "captured_at": datetime.now(timezone.utc).isoformat(),
              "captured_by": _RUNTIME, "content_hash": digest, "evidence_manifest_ref": "workbench-private"}
    selection = {"evidence_id": "project-private-lines", "artifact_id": "original.txt", "kind": "text", "method": "read",
                 "locator": {"kind": "custom", "custom_label": "text_lines:" + attachment.locator["value"]}}
    modalities = {"text": {"modality": "text", "status": "succeeded", "evidence_count": 1}}
    evidence = {"schema_version": "oks-evidence-manifest/v0.1", "manifest_id": "workbench-private", "source_id": SOURCE_ID,
                "status": "complete", "fragment_refs": ["private-lines"], "primary_artifact": artifact,
                "supplementary_artifacts": [], "evidence_records": [selection], "modalities": modalities,
                "provenance": {"agent": _RUNTIME}, "failure_disposition": "none",
                "steps": [{"capability": "document.text.extract", "provider": "agent-runtime", "status": "succeeded", "reason": None}]}
    fragment = {"schema_version": "oks-evidence-fragment/v0.1", "fragment_id": "private-lines", "source_id": SOURCE_ID,
                "producer": {**_RUNTIME, "provider": "agent-runtime", "tool": "python-utf8-text-lines"}, "status": "succeeded",
                "artifacts": [artifact], "evidence": [selection], "modalities": modalities}
    _write_json(manifest / "source-envelope.json", source)
    _write_json(manifest / "evidence-manifest.json", evidence)
    _write_json(manifest / "fragments/private-lines.json", fragment)
    return manifest


@dataclass(frozen=True)
class Capture:
    receipt: dict
    files: dict
    selected: Attachment | pdf_capture.Attachment | None = None


def commit_selection(root, attachment, launcher):
    manifest = _stage_manifest(root, attachment)
    output = root / "bundle"
    commit = parse_json(oks._bounded_command([launcher, "raw-commit", str(manifest), "--output", str(output)], root,
                                            byte_limit=8192), maximum=8192, code="PROJECT_PRIVATE_CAPTURE_FAILED")
    require(commit.get("status") == "committed" and commit.get("source_id") == SOURCE_ID
            and commit.get("content_hash") == _sha(attachment.raw) and commit.get("evidence_count") == 1
            and _read_file(safe_path(root / ORIGINAL), MAX_BYTES) == attachment.raw,
            "PROJECT_PRIVATE_CAPTURE_FAILED", "OKS did not preserve the private original.")
    (root / "raw").mkdir(exist_ok=True)
    (root / EXCERPT).write_bytes(attachment.excerpt)


def capture(catalog, attachment, question, *, topic_fields=None):
    """Recall within one ephemeral private OKS root and retain the exact original in the owner project."""
    if isinstance(attachment, collections.Collection):
        return collections.capture(catalog, attachment, question)
    if isinstance(attachment, pdf_capture.Attachment):
        return pdf_capture.capture(catalog, attachment, question)
    catalog._check_executable()
    launcher = str(catalog.executable)
    with TemporaryDirectory(prefix="autoresearch-private-oks-") as temporary:
        root = Path(temporary)
        automatic = None
        selected = None
        if attachment.locator is None:
            candidates = passages.passages(attachment.raw)
            chosen, automatic = passages.rank_candidates(catalog, root, candidates, _sha(attachment.raw), question, topic_fields=topic_fields)
            if chosen is None:
                files = {ORIGINAL: attachment.raw}
                receipt = {**attachment.summary(), "scope": "project_private", "source_id": SOURCE_ID, "oks_version": oks.OKS_VERSION,
                           "lookup_count": 1, "status": "waiting", "uri": None, "bundle_sha256": None,
                           "file_sha256s": {ORIGINAL: _sha(attachment.raw)}, "automatic_selection": automatic}
                return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files)
            selected = parse_attachment({**attachment.wire(), "locator": chosen["locator"]}, native_lines=True)
            require(_sha(selected.excerpt) == chosen["selection_sha256"], "EVIDENCE_CHANGED", "Selected private bytes differ.")
            attachment = selected
            uri = chosen["uri"]
        commit_selection(root, attachment, launcher)
        if automatic is None:
            command = [launcher, "recall", "--search-backend", "native", "--goal", "none", "--limit", str(oks.RECALL_LIMIT),
                       "--format", "json", "--", question]
            recall = parse_json(oks._bounded_command(command, root, byte_limit=oks.MAX_RECALL_BYTES), maximum=oks.MAX_RECALL_BYTES,
                                code="PROJECT_PRIVATE_RECALL_FAILED")
            rows = recall.get("episodic")
            require(recall.get("schema_version") == "recall-response/v1" and recall.get("query") == question
                    and recall.get("limit") == oks.RECALL_LIMIT and type(recall.get("goal")) is dict and recall["goal"].get("mode") == "none"
                    and recall.get("knowledge") == [] and type(rows) is list and len(rows) <= oks.RECALL_LIMIT
                    and all(type(item) is dict for item in rows), "PROJECT_PRIVATE_RECALL_FAILED", "Unexpected private OKS response.")
            indexed_text = attachment.excerpt.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").lower()
            hits = [item for item in rows if oks._hit("episodic", item, EXCERPT) and item.get("type") == "raw"
                    and item.get("source_path") == EXCERPT and type(item.get("snippet")) is str and bool(item["snippet"])
                    and item["snippet"] in indexed_text]
            require(len(hits) == 1, "PROJECT_PRIVATE_NO_MATCH", "The approved private selection has no verified OKS hit for this question.")
            uri = hits[0]["uri"]
        files = {name: _read_file(safe_path(root / name), 2 * MAX_BYTES) for name in sorted(_FILES)}
        if automatic is not None:
            files[uri.removeprefix("oks://")] = attachment.excerpt
        require(sum(map(len, files.values())) <= (112 if automatic else 96) * 1024,
                "PROJECT_PRIVATE_CAPTURE_FAILED", "Unexpected private OKS bundle footprint.")
        receipt = {**attachment.summary(), "scope": "project_private", "source_id": SOURCE_ID, "oks_version": oks.OKS_VERSION,
                   "uri": uri, "lookup_count": 1, "bundle_sha256": _sha(files[BUNDLE]),
                   "file_sha256s": {key: _sha(raw) for key, raw in files.items()}}
        if automatic is not None:
            receipt.update(status="selected", automatic_selection=automatic)
        return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files, selected)


def valid_receipt(receipt):
    if type(receipt) is dict and receipt.get("schema_version") == collections.SCHEMA:
        return collections.valid(receipt)
    if type(receipt) is dict and receipt.get("media_type") == pdf_capture.MEDIA_TYPE:
        return pdf_capture.valid_receipt(receipt)
    signature = {"scope", "source_id", "oks_version", "uri", "lookup_count", "bundle_sha256", "file_sha256s", "receipt_sha256",
                 "file_name", "sha256", "bytes", "locator", "selection_sha256"}
    if type(receipt) is dict and "automatic_selection" in receipt:
        auto = receipt["automatic_selection"]
        if (set(receipt) != signature | {"status", "automatic_selection"} or not isinstance(auto, dict)
                or receipt["scope"] != "project_private" or receipt["source_id"] != SOURCE_ID
                or receipt["oks_version"] != oks.OKS_VERSION or receipt["lookup_count"] != 1
                or not isinstance(receipt["sha256"], str) or not _SHA.fullmatch(receipt["sha256"])
                or auto.get("source_sha256") != receipt["sha256"] or type(receipt["bytes"]) is not int or not 0 < receipt["bytes"] <= MAX_BYTES
                or type(receipt["file_sha256s"]) is not dict or receipt["file_sha256s"].get(ORIGINAL) != receipt["sha256"]
                or receipt["receipt_sha256"] != fingerprint({k: v for k, v in receipt.items() if k != "receipt_sha256"})):
            return False
        if receipt["status"] == "waiting":
            return (auto.get("code") in ("PROJECT_PRIVATE_NO_MATCH","PROJECT_PRIVATE_AMBIGUOUS") and receipt["uri"] is None
                    and receipt["locator"] is None and receipt["selection_sha256"] is None and receipt["bundle_sha256"] is None
                    and set(receipt["file_sha256s"]) == {ORIGINAL})
        path = receipt["uri"].removeprefix("oks://") if type(receipt["uri"]) is str else ""
        return (receipt["status"] == "selected" and auto.get("code") == "PROJECT_PRIVATE_PASSAGE_SELECTED"
                and passages.PATH.fullmatch(path) is not None and receipt["uri"] == "oks://" + path == auto.get("uri")
                and set(receipt["file_sha256s"]) == _FILES | {path} and receipt["file_sha256s"][BUNDLE] == receipt["bundle_sha256"]
                and receipt["file_sha256s"][EXCERPT] == receipt["file_sha256s"][path] == receipt["selection_sha256"]
                and all(type(d) is str and _SHA.fullmatch(d) for d in receipt["file_sha256s"].values()))
    return (type(receipt) is dict and set(receipt) == signature and receipt["scope"] == "project_private"
            and receipt["source_id"] == SOURCE_ID and receipt["oks_version"] == oks.OKS_VERSION
            and receipt["uri"] == "oks://" + EXCERPT and receipt["lookup_count"] == 1
            and type(receipt["file_sha256s"]) is dict and set(receipt["file_sha256s"]) == _FILES
            and all(type(value) is str and _SHA.fullmatch(value) for value in receipt["file_sha256s"].values())
            and receipt["file_sha256s"].get(ORIGINAL) == receipt["sha256"]
            and receipt["file_sha256s"].get(EXCERPT) == receipt["selection_sha256"]
            and receipt["file_sha256s"].get(BUNDLE) == receipt["bundle_sha256"]
            and receipt["receipt_sha256"] == fingerprint({k: v for k, v in receipt.items() if k != "receipt_sha256"}))


def persist(folder, capture_result):
    require(isinstance(capture_result, Capture) and valid_receipt(capture_result.receipt)
            and {key: _sha(raw) for key, raw in capture_result.files.items()} == capture_result.receipt["file_sha256s"],
            "EVIDENCE_CHANGED", "Private OKS capture differs from its receipt.")
    root = safe_path(folder / FOLDER)
    if root.exists():
        # The filesystem can be durable before the native acceptance transaction commits.
        receipt = parse_json(_read_file(safe_path(root / "receipt.json"), 8192), maximum=8192, code="EVIDENCE_CHANGED")
        verify_saved(folder, receipt)
        require(all(receipt[key] == capture_result.receipt[key] for key in ("file_name", "sha256", "locator", "selection_sha256"))
                and receipt.get("manifest_sha256") == capture_result.receipt.get("manifest_sha256"),
                "EVIDENCE_CHANGED", "The staged private capture belongs to a different original.")
        return receipt
    with TemporaryDirectory(prefix=".private-oks-", dir=folder) as staging:
        pending = Path(staging) / FOLDER
        pending.mkdir(mode=0o700)
        for name, raw in capture_result.files.items():
            path = safe_path(pending / name)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_bytes_once(path, raw)
        write_bytes_once(pending / "receipt.json", canonical(capture_result.receipt).encode("utf-8"))
        pending.rename(root)
    return capture_result.receipt


def verify_saved(folder, receipt):
    require(valid_receipt(receipt), "EVIDENCE_CHANGED", "Invalid saved private OKS receipt.")
    is_pdf = receipt.get("media_type") == pdf_capture.MEDIA_TYPE
    original_path = pdf_capture.ORIGINAL if is_pdf else ORIGINAL
    limit = private_pdf.MAX_BYTES if is_pdf else 2 * MAX_BYTES
    original = None
    for name, digest in receipt["file_sha256s"].items():
        try:
            raw = _read_file(safe_path(folder / FOLDER / name), limit)
        except (OSError, ResearchError):
            raise ResearchError("EVIDENCE_CHANGED", "Saved private OKS asset is unavailable.") from None
        require(_sha(raw) == digest, "EVIDENCE_CHANGED", "Saved private OKS asset differs from the captured original.")
        if name == original_path:
            original = raw
    return original


def read_original(manager, request_id, document_sha256=None, *, download=False):
    """Return the exact sealed original, including originals with no selected evidence."""
    from . import workbench_research_start as native

    record = native.read_record(manager, request_id)
    intent = record["intent"]
    receipt = native.library_start.private_source(intent)
    require(intent["project_id"] and receipt is not None, "ARTIFACT_NOT_FOUND", "No active private original matches this request.")
    with manager._connect(readonly=True) as con:
        require_active_project(con, intent["project_id"], expected_private=True)
        folder = native._input_folder(manager, intent["request_sha256"])
        if receipt.get("schema_version") == collections.SCHEMA:
            raw = collections.original(folder, receipt, document_sha256 or receipt["sha256"])
            return (raw, "application/octet-stream", "project-private-original") if download else raw
        require(document_sha256 is None, "ARTIFACT_NOT_FOUND", "Choose the active project original.")
        is_pdf = receipt.get("media_type") == pdf_capture.MEDIA_TYPE
        original_path = pdf_capture.ORIGINAL if is_pdf else ORIGINAL
        limit = private_pdf.MAX_BYTES if is_pdf else MAX_BYTES
        raw = _read_file(safe_path(native._input_folder(manager, intent["request_sha256"]) / FOLDER / original_path), limit)
        require(_sha(raw) == receipt["sha256"], "EVIDENCE_CHANGED", "The sealed private original changed.")
    if download:
        media = pdf_capture.MEDIA_TYPE if is_pdf else "application/octet-stream"
        filename = "project-private-original.pdf" if is_pdf else "project-private-original"
        return raw, media, filename
    return raw


def is_private_project(con, project_id):
    return project_id is not None and con.execute("SELECT 1 FROM metadata WHERE key=?", ("private-project:" + project_id,)).fetchone() is not None


def mark_private_project(con, project_id, request_id, *, workspace=None):
    if workspace is not None:
        marker = {"schema_version": "project-private-scope-v1", "project_id": project_id, "original_request_id": request_id}
        write_bytes_once(safe_path(Path(workspace) / PROJECT_MARKER), canonical(marker).encode("utf-8"))
    con.execute("INSERT INTO metadata VALUES(?,?)", ("private-project:" + project_id, request_id))


def require_active_project(con, project_id, *, expected_private=False):
    private = is_private_project(con, project_id)
    require(not expected_private or private, "EVIDENCE_CHANGED", "The saved project privacy binding changed.")
    if private:
        active = con.execute("SELECT value FROM metadata WHERE key='active_project_id'").fetchone()
        require(active is not None and active[0] == project_id, "ARTIFACT_NOT_FOUND", "The saved project artifact is unavailable.")


def is_private_workspace(workspace):
    return safe_path(Path(workspace).absolute() / PROJECT_MARKER).exists()


def require_portable_workspace(workspace):
    require(not is_private_workspace(workspace), "PROJECT_PRIVATE_SCOPE", "This operation would leave the private project scope.")
