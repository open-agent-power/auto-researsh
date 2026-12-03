"""Recompute one published M4 Hourly submission from a sealed local input."""

import base64
import csv
import hashlib
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
import tempfile
from zipfile import BadZipFile, ZipFile

from . import m4_scoring, source_evidence_adapter
from .contracts import ResearchError, fingerprint
from .research_recipe import parse_json


TOOL_ID = "forecast.m4-hourly-recompute"
ADAPTER_VERSION = "1"
EVALUATION_REF = "m4-hourly-upstream-score-v1"
SCORER_VERSION = "1.1.0"
ARMS = m4_scoring.ARMS
NAIVE = "submission-Naive2.zip"
FORECAST = "Hourly-submission.csv"
LIMITS = {
    "Hourly-train.csv": 3_000_000,
    "Hourly-test.csv": 200_000,
    "M4-info.csv": 4_500_000,
    NAIVE: 4_000_000,
    FORECAST: 600_000,
}
ARCHIVES = {arm: details["forecast_url"].rsplit("/", 1)[-1] for arm, details in ARMS.items()}
SERIES = m4_scoring.UPSTREAM["n_ts"]
HORIZON = m4_scoring.UPSTREAM["horizon"]
FORECAST_HEADER = ["id", *(f"F{step}" for step in range(1, HORIZON + 1))]


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def code_identity():
    return _sha(Path(__file__).read_bytes() + Path(m4_scoring.__file__).read_bytes()
                + source_evidence_adapter.code_identity().encode("ascii"))


def _scope(arm):
    return {"domain": "forecasting", "contract": EVALUATION_REF, "arm": arm,
            "sample_unit": "hourly series", "series": SERIES, "horizon": HORIZON}


def _asset(raw):
    return {"bytes": len(raw), "sha256": _sha(raw), "base64": base64.b64encode(raw).decode("ascii")}


def _digest(value):
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _member(archive, name):
    info = archive.getinfo(name)
    _require(0 < info.file_size <= 40_000_000, "INVALID_SOURCE",
             "An M4 forecast archive member is empty or exceeds the supported size.")
    return info


def _hourly_forecast(raw, name):
    """Select the same Hourly IDs the official benchmark reader uses."""
    with ZipFile(BytesIO(raw)) as archive, archive.open(_member(archive, name)) as member:
        with TextIOWrapper(member, encoding="utf-8-sig", newline="") as stream:
            rows = csv.reader(stream, strict=True)
            _require(next(rows, None) == FORECAST_HEADER, "INVALID_SOURCE", "M4 forecast headers differ.")
            selected = [row for row in rows if row and row[0].startswith("H")]
    expected_ids = {f"H{series}" for series in range(1, SERIES + 1)}
    _require(len(selected) == SERIES and {row[0] for row in selected} == expected_ids
             and all(len(row) == len(FORECAST_HEADER) and all(row[1:]) for row in selected),
             "INVALID_SOURCE", "The forecast must contain all 414 Hourly IDs and 48 horizons.")
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(FORECAST_HEADER)
    writer.writerows(selected)
    return output.getvalue().encode("utf-8")


def capture_source(forecast_archive):
    """Capture host-selected files. The source packet contains bytes, never host paths."""
    path = Path(forecast_archive).absolute()
    arm = next((arm for arm, name in ARCHIVES.items() if name == path.name), None)
    _require(arm is not None and path.parent.name == "benchmarks" and path.parent.parent.name == "m4",
             "INVALID_SOURCE", "Choose submission-118.zip or submission-245.zip under m4/benchmarks.")
    read = source_evidence_adapter._read_file
    datasets = path.parent.parent / "datasets"
    try:
        original = read(path, 12_000_000)
        assets = {name: _asset(read(datasets / name, limit)) for name, limit in LIMITS.items()
                  if name != FORECAST}
        assets[FORECAST] = _asset(_hourly_forecast(original, path.with_suffix(".csv").name))
    except (OSError, KeyError, BadZipFile, ValueError, csv.Error):
        raise ResearchError("INVALID_SOURCE", "The local M4 files could not be captured.") from None
    payload = {"schema_version": "m4-hourly-source-v1", "scope": _scope(arm), "assets": assets,
               "forecast_archive": {"sha256": _sha(original), "bytes": len(original),
                                    "url": ARMS[arm]["forecast_url"]}}
    return {**payload, "snapshot_sha256": fingerprint(payload)}


def _checked_assets(payload):
    _require(set(payload) == {"schema_version", "scope", "assets", "forecast_archive", "snapshot_sha256"}
             and payload["schema_version"] == "m4-hourly-source-v1" and type(payload["scope"]) is dict,
             "INVALID_SOURCE", "A sealed M4 Hourly source is required.")
    arm = payload["scope"].get("arm")
    _require(type(arm) is str and arm in ARMS and payload["scope"] == _scope(arm),
             "INVALID_SOURCE", "Select one of the fixed M4 Hourly submissions.")
    original = payload["forecast_archive"]
    _require(type(original) is dict and set(original) == {"sha256", "bytes", "url"}
             and _digest(original["sha256"]) and type(original["bytes"]) is int
             and 0 < original["bytes"] <= 12_000_000 and original["url"] == ARMS[arm]["forecast_url"],
             "INVALID_SOURCE", "The published forecast archive identity is required.")
    assets = payload["assets"]
    _require(type(assets) is dict and set(assets) == set(LIMITS), "INVALID_SOURCE", "The M4 input files differ.")
    decoded = {}
    for name, limit in LIMITS.items():
        asset = assets[name]
        _require(type(asset) is dict and set(asset) == {"bytes", "sha256", "base64"}
                 and type(asset["bytes"]) is int and 0 < asset["bytes"] <= limit
                 and _digest(asset["sha256"]) and type(asset["base64"]) is str
                 and len(asset["base64"]) == 4 * ((asset["bytes"] + 2) // 3),
                 "INVALID_SOURCE", "An M4 file descriptor is invalid.")
        try:
            raw = base64.b64decode(asset["base64"], validate=True)
        except ValueError:
            raise ResearchError("INVALID_SOURCE", "An M4 file encoding is invalid.") from None
        _require(len(raw) == asset["bytes"] and _sha(raw) == asset["sha256"],
                 "EVIDENCE_CHANGED", "A captured M4 input differs from its recorded identity.")
        decoded[name] = raw
    _require(payload["snapshot_sha256"] == fingerprint(
        {key: value for key, value in payload.items() if key != "snapshot_sha256"}),
        "EVIDENCE_CHANGED", "The M4 source packet identity changed.")
    return decoded


def load_source(raw):
    payload = parse_json(raw, maximum=16_000_000, code="INVALID_SOURCE")
    _checked_assets(payload)
    return payload


def execute(payload, dimension=None):
    _require(dimension is None, "INVALID_REQUEST", "M4 Hourly has no dimension override.")
    try:
        from datasetsforecast import __version__ as scorer_version
    except ImportError:
        raise ResearchError("M4_SCORER_UNAVAILABLE", "Install the optional datasetsforecast 1.1.0 scorer.") from None
    _require(scorer_version == SCORER_VERSION, "M4_SCORER_UNAVAILABLE",
             "M4 scoring requires datasetsforecast 1.1.0.")
    assets = _checked_assets(payload)
    arm = payload["scope"]["arm"]
    with tempfile.TemporaryDirectory(prefix="m4-project-") as temporary:
        root = Path(temporary)
        datasets = root / "m4/datasets"
        benchmarks = root / "m4/benchmarks"
        datasets.mkdir(parents=True)
        benchmarks.mkdir()
        for name, raw in assets.items():
            (benchmarks if name == FORECAST else datasets).joinpath(name).write_bytes(raw)
        with ZipFile(BytesIO(assets[NAIVE])) as archive:
            naive_csv = archive.read(_member(archive, "submission-Naive2.csv"))
        (datasets / "submission-Naive2.csv").write_bytes(naive_csv)
        # The pinned evaluator uses the existing local basename and will not fetch it.
        frame = m4_scoring.score(root, f"./{FORECAST}")
    rows, held = m4_scoring.compare(frame, ARMS[arm]["expected"])
    evidence = {"source_snapshot_sha256": payload["snapshot_sha256"], "scope": payload["scope"],
                "forecast_archive_sha256": payload["forecast_archive"]["sha256"]}
    result = {"schema_version": "m4-hourly-result-v1", "scope": payload["scope"],
              "metrics": rows, "upstream_assertions_held": held, "scorer_version": scorer_version,
              "naive_csv_sha256": _sha(naive_csv)}
    return {"tool_id": TOOL_ID, "adapter_version": ADAPTER_VERSION, "status": "completed",
            "observations": [{"producer": TOOL_ID, "kind": "upstream_score_recompute",
                              "outcome": "match" if held else "mismatch", "values": result,
                              "evidence_refs": [evidence]}],
            "metrics": [{"name": row["metric"], "value": row["recomputed"], "unit": "M4 score"} for row in rows],
            "evidence_refs": [evidence], "result": result, "failure": None, "new_fits": 0,
            "scientific_validation": False}


def next_decision(tool_result):
    held = tool_result["result"]["upstream_assertions_held"]
    need = ("Independent forecast or provenance evidence to extend the published-score check."
            if held else "Inspect the stored input and scorer identities to explain the score difference.")
    return {"project_status": "waiting", "next_action": {"method_id": "research.source-selection",
            "kind": "evidence_task", "required_evidence": [need], "execution_status": "not_executed"},
            "reason": need, "scientific_validation": False}
