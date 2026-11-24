"""One project-only recall over multiple byte-sealed texts with document-specific evidence anchors."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from . import private_passage_recall as passages
from . import project_private_oks as notes
from .contracts import fingerprint
from .research_project import require, safe_path
from .source_evidence_adapter import _read_file


SCHEMA = "project-private-document-collection-v1"
MAX_DOCUMENTS = 4


@dataclass(frozen=True)
class Collection:
    documents: tuple

    def wire(self):
        return {"documents": [doc.wire() for doc in self.documents]}

    def manifest(self):
        return [{"file_name": doc.file_name, "sha256": notes._sha(doc.raw), "bytes": len(doc.raw)} for doc in self.documents]


def parse(value):
    require(type(value) is dict and set(value) == {"documents"} and type(value["documents"]) is list
            and 2 <= len(value["documents"]) <= MAX_DOCUMENTS, "INVALID_PROJECT_PRIVATE", "Submit two to four private text documents.")
    require(all(type(doc) is dict and type(doc.get("file_name")) is str and Path(doc["file_name"]).suffix.lower() in {".txt", ".md"}
                for doc in value["documents"]), "INVALID_PROJECT_PRIVATE", "A text collection accepts .txt and .md documents.")
    docs = tuple(notes.parse_attachment(doc) for doc in value["documents"])
    require(all(doc.locator is None for doc in docs) and len({doc.file_name.casefold() for doc in docs}) == len(docs)
            and len({doc.raw for doc in docs}) == len(docs) and sum(len(doc.raw) for doc in docs) <= notes.MAX_BYTES,
            "INVALID_PROJECT_PRIVATE", "Use distinct documents and filenames, with at most 16 KiB total and no preset lines.")
    return Collection(docs)


def _original(digest):
    return "documents/" + digest + ".txt"


def _candidates(documents):
    result = {}
    for doc in documents:
        digest = notes._sha(doc.raw)
        for local, (raw, span) in passages.passages(doc.raw).items():
            stem = local.removeprefix("raw/")
            result[f"raw/doc-{digest}-{stem}"] = (raw, {**span, "document_sha256": digest})
    require(len(result) <= passages.MAX_PASSAGES, "PROJECT_PRIVATE_PASSAGES_UNSUPPORTED",
            "The combined documents exceed the 64-passage project search bound.")
    return result


def capture(catalog, collection, question):
    catalog._check_executable()
    manifest = collection.manifest()
    manifest_digest = fingerprint(manifest)
    docs = {notes._sha(doc.raw): doc for doc in collection.documents}
    files = {_original(digest): doc.raw for digest, doc in docs.items()}
    with TemporaryDirectory(prefix="autoresearch-private-documents-") as temporary:
        root = Path(temporary)
        chosen, proof = passages.rank_candidates(catalog, root, _candidates(collection.documents), manifest_digest, question)
        selected = None
        if chosen is not None:
            doc = docs[chosen["document_sha256"]]
            selected = notes.parse_attachment({**doc.wire(), "locator": chosen["locator"]}, native_lines=True)
            require(notes._sha(selected.excerpt) == chosen["selection_sha256"], "EVIDENCE_CHANGED", "The selection differs from the original document.")
            notes.commit_selection(root, selected, str(catalog.executable))
            files.update({name: _read_file(safe_path(root / name), 2 * notes.MAX_BYTES) for name in notes._FILES})
            files[chosen["uri"].removeprefix("oks://")] = selected.excerpt
        details = selected.summary() if selected else {"file_name": None, "sha256": manifest_digest, "bytes": sum(r["bytes"] for r in manifest),
                                                      "locator": None, "selection_sha256": None}
        hashes = {path: notes._sha(raw) for path, raw in files.items()}
        receipt = {**details, "schema_version": SCHEMA, "documents": manifest, "manifest_sha256": manifest_digest,
                   "scope": "project_private", "source_id": notes.SOURCE_ID, "oks_version": notes.oks.OKS_VERSION,
                   "lookup_count": 1, "uri": chosen["uri"] if chosen else None, "status": "selected" if chosen else "waiting",
                   "bundle_sha256": hashes.get(notes.BUNDLE), "file_sha256s": hashes, "automatic_selection": proof}
        return notes.Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files, selected)


def valid(receipt):
    fields = {"schema_version", "documents", "manifest_sha256", "scope", "source_id", "oks_version", "lookup_count", "uri",
              "status", "bundle_sha256", "file_sha256s", "automatic_selection", "receipt_sha256", "file_name",
              "sha256", "locator", "selection_sha256", "bytes"}
    if (set(receipt) != fields or receipt["schema_version"] != SCHEMA or receipt["scope"] != "project_private" or receipt["source_id"] != notes.SOURCE_ID
            or receipt["oks_version"] != notes.oks.OKS_VERSION or receipt["lookup_count"] != 1
            or receipt["receipt_sha256"] != fingerprint({k: v for k, v in receipt.items() if k != "receipt_sha256"})):
        return False
    manifest, hashes, auto = receipt["documents"], receipt["file_sha256s"], receipt["automatic_selection"]
    if (type(manifest) is not list or not 2 <= len(manifest) <= MAX_DOCUMENTS or type(hashes) is not dict or type(auto) is not dict
            or receipt["manifest_sha256"] != fingerprint(manifest) or auto.get("source_sha256") != receipt["manifest_sha256"]):
        return False
    if any(type(row) is not dict or set(row) != {"file_name", "bytes", "sha256"} or type(row["bytes"]) is not int
           or not 0 < row["bytes"] <= notes.MAX_BYTES or type(row["file_name"]) is not str or type(row["sha256"]) is not str
           or not notes._SHA.fullmatch(row["sha256"]) for row in manifest):
        return False
    paths = {_original(r["sha256"]): r["sha256"] for r in manifest}
    total = sum(row["bytes"] for row in manifest)
    if (len(paths) != len(manifest) or len({r["file_name"].casefold() for r in manifest}) != len(manifest) or total > notes.MAX_BYTES
            or any(hashes.get(k) != v for k, v in paths.items()) or any(type(v) is not str or not notes._SHA.fullmatch(v) for v in hashes.values())):
        return False
    if receipt["status"] == "waiting":
        return (auto.get("code") in {"PROJECT_PRIVATE_NO_MATCH", "PROJECT_PRIVATE_AMBIGUOUS"} and hashes == paths
                and receipt["bytes"] == total and receipt["sha256"] == receipt["manifest_sha256"]
                and all(receipt[k] is None for k in ("file_name", "uri", "bundle_sha256", "locator", "selection_sha256")))
    path = receipt["uri"].removeprefix("oks://") if type(receipt["uri"]) is str else ""
    match = passages.DOCUMENT_PATH.fullmatch(path)
    return bool(receipt["status"] == "selected" and auto.get("code") == "PROJECT_PRIVATE_PASSAGE_SELECTED"
                and match and match[1] == receipt["sha256"] and receipt["uri"] == auto.get("uri") == "oks://" + path
                and {k: receipt[k] for k in ("file_name", "bytes", "sha256")} in manifest
                and set(hashes) == set(paths) | notes._FILES | {path} and hashes[notes.ORIGINAL] == receipt["sha256"]
                and hashes[notes.BUNDLE] == receipt["bundle_sha256"]
                and hashes[notes.EXCERPT] == hashes[path] == receipt["selection_sha256"])


def original(folder, receipt, digest):
    require(valid(receipt), "EVIDENCE_CHANGED", "Invalid private document collection.")
    require(any(row["sha256"] == digest for row in receipt["documents"]), "ARTIFACT_NOT_FOUND", "Unknown project-private document.")
    raw = _read_file(safe_path(folder / notes.FOLDER / _original(digest)), notes.MAX_BYTES)
    require(notes._sha(raw) == digest, "EVIDENCE_CHANGED", "The retained private document changed.")
    return raw


def verify(folder, receipt, question):
    documents = tuple(notes.Attachment(row["file_name"], original(folder, receipt, row["sha256"]), None, None)
                      for row in receipt["documents"])
    collection = Collection(documents)
    require(collection.manifest() == receipt["documents"], "EVIDENCE_CHANGED", "The retained private manifest changed.")
    digest = receipt["manifest_sha256"]
    passages.verify_candidates(_candidates(documents), digest, {**receipt, "sha256": digest}, question)
    return collection.wire()
