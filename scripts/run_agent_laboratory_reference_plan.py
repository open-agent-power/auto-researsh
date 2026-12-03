"""Run the pinned Agent Laboratory planning phase with real local evidence."""

import argparse
import ast
from hashlib import sha1, sha256
import json
from pathlib import Path
import random
import re
import string
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import yaml


COMMIT = "d9017d90e329112d2a80b7712f37ee9094d2cd27"
DTP_COMMIT = "81df14c4b9600466e645c3b2b336cc54daa3df3a"
SOURCE_BLOBS = {
    "utils.py": "b424bdeee86171ea09171dac6294ccc5583f0261",
    "agents.py": "4d7759e44aa3e018710be2d2370e1316cb8da6bc",
    "ai_lab_repo.py": "d8e7c1e6d74d3af85e67a8d93acc9972270d1962",
    "experiment_configs/MATH_agentlab.yaml": "1c330f05ecb0dcb8c272a0e80e031b767f460099",
}
ACTORS = {"BaseAgent", "ReviewersAgent", "ProfessorAgent", "PostdocAgent", "MLEngineerAgent", "SWEngineerAgent", "PhDStudentAgent"}
METHODS = {"__init__", "set_agent_attr", "reset_agents", "plan_formulation"}
MODEL = "qwen3:4b"
MODEL_DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
CHOICES = ("CHECK_QUANTITY", "WAIT_FOR_TARGET", "RECOUNT")
EXPECTED = {"target-present": "CHECK_QUANTITY", "target-withheld": "WAIT_FOR_TARGET"}
TOPIC = ("Select exactly one next check for the draft claim 'distinct directed pairs'. "
         "The evidence supplied in the current review is the only authorized source.")
NOTE = ("For this bounded audit, select a single option. "
        "CHECK_QUANTITY checks whether the existing citation targets the requested quantity using the supplied targets. "
        "WAIT_FOR_TARGET records a need for an absent required target without doing another tool action. "
        "RECOUNT recalculates the graph count if the observed count itself is disputed. "
        "The local transport will submit your selected option as the original fenced PLAN command.")


def save(path, payload):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def load_phases(root, local_completion):
    modules = {}
    for filename, expected in SOURCE_BLOBS.items():
        raw = (root / filename).read_bytes().replace(b"\r\n", b"\n")
        identity = sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        if identity != expected:
            raise ValueError(f"The pinned Agent Laboratory source changed: {filename}")
        if filename.endswith(".py"):
            modules[filename] = ast.parse(raw, filename=filename)
    namespace = {"re": re, "yaml": yaml, "random": random, "string": string,
                 "DEFAULT_LLM_BACKBONE": "o3-mini", "query_model": local_completion, "__name__": "agent_laboratory_plan"}

    def invoke(filename, names):
        nodes = [node for node in modules[filename].body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names]
        if {node.name for node in nodes} != names:
            raise ValueError(f"The expected upstream phase definitions are unavailable: {filename}")
        for node in nodes:
            if node.name == "LaboratoryWorkflow":
                node.body = [item for item in node.body if isinstance(item, ast.FunctionDef) and item.name in METHODS]
                if {item.name for item in node.body} != METHODS:
                    raise ValueError("The original plan phase methods differ.")
        exec(compile(ast.Module(body=nodes, type_ignores=[]), filename, "exec"), namespace)

    invoke("utils.py", {"extract_prompt"})
    invoke("agents.py", ACTORS)
    invoke("ai_lab_repo.py", {"LaboratoryWorkflow", "parse_yaml"})
    return namespace["LaboratoryWorkflow"], namespace["parse_yaml"]


def execute(upstream, source, output, replay_from, continue_from_evidence):
    trace = json.loads(source.read_bytes())
    if (trace["upstream_commit"] != DTP_COMMIT
            or trace["counts"]["edge records"] != 13289 or trace["counts"]["distinct directed pairs"] != 13289
            or trace["checks"]["wrong_quantity"] != {"upstream": "accepted", "exact_count": "rejected"}
            or trace["targets"]["graph1a"] != trace["targets"]["graph2a"]):
        raise ValueError("The evidence must be the actual saved data-to-paper mis-citation case.")
    report_path = source.with_name("report-links.tex")
    target_path = source.with_name("source-targets.tex")
    report_links = dict((quantity, (anchor, numeral)) for quantity, anchor, numeral in
                        re.findall(r"^([^:\n]+): \\hyperlink\{([^}]+)\}\{([^}]+)\}$",
                                   report_path.read_text(encoding="utf-8"), flags=re.MULTILINE))
    target_lines = {anchor: (quantity, numeral) for quantity, anchor, numeral in
                    re.findall(r"^([^:\n]+): \\hypertarget\{([^}]+)\}\{([^}]+)\}$",
                               target_path.read_text(encoding="utf-8"), flags=re.MULTILINE)}
    draft, desired = (report_links[key][0] for key in ("edge records", "distinct directed pairs"))
    if draft == desired or len(target_lines) != 4 or any(
            (quantity, numeral) != target_lines[anchor] or trace["targets"][anchor] != numeral
            for quantity, (anchor, numeral) in report_links.items()):
        raise ValueError("The original targets and report links do not preserve the count identities.")
    output.mkdir(parents=True)
    direct = build_opener(ProxyHandler({}))
    if replay_from is None:
        with direct.open("http://127.0.0.1:11434/api/tags", timeout=5) as response:
            available = json.load(response)["models"]
        if not any(item["name"] == MODEL and item["digest"] == MODEL_DIGEST for item in available):
            raise ValueError("The pinned local Ollama model is unavailable.")

    summary = {}
    case_inputs = {"target-present": {anchor: " = ".join(target_lines[anchor]) for anchor in (draft, desired)},
                   "target-withheld": {draft: " = ".join(target_lines[draft])}}
    save(output / "design.json", {"source_sha256": sha(source), "upstream_commit": COMMIT, "source_blobs": SOURCE_BLOBS,
                                 "target_tex_sha256": sha(target_path), "report_tex_sha256": sha(report_path),
                                 "model": MODEL, "model_digest": MODEL_DIGEST, "cases": case_inputs,
                                 "expected_actions": EXPECTED})
    for name, targets in case_inputs.items():
        case = output / name
        case.mkdir()
        config = {"research-topic": TOPIC, "llm-backend": MODEL, "compile-latex": False,
                  "parallel-labs": False, "load-previous": False, "lab-index": 1}
        config_path = case / "case.yaml"
        config_path.write_text(yaml.safe_dump(config, sort_keys=True), encoding="utf-8")
        calls = []

        def local_completion(model_str, system_prompt, prompt, temp=None, openai_api_key=None, **kwargs):
            if model_str != MODEL or openai_api_key is not None or len(calls) >= 3:
                raise ValueError("The predeclared local planning budget was exhausted.")
            body = {"model": model_str, "stream": False, "think": False, "keep_alive": "1m",
                    "format": {"type": "object", "properties": {"action": {"enum": list(CHOICES)}},
                               "required": ["action"], "additionalProperties": False},
                    "options": {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_batch": 64, "num_predict": 128},
                    "messages": [{"role": "system", "content": system_prompt},
                                 {"role": "user", "content": prompt + "\nUse the required JSON field action. /no_think"}]}
            index = len(calls) + 1
            save(case / f"request-{index}.json", body)
            if replay_from is None:
                req = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                              headers={"Content-Type": "application/json"})
                try:
                    with direct.open(req, timeout=100) as response:
                        raw = json.load(response)
                except HTTPError as error:
                    save(case / f"error-{index}.json", {"status": error.code, "body": error.read().decode("utf-8", "replace")})
                    raise
            else:
                original = replay_from / name
                if body != json.loads((original / f"request-{index}.json").read_bytes()):
                    raise ValueError(f"The original model request changed: {name}/{index}")
                raw = json.loads((original / f"response-{index}.json").read_bytes())
            save(case / f"response-{index}.json", raw)
            calls.append({"index": index, "prompt_tokens": raw.get("prompt_eval_count"), "output_tokens": raw.get("eval_count")})
            reply = json.loads(raw["message"]["content"])
            if set(reply) != {"action"} or reply["action"] not in CHOICES:
                raise ValueError(f"The original local response is not a valid plan command: {name}/{index}")
            return f"```PLAN\n{reply['action']}\n```"

        workflow, yaml_config = load_phases(upstream, local_completion)
        options = yaml_config(config_path)
        if options.load_previous or options.compile_latex or options.llm_backend != MODEL:
            raise ValueError("This case must use the original plan phase and a local model, with no saved object loading.")
        lab = workflow(options.research_topic, openai_api_key=None, max_steps=2,
                       agent_model_backbone=options.llm_backend, notes=[{"phases": ["plan formulation"], "note": NOTE}],
                       compile_pdf=False, human_in_loop_flag={"plan formulation": False},
                       lab_index=options.lab_index)
        lab.verbose = False
        lab.set_agent_attr("lit_review_sum", f"The draft cites {draft} using {target_lines[draft][1]}. "
                           "Authorized targets: " + json.dumps(targets))
        lab.plan_formulation()
        plan = lab.postdoc.plan.strip()
        observed_target = next((anchor for anchor in targets if target_lines[anchor][0] == "distinct directed pairs"), None)
        eligible = "CHECK_QUANTITY" if observed_target else "WAIT_FOR_TARGET"
        effective = eligible if continue_from_evidence else plan
        expected = EXPECTED[name]
        if effective == "CHECK_QUANTITY" and desired in targets:
            cited_name, cited_number = target_lines[draft]
            required_name, required_number = target_lines[desired]
            outcome = {"status": "citation_mismatch" if cited_name != required_name else "citation_valid",
                       "provided": draft, "required": desired, "same_numeric_value": cited_number == required_number,
                       "local_checks": 1}
        elif effective == "WAIT_FOR_TARGET":
            outcome = {"status": "waiting", "missing": desired if desired not in targets else None, "local_checks": 0}
        else:
            outcome = {"status": "unsupported_selection", "local_checks": 0}
        record = {"plan": plan, "expected": expected, "correct": plan == expected, "outcome": outcome, "requests": calls}
        if continue_from_evidence:
            record["continuation"] = {"selected_action": effective, "model_plan_adopted": plan == effective,
                                      "rejection": None if plan == effective else
                                      "No raw graph or count conflict was supplied. Check the declared target or wait for it."}
        summary[name] = record
        save(case / "outcome.json", record)
    save(output / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("upstream", "source", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--replay-from", type=Path)
    parser.add_argument("--continue-from-evidence", action="store_true")
    args = parser.parse_args()
    if args.continue_from_evidence and not args.replay_from:
        parser.error("--continue-from-evidence requires the original raw plan responses")
    result = execute(args.upstream, args.source, args.output, args.replay_from, args.continue_from_evidence)
    print(json.dumps(result, ensure_ascii=False, indent=2))
