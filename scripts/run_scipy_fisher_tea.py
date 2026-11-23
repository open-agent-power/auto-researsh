"""Run and retain the pinned Fisher TeaTasting comparison with original evidence."""

import argparse
import csv
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
from math import comb, isclose
from pathlib import Path
import re

from workbench_evidence_requests import encode, request, save, selection, source


ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/research-designs/scipy-fisher-tea.json"
RECIPES = ROOT / "examples/research-recipes"
ID = "scipy-fisher-teatasting"
QUESTION = "Does the exact test agree while the sample and conditional odds ratios differ?"
SCOPE = "The eight documented counts demonstrate the estimator distinction and do not establish an association in this example."


def check_hash(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"The source identity changed: {path.name}")
    return raw


def original_help(path, design):
    raw = check_hash(path, design["source"]["r_help_sha256"])
    text = raw.decode("utf-8")
    if not re.search(r'TeaTasting <-\s*matrix\(c\(3, 1, 1, 3\),\s*nrow = 2,\s*dimnames = list\(Guess = c\("Milk", "Tea"\),'
                     r'\s*Truth = c\("Milk", "Tea"\)\)\)', text) or "p = 0.2429" not in text:
        raise ValueError("The published matrix, orientation or displayed p-value changed.")
    return raw


def exact_reference(table):
    observed = table[0][0]
    row, column = sum(table[0]), table[0][0] + table[1][0]
    total = sum(map(sum, table))
    support = range(max(0, row + column - total), min(row, column) + 1)
    weights = {k: comb(column, k) * comb(total - column, row - k) for k in support}
    denominator = comb(total, row)
    sums = {"greater": sum(n for k, n in weights.items() if k >= observed),
            "less": sum(n for k, n in weights.items() if k <= observed),
            "two-sided": sum(n for n in weights.values() if n <= weights[observed])}
    return weights, {name: Fraction(number, denominator) for name, number in sums.items()}


def evaluate(help_path, r_code, r_output):
    import scipy
    from scipy.stats import _odds_ratio, _stats_py, fisher_exact
    from scipy.stats.contingency import odds_ratio

    design = json.loads(DESIGN.read_bytes())
    pin, acceptance = design["source"], design["acceptance"]
    if scipy.__version__ != pin["scipy_version"]:
        raise ValueError("Run the fixed SciPy release.")
    original_help(help_path, design)
    check_hash(r_code, pin["r_algorithm_sha256"])
    check_hash(Path(_stats_py.__file__), pin["scipy_fisher_sha256"])
    check_hash(Path(_odds_ratio.__file__), pin["scipy_odds_ratio_sha256"])
    table = design["table"]["counts"]
    result_r = json.loads(r_output.read_bytes())
    if result_r["r_version"] != pin["r_release"] or result_r["counts"] != table:
        raise ValueError("The independent R program used a different release or table.")

    weights, independent = exact_reference(table)
    expected = {name: Fraction(*fraction) for name, fraction in acceptance["alternatives"].items()}
    if independent != expected:
        raise RuntimeError("Integer enumeration differs from the predeclared tails.")
    values = {name: fisher_exact(table, alternative=name) for name in expected}
    tolerance = acceptance["exact_absolute_tolerance"]
    if not all(isclose(item.pvalue, float(expected[name]), rel_tol=0, abs_tol=tolerance)
               and isclose(result_r["p_values"][name], item.pvalue, rel_tol=0, abs_tol=tolerance)
               and item.statistic == acceptance["sample_odds_ratio"] for name, item in values.items()):
        raise RuntimeError("The original p-values or sample odds statistic did not reproduce.")
    exact_upper = values["greater"].pvalue
    reversed_lower = fisher_exact([row[::-1] for row in table], alternative="less").pvalue
    if (round(exact_upper, 4) != acceptance["published_r_greater_display"]
            or not isclose(exact_upper, reversed_lower, rel_tol=0, abs_tol=tolerance)):
        raise RuntimeError("The printed p-value or orientation control did not reproduce.")
    sample = odds_ratio(table, kind="sample").statistic
    conditional = odds_ratio(table, kind="conditional").statistic
    tilted = {k: n * conditional**k for k, n in weights.items()}
    mean_count = sum(k * n for k, n in tilted.items()) / sum(tilted.values())
    if (sample != acceptance["sample_odds_ratio"] or sample == conditional
            or not isclose(conditional, result_r["conditional_odds_ratio"], rel_tol=0,
                           abs_tol=acceptance["conditional_estimate_r_absolute_tolerance"])
            or not isclose(mean_count, acceptance["conditional_mean_for_observed_count"], rel_tol=0,
                           abs_tol=acceptance["conditional_mean_tolerance"])):
        raise RuntimeError("The conditional likelihood estimate or independent mean check differs.")
    return {"design_sha256": sha256(DESIGN.read_bytes()).hexdigest(), "scipy_version": scipy.__version__,
            "r_output_sha256": sha256(r_output.read_bytes()).hexdigest(), "counts": table,
            "exact_p_values_agree": True, "r_conditional_odds_ratio": result_r["conditional_odds_ratio"],
            "sample_odds_ratio": float(sample), "conditional_odds_ratio": float(conditional),
            "conditional_mean_count": float(mean_count), "p_values": {key: float(item.pvalue) for key, item in values.items()},
            "reversed_column_less_p": float(reversed_lower), "integer_support_weights": weights,
            "decision": "read_original_estimator_definition", "new_model_calls": 0}


def tabular_input(design):
    table = design["table"]
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("derived_id", "guess", "truth", "correct"))
    for i, row in enumerate(table["counts"]):
        for j, count in enumerate(row):
            for number in range(count):
                writer.writerow((f"cell-{i + 1}-{j + 1}-copy-{number + 1}", table["rows"][i], table["columns"][j], int(i == j)))
    filename = "teatasting-count-expansion.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename, "dataset_label": "R TeaTasting four-cell example",
            "source_url": design["source"]["r_help_url"], "license_note": "Public R help example, synthetic row identities.",
            "sample_unit": "One count unit from the published cell. No original individual order is inferred.",
            "group_columns": ["guess", "truth"], "numeric_columns": ["correct"], "key_columns": ["derived_id"],
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": design["source"]["r_help_sha256"],
                           "description": "Eight count units expanded from the published, fixed 2x2 table."}}
    return {"file_name": filename, "csv_base64": encode(stream.getvalue().encode()),
            "spec_base64": encode(json.dumps(spec).encode())}


def register(root, help_path, evaluation):
    from autoresearch.contracts import ResearchError, fingerprint
    from autoresearch.local_workbench import LocalWorkbench
    from autoresearch.project_controller import ProjectController

    design = json.loads(DESIGN.read_bytes())
    raw_help = original_help(help_path, design)
    raw_eval = evaluation.read_bytes()
    result = json.loads(raw_eval)
    if (result["design_sha256"] != sha256(DESIGN.read_bytes()).hexdigest() or result["counts"] != design["table"]["counts"]
            or result["exact_p_values_agree"] is not True or result["sample_odds_ratio"] == result["conditional_odds_ratio"]
            or result["decision"] != "read_original_estimator_definition"):
        raise ValueError("Use a verified local comparison that triggered the frozen source review.")
    manager = LocalWorkbench(root)
    intake = manager.create({"request_id": ID + "-intake", "budget_ref": "local:" + ID, "goal": QUESTION,
                             "max_tool_calls": 2, "input": tabular_input(design)})
    project, _ = manager.binding()
    if project.status()["id"] != intake["project_id"]:
        raise ValueError("Select the original inference project.")
    plan = request(root, project, ID + "-plan", plan={"question": QUESTION,
                   "basis": f"The exact p-value agrees. The actual sample and conditional odds ratios are {result['sample_odds_ratio']} and {result['conditional_odds_ratio']}.",
                   "steps": "Audit the preserved group counts, then read the exact upstream estimator definition.",
                   "expected_feedback": "Keep the hypotheses and the difference in estimator definitions attached to the recorded result."},
                   reason="The observed odds-ratio difference triggers the predeclared original-source check.")
    replies = [intake, manager.save_plan(plan)]
    primary = request(root, project, ID + "-audit")
    controller = ProjectController(project.root)
    replies.append(controller.advance(request_id=primary["request_id"], expected_state_version=primary["expected_state_version"]))
    grouping = request(root, project, ID + "-grouped", recipe=json.loads((RECIPES / "tabular-group-first.json").read_bytes()))
    replies.append(manager.advance_recipe(grouping))
    state = project.status()
    group_action, = [action for action in state["actions"] if action["command"] == "data.grouped-quality-profile"]
    profile = json.loads((project.root / group_action["artifact"]).read_bytes())["tool_result"]["result"]
    table = design["table"]
    expected = {"group-" + fingerprint([row, col]): table["counts"][i][j] for i, row in enumerate(table["rows"])
                for j, col in enumerate(table["columns"])}
    if (profile["group_columns"] != ["guess", "truth"] or profile["summary"]["complete_group_rows"] != 8
            or {group["group_id"]: group["rows"] for group in profile["groups"]} != expected):
        raise RuntimeError("Workbench grouping differs from the four original cells.")

    numbers_line = next(i for i, text in enumerate(raw_eval.decode("utf-8").splitlines(), 1) if '"sample_odds_ratio":' in text)
    url = design["source"]["r_help_url"]
    sources = [source("r-estimate", "r-fisher-help.txt", raw_help, url, "Published R 4.5.1 help source."),
               source("scipy-fit", "scipy-fisher-results.json", raw_eval,
                      f"https://github.com/scipy/scipy/blob/{design['source']['scipy_commit']}/scipy/stats/_stats_py.py",
                      "Local results of the fixed SciPy release on the published table.")]
    selections = [selection("r-estimate", "r-estimate", 67, 70, "R help explicitly identifies the conditional estimate."),
                  selection("scipy-estimates", "scipy-fit", numbers_line, numbers_line + 1, "The two actual SciPy odds-ratio estimates.")]
    evidence = request(root, project, ID + "-register", task_ref=project.evidence_task()["task_ref"],
                       contributor={"role": "operator_assistant", "label": "Bounded Fisher example"},
                       sources=sources, selections=selections, remaining_questions=[SCOPE])
    replies.append(manager.register_evidence(evidence))
    review = request(root, project, ID + "-read", recipe=json.loads((RECIPES / "tabular-source-first.json").read_bytes()))
    replies.append(manager.advance_recipe(review))
    final = project.status()
    core_read, = final["evidence_actions"]
    match = project.knowledge(need="conditional Maximum Likelihood Estimate sample odds ratio", limit=1,
                              document_id=f"{core_read['id']}:r-estimate", source_sha256=design["source"]["r_help_sha256"])
    if not match["evidence"] or "sample odds ratio" not in match["evidence"][0]["quote"]:
        raise RuntimeError("The exact R help definition was not retained in the project index.")
    try:
        project.knowledge(need="odds ratio", limit=1, document_id=f"{core_read['id']}:r-estimate",
                          source_sha256=sha256(raw_eval).hexdigest())
    except ResearchError as error:
        if error.code != "INVALID_SOURCE_SELECTION":
            raise
    else:
        raise RuntimeError("A mismatched source identity must not resolve the original R selection.")
    replies.append(manager.export(request(root, project, ID + "-report")))
    if len(final["actions"]) != 2 or final["budget"]["evidence_reads_used"] != 1 or project.status() != final:
        raise RuntimeError("The saved scientific scope or workbench budget changed.")
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"],
            "actions": [{"request_id": action["request_id"], "method": action["command"], "artifact": action["artifact"],
                         "sha256": action["result_sha256"]} for action in final["actions"] + final["evidence_actions"]],
            "count_cells_verified": len(expected), "source_quote": match["evidence"][0],
            "replayed_requests": sum(reply["replayed"] for reply in replies), "reported_scope": SCOPE,
            "budget": final["budget"], "report": replies[-1]["manifest"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    phases = parser.add_subparsers(dest="phase", required=True)
    comparison = phases.add_parser("evaluate")
    for name in ("r-help", "r-code", "r-output", "output"):
        comparison.add_argument("--" + name, required=True, type=Path)
    runner = phases.add_parser("register")
    for name in ("r-help", "evaluation", "root", "output"):
        runner.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    if args.phase == "evaluate":
        save(args.output, evaluate(args.r_help, args.r_code, args.r_output))
    else:
        save(args.output, register(args.root, args.r_help, args.evaluation))
