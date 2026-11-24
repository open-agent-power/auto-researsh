"""Provision and verify the production Matbench OKS workflow or replay its staged probe."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from urllib.parse import quote
from urllib.request import urlopen

import run_oks_source_entry as govinfo
from workbench_evidence_requests import Workbench, encode, save

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import matbench_citrine as citrine, matbench_steels_adapter as matbench, tabular_source
from autoresearch.contracts import ResearchError, canonical, fingerprint, identifier
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.matbench_original_locator import MISSING_SPECIMEN, MISSING_STAGE
from autoresearch.oks_source_entry import (LocalOKSSourceCatalog, MATBENCH_RAW_HEADING, MATBENCH_SCHEMA,
                                           MAX_CARD_BYTES, MatbenchEntry, RecipeCard)
from autoresearch.project_workbench import create_project_server
from autoresearch.research_project import require, safe_path
from autoresearch.source_evidence_adapter import _read_file
from autoresearch.workbench_recipe_batch import PRIMARY_RECIPES, SOURCE_REVIEW


ENTRY_ID = "matbench-steels-published-citrine-v3"
QUESTION = "What does the original Citrine record report for the greatest held-out Matbench steels yield-strength prediction error?"
NATIVE_QUESTION = ("What temperature and yield strength values and units are recorded in the original Citrine record "
                   "for the largest held-out Matbench steels yield-strength prediction error?")
METHODS = [matbench.TOOL_ID, "research.source-selection"]
RECIPES = (PRIMARY_RECIPES[matbench.TOOL_ID], SOURCE_REVIEW)
GRANT = {"budget_ref": "local:oks-matbench-steels-approved-entry", "max_tool_calls": 1, "max_evidence_reads": 1,
         "max_actions": 2, "allowed_methods": METHODS}
START_ID = "oks-matbench-steels-start"
NATIVE_START_ID = "oks-matbench-steels-native-start"
SUPPLY_ID = "oks-matbench-steels-original"
ROOT_ROUTE = "/api/local-workbench"

def digest(raw):
    return sha256(raw).hexdigest()


def _write_catalog(inputs, executable, folder, *, govinfo_xml=None):
    assets = folder / "assets"
    assets.mkdir(parents=True)
    raw = folder / "raw"
    raw.mkdir()
    packet = canonical(matbench.capture_source(inputs)).encode()
    original = _read_file(inputs / "steeldata_final-autopif_new.json", citrine.CITRINE_BYTES)
    companion = _read_file(inputs / "steel_strength.json.gz", citrine.COMPANION_BYTES)
    citrine.require_originals(companion, original)
    packet_name, original_name, companion_name = "native-packet.json", "citrine-v3.json", "steel_strength.json.gz"
    for name, blob in ((packet_name, packet), (original_name, original), (companion_name, companion)):
        (assets / name).write_bytes(blob)
    reference = (MATBENCH_RAW_HEADING + "\nApproved full Citrine v3 and steel_strength companion for locating the greatest held-out "
                 "Matbench steels yield-strength prediction error after a committed native score.\n")
    raw_path = "raw/matbench-steels-citrine.md"
    (folder / raw_path).write_bytes(reference.encode())
    cards = []
    for recipe, info in ((RECIPES[0], "Score the official published folds and find the largest error."),
                         (RECIPES[1], "Locate the exact original in the approved archives after native scoring.")):
        wiki = f"wiki/materials/strategies/{recipe}.md"
        text = f'''---
title: Matbench steels Citrine prediction error {recipe}
type: strategy
area: materials
status: provisional
source_type: auto
created: "2026-11-23"
---
Reviewed native recipe {recipe} for the greatest held-out Matbench steels yield-strength prediction error. {info}
'''
        (folder / wiki).parent.mkdir(parents=True, exist_ok=True)
        (folder / wiki).write_bytes(text.encode())
        cards.append(RecipeCard(recipe, wiki, digest(text.encode())))
    entry = MatbenchEntry(f"assets/{packet_name}", digest(packet), f"assets/{original_name}", citrine.CITRINE_SHA,
                          f"assets/{companion_name}", citrine.COMPANION_SHA, raw_path, digest(reference.encode()), tuple(cards))
    entries = {ENTRY_ID: {"kind": "matbench-steels", **asdict(entry)}}
    if govinfo_xml is not None:
        entries[govinfo.ENTRY] = asdict(govinfo.catalog(govinfo_xml, executable, folder, write_manifest=False))
    launcher_sha256 = digest(_read_file(executable, MAX_CARD_BYTES))
    save(folder / "catalog.json", {"schema_version": "local-oks-source-catalog-v1", "executable_sha256": launcher_sha256,
                                    "entries": entries})
    return entry, launcher_sha256


def _require_approved(resolved):
    receipt = resolved.receipt
    if resolved.materials is None:
        raise ResearchError(receipt["code"], "The production OKS resolver did not approve the prepared Matbench entry.")
    cards = receipt["reviewed_recipes"]
    require(receipt["schema_version"] == MATBENCH_SCHEMA and resolved.matbench_assets is not None
            and resolved.materials["evidence"] is None and tuple(card["recipe_id"] for card in cards) == RECIPES
            and len({card["uri"] for card in cards}) == len({card["card_sha256"] for card in cards}) == 2,
            "EVIDENCE_CHANGED", "The prepared entry must resolve two distinct reviewed recipes and no preselected original lines.")


def _check_wrong_scope(catalog, entry_id, question):
    result = catalog.resolve(entry_id=entry_id, question=question)
    require(result.materials is None and result.receipt.get("code") == "OKS_QUESTION_SCOPE_MISMATCH"
            and result.receipt["lookup_count"] == 0, "EVIDENCE_CHANGED", "The prepared entry accepted an unrelated question scope.")
    return result.receipt


def _check_govinfo(catalog):
    wanted = catalog.resolve(entry_id=govinfo.ENTRY, question=govinfo.QUESTION)
    if wanted.materials is None:
        raise ResearchError(wanted.receipt["code"], "The production OKS resolver did not approve the prepared GovInfo entry.")
    source = wanted.receipt["source"]
    cards = wanted.receipt["reviewed_recipes"]
    require(source["archive_sha256"] == govinfo.ARCHIVE_SHA and source["quote"] == "# § 19.01 [Reserved]"
            and tuple(card["recipe_id"] for card in cards) == (PRIMARY_RECIPES[govinfo.METHODS[0]], SOURCE_REVIEW)
            and len({card["uri"] for card in cards}) == len({card["card_sha256"] for card in cards}) == 2,
            "EVIDENCE_CHANGED", "The prepared GovInfo entry must resolve the pinned heading and two distinct reviewed recipes.")
    wrong = _check_wrong_scope(catalog, govinfo.ENTRY, govinfo.QUESTION.replace("19.01", "19.02"))
    return {"govinfo_entry_id": govinfo.ENTRY, "govinfo_resolution": wanted.receipt, "govinfo_wrong_scope": wrong}


def provision(inputs, executable, output, *, govinfo_xml=None):
    """Publish a local production catalog only after the normal OKS verifier accepts it."""
    output = safe_path(output.absolute())
    if output.exists():
        raise FileExistsError(f"Use a fresh catalog directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".matbench-catalog-", dir=output.parent) as staging:
        folder = Path(staging) / "catalog"
        _, launcher_sha256 = _write_catalog(inputs, executable, folder, govinfo_xml=govinfo_xml)
        catalog = LocalOKSSourceCatalog.open(folder / "catalog.json", executable)
        resolved = catalog.resolve(entry_id=ENTRY_ID, question=QUESTION)
        _require_approved(resolved)
        wrong_scope = _check_wrong_scope(catalog, ENTRY_ID, QUESTION.replace("Matbench steels", "Matbench glass"))
        extra = _check_govinfo(catalog) if govinfo_xml is not None else {}
        if output.exists():
            raise FileExistsError(f"The catalog directory appeared during provisioning: {output}")
        folder.rename(safe_path(output))
    return {"catalog_path": str(output / "catalog.json"), "entry_id": ENTRY_ID, "executable_sha256": launcher_sha256,
            "resolution": resolved.receipt, "wrong_scope": wrong_scope, **extra}


@contextmanager
def local_workbench(root):
    server = create_project_server(local_workspace=LocalWorkbench(root), allow_local_actions=True, port=0)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield Workbench(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def checked_artifact(workbench, action):
    artifact = action["artifact"]
    action_id = quote(action["id"])
    with urlopen(f"{workbench.base}/api/project/artifact/{action_id}", timeout=30) as response:
        raw = response.read()
    result = json.loads(raw)
    require(result["sha256"] == action["result_sha256"] and artifact == f"artifacts/{action['id']}.json",
            "EVIDENCE_CHANGED", "The completed native artifact differs from its project action.")
    return raw, result


def resolved_sources(output, executable, entry, workbench):
    catalog = output / "catalog"
    primary = LocalOKSSourceCatalog.open(catalog / "catalog.json", executable)
    before = workbench.get(ROOT_ROUTE)
    wrong = _check_wrong_scope(primary, ENTRY_ID, QUESTION.replace("Matbench steels", "Matbench glass"))
    controls = {"wrong_dataset": wrong}
    for name, path, code in (("missing-reference", entry.raw_reference_path, "OKS_SOURCE_MISSING"),
                             ("changed-companion", entry.companion_path, "OKS_ASSET_CHANGED")):
        home = output / name
        shutil.copytree(catalog, home)
        if name == "missing-reference":
            (home / path).unlink()
        else:
            with (home / path).open("r+b") as stream:
                stream.write(b"X")
        bad = LocalOKSSourceCatalog.open(home / "catalog.json", executable).resolve(entry_id=ENTRY_ID, question=QUESTION)
        if bad.receipt.get("code") != code or bad.materials is not None or bad.receipt["lookup_count"] != 1 or bad.raw_recall is None:
            raise ValueError(f"Invalid approved materials unexpectedly proceeded: {bad.receipt}.")
        controls[name] = bad.receipt
        save(output / f"{name}-recall.json", bad.raw_recall)
    lookup_start = monotonic()
    resolved = primary.resolve(entry_id=ENTRY_ID, question=QUESTION)
    lookup_seconds = monotonic() - lookup_start
    _require_approved(resolved)
    if workbench.get(ROOT_ROUTE) != before or before["projects"]:
        raise ValueError("Library-only preflight must verify assets without touching the research manager.")
    save(output / "approved-before-score.json", resolved.receipt)
    save(output / "actual-oks-recall.json", resolved.raw_recall)
    return resolved, controls, lookup_seconds


def study(resolved, workbench, output):
    assets = resolved.matbench_assets
    start_body = resolved.start_body(START_ID, GRANT)
    save(output / "pre-score-request.json", {key: value for key, value in start_body.items() if key != "source"}
         | {"native_request_sha256": fingerprint(start_body), "packet_sha256": start_body["source"]["sha256"]})
    tick = monotonic()
    started = workbench.post("research-start", start_body)
    score_seconds = monotonic() - tick
    score_state = workbench.get("/api/project")
    if (started["status"] != "waiting" or started["batch"]["stop"]["code"] != "MISSING_EVIDENCE"
            or started["batch"]["usage"] != {"local_tool_calls": 1, "evidence_reads": 0}
            or score_state["id"] != started["project_id"] or score_state["evidence_actions"] or score_state["registered_evidence"]):
        raise ValueError("Only the first native score may run before the automatic locator.")
    score_action, = score_state["actions"]
    score_raw, score_artifact = checked_artifact(workbench, score_action)
    score_result = score_artifact["tool_result"]["result"]
    rows = score_result["held_out_predictions"]
    maximum = max(rows, key=lambda item: item["absolute_error_mpa"])
    if len(rows) != 312 or score_result["summary"]["verified_scores"] != 20:
        raise ValueError("Native scoring must verify all published rows and metrics.")
    if started["selection"]["recipe_id"] != resolved.receipt["reviewed_recipes"][0]["recipe_id"]:
        raise ValueError("Native scoring must execute the reviewed recipe recalled by OKS.")
    for name, item in (("native-start", started), ("project-before-locator", score_state)):
        save(output / f"{name}.json", item)
    (output / "score-artifact.json").write_bytes(score_raw)
    preview_body = {"adaptive_request_id": START_ID, "original_base64": encode(assets.original),
                    "companion_base64": encode(assets.companion)}
    tick = monotonic()
    preview = workbench.post("research-start-supply-preview", preview_body)
    preview_seconds = monotonic() - tick
    if (preview["status"] != "selection_ready" or preview["row"] != maximum or preview["largest_error_row_id"] != maximum["row_id"]
            or preview["selection_basis"] != "maximum_held_out_absolute_error" or preview["score"]["artifact_sha256"] != digest(score_raw)
            or preview["waiting_snapshot_ref"] != score_state["snapshot_ref"] or preview["project_id"] != score_state["id"]
            or workbench.get("/api/project") != score_state):
        raise ValueError("The range must derive from this completed native score, without another study action.")
    save(output / "post-score-locator.json", preview)
    evidence = preview["evidence_template"]
    supply_body = {"request_id": SUPPLY_ID, "adaptive_request_id": START_ID,
                   "evidence": {"sources": [{**evidence["source"], "bytes_base64": encode(assets.original)}],
                                "selections": evidence["selections"], "remaining_questions": evidence["remaining_questions"]}}
    tick = monotonic()
    supplied = workbench.post("research-start-supply", supply_body)
    source_seconds = monotonic() - tick
    final = workbench.get("/api/project")
    source_action, = final["evidence_actions"]
    source_raw, source_artifact = checked_artifact(workbench, source_action)
    selected, = source_artifact["tool_result"]["result"]["selections"]
    record = json.loads(selected["extraction"]["text"].strip().removesuffix(","))
    strength, = (prop for prop in record["properties"] if prop["name"] == "Yield strength, YS")
    candidate, = preview["candidates"]
    step, = supplied["batch"]["steps"]
    if (supplied["status"] != "completed" or supplied["project_id"] != final["id"] or final["id"] != score_state["id"]
            or supplied["batch"]["usage"] != {"local_tool_calls": 0, "evidence_reads": 1}
            or final["actions"] != score_state["actions"] or len(workbench.get(ROOT_ROUTE)["projects"]) != 1
            or final["budget"]["local_tool_calls_used"] != 1 or final["budget"]["evidence_reads_used"] != 1
            or step["based_on_action_id"] != score_action["id"] or step["decision"]["policy_ref"]["id"] != resolved.receipt["reviewed_recipes"][1]["recipe_id"]
            or selected["source"]["sha256"] != citrine.CITRINE_SHA or selected["locator"] != preview["selection"]["locator"]
            or strength != candidate["yield_strength"] or not {MISSING_SPECIMEN, MISSING_STAGE} <= set(supplied["batch"]["remaining_questions"])):
        raise ValueError("The read must spend the original remaining allowance on the exact dynamically located original.")
    record_path = f"{ROOT_ROUTE}/research-start/{quote(START_ID)}.json"
    owning = workbench.get(record_path)
    if owning["supply_request_id"] != SUPPLY_ID or owning["result"] != started:
        raise ValueError("The original start receipt must point to its native source continuation.")
    for name, item in (("native-supply", supplied), ("final-project", final), ("linked-start-record", owning)):
        save(output / f"{name}.json", item)
    (output / "source-artifact.json").write_bytes(source_raw)
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "start_id": START_ID, "supply_id": SUPPLY_ID,
            "native_batches": [started["batch_request_id"], supplied["batch_request_id"]],
            "counts": {"library_lookup": 1, "native_scores": 1, "locator_previews": 1, "native_source_reads": 1,
                       "new_fits": 0, "model_calls": 0, "paid_calls": 0},
            "seconds": {"native_score": score_seconds, "locator_preview": preview_seconds, "native_source_read": source_seconds},
            "score": {"rows": len(rows), "verified_scores": score_result["summary"]["verified_scores"], "largest_error": maximum,
                      "artifact_sha256": digest(score_raw), "action_id": score_action["id"]},
            "original": {"sha256": citrine.CITRINE_SHA, "archive_bytes": len(assets.original), "json_pointer": candidate["json_pointer"],
                         "locator": candidate["locator"], "yield_strength": strength, "artifact_sha256": digest(source_raw),
                         "action_id": source_action["id"], "remaining_questions": supplied["batch"]["remaining_questions"]}}


def run(inputs, executable, output):
    entry, _ = _write_catalog(inputs, executable, output / "catalog")
    with local_workbench(output / "manager") as workbench:
        approved, controls, seconds = resolved_sources(output, executable, entry, workbench)
        report = study(approved, workbench, output)
    result = {**report, "status": "two_native_actions_in_one_original_grant_across_start_and_supply",
              "controls": controls, "approved_source_resolution_sha256": approved.receipt["resolution_sha256"]}
    result["seconds"]["approved_library_lookup_and_verification"] = seconds
    save(output / "verification.json", result)
    return result


def replay(output):
    started, supplied, final, prior = (json.loads((output / (name + ".json")).read_bytes())
                                       for name in ("native-start", "native-supply", "final-project", "verification"))
    with local_workbench(output / "manager") as workbench:
        first = workbench.post("research-start-resume", {"request_id": START_ID})
        second = workbench.post("research-start-supply-resume", {"request_id": SUPPLY_ID})
        source_action, = final["evidence_actions"]
        source_raw, _ = checked_artifact(workbench, source_action)
        if (first != {**started, "replayed": True} or second != {**supplied, "replayed": True}
                or workbench.get("/api/project") != final or digest(source_raw) != prior["original"]["artifact_sha256"]):
            raise ValueError("Restart changed the original grant, native actions, or saved source values.")
    proof = {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "replayed": True,
             "new_library_lookups": 0, "new_native_scores": 0, "new_locator_previews": 0, "new_native_source_reads": 0}
    receipt = output / "replay.json"
    if receipt.exists():
        if json.loads(receipt.read_bytes()) != proof:
            raise ValueError("Original staged replay proof differs from the reopened manager.")
    else:
        save(receipt, proof)
    return proof


def checked_native(workbench, request, response):
    """Verify the source from the original one-batch study through ordinary readbacks."""
    state = workbench.get("/api/project")
    batch = response["batch"]
    if (response["status"] != "completed" or state["id"] != response["project_id"]
            or response["request_id"] != request["request_id"] or state["snapshot_ref"] != batch["snapshot_ref"]
            or [step["method_id"] for step in batch["steps"] if step["status"] == "completed"] != METHODS
            or batch["usage"] != {"local_tool_calls": 1, "evidence_reads": 1}
            or tuple(state["budget"][key] for key in ("local_tool_calls_used", "evidence_reads_used")) != (1, 1)):
        raise ValueError("The active original study must contain one native score and one source action.")
    record = workbench.get(f"{ROOT_ROUTE}/research-start/{quote(request['request_id'], safe='')}.json")
    intent = record["intent"]
    if (record["result"] != response or intent["batch_request_id"] != response["batch_request_id"]
            or intent["library"]["request"] != request or record.get("supply_request_id") is not None):
        raise ValueError("The saved native request, original grant, or batch identity differs.")
    score_action, = state["actions"]
    source_action, = state["evidence_actions"]
    score_raw, score = checked_artifact(workbench, score_action)
    source_raw, source_artifact = checked_artifact(workbench, source_action)
    located = batch["original_resolution"]
    score_result = score["tool_result"]["result"]
    rows = score_result["held_out_predictions"]
    if (len(rows) != 312 or score_result["summary"]["verified_scores"] != 20
            or located["row"] != max(rows, key=lambda row: row["absolute_error_mpa"])
            or located["selection_basis"] != "maximum_held_out_absolute_error"
            or located["score"]["artifact_sha256"] != digest(score_raw)
            or located["score"]["action_id"] != score_action["id"]
            or len(batch["steps"]) != 2 or batch["steps"][1]["based_on_action_id"] != score_action["id"]):
        raise ValueError("The original selection is not bound to the batch's committed maximum-error score.")
    selected, = source_artifact["tool_result"]["result"]["selections"]
    observation, = source_action["observations"]
    evidence, = observation["evidence_refs"]
    locator = selected["locator"]
    if (locator != located["selection"]["locator"] or locator != evidence["locator"]
            or selected["source"]["sha256"] != citrine.CITRINE_SHA or evidence["source_sha256"] != citrine.CITRINE_SHA):
        raise ValueError("The readback did not select the authorized exact full archive and location.")
    receipt_id = quote(evidence["receipt_snapshot_sha256"], safe="")
    source_id = quote(evidence["source_id"], safe="")
    with urlopen(f"{workbench.base}/api/project/evidence-source/{receipt_id}/{source_id}", timeout=30) as stream:
        original = stream.read(citrine.CITRINE_BYTES + 1)
    if len(original) != citrine.CITRINE_BYTES or digest(original) != citrine.CITRINE_SHA:
        raise ValueError("The full original source download differs from the pinned Citrine bytes.")
    extracted = tabular_source.extract_selection(original, locator)["text"]
    if extracted != observation["exact_text"] or extracted != selected["extraction"]["text"] or workbench.get("/api/project") != state:
        raise ValueError("Rereading the original changed the exact extraction, project snapshot, or budget.")
    return {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "budget": state["budget"],
            "batch_id": response["batch_request_id"], "usage": batch["usage"], "row": located["row"],
            "score_artifact_sha256": digest(score_raw), "source_artifact_sha256": digest(source_raw),
            "original_sha256": citrine.CITRINE_SHA, "original_bytes": len(original), "locator": locator,
            "selected_text_sha256": digest(extracted.encode())}


def native(workbench, output, request_id):
    identifier(request_id)
    catalog = workbench.get(ROOT_ROUTE)["research_start"]["library_entries"]
    if not any(entry["entry_id"] == ENTRY_ID for entry in catalog):
        raise ValueError("Configure this Workbench with the approved Matbench OKS catalog.")
    output.mkdir(parents=True)
    request = {"request_id": request_id, "entry_id": ENTRY_ID, "question": NATIVE_QUESTION, "authorization": GRANT}
    save(output / "native-request.json", request)
    response = workbench.post("research-start-library", request)
    if response["replayed"]:
        raise ValueError("This start ID already exists. Use its saved native-replay verification.")
    readback = checked_native(workbench, request, response)
    resumed = workbench.post("research-start-resume", {"request_id": request_id})
    if resumed != {**response, "replayed": True} or workbench.get("/api/project")["snapshot_ref"] != readback["snapshot_ref"]:
        raise ValueError("Same-ID replay differs from the original result or changes its study state.")
    save(output / "native-verification.json", {"request": request, "result": response, "readback": readback})
    return {"request_id": request_id, **readback}


def native_replay(workbench, output):
    if workbench.get(ROOT_ROUTE)["research_start"]["library_entries"]:
        raise ValueError("Reopen the same Workbench without configuring an OKS catalog for the cold verification.")
    saved = json.loads((output / "native-verification.json").read_bytes())
    request, result = saved["request"], saved["result"]
    state = workbench.get("/api/project")
    resumed = workbench.post("research-start-resume", {"request_id": request["request_id"]})
    if resumed != {**result, "replayed": True} or workbench.get("/api/project") != state:
        raise ValueError("Cold replay changed the original result or project ledger.")
    readback = checked_native(workbench, request, result)
    if readback != saved["readback"]:
        raise ValueError("Cold source reread differs from the originally verified action and exact source.")
    proof = {"request_id": request["request_id"], "replayed": True, "new_native_scores": 0,
             "new_native_source_reads": 0, "no_catalog_configured": True, **readback}
    receipt = output / "native-replay.json"
    if receipt.exists():
        if json.loads(receipt.read_bytes()) != proof:
            raise ValueError("The original cold verification record differs.")
    else:
        save(receipt, proof)
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="stage", required=True)
    provision_parser = sub.add_parser("provision", aliases=["prepare", "prepare-native"],
                                      help="Build and verify a host-owned production OKS catalog.")
    provision_parser.add_argument("--with-govinfo-xml", type=Path, help="Also include the pinned GovInfo Title 17 volume 1 XML entry.")
    run_parser = sub.add_parser("run", help="Run the separate start-and-supply verification probe.")
    replay_parser = sub.add_parser("replay", help="Reopen a saved staged verification without another OKS lookup.")
    for mode in (provision_parser, run_parser, replay_parser):
        mode.add_argument("--output", required=True, type=Path)
        if mode is not replay_parser:
            mode.add_argument("--inputs", required=True, type=Path)
            mode.add_argument("--oks", required=True, type=Path)
    native_parser = sub.add_parser("native", help="Verify one original two-action batch on an OKS-enabled Workbench.")
    native_parser.add_argument("--request-id", default=NATIVE_START_ID, help="Use an unused local study request ID.")
    cold_parser = sub.add_parser("native-replay", help="Verify the saved original study on a cold Workbench without OKS.")
    for mode in (native_parser, cold_parser):
        mode.add_argument("--output", required=True, type=Path)
        mode.add_argument("--port", required=True, type=int, help="Loopback Workbench port.")
    args = parser.parse_args()
    if args.stage == "native":
        result = native(Workbench(args.port), args.output, args.request_id)
    elif args.stage == "native-replay":
        result = native_replay(Workbench(args.port), args.output)
    elif args.stage == "replay":
        result = replay(args.output)
    elif args.stage == "run":
        result = run(args.inputs.absolute(), args.oks.absolute(), args.output)
    else:
        result = provision(args.inputs.absolute(), args.oks.absolute(), args.output, govinfo_xml=args.with_govinfo_xml)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
