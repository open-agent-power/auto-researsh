"""Exercise an approved GovInfo entry through real local OKS and native research-start."""

import argparse
from base64 import b64decode
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import shutil
from urllib.error import HTTPError
from urllib.parse import quote

from recall_govinfo_education import materialize
from run_oks_recipe_batch import ARCHIVE_SHA, QUESTION, seed
from search_govinfo import read_section, volume_sections
from workbench_evidence_requests import Workbench, save
from autoresearch import tabular_quality_adapter as tabular
from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import GovInfoEntry, LocalOKSSourceCatalog, RecipeCard
from autoresearch.workbench_recipe_batch import PRIMARY_RECIPES, SOURCE_REVIEW


ENTRY = "govinfo-title17-19-01"
REQUEST = "oks-govinfo-approved-entry"
METHODS = [tabular.TOOL_ID, "research.source-selection"]
GRANT = {"budget_ref": "local:oks-approved-govinfo-entry", "max_actions": 2, "max_tool_calls": 1,
         "max_evidence_reads": 1, "allowed_methods": METHODS}
RAW_PATH = "raw/section-19-01.md"
NEIGHBOR_PATH = "raw/section-18-06.md"
ARCHIVE_PATH = "material/title17.xml"
PACKET_PATH = "material/native-packet.json"


def digest(raw):
    return sha256(raw).hexdigest()


def catalog(xml, executable, folder, *, write_manifest=True):
    (folder / "raw").mkdir(parents=True, exist_ok=not write_manifest)
    rows, intake = seed(xml, folder)
    if rows != 757:
        raise ValueError("The approved section inventory differs.")
    archive = xml.read_bytes()
    if digest(archive) != ARCHIVE_SHA:
        raise ValueError("The pinned GovInfo XML changed during catalog preparation.")
    assets = folder / "material"
    assets.mkdir()
    (folder / ARCHIVE_PATH).write_bytes(archive)
    (assets / intake["file_name"]).write_bytes(b64decode(intake["csv_base64"], validate=True))
    (assets / "spec.json").write_bytes(b64decode(intake["spec_base64"], validate=True))
    native = canonical(tabular.capture_source(assets)).encode()
    (folder / PACKET_PATH).write_bytes(native)
    cards = []
    for spec in ((PRIMARY_RECIPES[tabular.TOOL_ID], "Audit the checked GovInfo section inventory."),
                 (SOURCE_REVIEW, "Read the checked GovInfo original heading after the inventory audit.")):
        recipe_id, task = spec
        wiki = f"wiki/legal/strategies/{recipe_id}.md"
        card = f'''---
title: GovInfo CFR Title 17 Reserved XML {recipe_id}
type: strategy
area: legal
status: provisional
source_type: auto
created: "2026-11-23"
---
Reviewed native recipe {recipe_id} for the 2025 GovInfo CFR Title 17 Volume 1 § 19.01 Reserved question. {task}
'''
        materialize(folder / wiki, card)
        cards.append(RecipeCard(recipe_id, wiki, digest(card.encode())))
    entry = GovInfoEntry(2025, 17, 1, "19.01", ARCHIVE_PATH, ARCHIVE_SHA,
                         RAW_PATH, digest((folder / RAW_PATH).read_bytes()), PACKET_PATH, digest(native), tuple(cards))
    if write_manifest:
        save(folder / "catalog.json", {"schema_version": "local-oks-source-catalog-v1",
             "executable_sha256": digest(executable.read_bytes()), "entries": {ENTRY: asdict(entry)}})
    return entry


def resolve_cases(xml, executable, output):
    folder = output / "catalog"
    entry = catalog(xml, executable, folder)
    resolver = LocalOKSSourceCatalog.open(folder / "catalog.json", executable)

    def retain(name, result, expected, *, actual_recall):
        if ((result.receipt["status"], result.receipt.get("code")) != expected
                or bool(result.raw_recall) != actual_recall):
            raise ValueError(f"Unexpected result for {name}: {result.receipt}")
        save(output / (name + ".json"), {"receipt": result.receipt, "raw_recall": result.raw_recall})
        return result

    ready = retain("resolved", resolver.resolve(entry_id=ENTRY, question=QUESTION), ("ready", None), actual_recall=True)
    negatives = {}
    for name, changed in (("wrong-section", QUESTION.replace("19.01", "19.02")),
                          ("wrong-paragraph", QUESTION.replace("19.01", "19.01(a)")),
                          ("wrong-title", QUESTION.replace("Title 17", "Title 47")),
                          ("wrong-edition", QUESTION.replace("2025", "2024"))):
        negatives[name] = retain(name, resolver.resolve(entry_id=ENTRY, question=changed),
                                 ("waiting", "OKS_QUESTION_SCOPE_MISMATCH"), actual_recall=False).receipt
    negatives["unknown-entry"] = retain("unknown-entry", resolver.resolve(entry_id="other-entry", question=QUESTION),
                                         ("waiting", "OKS_ENTRY_UNKNOWN"), actual_recall=False).receipt
    neighbor = read_section("18.06", volume_sections(xml.read_bytes()))
    for name, reason in (("returned-neighbor", "OKS_SOURCE_MISSING"), ("missing-raw", "OKS_SOURCE_MISSING"),
                         ("missing-recipe", "OKS_RECIPE_MISSING"), ("changed-raw", "OKS_ASSET_CHANGED"),
                         ("changed-recipe", "OKS_ASSET_CHANGED")):
        altered = output / name
        shutil.copytree(folder, altered)
        if name in {"returned-neighbor", "missing-raw"}:
            (altered / RAW_PATH).unlink()
        if name == "returned-neighbor":
            materialize(altered / NEIGHBOR_PATH, f"# {neighbor['section']} {neighbor['title']}\n")
        if name == "missing-recipe":
            (altered / entry.recipe_cards[-1].wiki_path).unlink()
        if name == "changed-raw":
            with (altered / RAW_PATH).open("ab") as stream:
                stream.write(b"Changes to previously pinned bytes.\n")
        if name == "changed-recipe":
            with (altered / entry.recipe_cards[-1].wiki_path).open("ab") as stream:
                stream.write(b"Changes to previously pinned recipe bytes.\n")
        bad = LocalOKSSourceCatalog.open(altered / "catalog.json", executable).resolve(entry_id=ENTRY, question=QUESTION)
        if name == "returned-neighbor" and [row.get("source_path") for row in bad.raw_recall["episodic"]] != [NEIGHBOR_PATH]:
            raise ValueError("The live wrong-scope result must be the genuine neighboring heading.")
        if name == "missing-raw" and bad.raw_recall["episodic"] != []:
            raise ValueError("The live missing-Raw control must return an empty episodic channel.")
        negatives[name] = retain(name, bad, ("waiting", reason), actual_recall=True).receipt
    return ready, negatives


def native(workbench, body, resolution=None):
    result = workbench.post("research-start" if resolution is not None else "research-start-library", body)
    resolution = result["library"] if resolution is None else resolution
    batch = result["batch"]
    state = workbench.get("/api/project")
    action, = state["evidence_actions"]
    first_action, = state["actions"]
    artifact = workbench.get(f"/api/project/artifact/{quote(action['id'])}")
    observation, = artifact["tool_result"]["observations"]
    refs, = observation["evidence_refs"]
    expected = resolution["source"]
    if (result["status"] != "completed" or result["selection"]["recipe_id"] != resolution["reviewed_recipes"][0]["recipe_id"]
            or [item["method_id"] for item in batch["steps"] if item["status"] == "completed"] != METHODS
            or [item["decision"]["policy_ref"]["id"] for item in batch["steps"]] != [card["recipe_id"] for card in resolution["reviewed_recipes"]]
            or batch["steps"][1]["based_on_action_id"] != first_action["id"]
            or batch["usage"] != {"local_tool_calls": 1, "evidence_reads": 1}
            or observation["exact_text"] != expected["quote"] + "\n"
            or refs["source_sha256"] != expected["source_sha256"] or refs["locator"] != expected["locator"]
            or not any(item["quote"].strip() == expected["quote"] for item in batch["knowledge"]["evidence"])):
        raise ValueError("The native sequence or exact saved source evidence differs.")
    replay = workbench.post("research-start-resume", {"request_id": body["request_id"]})
    if replay != {**result, "replayed": True} or workbench.get("/api/project") != state:
        raise ValueError("Original start replay changed the project state or charged a new action.")
    return result, artifact, state


def run(xml, executable, output, workbench):
    output.mkdir(parents=True)
    before = workbench.get("/api/local-workbench")
    ready, negatives = resolve_cases(xml, executable, output)
    after = workbench.get("/api/local-workbench")
    if before["projects"] or after["projects"] or after["pending_requests"]:
        raise ValueError("All resolutions are read-only preflight checks on a fresh manager.")
    body = ready.start_body(REQUEST, GRANT)
    save(output / "native-request.json", body)
    result, artifact, state = native(workbench, body, ready.receipt)
    for name, value in (("native-response", result), ("native-source-action", artifact), ("native-project", state)):
        save(output / (name + ".json"), value)
    summary = {"resolution": ready.receipt, "negative_controls": negatives, "request_id": result["request_id"],
               "project_id": result["project_id"], "snapshot_ref": state["snapshot_ref"], "native_usage": result["batch"]["usage"],
               "oks_recall_attempts": ready.receipt["lookup_count"] + sum(row["lookup_count"] for row in negatives.values()),
               "source_action": artifact["action_id"], "model_calls": 0, "paid_calls": 0}
    save(output / "verification.json", summary)
    return summary


def run_library(output, workbench):
    output.mkdir(parents=True)
    view = workbench.get("/api/local-workbench")
    library = view["research_start"]["library_entries"]
    if view["projects"] or not any(item["entry_id"] == ENTRY for item in library):
        raise ValueError("Use a fresh Workbench enabled with the approved GovInfo catalog.")
    save(output / "discovery.json", library)
    body = {"request_id": REQUEST, "entry_id": ENTRY, "question": QUESTION, "authorization": GRANT}
    wait = workbench.post("research-start-library", {**body, "question": QUESTION.replace("19.01", "19.02")})
    if ((wait["status"], wait["project_id"], wait["library"]["code"], wait["library"]["lookup_count"])
            != ("waiting", None, "OKS_QUESTION_SCOPE_MISMATCH", 0)
            or workbench.get("/api/local-workbench")["projects"]):
        raise ValueError("Wrong section must wait before project intake and lookup.")
    future_receipt = f"/api/local-workbench/research-start/{quote(REQUEST)}.json"
    try:
        workbench.get(future_receipt)
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise ValueError("The preflight waiting response unexpectedly accepted an ID.")
    save(output / "preflight-wait.json", wait)
    save(output / "native-request.json", body)
    result, artifact, state = native(workbench, body)
    acknowledged = workbench.get(future_receipt)
    replay = workbench.post("research-start-library", body)
    if (acknowledged["intent"]["library"]["request"] != body or acknowledged["result"] != result
            or "packet_base64" in json.dumps(acknowledged) or "raw_recall" in json.dumps(acknowledged)
            or replay != {**result, "replayed": True} or workbench.get("/api/project") != state):
        raise ValueError("The accepted public request and exact original underlying project must replay.")
    for name, value in (("native-response", result), ("native-record", acknowledged),
                        ("native-source-action", artifact), ("native-project", state)):
        save(output / (name + ".json"), value)
    return {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "native_usage": result["batch"]["usage"],
            "request_id": REQUEST, "library": result["library"], "replayed": replay["replayed"]}


def replay(workbench, output):
    expected, state, artifact = (json.loads((output / f"{name}.json").read_bytes())
                                 for name in ("native-response", "native-project", "native-source-action"))
    request_id = expected["request_id"]
    result = workbench.post("research-start-resume", {"request_id": request_id})
    saved = workbench.get(f"/api/local-workbench/research-start/{quote(request_id)}.json")
    action = workbench.get(f"/api/project/artifact/{quote(artifact['action_id'])}")
    if (result != {**expected, "replayed": True} or saved["result"] != expected
            or action != artifact or workbench.get("/api/project") != state):
        raise ValueError("Restart changed the original native request, project, or source action.")
    proof = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "replayed": True,
             "same_result_action_and_state": True, "oks_recall_attempts": 0, "native_usage": result["batch"]["usage"]}
    original = output / "post-restart.json"
    if original.exists():
        if json.loads(original.read_bytes()) != proof:
            raise ValueError("The original restart proof differs.")
    else:
        save(original, proof)
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("xml", "oks"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--output", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--replay", action="store_true")
    modes.add_argument("--prepare-catalog", action="store_true")
    modes.add_argument("--library", action="store_true", help="Start with only a question, approved entry ID, and grant.")
    args = parser.parse_args()
    if not (args.replay or args.library) and not (args.xml and args.oks):
        parser.error("A new approved catalog requires local --xml and --oks paths.")
    if args.prepare_catalog:
        entry = catalog(args.xml, args.oks, args.output)
        print(json.dumps({"entry_id": ENTRY, "catalog_path": str(args.output / "catalog.json"),
                          "source_sha256": entry.raw_sha256}, indent=2))
        return
    if args.port is None:
        parser.error("A native run or replay requires the configured Workbench --port.")
    workbench = Workbench(args.port)
    if args.replay:
        result = replay(workbench, args.output)
    elif args.library:
        result = run_library(args.output, workbench)
    else:
        result = run(args.xml, args.oks, args.output, workbench)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
