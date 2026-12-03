"""Capture BEIR's official mirrors, run the native pair and rescore it with BEIR."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.contracts import canonical, fingerprint
from autoresearch import retrieval_lexical

BEIR_COMMIT = "ef83d29307061c65d04b035b4f4e7c18bd8374af"
MIRROR = "https://huggingface.co/datasets/BeIR/scifact"
REVISIONS = {"corpus_and_queries": "b3b5335604bf5ee3c4447671af975ea25143d4f5",
             "qrels": "2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029"}
HASHES = {
    "corpus.parquet": "243324b35f03d82bd6d98a5f575966876e86cad7ce16e5333a35b1b793dc4f45",
    "queries.parquet": "1c37956c5dc8b810b60302323c24d1a9e79e26411ba8f5ad9d0888642e2a9034",
    "train.tsv": "a53f2114831916c096b6c37d9e54da68cef4efdcdbd5ed46533601af972acf1d",
    "test.tsv": "0864bb985e0ca2367ba217977e72004d549054b2b06666ed9d4825ac7c21284c",
}
SOURCE_LICENSE = "CC BY-NC 2.0 per AllenAI's SciFact dataset card, local research use."


def save_original(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"Saved artifact differs: {path.name}")
    else:
        with path.open("xb") as out:
            out.write(raw)


def save_json(path, data):
    save_original(path, canonical(data).encode("utf-8"))


def read_json(path):
    return json.loads(path.read_bytes())


def verify_mirror(root):
    for filename, digest in HASHES.items():
        if sha256((root / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Original mirror digest changed: {filename}")


def write_beir_rows(infile, outfile, fields):
    import pyarrow.parquet as pq

    rows = pq.read_table(infile, columns=fields).to_pylist()
    save_original(outfile, "".join(canonical({**row, "metadata": {}}) + "\n" for row in rows).encode("utf-8"))


def query_ids(qrels_path):
    with qrels_path.open(encoding="utf-8", newline="") as source:
        return {row["query-id"] for row in csv.DictReader(source, delimiter="\t")}


def prepare(root):
    from autoresearch import relevance_retrieval_adapter as native

    mirror = root / "mirror"
    verify_mirror(mirror)
    data = root / "prepared"
    (data / "qrels").mkdir(parents=True, exist_ok=True)
    write_beir_rows(mirror / "corpus.parquet", data / "corpus.jsonl", ["_id", "title", "text"])
    write_beir_rows(mirror / "queries.parquet", data / "queries.jsonl", ["_id", "text"])
    for split in ("train", "test"):
        qrels = (mirror / (split + ".tsv")).read_bytes()
        save_original(data / ("qrels-" + split + ".tsv"), qrels)
        save_original(data / "qrels" / (split + ".tsv"), qrels)
    train = sorted(query_ids(mirror / "train.tsv"), key=lambda key: (sha256(key.encode()).hexdigest(), key))
    test = sorted(query_ids(mirror / "test.tsv"))
    if len(train) != 809 or len(test) != 300 or set(train) & set(test):
        raise ValueError("Mirror qrels split does not match BEIR SciFact.")
    midpoint = len(train) // 2
    splits = {"dev": train[:midpoint], "validation": train[midpoint:], "test": test}
    source_info = {"source": MIRROR, "revisions": REVISIONS, "files": HASHES}
    save_json(root / "mirror-receipt.json", source_info)
    notes = SOURCE_LICENSE + " https://huggingface.co/datasets/allenai/scifact\n"
    save_original(data / "license.md", notes.encode())
    spec = {"schema_version": "relevance-retrieval-spec-v1", "dataset_label": "BEIR SciFact mirror",
            "source_url": MIRROR, "attribution": "Wadden et al. (SciFact) and Thakur et al. (BEIR).",
            "license_notes": {"corpus": SOURCE_LICENSE, "queries_and_qrels": SOURCE_LICENSE},
            "source_provenance": {"archive_sha256": fingerprint(HASHES), "source_receipt_sha256": fingerprint(source_info),
                                  "selection_sha256": fingerprint(splits), "qrels_semantics": native.SEMANTICS},
            "files": native.FILES, "query_splits": splits, "comparison": native.COMPARISON, "limits": native.LIMITS}
    save_json(data / "spec.json", spec)
    sealed = native.capture_source(data)
    (root / "sealed").mkdir(exist_ok=True)
    save_json(root / "sealed" / "source.json", sealed)
    return {"scope": sealed["scope"], "snapshot": sealed["snapshot_sha256"],
            "split_sizes": {name: len(ids) for name, ids in splits.items()}}


def run(root):
    from autoresearch import relevance_retrieval_adapter as native
    from autoresearch.project_controller import ProjectController
    from autoresearch.project_report import export_report
    from autoresearch.research_project import ResearchProject

    workspace = root / "project"
    project = ResearchProject(workspace)
    project.create(source=root / "sealed" / "source.json", goal="比较固定检索路线并检查已保存失误。",
                   budget_ref="local:beir-scifact", method_id=native.TOOL_ID, max_tool_calls=2)
    controller = ProjectController(workspace)
    request_file = root / "controller-requests.json"
    requests = read_json(request_file) if request_file.exists() else {}
    for label, method in (("scifact-rank", native.TOOL_ID), ("scifact-audit", native.AUDIT_TOOL_ID)):
        path = root / (label + "-request.json")
        if label not in requests:
            requests[label] = (read_json(path) if path.exists() else
                               {"request_id": label, "expected_state_version": project.status()["state_version"]})
            save_json(path, requests[label])
        execution = controller.advance(**requests[label])
        action = next((a for a in project.status()["actions"] if a["request_id"] == execution.get("child_request_id")), None)
        if execution["status"] != "completed" or action is None or action["command"] != method:
            raise RuntimeError(f"Controller did not complete the expected {label} method.")
    save_json(request_file, requests)
    state = project.status()
    for body in requests.values():
        if not controller.advance(**body)["replayed"]:
            raise RuntimeError("Original controller request did not replay.")
    if project.status() != state or len(state["actions"]) != 2:
        raise RuntimeError("Replay changed the ranking or saved-audit ledger.")
    if not (root / "report").exists():
        export_report(workspace=workspace, output=root / "report")
    result = {"project_id": state["id"], "snapshot": state["snapshot_ref"],
              "actions": [{"method": a["command"], "artifact": a["artifact"], "result_sha256": a["result_sha256"]}
                          for a in state["actions"]], "replay_matches": True}
    save_json(root / "native-run.json", result)
    return result


def official_score(root, code):
    if code.name != "beir-" + BEIR_COMMIT:
        raise ValueError("Choose the pinned upstream checkpoint.")
    sys.path.insert(0, str(code.resolve()))
    from beir.datasets.data_loader import GenericDataLoader
    from beir.retrieval.evaluation import EvaluateRetrieval

    _, queries, qrels = GenericDataLoader(str(root / "prepared")).load(split="test")
    run_receipt = read_json(root / "native-run.json")
    action = run_receipt["actions"][0]
    raw = read_json(root / "project" / action["artifact"])
    declared_hash = raw.pop("sha256")
    if declared_hash != action["result_sha256"] or fingerprint(raw) != declared_hash:
        raise ValueError("Saved ranking artifact changed.")
    if raw["tool_result"]["tool_id"] != "research.relevance-fixed-pair":
        raise ValueError("Saved input is not a native relevance result.")
    rankings = raw["tool_result"]["result"]["rankings"]
    methods = {}
    for method in retrieval_lexical.METHODS:
        results = {r["query_id"]: {doc: float(20 - rank) for rank, doc in enumerate(r["ranking"])}
                   for r in rankings if r["split"] == "test" and r["method"] == method}
        if set(results) != set(queries) or len(results) != 300:
            raise ValueError("The native test ranking or official test coverage is incomplete.")
        ndcg, mean_ap, recall, precision = EvaluateRetrieval.evaluate(qrels, results, [1, 5, 10, 20])
        methods[method] = {"ndcg": ndcg, "map": mean_ap, "recall": recall, "precision": precision}
    result = {"evaluator_commit": BEIR_COMMIT, "ranker": "Auto Research native lexical pair",
              "reference_paper_bm25_ndcg_at_10": 0.665, "test_queries": len(queries),
              "ranking_action_sha256": declared_hash, "official_metrics": methods}
    save_json(root / "official-evaluation.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "run", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--code", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        result = prepare(args.root)
    elif args.phase == "run":
        result = run(args.root)
    elif args.code is None:
        parser.error("evaluate requires --code pointing to the frozen BEIR source")
    else:
        result = official_score(args.root, args.code)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
