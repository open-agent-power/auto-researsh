"""Probe an approved Matbench library entry through the existing native HTTP stages."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
from threading import Thread
from time import monotonic
from urllib.parse import quote
from urllib.request import urlopen

from workbench_evidence_requests import Workbench, encode, save

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import matbench_citrine as citrine, matbench_steels_adapter as matbench
from autoresearch.contracts import ResearchError, canonical, fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.matbench_original_locator import NATIVE_SOURCE_SNAPSHOT_SHA256, MISSING_SPECIMEN, MISSING_STAGE
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_CARD_BYTES, RecipeCard, _hit
from autoresearch.project_workbench import create_project_server
from autoresearch.research_project import require
from autoresearch.research_recipe import parse_json
from autoresearch.source_evidence_adapter import _read_file
from autoresearch.workbench_recipe_batch import PRIMARY_RECIPES, SOURCE_REVIEW


ENTRY_ID = "matbench-steels-published-citrine-v3"
QUESTION = "What does the original Citrine record report for the greatest held-out Matbench steels yield-strength prediction error?"
METHODS = [matbench.TOOL_ID, "research.source-selection"]
RECIPES = (PRIMARY_RECIPES[matbench.TOOL_ID], SOURCE_REVIEW)
GRANT = {"budget_ref": "local:oks-matbench-steels-approved-entry", "max_tool_calls": 1, "max_evidence_reads": 1,
         "max_actions": 2, "allowed_methods": METHODS}
START_ID = "oks-matbench-steels-start"
SUPPLY_ID = "oks-matbench-steels-original"
ROOT_ROUTE = "/api/local-workbench"
CATALOG_VERSION = "local-oks-matbench-probe-catalog-v1"
REFERENCE_TITLE = "# Matbench steels published score and original Citrine record"
MAX_PACKET_BYTES = 5_100_000


def digest(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class MatbenchLibraryEntry:
    native_packet_path: str
    native_packet_sha256: str
    original_path: str
    original_sha256: str
    companion_path: str
    companion_sha256: str
    raw_reference_path: str
    raw_reference_sha256: str
    recipe_cards: tuple[RecipeCard, ...]


@dataclass(frozen=True)
class ApprovedInputs:
    """Immutable parts admitted before score, with no sample or location selector."""

    packet: bytes
    original: bytes
    companion: bytes
    receipt: dict

    def start_body(self, authorization):
        return {"request_id": START_ID, "question": self.receipt["question"], "authorization": authorization,
                "source": {"sha256": digest(self.packet), "packet_base64": encode(self.packet)},
                "evidence": None, "knowledge_scope": {"document_id": None, "source_sha256": digest(self.original)}}


class MatbenchProbeCatalog(LocalOKSSourceCatalog):
    """Host-only catalog adapter for one frozen Matbench source family."""

    @classmethod
    def open(cls, catalog_path, executable):
        catalog = Path(catalog_path).absolute()
        raw = _read_file(catalog, MAX_CARD_BYTES)
        data = parse_json(raw, maximum=MAX_CARD_BYTES, code="INVALID_MATBENCH_CATALOG")
        require(set(data) == {"schema_version", "executable_sha256", "entries"} and data["schema_version"] == CATALOG_VERSION
                and type(data["entries"]) is dict and set(data["entries"]) == {ENTRY_ID},
                "INVALID_MATBENCH_CATALOG", "Use the host-approved Matbench catalog.")
        entry = data["entries"][ENTRY_ID]
        try:
            cards = tuple(RecipeCard(**card) for card in entry["recipe_cards"])
            typed = MatbenchLibraryEntry(**{**entry, "recipe_cards": cards})
        except (KeyError, TypeError, ValueError):
            raise ResearchError("INVALID_MATBENCH_CATALOG", "Malformed Matbench source entry.") from None
        return cls(kb_root=catalog.parent, executable=executable, executable_sha256=data["executable_sha256"],
                   entries={ENTRY_ID: typed})

    def resolve(self, *, entry_id, question):
        entry = self.entries.get(entry_id)
        base = {"schema_version": "matbench-approved-library-resolution-v1", "entry_id": entry_id, "question": question,
                "lookup_count": 0}
        if (entry is None or not _question_scope(question)):
            return {**base, "status": "waiting", "code": "MATBENCH_QUESTION_SCOPE_MISMATCH"}, None, None
        recalled = None
        try:
            base["lookup_count"] = 1
            recalled = self._recall(question)
            packet, original, companion, matched = self._verified(entry, recalled)
        except ResearchError as error:
            return {**base, "status": "waiting", "code": error.code}, None, recalled
        except OSError:
            return {**base, "status": "waiting", "code": "MATBENCH_LIBRARY_ASSET_UNAVAILABLE"}, None, recalled
        resolution = {**base, "status": "ready", **matched}
        receipt = {**resolution, "resolution_sha256": fingerprint(resolution)}
        return receipt, ApprovedInputs(packet, original, companion, receipt), recalled

    def _verified(self, entry, recalled):
        raw = [item for item in recalled["episodic"] if _hit("episodic", item, entry.raw_reference_path)
               and item.get("type") == "raw" and item.get("source_path") == entry.raw_reference_path]
        require(len(raw) == 1, "MATBENCH_LIBRARY_ORIGINAL_REFERENCE_MISSING", "The exact approved Raw reference is unavailable.")
        reference = self._file(entry.raw_reference_path, entry.raw_reference_sha256, MAX_CARD_BYTES, "raw").decode()
        require(reference.splitlines()[0] == REFERENCE_TITLE and type(raw[0].get("snippet")) is str
                and REFERENCE_TITLE.casefold() in raw[0]["snippet"].casefold(),
                "MATBENCH_LIBRARY_REFERENCE_CHANGED", "The recalled Raw reference differs from the approved title.")
        require(tuple(card.recipe_id for card in entry.recipe_cards) == RECIPES,
                "MATBENCH_LIBRARY_RECIPE_UNREVIEWED", "The catalog must identify the two reviewed native recipes.")
        recipes = []
        for card in entry.recipe_cards:
            hits = [item for item in recalled["knowledge"] if _hit("knowledge", item, card.wiki_path)
                    and item.get("type") == "strategy" and item.get("slug") == card.recipe_id]
            require(len(hits) == 1, "MATBENCH_LIBRARY_RECIPE_MISSING", "The reviewed native recipe is unavailable.")
            contents = self._file(card.wiki_path, card.sha256, MAX_CARD_BYTES, "wiki").decode()
            preview = hits[0].get("body_preview")
            require(type(preview) is str and card.recipe_id in preview and preview.strip() in contents,
                    "MATBENCH_LIBRARY_RECIPE_CHANGED", "The recalled recipe card differs from its approved original.")
            recipes.append({"id": card.recipe_id, "uri": hits[0]["uri"], "sha256": card.sha256, "rank": hits[0]["rank"]})
        packet = self._file(entry.native_packet_path, entry.native_packet_sha256, MAX_PACKET_BYTES, "assets")
        checked = matbench.load_source(packet)
        require(checked["snapshot_sha256"] == NATIVE_SOURCE_SNAPSHOT_SHA256, "MATBENCH_LIBRARY_PACKET_CHANGED",
                "The sealed native packet differs from the approved folds and published predictions.")
        original = self._file(entry.original_path, entry.original_sha256, citrine.CITRINE_BYTES, "assets")
        companion = self._file(entry.companion_path, entry.companion_sha256, citrine.COMPANION_BYTES, "assets")
        try:
            citrine.require_originals(companion, original)
        except ValueError:
            raise ResearchError("MATBENCH_LIBRARY_ARCHIVE_CHANGED", "The full original or companion differs from its reviewed bytes.") from None
        return packet, original, companion, {"raw_reference": {"uri": raw[0]["uri"], "sha256": entry.raw_reference_sha256},
            "native_packet": {"sha256": entry.native_packet_sha256, "source_snapshot_sha256": checked["snapshot_sha256"], "bytes": len(packet)},
            "original": {"sha256": citrine.CITRINE_SHA, "url": citrine.CITRINE, "bytes": len(original)},
            "companion": {"sha256": citrine.COMPANION_SHA, "url": citrine.COMPANION, "bytes": len(companion)}, "reviewed_recipes": recipes}


def _question_scope(question):
    return (type(question) is str and 0 < len(question) <= 512 and "\x00" not in question
            and re.search(r"\bmatbench(?:[_ -]steels?)\b", question, re.I) is not None
            and re.search(r"\b(?:maximum|largest|greatest|worst)\b", question, re.I) is not None
            and re.search(r"\berror\b", question, re.I) is not None
            and re.search(r"\bmb-steels-[0-9]+\b", question, re.I) is None)


def prepare(inputs, executable, folder, *, native_catalog=False):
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
    reference = (REFERENCE_TITLE + "\nApproved full Citrine v3 and steel_strength companion for locating the greatest held-out "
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
    entry = MatbenchLibraryEntry(f"assets/{packet_name}", digest(packet), f"assets/{original_name}", citrine.CITRINE_SHA,
                                 f"assets/{companion_name}", citrine.COMPANION_SHA, raw_path, digest(reference.encode()), tuple(cards))
    document = asdict(entry)
    if native_catalog:
        document["kind"] = "matbench-steels"
    save(folder / "catalog.json", {"schema_version": "local-oks-source-catalog-v1" if native_catalog else CATALOG_VERSION,
                                    "entries": {ENTRY_ID: document}, "executable_sha256": digest(_read_file(executable, MAX_CARD_BYTES))})
    return entry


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
    primary = MatbenchProbeCatalog.open(catalog / "catalog.json", executable)
    before = workbench.get(ROOT_ROUTE)
    wrong = primary.resolve(entry_id=ENTRY_ID, question=QUESTION.replace("Matbench steels", "Matbench glass"))
    if wrong[0]["lookup_count"] != 0 or wrong[0]["code"] != "MATBENCH_QUESTION_SCOPE_MISMATCH":
        raise ValueError("Wrong dataset must not start a lookup.")
    controls = {"wrong_dataset": wrong[0]}
    for name, path, code in (("missing-reference", entry.raw_reference_path, "MATBENCH_LIBRARY_ORIGINAL_REFERENCE_MISSING"),
                             ("changed-companion", entry.companion_path, "OKS_ASSET_CHANGED")):
        home = output / name
        shutil.copytree(catalog, home)
        if name == "missing-reference":
            (home / path).unlink()
        else:
            with (home / path).open("r+b") as stream:
                stream.write(b"X")
        receipt, inputs, recall = MatbenchProbeCatalog.open(home / "catalog.json", executable).resolve(entry_id=ENTRY_ID, question=QUESTION)
        if receipt.get("code") != code or inputs is not None or receipt["lookup_count"] != 1 or recall is None:
            raise ValueError(f"Invalid approved materials unexpectedly proceeded: {receipt}.")
        controls[name] = receipt
        save(output / f"{name}-recall.json", recall)
    lookup_start = monotonic()
    proof, assets, rec = primary.resolve(entry_id=ENTRY_ID, question=QUESTION)
    lookup_seconds = monotonic() - lookup_start
    if assets is None or proof["status"] != "ready" or workbench.get(ROOT_ROUTE) != before or before["projects"]:
        raise ValueError("Library-only preflight must verify assets without touching the research manager.")
    save(output / "approved-before-score.json", proof)
    save(output / "actual-oks-recall.json", rec)
    return assets, controls, lookup_seconds


def study(assets, workbench, output):
    start_body = assets.start_body(GRANT)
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
    if started["selection"]["recipe_id"] != assets.receipt["reviewed_recipes"][0]["id"]:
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
            or step["based_on_action_id"] != score_action["id"] or step["decision"]["policy_ref"]["id"] != assets.receipt["reviewed_recipes"][1]["id"]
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
    entry = prepare(inputs, executable, output / "catalog")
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
    save(output / "replay.json", proof)
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="stage", required=True)
    for stage in ("prepare", "prepare-native", "run", "replay"):
        mode = sub.add_parser(stage)
        mode.add_argument("--output", required=True, type=Path)
        if stage != "replay":
            mode.add_argument("--inputs", required=True, type=Path)
            mode.add_argument("--oks", required=True, type=Path)
    args = parser.parse_args()
    if args.stage in {"prepare", "prepare-native"}:
        result = asdict(prepare(args.inputs.absolute(), args.oks.absolute(), args.output, native_catalog=args.stage == "prepare-native"))
    elif args.stage == "run":
        result = run(args.inputs.absolute(), args.oks.absolute(), args.output)
    else:
        result = replay(args.output)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
