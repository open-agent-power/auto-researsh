"""One opt-in, pinned OR-Tools Job Shop instance and its saved baseline."""

from ast import literal_eval
from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import re

from . import jobshop_adapter as adapter
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require


ENTRY_ID = "ortools-minimal-jobshop"
SCHEMA = "local-oks-ortools-jobshop-resolution-v1"
INPUT_SCHEMA = "jobshop-availability-input-v1"
SCOPE = "ortools_minimal_jobshop_availability"
ARCHIVE = "assets/minimal_jobshop_sat.py"
ARCHIVE_SHA = "8294515355a8dc6929994e4ea08b4fee7b276088917c0f9a6b1b08a409e22f1c"
ARCHIVE_BYTES = 5483
COMMIT = "100f66e6242ab8bf8d32feb8f3bf086db66ae2b5"
URL = f"https://github.com/google/or-tools/blob/{COMMIT}/ortools/sat/samples/minimal_jobshop_sat.py"
DATA_LINES = {"kind": "text_lines", "value": "28-32"}
RAW_PATH = "raw/ortools-minimal-jobshop.md"
HEADING = "# OR-Tools minimal Job Shop official example machine availability"
TOPIC_QUERY = HEADING[2:]
RAW_BYTES = (HEADING + "\n\nCheck whether a delayed machine conflicts with the saved schedule and "
             "compute the new optimal makespan when needed. The official baseline is 11 time units.\n").encode()
RECIPES = ("jobshop-availability", "cited-document-source-review")
SOURCE_ID = "ortools-minimal-jobshop-original"
SELECTION_ID = "ortools-minimal-jobshop-jobs"
# Reviewed start times come from the frozen OR-Tools 9.14.6206 official sample run.
BASELINE = [[2, 5, 7], [0, 2, 7], [0, 4]]
JOBS = [[[0, 3], [1, 2], [2, 2]], [[0, 2], [2, 1], [1, 4]], [[1, 4], [2, 3]]]
_EN = re.compile(
    r"(?:in|for) (?:the )?or[ -]tools minimal job[ -]?shop (?:example|sample)[,:] "
    r"(?:if )?machine (?P<machine>[0-2]) (?:is )?(?:only )?(?:available|ready) "
    r"(?:from|at|starting at) (?:time )?(?P<time>0|[1-9][0-9]?)[,.] "
    r"(?:can (?:the )?(?:saved|original|initial) schedule be (?:kept|reused) and )?"
    r"what is (?:the )?(?:new )?optimal makespan[?.]?", re.I)
_ZH = re.compile(
    r"(?:在|对)?or[ -]?tools(?:官方)?最小(?:作业车间|job[ -]?shop)(?:排程)?(?:样例|示例)[，,:：]"
    r"(?:若|如果)?(?:机器|设备)(?P<machine>[0-2])(?:号)?(?:从|到)(?:时刻)?(?P<time>0|[1-9][0-9]?)"
    r"(?:起|才)?可用[，,。](?:(?:原|已保存的)排程能否沿用[，,？?](?:以及|且)?)?"
    r"(?:新的?)?最优(?:总)?工期(?:是|为)多少[？?。]?", re.I)


@dataclass(frozen=True)
class Entry:
    archive_path: str
    archive_sha256: str
    raw_reference_path: str
    raw_reference_sha256: str
    recipe_cards: tuple


def digest(raw):
    return sha256(raw).hexdigest()


def card_path(recipe):
    return f"wiki/scheduling/strategies/{recipe}.md"


def card_bytes(recipe):
    return (f"---\ntitle: OR-Tools minimal Job Shop machine availability {recipe}\ntype: strategy\narea: scheduling\n"
            'status: provisional\nsource_type: auto\ncreated: "2026-11-24"\n---\n'
            f"Reviewed native recipe {recipe}. Check the saved OR-Tools Job Shop schedule against the machine "
            "availability and only reoptimize if needed. Verify the exact official job routes.\n").encode()


def configured(entry):
    return (entry.archive_path == ARCHIVE and entry.archive_sha256 == ARCHIVE_SHA
            and entry.raw_reference_path == RAW_PATH and entry.raw_reference_sha256 == digest(RAW_BYTES)
            and tuple((card.recipe_id, card.wiki_path, card.sha256) for card in entry.recipe_cards)
            == tuple((recipe, card_path(recipe), digest(card_bytes(recipe))) for recipe in RECIPES))


def scenario(question):
    match = _EN.fullmatch(" ".join(question.split())) or _ZH.fullmatch(re.sub(r"\s+", "", question))
    if not match:
        return None
    return {match["machine"]: int(match["time"])}


def _packet(ready):
    document = {"schema_version": INPUT_SCHEMA, "instance": ENTRY_ID,
                "origin": {"url": URL, "archive_sha256": ARCHIVE_SHA},
                "jobs": JOBS, "initial_starts": BASELINE, "machine_ready": ready}
    tasks, starts, _ = adapter._inputs(document)
    require(adapter._check_schedule(tasks, starts, {}) == 11, "INVALID_SCHEDULE",
            "The archived baseline does not match its public optimum.")
    packet = {"input": document, "scope": adapter._scope(document, tasks)}
    return canonical({**packet, "snapshot_sha256": fingerprint(packet)}).encode()


def load_source(raw):
    packet = adapter.load_source(raw)
    ready = packet["input"]["machine_ready"]
    require(len(ready) == 1 and all(time <= 99 for time in ready.values()) and raw == _packet(ready),
            "UNREVIEWED_SOURCE", "Use this approved Job Shop instance and one explicit machine release time.")
    return packet


def reference(question):
    ready = scenario(question)
    require(ready is not None, "OKS_QUESTION_SCOPE_MISMATCH", "Name the minimal Job Shop example and one machine release time.")
    return {"archive_url": URL, "archive_sha256": ARCHIVE_SHA, "native_packet_sha256": digest(_packet(ready)),
            "uri": "oks://" + RAW_PATH, "locator": DATA_LINES, "machine_available_at": ready,
            "baseline_makespan": 11, "operations": 8, "license": "Apache-2.0"}


def materials(question, original):
    info = reference(question)
    require(len(original) == ARCHIVE_BYTES and digest(original) == ARCHIVE_SHA,
            "OKS_ASSET_CHANGED", "The original OR-Tools example differs from its checked Apache-2.0 archive.")
    lines = original.decode().splitlines()
    routes = literal_eval("\n".join(lines[27:32]).split("=", 1)[1].lstrip())
    require([[list(operation) for operation in job] for job in routes] == JOBS,
            "EVIDENCE_CHANGED", "The approved routes differ from the original example.")
    packet = _packet(info["machine_available_at"])
    return {"source": {"sha256": info["native_packet_sha256"], "packet_base64": b64encode(packet).decode()},
            "knowledge_scope": {"document_id": None, "source_sha256": ARCHIVE_SHA},
            "evidence": {"sources": [{"id": SOURCE_ID, "file_name": "minimal_jobshop_sat.py.txt", "bytes_base64": b64encode(original).decode(),
                                      "url": URL, "media_type": "text/plain", "license_note": "Copyright Google LLC. Apache-2.0."}],
                         "selections": [{"id": SELECTION_ID, "source_id": SOURCE_ID, "locator": DATA_LINES,
                                         "claim": "The official example defines these exact machine and processing-time pairs."}],
                         "remaining_questions": []}}


def retained(body):
    try:
        original = b64decode(body["evidence"]["sources"][0]["bytes_base64"], validate=True)
    except (Base64Error, KeyError, IndexError, TypeError, ValueError):
        raise ResearchError("EVIDENCE_CHANGED", "The retained OR-Tools original is malformed.") from None
    require(all(body.get(key) == value for key, value in materials(body["question"], original).items()),
            "EVIDENCE_CHANGED", "The saved Job Shop scenario or original differs from the catalog.")
    return reference(body["question"])


def check_solver(packet):
    tasks, starts, ready = adapter._inputs(packet["input"])
    if not any(start < ready.get(tasks[operation][0], 0) for operation, start in starts.items()):
        return
    try:
        from ortools.sat.python import cp_model
        installed = version("ortools")
    except (ImportError, PackageNotFoundError):
        installed, cp_model = None, None
    require(installed == adapter.SOLVER_VERSION and cp_model is not None, "JOBSHOP_SOLVER_UNAVAILABLE",
            f"Use the reviewed local OR-Tools {adapter.SOLVER_VERSION} environment for a conflicting schedule.")


def outcome(state, plan, reads):
    score = next((item for item in state["actions"] if item["command"] == adapter.TOOL_ID and item["status"] == "completed"), None)
    if score is None:
        return None
    reference_data = plan["catalog_source"]
    originals = [(read, ref) for read in reads
                 if read["method_instance"]["task_ref"]["based_on_action_id"] == score["id"]
                 for obs in read["observations"] if obs.get("selection_id") == SELECTION_ID
                 for ref in obs["evidence_refs"] if ref["source_id"] == SOURCE_ID
                 and ref["source_sha256"] == ARCHIVE_SHA and ref["locator"] == DATA_LINES]
    if len(originals) != 1:
        return None
    read, cite = originals[0]
    observation = next(item for item in score["observations"] if item["kind"] == "machine_availability")
    result = observation["values"]
    answer = {"machine_available_at": reference_data["machine_available_at"], "baseline_makespan": result["initial_makespan"],
              "makespan": result["makespan"], "solver_calls": result["solver_calls"], "decision": observation["outcome"],
              "conflicts": result["conflicts"], "operations": reference_data["operations"], "schedule_action_id": score["id"],
              "schedule_result_sha256": score["result_sha256"], "original_action_id": read["id"], "citation": cite}
    return {"schema_version": "workbench-study-outcome-v1", "scope": SCOPE, "status": "answered",
            "action_ids": [score["id"], read["id"]], "findings": {"jobshop_availability": answer},
            "limitations": ["结论适用于公开示例的 8 道原工序与本题提供的一台设备可用时刻。工期单位沿用官方示例。"]}
