"""Attach the held-out Matbench trace to the native local research workbench."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from run_matbench_source_decisions import CITRINE, CITRINE_SHA, RECIPE_PATH, load
from workbench_evidence_requests import encode, request, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


QUESTION = "钢材屈服强度的原始记录写了什么温度？有多个匹配或无匹配时，研究应如何接续？"
WAIT = "确认缺件样本的源版本与处理过程，并找到 Temperature 的字段说明。在此之前保留缺件与阶段未决。"


def register(run, original, root):
    frozen = load(run / "frozen/plan.json")
    result_path = run / "live/result.json"
    rows = load(result_path)["cases"]
    raw = original.read_bytes()
    if sha256(raw).hexdigest() != CITRINE_SHA or [r["row"] for r in rows] != [r["row"] for r in frozen["cases"]]:
        raise ValueError("Original or frozen material case identity changed")

    cols = ["fixed_bulk", "fixed_review", "evidence_rule", "ollama"]
    numeric = [f"{arm}_{field}" for arm in cols for field in ("correct", "reads")]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["case", "source_status", *numeric])
    for r in rows:
        writer.writerow([r["row"], r["expected"]["status"],
                         *[int(r["arms"][arm][field]) for arm in cols for field in ("correct", "reads")]])

    spec = {"schema_version": "tabular-quality-spec-v1", "file": "matbench-source-decisions.csv",
            "dataset_label": "Matbench frozen Citrine source decisions", "source_url": CITRINE,
            "license_note": "Local source-linkage assessment of public sources.", "sample_unit": "One frozen held-out steel row.",
            "group_columns": ["source_status"], "key_columns": ["case"], "numeric_columns": numeric,
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": sha256(result_path.read_bytes()).hexdigest(),
                           "description": "Actual source follow-up decisions from the fixed, conditional and Ollama arms."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "steel-trace-intake", "goal": QUESTION, "budget_ref": "local:matbench-source-audit",
                    "max_tool_calls": 1, "input": {"file_name": spec["file"], "csv_base64": encode(buf.getvalue().encode()),
                                                   "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    plan = request(root, project, "steel-trace-plan", plan={"question": QUESTION,
                   "basis": "固定 Citrine 原档与 matminer 独立分发副本，执行前保存 16 条新样本及题标。",
                   "steps": "查屈服强度与成分精确匹配，保留原档候选。模型只选下一项，再读原件或保留等待。",
                   "expected_feedback": WAIT}, reason="保留原始温度条件和来源定位，再识别结论是否越过证据。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "steel-trace-audit")
    key = {field: primary[field] for field in ("request_id", "expected_state_version")}
    if controller.advance(**key)["status"] != "completed":
        raise RuntimeError("Workbench could not audit the actual evaluation table")

    archive_lines = raw.decode("utf-8").splitlines()
    row_offsets = [line for line, text in enumerate(archive_lines) if text == "    {"]
    raw_rows = json.loads(raw)
    if len(row_offsets) != len(raw_rows):
        raise ValueError("Original row positions are outside the known raw layout")
    unique = next(row["expected"] for row in rows if row["expected"]["status"] == "unique")
    ambiguous = next(row["expected"] for row in rows if row["expected"]["status"] == "shared")
    highlights = []
    for index in unique["locators"] + ambiguous["locators"]:
        start = row_offsets[index]
        end = row_offsets[index + 1] if index + 1 < len(row_offsets) else len(archive_lines)
        property_line, = [line for line in range(start, end) if '"name": "Yield strength, YS"' in archive_lines[line]]
        value = next(prop for prop in raw_rows[index]["properties"] if prop["name"] == "Yield strength, YS")
        excerpt = "\n".join(archive_lines[property_line - 9:property_line + 1])
        if '"Temperature"' not in excerpt or value["conditions"][0]["scalars"] not in excerpt:
            raise ValueError("Selected original lines omit the named property or the recorded temperature")
        highlights.append(selection(f"steel-source-{index}", "citrine-pif", property_line - 8, property_line + 1,
                                    f"Citrine v3 原档 JSON 下标 {index}，保留屈服强度及 Temperature 条件。"))

    recipe = load(RECIPE_PATH)
    replay = [(manager.save_plan, plan)]

    def add_review(name, sources, selections, remaining):
        register_request = request(root, project, name + "-register", task_ref=project.evidence_task()["task_ref"],
                                   contributor={"role": "operator_assistant", "label": "Matbench source audit"},
                                   sources=sources, selections=selections, remaining_questions=remaining)
        manager.register_evidence(register_request)
        review = request(root, project, name + "-read", recipe=recipe)
        if manager.advance_recipe(review)["status"] != "completed":
            raise RuntimeError(f"The evidence read failed: {name}")
        replay.extend(((manager.register_evidence, register_request), (manager.advance_recipe, review)))

    add_review("steel-raw", [source("citrine-pif", "citrine-v3-original.txt", raw, CITRINE, "Public original bytes.")],
               highlights, ["核对多重匹配究竟可引用共同条件，还是仍需确认唯一试样。"])
    observed = ["样本 | 首次原档匹配数 | 模型原选择 | 实际模型状态 | 规则结果"]
    receipts = {}
    for row, item in zip(rows, frozen["cases"], strict=True):
        model, rule = row["arms"]["ollama"], row["arms"]["evidence_rule"]
        observed.append(f"{row['row']} | {len(item['candidate_locators'])} | {model['action']} | "
                        f"{model['answer']['status']} | {rule['answer']['status']}, {rule['answer']['temperature_c']}")
        receipts[row["row"]] = load(run / "live" / (row["row"] + "-model.json"))
    observed.append(WAIT)
    add_review("steel-decisions", [source("decisions", "steel-trace-decisions.txt", ("\n".join(observed) + "\n").encode(),
                                         "local:matbench/source-decisions", "Actual recorded selections and outcomes."),
                                  source("result", "trace-result.json", result_path.read_bytes(),
                                         "local:matbench/source-score", "Original local assessment results."),
                                  source("receipts", "ollama-receipts.json", json.dumps(receipts).encode(),
                                         "local:matbench/ollama-records", "Archived original request and response per sample.")],
               [selection("model-records", "decisions", 1, len(observed)-1, "16 条新样本的原模型行动和实际结果。"),
                selection("source-remaining", "decisions", len(observed), len(observed), WAIT)], [WAIT])
    state = project.status()
    report = request(root, project, "steel-trace-report")
    if (len(state["evidence_actions"]) != 2 or state["next_decision"]["remaining_questions"] != [WAIT]
            or manager.export(report)["status"] != "exported"):
        raise RuntimeError("Original evidence, follow-up or unresolved source was lost")
    replay.append((manager.export, report))
    if not controller.advance(**key)["replayed"] or any(not call(body)["replayed"] for call, body in replay) or state != project.status():
        raise RuntimeError("Replaying the same requests changed the project")
    return {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "requests_replayed": len(replay) + 1,
            "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("run", "original", "root"):
        parser.add_argument("--" + argument, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(register(args.run, args.original, args.root), indent=2))
