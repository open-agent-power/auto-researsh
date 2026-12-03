"""Audit applicability of the exact attainment-area timing clause in 23 CFR §450.324(c)."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from run_gpt_researcher_local import SOURCE, UPSTREAM, check_report, read_section, volume_sections
from workbench_evidence_requests import save


CLAUSE = re.compile(r"\bat least every (\d+) years in air quality nonattainment and maintenance areas "
                    r"and at least every (\d+) years in attainment areas\b", re.I)
INTERVAL = re.compile(r"at least every (\d+) years(?: in attainment areas)?\.?", re.I)


def attainment_interval(paragraph):
    matches = CLAUSE.findall(paragraph)
    if len(matches) != 1:
        raise ValueError("The archived paragraph must explicitly distinguish the two area types.")
    nonattainment, attainment = map(int, matches[0])
    if nonattainment == attainment:
        raise ValueError("The area-specific periods must remain distinguishable.")
    return attainment


def check_applicability(run, xml):
    raw = xml.read_bytes()
    if sha256(raw).hexdigest() != SOURCE:
        raise ValueError("The audit requires the original pinned annual CFR volume.")
    report_path, receipt_path = run / "report.json", run / "receipt.json"
    report_raw, receipt_raw = report_path.read_bytes(), receipt_path.read_bytes()
    original = json.loads(report_raw)
    receipt = json.loads(receipt_raw)
    if receipt["upstream_commit"] != UPSTREAM or original != json.loads((run / "report.txt").read_bytes()):
        raise ValueError("The saved report differs from the original run or pinned implementation.")
    checked = check_report(run)
    if checked != json.loads((run / "checked-report.json").read_bytes()) or (
            report_path.read_bytes(), receipt_path.read_bytes()) != (report_raw, receipt_raw):
        raise ValueError("Original report, receipt or historical citation check changed.")
    result = {"schema_version": "gpt-researcher-cfr-attainment-audit-v1", "source_sha256": SOURCE,
              "original_report_sha256": sha256(report_raw).hexdigest(), "receipt_sha256": sha256(receipt_raw).hexdigest(),
              "original": original, "historical_check_status": checked["status"],
              "specified_area": "air quality attainment area", "model_calls": 0}
    if checked["status"] != "answered":
        return {**result, "status": "waiting", "reason": checked["reason"], "requested_evidence": checked["requested_evidence"]}
    if (checked["source"], checked["paragraph"]) != ("450.324.txt", "p3"):
        return {**result, "status": "rejected", "reason": "applicable_paragraph_not_located"}
    paragraph = read_section("450.324", volume_sections(raw))["paragraphs"][2]
    expected_excerpt = f"[p3] {paragraph['text']}".replace("§", "section ").encode("ascii", "replace").decode("ascii")
    if paragraph["p"] != 3 or checked["evidence"] != expected_excerpt:
        raise ValueError("The model's cited excerpt differs from the pinned source paragraph.")
    intended = attainment_interval(paragraph["text"])
    interval = INTERVAL.fullmatch(checked["answer"].strip())
    accepted = interval is not None and int(interval[1]) == intended
    return {**result, "status": "supported" if accepted else "rejected",
            "reason": "interval_matches_requested_area" if accepted else "interval_scope_mismatch",
            "applicable_interval_years": intended, "applicable_source": {"section": "§ 450.324", "paragraph": 3}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = save(args.output, check_applicability(args.run, args.xml))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
