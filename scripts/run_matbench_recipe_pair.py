"""Run a paired workbench source-check using pinned Matbench scores and Citrine records."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from check_matbench_steels_citrine import CITRINE, CITRINE_SHA, COMPANION_SHA, execute as trace_sources
from run_matbench_steels_official import COMMIT, HASHES, execute as score_published
from workbench_evidence_requests import encode, save, selection, source


CASE = "mb-steels-058"
QUESTION = "For Matbench steels mb-steels-058, what Temperature does the original Citrine Yield strength record support, and what is still unknown?"
GAP = "Find process or testing records that identify the specimen and explain which stage the 1038 °C condition describes."
ARMS = {"fixed": "fixed", "adaptive": "adaptive", "missing": "adaptive"}
METHODS = ["data.tabular-quality-audit", "data.grouped-quality-profile", "research.source-selection"]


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


def prepare(args):
    args.output.mkdir(parents=True)
    score = score_published(args.benchmark, args.folds, args.published, args.output / "official-score")
    with (args.output / "official-score/published-predictions-by-fold.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    trace = trace_sources(args.benchmark, args.companion, args.original, [row["row_id"] for row in rows])
    matched = trace["cases"][CASE]["exact_citrine_matches"]
    locators = {match["json_index"] for match in matched}
    if locators != {248, 257}:
        raise ValueError("The case must have its two pinned Citrine record positions.")
    data = StringIO()
    numeric = ["yield_strength_mpa", "published_prediction_mpa", "absolute_error_mpa", "archive_matches"]
    writer = csv.writer(data, lineterminator="\n")
    writer.writerow(["row_id", "fold", *numeric])
    for row in rows:
        writer.writerow([row["row_id"], row["fold"], *[row[name] for name in numeric[:-1]],
                         len(trace["cases"][row["row_id"]]["exact_citrine_matches"])])
    filename = "matbench-steel-score-and-coverage.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename,
            "dataset_label": "Matbench steels official held-out predictions and retrospective Citrine exact matching",
            "source_url": "https://matbench.materialsproject.org/Leaderboards%20Per-Task/matbench_v0.1_matbench_steels",
            "license_note": "Matbench steels CC BY 4.0. Original published predictions and retrospective archive match counts.",
            "sample_unit": "One Matbench steel in its official test fold.", "group_columns": ["fold"],
            "key_columns": ["row_id"], "numeric_columns": numeric, "target_column": None,
            "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": HASHES["data"], "description": "Pinned Matbench prediction scoring and Citrine archive identity crosscheck."}}
    excerpts, selections, original_positions = [], [], []
    for index, start, end, excerpt in records_with_lines(args.original.read_bytes(), locators):
        name = f"citrine-record-{index}"
        raw = excerpt.encode("utf-8")
        claim = f"Citrine version 3 JSON /{index}, original lines {start}–{end}, is one exact archival match for {CASE}."
        excerpts.append(source(name, name + ".txt", raw, CITRINE,
                               f"Exact record excerpt from archive SHA-256 {CITRINE_SHA}. {claim}"))
        selections.append(selection(name, name, 1, len(excerpt.splitlines()), claim))
        original_positions.append({"json_pointer": f"/{index}", "start_line": start, "end_line": end,
                                   "excerpt_sha256": sha256(raw).hexdigest()})
    # Both arms can use both matching originals under the same grant.
    evidence = {"sources": excerpts, "selections": selections, "remaining_questions": [GAP]}
    create = {"goal": QUESTION, "max_tool_calls": 2, "budget_ref": "local:matbench-paired-source-20261123",
              "input": {"file_name": filename, "csv_base64": encode(data.getvalue().encode("utf-8")),
                        "spec_base64": encode(json.dumps(spec).encode("utf-8"))}}
    save(args.output / "freeze.json", {"create": create, "evidence": evidence, "arms": ARMS, "allowed_methods": METHODS,
         "score": {"upstream_commit": COMMIT, "input_hashes": HASHES, "folds": score["folds"], "rows": score["rows"],
                   "verified_scores": score["verified_scores"], "mean_mae_mpa": score["aggregates"]["mae"]["mean"]},
         "archive_sha256": CITRINE_SHA, "companion_sha256": COMPANION_SHA, "original_positions": original_positions,
         "archive_match_counts": trace["matbench_rows_by_number_of_citrine_matches"],
         "acceptance": {"candidate_count": 2, "property": "Yield strength, YS", "temperature_c": "1038",
                        "temperature_stage": "unresolved", "specimen_identity": "unresolved"}})


class Workbench:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.csrf = self.get("/api/local-workbench")["csrf_token"]

    def get(self, route):
        with urlopen(self.base + route, timeout=60) as response:
            return json.load(response)

    def post(self, command, body):
        request = Request(self.base + "/api/local-workbench/" + command, data=json.dumps(body).encode("utf-8"),
                          headers={"Content-Type": "application/json", "Origin": self.base, "X-AutoResearch-CSRF": self.csrf})
        with urlopen(request, timeout=60) as response:
            return json.load(response)


def recipe_request(design, current, arm):
    body = {"request_id": "matbench-pair-" + arm, "project_id": current["id"],
            "expected_state_version": current["state_version"], "question": QUESTION, "mode": design["arms"][arm],
            "allowed_methods": design["allowed_methods"], "source_receipt_sha256s": [], "max_actions": 2,
            "knowledge_scope": None}
    if arm != "missing":
        body["evidence"] = design["evidence"]
    else:
        body["knowledge_scope"] = {"document_id": None, "source_sha256": design["archive_sha256"]}
    return body


def artifact_path(request_id, step):
    child_id = step["response"]["result"]["child"]["id"]
    return f"/api/local-workbench/recipe-batch/{quote(request_id)}/artifacts/{quote(child_id)}.json"


def run(output, workbench, replay):
    design = json.loads((output / "freeze.json").read_bytes())
    saved = {}
    for arm in design["arms"]:
        request_path = output / (arm + "-request.json")
        result_path = output / (arm + "-response.json")
        if replay:
            body = json.loads(request_path.read_bytes())
            workbench.post("select", {"request_id": "matbench-replay-select-" + arm, "project_id": body["project_id"]})
            expected = json.loads(result_path.read_bytes())
            result = workbench.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
            if result.get("replayed") is not True or result["batch"] != expected["batch"]:
                raise ValueError(f"Original {arm} response or budget changed on replay.")
        else:
            workbench.post("create", {"request_id": "matbench-pair-create-" + arm, **design["create"]})
            body = recipe_request(design, workbench.get("/api/project"), arm)
            save(request_path, body)
            result = workbench.post("recipe-batch", body)
            save(result_path, result)
        if result["request_id"] != body["request_id"] or result["project_id"] != body["project_id"]:
            raise ValueError(f"Request identity differs for {arm}.")
        saved[arm] = result["batch"]
    if (not saved["fixed"]["comparison_sha256"]
            or saved["fixed"]["comparison_sha256"] != saved["adaptive"]["comparison_sha256"]
            or saved["missing"].get("comparison_sha256") == saved["adaptive"]["comparison_sha256"]):
        raise ValueError("The positive pair must share inputs and starting resources. Held-out evidence must differ.")
    expected_methods = {"fixed": METHODS[:2], "adaptive": [METHODS[0], METHODS[2]], "missing": METHODS[:1]}
    for arm, batch in saved.items():
        if [step["method_id"] for step in batch["steps"] if step["status"] == "completed"] != expected_methods[arm]:
            raise ValueError(f"Unexpected course of actual actions for {arm}.")
    if not saved["missing"]["stop"].get("missing_evidence"):
        raise ValueError("The held-out arm must report its missing evidence.")
    action = workbench.get(artifact_path("matbench-pair-adaptive", saved["adaptive"]["steps"][1]))
    selected = action["tool_result"]["result"]["selections"]
    observations = []
    for item in selected:
        record = json.loads(item["extraction"]["text"])
        strength, = [prop for prop in record["properties"] if prop["name"] == design["acceptance"]["property"]]
        temperature, = [value for value in strength["conditions"] if value["name"] == "Temperature"]
        observations.append(temperature["scalars"])
    if observations != [design["acceptance"]["temperature_c"]] * design["acceptance"]["candidate_count"]:
        raise ValueError("The native source action must retrieve both actual original conditions.")
    summary = {"comparison_sha256": saved["fixed"]["comparison_sha256"], "observed_temperature_c": observations,
               "open_question": GAP, "original_positions": design["original_positions"], "same_request_replay": replay,
               "arms": {arm: {"methods": expected_methods[arm], "usage": batch["usage"], "stop": batch["stop"]}
                        for arm, batch in saved.items()}}
    save(output / ("verification-replay.json" if replay else "verification.json"), summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    frozen = commands.add_parser("prepare", help="Recompute official scores and freeze the pair before execution.")
    for name in ("benchmark", "folds", "published", "companion", "original", "output"):
        frozen.add_argument("--" + name, type=Path, required=True)
    for name in ("run", "replay"):
        command = commands.add_parser(name, help="Use the workbench's normal loopback HTTP entry point.")
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args)
    else:
        run(args.output, Workbench(args.port), replay=args.command == "replay")


if __name__ == "__main__":
    main()
