"""Register the recorded NumPy ASV samples and the scoped comparison in Workbench."""

import argparse
import csv
from hashlib import sha256
import io
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import median
import sys

from run_numpy_asv_comparison import BENCHMARKS, BLOCKS, CALLS, COMMITS
from workbench_evidence_requests import encode, request, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


UPSTREAM = "https://numpy.org/doc/stable/benchmarking.html"
RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/tabular-source-first.json"
QUESTION = "同一份 NumPy 上游基准在两个 wheel 上，记录的差异够不够支持下一轮查性能退化？"
NEXT = "广播有两次同向偏慢。在另一台受控机器或不同输入规模上用相同源码和顺序复测，继续保留未确认状态。"


def read_measurements(timing):
    audit_path = timing / "timing-audit.json"
    audit = json.loads(audit_path.read_bytes())
    compare = (timing / "asv-compare-verified.txt").read_bytes()
    verified_segments = [head for head in compare.decode().split("Comparison:")[1:] if "using verified source revision" in head]
    if len(verified_segments) != 2 or any("Benchmarks that have stayed the same:" not in segment or
                                         any(name not in segment for name in BENCHMARKS) for segment in verified_segments):
        raise ValueError("Expected the two original verified-source ASV comparisons.")
    rows, originals, block_centres = [], [], {}
    for idx, (block, wheel) in enumerate(BLOCKS, 1):
        path, = (timing / block / "results/ict-local").glob(f"{COMMITS[wheel][:8]}-*.json")
        raw = path.read_bytes()
        result = json.loads(raw)
        if result["commit_hash"] != COMMITS[wheel] or set(result["results"]) != set(BENCHMARKS):
            raise ValueError(f"The measured source identity differs in {block}.")
        block_centres[block] = {}
        for name, data in result["results"].items():
            fields = dict(zip(result["result_columns"], data))
            samples, = fields["samples"]
            if len(samples) != 15 or fields["stats_number"] != [CALLS[name]] or not all(isfinite(s) and s > 0 for s in samples):
                raise ValueError(f"The raw timing sample does not match the fixed protocol: {block}/{name}")
            block_centres[block][name] = median(samples)
            rows.extend([block, wheel, name, count, CALLS[name], value] for count, value in enumerate(samples, 1))
        originals.append(source(f"raw-block-{idx}", f"{block}.txt", raw, f"local:numpy-asv/{block}", "Original ASV result bytes."))
    for left, right in zip(audit["blocks"], BLOCKS):
        block, wheel = right
        if (left["block"] != block or left["numpy_version"] != wheel or
                any(not isclose(left["medians_seconds"][name], value, rel_tol=1e-12)
                    for name, value in block_centres[block].items())):
            raise ValueError(f"The stored timing summary differs from the raw samples: {block}")
    for name in BENCHMARKS:
        a, b, c, d = (block_centres[block][name] for block, _ in BLOCKS)
        if any(not isclose(left, right, rel_tol=1e-12)
               for left, right in zip((b/a, c/d), audit["outcomes"][name]["new_over_old_ratios_by_block_pair"])):
            raise ValueError(f"The stored timing ratios differ: {name}")
    originals.extend([source("timing-audit", "timing-audit.txt", audit_path.read_bytes(), "local:numpy-asv/audit", "Verified block medians."),
                      source("asv-compare", "asv-compare.txt", compare, "local:numpy-asv/compare", "Original and scope-aligned ASV comparisons.")])
    return rows, originals, audit


def register(timing, root):
    rows, sources, audit = read_measurements(timing)
    content = io.StringIO()
    writer = csv.writer(content, lineterminator="\n")
    writer.writerow(["block", "wheel", "benchmark", "sample_index", "calls_per_sample", "duration_seconds"])
    writer.writerows(rows)
    raw = content.getvalue().encode("utf-8")
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "asv-samples.csv", "source_url": UPSTREAM,
            "dataset_label": "Saved NumPy ASV timing observations", "license_note": "Locally measured timings of pinned BSD benchmarks.",
            "sample_unit": "One call-normalized ASV timer sample.", "group_columns": [],
            "key_columns": ["block", "benchmark", "sample_index"], "numeric_columns": ["calls_per_sample", "duration_seconds"],
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": sha256(raw).hexdigest(), "description": "Native ASV raw samples in order, before aggregation."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "asv-intake", "goal": QUESTION, "max_tool_calls": 1,
                    "budget_ref": "local:numpy-asv-review", "input": {"file_name": spec["file"],
                    "csv_base64": encode(raw), "spec_base64": encode(json.dumps(spec).encode("utf-8"))}})
    project, _ = manager.binding()
    plan = request(root, project, "asv-plan", plan={"question": QUESTION,
                   "basis": "固定基准源码、两个原发行 wheel、旧新新旧顺序及原计时样本。",
                   "steps": "重新检查四块计时样本及源身份，读取 ASV 对照，再留需要复测的线索。",
                   "expected_feedback": NEXT}, reason="保留原计时和未确认状态，避免用单次时间决定退化。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    base = request(root, project, "asv-primary")
    base_args = {key: base[key] for key in ("request_id", "expected_state_version")}
    if controller.advance(**base_args)["status"] != "completed":
        raise RuntimeError("The ASV samples did not reach the ordinary table audit.")
    notes = [f"{name.rsplit('.',1)[-1]} 新旧比值 " + " / ".join(
        f"{ratio:.4f}" for ratio in audit["outcomes"][name]["new_over_old_ratios_by_block_pair"]) for name in BENCHMARKS]
    notes.extend(["ASV 默认比较未确认性能变化。用源码版本核对广播的比较身份，保留全部原样本。", NEXT])
    sources.append(source("comparison-notes", "comparison-notes.txt", ("\n".join(notes) + "\n").encode("utf-8"),
                          "local:numpy-asv/decisions", "Verified timing ratios and pending research question."))
    upload = request(root, project, "asv-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "NumPy ASV timing audit"}, sources=sources,
                     selections=[selection(f"review-line-{i}", "comparison-notes", i, i, note)
                                 for i, note in enumerate(notes, 1)], remaining_questions=[NEXT])
    manager.register_evidence(upload)
    read = request(root, project, "asv-read", recipe=json.loads(RECIPE.read_bytes()))
    if manager.advance_recipe(read)["status"] != "completed":
        raise RuntimeError("The registered performance comparison was not read.")
    final = project.status()
    report = request(root, project, "asv-report")
    if (manager.export(report)["status"] != "exported" or len(final["actions"]) != 1
            or len(final["evidence_actions"]) != 1 or final["next_decision"]["remaining_questions"] != [NEXT]):
        raise RuntimeError("The report did not carry the pending performance comparison.")
    replay = ((manager.save_plan, plan), (manager.register_evidence, upload), (manager.advance_recipe, read), (manager.export, report))
    if not controller.advance(**base_args)["replayed"] or any(not operation(body)["replayed"] for operation, body in replay) or final != project.status():
        raise RuntimeError("Replaying the original requests changed the project.")
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "samples": len(rows),
            "replayed_requests": 5, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timing", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.timing, args.root), ensure_ascii=False, indent=2))
