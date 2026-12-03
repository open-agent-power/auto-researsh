"""Check the pinned Agent Laboratory YAML parser and MATH-500 scorer offline."""

import argparse
import ast
from hashlib import sha1, sha256
import json
from pathlib import Path
from typing import Dict, List

import yaml

from run_agent_laboratory_reference_plan import COMMIT, SOURCE_BLOBS, save


DATASET_REVISION = "6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be"
DATASET_SHA256 = "35dc41080a3680858b27fa7e0533d2d547825316fc5dafe5d316f4ccc5a06132"
CONFIG_PATH = "experiment_configs/MATH_agentlab.yaml"
FUNCTIONS = {"process_results", "is_equiv", "clean_answer", "remove_boxed", "last_boxed_only_string",
             "fix_fracs", "fix_a_slash_b", "remove_right_units", "fix_sqrt", "strip_string"}


def pinned_source(root, name):
    raw = (root / name).read_bytes().replace(b"\r\n", b"\n")
    identity = sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
    if identity != SOURCE_BLOBS[name]:
        raise ValueError(f"The pinned upstream file changed: {name}")
    return raw


def definitions(raw, filename, names, bindings):
    nodes = [node for node in ast.parse(raw, filename=filename).body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    if {node.name for node in nodes} != names:
        raise ValueError(f"The expected upstream definitions differ: {filename}")
    # Only these functions from verified blobs execute. The upstream imports and
    # its workflow and generated-code execution helpers are outside this check.
    exec(compile(ast.Module(body=nodes, type_ignores=[]), filename, "exec"), bindings)
    return bindings


def check(upstream, dataset):
    source = dataset.read_bytes()
    if sha256(source).hexdigest() != DATASET_SHA256:
        raise ValueError("Use the pinned MATH-500 test.jsonl.")
    rows = [json.loads(line) for line in source.splitlines()]
    if not (len(rows) == len({row["unique_id"] for row in rows}) == 500
            and all(row["problem"] and row["solution"] and row["answer"] for row in rows)):
        raise ValueError("The original MATH-500 test cases changed.")

    raw_yaml = yaml.safe_load(pinned_source(upstream, CONFIG_PATH))
    parser = definitions(pinned_source(upstream, "ai_lab_repo.py"), "ai_lab_repo.py", {"parse_yaml"}, {"yaml": yaml})
    parsed = parser["parse_yaml"](upstream / CONFIG_PATH)
    functions = definitions(pinned_source(upstream, "utils.py"), "utils.py", FUNCTIONS, {"Dict": Dict, "List": List})
    score = functions["process_results"]
    positive_hits, negative_hits, normalized_hits = 0, 0, 0
    mismatches, parse_failures = [], []
    for row in rows:
        try:
            reference = functions["remove_boxed"](functions["last_boxed_only_string"](row["solution"]))
        except (TypeError, AssertionError) as error:
            parse_failures.append({"id": row["unique_id"], "error": type(error).__name__})
            continue
        positive_hits += score(row, [reference])["exact_match"]
        negative_hits += score(row, ["__AUTO_RESEARCH_INVALID_ANSWER__"])["exact_match"]
        normalized_hits += score(row, [functions["clean_answer"](row["answer"])])["exact_match"]
        if not score(row, [row["answer"]])["exact_match"]:
            mismatches.append({"id": row["unique_id"], "stored_answer": row["answer"], "normalized_boxed_reference": reference})

    return {
        "agent_laboratory_commit": COMMIT, "verified_blobs": {name: SOURCE_BLOBS[name]
                                                            for name in ("utils.py", "ai_lab_repo.py", CONFIG_PATH)},
        "dataset_revision": DATASET_REVISION, "dataset_sha256": DATASET_SHA256, "dataset_rows": len(rows),
        "original_yaml": {"configured": {key: raw_yaml[key] for key in ("copilot-mode", "load-existing")},
                          "effective": {"copilot_mode": parsed.copilot_mode, "load_previous": parsed.load_previous,
                                        "research_model": parsed.llm_backend, "literature_model": parsed.lit_review_backend,
                                        "mlesolver_max_steps": parsed.mlesolver_max_steps, "papersolver_max_steps": parsed.papersolver_max_steps}},
        "positive_control_matches": positive_hits, "invalid_answer_false_matches": negative_hits,
        "normalized_stored_answers_matches": normalized_hits, "stored_answer_mismatches": mismatches,
        "reference_parse_failures": parse_failures, "new_model_calls": 0,
        "scope": "Offline parser and answer scorer checks. Experiment, model accuracy and full workflow are unmeasured.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("upstream", "dataset", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    save(args.output, check(args.upstream, args.dataset))
