"""Continue the published Social Network evidence review in one native project."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from pypdf import PdfReader
from scipy.stats import chi2_contingency

from inspect_data_to_paper_archive import member_assets, source_bytes
from workbench_evidence_requests import encode, request, save, selection, source

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearch.contracts import fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


SOURCE_RECIPE = ROOT / "examples/research-recipes/tabular-source-first.json"
QUESTION = "原手稿的互动次数引用到哪一项？两份成员表为什么得到不同的 B1 统计？"
WAIT = "核实 B1 历史运行所用成员文件的原始身份。"
PAPER_V0 = "https://github.com/rkishony/data-to-paper-supplementary/blob/3704b0508192ff1f68b33be2ef282249f10f1254/Supplementary%20Data-chained%20Manuscripts/Supplementary%20Data-chained%20Manuscript%20B.pdf"
SUPPLEMENT = "https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/"
REPOSITORY = "https://github.com/Technion-Kishony-lab/data-to-paper/tree/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/projects/social_network/data"
GROUPS = ["member_version", "sender_chamber", "receiver_chamber"]
CHAMBERS = ("House", "Senate")


def pdf_source(identifier, name, raw, url):
    return {**source(identifier, name, raw, url, "Original published document, local source review."),
            "media_type": "application/pdf"}


def pdf_selection(identifier, asset, raw, page, needle, claim):
    text = PdfReader(io.BytesIO(raw)).pages[page - 1].extract_text()
    offset = text.index(needle)
    end = min(len(text), offset + 480)
    return {"id": identifier, "source_id": asset, "locator": {"kind": "pdf_page", "value": f"{page}:{offset}-{end}"},
            "claim": claim}


def make_table(members, edges):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([*GROUPS, "edge_row", "within_chamber"])
    for key, rows in members.items():
        if not all(row["Chamber"] in CHAMBERS for row in rows):
            raise ValueError("Expected the two published chamber categories.")
        for edge, (sender, receiver) in enumerate(edges):
            a, b = rows[sender]["Chamber"], rows[receiver]["Chamber"]
            writer.writerow([key, a, b, edge, int(a == b)])
    return output.getvalue().encode("utf-8")


def project_receipt(project, command, key):
    state = project.status()
    actions = state["actions"] + state["evidence_actions"]
    for action in actions:
        if action["command"] == command and action["status"] == "completed":
            path = project.root / action["artifact"]
            receipt = json.loads(path.read_bytes())["tool_result"]["result"]
            if key is None or key in {item["id"] for item in receipt["selections"]}:
                return receipt, action["id"]
    raise ValueError(f"No completed artifact for {command}/{key}")


def register(archive, inputs, root):
    audit_path = archive / "archive-audit-stats-final.json"
    audit = json.loads(audit_path.read_bytes())
    raw, edge_bytes = member_assets(archive, inputs)
    members = {key: list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")))) for key, data in raw.items()}
    edges = [tuple(int(v) for v in row.split()) for row in edge_bytes.splitlines() if row.strip()]
    table = make_table(members, edges)
    filename = "same-edges-two-member-versions.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename,
            "dataset_label": "Data-to-paper social network, table joins under two member snapshots",
            "source_url": REPOSITORY, "license_note": "Public author archives, locally derived join and group audit.",
            "sample_unit": "An original edge under one member-file version.", "group_columns": GROUPS,
            "key_columns": ["member_version", "edge_row"], "numeric_columns": ["within_chamber"],
            "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": fingerprint({key: sha256(data).hexdigest() for key, data in {**raw, "edges": edge_bytes}.items()}),
                           "description": "Same edge bytes joined to each pinned member file by original endpoint row number."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "published-social-intake", "goal": QUESTION, "max_tool_calls": 2,
                    "budget_ref": "local:data-to-paper-archive", "input": {"file_name": filename, "csv_base64": encode(table),
                        "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    controller = ProjectController(project.root)
    plan = request(root, project, "published-social-plan", plan={"question": QUESTION,
                   "basis": "已取得的原始论文、两个成员表及相同边表。先核正文和输出的字段身份。",
                   "steps": "检查原文链接和报告字段。核对输入版本后按成员表版本和议院重数。",
                   "expected_feedback": WAIT}, reason="等值引用和相同总数会掩盖来源差异。")
    manager.save_plan(plan)
    primary = request(root, project, "published-social-audit")
    primary_key = {key: primary[key] for key in ("request_id", "expected_state_version")}
    if controller.advance(**primary_key)["status"] != "completed":
        raise RuntimeError("The native intake audit did not complete.")
    recipe = json.loads(SOURCE_RECIPE.read_bytes())
    calls = [(manager.save_plan, plan)]

    def ingest(prefix, sources, selections, question):
        upload = request(root, project, prefix + "-register", task_ref=project.evidence_task()["task_ref"],
                         contributor={"role": "operator_assistant", "label": "Published social network verification"},
                         sources=sources, selections=selections, remaining_questions=[question])
        manager.register_evidence(upload)
        read = request(root, project, prefix + "-read", recipe=recipe)
        if manager.advance_recipe(read)["status"] != "completed":
            raise RuntimeError(f"The source-first recipe did not read {prefix}.")
        calls.extend(((manager.register_evidence, upload), (manager.advance_recipe, read)))

    early = source_bytes(archive, "manuscriptB-v0.pdf")
    later = source_bytes(archive, "manuscriptB1.pdf")
    chain = audit["claim_chain"]
    pages = [pdf_selection("early-claim", "early-pdf", early, chain["claim_page"], "In summary, these results",
                           "Original claim about the number of interactions."),
             pdf_selection("early-results", "early-pdf", early, chain["result_page"], "additional results.pkl",
                           "The distinct result labels and their displayed values."),
             pdf_selection("later-table", "later-pdf", later, 3, "Table 1: Distribution",
                           "The comparison table printed by the later B1 manuscript.")]
    ingest("published-social-papers", [pdf_source("early-pdf", "manuscript-B-v0.pdf", early, PAPER_V0),
                                       pdf_source("later-pdf", "manuscript-B1.pdf", later, SUPPLEMENT + "Supplementary%20Manuscripts/manuscriptB1.pdf")],
           pages, "正文的交互数字链接到同值的观察数，接续核原始分组输入版本。")
    received, first_id = project_receipt(project, "research.source-selection", "early-claim")
    text = {item["id"]: item["extraction"]["text"] for item in received["selections"]}
    early_pdf = PdfReader(io.BytesIO(early))
    for number, anchor in ((chain["claim_page"], chain["linked_result_anchor"]), (chain["result_page"], chain["code_anchor"])):
        gotos = [a.get_object().get("/A", {}).get("/D") for a in early_pdf.pages[number - 1]["/Annots"]]
        if anchor not in gotos:
            raise ValueError("The original manuscript link for the selected page changed.")
    if ("13289 Congress-member" not in text["early-claim"] or "Number of interactions" not in text["early-results"]
            or chain["linked_result_label"] not in text["early-results"] or "10115 472" not in text["later-table"]):
        raise ValueError("The native source extracts do not preserve the cited fields and B1 counts.")
    if chain["linked_result_anchor"] == chain["requested_result_anchor"]:
        raise ValueError("The recorded original link no longer indicates a citation mismatch.")

    continuation = request(root, project, "published-social-continue", plan={"question": QUESTION,
                   "basis": f"原来源读取 {first_id}，正文写 13,289 次互动，跳到观察数 R0a。同值交互数另有 R2a。",
                   "steps": "保留原引用并提示字段不匹配。读取两个成员文件，再以相同的边表分组复算。",
                   "expected_feedback": WAIT}, reason="同一个数字对应两个字段，只查数字未能确定出处和统计输入。")
    manager.save_plan(continuation)
    calls.append((manager.save_plan, continuation))

    changed = next(i for edge in edges for i in edge if members["repository"][i]["Chamber"] != members["supplement"][i]["Chamber"])
    versions = [source("repository-members", "congress_members.csv", raw["repository"], REPOSITORY, "Original program repository member file."),
                source("supplement-members", "congress.csv", raw["supplement"], SUPPLEMENT + "Supplementary%20Datasets/Supplementary%20Dataset%20B.zip",
                       "Original member file from supplementary Dataset B."),
                source("same-edges", "congress_edges.data", edge_bytes, REPOSITORY, "Exact bytes common to both archives.")]
    locations = [selection(key + "-chamber", key + "-members", changed + 2, changed + 2, f"Member row {changed} changes chamber across versions.")
                 for key in members]
    locations.append(selection("original-edges", "same-edges", 1, 3, "Original directed edge row coordinates."))
    ingest("published-social-inputs", versions, locations, WAIT)
    received, second_id = project_receipt(project, "research.source-selection", "repository-chamber")
    raw_lines = {item["id"]: item["extraction"]["text"].strip() for item in received["selections"]}
    if any(raw_lines[key + "-chamber"] != raw[key].decode("utf-8-sig").splitlines()[changed + 1].strip() for key in members):
        raise ValueError("The selected member evidence differs from its original bytes.")

    group = request(root, project, "published-social-compare", recipe=recipe)
    if manager.advance_recipe(group)["status"] != "completed":
        raise RuntimeError("The source-first recipe did not continue to the native grouped audit.")
    calls.append((manager.advance_recipe, group))
    profile, comparison = project_receipt(project, "data.grouped-quality-profile", None)
    if profile["group_columns"] != GROUPS or profile["summary"]["complete_group_rows"] != 2 * len(edges):
        raise ValueError("The native grouped audit did not cover the two copies of every original edge.")
    groups = {row["group_id"]: row["rows"] for row in profile["groups"]}
    metrics = {}
    for key in raw:
        cells = [[groups["group-" + fingerprint([key, a, b])] for b in CHAMBERS] for a in CHAMBERS]
        statistic = chi2_contingency(cells).statistic
        expected = audit["main_B1_statistics"][key + "_members"]
        if cells != expected["table_1"] or abs(statistic - expected["chi_squared_yates"]) > 1e-9:
            raise ValueError("The native grouped audit and original statistical check disagree.")
        metrics[key] = {"cells": cells, "chi_squared_yates_from_native_groups": float(statistic)}

    snapshot = project.status()
    report = request(root, project, "published-social-report")
    if len(snapshot["evidence_actions"]) != 2 or manager.export(report)["status"] != "exported":
        raise RuntimeError("The continuing evidence review was not retained in the report.")
    calls.append((manager.export, report))
    if not controller.advance(**primary_key)["replayed"] or any(not call(body)["replayed"] for call, body in calls) or snapshot != project.status():
        raise RuntimeError("Original requests did not replay in the same project.")
    return {"project_id": snapshot["id"], "snapshot_ref": snapshot["snapshot_ref"],
            "citation": {"action": first_id, "verdict": "equal_value_different_result_anchor", "original": chain["linked_result_anchor"],
                         "interaction_anchor": chain["requested_result_anchor"]},
            "version_comparison": {"source_action": second_id, "groups_action": comparison, "first_observed_chamber_difference": changed,
                                   "matches_published_b1": "repository", "statistics": metrics, "unresolved": WAIT},
            "replayed_requests": len(calls) + 1, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("archive", "inputs", "root"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    result = register(args.archive, args.inputs, args.root)
    receipt = args.root / "workflow-result.json"
    if receipt.exists():
        if json.loads(receipt.read_bytes()) != result:
            raise RuntimeError("An original workflow receipt would change on replay.")
    else:
        save(receipt, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
