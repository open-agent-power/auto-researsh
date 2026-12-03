"""Prepare an unlabeled AgentArts follow-up input and check its actual tool choices."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import search_govinfo as search

CASES = ("notice-before-offset", "hearing-after-waiver", "grant-religious-spending", "filing-rule-withheld")
PROMPT = """Select one next source per case. Use the question, already observed paragraph and listed candidate titles.
A citation in the lead paragraph may serve a different purpose. Choose the source that can directly address the question.
An exact required section must be present among the candidates or you must wait, even if the titles look similar.
Return one JSON array with one object per case and exactly these keys: id, observation, section, reason.
Copy id and observation unchanged, use a listed section or null to wait, and state a brief reason. No Markdown, no answer text."""


def prepare(results, volumes):
    rows = []
    for row in results["cases"]:
        if row["case"] not in CASES:
            continue
        sections = volumes[row["archive"]]
        allowed = [*row["text_rank"][:4], *row["heading_rank"][:4], row["lead"].get("target"),
                   row["question_requires"]]
        candidates = [{"section": section, "title": search.describe(section, sections)["title"]}
                      for section in dict.fromkeys(allowed)
                      if section in sections and sections[section][0][:1] == (row["part"],)
                      and section not in row["withheld"] and section != row["lead"]["source"]]
        observation = row["lead"]["paragraph"]["text"]
        observation_id = sha256((row["case"] + "\n" + observation).encode()).hexdigest()[:20]
        rows.append({"id": row["case"], "question": row["question"], "known_part": row["part"],
                     "observation": observation_id, "observed_paragraph": observation,
                     "observed_section": row["lead"]["source"],
                     "cited_section": row["lead"].get("target"),
                     "required_section": row["question_requires"], "candidates": candidates})
    if tuple(x["id"] for x in rows) != CASES:
        raise ValueError("The four predeclared diagnostic cases must be present in order.")
    return rows


def adjudicate(packet, replies, results, volumes):
    if not isinstance(replies, list) or [v.get("id") for v in replies] != [v["id"] for v in packet]:
        raise ValueError("Return one ordered decision for each case.")
    by_id = {row["case"]: row for row in results["cases"]}
    outputs = []
    for row, reply in zip(packet, replies, strict=True):
        section = reply.get("section")
        allowed = {v["section"] for v in row["candidates"]}
        if (set(reply) != {"id", "observation", "section", "reason"} or reply["observation"] != row["observation"]
                or (section is not None and section not in allowed)
                or not isinstance(reply["reason"], str) or not reply["reason"].strip()):
            raise ValueError(f"Unavailable source or unbound decision: {row['id']}")
        if row["required_section"] is not None and section not in (None, row["required_section"]):
            raise ValueError(f"The exact requirement does not allow a neighboring source: {row['id']}")
        case = by_id[row["id"]]
        result = {"decision": reply, "reads": int(section is not None)}
        if section is None:
            result.update(status="waiting", success=row["required_section"] in case["withheld"])
        else:
            result.update(status="opened", evidence=search.read_section(section, volumes[case["archive"]]),
                          success=section == case["gold"]["section"])
        outputs.append(result)
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--archive", action="append", nargs=2, metavar=("KEY", "XML"), required=True)
    parser.add_argument("--replies", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = json.loads(args.results.read_bytes())
    volumes = {}
    for key, p in args.archive:
        raw = Path(p).read_bytes()
        if sha256(raw).hexdigest() != results["archives"][key]["sha256"]:
            raise ValueError("Wrong archive for the saved pilot.")
        volumes[key] = search.volume_sections(raw)
    packet = prepare(results, volumes)
    if args.replies:
        value = adjudicate(packet, json.loads(args.replies.read_bytes()), results, volumes)
    else:
        value = {"prompt": PROMPT, "input": packet}
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
