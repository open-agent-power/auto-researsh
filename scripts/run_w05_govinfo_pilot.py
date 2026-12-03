"""Freeze source-reviewed W05 pilot labels, or run the frozen two-arm comparison locally."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter
from xml.etree import ElementTree as ET

import w05a_rm3 as rm3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import relevance_retrieval_adapter as baseline, retrieval_lexical as lexical


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def text(element):
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def corpus(raw):
    docs = {}
    for section in ET.fromstring(raw).iter("SECTION"):
        doc = text(section.find("SECTNO"))
        if not doc or doc in docs:
            raise ValueError(f"Missing or duplicate section: {doc!r}")
        docs[doc] = {"title": text(section.find("SUBJECT")),
                     "text": " ".join(text(node) for node in section if node.tag not in {"SECTNO", "SUBJECT"})}
    return docs


def write_once(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def code_identity():
    return {Path(path).name: sha(Path(path).read_bytes()) for path in
            (__file__, rm3.__file__, baseline.__file__, lexical.__file__)}


def freeze(intake, docs, source_hash):
    manifest = json.loads((intake / "manifest.json").read_text(encoding="utf-8"))
    if manifest["source_sha256"] != source_hash or manifest["source_sections"] != len(docs):
        raise ValueError("The pilot requires the original XML snapshot.")
    query_rows = [json.loads(line) for line in (intake / "queries.jsonl").read_text(encoding="utf-8").splitlines()]
    judgments = json.loads((intake / "source-reviewed-labels.json").read_text(encoding="utf-8"))
    ids = [row["query_id"] for row in query_rows]
    if len(set(ids)) != len(ids) or set(ids) != set(judgments) or len(ids) != manifest["questions"]:
        raise ValueError("Every declared pilot query needs exactly one source judgment.")
    for row in query_rows:
        labels = judgments[row["query_id"]]
        if (row["partition"] != "pilot" or not labels["direct"]
                or not set(labels["direct"] + labels["supporting"] + labels["wrong_scope"]) <= docs.keys()):
            raise ValueError(f"Invalid judgment for {row['query_id']}")
    return {"schema_version": "w05-govinfo-pilot-v1", "source_url": manifest["source_url"],
            "source_sha256": source_hash, "sections": len(docs), "partition": "pilot",
            "retrieval_unit": "section heading and contents; document identity is the original SECTNO",
            "positive_rule": "direct answers only; supporting and wrong-scope labels retained for diagnostics",
            "main_metric": "mrr@10", "protocol": rm3.PROTOCOL, "code": code_identity(),
            "queries": query_rows, "judgments": judgments}


def arm_summary(ranking, labels, elapsed):
    return {"ranking": ranking, "direct_rank": next((i for i, doc in enumerate(ranking, 1) if doc in labels["direct"]), None),
            "metrics": lexical.metrics(ranking, labels["direct"]), "elapsed_ms": elapsed * 1000}


def compare(docs, frozen):
    index_a, index_b = lexical.build_index(docs), rm3.build_index(docs)
    rows = []
    for query in frozen["queries"]:
        qid, question = query["query_id"], query["query"]
        labels = frozen["judgments"][qid]
        start = perf_counter()
        plain = baseline.retrieve(question, index_a, "bm25", exclude_doc_id=None)
        elapsed_a = perf_counter() - start
        start = perf_counter()
        expanded = rm3.two_stage_rank(question, docs, frozen["protocol"], index=index_b)
        elapsed_b = perf_counter() - start
        if expanded["stage1"][:len(plain)] != plain:
            raise ValueError(f"BM25 and RM3 stage 1 selected different initial ranks for {qid}")
        a = arm_summary(plain, labels, elapsed_a)
        b = arm_summary(expanded["ranking"], labels, elapsed_b)
        b.update(stage1=expanded["stage1"], diagnostics=expanded["diagnostics"], weights=expanded["weights"])
        rows.append({"query_id": qid, "direct": labels["direct"], "bm25": a, "rm3": b,
                     "delta_mrr_at_10": b["metrics"]["mrr@10"] - a["metrics"]["mrr@10"]})
    aggregate = {arm: {"mean_metrics": {name: mean(row[arm]["metrics"][name] for row in rows) for name in lexical.METRICS},
                       "mean_elapsed_ms": mean(row[arm]["elapsed_ms"] for row in rows)} for arm in ("bm25", "rm3")}
    return {"partition": "pilot", "paired_queries": len(rows), "mrr_delta": mean(row["delta_mrr_at_10"] for row in rows),
            "ranking_runs": len(rows) * 2, "model_calls": 0, "aggregate": aggregate, "queries": rows}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("freeze", "run"))
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--intake", type=Path, required=True)
    args = parser.parse_args()
    raw = args.xml.read_bytes()
    docs, source_hash = corpus(raw), sha(raw)
    frozen_path = args.intake / "frozen-input.json"
    if args.mode == "freeze":
        write_once(frozen_path, freeze(args.intake, docs, source_hash))
        print(f"Frozen: {frozen_path}")
    else:
        frozen_raw = frozen_path.read_bytes()
        frozen = json.loads(frozen_raw)
        if frozen["source_sha256"] != source_hash or frozen["code"] != code_identity():
            raise ValueError("Source XML or ranking code changed after the pilot freeze.")
        result = compare(docs, frozen)
        result["frozen_input_sha256"] = sha(frozen_raw)
        write_once(args.intake / "pilot-results.json", result)
        print(json.dumps({k: v for k, v in result.items() if k != "queries"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
