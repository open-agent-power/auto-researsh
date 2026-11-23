"""Run the pinned BEIR SciFact example against a disposable local Elasticsearch."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import random
import re
import runpy
import subprocess
import sys
from time import perf_counter
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from run_beir_scifact_mirror import BEIR_COMMIT, HASHES, REVISIONS, verify_mirror, write_beir_rows


EXAMPLE = Path("examples/retrieval/evaluation/lexical/evaluate_bm25.py")
EXAMPLE_BLOB = "f452ee37a2876bcc8e91bc1a7344565e62072222"
BEIR_BEFORE_DENSE_ABSTRACT_METHODS = "7e8fac12847fe93b5ad289840d4d60906727c380"
ELASTICSEARCH_IMAGE = ("docker.elastic.co/elasticsearch/elasticsearch@sha256:"
                       "01126a41bb0faf36039fc92d628dc3c3c7a6c487811049d9509545d34be04b92")
BASELINE_NDCG10 = 0.665
LOCAL_HTTP = build_opener(ProxyHandler({}))

LEXICAL_COMPATIBILITY_CLASS = """class LexicalOnlyBM25(BM25):
    def encode(self, *args, **kwargs):
        raise NotImplementedError("This Elasticsearch workflow does not encode dense embeddings.")

    def search_from_files(self, *args, **kwargs):
        raise NotImplementedError("This Elasticsearch workflow does not read dense embedding files.")


model = LexicalOnlyBM25("""


def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def fetch_json(url):
    with LOCAL_HTTP.open(url, timeout=15) as response:
        return json.load(response)


def inspect_container(name):
    if not re.fullmatch(r"auto-research-beir-[a-z0-9-]+", name):
        raise ValueError("Use a disposable container named auto-research-beir-…")
    docker = ["docker", "--host=unix:///var/run/docker.sock", "inspect", "--type=container", name]
    container, = json.loads(subprocess.check_output(docker))
    ports = container["NetworkSettings"]["Ports"]
    published = [(port, address) for port, addresses in ports.items() for address in addresses or []]
    if (container["Config"]["Image"] != ELASTICSEARCH_IMAGE or container["Mounts"]
            or len(published) != 1 or published[0][0] != "9200/tcp"
            or published[0][1]["HostIp"] != "127.0.0.1"):
        raise ValueError("The pinned container must have no mounts and one IPv4 loopback port for Elasticsearch.")
    host = "127.0.0.1:" + published[0][1]["HostPort"]
    service = fetch_json("http://" + host)
    if service["name"] != name or service["cluster_name"] != name or service["version"]["number"] != "7.17.29":
        raise ValueError("Unexpected Elasticsearch node, cluster or version.")
    return host, service


def prepare_data(mirror, output):
    verify_mirror(mirror)
    dataset = output / "scifact"
    (dataset / "qrels").mkdir(parents=True)
    write_beir_rows(mirror / "corpus.parquet", dataset / "corpus.jsonl", ["_id", "title", "text"])
    write_beir_rows(mirror / "queries.parquet", dataset / "queries.jsonl", ["_id", "text"])
    (dataset / "qrels" / "test.tsv").write_bytes((mirror / "test.tsv").read_bytes())
    return dataset


def configure_example(source, dataset, host, index, initialize, revision, lexical_compatibility):
    original = source / EXAMPLE
    if (revision not in (BEIR_COMMIT, BEIR_BEFORE_DENSE_ABSTRACT_METHODS)
            or git(source, "status", "--porcelain", "--untracked-files=no")
            or git(source, "hash-object", str(original)) != EXAMPLE_BLOB):
        raise ValueError("Use the clean pinned BEIR source and its original example.")
    if lexical_compatibility and revision != BEIR_COMMIT:
        raise ValueError("Use the optional lexical compatibility only on the pinned newer revision.")
    code = original.read_text(encoding="utf-8")
    replacements = {
        "data_path = util.download_and_unzip(url, out_dir)": f"data_path = {str(dataset)!r}",
        'hostname = "your-hostname"  # localhost': f"hostname = {host!r}",
        'index_name = "your-index-name"  # scifact': f"index_name = {index!r}",
        "initialize = True  # False": f"initialize = {initialize!r}",
    }
    if lexical_compatibility:
        replacements["\nmodel = BM25("] = "\n" + LEXICAL_COMPATIBILITY_CLASS
    for before, after in replacements.items():
        if code.count(before) != 1:
            raise ValueError(f"Missing original example setting: {before}")
        code = code.replace(before, after)
    return code


def save_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(data, target, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        target.write("\n")


def run(source, mirror, output, container, replay, lexical_compatibility):
    revision = git(source, "rev-parse", "HEAD")
    host, service = inspect_container(container)
    cluster = service["cluster_uuid"]
    index = "scifact-" + uuid4().hex
    initialize = replay is None
    if replay:
        prior = json.loads(replay.read_bytes())
        index = prior["index"]
        if (prior["cluster_uuid"] != cluster or prior["mirror_sha256"] != HASHES
                or prior["beir_commit"] != revision or prior["lexical_compatibility"] != lexical_compatibility
                or not re.fullmatch(r"scifact-[0-9a-f]{32}", index)):
            raise ValueError("Replay requires the same live cluster, inputs, upstream commit and saved test index.")

    output.mkdir(parents=True, exist_ok=False)
    dataset = prepare_data(mirror, output)
    example = output / "evaluate_bm25_configured.py"
    code = configure_example(source, dataset, host, index, initialize, revision, lexical_compatibility)
    example.write_text(code, encoding="utf-8", newline="\n")
    sys.path.insert(0, str(source))
    random.seed(0)  # Only the original example's displayed query is random.
    started = perf_counter()
    executed = runpy.run_path(str(example), run_name="__main__")
    example_seconds = perf_counter() - started

    documents, queries, results = executed["corpus"], executed["queries"], executed["results"]
    count = fetch_json(f"http://{host}/{index}/_count")["count"]
    if (len(documents) != 5183 or count != len(documents) or len(queries) != 300
            or set(queries) != set(executed["qrels"]) or set(results) != set(queries)
            or not all(results.values())):
        raise RuntimeError("Unexpected SciFact corpus, test or Elasticsearch result coverage.")

    rankings_file = output / "rankings.json"
    save_json(rankings_file, {query: list(scores.items()) for query, scores in results.items()})
    rankings_sha = sha256(rankings_file.read_bytes()).hexdigest()
    metrics = {name: executed[key] for name, key in (("ndcg", "ndcg"), ("map", "_map"),
                                                     ("recall", "recall"), ("precision", "precision"))}
    if replay and (rankings_sha != prior["rankings_sha256"] or metrics != prior["upstream_metrics"]):
        raise RuntimeError("Saved-index replay changed a ranking or upstream metric.")
    _, _, overlap_recall, _ = executed["retriever"].evaluate(executed["qrels"], results, [20])
    result = {
        "beir_commit": revision, "example_blob": EXAMPLE_BLOB, "lexical_compatibility": lexical_compatibility,
        "elasticsearch_image": ELASTICSEARCH_IMAGE, "elasticsearch_version": service["version"],
        "cluster_uuid": cluster, "index": index, "initialize": initialize,
        "mirror_revisions": REVISIONS, "mirror_sha256": HASHES,
        "test_queries": len(queries), "indexed_documents": count, "rankings_sha256": rankings_sha,
        "upstream_metrics": metrics, "same_rankings_recall_at_20": overlap_recall["Recall@20"],
        "paper_bm25_ndcg_at_10": BASELINE_NDCG10,
        "paper_bm25_ndcg_at_10_difference": round(metrics["ndcg"]["NDCG@10"] - BASELINE_NDCG10, 5),
        "python": sys.version.split()[0], "dependencies": {name: version(name) for name in (
            "elasticsearch", "numpy", "pyarrow", "pytrec-eval-terrier", "requests", "torch", "tqdm", "urllib3")},
        "example_seconds": round(example_seconds, 3),
        "product_model_calls": 0, "paid_service_calls": 0,
    }
    save_json(output / "summary.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--mirror", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--replay", type=Path, help="summary.json from the original live index build")
    parser.add_argument("--lexical-compatibility", action="store_true",
                        help="Implement the newer revision's unused dense methods as explicit errors")
    args = parser.parse_args()
    result = run(args.source.resolve(), args.mirror.resolve(), args.output.resolve(), args.container, args.replay,
                 args.lexical_compatibility)
    print(json.dumps(result, ensure_ascii=False, indent=2))
