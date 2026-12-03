"""Verify four native research cases through the installed Workbench wheel."""

import argparse
import base64
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys
from threading import Thread
from urllib.request import Request, urlopen

import autoresearch
from autoresearch import fairlearn_hmda_adapter as hmda, m4_hourly_adapter as m4, m4_transport, matbench_steels_adapter as matbench
from autoresearch.contracts import canonical
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.oks_source_entry import LocalOKSSourceCatalog
from autoresearch.project_workbench import create_project_server
from datasetsforecast.m4 import M4Evaluation
from knowledge_studio import cli as oks_cli
from matbench import data_ops


NATIVE = {
    "matbench": (matbench.TOOL_ID, "Recompute the published Matbench steels held-out scores.", 1, 0),
    "m4": (m4.TOOL_ID, "Recompute the original M4 Hourly errors.", 1, 0),
    "hmda": (hmda.TOOL_ID, "What changed for the female false-negative rate on the fixed HMDA holdout?", 2, 1),
}
SELECTION = "research.source-selection"
LIBRARY = {"request_id": "unified-oks", "entry_id": "govinfo-title17-19-01",
           "question": "What is the exact heading for section 19.01 in 2025 GovInfo CFR Title 17 Volume 1?",
           "authorization": {"budget_ref": "local:unified-oks", "max_actions": 2, "max_tool_calls": 1, "max_evidence_reads": 1,
                             "allowed_methods": ["data.tabular-quality-audit", SELECTION]}}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def request(base, route, body=None, csrf=None):
    payload = None if body is None else canonical(body).encode("utf-8")
    headers = {} if csrf is None else {"Content-Type": "application/json", "Origin": base, "X-AutoResearch-CSRF": csrf}
    with urlopen(Request(base + route, data=payload, headers=headers), timeout=120) as response:
        return json.load(response)


def body_for(domain, packet):
    method, question, actions, reads = NATIVE[domain]
    raw = packet.read_bytes()
    source = (m4_transport.pack(raw) if domain == "m4" else
              {"sha256": digest(raw), "packet_base64": base64.b64encode(raw).decode("ascii")})
    return {"request_id": "unified-" + domain, "question": question, "source": source, "evidence": None,
            "knowledge_scope": None, "authorization": {"budget_ref": "local:unified-" + domain, "max_actions": actions,
                                                        "max_tool_calls": 1, "max_evidence_reads": reads,
                                                        "allowed_methods": [method, SELECTION] if reads else [method]}}


def artifact_for(base, result, step):
    action = step["response"]["result"]["child"]["id"]
    route = f"/api/local-workbench/recipe-batch/{result['batch_request_id']}/artifacts/{action}.json"
    artifact = request(base, route)
    assert artifact["action_id"] == action
    assert artifact["source_snapshot_sha256"] == result["selection"]["source_snapshot_sha256"]
    return artifact


def verify(base, result, domain, project_id, m4_previous):
    method = NATIVE[domain][0] if domain in NATIVE else "data.tabular-quality-audit"
    assert result["project_id"] == project_id and result["selection"]["method_id"] == method
    batch = result["batch"]
    reads = 1 if domain in ("hmda", "oks") else 0
    assert batch["usage"] == {"local_tool_calls": 1, "evidence_reads": reads}, batch
    assert batch["budget"]["new_fits"] == batch["budget"]["new_model_requests"] == 0
    assert len(batch["steps"]) == reads + 1 and all(item["status"] == "completed" for item in batch["steps"])
    score = artifact_for(base, result, batch["steps"][0])
    numerical = score["tool_result"]
    assert numerical["scientific_validation"] is False
    established = numerical["result"]
    if domain == "matbench":
        summary = established["summary"]
        assert summary["rows"] == 312 and summary["verified_scores"] == 20 and summary["training_runs"] == 0
        assert summary["worst_rows"][0]["row_id"] == "mb-steels-101"
        assert abs(summary["aggregates"]["mae"]["mean"] - 97.49287253856669) < 1e-10
        item = {"rows": summary["rows"], "verified_scores": summary["verified_scores"],
                "mean_mae_mpa": summary["aggregates"]["mae"]["mean"], "versions": summary["versions"]}
    elif domain == "m4":
        previous = json.loads(m4_previous.read_bytes())
        assert established["scope"]["arm"] == "esrnn118"
        assert numerical == previous["tool_result"]
        item = {"scorer": established["scorer_version"], "metrics": established["metrics"]}
    else:
        read = artifact_for(base, result, batch["steps"][1])
        source = read["tool_result"]["result"]["selections"][0]
        item = {"source_sha256": source["source"]["sha256"], "source_action_sha256": read["sha256"]}
        if domain == "hmda":
            assert established["summary"]["confusion_cells"] == 24 and established["summary"]["test_rows"] == 13481
            assert item["source_sha256"] == hmda.VALIDATION_SHA
            item.update(rows=established["summary"]["test_rows"], validation_criteria=source["locator"])
        else:
            assert result["library"]["entry_id"] == LIBRARY["entry_id"]
            assert "[Reserved]" in source["extraction"]["text"]
            item.update(entry=result["library"], excerpt=source["extraction"]["text"])
    return {**item, "project": project_id, "usage": batch["usage"], "snapshot": batch["snapshot_ref"],
            "score_artifact_sha256": score["sha256"], "source_packet_sha256": result["selection"]["source_sha256"]}


def main(args):
    if not __debug__:
        raise RuntimeError("Use the verification script without optimized mode.")
    replay = args.replay
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    venv = Path(sys.prefix).resolve()
    assert sys.prefix != sys.base_prefix, "Use a clean wheel-installed virtual environment."
    previous_m4, = (args.m4_project / "artifacts").glob("action-*.json")
    packets = {"matbench": args.matbench_source, "m4": args.m4_project / "source.json", "hmda": args.hmda_source}
    runtime = {"python": platform.python_version(), "installed": {}}
    for module in (autoresearch, data_ops, oks_cli):
        path = Path(module.__file__).resolve()
        assert path.is_relative_to(venv) and "site-packages" in path.parts and path.stat().st_nlink == 1
        runtime["installed"][module.__name__] = str(path)
    assert digest(Path(data_ops.__file__).read_bytes()) == matbench.scoring.HASHES["scorer"]
    assert callable(M4Evaluation.evaluate)
    runtime["versions"] = {name: version(name) for name in ("agentarts-autoresearch", "matbench", "matminer",
                             "datasetsforecast", "open-knowledge-studio", "numpy", "scipy", "scikit-learn", "pandas")}
    manager = LocalWorkbench(root / "manager")
    catalog = None if replay else LocalOKSSourceCatalog.open(args.catalog, venv / "bin/oks")
    server = create_project_server(local_workspace=manager, allow_local_actions=True, research_catalog=catalog, port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        view = request(base, "/api/local-workbench")
        csrf = view["csrf_token"]
        with urlopen(base + "/", timeout=10) as html:
            assert html.status == 200 and b"<!doctype html>" in html.read(8192).lower()
        if not replay:
            assert not view["projects"] and view["research_start"]["library_entries"][0]["entry_id"] == LIBRARY["entry_id"]
        before = json.loads((root / "run.json").read_bytes()) if replay else None
        if before is not None:
            assert before["pid"] != os.getpid()
        cases, saved = {}, {}
        for domain in ("oks", *NATIVE):
            command = "research-start-library" if domain == "oks" else "research-start"
            body = LIBRARY if domain == "oks" else body_for(domain, packets[domain])
            request_id = body["request_id"]
            if replay:
                result = request(base, "/api/local-workbench/research-start-resume", {"request_id": request_id}, csrf)
                assert result["replayed"] is True
            else:
                result = request(base, "/api/local-workbench/" + command, body, csrf)
                assert result["replayed"] is False
            record = request(base, f"/api/local-workbench/research-start/{request_id}.json")
            normal = {**result, "replayed": False}
            assert record["result"] == normal and "packet_base64" not in canonical(record)
            cases[domain] = verify(base, result, domain, record["intent"]["project_id"], previous_m4)
            saved[domain] = normal
        assert len(request(base, "/api/local-workbench")["projects"]) == 4
        if replay:
            assert cases == before["cases"] and saved == before["results"]
        summary = {"pid": os.getpid(), "runtime": runtime, "cases": cases, "results": saved}
        with (root / ("replay.json" if replay else "run.json")).open("x") as output:
            json.dump(summary, output, indent=2, ensure_ascii=False)
        print(json.dumps({domain: item["usage"] for domain, item in cases.items()}, indent=2))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "matbench-source", "m4-project", "hmda-source", "catalog"):
        parser.add_argument("--" + name, type=Path, required=name != "catalog")
    parser.add_argument("--replay", action="store_true")
    options = parser.parse_args()
    if not options.replay and options.catalog is None:
        parser.error("--catalog is required for a fresh verification.")
    main(options)
