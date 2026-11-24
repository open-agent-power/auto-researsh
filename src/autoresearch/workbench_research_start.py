"""Start one local study from an authenticated, reviewed source packet."""

from contextlib import nullcontext
import hashlib
from pathlib import Path
import re
import tempfile

from . import fairlearn_hmda_catalog as fairlearn, jobshop_catalog as jobshop
from . import fairlearn_hmda_adapter as hmda, matbench_steels_adapter as matbench, tabular_quality_adapter as tabular
from . import method_registry as registry, grouped_quality_adapter as grouped, uci_auto_mpg as uci
from . import workbench_prediction_experiment as prediction_experiment
from . import project_private_oks as private_oks, workbench_private_csv as private_csv
from . import project_private_csv_oks as private_csv_oks, workbench_private_csv_methods as csv_methods
from . import uci_topic_library as uci_topic
from . import m4_hourly_adapter as m4, m4_transport
from . import workbench_recipe_batch as recipe_batch, workbench_research_library as library_start
from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import ResearchProject, require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


COMMAND = "research_start"
SCHEMA = "local-workbench-research-start-v1"
FIELDS = ("request_id", "question", "source", "authorization", "evidence", "knowledge_scope")
MAX_PACKET_BYTES = 8 * 1024 * 1024
MAX_START_BYTES = 12 * 1024 * 1024
M4_SCHEMA = "m4-hourly-source-v1"
ROUTES = {"tabular-quality-source-v1": tabular, matbench.SOURCE_SCHEMA: matbench, hmda.SOURCE_SCHEMA: hmda,
          M4_SCHEMA: m4}
TOOLS = {jobshop.adapter.TOOL_ID, tabular.TOOL_ID, matbench.TOOL_ID, hmda.TOOL_ID, m4.TOOL_ID, grouped.TOOL_ID, registry.NUMERIC, registry.COMMON_NUMERIC, *registry.RIDGE, "data.prediction-negative-control", registry.SOURCE}
READ_LIMIT = 8
SEPARATE_ORIGINAL = "require_separate_original"


class PreflightRejected(ResearchError):
    research_start_preflight = True


def discovery():
    return {"enabled": True, "compare_enabled": True, "resume_on_restart_enabled": True, "private_csv": {"encoding": private_csv.ENCODING, "max_bytes": private_csv.MAX_BYTES, "roles_enabled": True}, "max_packet_bytes": MAX_PACKET_BYTES, "max_request_bytes": MAX_START_BYTES,
            "max_question_chars": 512, "max_tool_calls": 8, "max_evidence_reads": READ_LIMIT, "max_actions": 8, "max_fit_attempts": 40,
            "allowed_methods": sorted(TOOLS), "source_schemas": sorted(ROUTES),
            "source_encodings": {M4_SCHEMA: m4_transport.ENCODING}}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _int(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def select_source(raw, expected_sha256, *, encoding=None):
    require(type(expected_sha256) is str and expected_sha256 == _sha(raw), "EVIDENCE_CHANGED", "Uploaded source bytes differ from their supplied digest.")
    gzip_transport = encoding == m4_transport.ENCODING
    limit = MAX_PACKET_BYTES
    if gzip_transport:
        reviewed = m4_transport.REVIEWED.get(expected_sha256)
        require(reviewed is not None and len(raw) == reviewed[1], "UNREVIEWED_SOURCE",
                "Only reviewed M4 source packets use expanded storage.")
        limit = reviewed[1]
    envelope = parse_json(raw, maximum=limit, code="INVALID_SOURCE")
    schema = envelope.get("schema_version")
    nested = envelope.get("input")
    jobshop_source = type(nested) is dict and nested.get("schema_version") == jobshop.INPUT_SCHEMA
    if jobshop_source:
        schema = jobshop.INPUT_SCHEMA
    adapter = jobshop.adapter if jobshop_source else ROUTES.get(schema) if type(schema) is str else None
    require(adapter is not None and (adapter is m4) == gzip_transport,
            "UNREVIEWED_SOURCE", "No reviewed primary recipe supports this source schema and transport.")
    # A source's native loader authenticates the whole packet, including its
    # schema, scoped fields, original bytes and snapshot identity.
    verified = jobshop.load_source(raw) if jobshop_source else adapter.load_source(raw)
    selection = {"method_id": adapter.TOOL_ID, "recipe_id": recipe_batch.PRIMARY_RECIPES[adapter.TOOL_ID],
            "evaluation_ref": registry.evaluation_ref(adapter.TOOL_ID), "source_schema": schema,
            "source_sha256": expected_sha256, "source_snapshot_sha256": verified["snapshot_sha256"],
            "domain_scope": verified["scope"], "basis": "reviewed_source_schema_and_native_packet_validation"}
    return selection, verified


def validate_grant(grant, *, allow_separate_original=False):
    fields = {"budget_ref", "max_tool_calls", "max_evidence_reads", "max_actions", "allowed_methods"}
    optional = {"max_fit_attempts", "resume_on_restart", "max_private_followup_lookups"}
    if allow_separate_original:
        optional.add(SEPARATE_ORIGINAL)
    require(type(grant) is dict and fields <= set(grant) <= fields | optional
            and type(grant.get("resume_on_restart", False)) is bool
            and type(grant.get(SEPARATE_ORIGINAL, False)) is bool
            and _int(grant.get("max_private_followup_lookups", 0), 0, 1),
            "INVALID_REQUEST", "Use the exact fresh-project authorization fields.")
    lineage, allowed = grant["budget_ref"], grant["allowed_methods"]
    require(type(lineage) is str and 1 <= len(lineage) <= 500 and lineage.strip() and "\x00" not in lineage
            and _int(grant["max_tool_calls"], 1, 8) and _int(grant["max_evidence_reads"], 0, READ_LIMIT)
            and _int(grant["max_actions"], 1, 8) and _int(grant.get("max_fit_attempts", 0), 0, 40) and type(allowed) is list and 1 <= len(allowed) <= len(TOOLS)
            and all(type(item) is str for item in allowed) and len(allowed) == len(set(allowed)),
            "INVALID_REQUEST", "Provide one bounded tool pool and cumulative budget for the fresh project.")
    require(set(allowed) <= TOOLS, "METHOD_NOT_SUPPORTED", "Use only reviewed fresh-start tools.")


def authorize(body, selected):
    grant = body["authorization"]
    method = selected["method_id"]
    validate_grant(grant, allow_separate_original=method == hmda.TOOL_ID)
    allowed = grant["allowed_methods"]
    require(method in allowed, "METHOD_NOT_AUTHORIZED", "The recipe supported by this packet requires its primary tool in the authorization.")
    require(body["evidence"] is None or (grant["max_evidence_reads"] > 0 and registry.SOURCE in allowed),
            "METHOD_NOT_AUTHORIZED", "Attached evidence requires an authorized source read.")
    scope = body["knowledge_scope"]
    require(scope is None or (type(scope) is dict and scope.get("document_id") is None),
            "INVALID_SOURCE_SELECTION", "A new project can use a source digest but has no pre-existing extracted document ID.")
    supported = {method, *registry.followup_ids(method), registry.SOURCE}
    return {**grant, "effective_methods": [item for item in allowed if item in supported]}


def batch_body(body, intent):
    evidence = csv_methods.read_evidence(body, intent["private_source"]) if "private_source" in intent else body["evidence"]
    return {"request_id": intent["batch_request_id"], "project_id": intent["project_id"],
            "expected_state_version": intent["state_version"], "question": body["question"],
            "mode": intent.get("mode", "adaptive"), "max_actions": intent["authorization"]["max_actions"],
            "allowed_methods": intent["authorization"]["effective_methods"], "source_receipt_sha256s": [],
            "knowledge_scope": body["knowledge_scope"], "evidence": evidence}


def _hmda_followup(body, verified, grant):
    evidence = body["evidence"]
    separate = grant.get(SEPARATE_ORIGINAL, False)
    if separate:
        require(evidence is None, "INVALID_SOURCE_SELECTION", "Supply the archived HMDA validation record after the score.")
        require(grant["max_actions"] > 1 and grant["max_evidence_reads"] > 0 and registry.SOURCE in grant["effective_methods"],
                "METHOD_NOT_AUTHORIZED", "A separately supplied HMDA original requires an authorized follow-up source read.")
    sources = evidence.get("sources") if isinstance(evidence, dict) else None
    if isinstance(sources, list) and any(isinstance(source, dict) and source.get("id") == "uci-credit-historical" for source in sources):
        fairlearn.retained(body)
        return body
    scope = {"document_id": None, "source_sha256": hmda.VALIDATION_SHA}
    require(body["knowledge_scope"] is None or body["knowledge_scope"] == scope,
            "INVALID_SOURCE_SELECTION", "The HMDA holdout uses the archived validation record from its own split.")
    if (not separate and evidence is None and grant["max_actions"] > 1
            and grant["max_evidence_reads"] > 0 and registry.SOURCE in grant["effective_methods"]):
        evidence = {"sources": [{"id": "hmda-validation", "file_name": hmda.VALIDATION_FILE,
                                  "bytes_base64": verified["archive_base64"][hmda.VALIDATION_FILE],
                                  "url": hmda.STUDY_URL, "media_type": "text/plain",
                                  "license_note": "Archived project validation record derived from the pinned public CFPB HMDA disclosure."}],
                    "selections": [{"id": label, "source_id": "hmda-validation", "locator": {"kind": "text_lines", "value": lines}, "claim": claim}
                                   for label, lines, claim in (
                                       ("criteria", "2-19", "Archived validation metrics and the balanced-accuracy floor."),
                                       ("selection", "166-172", "Chosen arm and inner model on the archived validation split."))],
                    "remaining_questions": [hmda.REMAINING]}
    return {**body, "knowledge_scope": scope, "evidence": evidence}


def _save(manager, con, record):
    record["record_sha256"] = fingerprint({key: value for key, value in record.items() if key != "record_sha256"})
    manager._save(con, record["intent"]["request_id"], record)


def _validate(record, request_id, digest):
    intent = record.get("intent", {})
    mode = intent.get("mode", "adaptive")
    require(mode in ("adaptive", "fixed") and (mode == "fixed") == bool(intent.get("adaptive_request_id"))
            and record.get("schema_version") == SCHEMA and record.get("status") in ("preparing", "incomplete", "completed")
            and intent.get("request_id") == request_id and intent.get("request_sha256") == digest
            and intent.get("batch_request_id") == "research-start-batch-" + digest[:32]
            and record.get("record_sha256") == fingerprint({k: v for k, v in record.items() if k != "record_sha256"}),
            "EVIDENCE_CHANGED", "The saved start request or its continuation identity changed.")
    if "library" in intent:
        require(mode == "adaptive", "EVIDENCE_CHANGED", "A library intake must bind the original adaptive study.")
        library_start.validate_metadata(intent["library"], request_id=request_id, question=intent["question"], selected=intent["selection"])
    if "private_source" in intent:
        require(mode == "adaptive" and "library" not in intent and "project_private_csv" in intent["selection"]
                and private_oks.valid_receipt(intent["private_source"]), "EVIDENCE_CHANGED", "Invalid private CSV method source.")
    descriptor = intent.get("deferred_matbench")
    matbench_library = library_start.matbench_library(intent.get("library"))
    require(mode == "fixed" or matbench_library == (descriptor is not None), "EVIDENCE_CHANGED",
            "The original adaptive Matbench grant must bind its admitted archives.")
    if descriptor is not None:
        require(intent["selection"]["method_id"] == matbench.TOOL_ID and descriptor == library_start.deferred_binding(digest),
                "EVIDENCE_CHANGED", "The saved Matbench archive binding differs from its native intake.")
    return intent


def _load(con, request_id, *, linked=False):
    row = con.execute("SELECT digest,record FROM requests WHERE command=? AND id=?", (COMMAND, request_id)).fetchone()
    require(row is not None, "EVIDENCE_CHANGED" if linked else "ARTIFACT_NOT_FOUND",
            "The saved research start is unavailable.")
    record = tabular._parse(row["record"].encode("utf-8"))
    return record, _validate(record, request_id, row["digest"])


def _check_links(con, record, intent):
    primary_id, companion_id = intent.get("adaptive_request_id"), record.get("comparison_request_id")
    paired_batch_id = None
    if primary_id:
        primary, parent = _load(con, primary_id, linked=True)
        require(primary["status"] == "completed" and parent.get("mode", "adaptive") == "adaptive"
                and primary.get("comparison_request_id") == intent["request_id"]
                and intent["selection"] == parent["selection"] and intent["authorization"] == parent["authorization"]
                and ("deferred_matbench" in intent) == ("deferred_matbench" in parent)
                and intent["comparison_sha256"] == primary["result"]["batch"]["comparison_sha256"],
                "EVIDENCE_CHANGED", "The companion's original adaptive grant differs.")
        paired_batch_id = parent["batch_request_id"]
    if companion_id:
        _, companion = _load(con, companion_id, linked=True)
        require(intent.get("mode", "adaptive") == "adaptive" and companion.get("mode") == "fixed"
                and companion.get("adaptive_request_id") == intent["request_id"]
                and companion["selection"] == intent["selection"] and companion["authorization"] == intent["authorization"]
                and ("deferred_matbench" in companion) == ("deferred_matbench" in intent)
                and companion["comparison_sha256"] == record["result"]["batch"]["comparison_sha256"],
                "EVIDENCE_CHANGED", "The saved adaptive start no longer matches its companion.")
        paired_batch_id = companion["batch_request_id"]
    return paired_batch_id


def batch_comparison_link(con, batch_id):
    """Expose the exact saved companion relationship for a native recipe batch."""
    match = re.fullmatch(r"research-start-batch-([a-f0-9]{32})", batch_id)
    if match is None:
        return {}
    # Older native starts may lack the newer child-ID reservation metadata.
    row = con.execute("SELECT id,digest,record FROM requests WHERE command=? AND substr(digest,1,32)=?",
                      (COMMAND, match[1])).fetchone()
    if row is None:
        return {}
    record = tabular._parse(row["record"].encode("utf-8"))
    intent = _validate(record, row["id"], row["digest"])
    return {"comparison_batch_request_id": _check_links(con, record, intent)}


def _input_folder(manager, digest):
    require(type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest), "EVIDENCE_CHANGED", "Saved start digest changed.")
    return safe_path(manager.root / "inputs" / digest)


def _load_deferred_matbench(manager, intent):
    descriptor = intent.get("deferred_matbench")
    if descriptor is not None:
        return library_start.load_matbench_assets(_input_folder(manager, intent["request_sha256"]), descriptor)


def _batch_owner_key(batch_id):
    namespace = batch_id.partition("-batch-")[0]
    if namespace in ("research-start", "research-supply") and batch_id.startswith(namespace + "-batch-"):
        return namespace.replace("-", "_") + "_batch_owner:" + batch_id
    return None


def batch_owner(con, batch_id):
    key = _batch_owner_key(batch_id)
    if key is None:
        return None
    row = con.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def reserve_batch(con, request_id, batch_id):
    """Claim the derived key in the same transaction as its outer request."""
    require(request_id != batch_id and batch_owner(con, request_id) is None and batch_owner(con, batch_id) is None
            and con.execute("SELECT 1 FROM requests WHERE id=?", (batch_id,)).fetchone() is None,
            "IDEMPOTENCY_CONFLICT", "The study request or derived batch identifier is already occupied.")
    con.execute("INSERT INTO metadata VALUES(?,?)", (_batch_owner_key(batch_id), request_id))


def _read_source(path, selected):
    limit = MAX_PACKET_BYTES
    if selected["method_id"] == m4.TOOL_ID:
        reviewed = m4_transport.REVIEWED.get(selected["source_sha256"])
        require(reviewed is not None and reviewed[2] == selected["source_snapshot_sha256"]
                and reviewed[0] == selected["domain_scope"]["arm"],
                "EVIDENCE_CHANGED", "The saved selection differs from the reviewed M4 source identity.")
        limit = reviewed[1]
    raw = _read_file(path, limit)
    require(_sha(raw) == selected["source_sha256"], "EVIDENCE_CHANGED", "The original sealed source changed.")
    return raw


def _require_m4_scorer():
    try:
        from datasetsforecast import __version__ as version
        from datasetsforecast.m4 import M4Evaluation
    except (ImportError, OSError):
        raise PreflightRejected("M4_SCORER_UNAVAILABLE", "Install the optional datasetsforecast 1.1.0 scorer.") from None
    if version != m4.SCORER_VERSION or not callable(getattr(M4Evaluation, "evaluate", None)):
        raise PreflightRejected("M4_SCORER_UNAVAILABLE", "M4 scoring requires datasetsforecast 1.1.0.")


def _project_for_intent(manager, intent, body):
    digest = intent["request_sha256"]
    directory = safe_path(manager.root / "projects")
    directory.mkdir(exist_ok=True)
    target = safe_path(directory / digest)
    packet = safe_path(_input_folder(manager, digest) / "source.json")
    selected, grant = intent["selection"], intent["authorization"]
    if not target.exists():
        require(intent["project_id"] is None, "PROJECT_NOT_FOUND", "The original managed project is unavailable.")
        _read_source(packet, selected)
        with tempfile.TemporaryDirectory(prefix=".start-", dir=directory) as staging:
            staged_path = safe_path(Path(staging) / "project")
            staged = ResearchProject(staged_path)
            state = staged.create(source=packet, goal=body["question"], budget_ref=grant["budget_ref"],
                                  max_tool_calls=grant["max_tool_calls"], method_id=selected["method_id"])
            if grant["max_evidence_reads"] < READ_LIMIT:
                staged.limit_evidence_budget(request_id="research-start-budget-" + digest[:32],
                    expected_limit=READ_LIMIT, new_limit=grant["max_evidence_reads"], expected_state_version=state["state_version"],
                    reason="Apply the source-read allowance supplied with the original fresh-project authorization.")
            if "prediction_experiment" in selected:
                prediction_experiment.bind(staged, selected["prediction_experiment"], digest)
            if library_start.private_source(intent) is not None or "project_private_csv" in selected:
                staged.root.chmod(0o700)
            staged.root.rename(target)
    project = ResearchProject(target)
    _read_source(safe_path(project.root / "source.json"), selected)
    state = project.status()
    require(state["registration"] == {"goal": body["question"], "budget_ref": grant["budget_ref"],
            "max_tool_calls": grant["max_tool_calls"], "source_sha256": selected["source_sha256"], "method_id": selected["method_id"]}
            and state["source_snapshot_sha256"] == selected["source_snapshot_sha256"]
            and state["source_scope"] == selected["domain_scope"] and state["budget"]["evidence_read_limit"] == grant["max_evidence_reads"]
            and (intent["project_id"] is None or state["id"] == intent["project_id"]),
            "EVIDENCE_CHANGED", "The managed project differs from the original start authorization.")
    return state


def _check_completed(manager, record, intent):
    _load_deferred_matbench(manager, intent)
    _check_private_csv_oks(manager, intent)
    result = record.get("result")
    require(type(result) is dict and result.get("project_id") == intent["project_id"]
            and result.get("selection") == intent["selection"] and result.get("authorization") == intent["authorization"]
            and result.get("batch_request_id") == intent["batch_request_id"]
            and result.get("adaptive_request_id") == intent.get("adaptive_request_id")
            and result.get("library") == (intent.get("library") or {}).get("resolution")
            and result.get("private_source") == library_start.private_source(intent)
            and result.get("private_csv_oks") == intent.get("private_csv_oks"),
            "EVIDENCE_CHANGED", "The saved study receipt differs from its start authorization.")
    try:
        with manager._connect(readonly=True) as con:
            row, project = manager._project(con, intent["project_id"])
        continuation = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
    except ResearchError as error:
        if error.code in ("ARTIFACT_NOT_FOUND", "PROJECT_NOT_FOUND"):
            raise ResearchError("EVIDENCE_CHANGED", "The accepted study's original project or batch record is unavailable.") from error
        raise
    require(row["slot"] == intent["request_sha256"], "EVIDENCE_CHANGED",
            "The managed project source differs from the original study start receipt.")
    _read_source(safe_path(project.root / "source.json"), intent["selection"])
    require(continuation["status"] == "completed" and continuation["body"]["project_id"] == intent["project_id"]
            and continuation["body"]["mode"] == intent.get("mode", "adaptive")
            and continuation["result"]["status"] == result["status"] and continuation["result"]["batch"] == result["batch"]
            and (intent.get("mode") != "fixed" or intent["comparison_sha256"] == result["batch"]["comparison_sha256"]),
            "EVIDENCE_CHANGED", "The saved recipe batch differs from the original study start receipt.")


def prepare(manager, body, digest, raw, *, private_profile=None):
    selected, verified = select_source(raw, _sha(raw) if private_profile else body["source"]["sha256"], encoding=body["source"].get("encoding"))
    grant = authorize(body, selected)
    if "project_private" in body:
        csv_methods.inputs(body)
        csv_methods.authorize(body)
    if body["authorization"].get("max_private_followup_lookups"):
        require("project_private" in body and isinstance(csv_methods.inputs(body), private_oks.collections.Collection),
                "INVALID_PROJECT_PRIVATE", "A second local lookup requires the private CSV and its original document collection.")
    if private_profile is not None:
        selected["project_private_csv"] = private_profile
    if selected["method_id"] == tabular.TOOL_ID:
        require(private_profile is not None or not verified["spec"]["source_url"].startswith(private_csv.BOUND_URI),
                "PROJECT_PRIVATE_SCOPE", "Use the original CSV in its private upload transport.")
        design = None
        private_prediction = (private_profile and not private_profile.get("pearson_pair")
                              and not private_csv.private_zero_objective.terms(body["question"])
                              and private_csv.PREDICT.search(body["question"]))
        if not private_profile or (private_prediction and not private_profile["missing_evidence"]):
            try:
                roles = private_profile["roles"] if private_profile else None
                if (private_profile is None and selected["source_sha256"] == uci.PACKET_SHA256
                        and verified["snapshot_sha256"] == uci.SOURCE_SNAPSHOT):
                    roles = uci.topic_roles(body["question"])
                design = prediction_experiment.plan(body["question"], grant, verified, private_roles=roles)
            except ResearchError as error:
                if private_profile is None or error.code not in ("UNSUPPORTED_SCOPE", "INVALID_TRAINING"):
                    raise
                private_profile["missing_evidence"].append(str(error))
            if (private_prediction and private_profile["roles"]["target"] and design is None
                    and not private_profile["missing_evidence"]):
                private_profile["missing_evidence"].append("The named prediction needs an explicit local Ridge method and fit allowance.")

        if design is not None:
            selected["prediction_experiment"] = design
    steel_folds = verified["steel_folds"] if selected["method_id"] == matbench.TOOL_ID else None
    resolved = _hmda_followup(body, verified, grant) if selected["method_id"] == hmda.TOOL_ID else body
    batch_id = "research-start-batch-" + digest[:32]
    original = canonical(body).encode("utf-8")
    require(len(original) <= MAX_START_BYTES, "INPUT_TOO_LARGE", "Research start exceeds its bounded request size.")
    # Validate the exact inline evidence and user-facing question before a
    # project exists. A real project ID and version are bound after intake.
    preview = {"project_id": "project-" + "0" * 32, "state_version": 0, "batch_request_id": batch_id, "authorization": grant}
    manager._recipe_batch_inputs(batch_body(resolved, preview))
    return selected, grant, original, steel_folds, resolved


def _comparison_parent(manager, con, request_id, adaptive_request_id, selected, grant):
    parent, intent = _load(con, adaptive_request_id)
    require(library_start.private_source(intent) is None and "project_private_csv" not in intent["selection"], "PROJECT_PRIVATE_SCOPE",
            "A project-private original cannot be copied into a fixed companion project.")
    result = parent.get("result") or {}
    batch = result.get("batch") or {}
    expected = batch.get("comparison_sha256")
    status = result.get("status")
    stop = batch.get("stop") or {}
    comparable_stop = status == "completed" or (status == "waiting" and stop.get("code") in ("MISSING_EVIDENCE", "METHOD_SELECTION_WAITING"))
    require(parent["status"] == "completed" and comparable_stop and intent.get("mode", "adaptive") == "adaptive"
            and type(expected) is str and re.fullmatch(r"[a-f0-9]{64}", expected)
            and batch.get("steps") and all(step.get("status") == "completed" for step in batch["steps"]),
            "COMPARISON_NOT_AVAILABLE", "A fixed companion needs a verified adaptive run with committed actions and a comparable stop.")
    require(parent.get("comparison_request_id") in (None, request_id), "COMPARISON_ALREADY_ACCEPTED",
            "This adaptive study already owns an original completed or recoverable fixed comparison.")
    require(intent["selection"] == selected and intent["authorization"] == grant,
            "EVIDENCE_CHANGED", "A comparison must use the same original source and authorized limits.")
    _check_completed(manager, parent, intent)
    return parent, expected


def _verify_active_privacy(con, intent):
    project_id = intent["project_id"]
    private = library_start.private_source(intent) is not None or "project_private_csv" in intent["selection"]
    private_oks.require_active_project(con, project_id, expected_private=project_id is not None and private)


def start(manager, body, digest, raw, prepared, *, identity, max_projects, adaptive_request_id=None,
          library=None, writer_held=False, matbench_assets=None, private_assets=None, private_oks_launcher=None):
    selected, grant, original, steel_folds, resolved = prepared
    request_id = body["request_id"]
    batch_id = "research-start-batch-" + digest[:32]
    mode = "fixed" if adaptive_request_id is not None else "adaptive"
    if library is not None:
        require(SEPARATE_ORIGINAL not in grant, "INVALID_REQUEST", "The separate original authorization requires direct HMDA intake.")
        require(mode == "adaptive", "INVALID_REQUEST", "A library intake binds the original adaptive study.")
        library_start.validate_metadata(library, request_id=request_id, question=body["question"], selected=selected)
        library_start.check_original(body, library)
    if selected["method_id"] == jobshop.adapter.TOOL_ID:
        require((library or {}).get("resolution", {}).get("schema_version") == jobshop.SCHEMA or adaptive_request_id is not None,
                "UNREVIEWED_SOURCE", "Start the approved OR-Tools example through the local research library.")
    matbench_library = library_start.matbench_library(library)
    private = (library or {}).get("private_source")
    private_profile = selected.get("project_private_csv")
    require(private_assets is None or (private is not None and private_assets.receipt == private),
            "EVIDENCE_CHANGED", "The private capture must bind the reviewed library attachment.")
    require(matbench_assets is None or matbench_library, "INVALID_REQUEST", "Only an approved Matbench library may attach these archives.")
    with nullcontext() if writer_held else manager._writer():
        with manager._connect() as con:
            old = manager._old(con, body, digest)
            if old is not None:
                intent = _validate(old, request_id, digest)
                _verify_active_privacy(con, intent)
                require(intent.get("mode", "adaptive") == mode and intent.get("adaptive_request_id") == adaptive_request_id
                        and intent.get("library") == library,
                        "IDEMPOTENCY_CONFLICT", "Use the original adaptive or fixed authorization for this ID.")
                _check_links(con, old, intent)
                if "private_source" in intent:
                    private = intent["private_source"]
                    csv_methods.verify(_input_folder(manager, digest), body, private)
                if old["status"] == "completed":
                    _check_completed(manager, old, intent)
                    return manager._completed(old)
            parent, expected = (None, None) if adaptive_request_id is None else _comparison_parent(
                manager, con, request_id, adaptive_request_id, selected, grant)
            if old is None and steel_folds is not None:
                try:
                    matbench.require_scorer(steel_folds)
                except ResearchError as error:
                    raise PreflightRejected(error.code, str(error)) from error
            if old is None and selected["method_id"] == jobshop.adapter.TOOL_ID:
                try:
                    jobshop.check_solver(jobshop.load_source(raw))
                except ResearchError as error:
                    raise PreflightRejected(error.code, str(error)) from error
            if old is None and selected["method_id"] == m4.TOOL_ID:
                _require_m4_scorer()
            runtime = identity()
            if parent is not None:
                require(parent["intent"]["runtime"] == runtime, "CODE_CHANGED",
                        "A comparable fixed run requires the adaptive study's original implementation.")
            folder = _input_folder(manager, digest)
            if old is None:
                admitted = _load_deferred_matbench(manager, parent["intent"]) if parent is not None else matbench_assets
                require(not matbench_library or admitted is not None, "EVIDENCE_CHANGED",
                        "The approved Matbench archives must be available before native intake.")
                deferred = library_start.deferred_binding(digest) if admitted is not None else None
                manager._no_staged_switch(con, manager._active(con))
                require(con.execute("SELECT COUNT(*) FROM requests WHERE command IN ('create','import','research_start')").fetchone()[0] < max_projects,
                        "PROJECT_LIMIT", "The shared workbench project limit is exhausted.")
                private_csv_capture = None
                if private_profile is not None:
                    try:
                        private_csv_capture = private_csv_oks.prepare_candidates(
                            private_oks_launcher, private_profile, body["question"], grant, selected.get("prediction_experiment"))
                        _apply_private_csv_selection(selected, private_csv_capture.receipt)
                        if "project_private" in body:
                            require(private_oks_launcher is not None, "PROJECT_PRIVATE_OKS_DISABLED", "Private method intake requires the local project OKS launcher.")
                            private_assets = private_oks.capture(private_oks_launcher, csv_methods.inputs(body), body["question"])
                            private = private_assets.receipt
                    except (OSError, ResearchError) as error:
                        raise PreflightRejected(getattr(error, "code", "PROJECT_PRIVATE_OKS_UNAVAILABLE"),
                                                "The private CSV could not be admitted to its local OKS directory.") from error
                try:
                    reserve_batch(con, request_id, batch_id)
                except ResearchError as error:
                    raise PreflightRejected(error.code, str(error)) from error
                folder.mkdir(mode=0o700 if private is not None or private_profile is not None else 0o777, parents=True, exist_ok=True)
                write_bytes_once(safe_path(folder / "source.json"), raw)
                write_bytes_once(safe_path(folder / "start-request.json"), original)
                if private is not None:
                    require(private_assets is not None, "EVIDENCE_CHANGED", "The reviewed private original is unavailable.")
                    private = private_oks.persist(folder, private_assets)
                    if library is not None:
                        library = {**library, "private_source": private}
                if deferred is not None:
                    library_start.persist_matbench_assets(folder, deferred, admitted)
                intent = {"request_id": request_id, "request_sha256": digest, "question": body["question"],
                          "selection": selected, "authorization": grant, "batch_request_id": batch_id,
                          "project_id": None, "state_version": None, "runtime": runtime, "mode": mode}
                if grant.get("max_private_followup_lookups"):
                    intent["private_followup_launcher_sha256"] = private_oks_launcher.executable_sha256
                if grant.get("resume_on_restart") is True:
                    from . import workbench_restart_recovery
                    intent["restart_protocol_sha256"] = workbench_restart_recovery.code_identity()
                if parent is not None:
                    intent.update(adaptive_request_id=adaptive_request_id, comparison_sha256=expected)
                if library is not None:
                    intent["library"] = library
                elif private is not None:
                    intent["private_source"] = private
                if deferred is not None:
                    intent["deferred_matbench"] = deferred
                if private_csv_capture is not None:
                    private_csv_oks.persist(folder, private_csv_capture, private_profile, question=body["question"], grant=grant)
                    intent["private_csv_oks"] = private_csv_capture.receipt
                record = manager._accept(con, body, digest, COMMAND, intent)
                record["schema_version"] = SCHEMA
                _save(manager, con, record)
                if parent is not None:
                    parent["comparison_request_id"] = request_id
                    _save(manager, con, parent)
            else:
                record = old
                _load_deferred_matbench(manager, intent)
                _check_private_csv_oks(manager, intent)
                if private is not None:
                    private_oks.verify_saved(folder, private)
                deferred = intent.get("deferred_matbench")
                require(intent["runtime"] == runtime, "CODE_CHANGED", "An unfinished start requires its original implementation.")
                _apply_private_csv_selection(selected, intent.get("private_csv_oks"))
                require(intent["selection"] == selected and intent["authorization"] == grant
                        and _read_source(safe_path(folder / "source.json"), selected) == raw
                        and _read_file(safe_path(folder / "start-request.json"), MAX_START_BYTES) == original,
                        "EVIDENCE_CHANGED", "The original source or study authorization changed.")
        state = _project_for_intent(manager, intent, body)
        with manager._connect() as con:
            target = safe_path(manager.root / "projects" / digest)
            if intent["project_id"] is None:
                require(not state["actions"] and not state["evidence_actions"] and not state.get("controller_requests"),
                        "STALE_STATE", "The unpublished managed project already contains actions.")
                require(con.execute("SELECT 1 FROM projects WHERE id=? OR slot=?", (state["id"], digest)).fetchone() is None,
                        "WORKBENCH_CHANGED", "The start project's managed slot is already occupied.")
                con.execute("INSERT INTO projects VALUES(?,?,?,NULL)", (state["id"], body["question"], digest))
                if private is not None or "project_private_csv" in selected:
                    private_oks.mark_private_project(con, state["id"], request_id, workspace=target)
                intent.update(project_id=state["id"], state_version=state["state_version"])
                record["status"] = "incomplete"
                _save(manager, con, record)
            else:
                _, managed = manager._project(con, intent["project_id"])
                require(managed.root == target, "WORKBENCH_CHANGED", "The start's original project binding changed.")
            manager._no_staged_switch(con, manager._active(con) if manager._active(con) != state["id"] else None)
            con.execute("INSERT OR REPLACE INTO metadata VALUES('active_project_id',?)", (state["id"],))
        deferred_options = {"deferred_matbench": deferred} if deferred is not None else {}
        if private_oks_launcher is not None and grant.get("max_private_followup_lookups"):
            deferred_options["private_followup_launcher"] = private_oks_launcher
        continued = manager._run_batch(batch_body(resolved, intent), recipe_run=True, start_request_id=request_id,
                                       expected_comparison_sha256=expected, **deferred_options)
        saved = manager._read_batch_record(batch_id, expect_recipe=True)
        result = manager._response(COMMAND, request_id, state["id"], status=continued["status"],
                                   selection=selected, authorization=grant, batch_request_id=batch_id, batch=continued["batch"])
        if adaptive_request_id is not None:
            result["adaptive_request_id"] = adaptive_request_id
        if library is not None:
            result["library"] = library["resolution"]
        if private is not None:
            result["private_source"] = private
        if "private_csv_oks" in intent:
            result["private_csv_oks"] = intent["private_csv_oks"]
        record.update(status="completed" if saved["status"] == "completed" else "incomplete", result=result)
        with manager._connect() as con:
            from .workbench_research_delivery import enroll
            enroll(manager, con, record)
            _save(manager, con, record)
        return dict(result, replayed=old is not None)


def _private_recipe(selected):
    if selected.get("prediction_experiment"):
        return private_csv_oks.RIDGE_DESIGN
    if (selected.get("project_private_csv") or {}).get("pearson_pair"):
        return private_csv_oks.PEARSON_RECIPE
    return selected["recipe_id"]


def _apply_private_csv_selection(selected, receipt):
    if private_csv_oks.is_candidate_receipt(receipt):
        require(receipt["conditions"]["ridge_design"] == bool(selected.get("prediction_experiment")),
                "EVIDENCE_CHANGED", "The saved private CSV design eligibility differs from its original preparation.")
        selected["study_recipe_id"] = receipt["selection"]["selected"]
        if selected["study_recipe_id"] != private_csv_oks.RIDGE_DESIGN:
            selected.pop("prediction_experiment", None)


def _check_private_csv_oks(manager, intent):
    profile = intent["selection"].get("project_private_csv")
    receipt = intent.get("private_csv_oks")
    # Earlier admitted native CSV requests can predate the optional local OKS capture.
    if receipt is not None:
        require(profile is not None, "EVIDENCE_CHANGED", "The saved private CSV capture has no owning project data.")
        selected = intent["selection"]
        folder = _input_folder(manager, intent["request_sha256"])
        if private_csv_oks.is_candidate_receipt(receipt):
            private_csv_oks.verify_saved(folder, receipt, profile, question=intent["question"], grant=intent["authorization"])
            require("study_recipe_id" in selected and selected["study_recipe_id"] == receipt["selection"]["selected"]
                    and ("prediction_experiment" in selected) == (selected["study_recipe_id"] == private_csv_oks.RIDGE_DESIGN),
                    "EVIDENCE_CHANGED", "The saved study recipe differs from the private CSV ranked selection.")
            return
        # Older accepted starts recalled the general audit before the follow-up design became a separate card.
        saved_id = (receipt.get("recipe") or {}).get("id")
        recipe_id = selected["recipe_id"] if saved_id == selected["recipe_id"] else _private_recipe(selected)
        private_csv_oks.verify_saved(folder, receipt, profile, recipe_id)


def read_record(manager, request_id):
    identifier(request_id)
    with manager._connect(readonly=True) as con:
        record, intent = _load(con, request_id)
        _verify_active_privacy(con, intent)
        _check_links(con, record, intent)
    if "library" in intent or "private_source" in intent:
        original_body(manager, record)
    if record["status"] == "completed":
        _check_completed(manager, record, intent)
    else:
        _load_deferred_matbench(manager, intent)
        _check_private_csv_oks(manager, intent)
    return record


def original_body(manager, record):
    intent = record["intent"]
    digest = intent["request_sha256"]
    raw = _read_file(safe_path(_input_folder(manager, digest) / "start-request.json"), MAX_START_BYTES)
    body = parse_json(raw, maximum=MAX_START_BYTES, code="EVIDENCE_CHANGED")
    require(fingerprint(body) == digest and body.get("request_id") == intent["request_id"],
            "EVIDENCE_CHANGED", "The original study intake changed.")
    if "private_source" in intent:
        csv_methods.verify(_input_folder(manager, digest), body, intent["private_source"])
    if "library" in intent:
        library_start.check_original(body, intent["library"])
        private = library_start.private_source(intent)
        if private is not None:
            folder = _input_folder(manager, digest)
            original = private_oks.verify_saved(folder, private)
            if private.get("schema_version") == private_oks.collections.SCHEMA:
                wire = private_oks.collections.verify(folder, private, body["question"])
                library = intent["library"]
                require(fingerprint({**library["request"], "project_private": wire}) == library["request_sha256"],
                        "EVIDENCE_CHANGED", "The document collection differs from the original library request.")
                return body
            is_pdf = private.get("media_type") == private_oks.pdf_capture.MEDIA_TYPE
            if is_pdf:
                private_oks.pdf_capture.verify_selection(original, private, body["question"])
            elif "automatic_selection" in private:
                fields = uci_topic.private_passage_fields(intent["library"]["resolution"])
                private_oks.passages.verify(original, private, body["question"], topic_fields=fields)
            if private.get("status") == "waiting":
                attachment = private_oks.pdf_capture.Attachment(private["file_name"], original, None) if is_pdf else private_oks.Attachment(private["file_name"], original, None, None)
                wire = attachment.wire()
                library = intent["library"]
                require(fingerprint({**library["request"], "project_private": wire}) == library["request_sha256"],
                        "EVIDENCE_CHANGED", "The retained private input differs from the original library request.")
    return body
