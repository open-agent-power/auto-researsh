"""Local adapter for official scoring of pinned, published Matbench steels predictions."""

import base64
from copy import deepcopy
import gzip
import hashlib
from importlib import resources
import json
from pathlib import Path

from . import matbench_steels_scoring as scoring
from .contracts import ResearchError, fingerprint
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


TOOL_ID = "materials.matbench-steels-published-score"
ADAPTER_VERSION = "1"
EVALUATION_REF = "matbench-steels-published-five-fold-v1"
SOURCE_SCHEMA = "matbench-steels-published-source-v1"
SCORER_SETUP_MESSAGE = ("Start the Workbench with the pinned Matbench scoring environment. "
                        "See the Linux setup in docs/project/workbuddy/w04-matbench-steels-20261122.md.")
_FOLD_SHA256 = "8953402bcc7df0470d1de3236af02222bbd1ff0f5383e0b0b3413dfc6eb2a17f"
_UPSTREAM = f"https://github.com/materialsproject/matbench/blob/{scoring.COMMIT}"
ORIGINS = {
    "data": {"sha256": scoring.HASHES["data"], "bytes": 8836,
             "url": "https://hackingmaterials.lbl.gov/matminer/dataset_summary.html#matbench-steels"},
    "folds": {"sha256": scoring.HASHES["folds"], "bytes": 46006187,
              "url": _UPSTREAM + "/matbench/matbench_v0.1_validation.json"},
    "published": {"sha256": scoring.HASHES["published"], "bytes": 3663980,
                  "url": _UPSTREAM + "/benchmarks/matbench_v0.1_automatminer_expressv2020/results.json.gz"},
}
SCOPE = {"domain": "materials", "contract": EVALUATION_REF, "dataset": scoring.NAME,
         "target": "yield strength", "unit": "MPa", "sample_unit": "composition record",
         "held_out_rows": 312, "folds": 5, "upstream_commit": scoring.COMMIT,
         "baseline": "AMMExpress v2020 published predictions"}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def code_identity():
    return _sha(Path(__file__).read_bytes() + Path(scoring.__file__).read_bytes())


def _dataset():
    raw = resources.files("autoresearch").joinpath("data/matbench_steels.json.gz").read_bytes()
    _require(len(raw) == ORIGINS["data"]["bytes"] and _sha(raw) == ORIGINS["data"]["sha256"],
             "EVIDENCE_CHANGED", "The bundled Matbench steels source differs from its pinned original.")
    return raw


def capture_source(directory):
    """Capture original published predictions and the complete pinned steel fold projection."""
    root = Path(directory).absolute()
    try:
        folds_raw = _read_file(root / "folds.json", ORIGINS["folds"]["bytes"])
        published = _read_file(root / "results.json.gz", ORIGINS["published"]["bytes"])
        _require(_sha(folds_raw) == scoring.HASHES["folds"] and _sha(published) == scoring.HASHES["published"],
                 "EVIDENCE_CHANGED", "The Matbench folds or published prediction archive differs from its pinned source.")
        _dataset()
        body = {"schema_version": SOURCE_SCHEMA, "scope": deepcopy(SCOPE), "origins": deepcopy(ORIGINS),
                "steel_folds": json.loads(folds_raw)["splits"][scoring.NAME],
                "published_base64": base64.b64encode(published).decode("ascii")}
        return {**body, "snapshot_sha256": fingerprint(body)}
    except (OSError, ValueError, KeyError, TypeError):
        raise ResearchError("INVALID_SOURCE", "Use a local directory with the pinned folds.json and results.json.gz.") from None


def _checked_archive(packet):
    _require(type(packet) is dict and set(packet) == {"schema_version", "scope", "origins", "steel_folds", "published_base64", "snapshot_sha256"}
             and packet["schema_version"] == SOURCE_SCHEMA and packet["scope"] == SCOPE and packet["origins"] == ORIGINS,
             "INVALID_SOURCE", "The sealed Matbench source must match its published scope and source identities.")
    original = packet["published_base64"]
    _require(type(original) is str and len(original) == 4 * ((ORIGINS["published"]["bytes"] + 2) // 3),
             "INVALID_SOURCE", "The encoded published archive has the wrong size.")
    try:
        raw = base64.b64decode(original, validate=True)
    except (ValueError, TypeError):
        raise ResearchError("INVALID_SOURCE", "Invalid published archive encoding.") from None
    _require(len(raw) == ORIGINS["published"]["bytes"] and _sha(raw) == ORIGINS["published"]["sha256"]
             and fingerprint(packet["steel_folds"]) == _FOLD_SHA256
             and packet["snapshot_sha256"] == fingerprint({key: value for key, value in packet.items() if key != "snapshot_sha256"}),
             "EVIDENCE_CHANGED", "The captured prediction archive or exact steel folds changed.")
    return raw


def load_source(raw):
    packet = parse_json(raw, maximum=5_100_000, code="INVALID_SOURCE")
    _checked_archive(packet)
    _dataset()
    return packet


def require_scorer(steel_folds):
    try:
        scoring.official_backend(steel_folds)
    except (ImportError, AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        raise ResearchError("MATBENCH_SCORER_UNAVAILABLE", SCORER_SETUP_MESSAGE) from None


def execute(packet, dimension=None):
    _require(dimension is None, "INVALID_REQUEST", "Matbench published scores use the official folds without dimension overrides.")
    archive = _checked_archive(packet)
    data = json.loads(gzip.decompress(_dataset()))
    published = json.loads(gzip.decompress(archive))
    try:
        summary, rows = scoring.score(data, packet["steel_folds"], published)
    except ImportError:
        raise ResearchError("MATBENCH_SCORER_UNAVAILABLE", "Install the pinned Matbench source and compatible dependencies before scoring.") from None
    except (OSError, ValueError, RuntimeError) as error:
        raise ResearchError("MATBENCH_SCORE_MISMATCH", str(error)) from None
    evidence = {"source_snapshot_sha256": packet["snapshot_sha256"], "origins": deepcopy(ORIGINS),
                "official_scorer_sha256": scoring.HASHES["scorer"], "steel_folds_sha256": _FOLD_SHA256}
    result = {"schema_version": "matbench-steels-published-result-v1", "scope": deepcopy(SCOPE),
              "summary": summary, "held_out_predictions": rows}
    units = {"mae": "MPa", "rmse": "MPa", "max_error": "MPa", "mape": "ratio"}
    metrics = [{"name": name, "value": values["mean"], "unit": units[name], "rows": summary["rows"],
                "population": "mean of official held-out fold statistics"} for name, values in summary["aggregates"].items()]
    return {"tool_id": TOOL_ID, "adapter_version": ADAPTER_VERSION, "status": "completed",
            "observations": [{"producer": TOOL_ID, "kind": "matbench_published_score",
                              "outcome": "published_scores_verified", "values": summary, "evidence_refs": [evidence]}],
            "metrics": metrics, "evidence_refs": [evidence], "result": result, "failure": None, "new_fits": 0,
            "scientific_validation": False}


def next_decision(tool_result):
    rows = tool_result["result"]["summary"]["worst_rows"]
    largest = rows[0]
    needs = [f"原始样本 {largest['row_id']} 的试验记录、成分和实测屈服强度回链。",
             "核对原档温度字段对应的工艺或试验阶段及其与材料样本的身份。"]
    return {"project_status": "waiting", "next_action": {"method_id": "research.source-selection", "kind": "evidence_task",
            "required_evidence": needs, "execution_status": "not_executed"}, "reason":
            f"官方五折复算找出最大绝对误差 {largest['absolute_error_mpa']:.3f} MPa，出现在 {largest['row_id']}。先核对原始记录。",
            "scientific_validation": False}
