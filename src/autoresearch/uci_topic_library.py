"""Connect official UCI directory discovery to the existing workbench study start."""

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
import os
import re

from . import project_private_oks as private_oks
from . import uci_directory_intake as journal, uci_topic_discovery as uci
from .contracts import ResearchError, fingerprint
from .research_project import require


FIELD = "public_discovery"
SCHEMA = uci.SCHEMA
METHODS = {"data.tabular-quality-audit", "data.numeric-association", "research.source-selection"}
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_ASSETS = ("directory", "publication", "table")


def discovery(catalog, enabled):
    if catalog is None or not enabled or os.name != "posix":
        return None
    return {"source": uci.PROVIDER, "label": "UCI public energy dataset directory", "max_http_gets": journal.MAX_GETS,
            "allowed_methods": sorted(METHODS), "project_private_text_enabled": True}


def private_passage_fields(resolution):
    """Use only the resolved Energy Efficiency fields for bilingual private recall."""
    if resolution.get("schema_version") != SCHEMA or resolution.get("status") != "ready":
        return None
    source = resolution["source"]
    if source.get("dataset_id") != 242 or not resolution.get("method_selection"):
        return None
    columns = source.get("columns", [])
    if len(columns) != 2 or {column["role"] for column in columns} != {"Feature", "Target"}:
        return None
    fields = [column["description"] for column in columns]
    aliases = [(name, *(alias for alias, field in uci._PUBLISHER_TERMS.items() if field == name)) for name in fields]
    return tuple(aliases) if all(len(names) > 1 for names in aliases) else None


def _waiting(body, code, *, ranked=None, usage=None):
    receipt = {"schema_version": uci.SCHEMA, "status": "waiting", "code": code, "provider": uci.PROVIDER}
    if ranked is not None:
        receipt["directory"] = ranked
    if usage is not None:
        receipt["public_acquisition"] = usage
    return {"schema_version": "local-workbench-research-start-library-v1", "command": "research_start_library",
            "request_id": body["request_id"], "project_id": None, "status": "waiting", "replayed": False,
            "preflight_rejected": True, "library": receipt}


def _scope(grant):
    require(set(grant["allowed_methods"]) == METHODS and grant.get("max_fit_attempts", 0) == 0
            and grant["max_actions"] >= 3 and grant["max_tool_calls"] >= 2 and grant["max_evidence_reads"] >= 1,
            "METHOD_NOT_AUTHORIZED", "Authorize the local table audit, Pearson calculation and exact source read without fitting.")


def resolve(manager, body, digest, catalog):
    """Resolve a public candidate under the manager's existing writer lock before accepting a project."""
    require(os.name == "posix", "UCI_DIRECTORY_HOST_UNSUPPORTED", "Public directory intake requires the POSIX acquisition journal.")
    _scope(body["authorization"])
    question = body["question"]
    if not uci.supports_question(question):
        return _waiting(body, "UCI_DIRECTORY_UNSUPPORTED_QUESTION"), None
    with journal.acquire(manager.root, request_id=body["request_id"], request_sha256=digest,
                         max_gets=body[FIELD]["max_http_gets"]) as intake:
        ranked = None
        try:
            directory_raw, directory_record, _ = intake.get(journal.Target("directory"), uci.directory)
            chosen, ranked = uci.resolve_question(directory_raw, question, catalog)
            if chosen is None:
                return _waiting(body, ranked["code"], ranked=ranked, usage=intake.usage()), None
            candidate, pair = chosen
            number, slug = str(candidate.dataset_id), candidate.slug
            publication_raw, publication_record, (_, publication) = intake.get(journal.Target("publication", number, slug),
                lambda raw: uci.primary_publication(raw, candidate))
            _, table_record, (packet, evidence, source) = intake.get(journal.Target("table", number, slug),
                lambda raw: uci.materials(raw, candidate, pair, publication, publication_raw))
        except ResearchError as error:
            return _waiting(body, error.code, ranked=ranked, usage=intake.usage()), None
        receipt = {"schema_version": uci.SCHEMA, "status": "ready", "provider": uci.PROVIDER,
                   "question": question, "lookup_count": 1, "entry_id": f"uci-public-{number}", "directory": ranked,
                   "source": source, "public_acquisition": {**intake.usage(), "assets": {
                       "directory": directory_record, "publication": publication_record, "table": table_record}}}
        if method := uci.select_linear_method(question):
            receipt["method_selection"] = method
        receipt["resolution_sha256"] = fingerprint(receipt)
    native = {"request_id": body["request_id"], "question": question, "authorization": body["authorization"],
              "source": {"sha256": source["packet_sha256"], "packet_base64": b64encode(packet).decode("ascii")},
              "evidence": evidence, "knowledge_scope": None}
    return receipt, native


def _require(condition):
    require(condition, "EVIDENCE_CHANGED", "The retained UCI directory, publication or original table scope changed.")


def _sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def validate(value, receipt, selected):
    request = value["request"]
    private = value.get("private_source")
    method = uci.select_linear_method(request["question"])
    _require((private is None or private.get("status") in {"selected", "waiting"} and private.get("source_id") == private_oks.SOURCE_ID)
             and journal.valid_grant(request.get(FIELD))
             and set(receipt) == {"schema_version", "status", "provider", "question", "lookup_count", "entry_id", "directory", "source",
                                  "public_acquisition", "resolution_sha256"} | ({"method_selection"} if method else set())
             and receipt.get("method_selection") == method and receipt["status"] == "ready"
             and receipt["provider"] == uci.PROVIDER and receipt["question"] == request["question"] and receipt["lookup_count"] == 1
             and receipt["resolution_sha256"] == fingerprint({key: value for key, value in receipt.items() if key != "resolution_sha256"}))
    source = receipt["source"]
    _require(type(source) is dict and source.get("packet_sha256") == selected["source_sha256"]
             and source.get("source_snapshot_sha256") == selected["source_snapshot_sha256"]
             and selected["method_id"] == "data.tabular-quality-audit" and type(source.get("dataset_id")) is int
             and receipt["entry_id"] == f"uci-public-{source['dataset_id']}")
    discovery = receipt["directory"]
    _require(type(discovery) is dict and discovery.get("code") == "UCI_DIRECTORY_SELECTED"
             and discovery.get("exact_pairs") == [source["dataset_id"]] and type(discovery.get("candidate_count")) is int
             and 1 <= discovery["candidate_count"] <= 25 and _sha(discovery.get("directory_sha256")) and type(discovery.get("recall")) is list
             and any(type(hit) is dict and hit.get("uri") == f"oks://raw/uci-{source['dataset_id']}.md"
                     and _sha(hit.get("source_sha256")) for hit in discovery["recall"]))
    acquired = receipt["public_acquisition"]
    _require(type(acquired) is dict and type(acquired.get("assets")) is dict and set(acquired["assets"]) == set(_ASSETS)
             and acquired.get("max_http_gets") == request[FIELD]["max_http_gets"]
             and type(acquired.get("http_gets")) is int and 0 <= acquired["http_gets"] <= acquired["max_http_gets"]
             and type(acquired.get("requests")) is list and len(acquired["requests"]) == 3)
    allowed_urls = (uci.BASE + uci.DIRECTORY, source.get("publication_url"), source.get("csv_url"))
    digests = (discovery["directory_sha256"], source.get("publication_sha256"), source.get("raw_sha256"))
    for stage, url, digest, attempt in zip(_ASSETS, allowed_urls, digests, acquired["requests"]):
        asset = acquired["assets"][stage]
        _require(type(url) is str and type(asset) is dict and type(attempt) is dict and attempt.get("stage") == stage
                 and attempt.get("response_recorded") is True and attempt.get("mode") in {"official_http", "cache"}
                 and attempt.get("url") == asset.get("url") == url and asset.get("sha256") == digest and _sha(digest)
                 and type(asset.get("bytes")) is int and 0 < asset["bytes"] <= (uci.MAX_TABLE_BYTES if stage == "table" else uci.MAX_PAGE_BYTES))
    _require(acquired["http_gets"] == sum(attempt["mode"] == "official_http" for attempt in acquired["requests"]))


def _original(source):
    value = source.get("bytes_base64") if type(source) is dict else None
    _require(type(value) is str and 0 < len(value) <= 4 * ((uci.MAX_PAGE_BYTES + 2) // 3))
    try:
        raw = b64decode(value, validate=True)
    except (Base64Error, ValueError):
        _require(False)
    _require(b64encode(raw).decode("ascii") == value)
    return raw


def check_original(body, receipt):
    evidence = body.get("evidence")
    _require(body.get("knowledge_scope") is None and type(evidence) is dict and type(evidence.get("sources")) is list
             and len(evidence["sources"]) == 2)
    raw, page = map(_original, evidence["sources"])
    try:
        candidate, publication = uci.primary_publication(page)
        pair = uci._named_pair(candidate, body["question"])
        _require(pair is not None)
        packet, native_sources, source = uci.materials(raw, candidate, pair, publication, page)
    except ResearchError:
        _require(False)
    assets = receipt["public_acquisition"]["assets"]
    _require(assets["publication"]["bytes"] == len(page) and assets["table"]["bytes"] == len(raw)
             and receipt["source"] == source and native_sources == evidence and body["source"] == {
                "sha256": source["packet_sha256"], "packet_base64": b64encode(packet).decode("ascii")})
