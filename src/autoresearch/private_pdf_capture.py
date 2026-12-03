"""Owner-only OKS capture for a bounded private PDF and its original page."""

from base64 import b64encode
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import oks_source_entry as oks, private_pdf
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require, safe_path
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


MEDIA_TYPE = "application/pdf"
ORIGINAL = "bundle/source/original.pdf"
FRAGMENT = "private-pdf-page"
SOURCE_ID = "project-private-note"
SOURCE_URI = "urn:autoresearch:project-private:"
EXCERPT = "raw/selection.md"
BUNDLE = "bundle/bundle.json"
_FILES = {ORIGINAL, EXCERPT, BUNDLE, "bundle/content.md", f"bundle/derived/fragments/{FRAGMENT}.json",
          "bundle/evidence-manifest.json", "bundle/evidence.jsonl", "bundle/processing-runs.jsonl",
          "bundle/quality-report.json", "bundle/raw.md", "bundle/source-envelope.json"}
_MAX_BUNDLE_BYTES = 256 * 1024
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_PAGE_URI = re.compile(r"oks://raw/page-([1-9][0-9]?)\.md\Z")
_RUNTIME = {"runtime": "autoresearch-local-workbench"}


def _sha(raw):
    return sha256(raw).hexdigest()


def is_upload(value):
    name = value.get("file_name") if type(value) is dict else None
    return type(name) is str and Path(name).suffix.lower() == ".pdf"


@dataclass(frozen=True)
class Attachment:
    file_name: str
    raw: bytes
    locator: dict | None
    excerpt: bytes | None = None
    page_provenance: dict | None = None

    def summary(self):
        summary = {"file_name": self.file_name, "sha256": _sha(self.raw), "bytes": len(self.raw), "locator": self.locator,
                   "media_type": MEDIA_TYPE}
        if self.excerpt is not None:
            summary.update(selection_sha256=_sha(self.excerpt), pdf_page=self.page_provenance)
        return summary

    def wire(self):
        data = {"file_name": self.file_name, "bytes_base64": b64encode(self.raw).decode("ascii")}
        if self.locator is not None:
            data["locator"] = self.locator
        return data

    def evidence(self):
        require(self.locator is not None, "INVALID_LOCATOR", "No private PDF page is selected.")
        source = {"id": SOURCE_ID, "file_name": self.file_name, "bytes_base64": self.wire()["bytes_base64"],
                  "url": SOURCE_URI + _sha(self.raw), "media_type": MEDIA_TYPE,
                  "license_note": "Project-private user-supplied PDF; rights and scientific claims unverified."}
        selection = {"id": SOURCE_ID, "source_id": SOURCE_ID, "locator": self.locator,
                     "claim": "Read the exact authorized physical PDF page as separate project-private context."}
        return source, selection


def parse_attachment(value, *, file_name):
    require(type(value) is dict and set(value) in ({"file_name", "bytes_base64"}, {"file_name", "bytes_base64", "locator"}),
            "INVALID_PROJECT_PRIVATE", "Submit one private PDF and an optional physical page.")
    raw = private_pdf.read_bytes(value["bytes_base64"])
    locator = value.get("locator")
    if "locator" in value:
        private_pdf.parse_locator(locator)
    return Attachment(file_name, raw, dict(locator) if locator is not None else None)


def select_explicit(attachment):
    """Bind one authorized physical page or character interval without running retrieval."""
    number, _, _ = private_pdf.parse_locator(attachment.locator)
    page, = private_pdf.extract(attachment.raw, page=number)
    binding = private_pdf.bind(page, attachment.locator)
    return replace(attachment, excerpt=binding.excerpt, page_provenance=binding.provenance)


def _candidate_pages(raw):
    result = {}
    for page in private_pdf.extract(raw):
        if not page.text.strip() or len(page.text.encode("utf-8")) > private_pdf.MAX_EXCERPT_BYTES:
            continue
        selected = private_pdf.bind(page, {"kind": "pdf_page", "value": str(page.number)})
        result[f"raw/page-{page.number}.md"] = (selected.excerpt, {"locator": selected.locator, "pdf_page": selected.provenance})
    return result


def _stage_manifest(root, attachment):
    manifest = root / "manifest"
    (manifest / "artifacts").mkdir(parents=True)
    (manifest / "fragments").mkdir()
    (manifest / "artifacts/original.pdf").write_bytes(attachment.raw)
    digest = _sha(attachment.raw)
    artifact = {"artifact_id": "original.pdf", "kind": "other", "path": "original.pdf", "sha256": digest,
                "media_type": MEDIA_TYPE, "locator_kind": "page"}
    source = {"schema_version": "oks-source-envelope/v0.1", "source_id": SOURCE_ID, "source_uri": SOURCE_URI + digest,
              "source_modality": "pdf", "access_mode": "local_file", "captured_at": datetime.now(timezone.utc).isoformat(),
              "captured_by": _RUNTIME, "content_hash": digest, "evidence_manifest_ref": "workbench-private"}
    page = attachment.page_provenance
    selection = {"evidence_id": FRAGMENT, "artifact_id": "original.pdf", "kind": "text", "method": "pdf_text_layer",
                 "locator": {"kind": "page", "page": page["page"], "total_pages": page["document_pages"]},
                 "text": attachment.excerpt.decode("utf-8")}
    modality = {"text": {"modality": "text", "status": "succeeded", "evidence_count": 1}}
    evidence = {"schema_version": "oks-evidence-manifest/v0.1", "manifest_id": "workbench-private", "source_id": SOURCE_ID,
                "status": "complete", "fragment_refs": [FRAGMENT], "primary_artifact": artifact,
                "supplementary_artifacts": [], "evidence_records": [selection], "modalities": modality,
                "provenance": {"agent": _RUNTIME}, "failure_disposition": "none",
                "steps": [{"capability": "document.text.extract", "provider": "agent-runtime", "status": "succeeded", "reason": None}]}
    fragment = {"schema_version": "oks-evidence-fragment/v0.1", "fragment_id": FRAGMENT, "source_id": SOURCE_ID,
                "producer": {**_RUNTIME, "provider": "agent-runtime", "tool": "pypdf"}, "status": "succeeded",
                "artifacts": [artifact], "evidence": [selection], "modalities": modality}
    for relative, value in (("source-envelope.json", source), ("evidence-manifest.json", evidence), (f"fragments/{FRAGMENT}.json", fragment)):
        (manifest / relative).write_text(canonical(value), encoding="utf-8")
    return manifest


def _recall_explicit(catalog, root, attachment, question):
    (root / "raw").mkdir()
    (root / EXCERPT).write_bytes(attachment.excerpt)
    call = [str(catalog.executable), "recall", "--search-backend", "native", "--goal", "none", "--limit", str(oks.RECALL_LIMIT),
            "--format", "json", "--", question]
    reply = parse_json(oks._bounded_command(call, root, byte_limit=oks.MAX_RECALL_BYTES), maximum=oks.MAX_RECALL_BYTES,
                       code="PROJECT_PRIVATE_RECALL_FAILED")
    hits = reply.get("episodic")
    require(reply.get("schema_version") == "recall-response/v1" and reply.get("query") == question and reply.get("knowledge") == []
            and reply.get("goal", {}).get("mode") == "none" and reply.get("limit") == oks.RECALL_LIMIT
            and type(hits) is list and len(hits) <= oks.RECALL_LIMIT and all(type(hit) is dict for hit in hits),
            "PROJECT_PRIVATE_RECALL_FAILED", "Unexpected private PDF OKS response.")
    normalized = attachment.excerpt.decode().replace("\r\n", "\n").replace("\r", "\n").lower()
    valid = [hit for hit in hits if oks._hit("episodic", hit, EXCERPT) and hit.get("type") == "raw"
             and hit.get("source_path") == EXCERPT and type(hit.get("snippet")) is str and hit["snippet"] and hit["snippet"] in normalized]
    require(len(valid) == 1, "PROJECT_PRIVATE_NO_MATCH", "The authorized PDF page does not contain a verified OKS hit for the question.")
    return valid[0]["uri"]


def _automatic(catalog, root, attachment, question):
    from . import private_passage_recall

    candidates = _candidate_pages(attachment.raw)
    chosen, proof = private_passage_recall.rank_candidates(catalog, root, candidates, _sha(attachment.raw), question)
    if chosen is None:
        return None, proof
    key = chosen["uri"].removeprefix("oks://")
    excerpt, binding = candidates[key]
    require(chosen["selection_sha256"] == _sha(excerpt) and chosen["pdf_page"] == binding["pdf_page"],
            "EVIDENCE_CHANGED", "The ranked PDF page differs from its original text binding.")
    selected = replace(attachment, locator=binding["locator"], excerpt=excerpt, page_provenance=binding["pdf_page"])
    return selected, proof


def capture(catalog, attachment, question):
    from .project_private_oks import Capture

    catalog._check_executable()
    with TemporaryDirectory(prefix="autoresearch-private-pdf-") as name:
        root = Path(name)
        base = {"scope": "project_private", "source_id": SOURCE_ID, "oks_version": oks.OKS_VERSION, "lookup_count": 1}
        automatic = None
        if attachment.locator is None:
            selected, automatic = _automatic(catalog, root, attachment, question)
            if selected is None:
                receipt = {**attachment.summary(), **base, "status": "waiting", "uri": None, "selection_sha256": None,
                           "bundle_sha256": None, "pdf_page": None, "file_sha256s": {ORIGINAL: _sha(attachment.raw)},
                           "automatic_selection": automatic}
                return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, {ORIGINAL: attachment.raw})
            uri = automatic["uri"]
            (root / EXCERPT).write_bytes(selected.excerpt)
        else:
            selected = select_explicit(attachment)
            uri = _recall_explicit(catalog, root, selected, question)
        manifest = _stage_manifest(root, selected)
        commit = parse_json(oks._bounded_command([str(catalog.executable), "raw-commit", str(manifest), "--output", str(root / "bundle")],
                                                root, byte_limit=8192), maximum=8192, code="PROJECT_PRIVATE_CAPTURE_FAILED")
        require(commit.get("status") == "committed" and commit.get("source_id") == SOURCE_ID and commit.get("evidence_count") == 1
                and commit.get("content_hash") == _sha(selected.raw) and _read_file(safe_path(root / ORIGINAL), private_pdf.MAX_BYTES) == selected.raw,
                "PROJECT_PRIVATE_CAPTURE_FAILED", "OKS did not preserve the exact original private PDF.")
        files = {path: _read_file(safe_path(root / path), private_pdf.MAX_BYTES) for path in sorted(_FILES)}
        if automatic is not None:
            files[uri.removeprefix("oks://")] = selected.excerpt
        require(sum(map(len, files.values())) <= _MAX_BUNDLE_BYTES, "PROJECT_PRIVATE_CAPTURE_FAILED", "The bounded private PDF bundle is too large.")
        receipt = {**selected.summary(), **base, "uri": uri, "bundle_sha256": _sha(files[BUNDLE]),
                   "file_sha256s": {key: _sha(raw) for key, raw in files.items()}}
        if automatic is not None:
            receipt.update(status="selected", automatic_selection=automatic)
        return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files, selected)


def _digest(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def valid_receipt(receipt):
    if type(receipt) is not dict:
        return False
    base = {"scope", "source_id", "oks_version", "lookup_count", "media_type", "file_name", "sha256", "bytes", "locator", "uri",
            "selection_sha256", "pdf_page", "bundle_sha256", "file_sha256s", "receipt_sha256"}
    automatic = "automatic_selection" in receipt
    files = receipt.get("file_sha256s")
    if (set(receipt) != base | ({"status", "automatic_selection"} if automatic else set()) or receipt.get("scope") != "project_private"
            or receipt.get("media_type") != MEDIA_TYPE or receipt.get("source_id") != SOURCE_ID or receipt.get("oks_version") != oks.OKS_VERSION
            or receipt.get("lookup_count") != 1 or not is_upload(receipt) or len(receipt["file_name"]) > 100 or not _digest(receipt.get("sha256"))
            or type(receipt["bytes"]) is not int or not 0 < receipt["bytes"] <= private_pdf.MAX_BYTES or type(files) is not dict
            or files.get(ORIGINAL) != receipt["sha256"] or not all(_digest(v) for v in files.values())
            or receipt["receipt_sha256"] != fingerprint({k: v for k, v in receipt.items() if k != "receipt_sha256"})):
        return False
    if automatic:
        proof = receipt["automatic_selection"]
        if type(proof) is not dict or proof.get("source_sha256") != receipt["sha256"]:
            return False
        if receipt["status"] == "waiting":
            return (proof.get("code") in {"PROJECT_PRIVATE_NO_MATCH", "PROJECT_PRIVATE_AMBIGUOUS"} and set(files) == {ORIGINAL}
                    and all(receipt[key] is None for key in ("uri", "locator", "selection_sha256", "pdf_page", "bundle_sha256")))
        match = _PAGE_URI.fullmatch(receipt["uri"]) if type(receipt["uri"]) is str else None
        if (receipt["status"] != "selected" or proof.get("code") != "PROJECT_PRIVATE_PASSAGE_SELECTED" or not match
                or proof.get("uri") != receipt["uri"] or receipt["locator"] != {"kind": "pdf_page", "value": match[1]}):
            return False
        path = receipt["uri"].removeprefix("oks://")
        if set(files) != _FILES | {path} or files.get(path) != receipt["selection_sha256"]:
            return False
    elif receipt["uri"] != "oks://" + EXCERPT or set(files) != _FILES:
        return False
    if files.get(EXCERPT) != receipt["selection_sha256"] or files.get(BUNDLE) != receipt["bundle_sha256"]:
        return False
    try:
        number, start, end = private_pdf.parse_locator(receipt["locator"])
    except ResearchError:
        return False
    page = receipt["pdf_page"]
    fields = {"page", "document_pages", "start_char", "end_char", "page_text_sha256", "selection_sha256", "parser"}
    if (type(page) is not dict or set(page) != fields or page.get("page") != number or page.get("start_char") != start
            or type(page.get("document_pages")) is not int or not number <= page["document_pages"] <= private_pdf.MAX_PAGES
            or type(page.get("end_char")) is not int or not start < page["end_char"] or (end is not None and page["end_char"] != end)
            or page["selection_sha256"] != receipt["selection_sha256"] or not _digest(page["page_text_sha256"])):
        return False
    parser = page["parser"]
    return (type(parser) is dict and set(parser) == {"package", "version", "warnings"} and parser["package"] == "pypdf"
            and parser["version"] == private_pdf.PARSER_VERSION and type(parser["warnings"]) is int and 0 <= parser["warnings"] <= 1_000_000)


def verify_selection(raw, receipt, question):
    require(len(raw) == receipt["bytes"], "EVIDENCE_CHANGED", "The private PDF length changed.")
    if "automatic_selection" in receipt:
        from . import private_passage_recall

        candidates = _candidate_pages(raw)
        private_passage_recall.verify_candidates(candidates, _sha(raw), receipt, question)
        if receipt["status"] == "selected":
            _, binding = candidates[receipt["uri"].removeprefix("oks://")]
            require(binding["pdf_page"] == receipt["pdf_page"], "EVIDENCE_CHANGED", "The ranked page no longer matches its original binding.")
    else:
        number, _, _ = private_pdf.parse_locator(receipt["locator"])
        page, = private_pdf.extract(raw, page=number)
        require(private_pdf.bind(page, receipt["locator"]).provenance == receipt["pdf_page"], "EVIDENCE_CHANGED", "The captured page no longer matches its original binding.")
