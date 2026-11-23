"""Bind one approved library resolution to the existing Workbench start request."""

from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
import re

from . import tabular_quality_adapter as tabular
from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import require


COMMAND = "research_start_library"
SCHEMA = "local-workbench-research-start-library-v1"
MAX_REQUEST_BYTES = 8192
FIELDS = {"request_id", "question", "entry_id", "authorization"}
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


def _sha(value):
    return type(value) is str and _SHA256.fullmatch(value) is not None


def discover(catalog):
    if catalog is None:
        return []
    return [{"entry_id": key, "label": f"GovInfo CFR {item.edition}, Title {item.title}, § {item.section}",
             "scope": {"edition": item.edition, "title": item.title, "volume": item.volume, "section": item.section}}
            for key, item in sorted(catalog.entries.items())]


def _request(body):
    require(type(body) is dict and set(body) == FIELDS, "INVALID_REQUEST", "Use the exact research library request fields.")
    identifier(body["request_id"])
    identifier(body["entry_id"], "entry_id")
    question = body["question"]
    require(type(question) is str and 1 <= len(question) <= 512 and question.strip() == question
            and not any(ord(c) < 32 for c in question), "INVALID_REQUEST", "Provide one bounded research question.")
    try:
        raw = canonical(body).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise ResearchError("INVALID_REQUEST", "A finite JSON command is required.") from None
    require(len(raw) <= MAX_REQUEST_BYTES, "INPUT_TOO_LARGE", "The library request exceeds its bounded input size.")
    return sha256(raw).hexdigest()


def _metadata_error(condition):
    require(condition, "EVIDENCE_CHANGED", "The original library request or resolution differs from its saved study.")


def validate_metadata(value, *, request_id, question, selected):
    """Check the public intake and normalized provenance stored in native intent."""
    _metadata_error(type(value) is dict and set(value) == {"request", "request_sha256", "resolution"}
                    and _sha(value["request_sha256"]))
    request = value["request"]
    try:
        digest = _request(request)
    except ResearchError:
        _metadata_error(False)
    _metadata_error(request["request_id"] == request_id and request["question"] == question
                    and digest == value["request_sha256"])
    receipt = value["resolution"]
    _metadata_error(type(receipt) is dict and set(receipt) == {"schema_version", "entry_id", "question", "oks_version",
                    "lookup_limit_per_channel", "lookup_count", "status", "source", "reviewed_recipes", "resolution_sha256"})
    _metadata_error(receipt["schema_version"] == "local-oks-source-resolution-v1" and receipt["status"] == "ready"
                    and receipt["entry_id"] == request["entry_id"] and receipt["question"] == question
                    and receipt["lookup_count"] == 1 and receipt["lookup_limit_per_channel"] == 4
                    and _sha(receipt["resolution_sha256"])
                    and fingerprint({key: item for key, item in receipt.items() if key != "resolution_sha256"}) == receipt["resolution_sha256"])
    source = receipt["source"]
    _metadata_error(type(source) is dict and set(source) == {"archive_url", "archive_sha256", "section", "quote", "source_sha256",
                    "uri", "locator", "native_packet_sha256"}
                    and all(_sha(source[key]) for key in ("archive_sha256", "source_sha256", "native_packet_sha256"))
                    and source["native_packet_sha256"] == selected["source_sha256"]
                    and type(source["quote"]) is str and 1 <= len(source["quote"]) <= 60_000
                    and type(source["archive_url"]) is str and type(source["uri"]) is str
                    and source["locator"] == {"kind": "text_lines", "value": "1"})
    recipes = receipt["reviewed_recipes"]
    _metadata_error(type(recipes) is list and len(recipes) == 2
                    and all(type(item) is dict and set(item) == {"recipe_id", "uri", "card_sha256", "rank"}
                            and _sha(item["card_sha256"]) and type(item["uri"]) is str
                            and type(item["rank"]) is int and 1 <= item["rank"] <= 4 for item in recipes)
                    and recipes[0]["recipe_id"] == selected["recipe_id"] and recipes[1]["recipe_id"] == "cited-document-source-review")


def check_original(body, metadata):
    """Tie the recorded library resolution to the exact sealed native input."""
    request, resolution = metadata["request"], metadata["resolution"]
    original = resolution["source"]
    _metadata_error(body["request_id"] == request["request_id"] and body["question"] == request["question"]
                    and body["authorization"] == request["authorization"]
                    and body["source"]["sha256"] == original["native_packet_sha256"]
                    and body["knowledge_scope"] == {"document_id": None, "source_sha256": original["source_sha256"]})
    evidence = body["evidence"]
    _metadata_error(type(evidence) is dict and type(evidence.get("sources")) is list and len(evidence["sources"]) == 1
                    and type(evidence.get("selections")) is list and len(evidence["selections"]) == 1)
    source, selection = evidence["sources"][0], evidence["selections"][0]
    _metadata_error(source.get("id") == selection.get("source_id") == request["entry_id"]
                    and source.get("url") == original["archive_url"] and selection.get("locator") == original["locator"])
    value = source.get("bytes_base64")
    _metadata_error(type(value) is str and 0 < len(value) <= 80_000)
    try:
        raw = b64decode(value, validate=True)
    except (Base64Error, ValueError):
        _metadata_error(False)
    _metadata_error(raw == (original["quote"] + "\n").encode("utf-8") and sha256(raw).hexdigest() == original["source_sha256"])


def start(manager, body, *, catalog):
    """Serialize lookup, native startup acceptance, and original-ID recovery."""
    from . import workbench_research_start as native

    try:
        digest = _request(body)
    except ResearchError as error:
        raise native.PreflightRejected(error.code, str(error)) from error
    request_id = body["request_id"]
    with manager._writer():
        with manager._connect(readonly=True) as con:
            row = con.execute("SELECT command FROM requests WHERE id=?", (request_id,)).fetchone()
            if row is None and native.batch_owner(con, request_id) is not None:
                raise native.PreflightRejected("IDEMPOTENCY_CONFLICT", "This identifier is reserved for a saved study batch.")
        if row is not None:
            require(row["command"] == native.COMMAND, "IDEMPOTENCY_CONFLICT", "The original ID belongs to another local command.")
            record = native.read_record(manager, request_id)
            saved = record["intent"].get("library")
            require(saved is not None and saved["request_sha256"] == digest and saved["request"] == body,
                    "IDEMPOTENCY_CONFLICT", "Use the original library question, entry, and grant for this ID.")
            if record["status"] == "completed":
                return manager._completed(record)
            return manager._start_research(native.original_body(manager, record), library=saved, writer_held=True)
        if catalog is None:
            raise native.PreflightRejected("RESEARCH_LIBRARY_DISABLED", "The host has not enabled a research library catalog.")
        try:
            native.authorize({"authorization": body["authorization"], "evidence": {}, "knowledge_scope": None},
                             {"method_id": tabular.TOOL_ID})
            resolved = catalog.resolve(entry_id=body["entry_id"], question=body["question"])
        except ResearchError as error:
            raise native.PreflightRejected(error.code, str(error)) from error
        if resolved.materials is None:
            return {"schema_version": SCHEMA, "command": COMMAND, "request_id": request_id, "project_id": None,
                    "status": "waiting", "replayed": False, "preflight_rejected": True, "library": resolved.receipt}
        metadata = {"request": body, "request_sha256": digest, "resolution": resolved.receipt}
        return manager._start_research(resolved.start_body(request_id, body["authorization"]), library=metadata, writer_held=True)
