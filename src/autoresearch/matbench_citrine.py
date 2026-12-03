"""Exact retrospective Matbench steels identity against the reviewed Citrine source."""

from collections import Counter, defaultdict
from decimal import Decimal
import gzip
from hashlib import sha256
import json


CITRINE = "https://citrination.com/datasets/153092/version/3/file/548651"
COMPANION = "https://ndownloader.figshare.com/files/13354691"
CITRINE_SHA = "32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5"
COMPANION_SHA = "e36501d7057cd833223bb8ed9948668b5ac90fd585d29a749f45af51c1d7f6ad"
CITRINE_BYTES = 2_257_819
COMPANION_BYTES = 14_945
ELEMENTS = "al c co cr mn mo n nb ni si ti v w".split()


def composition_key(values, strength):
    if set(values) != set(ELEMENTS):
        raise ValueError("Expected the same 13 weight-percent fields in both archives")
    return tuple(Decimal(values[element]) for element in ELEMENTS), Decimal(strength)


def require_originals(companion_bytes, original_bytes):
    if (type(companion_bytes) is not bytes or len(companion_bytes) != COMPANION_BYTES
            or type(original_bytes) is not bytes or len(original_bytes) != CITRINE_BYTES
            or (sha256(companion_bytes).hexdigest(), sha256(original_bytes).hexdigest()) != (COMPANION_SHA, CITRINE_SHA)):
        raise ValueError("The companion data or the Citrine version 3 bytes differ from the fixed inputs")


def exact_matches(matbench, companion_bytes, original_bytes, selected):
    """Trace formula and yield via companion, then exact weights and measured yield."""
    require_originals(companion_bytes, original_bytes)
    steel = json.loads(gzip.decompress(companion_bytes), parse_float=Decimal)
    citrine = json.loads(original_bytes)

    companion_by_formula = {}
    for idx, row in zip(steel["index"], steel["data"], strict=True):
        record = dict(zip(steel["columns"], row, strict=True))
        key = record["formula"], record["yield strength"]
        if key in companion_by_formula:
            raise ValueError(f"Ambiguous companion match: {key}")
        weights = {field: record[field] for field in ELEMENTS}
        companion_by_formula[key] = idx, composition_key(weights, record["yield strength"])

    citrine_by_weights = defaultdict(list)
    for idx, record in enumerate(citrine):
        strength, = [entry for entry in record["properties"] if entry["name"] == "Yield strength, YS"]
        if strength["units"] != "MPa":
            raise ValueError(f"Unexpected strength units at Citrine index {idx}")
        weights = {entry["element"].lower(): entry["actualWeightPercent"] for entry in record["composition"]}
        key = composition_key(weights, strength["scalars"])
        citrine_by_weights[key].append({"json_index": idx, "yield_strength": strength})

    matches_by_count, cases = Counter(), {}
    for idx, (formula, yield_mpa) in zip(matbench["index"], matbench["data"], strict=True):
        row_id = f"mb-steels-{idx + 1:03d}"
        companion_index, key = companion_by_formula[formula, Decimal(str(yield_mpa))]
        matches = citrine_by_weights.get(key, [])
        matches_by_count[len(matches)] += 1
        if row_id in selected:
            cases[row_id] = {"formula": formula, "yield_mpa": yield_mpa, "companion_index": companion_index,
                             "exact_citrine_matches": matches}
    if cases.keys() != set(selected):
        raise ValueError("A requested case is absent from Matbench")
    return {"citrine": {"url": CITRINE, "sha256": CITRINE_SHA, "rows": len(citrine)},
            "companion": {"url": COMPANION, "sha256": COMPANION_SHA, "rows": len(steel["data"])},
            "match_fields": ELEMENTS + ["yield strength in MPa"], "use": "Retrospective source trace using measured yield strength",
            "matbench_rows_by_number_of_citrine_matches": dict(matches_by_count), "cases": cases}


def records_with_lines(raw, indices):
    """Select complete, unchanged JSON object text and original archive line numbers."""
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder()
    cursor = text.index("[") + 1
    for index in range(max(indices) + 1):
        while text[cursor].isspace() or text[cursor] == ",":
            cursor += 1
        _, end = decoder.raw_decode(text, cursor)
        if index in indices:
            yield index, text.count("\n", 0, cursor) + 1, text.count("\n", 0, end) + 1, text[cursor:end]
        cursor = end
