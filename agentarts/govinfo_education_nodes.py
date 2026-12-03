"""Sandbox stages for opening a cited result from a sealed GovInfo development case."""

from hashlib import sha256
import json
import re


ARCHIVE_SHA = "46accb8a1985bd86b4e05b5f647ecaec2070bc6b2ac29705e9137ea5afeee4fb"


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(wire(value).encode("utf-8")).hexdigest()


def read_query(args, cases):
    query = json.loads(args["query"])
    case = cases[query["case"]]
    if set(query) != {"case", "arm"} or query["arm"] not in ("adaptive", "fixed"):
        raise ValueError("Expected a prepared case and a comparison arm.")
    context = {
        "case": query["case"], "arm": query["arm"], "question": case["question"],
        "archive_sha256": ARCHIVE_SHA, "archive_url": case["archive_url"],
        "first_hit": case["lead"], "evidence_missing": case["target_withheld"],
    }
    return {"result": wire(context)}


def observe(args):
    context = json.loads(args["context_json"])
    decision = json.loads(args["decision_json"])
    lead = context["first_hit"]
    if decision.get("action") != "inspect_first_hit" or decision.get("source") != lead["section"]:
        raise ValueError("First decision must inspect the saved first hit.")
    lead_text = lead["paragraph"]
    match = re.search(r"\bunder\s+(§\s+\d+\.\d+)(?=,|\.|\s)", lead_text)
    reference = match[1] if match and lead_text.count("§") == 1 else None
    observation = {"section": lead["section"], "paragraph": 1, "quote": lead_text,
                   "reference": reference, "available": bool(reference and not context["evidence_missing"])}
    observation["id"] = digest(observation)
    return {"result": wire({**context, "observation": observation})}


def follow(args, cases):
    context = json.loads(args["previous_json"])
    decision = json.loads(args["decision_json"])
    observation = context["observation"]
    if (decision.get("based_on") != observation["id"]
            or not isinstance(decision.get("reason"), str) or not decision["reason"].strip()):
        raise ValueError("Next decision must refer to the actual inspection and include a reason.")
    action = decision.get("action")
    target = cases[context["case"]]["target"]
    result = {"case": context["case"], "arm": context["arm"], "question": context["question"],
              "archive_sha256": ARCHIVE_SHA, "archive_url": context["archive_url"],
              "observation": observation, "decision": decision}
    if action == "wait" and decision.get("target") is None:
        return {"result": wire({**result, "status": "waiting", "followup_reads": 0})}
    if (action != "read_reference" or not observation["available"] or target is None
            or decision.get("target") != observation["reference"] or target["section"] != observation["reference"]):
        raise ValueError("The next action may open only the exact available reference.")
    match = re.search(r"\bAt least (\d+) days before\b", target["paragraph"])
    if match is None:
        raise ValueError("The source must explicitly state the advance notice period.")
    return {"result": wire({**result, "status": "completed", "followup_reads": 1,
                            "evidence": target, "minimum_advance_days": int(match[1])})}
