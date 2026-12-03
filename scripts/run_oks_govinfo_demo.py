"""Run the known GovInfo recipes with an isolated OKS recall and the existing controller."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController

RECIPE_DIR = ROOT / "examples" / "research-recipes"
SOURCE_FIRST = "tabular-source-first"
GROUP_FIRST = "tabular-group-first"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    with path.open("x", encoding="utf-8") as output:
        output.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def encoded(data):
    return b64encode(data).decode("ascii")


def recall(executable, kb, section):
    env = {**os.environ, "OKS_ROOT": str(kb), "PYTHONUTF8": "1"}
    query = section.removeprefix("§ ") + " reserved GovInfo XML marker audit"
    process = subprocess.run([executable, "recall", query, "--search-backend", "native", "--goal", "none",
                              "--limit", "4", "--format", "json"], cwd=kb, env=env,
                             capture_output=True, encoding="utf-8", check=True, timeout=20)
    return json.loads(process.stdout)


def exact_evidence(kb, response, section):
    sources = load(kb / "govinfo-sources.json")
    for hit in response["episodic"]:
        relative = hit["source_path"]
        entry = sources.get(relative)
        if not entry or entry["section"] != section:
            continue
        asset = kb / relative
        if not asset.resolve().is_relative_to((kb / "raw").resolve()):
            raise ValueError("OKS Raw path points outside the demo knowledge base.")
        raw = asset.read_bytes()
        heading = raw.decode("utf-8").splitlines()[0]
        expected = f"# {section} {entry['heading']}"
        if (sha256(raw).hexdigest() != entry["source_sha256"] or heading != expected
                or heading.casefold() not in hit["snippet"].casefold()):
            raise ValueError("OKS returned a passage that does not match the pinned original heading.")
        return {**entry, "file": asset.name, "quote": heading, "location": "1",
                "oks_source_path": relative}, raw
    return None, None


def run_arm(output, source_dir, section, response, evidence, raw, *, fixed):
    manager = LocalWorkbench(output)
    goal = f"Check whether {section} is labeled reserved in the 2025 CFR Title 17 Volume 1."
    created = manager.create({"request_id": "intake", "goal": goal, "budget_ref": "local:oks-govinfo-demo",
                              "max_tool_calls": 2, "input": {"file_name": "section-metadata.csv",
                              "csv_base64": encoded((source_dir / "section-metadata.csv").read_bytes()),
                              "spec_base64": encoded((source_dir / "spec.json").read_bytes())}})
    project, _ = manager.binding()
    controller = ProjectController(project.root)
    state = project.status()
    controller.advance(request_id="first-audit", expected_state_version=state["state_version"])
    audited = project.status()
    audit = audited["actions"][0]
    if len(audited["actions"]) != 1 or audit["command"] != "data.tabular-quality-audit" or audit["status"] != "completed":
        raise ValueError("Expected exactly one completed GovInfo primary audit.")
    observation = audit["observations"][0]
    zero_markers = next(column["counts"]["zero"] for column in observation["profile"]["numeric_columns"]
                        if column["name"] == "paragraph_count")
    if evidence:
        task = project.evidence_task()
        manager.register_evidence({
            "request_id": "register-oks-excerpt", "project_id": created["project_id"],
            "expected_state_version": task["state_version"], "task_ref": task["task_ref"],
            "contributor": {"role": "operator_assistant", "label": "Verified OKS local archive passage"},
            "sources": [{"id": evidence["document_id"], "file_name": evidence["file"], "bytes_base64": encoded(raw),
                         "url": evidence["source_url"], "media_type": "text/plain",
                         "license_note": "GovInfo annual CFR, whitespace-normalized XML section projection."}],
            "selections": [{"id": "oks-source-heading", "source_id": evidence["document_id"],
                            "locator": {"kind": "text_lines", "value": evidence["location"]},
                            "claim": "The same archived section heading is returned from the OKS raw excerpt."}],
            "remaining_questions": [],
        })

    context = controller.selection_context()
    request = {"request_id": "second-action", "expected_state_version": context["state_version"]}
    methods = [item["method_id"] for item in context["candidates"]]
    recalled_source_recipe = any(SOURCE_FIRST in hit.get("body_preview", "") for hit in response["knowledge"])
    can_read = zero_markers > 0 and evidence and recalled_source_recipe and "research.source-selection" in methods
    if fixed or can_read:
        recipe = GROUP_FIRST if fixed else SOURCE_FIRST
        request["recipe"] = load(RECIPE_DIR / f"{recipe}.json")
        advance = controller.advance_recipe
    else:
        recipe = None
        request["proposal"] = {"schema_version": "project-selection-proposal-v1",
                               "context_sha256": context["context_sha256"],
                               "provider": {"kind": "operator_assistant", "label": "Bounded OKS demo policy"},
                               "choice": {"kind": "wait"}, "evidence_citation_ids": [],
                               "rationale": (f"Audit {observation['id']} recorded {zero_markers} zero paragraph counts. "
                                             f"An exact, readable source for {section} and a matching recipe are required.")}
        advance = controller.advance_selection
    decision = advance(**request)
    settled = project.status()
    replay = advance(**request)
    if settled != project.status():
        raise ValueError("Replaying the second action changed project state.")
    hits = project.knowledge(need=section + " Reserved", point="interpretation")["evidence"]
    return {"project_id": created["project_id"], "project_path": str(project.root), "first_audit": audit,
            "eligible_methods": methods,
            "decision_basis": {"observation_id": observation["id"], "zero_paragraph_counts": zero_markers,
                               "original_had_exact_section": evidence is not None, "source_first_recalled": recalled_source_recipe},
            "recipe": recipe, "second_decision": decision, "second_replay_status": replay["status"],
            "numerical_actions": [a["command"] for a in settled["actions"]],
            "evidence_actions": [a["command"] for a in settled["evidence_actions"]],
            "knowledge_hits": hits, "budget": settled["budget"]}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    executable = shutil.which("oks")
    if not executable:
        raise SystemExit("Use an existing OKS CLI installation.")
    args.out.mkdir()
    exact, missing = "§ 19.01", "§ 19.02"
    response = recall(executable, args.kb.resolve(), exact)
    evidence, raw = exact_evidence(args.kb, response, exact)
    response_missing = recall(executable, args.kb.resolve(), missing)
    missing_match, _ = exact_evidence(args.kb, response_missing, missing)
    if not evidence or missing_match:
        raise ValueError("The positive and missing-source use cases did not pass the OKS precondition.")
    write(args.out / "oks-recall.json", {"exact": response, "missing": response_missing, "evidence": evidence})
    adaptive = run_arm(args.out / "adaptive", args.source_dir, exact, response, evidence, raw, fixed=False)
    fixed = run_arm(args.out / "fixed", args.source_dir, exact, response, evidence, raw, fixed=True)
    waiting = run_arm(args.out / "waiting", args.source_dir, missing, response_missing, None, None, fixed=False)
    if (adaptive["recipe"] != SOURCE_FIRST or adaptive["evidence_actions"] != ["research.source-selection"]
            or not any(hit["quote"].strip() == evidence["quote"] for hit in adaptive["knowledge_hits"])
            or fixed["recipe"] != GROUP_FIRST or fixed["numerical_actions"][-1] != "data.grouped-quality-profile"
            or waiting["second_decision"]["status"] != "waiting" or len(waiting["numerical_actions"]) != 1
            or waiting["evidence_actions"]):
        raise ValueError("The source-first, fixed, and missing-source branches did not diverge as expected.")
    write(args.out / "workflow-comparison.json", {"second_action_limit_per_arm": 1, "model_calls": 0,
          "adaptive": adaptive, "fixed": fixed, "missing_source": waiting})
    recipe_hits = {recipe: hit["uri"] for recipe in (SOURCE_FIRST, GROUP_FIRST)
                   for hit in response["knowledge"] if recipe in hit.get("body_preview", "")}
    if set(recipe_hits) != {SOURCE_FIRST, GROUP_FIRST}:
        raise ValueError("Both allowlisted GovInfo recipe references must be present in the OKS response.")
    csv = (args.source_dir / "section-metadata.csv").read_bytes()
    library_context = {"source": "oks-local-snapshot", "evidence": evidence, "recipe_uris": recipe_hits}
    write(args.out / "agentarts-input.json", {
        "question": f"Check whether {exact} is labeled reserved in the 2025 CFR Title 17 Volume 1.",
        "section_csv": csv.decode("utf-8"),
        "library_context": json.dumps(library_context, ensure_ascii=False),
    })
    print("OKS recall, source-first recipe, fixed group-first recipe, and missing-source wait completed.")


if __name__ == "__main__":
    main()
