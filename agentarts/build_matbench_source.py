"""Package frozen public Matbench examples for a two-stage AgentArts trial."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from run_matbench_source_decisions import CITRINE, CITRINE_SHA, RECIPE, load

from oks_govinfo_nodes import digest, wire


def lookup(args, catalog):
    query = json.loads(args["query"])
    row = query["row"]
    entries = catalog["rows"][row]
    return {"result": wire({"row": row, "question": catalog["question"], "candidate_locators": list(entries),
                            "source_uri": catalog["source_uri"], "recipe_uri": catalog["recipe_uri"],
                            "source_url": catalog["source_url"]})}


def audit(args, catalog):
    context, decision = (json.loads(args[field]) for field in ("context", "decision_json"))
    row = context["row"]
    entries = catalog["rows"][row]
    if (decision["row"] != row or context["candidate_locators"] != list(entries)
            or decision["action"] not in {"read_matches", "wait"}):
        raise ValueError("The first decision must reference the current source lookup.")
    if decision["action"] == "read_matches" and not entries:
        raise ValueError("No matched record is available to read.")
    candidates = {key: entry for key, entry in entries.items() if decision["action"] == "read_matches"}
    observation = {"row": row, "source_sha256": catalog["source_sha256"], "source_url": catalog["source_url"],
                   "recipe_uri": catalog["recipe_uri"], "locators": list(candidates), "properties": candidates,
                   "available_candidates": len(entries), "source_actions": 1 + bool(candidates)}
    observation["observation_id"] = digest(observation)
    return {"result": wire({"decision": decision, "observation": observation})}


def finish(args, catalog):
    previous, decision = (json.loads(args[field]) for field in ("previous", "decision_json"))
    observation = previous["observation"]
    expected = audit({"context": lookup({"query": wire({"row": observation["row"]})}, catalog)["result"],
                      "decision_json": wire(previous["decision"])}, catalog)
    if json.loads(expected["result"])["observation"] != observation or decision["based_on"] != observation["observation_id"]:
        raise ValueError("The second decision must bind to the actual first observation.")
    result = {"row": observation["row"], "first_decision": previous["decision"], "second_decision": decision,
              "observation_id": observation["observation_id"], "source_sha256": observation["source_sha256"],
              "source_actions": observation["source_actions"]}
    if decision["action"] == "wait":
        result.update(status="waiting", temperature_c=None, cited_locations=[], remaining="Exact source or field interpretation remains open.")
    elif decision["action"] == "cite_common_condition":
        temps = {item["scalars"] for entry in observation["properties"].values() for item in entry["conditions"]
                 if item["name"] == "Temperature" and item["units"] == r"$^{\circ}$C"}
        if (not observation["locators"] or len(temps) != 1 or decision["citations"] != observation["locators"]):
            raise ValueError("A shared condition requires every matching original locator and one common value.")
        result.update(status="completed", temperature_c=next(iter(temps)), cited_locations=observation["locators"],
                      source_url=observation["source_url"], remaining="Specimen identity and the temperature stage remain open.")
    else:
        raise ValueError("Unsupported second decision.")
    return {"result": wire(result)}


def prepare(run, original, output):
    plan, labels = (load(run / "frozen" / name) for name in ("plan.json", "labels.json"))
    for name, identity in load(run / "frozen/freeze.json").items():
        if sha256((run / "frozen" / name).read_bytes()).hexdigest() != identity:
            raise ValueError("The local material design changed after freezing.")
    raw = original.read_bytes()
    if sha256(raw).hexdigest() != CITRINE_SHA:
        raise ValueError("The original Citrine JSON differs from the fixed source.")
    records = json.loads(raw)
    recall = load(run / "live/oks-recall.json")
    source_hit, = [hit for hit in recall["episodic"] if hit["source_path"] == "raw/matbench-citrine-source.md"]
    recipe_hit, = [hit for hit in recall["knowledge"] if RECIPE in hit["body_preview"]]
    cases = {}
    chosen = [(name, next(row for row in plan["cases"] if labels[row["row"]]["status"] == status))
              for name, status in (("shared", "shared"), ("missing", "missing"))]
    for name, case in chosen:
        cases[case["row"]] = {f"/{i}": next(prop for prop in records[i]["properties"] if prop["name"] == "Yield strength, YS")
                              for i in case["candidate_locators"]}
    catalog = {"question": plan["question"], "source_uri": source_hit["uri"], "recipe_uri": recipe_hit["uri"],
               "source_url": CITRINE, "source_sha256": CITRINE_SHA, "rows": cases}

    output.mkdir()
    public = wire(catalog)
    (output / "catalog.json").write_text(public, encoding="utf-8")
    code = Path(__file__).read_text(encoding="utf-8").split("\ndef lookup(", 1)[1].split("\ndef prepare(", 1)[0]
    helpers = Path(__file__).with_name("oks_govinfo_nodes.py").read_text(encoding="utf-8")
    helper_code = helpers[helpers.index("def wire("):helpers.index("def require(")]
    for function, name in (("lookup", "lookup"), ("audit", "audit"), ("finish", "followup")):
        node = ("import json\nfrom hashlib import sha256\n\n" + helper_code + "\ndef lookup(" + code
                + f"\n\ndef main(args):\n    return {function}(args, json.loads({public!r}))\n")
        (output / (name + "-node.py")).write_text(node, encoding="utf-8")
    prompts = {
        "first": "Return only JSON with row and action. Use read_matches if one or more candidate locators are shown. Use wait if the lookup showed none. The row must match the lookup.",
        "second": "Return only JSON with action, based_on, and citations. If all inspected record locators show the same Temperature, use cite_common_condition and cite all exact locators in order. Otherwise wait with an empty list. based_on is the exact observation_id. Do not infer a processing or test stage."}
    (output / "prompts.json").write_text(wire(prompts), encoding="utf-8")

    observed = {}
    for name, case in chosen:
        row = case["row"]
        query = wire({"row": row})
        (output / (name + "-query.json")).write_text(query, encoding="utf-8")
        a = run_node(output / "lookup-node.py", {"query": query})
        b = run_node(output / "audit-node.py", {"context": a, "decision_json": wire(
            {"row": row, "action": "read_matches" if name == "shared" else "wait"})})
        o = json.loads(b)["observation"]
        choice = {"based_on": o["observation_id"], "action": "cite_common_condition" if name == "shared" else "wait",
                  "citations": o["locators"]}
        c = json.loads(run_node(output / "followup-node.py", {"previous": b, "decision_json": wire(choice)}))
        if c["temperature_c"] != labels[row]["temperature_c"] or c["source_actions"] != (2 if name == "shared" else 1):
            raise ValueError("Generated nodes do not reproduce the frozen source evidence.")
        choice["based_on"] = "wrong-observation"
        try:
            run_node(output / "followup-node.py", {"previous": b, "decision_json": wire(choice)})
        except ValueError:
            observed[name] = c
        else:
            raise RuntimeError("Generated node accepted an unbound second decision.")
    (output / "local-preflight.json").write_text(wire(observed), encoding="utf-8")
    print(wire(observed))


def run_node(path, args):
    scope = {}
    exec(compile(path.read_bytes(), str(path), "exec"), scope)
    return scope["main"](args)["result"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "original", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    prepare(args.run, args.original, args.out)
