"""Durable, project-free waiting for a local-only public research topic."""

from dataclasses import asdict
import json
from pathlib import PurePosixPath
from threading import Thread

from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import require, safe_path
from .research_recipe import parse_json


RETAIN = "retain_waiting"
SCHEMA = "local-workbench-public-topic-v1"
LOOKUP_REVISION = "lookup_revision"
_PREFIX = "public-research-topic:"
_CHECKED = "public-topic-catalog-check:"
_LIMIT = 32 * 1024
_NEXT = {
    "METHOD_NOT_AUTHORIZED": "Provide an approved original and recipe usable under the saved authorization.",
    "OKS_ENTRY_AMBIGUOUS": "Resolve the overlapping entries in the approved local catalog, then search again.",
    "PUBLIC_TOPIC_SEARCH_UNCONFIRMED": "Check the original search outcome and explicitly retry the local lookup if needed.",
    "RESEARCH_LIBRARY_DISABLED": "Open this workbench with a local approved research catalog.",
}


def _key(request_id):
    return _PREFIX + identifier(request_id)


def read(con, request_id):
    row = con.execute("SELECT value FROM metadata WHERE key=?", (_key(request_id),)).fetchone()
    if row is None:
        return None
    data = parse_json(row[0].encode(), maximum=_LIMIT, code="EVIDENCE_CHANGED")
    binding = {key: value for key, value in data.items() if key != "record_sha256"}
    fields = {"schema_version", "request", "request_sha256", "lookup_revision", "oks_lookups",
              "unconfirmed_searches", "searching", "resolution"}
    require(set(binding) in (fields, fields | {"catalog_sha256", "startup_attempts"})
            and data["schema_version"] == SCHEMA and data.get("record_sha256") == fingerprint(binding)
            and type(data["request"]) is dict and set(data["request"]) == {"request_id", "question", "authorization", RETAIN}
            and data["request"]["request_id"] == request_id and data["request"][RETAIN] is True
            and fingerprint(data["request"]) == data["request_sha256"]
            and all(type(data[key]) is int and data[key] >= 0 for key in (LOOKUP_REVISION, "oks_lookups", "unconfirmed_searches"))
            and type(data["searching"]) is bool
            and data["oks_lookups"] + data["unconfirmed_searches"] + int(data["searching"]) <= data[LOOKUP_REVISION]
            and (data["resolution"] is None or type(data["resolution"]) is dict),
            "EVIDENCE_CHANGED", "The saved public topic or its search ledger changed.")
    if "catalog_sha256" in data:
        sha = data["catalog_sha256"]
        require((sha is None or (type(sha) is str and len(sha) == 64 and set(sha) <= set("0123456789abcdef")))
                and type(data["startup_attempts"]) is int and 0 <= data["startup_attempts"] <= data[LOOKUP_REVISION],
                "EVIDENCE_CHANGED", "The saved catalog identity or startup attempts changed.")
    return data


def _save(con, data):
    data["record_sha256"] = fingerprint({key: value for key, value in data.items() if key != "record_sha256"})
    con.execute("INSERT OR REPLACE INTO metadata VALUES (?,?)", (_key(data["request"]["request_id"]), canonical(data)))


def review(manager, body, digest, *, catalog_available, revision=None, catalog_sha256=None, startup=False):
    """Reserve before the local search. Only the caller's current revision may retry."""
    from . import workbench_research_start as native

    request_id = body["request_id"]
    with manager._connect() as con:
        data = read(con, request_id)
        already_saved = data is not None
        if data is None:
            require(not startup and revision is None and not request_id.startswith(("research-start-batch-", "research-supply-batch-"))
                    and native.batch_owner(con, request_id) is None,
                    "IDEMPOTENCY_CONFLICT", "Use an unoccupied original public topic identifier.")
            data = {"schema_version": SCHEMA, "request": body, "request_sha256": digest,
                    LOOKUP_REVISION: 0, "oks_lookups": 0, "unconfirmed_searches": 0,
                    "searching": False, "resolution": None, "catalog_sha256": None, "startup_attempts": 0}
            _save(con, data)
        else:
            require(data["request_sha256"] == digest and data["request"] == body,
                    "IDEMPOTENCY_CONFLICT", "Use the saved public topic and its unchanged authorization.")
            if revision != data[LOOKUP_REVISION]:
                return data, False, True
        if not catalog_available:
            return data, False, already_saved
        checked = None if catalog_sha256 is None else _CHECKED + fingerprint([request_id, catalog_sha256])
        if startup and not ("catalog_sha256" in data and checked is not None and catalog_sha256 != data["catalog_sha256"]
                            and body["authorization"].get("resume_on_restart") is True
                            and con.execute("SELECT 1 FROM metadata WHERE key=?", (checked,)).fetchone() is None):
            return data, False, True
        if checked is not None:
            con.execute("INSERT OR IGNORE INTO metadata VALUES (?,?)", (checked, catalog_sha256))
        data["catalog_sha256"] = catalog_sha256
        data["startup_attempts"] = data.get("startup_attempts", 0) + int(startup)
        data["unconfirmed_searches"] += int(data["searching"])
        data.update(searching=True, lookup_revision=data[LOOKUP_REVISION] + 1)
        _save(con, data)
        return data, True, False


def searched(manager, data, resolution):
    """Record the observed native lookup separately from future research actions."""
    require(type(resolution.get("lookup_count")) is int and resolution["lookup_count"] in (0, 1)
            and resolution.get("question") == data["request"]["question"]
            and resolution.get("status") in ("ready", "waiting") and "public_acquisition" not in resolution,
            "EVIDENCE_CHANGED", "The local search receipt does not match the original local-only topic.")
    with manager._connect() as con:
        saved = read(con, data["request"]["request_id"])
        require(saved == data and data["searching"], "EVIDENCE_CHANGED", "The original search attempt differs.")
        data["oks_lookups"] += resolution["lookup_count"]
        data.update(searching=False, resolution=resolution)
        _save(con, data)


def require_native(con, request_id, library):
    saved = read(con, request_id)
    require(saved is None or (type(library) is dict and library.get("request") == saved["request"]
            and library.get("request_sha256") == saved["request_sha256"] and not library.get("private_source")),
            "IDEMPOTENCY_CONFLICT", "This request ID is reserved for its original public library topic.")


def summary(data, batch=None):
    request = data["request"]
    resolution = data["resolution"] or {}
    code = ("PUBLIC_TOPIC_STARTED" if batch is not None else "PUBLIC_TOPIC_SEARCH_UNCONFIRMED" if data["searching"]
            else resolution.get("code") or ("PUBLIC_TOPIC_READY_TO_REVIEW" if resolution else "RESEARCH_LIBRARY_DISABLED"))
    missing = [] if batch is not None else resolution.get("missing_evidence") or [
        _NEXT.get(code, "Add an applicable original and reviewed recipe to the approved local catalog, then search again.")]
    budget = (batch or {}).get("budget", {})
    return {"schema_version": SCHEMA, "request_id": request["request_id"], "question": request["question"],
            "authorization": request["authorization"], LOOKUP_REVISION: data[LOOKUP_REVISION],
            "status": "started" if batch is not None else "waiting", "code": code,
            "missing_evidence": missing,
            **({"startup_attempts": data["startup_attempts"]} if data.get("startup_attempts") else {}),
            "usage": {"oks_lookups": data["oks_lookups"],
                      "unconfirmed_searches": data["unconfirmed_searches"] + int(data["searching"]),
                      "official_http_gets": 0, "local_tool_calls": budget.get("local_tool_calls_used", 0),
                      "evidence_reads": budget.get("evidence_reads_used", 0), "fit_attempts": budget.get("fit_attempts_used", 0)}}


def waiting(data, *, replayed):
    return {"schema_version": SCHEMA, "request_id": data["request"]["request_id"], "project_id": None,
            "status": "waiting", "replayed": replayed, "topic_intake": summary(data)}


def attach(manager, result):
    if result.get("project_id") is None:
        return result
    with manager._connect(readonly=True) as con:
        data = read(con, result["request_id"])
    return {**result, "topic_intake": summary(data, result.get("batch"))} if data is not None else result


def catalog_identity(catalog):
    """Capture the approved configuration and whether its declared files are locally available."""
    from .oks_source_entry import LocalOKSSourceCatalog

    if not isinstance(catalog, LocalOKSSourceCatalog):
        return None
    entries = {key: asdict(entry) for key, entry in catalog.entries.items()}
    materials = set()
    for entry in entries.values():
        materials.update(value for key, value in entry.items() if key.endswith("_path") and type(value) is str)
        materials.update(card["wiki_path"] for card in entry["recipe_cards"] if type(card["wiki_path"]) is str)
    availability = {}
    for name in sorted(materials):
        relative = PurePosixPath(name)
        if not relative.parts or relative.is_absolute() or ".." in relative.parts or relative.as_posix() != name:
            availability[name] = None
            continue
        try:
            path = safe_path(catalog.root.joinpath(*relative.parts))
            availability[name] = path.stat().st_size if path.is_file() else None
        except (OSError, ResearchError):
            availability[name] = None
    return fingerprint({"entries": entries, "availability": availability, "executable_sha256": catalog.executable_sha256,
                        "volume_headings_enabled": catalog.volume_headings_enabled})


def start_worker(manager, catalog, *, after):
    """Run only after the existing native recovery pass has released its writer."""
    if catalog is None:
        return None

    def task():
        try:
            after.join()
            identity = catalog_identity(catalog)
            if identity is None:
                return
            manager.restart_intake_identity()
            with manager._connect(readonly=True) as con:
                rows = con.execute("SELECT key FROM metadata WHERE key GLOB ? AND NOT EXISTS "
                                   "(SELECT 1 FROM requests WHERE id=substr(metadata.key, ?)) ORDER BY rowid",
                                   (_PREFIX + "*", len(_PREFIX) + 1))
                ids = [row[0].removeprefix(_PREFIX) for row in rows]
            for request_id in ids:
                with manager._connect(readonly=True) as con:
                    data = read(con, request_id)
                    if (data is None or "catalog_sha256" not in data or data["catalog_sha256"] == identity
                            or data["request"]["authorization"].get("resume_on_restart") is not True):
                        continue
                try:
                    result = manager.start_research_library(data["request"], catalog=catalog,
                                                            topic_revision=data[LOOKUP_REVISION], startup_catalog=identity)
                    if result.get("status") != "idle" and not result.get("replayed"):
                        print(json.dumps({"event": "retained_topic_startup", "request_id": request_id,
                                          "status": result.get("status")}), flush=True)
                except ResearchError as error:
                    print(json.dumps({"event": "retained_topic_startup", "status": "held", "code": error.code}), flush=True)
        except Exception:
            print(json.dumps({"event": "retained_topic_startup", "status": "held", "code": "TOPIC_STARTUP_FAILED"}), flush=True)

    worker = Thread(target=task, name="workbench-retained-topics", daemon=True)
    worker.start()
    return worker
