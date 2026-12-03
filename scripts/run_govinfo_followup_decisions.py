"""Prepare and score a paired GovInfo evidence decision with one optional follow-up read."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

from read_govinfo_scoped import resolve_request
from run_govinfo_followup_pilot import choose, scoped_rankings, search


PROMPT = """You are checking one research question against an official source already read.
If the observed text answers the exact question, choose keep and identify the paragraph evidence.
Otherwise choose read and name one candidate section likely to answer it, or wait when none is suitable.
When required_section is set, only that source can answer. Wait if it is absent.
Use the provided material only. Candidate titles are search clues, not evidence. Do not answer from memory.
Return JSON with observation (copy the input ID), action ("keep", "read", or "wait"),
section (selected section ID for read, null otherwise), and reason (one concise sentence).
For keep, also give paragraph (the observed paragraph number). For read or wait, paragraph must be null."""
REFERENCE = re.compile(r"(?<!§)§\s+(\d+\.\d+[a-z]?(?:-\d+)?)", re.I)
MAX_CANDIDATES = 6


def read_json(path):
    return json.loads(path.read_bytes())


def save_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")


def prepare(design, archive):
    if sha256(archive).hexdigest() != design["archive_sha256"]:
        raise ValueError("GovInfo archive does not match the design.")
    sections = search.volume_sections(archive)
    carryover = {}
    if design.get("carryover_design"):
        carryover = {c["id"]: c for c in read_json(Path(design["carryover_design"]))["cases"]}
    packet = []
    evaluation = []
    for entry in design["cases"]:
        case = {**carryover.get(entry.get("carryover"), {}), **entry}
        withheld = set(case.get("withheld", []))
        available = {key: row for key, row in sections.items() if key not in withheld}
        scoped, scope, error, query, _ = resolve_request(available, case["query"], None, None)
        if error or not scope:
            raise ValueError(f'Missing explicit scope: {case["id"]}')
        required = case.get("required_section")
        expected = case["expected"]
        if expected not in scoped and expected not in withheld:
            raise ValueError(f'Label outside the scoped archive: {case["id"]}')
        gold = search.read_section(expected, sections)
        if not any(p["p"] == case["paragraph"] for p in gold["paragraphs"]):
            raise ValueError(f'Label paragraph does not exist: {case["id"]}')

        first_rank, _ = scoped_rankings(query, scoped)
        first = first_rank[0]
        observed = search.read_section(first, scoped)
        rest = {key: row for key, row in scoped.items() if key != first}
        text_rank, heading_rank = scoped_rankings(query, rest)
        fixed = choose(required, None, rest, text_rank, heading_rank)["scoped_rrf"]
        if required == first:
            fixed = first
        ordered = [fixed, *text_rank[:3], *heading_rank[:3]]
        for paragraph in observed["paragraphs"]:
            ordered.extend("§ " + match for match in REFERENCE.findall(paragraph["text"]))
        candidates = [key for key in dict.fromkeys(ordered) if key in rest][:MAX_CANDIDATES]
        observation = {"case": case["id"], "query": case["query"], "scope": list(scope),
                       "observed": observed, "required_section": required,
                       "candidates": [search.describe(key, rest) for key in sorted(candidates)]}
        fingerprint = json.dumps(observation, ensure_ascii=False, sort_keys=True).encode()
        packet.append({**observation, "observation": sha256(fingerprint).hexdigest()[:20]})
        evaluation.append((case, scoped, fixed))
    return {"design": design["id"], "prompt": PROMPT, "cases": packet}, evaluation


def score_one(item, case, scoped, decision):
    keys = {"observation", "action", "section", "paragraph", "reason"}
    observed = item["observed"]["section"]
    allowed = {row["section"] for row in item["candidates"]}
    rejected = {"action": "rejected", "reads": 0, "success": False, "decision": decision}
    if (not isinstance(decision, dict) or set(decision) != keys or decision["observation"] != item["observation"]
            or not isinstance(decision["reason"], str) or not decision["reason"].strip()):
        return {**rejected, "reason": "invalid_observation_or_schema"}
    action, section, paragraph = decision["action"], decision["section"], decision["paragraph"]
    required = item["required_section"]
    if action == "read":
        if not isinstance(section, str) or section not in allowed or paragraph is not None or required not in (None, section):
            return {**rejected, "reason": "section_unavailable_or_not_permitted"}
        evidence = search.read_section(section, scoped)
    elif action == "keep":
        addressed = {p["p"] for p in item["observed"]["paragraphs"]}
        if section is not None or type(paragraph) is not int or paragraph not in addressed or required not in (None, observed):
            return {**rejected, "reason": "invalid_observed_locator"}
        evidence = None
    elif action == "wait" and section is None and paragraph is None:
        evidence = None
    else:
        return {**rejected, "reason": "invalid_action_payload"}

    expected = case["expected"]
    missing = required is not None and required in case.get("withheld", [])
    # A follow-up can help without deleting the previously observed source from the record.
    covered = observed == expected or (evidence is not None and evidence["section"] == expected)
    correct_locator = action == "keep" and observed == expected and paragraph == case["paragraph"]
    success = action == "wait" if missing else covered and (action == "read" or correct_locator)
    return {"action": action, "reads": int(evidence is not None), "success": success, "covered": covered,
            "correct_keep_locator": correct_locator, "evidence": evidence, "decision": decision}


def infer(packet, run, model):
    for case in packet["cases"]:
        path = run / (case["case"] + ".json")
        if path.exists():
            continue
        body = {"model": model, "stream": False, "think": False, "format": "json", "keep_alive": "1m",
                "options": {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 320},
                "messages": [{"role": "system", "content": packet["prompt"]},
                             {"role": "user", "content": json.dumps(case, ensure_ascii=False)}]}
        request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=180) as response:
            receipt = json.load(response)
        save_json(path, receipt)
        print(case["case"], receipt.get("eval_count"), flush=True)


def score(packet, evaluation, run):
    rows = []
    for item, (case, scoped, fixed) in zip(packet["cases"], evaluation, strict=True):
        fixed_action = "keep" if fixed == item["observed"]["section"] else "read" if fixed else "wait"
        fixed_result = score_one(item, case, scoped, {
            "observation": item["observation"], "action": fixed_action,
            "section": fixed if fixed_action == "read" else None,
            "paragraph": next((p["p"] for p in item["observed"]["paragraphs"]), None) if fixed_action == "keep" else None,
            "reason": "Fixed same-scope text and title fusion with the exact-source rule.",
        })
        receipt = read_json(run / (case["id"] + ".json"))
        try:
            decision = json.loads(receipt["message"]["content"])
        except (KeyError, TypeError, ValueError):
            decision = None
        rows.append({"case": case["id"], "expected": case["expected"], "paragraph": case["paragraph"],
                     "initial": item["observed"], "fixed": fixed_result, "agent": score_one(item, case, scoped, decision)})
    return {"cases": rows, "summary": {
        arm: {field: sum(row[arm][field] for row in rows) for field in ("success", "reads")}
        for arm in ("fixed", "agent")
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    phases = parser.add_subparsers(dest="phase", required=True)
    for phase in ("prepare", "score"):
        command = phases.add_parser(phase)
        for argument in ("design", "xml", "packet"):
            command.add_argument("--" + argument, type=Path, required=True)
        if phase == "score":
            command.add_argument("--run", type=Path, required=True)
            command.add_argument("--output", type=Path, required=True)
    command = phases.add_parser("infer")
    command.add_argument("--packet", type=Path, required=True)
    command.add_argument("--run", type=Path, required=True)
    command.add_argument("--model", required=True)
    args = parser.parse_args()

    if args.phase == "infer":
        infer(read_json(args.packet), args.run, args.model)
        return
    packet, evaluation = prepare(read_json(args.design), args.xml.read_bytes())
    if args.phase == "prepare":
        save_json(args.packet, packet)
    else:
        if packet != read_json(args.packet):
            raise ValueError("Inference packet differs from the prepared inputs.")
        result = score(packet, evaluation, args.run)
        save_json(args.output, result)
        print(json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
