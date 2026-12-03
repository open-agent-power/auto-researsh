"""Bind one approved library resolution to the existing Workbench start request."""

from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
import re

from . import fairlearn_hmda_catalog as fairlearn, jobshop_catalog as jobshop

from . import govinfo_public_ingest as public, method_registry as registry, uci_auto_mpg as uci
from . import matbench_citrine as citrine, matbench_steels_adapter as matbench, tabular_quality_adapter as tabular
from . import govinfo_volume_headings as volume, private_pdf, private_pdf_capture as pdf_capture
from . import project_private_oks as private_oks, uci_directory_intake, uci_topic_library
from .contracts import ResearchError, canonical, fingerprint, identifier
from . import workbench_research_topic as topic
from .oks_source_entry import MATBENCH_PACKET_LIMIT, MATBENCH_SCHEMA, MatbenchEntry, MatbenchOriginalAssets
from .research_project import require, safe_path, write_bytes_once
from .source_evidence_adapter import _read_file


COMMAND = "research_start_library"
SCHEMA = "local-workbench-research-start-library-v1"
MAX_TEXT_REQUEST_BYTES = 32 * 1024
MAX_REQUEST_BYTES = 4 * ((private_pdf.MAX_BYTES + 2) // 3) + 8192
FIELDS = {"request_id", "question", "entry_id", "authorization"}
PUBLIC_INTAKE = "public_intake"
PUBLIC_ACQUISITION = "public_acquisition"
MATBENCH_ORIGINAL_FILE = "matbench-original-v3.json"
MATBENCH_COMPANION_FILE = "matbench-steel-strength.json.gz"
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


def _sha(value):
    return type(value) is str and _SHA256.fullmatch(value) is not None


def discover(catalog):
    if catalog is None:
        return []
    entries = []
    pdf_enabled = private_pdf.available()
    for key, item in sorted(catalog.entries.items()):
        if isinstance(item, MatbenchEntry):
            descriptor = {"label": "Matbench steels · Citrine v3", "scope": {"dataset": matbench.SCOPE["dataset"], "source": "citrine-v3"}}
        elif isinstance(item, uci.Entry):
            descriptor = {"label": "UCI Auto MPG · Ridge 验证", "scope": {"dataset": "uci_auto_mpg", "source": "uci-public-archive"},
                          "public_intake_enabled": public.supports_uci(key, item)}
        elif isinstance(item, fairlearn.Entry):
            descriptor = {"label": "Fairlearn · Delaware HMDA 2019", "scope": {"dataset": "hmda_delaware_2019"},
                          "project_private_enabled": False, "project_private_pdf_enabled": False}
        elif isinstance(item, jobshop.Entry):
            descriptor = {"label": "OR-Tools · 官方最小作业车间排程", "scope": {"dataset": jobshop.ENTRY_ID},
                          "project_private_enabled": False, "project_private_pdf_enabled": False}
        else:
            descriptor = {"label": f"GovInfo CFR {item.edition}, Title {item.title}, § {item.section}",
                          "scope": {"edition": item.edition, "title": item.title, "volume": item.volume, "section": item.section}}
            if public.supported(key, item):
                descriptor["public_intake_enabled"] = True
                if getattr(catalog, "volume_headings_enabled", False):
                    descriptor["scope"]["indexed_volume_headings"] = volume.COUNT
                    descriptor["label"] = f"GovInfo · 2025 CFR Title 17, volume 1 · {volume.COUNT} 个独立条文标题"
        entries.append({"entry_id": key, "project_private_enabled": True, "project_private_pdf_enabled": pdf_enabled, **descriptor})
    return entries


def _request(body):
    require(type(body) is dict and FIELDS - {"entry_id"} <= set(body) <= FIELDS | {"project_private", PUBLIC_INTAKE, topic.RETAIN, uci_topic_library.FIELD},
            "INVALID_REQUEST", "Use the exact research library request fields.")
    if topic.RETAIN in body:
        require(body[topic.RETAIN] is True and not {"entry_id", "project_private", PUBLIC_INTAKE}.intersection(body),
                "INVALID_REQUEST", "Retain only an automatic local public topic without attachments or a network grant.")
    identifier(body["request_id"])
    if "entry_id" in body:
        identifier(body["entry_id"], "entry_id")
    if uci_topic_library.FIELD in body:
        require(not set(body) & {"entry_id", PUBLIC_INTAKE, topic.RETAIN}
                and uci_directory_intake.valid_grant(body[uci_topic_library.FIELD]),
                "INVALID_REQUEST", "Directory intake accepts its approved source and one 0–3 GET grant.")
    if PUBLIC_INTAKE in body:
        grant = body[PUBLIC_INTAKE]
        require(type(grant) is dict and set(grant) == {"max_http_gets"} and type(grant["max_http_gets"]) is int
                and grant["max_http_gets"] == 1, "INVALID_REQUEST", "Public acquisition accepts one explicit HTTPS GET authorization.")
    question = body["question"]
    require(type(question) is str and 1 <= len(question) <= 512 and question.strip() == question
            and not any(ord(c) < 32 for c in question), "INVALID_REQUEST", "Provide one bounded research question.")
    try:
        raw = canonical(body).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise ResearchError("INVALID_REQUEST", "A finite JSON command is required.") from None
    limit = 8192
    if "project_private" in body:
        limit = MAX_REQUEST_BYTES if pdf_capture.is_upload(body["project_private"]) else MAX_TEXT_REQUEST_BYTES
    require(len(raw) <= limit, "INPUT_TOO_LARGE", "The library request exceeds its bounded input size.")
    return sha256(raw).hexdigest()


def _metadata_error(condition):
    require(condition, "EVIDENCE_CHANGED", "The original library request or resolution differs from its saved study.")


def validate_metadata(value, *, request_id, question, selected):
    """Check the public intake and normalized provenance stored in native intent."""
    _metadata_error(type(value) is dict and set(value) in ({"request", "request_sha256", "resolution"},
                    {"request", "request_sha256", "resolution", "private_source"})
                    and _sha(value["request_sha256"]))
    request = value["request"]
    private = value.get("private_source")
    try:
        digest = _request(request)
    except ResearchError:
        _metadata_error(False)
    _metadata_error("project_private" not in request and request["request_id"] == request_id and request["question"] == question
                    and (digest == value["request_sha256"] if private is None else private_oks.valid_receipt(private)))
    receipt = value["resolution"]
    _metadata_error(type(receipt) is dict)
    if receipt.get("schema_version") == uci_topic_library.SCHEMA:
        uci_topic_library.validate(value, receipt, selected)
        return
    is_matbench = receipt.get("schema_version") == MATBENCH_SCHEMA
    is_uci = receipt.get("schema_version") == uci.SCHEMA
    is_hmda = receipt.get("schema_version") == fairlearn.SCHEMA
    is_volume = receipt.get("schema_version") == volume.SCHEMA
    is_jobshop = receipt.get("schema_version") == jobshop.SCHEMA
    source_fields = {"raw_reference", "native_packet", "original", "companion"} if is_matbench else {"source"}
    if is_volume:
        source_fields.add("heading_collection")
    if "local_query" in receipt:
        _metadata_error((is_uci and uci.topic_roles(question) is not None and receipt["local_query"] == uci.TOPIC_QUERY)
                        or (is_jobshop and jobshop.scenario(question) is not None and receipt["local_query"] == jobshop.TOPIC_QUERY))
        source_fields.add("local_query")
    acquired = PUBLIC_ACQUISITION in receipt
    if acquired:
        _metadata_error(not is_matbench and PUBLIC_INTAKE in request)
        source_fields.add(PUBLIC_ACQUISITION)
    _metadata_error(set(receipt) == {"schema_version", "entry_id", "question", "oks_version", "lookup_limit_per_channel",
                    "lookup_count", "status", "reviewed_recipes", "resolution_sha256"} | source_fields)
    _metadata_error(receipt["schema_version"] in {"local-oks-source-resolution-v1", MATBENCH_SCHEMA, uci.SCHEMA, volume.SCHEMA, fairlearn.SCHEMA, jobshop.SCHEMA}
                    and receipt["status"] == "ready" and type(receipt["entry_id"]) is str
                    and ("entry_id" not in request or receipt["entry_id"] == request["entry_id"])
                    and receipt["question"] == question
                    and (receipt["lookup_count"] == 1 or (is_volume and receipt["lookup_count"] == 2
                         and "unique_heading_words" in receipt["heading_collection"]))
                    and receipt["lookup_limit_per_channel"] == 4
                    and _sha(receipt["resolution_sha256"])
                    and fingerprint({key: item for key, item in receipt.items() if key != "resolution_sha256"}) == receipt["resolution_sha256"])
    if is_matbench:
        _validate_matbench_resolution(receipt, selected)
    elif is_jobshop:
        _metadata_error(private is None and not acquired and PUBLIC_INTAKE not in request
                        and receipt["entry_id"] == jobshop.ENTRY_ID
                        and selected["method_id"] == jobshop.adapter.TOOL_ID and selected["recipe_id"] == jobshop.RECIPES[0]
                        and receipt["source"] == jobshop.reference(question)
                        and selected["source_sha256"] == receipt["source"]["native_packet_sha256"])
    elif is_hmda:
        _metadata_error(private is None and not acquired and receipt["entry_id"] == fairlearn.ENTRY_ID
                        and selected["source_sha256"] == fairlearn.PACKET_SHA and selected["recipe_id"] == fairlearn.RECIPES[0])
    elif is_uci:
        design = selected.get("prediction_experiment") or {}
        _metadata_error(acquired == (PUBLIC_INTAKE in request) and receipt["entry_id"] == uci.ENTRY_ID
                        and receipt["source"] == uci.source_reference("oks://" + uci.RAW_REFERENCE_PATH)
                        and selected["method_id"] == tabular.TOOL_ID and selected["source_sha256"] == uci.PACKET_SHA256
                        and selected["source_snapshot_sha256"] == uci.SOURCE_SNAPSHOT
                        and design.get("resource", {}).get("id") == uci.RIDGE_RECIPE
                        and design.get("training", {}).get("feature_columns") == list(uci.FEATURES)
                        and design.get("training", {}).get("split_group_columns") == list(uci.GROUPS))
        if acquired:
            public.validate_receipt(receipt[PUBLIC_ACQUISITION], receipt)
    else:
        _validate_govinfo_resolution(receipt["source"], selected)
        source = receipt["source"]
        opted_in = (PUBLIC_INTAKE in request and receipt["entry_id"] == public.ENTRY_ID and source["archive_url"] == public.URL
                    and source["archive_sha256"] == public.ARCHIVE_SHA256 and source["source_sha256"] == public.EXCERPT_SHA256
                    and source["native_packet_sha256"] == public.PACKET_SHA256 and source["uri"] == "oks://" + public.FILES["raw_path"])
        if is_volume:
            _metadata_error(volume.valid_selection(receipt))
            opted_in = PUBLIC_INTAKE in request
        _metadata_error(acquired == opted_in)
        if acquired:
            public.validate_receipt(receipt[PUBLIC_ACQUISITION], receipt)
    recipes = receipt["reviewed_recipes"]
    expected = uci.RECIPES if is_uci else (selected["recipe_id"], "cited-document-source-review")
    _metadata_error(type(recipes) is list and len(recipes) == len(expected)
                    and all(type(item) is dict and set(item) == {"recipe_id", "uri", "card_sha256", "rank"}
                            and _sha(item["card_sha256"]) and type(item["uri"]) is str
                            and type(item["rank"]) is int and 1 <= item["rank"] <= 4 for item in recipes)
                    and tuple(row["recipe_id"] for row in recipes) == expected)
    if is_jobshop:
        _metadata_error(all(row["uri"] == "oks://" + jobshop.card_path(row["recipe_id"])
                            and row["card_sha256"] == jobshop.digest(jobshop.card_bytes(row["recipe_id"])) for row in recipes))
    if is_hmda:
        _metadata_error(all(row["uri"] == "oks://" + fairlearn.card_path(row["recipe_id"])
                            and row["card_sha256"] == fairlearn.digest(fairlearn.card_bytes(row["recipe_id"])) for row in recipes))
    if is_uci:
        _metadata_error(all(row["uri"] == f'oks://wiki/prediction/strategies/{row["recipe_id"]}.md'
                            and row["card_sha256"] == sha256(uci.card_bytes(row["recipe_id"])).hexdigest() for row in recipes))


def _validate_govinfo_resolution(source, selected):
    _metadata_error(type(source) is dict and set(source) == {"archive_url", "archive_sha256", "section", "quote", "source_sha256",
                    "uri", "locator", "native_packet_sha256"}
                    and all(_sha(source[key]) for key in ("archive_sha256", "source_sha256", "native_packet_sha256"))
                    and source["native_packet_sha256"] == selected["source_sha256"]
                    and type(source["quote"]) is str and 1 <= len(source["quote"]) <= 60_000
                    and type(source["archive_url"]) is str and type(source["uri"]) is str
                    and source["locator"] == {"kind": "text_lines", "value": "1"})


def _validate_matbench_resolution(receipt, selected):
    packet, reference = receipt["native_packet"], receipt["raw_reference"]
    _metadata_error(selected["method_id"] == matbench.TOOL_ID
                    and type(packet) is dict and set(packet) == {"sha256", "source_snapshot_sha256", "bytes"}
                    and packet["sha256"] == selected["source_sha256"] and packet["source_snapshot_sha256"] == selected["source_snapshot_sha256"]
                    and type(packet["bytes"]) is int and 1 <= packet["bytes"] <= MATBENCH_PACKET_LIMIT
                    and type(reference) is dict and set(reference) == {"uri", "sha256"} and _sha(reference["sha256"])
                    and type(reference["uri"]) is str and reference["uri"].startswith("oks://raw/"))
    _metadata_error(receipt["original"] == {"sha256": citrine.CITRINE_SHA, "url": citrine.CITRINE, "bytes": citrine.CITRINE_BYTES}
                    and receipt["companion"] == {"sha256": citrine.COMPANION_SHA, "url": citrine.COMPANION, "bytes": citrine.COMPANION_BYTES})


def matbench_library(metadata):
    return metadata is not None and metadata["resolution"]["schema_version"] == MATBENCH_SCHEMA


def private_source(intent):
    return intent.get("private_source") or (intent.get("library") or {}).get("private_source")


def deferred_binding(intake_sha256):
    _metadata_error(_sha(intake_sha256))
    return {"intake_sha256": intake_sha256, "original_sha256": citrine.CITRINE_SHA, "companion_sha256": citrine.COMPANION_SHA}


def _verify_assets(assets):
    _metadata_error(isinstance(assets, MatbenchOriginalAssets))
    try:
        citrine.require_originals(assets.companion, assets.original)
    except ValueError:
        _metadata_error(False)


def persist_matbench_assets(input_folder, descriptor, assets):
    _metadata_error(descriptor == deferred_binding(input_folder.name))
    _verify_assets(assets)
    write_bytes_once(safe_path(input_folder / MATBENCH_ORIGINAL_FILE), assets.original)
    write_bytes_once(safe_path(input_folder / MATBENCH_COMPANION_FILE), assets.companion)


def load_matbench_assets(input_folder, descriptor):
    """Read only the exact approved retained assets for a native intake."""
    _metadata_error(descriptor == deferred_binding(input_folder.name))
    try:
        assets = MatbenchOriginalAssets(_read_file(safe_path(input_folder / MATBENCH_ORIGINAL_FILE), citrine.CITRINE_BYTES),
                                         _read_file(safe_path(input_folder / MATBENCH_COMPANION_FILE), citrine.COMPANION_BYTES))
    except (OSError, ResearchError):
        _metadata_error(False)
    _verify_assets(assets)
    return assets


def check_original(body, metadata):
    """Tie the recorded library resolution to the exact sealed native input."""
    request, resolution = metadata["request"], metadata["resolution"]
    private = metadata.get("private_source")
    if private and private.get("status") == "waiting":
        private = None
    _metadata_error(body["request_id"] == request["request_id"] and body["question"] == request["question"]
                    and body["authorization"] == request["authorization"])
    if resolution["schema_version"] == uci_topic_library.SCHEMA:
        if private is not None:
            evidence = body["evidence"]
            _check_private(evidence, metadata, public_count=2)
            body = {**body, "evidence": {**evidence, "sources": evidence["sources"][:2], "selections": evidence["selections"][:2]}}
        uci_topic_library.check_original(body, resolution)
        return
    if matbench_library(metadata):
        _metadata_error(body["source"]["sha256"] == resolution["native_packet"]["sha256"])
        if private is None:
            _metadata_error(body["evidence"] is None and body["knowledge_scope"] == {"document_id": None, "source_sha256": citrine.CITRINE_SHA})
        else:
            _metadata_error(body["knowledge_scope"] is None)
            _check_private(body["evidence"], metadata, public_count=0)
        return
    if resolution["schema_version"] == jobshop.SCHEMA:
        _metadata_error(private is None and jobshop.retained(body) == resolution["source"])
        return
    if resolution["schema_version"] == fairlearn.SCHEMA:
        _metadata_error(private is None and fairlearn.retained(body) == resolution["source"])
        return
    if resolution["schema_version"] == uci.SCHEMA:
        if private is not None:
            _metadata_error(body["knowledge_scope"] is None)
            evidence = body["evidence"]
            _check_private(evidence, metadata, public_count=1)
            # Verify the complete published input independently of the appended private selection.
            body = {**body, "knowledge_scope": {"document_id": None, "source_sha256": uci.NAMES_SHA256},
                    "evidence": {**evidence, "sources": evidence["sources"][:1], "selections": evidence["selections"][:1]}}
        _metadata_error(uci.retained_materials_match(body))
        return
    original = resolution["source"]
    scope = None if private is not None else {"document_id": None, "source_sha256": original["source_sha256"]}
    _metadata_error(body["source"]["sha256"] == original["native_packet_sha256"] and body["knowledge_scope"] == scope)
    evidence = body["evidence"]
    count = 2 if private is not None else 1
    _metadata_error(type(evidence) is dict and type(evidence.get("sources")) is list and len(evidence["sources"]) == count
                    and type(evidence.get("selections")) is list and len(evidence["selections"]) == count)
    source, selection = evidence["sources"][0], evidence["selections"][0]
    _metadata_error(source.get("id") == selection.get("source_id") == resolution["entry_id"]
                    and source.get("url") == original["archive_url"] and selection.get("locator") == original["locator"])
    value = source.get("bytes_base64")
    _metadata_error(type(value) is str and 0 < len(value) <= 80_000)
    try:
        raw = b64decode(value, validate=True)
    except (Base64Error, ValueError):
        _metadata_error(False)
    _metadata_error(raw == (original["quote"] + "\n").encode("utf-8") and sha256(raw).hexdigest() == original["source_sha256"])
    if private is not None:
        _check_private(evidence, metadata, public_count=1)


def _check_private(evidence, metadata, *, public_count):
    private = metadata["private_source"]
    _metadata_error(type(evidence) is dict and type(evidence.get("sources")) is list
                    and type(evidence.get("selections")) is list and len(evidence["sources"]) == len(evidence["selections"]) == public_count + 1)
    source = evidence["sources"][public_count]
    selection = evidence["selections"][public_count]
    try:
        attachment = private_oks.parse_attachment({"file_name": source["file_name"], "bytes_base64": source["bytes_base64"],
                                                   "locator": selection["locator"]}, native_lines="automatic_selection" in private)
    except (KeyError, TypeError, ResearchError):
        _metadata_error(False)
    wire = attachment.wire()
    if "automatic_selection" in private:
        wire.pop("locator")
    _metadata_error(attachment.evidence() == (source, selection)
                    and all(private.get(key) == value for key, value in attachment.summary().items()))
    if private.get("schema_version") != private_oks.collections.SCHEMA:
        _metadata_error(_request({**metadata["request"], "project_private": wire}) == metadata["request_sha256"])


def _entry_authorized(entry, grant):
    if isinstance(entry, jobshop.Entry):
        return jobshop.adapter.TOOL_ID in grant["allowed_methods"] and grant["max_actions"] >= 2
    if isinstance(entry, fairlearn.Entry):
        return fairlearn.hmda.TOOL_ID in grant["allowed_methods"] and grant["max_actions"] >= 2
    if isinstance(entry, uci.Entry):
        return uci.authorize(grant)
    is_matbench = isinstance(entry, MatbenchEntry)
    method = matbench.TOOL_ID if is_matbench else tabular.TOOL_ID
    return method in grant["allowed_methods"] and (not is_matbench or grant["max_actions"] >= 2)


def _check_grant(native, grant, attachment):
    native.validate_grant(grant)
    allowed = grant["allowed_methods"]
    require(grant["max_evidence_reads"] > 0 and registry.SOURCE in allowed
            and bool({tabular.TOOL_ID, matbench.TOOL_ID, fairlearn.hmda.TOOL_ID, jobshop.adapter.TOOL_ID}.intersection(allowed)), "METHOD_NOT_AUTHORIZED",
            "A library study requires an authorized primary method and source read.")
    require(attachment is None or grant["max_actions"] >= 2, "METHOD_NOT_AUTHORIZED",
            "A private attachment requires the source read after the analysis.")


def start(manager, body, *, catalog, topic_revision=None, startup_catalog=None):
    """Serialize lookup, native startup acceptance, and original-ID recovery."""
    from . import workbench_research_start as native

    try:
        digest = _request(body)
        public_request = {key: value for key, value in body.items() if key != "project_private"}
        attachment = None
        if "project_private" in body:
            value = body["project_private"]
            if uci_topic_library.FIELD in body:
                require(type(value) is dict and set(value) == {"file_name", "bytes_base64"} and not pdf_capture.is_upload(value),
                        "INVALID_PROJECT_PRIVATE", "Use one UTF-8 text or Markdown original for automatic passage search.")
            attachment = (private_oks.collections.parse(value) if type(value) is dict and "documents" in value
                          else private_oks.parse_attachment(value))
    except ResearchError as error:
        raise native.PreflightRejected(error.code, str(error)) from error
    request_id = body["request_id"]
    retained = topic.RETAIN in body
    if startup_catalog is not None:
        require(retained, "INVALID_REQUEST", "Startup lookup is only available for an original retained public topic.")
    grant = body["authorization"]
    with manager._writer():
        with manager._connect(readonly=True) as con:
            if native.batch_owner(con, request_id) is not None:
                raise native.PreflightRejected("IDEMPOTENCY_CONFLICT", "This identifier is reserved for a saved study batch.")
            row = con.execute("SELECT command FROM requests WHERE id=?", (request_id,)).fetchone()
            require(retained or topic.read(con, request_id) is None, "IDEMPOTENCY_CONFLICT", "Use the saved public topic and original request ID.")
        if row is not None:
            if startup_catalog is not None:
                return {"status": "idle"}
            require(row["command"] == native.COMMAND, "IDEMPOTENCY_CONFLICT", "The original ID belongs to another local command.")
            record = native.read_record(manager, request_id)
            saved = record["intent"].get("library")
            require(saved is not None and saved["request_sha256"] == digest and saved["request"] == public_request,
                    "IDEMPOTENCY_CONFLICT", "Use the original library question, entry, and grant for this ID.")
            if record["status"] == "completed":
                return manager._completed(record)
            return manager._start_research(native.original_body(manager, record), library=saved, writer_held=True)
        try:
            if not retained and catalog is None:
                raise native.PreflightRejected("RESEARCH_LIBRARY_DISABLED", "The host has not enabled a research library catalog.")
            public_intake = public.PublicLibraryIntake(manager.root, request_id=request_id, request_sha256=digest)
            public_intake.check_request_binding()
            uci_directory_intake.check_binding(manager.root, request_id, digest)
            if uci_topic_library.FIELD in body:
                native.validate_grant(grant)
                receipt, native_body = uci_topic_library.resolve(manager, body, digest, catalog)
                if native_body is None:
                    return receipt
                return _start_materials(manager, native_body, public_request, digest, receipt, catalog, attachment)
            if retained:
                _check_grant(native, grant, attachment)
                catalog_sha = topic.catalog_identity(catalog)
                if startup_catalog is not None and startup_catalog != catalog_sha:
                    return {"status": "idle"}
                saved_topic, search, replayed = topic.review(manager, body, digest, catalog_available=catalog is not None, revision=topic_revision,
                                                            catalog_sha256=catalog_sha, startup=startup_catalog is not None)
                if not search:
                    return topic.waiting(saved_topic, replayed=replayed)
            resolution_options = {PUBLIC_INTAKE: public_intake} if PUBLIC_INTAKE in body else {}
            if not retained:
                _check_grant(native, grant, attachment)

            requested = body.get("entry_id")
            if requested is None:
                eligible = {key for key, entry in catalog.entries.items() if _entry_authorized(entry, grant)}
                resolved = catalog.resolve(question=body["question"], allowed_entry_ids=eligible, **resolution_options)
                authorized = resolved.receipt.get("code") != "METHOD_NOT_AUTHORIZED"
            else:
                authorized = _entry_authorized(catalog.entries.get(requested), grant)
            require(authorized or retained, "METHOD_NOT_AUTHORIZED", "The matching entry needs its primary method and sufficient actions.")
            if requested is not None:
                resolved = catalog.resolve(entry_id=requested, question=body["question"], **resolution_options)
        except ResearchError as error:
            raise native.PreflightRejected(error.code, str(error)) from error
        if retained:
            topic.searched(manager, saved_topic, resolved.receipt)
            if resolved.materials is None:
                return topic.waiting(saved_topic, replayed=False)
        if resolved.materials is None:
            return {"schema_version": SCHEMA, "command": COMMAND, "request_id": request_id, "project_id": None,
                    "status": "waiting", "replayed": False, "preflight_rejected": True, "library": resolved.receipt}
        if resolved.receipt["schema_version"] == jobshop.SCHEMA and (attachment is not None or PUBLIC_INTAKE in body):
            raise native.PreflightRejected("JOBSHOP_CATALOG_SCOPE", "The approved Job Shop study uses its locally saved public original.")
        if resolved.receipt["schema_version"] == fairlearn.SCHEMA and attachment is not None:
            raise native.PreflightRejected("PROJECT_PRIVATE_SCOPE", "This catalog study accepts its two fixed public aggregate originals.")
        native_body = resolved.start_body(request_id, grant)
        return _start_materials(manager, native_body, public_request, digest, resolved.receipt, catalog, attachment,
                                matbench_assets=resolved.matbench_assets)


def _start_materials(manager, native_body, public_request, digest, resolution, catalog, attachment, *, matbench_assets=None):
    metadata = {"request": public_request, "request_sha256": digest, "resolution": resolution}
    private_options = {}
    if attachment is not None:
        try:
            require(resolution["entry_id"] != private_oks.SOURCE_ID, "INVALID_PROJECT_PRIVATE", "Conflicting source identity.")
            fields = uci_topic_library.private_passage_fields(resolution)
            scope = {"topic_fields": fields} if fields is not None else {}
            capture = private_oks.capture(catalog, attachment, native_body["question"], **scope)
        except (OSError, ResearchError) as error:
            return {"schema_version": SCHEMA, "command": COMMAND, "request_id": native_body["request_id"], "project_id": None,
                    "status": "waiting", "replayed": False, "preflight_rejected": True, "library": resolution,
                    "private_source": {"scope": "project_private", "status": "waiting",
                                       "code": getattr(error, "code", "PROJECT_PRIVATE_CAPTURE_FAILED")}}
        if capture.receipt.get("status") != "waiting":
            source, selection = (capture.selected or attachment).evidence()
            original = native_body["evidence"] or {"sources": [], "selections": [], "remaining_questions": []}
            native_body = {**native_body, "knowledge_scope": None, "evidence": {**original,
                          "sources": [*original["sources"], source], "selections": [*original["selections"], selection]}}
        metadata["private_source"] = capture.receipt
        private_options["private_assets"] = capture
    return manager._start_research(native_body, library=metadata, **private_options,
                                   writer_held=True, matbench_assets=matbench_assets)
