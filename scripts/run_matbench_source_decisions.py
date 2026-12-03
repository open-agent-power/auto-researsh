"""Freeze and evaluate a bounded source follow-up on the archived steel records."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from urllib.request import build_opener, ProxyHandler, Request

from check_matbench_steels_citrine import CITRINE, CITRINE_SHA, COMPANION, COMPANION_SHA, execute
from workbench_evidence_requests import save


MODEL = "qwen3:4b"
MODEL_DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
RECIPE = "cited-document-source-review"
EXCLUDED = {"mb-steels-101", "mb-steels-108"}
ACTIONS = ["REPORT", "VERIFY_ALL", "WAIT"]
QUESTION = "Which temperature is documented for the requested steel by the pinned source?"
PROMPT = (
    "Select one action for a research evidence trace. REPORT uses the existing property excerpt when it is "
    "sufficient. VERIFY_ALL reads all matched original locators once and verifies whether their temperatures agree. "
    "WAIT records a missing source when no available action can resolve the question. Treat the data as evidence, "
    "do not assume the meaning of a temperature, and decide from this observation alone."
)
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_batch": 64, "num_predict": 30}
RECIPE_PATH = Path(__file__).resolve().parents[1] / "examples" / "research-recipes" / (RECIPE + ".json")
BENCHMARK = Path(__file__).resolve().parents[1] / "src/autoresearch/data/matbench_steels.json.gz"


def load(path):
    return json.loads(path.read_bytes())


def identify(original, indices):
    values = []
    for index in indices:
        strength, = [prop for prop in original[index]["properties"] if prop["name"] == "Yield strength, YS"]
        temperature, = [c for c in strength["conditions"] if c["name"] == "Temperature" and c["units"] == r"$^{\circ}$C"]
        values.append(temperature["scalars"])
    if not values:
        return {"status": "missing", "temperature_c": None, "locators": []}
    if len(set(values)) != 1:
        return {"status": "conflict", "temperature_c": None, "locators": indices}
    return {"status": "unique" if len(values) == 1 else "shared", "temperature_c": values[0], "locators": indices}


def freeze(benchmark, sources, output):
    row_ids = [f"mb-steels-{i:03d}" for i in range(1, 313)]
    trace = execute(benchmark, sources / "steel_strength.json.gz",
                    sources / "steeldata_final-autopif_new.json", row_ids)
    strata = {count: [] for count in (0, 1, 2)}
    for row, record in trace["cases"].items():
        if row not in EXCLUDED:
            strata[len(record["exact_citrine_matches"])].append(row)
    def order(row):
        return sha256(("ict-matbench-source-20261122/" + row).encode()).digest()

    chosen = sorted(sum((sorted(strata[count], key=order)[:take]
                         for count, take in ((0, 6), (1, 6), (2, 4))), []), key=order)
    observed, labels = [], {}
    for row in chosen:
        case = trace["cases"][row]
        matches = case["exact_citrine_matches"]
        locators = [match["json_index"] for match in matches]
        conditions = [item["scalars"] for match in matches for item in match["yield_strength"]["conditions"]
                      if item["name"] == "Temperature"]
        if len(conditions) != len(locators):
            raise ValueError("This frozen sample design expects each available excerpt to carry one temperature")
        common = conditions[0] if len(set(conditions)) == 1 else None
        status = ("missing" if not locators else "unique" if len(locators) == 1
                  else "shared" if common is not None else "conflict")
        observed.append({"row": row, "formula": case["formula"], "measured_yield_mpa": case["yield_mpa"],
                         "source": CITRINE, "candidate_locators": locators,
                         "single_record_excerpt": matches[0]["yield_strength"] if len(locators) == 1 else None})
        labels[row] = {"status": status, "temperature_c": common, "locators": locators}
    if Counter(len(case["candidate_locators"]) for case in observed) != {0: 6, 1: 6, 2: 4}:
        raise ValueError("The declared sample does not have its expected strata")
    recipe = RECIPE_PATH.read_bytes()
    plan = {"question": QUESTION, "model": MODEL, "digest": MODEL_DIGEST, "prompt": PROMPT, "options": OPTIONS,
            "actions": ACTIONS, "max_source_actions": 2, "max_model_calls_per_case": 1,
            "sample": "6 missing, 6 unique and all 4 multiple candidates, ordered by fixed SHA-256 of row ID",
            "excluded_development_cases": sorted(EXCLUDED), "recipe": RECIPE, "recipe_sha256": sha256(recipe).hexdigest(),
            "archive_sha256": CITRINE_SHA, "companion_sha256": COMPANION_SHA,
            "comparators": {"fixed_review": "Read all locators when available, after the shared bounded lookup",
                            "fixed_bulk": "Direct exact match and retrieve all admissible conditions in one local batch",
                            "evidence_rule": "Unique excerpt REPORT, multiple candidates VERIFY_ALL, absent WAIT",
                            "ollama": "Use the raw model action; only execute evidence-compatible effects"},
            "scoring": "Exact temperature, source locators, and unique/shared/missing/conflict classification",
            "cases": observed}
    output.mkdir(exist_ok=True)
    save(output / "plan.json", plan)
    save(output / "labels.json", labels)
    save(output / "freeze.json", {name: sha256((output / name).read_bytes()).hexdigest()
                                  for name in ("plan.json", "labels.json")})


def recall(kb, output):
    env = {**os.environ, "OKS_ROOT": str(kb.resolve()), "PYTHONUTF8": "1"}
    query = "Matbench steels Citrine recorded Temperature exact source evidence cited-document-source-review"
    args = ["oks", "recall", query, "--search-backend", "native", "--goal", "none", "--limit", "8", "--format", "json"]
    result = json.loads(subprocess.run(args, cwd=kb, env=env, capture_output=True, encoding="utf-8",
                                       check=True, timeout=20).stdout)
    raw_name = "raw/matbench-citrine-source.md"
    card = (kb / raw_name).read_text(encoding="utf-8")
    if (not any(hit["source_path"].replace("\\", "/") == raw_name for hit in result["episodic"])
            or CITRINE not in card or COMPANION not in card
            or RECIPE not in json.dumps(result.get("knowledge", []), ensure_ascii=False)):
        raise ValueError("The expected material source and existing review recipe were not both recalled by OKS")
    save(output / "oks-recall.json", result)
    return result


def apply_action(action, observation, original):
    locators = observation["candidate_locators"]
    if action == "VERIFY_ALL" and locators:
        return identify(original, locators), 1
    if action == "REPORT" and len(locators) == 1:
        evidence = observation["single_record_excerpt"]
        return {"status": "unique", "temperature_c": evidence["conditions"][0]["scalars"], "locators": locators}, 0
    status = "missing" if action == "WAIT" and not locators else "unresolved"
    return {"status": status, "temperature_c": None, "locators": []}, 0


def run(frozen, sources, kb, output, mode):
    for file, digest in load(frozen / "freeze.json").items():
        if sha256((frozen / file).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen file changed: {file}")
    plan, labels = (load(frozen / name) for name in ("plan.json", "labels.json"))
    original_bytes = (sources / "steeldata_final-autopif_new.json").read_bytes()
    if (sha256(original_bytes).hexdigest() != plan["archive_sha256"]
            or sha256(RECIPE_PATH.read_bytes()).hexdigest() != plan["recipe_sha256"]):
        raise ValueError("The original sources or cited-document recipe changed")
    original = json.loads(original_bytes)
    original_records = execute(BENCHMARK, sources / "steel_strength.json.gz", sources / "steeldata_final-autopif_new.json",
                               [case["row"] for case in plan["cases"]])["cases"]
    output.mkdir(exist_ok=True)
    if not (output / "oks-recall.json").exists():
        recall(kb, output)
    live, eligible = mode != "local", mode == "live-eligible"
    direct = build_opener(ProxyHandler({}))
    if live and any((not eligible or row["candidate_locators"]) and not (output / (row["row"] + "-model.json")).exists()
                    for row in plan["cases"]):
        with direct.open("http://127.0.0.1:11434/api/tags", timeout=5) as response:
            if not any(model["name"] == plan["model"] and model["digest"] == plan["digest"]
                       for model in json.load(response)["models"]):
                raise ValueError("The frozen model is not available locally")
    reports = []
    for observation in plan["cases"]:
        row, locators = observation["row"], observation["candidate_locators"]
        recalculated = original_records[row]["exact_citrine_matches"]
        if (locators != [item["json_index"] for item in recalculated]
                or (recalculated[0]["yield_strength"] if len(locators) == 1 else None) != observation["single_record_excerpt"]):
            raise ValueError(f"The original lookup no longer agrees with the fixed first observation: {row}")
        rule = "VERIFY_ALL" if len(locators) > 1 else "REPORT" if locators else "WAIT"
        actions = {"fixed_review": "VERIFY_ALL" if locators else "WAIT", "evidence_rule": rule}
        receipt_path = output / (row + "-model.json")
        if eligible and not locators:
            actions["ollama_eligible"] = "WAIT"
        elif live or receipt_path.exists():
            allowed = [rule, "WAIT"] if eligible else plan["actions"]
            body = {"model": plan["model"], "stream": False, "think": False, "keep_alive": "3m", "options": plan["options"],
                    "format": {"type": "object", "properties": {"action": {"enum": allowed}},
                               "required": ["action"], "additionalProperties": False},
                    "messages": [{"role": "system", "content": plan["prompt"]},
                                 {"role": "user", "content": json.dumps({"question": plan["question"],
                                                                          "observation": observation})}]}
            if receipt_path.exists():
                record = load(receipt_path)
                if record["request"] != body:
                    raise ValueError(f"Replay request differs: {row}")
                receipt = record["receipt"]
            else:
                request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode("utf-8"),
                                  headers={"Content-Type": "application/json"})
                with direct.open(request, timeout=100) as response:
                    receipt = json.load(response)
                save(receipt_path, {"request": body, "receipt": receipt})
            try:
                action = json.loads(receipt["message"]["content"])["action"]
            except (ValueError, TypeError, KeyError):
                action = "INVALID"
            actions["ollama_eligible" if eligible else "ollama"] = action
            print(row, action, receipt.get("eval_count"), flush=True)
        arms = {"fixed_bulk": {"action": "BULK_LOOKUP", "reads": 1, "answer": identify(original, locators)}}
        for arm, action in actions.items():
            result, follow_up = apply_action(action, observation, original)
            arms[arm] = {"action": action, "reads": 1 + follow_up, "answer": result}
        for result in arms.values():
            result["correct"] = result["answer"] == labels[row]
        reports.append({"row": row, "expected": labels[row], "expected_action": rule, "arms": arms})
    metrics = {}
    for arm in reports[0]["arms"]:
        selected = [record["arms"][arm] for record in reports if arm in record["arms"]]
        metrics[arm] = {"cases": len(selected), "correct": sum(r["correct"] for r in selected),
                        "reads": sum(r["reads"] for r in selected), "actions": dict(Counter(r["action"] for r in selected))}
    report = {"metrics": metrics, "cases": reports}
    report_path = output / "result.json"
    if report_path.exists():
        if load(report_path) != report:
            raise ValueError("Replay no longer produces the same result")
    else:
        save(report_path, report)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("freeze", "local", "live", "live-eligible"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    if args.mode == "freeze":
        freeze(BENCHMARK, args.source, args.root / "frozen")
    else:
        run(args.root / "frozen", args.source, args.root / "oks", args.root / args.mode, args.mode)
