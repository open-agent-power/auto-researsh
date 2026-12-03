"""Calibrate the pinned official Longley OLS example and verify its saved Workbench follow-up."""

import argparse
import csv
from hashlib import sha256
from importlib.metadata import version
from io import StringIO
import json
from math import isclose
import os
from pathlib import Path
import sys

from workbench_evidence_requests import encode, request, save, selection, source


ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/research-designs/statsmodels-longley-conditioning.json"
RECIPE = ROOT / "examples/research-recipes/longley-condition-check.json"
GOAL = "校准 Longley 最小二乘结果，并核对数值条件与年份共变。"
REMAINING = "这 16 条为校准样本。预测外推、时间独立性和各预测变量的因果含义需要另行取证。"


def checked_bytes(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"The frozen Longley source changed: {path.name}.")
    return raw


def certificate(raw, predictors, response):
    text = raw.decode("ascii")
    lines = text.splitlines()
    estimates = [tuple(map(float, lines[i].split()[1:])) for i in range(30, 37)]
    regression = list(map(float, lines[49].split()[1:]))
    residual = list(map(float, lines[50].split()[1:]))
    columns = [response, *predictors]
    rows = [dict(zip(columns, map(float, line.split()), strict=True)) for line in lines[60:76]]
    certified = {"parameters": dict(zip(["const", *predictors], (values[0] for values in estimates), strict=True)),
                 "standard_errors": dict(zip(["const", *predictors], (values[1] for values in estimates), strict=True)),
                 "residual_standard_deviation": float(lines[39].split()[-1]),
                 "r_squared": float(lines[41].split()[-1]), "df_model": int(regression[0]),
                 "df_residual": int(residual[0]), "ess": regression[1], "model_mse": regression[2],
                 "f_statistic": regression[3], "ssr": residual[1], "residual_mse": residual[2]}
    return rows, certified


def verify_fit(expected, observed, design):
    tolerance = {"rel_tol": design["relative_tolerance"], "abs_tol": design["absolute_tolerance"]}
    for key in ("parameters", "standard_errors"):
        if observed[key].keys() != expected[key].keys() or any(
            not isclose(observed[key][name], value, **tolerance) for name, value in expected[key].items()
        ):
            raise ValueError(f"The official Longley fit missed NIST's certified {key}.")
    for name, value in expected.items():
        if name in ("parameters", "standard_errors"):
            continue
        if not isclose(observed[name], value, **tolerance):
            raise ValueError(f"The official Longley fit missed NIST's certified {name}.")


def fit(bundle, output, design):
    os.environ.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    import numpy as np
    import statsmodels.api as sm
    import statsmodels.datasets.longley.data as loader
    import statsmodels.regression.linear_model as linear_model

    dependencies = {name: version(name) for name in design["dependencies"]}
    if dependencies != design["dependencies"]:
        raise ValueError("Install the frozen Longley evaluation dependencies before fitting.")
    upstream, nist, branch = (design[name] for name in ("upstream", "certification", "followup"))
    checked_bytes(bundle / "ols.py", upstream["example_sha256"])
    checked_bytes(Path(loader.__file__), upstream["loader_sha256"])
    checked_bytes(Path(linear_model.__file__), upstream["model_sha256"])
    raw = checked_bytes(Path(loader.__file__).with_name("longley.csv"), upstream["data_sha256"])
    certified = checked_bytes(bundle / "Longley-official.dat", nist["sha256"])
    rows, expected = certificate(certified, nist["predictors"], nist["response"])

    dataset = sm.datasets.longley.load_pandas()
    x, y = dataset.exog, dataset.endog
    if (list(x.columns) != nist["predictors"] or y.name != nist["response"] or len(y) != nist["rows"]
            or not np.array_equal(x.to_numpy(), [[row[name] for name in x] for row in rows])
            or not np.array_equal(y.to_numpy(), [row[y.name] for row in rows])):
        raise ValueError("The official loader and NIST rows do not match in source order.")

    # Use the published Longley example's OLS and original condition-number calculation.
    design_matrix = sm.add_constant(x)
    fitted = sm.OLS(y, design_matrix).fit()
    unit_columns = design_matrix.to_numpy(copy=True)
    unit_columns[:, 1:] /= np.linalg.norm(unit_columns[:, 1:], axis=0)
    eigenvalues = np.linalg.eigvals(unit_columns.T @ unit_columns)
    unit_condition = float(np.sqrt(eigenvalues.max() / eigenvalues.min()))
    observed = {"parameters": fitted.params.to_dict(), "standard_errors": fitted.bse.to_dict(),
                "residual_standard_deviation": float(np.sqrt(fitted.mse_resid)), "r_squared": fitted.rsquared,
                "df_model": int(fitted.df_model), "df_residual": int(fitted.df_resid), "ess": fitted.ess,
                "model_mse": fitted.mse_model, "f_statistic": fitted.fvalue, "ssr": fitted.ssr,
                "residual_mse": fitted.mse_resid}
    verify_fit(expected, observed, nist)

    followup = None
    if unit_condition > branch["condition_number_trigger"]:
        z = (x - x.mean()) / x.std(ddof=0)
        standardized_x = sm.add_constant(z)
        adjusted = sm.OLS(y, standardized_x).fit()
        prediction_delta = float(np.max(np.abs(fitted.fittedvalues - adjusted.fittedvalues)))
        if prediction_delta > branch["maximum_paired_prediction_delta"]:
            raise ValueError("The standardized fit moved a paired prediction beyond the frozen tolerance.")
        followup = {"standardized_condition_number": float(adjusted.condition_number),
                    "maximum_absolute_prediction_difference": prediction_delta,
                    "prediction_rows": [{"year": int(year), "observed": actual, "original": original, "standardized": scaled}
                                        for year, actual, original, scaled in zip(x["YEAR"], y, fitted.fittedvalues,
                                                                               adjusted.fittedvalues, strict=True)]}
    output.mkdir(parents=True)
    (output / "longley.csv").write_bytes(raw)
    return save(output / "fit-receipt.json", {
        "design_sha256": sha256(DESIGN.read_bytes()).hexdigest(), "upstream": upstream, "versions": dependencies,
        "certified_source_sha256": nist["sha256"], "rows": len(y), "certified": expected, "official": observed,
        "raw_condition_number": float(fitted.condition_number), "official_unit_column_condition_number": unit_condition,
        "standardized_followup": followup, "cpu_fits": 1 + int(followup is not None), "model_api_calls": 0,
    })


def register(bundle, run, root, design):
    import numpy as np

    sys.path.insert(0, str(ROOT / "src"))
    from autoresearch.local_workbench import LocalWorkbench
    from autoresearch.project_controller import ProjectController

    nist, branch = design["certification"], design["followup"]
    raw = checked_bytes(run / "longley.csv", design["upstream"]["data_sha256"])
    certified = checked_bytes(bundle / "Longley-official.dat", nist["sha256"])
    _, expected = certificate(certified, nist["predictors"], nist["response"])
    receipt_raw = (run / "fit-receipt.json").read_bytes()
    receipt = json.loads(receipt_raw)
    if (receipt["design_sha256"] != sha256(DESIGN.read_bytes()).hexdigest() or receipt["upstream"] != design["upstream"]
            or receipt["certified_source_sha256"] != nist["sha256"] or receipt["rows"] != nist["rows"]):
        raise ValueError("The saved fit receipt belongs to a different source or protocol.")
    verify_fit(expected, receipt["official"], nist)
    followup = receipt["standardized_followup"]
    if (receipt["official_unit_column_condition_number"] <= branch["condition_number_trigger"] or followup is None
            or followup["maximum_absolute_prediction_difference"] > branch["maximum_paired_prediction_delta"]):
        raise ValueError("The saved fit does not support this scoped conditioning follow-up.")

    target = branch["diagnostic_target"]
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "longley.csv", "dataset_label": "Longley 1947–1962",
            "source_url": nist["url"], "license_note": nist["data_license"], "sample_unit": "One published annual record.",
            "key_columns": ["Obs"], "numeric_columns": nist["predictors"], "group_columns": [],
            "target_column": target, "target_unit": "calendar year", "missing_tokens": [""], "delimiter": ",",
            "provenance": {"origin_sha256": design["upstream"]["data_sha256"],
                           "description": "Original Statsmodels CSV; YEAR is a diagnostic association target, not the OLS response."}}
    manager = LocalWorkbench(root)
    intake = manager.create({"request_id": "longley-intake", "goal": GOAL, "max_tool_calls": design["budget"]["native_tool_calls"],
                             "budget_ref": "local:longley-conditioning", "input": {"file_name": "longley.csv",
                             "csv_base64": encode(raw), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    if project.status()["id"] != intake["project_id"]:
        raise ValueError("The original Longley project is not active in this Workbench.")
    plan = request(root, project, "longley-plan", plan={"question": GOAL,
                   "basis": "冻结的 Longley 原始 CSV、NIST 校准原件和实际 Statsmodels 回执。",
                   "steps": "完成文件质量核对后，按已观察到的高条件数检查五个原预测变量与年份的相关系数，再读取 NIST 校准原件。",
                   "expected_feedback": REMAINING}, reason="保留同一样本上的数值稳定性证据和外推问题。")
    plan_result = manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "longley-primary")
    primary_result = controller.advance(request_id=primary["request_id"], expected_state_version=primary["expected_state_version"])
    recipe = json.loads(RECIPE.read_bytes())
    correlation = request(root, project, "longley-year-correlation", recipe=recipe)
    correlated = manager.advance_recipe(correlation)
    state = project.status()
    if (primary_result["status"] != "completed" or correlated["status"] != "completed"
            or [entry["command"] for entry in state["actions"]] != ["data.tabular-quality-audit", "data.numeric-association"]):
        raise RuntimeError("Longley did not execute the two scoped native methods.")
    artifact = json.loads((project.root / state["actions"][1]["artifact"]).read_bytes())["tool_result"]["result"]
    entries = list(csv.DictReader(StringIO(raw.decode())))
    correlations = {}
    for entry in artifact["overall"]:
        name = entry["predictor"]
        expected_r = float(np.corrcoef([float(row[name]) for row in entries], [float(row[target]) for row in entries])[0, 1])
        if (entry["n"] != nist["rows"] or entry["excluded"] != 0 or entry["reason"] is not None
                or not isclose(entry["pearson_r"], expected_r, rel_tol=0, abs_tol=branch["native_association_absolute_tolerance"])):
            raise ValueError(f"Native Pearson result differs for {name}.")
        correlations[name] = entry["pearson_r"]
    if correlations.keys() != set(nist["predictors"]) - {target}:
        raise ValueError("The native diagnostic did not cover all requested predictors.")

    sources = [source("nist", "nist-longley.txt", certified, nist["url"], "NIST StRD certified Longley results and inputs."),
               source("fit", "fit-receipt.txt", receipt_raw, "local:longley-conditioning/fit", "Saved direct Statsmodels fit and follow-up.")]
    condition_line = next(i for i, line in enumerate(receipt_raw.decode().splitlines(), 1)
                          if '"official_unit_column_condition_number"' in line)
    selections = [selection("nist-certified", "nist", 31, 42, "原校准系数、误差与 R-Squared。"),
                  selection("fit-conditioning", "fit", condition_line, condition_line, "按原例列长度归一化后的条件数。")]
    upload = request(root, project, "longley-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "Longley OLS calibration"}, sources=sources,
                     selections=selections, remaining_questions=[REMAINING])
    uploaded = manager.register_evidence(upload)
    read = request(root, project, "longley-read", recipe=recipe)
    loaded = manager.advance_recipe(read)
    final = project.status()
    report = request(root, project, "longley-report")
    exported = manager.export(report)
    if (loaded["status"] != "completed" or exported["status"] != "exported" or final != project.status()
            or final["budget"]["local_tool_calls_used"] != 2 or final["budget"]["evidence_reads_used"] != 1
            or final["next_decision"]["remaining_questions"] != [REMAINING]):
        raise RuntimeError("The Longley result did not preserve its native outputs, bounds and pending evidence.")
    document_id = final["evidence_actions"][0]["id"] + ":nist-certified"
    retrieved = project.knowledge(need="R-Squared", limit=1, document_id=document_id, source_sha256=nist["sha256"])
    if (not retrieved["evidence"] or str(expected["r_squared"]) not in retrieved["evidence"][0]["quote"]
            or project.status() != final):
        raise RuntimeError("The NIST value could not be recovered by its saved original evidence identity.")
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "year_correlations": correlations,
            "native_tool_calls": 2, "source_reads": 1, "report": str(manager.binding()[1]),
            "nist_evidence": retrieved["evidence"][0],
            "replayed_requests": sum(reply["replayed"] for reply in (intake, plan_result, primary_result, correlated,
                                                                      uploaded, loaded, exported))}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundle", required=True, type=Path)
    cli.add_argument("--run", required=True, type=Path)
    cli.add_argument("--workbench", type=Path)
    args = cli.parse_args()
    protocol = json.loads(DESIGN.read_bytes())
    result = fit(args.bundle, args.run, protocol) if args.workbench is None else register(args.bundle, args.run, args.workbench, protocol)
    print(json.dumps(result, ensure_ascii=False, indent=2))
