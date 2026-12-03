"""Generate and preflight the three sandbox nodes and inputs for the GovInfo demo."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import govinfo_education_nodes as nodes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import search_govinfo as search


def build(xml, output):
    raw = xml.read_bytes()
    if sha256(raw).hexdigest() != nodes.ARCHIVE_SHA:
        raise ValueError("Use the fixed 2025 GovInfo Title 34 Volume 1 XML.")
    sections = search.volume_sections(raw)
    design = json.loads((ROOT / "examples/research-designs/govinfo-education-scope.json").read_bytes())
    question = next(q for q in design["questions"] if q["id"] == "payroll-overpayment")
    lead = search.lexical.retrieve(question["query"], search.build_search_index(sections), "bm25")[0]
    trace = search.follow_first_citation(lead, sections)
    if trace.get("target") != question["direct"] or trace["status"] != "source_opened":
        raise ValueError("The full-volume first hit must explicitly cite the source-reviewed answer.")
    record = trace["record"]
    target = {"section": record["section"], "title": record["title"],
              "p": 1, "paragraph": record["paragraphs"][0]["text"]}
    first = {"section": lead, "title": search.describe(lead, sections)["title"], "paragraph": trace["paragraph"]["text"]}
    prepared = {"question": question["query"], "archive_url": design["source_url"], "lead": first}
    cases = {"payroll": {**prepared, "target_withheld": False, "target": target},
             "payroll_missing": {**prepared, "target_withheld": True, "target": None}}

    code = Path(nodes.__file__).read_text(encoding="utf-8")
    for filename, entry in (("lookup-node", "read_query(args, CASES)"), ("observe-node", "observe(args)"),
                            ("follow-node", "follow(args, CASES)")):
        included = cases if filename == "follow-node" else {
            name: {key: value for key, value in case.items() if key != "target"} for name, case in cases.items()}
        data = "\n\nCASES = " + repr(included) if filename != "observe-node" else ""
        with (output / f"{filename}.py").open("x", encoding="utf-8", newline="\n") as out:
            out.write(code.rstrip() + data + "\n\n\ndef main(args: dict):\n    return " + entry + "\n")

    local = {}
    for case, arm in (("payroll", "adaptive"), ("payroll_missing", "adaptive"), ("payroll", "fixed")):
        name = f"{case}-{arm}"
        query = nodes.wire({"case": case, "arm": arm})
        (output / f"{name}.json").write_text(query + "\n", encoding="utf-8")
        lookup = nodes.read_query({"query": query}, cases)["result"]
        inspection = nodes.observe({"context_json": lookup, "decision_json": nodes.wire(
            {"action": "inspect_first_hit", "source": lead})})["result"]
        observation = json.loads(inspection)["observation"]
        action = "read_reference" if observation["available"] else "wait"
        result = json.loads(nodes.follow({"previous_json": inspection, "decision_json": nodes.wire(
            {"action": action, "based_on": observation["id"], "target": observation["reference"] if action != "wait" else None,
             "reason": "Local deterministic preflight, inspecting the first paragraph's direct reference."})}, cases)["result"])
        expected = "waiting" if case == "payroll_missing" else "completed"
        if result["status"] != expected or (expected == "completed" and result["minimum_advance_days"] != 30):
            raise ValueError("The verified source or missing-evidence path changed.")
        local[name] = result
    (output / "local-preflight.json").write_text(json.dumps(local, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    build(args.xml, args.output)
