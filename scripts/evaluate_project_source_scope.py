"""Check bounded source-scoped retrieval on frozen, existing workbench projects."""

import argparse
from functools import lru_cache
import json
from pathlib import Path
import sys

from workbench_evidence_requests import save

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.contracts import ResearchError
from autoresearch.local_workbench import LocalWorkbench


def matches_scope(hit, scope):
    asset = hit["source"]
    return asset["id"] == scope["document_id"] and asset["sha256"] == scope["source_sha256"]


def evaluate(design, runs):
    plan = json.loads(design.read_bytes())

    @lru_cache
    def project(path):
        return LocalWorkbench(runs / path).binding()[0]

    results = []
    for case in plan["cases"]:
        p = project(case["workspace"])
        state = p.status()
        if (state["id"], state["snapshot_ref"]) != (case["project_id"], case["snapshot_ref"]):
            raise ValueError(f"The frozen project changed: {case['id']}")
        scope, marker = case["scope"], case["relevant_excerpt_marker"]
        baseline = p.knowledge(need=case["need"], limit=plan["limit"])
        postfilter = [hit for hit in baseline["evidence"] if matches_scope(hit, scope)]
        scoped, error_code = None, None
        try:
            scoped = p.knowledge(need=case["need"], limit=plan["limit"], **scope)
        except ResearchError as error:
            if error.code != "INVALID_SOURCE_SELECTION":
                raise
            error_code = error.code
        hits = scoped["evidence"] if scoped is not None else []
        if any(not matches_scope(hit, scope) for hit in hits):
            raise ValueError("A scoped response crossed the original source identity.")
        observed = "invalid_selection" if error_code else "found" if hits else "no_hit"
        if observed != case["expected"] or (marker is not None and marker not in hits[0]["quote"]):
            raise ValueError(f"Expected evidence or missing-source behavior differed: {case['id']}")
        if state != p.status():
            raise RuntimeError("A source lookup changed project state.")

        def relevant_first(candidates):
            return bool(marker and candidates and matches_scope(candidates[0], scope) and marker in candidates[0]["quote"])

        results.append({"id": case["id"], "observed": observed, "baseline": baseline, "postfilter": postfilter,
                        "scoped": scoped, "error_code": error_code, "baseline_matches": relevant_first(baseline["evidence"]),
                        "postfilter_matches": relevant_first(postfilter), "scoped_matches": relevant_first(hits)})

    return {"summary": {"cases": len(results), "relevant_first": {name: sum(item[name + "_matches"] for item in results)
                                            for name in ("baseline", "postfilter", "scoped")},
                        "invalid_selections": sum(item["observed"] == "invalid_selection" for item in results),
                        "valid_scope_without_match": sum(item["observed"] == "no_hit" for item in results)},
            "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("design", "runs", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = save(args.output, evaluate(args.design, args.runs))
    print(json.dumps(result["summary"], indent=2))
