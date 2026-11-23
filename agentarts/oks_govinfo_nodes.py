"""Pure AgentArts sandbox nodes for the bounded GovInfo OKS snapshot demo."""

from collections import Counter
import csv
from hashlib import sha256
import io
import json


ARCHIVE_HASH = "21fee0a14def642be08efa12d6a35dc3fb36bd606c73379b9b2600f5fda3e897"
CSV_HASH = "c19c888e859f8cbd517a60c38e71bd1cccf8aba5051e7ceece40243522f92bc5"
ARCHIVE_URL = "https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml"
ARCHIVE_ID = "govinfo-title17-2025-vol1"
SOURCE_ID = "title17-19-01-reserved"
SOURCE_FIRST = "tabular-source-first"
GROUP_FIRST = "tabular-group-first"
SOURCE_HASH = "97fb2ffe6df8f5c4ba1ee8a4d5c200cf1988dd4c05157ff82d6bb3d5ee4b5fb8"


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(wire(value).encode("utf-8")).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def lookup(args):
    request = json.loads(args["query"])
    section, library = request["section"], request["library_context"]
    require(section in ("19.01", "19.02") and library["source"] == "oks-local-snapshot", "Unsupported archived case.")
    recipes = library["recipe_uris"]
    require(set(recipes) == {SOURCE_FIRST, GROUP_FIRST} and all(uri.startswith("oks://wiki/") for uri in recipes.values()),
            "An identified OKS pair of recipes is required.")
    sources = [{"id": ARCHIVE_ID, "url": ARCHIVE_URL, "archive_sha256": ARCHIVE_HASH,
                "text": "The CSV counts XML elements. Counts alone do not explain the legal status of the section."}]
    raw = library.get("evidence")
    if raw is not None and raw["section"] == "§ " + section:
        require(section == "19.01" and raw["document_id"] == SOURCE_ID and raw["archive_sha256"] == ARCHIVE_HASH
                and raw["source_url"] == ARCHIVE_URL and raw["source_sha256"] == SOURCE_HASH
                and raw["quote"] == "# § 19.01 [Reserved]" and raw["location"] == "1",
                "The exact source, original text and locator must match the pinned OKS entry.")
        sources.append({"id": SOURCE_ID, **raw})
    return {"result": wire({"section": section, "question": request["question"], "sources": sources,
                            "recipe_uris": recipes, "retrieval": "oks-local-snapshot"})}


def counts(text):
    require(sha256(text.encode("utf-8")).hexdigest() == CSV_HASH, "Unexpected sealed CSV.")
    rows = list(csv.DictReader(io.StringIO(text)))
    zeros = [row for row in rows if row["paragraph_count"] == "0"]
    return rows, zeros


def checked_decision(raw, sources):
    decision = json.loads(raw)
    citations = decision["citations"]
    require(isinstance(decision["reason"], str) and 0 < len(decision["reason"].strip()) <= 1200
            and isinstance(citations, list) and citations and set(citations) <= {s["id"] for s in sources},
            "Cite actual retrieved material and state a bounded reason.")
    return decision


def audit(args, text):
    context = json.loads(args["context_json"])
    decision = checked_decision(args["decision_json"], context["sources"])
    require(decision["action"] == "audit_paragraph_markers", "This first decision must use the registered paragraph audit.")
    rows, zeros = counts(text)
    observation = {"archive_sha256": ARCHIVE_HASH, "input_sha256": CSV_HASH, "field": "paragraph_count",
                   "rows": len(rows), "zero_count": len(zeros), "retrieval_sha256": digest(context)}
    observation["observation_id"] = digest(observation)
    return {"result": wire({**context, "decision": decision, "observation": observation})}


def follow_up(args, text):
    previous = json.loads(args["previous_json"])
    decision = checked_decision(args["decision_json"], previous["sources"])
    observation = previous["observation"]
    rows, zeros = counts(text)
    require(observation["input_sha256"] == CSV_HASH and observation["rows"] == len(rows)
            and observation["zero_count"] == len(zeros) and decision["based_on"] == observation["observation_id"],
            "The follow-up must reference the actual first-round audit.")
    result = {"decision": decision, "first_observation_id": observation["observation_id"],
              "input_sha256": CSV_HASH, "field": observation["field"], "zero_count": len(zeros)}
    source = next((item for item in previous["sources"] if item["id"] == SOURCE_ID), None)
    action, recipe = decision["action"], decision["recipe_id"]
    if action == "read_exact_source":
        require(source is not None and recipe == SOURCE_FIRST and SOURCE_ID in decision["citations"],
                "The source-first recipe requires the exact retrieved section, not an adjacent citation.")
        result.update(status="completed", recipe_id=recipe, recipe_uri=previous["recipe_uris"][recipe], evidence=source)
    elif action == "group_zero_by_part":
        require(recipe == GROUP_FIRST and zeros, "The grouping recipe requires actual nonzero counts.")
        groups = Counter(row["part"] for row in zeros)
        result.update(status="completed", recipe_id=recipe, recipe_uri=previous["recipe_uris"][recipe],
                      affected_parts=len(groups), zero_by_part=dict(sorted(groups.items())))
    else:
        require(action == "wait" and recipe is None, "Use only registered actions or wait.")
        result.update(status="waiting", recipe_id=None)
    return {"result": wire(result)}
