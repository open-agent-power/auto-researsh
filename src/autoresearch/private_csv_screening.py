"""Bounded, descriptive Pearson screening against one named private CSV target."""
import math
import re


RECIPE = "tabular-pearson-screening"
SCOPE = "private_csv_pearson_screening"
PROVENANCE = "Original uploaded bytes. The question requests private CSV Pearson screening against one target."
_ENGLISH = re.compile(
    r"(?:on this (?:frozen )?(?:table|csv|sample)[, ]+)?"
    r"(?:which|what) (?:other )?numeric(?:al)? (?:column|field)(?: in (?:this|the) (?:table|csv|sample))? "
    r"(?:has (?:the )?strongest (?:(?:sample|linear|pearson) ){0,3}(?:correlation|association) with |"
    r"(?:is )?(?:most strongly|the most strongly) (?:correlated|associated) with )"
    r"(?P<target>`[^`]+`|\"[^\"]+\"|[^,;?!.]+?)(?: (?:in|on) (?:this|the) (?:(?:frozen|observed) )?(?:table|csv|sample))?"
    r"(?P<tail>\s*[,;?!.].*)?", re.I)
_CHINESE = re.compile(
    r"(?:请问|请)?\s*(?:这张表|这份表|本表|此表)?(?:中|里)?[，,]?\s*"
    r"(?:哪一|哪个|哪一个|哪)(?:个|个?数值|个?数字|个?数值型)?列(?:与|和)\s*"
    r"(?P<target>[^，,；;？?。]+?)\s*(?:在(?:这张表|这份表|本表|此表|此样本)(?:中|里|的)?\s*(?:样本)?)?"
    r"(?:的)?(?:样本)?(?:线性|皮尔逊)?(?:关联|相关)(?:最强|最高)\s*(?P<tail>[，,；;？?。].*)?", re.I)
_PAIRWISE = re.compile(
    r"(?:compare|rank)(?: each| using)?(?: numeric columns?)? (?:on|using|by) (?:each (?:column's |column’s )own |each column's |its own )complete pairs|"
    r"(?:using|on) each (?:column's |column’s )own complete pairs|按(?:各列|每列)(?:各自的?|自己的?)?(?:完整|有效)(?:配对|数值对)(?:行)?(?:比较|排名)?|"
    r"(?:按|使用)(?:各自|每列)的?(?:完整|有效)配对(?:比较|排名)?", re.I)
_CODE_NAME = re.compile(r"(?:^|[\W_])(?:id|identifier|code|zipcode|zip|postal|category|flag|class)(?:[\W_]|$)|编号|编码|邮编|类别", re.I)


def request(question):
    match = _ENGLISH.fullmatch(question.strip()) or _CHINESE.fullmatch(question.strip())
    if not match:
        return None
    tail = (match["tail"] or "").strip(" ,，;；.。?!！？")
    pairwise = bool(_PAIRWISE.fullmatch(tail))
    return {"requested_target": match["target"].strip().strip("`'\"“”"),
            "comparison_basis": "each_complete_pairs" if pairwise else "same_observed_rows",
            "bounded_question": not tail or pairwise}


def screened_spec(spec):
    return spec["provenance"]["description"] == PROVENANCE


def _possible_encoding(name, levels, integral, count):
    return bool(_CODE_NAME.search(name) or (integral and 2 <= levels <= 4 and count >= max(8, 5 * levels)))


def after_audit(plan, audit):
    contract = plan["pearson_screening"]
    rows = audit.get("profile", {}).get("numeric_columns", [])
    numeric = {column["name"] for column in rows if column["counts"]["finite"] > 0}
    if contract.get("target") not in numeric or len(numeric) < 2:
        why = "Supply the named finite numeric target and at least one other numeric column from the original table."
        return {"status":"waiting", "code":"PRIVATE_SCREENING_COLUMNS_REQUIRED", "reason":why, "missing_evidence":[why]}
    return ("data.numeric-association", RECIPE,
            f"The saved quality audit found {len(numeric)-1} candidate numeric columns for {contract['target']!r}. "
            "Compute Pearson r and row coverage for each candidate using the original records.")


def outcome(contract, audit, association, primary, action):
    columns = {column["name"]: column["counts"] for column in audit["profile"]["numeric_columns"]}
    target = contract["target"]
    if association["target_column"] != target or {row["predictor"] for row in association["overall"]} != set(columns) - {target}:
        return None
    excluded = contract["without_finite_values"]
    target_invalid = columns[target]["invalid_numeric"] + columns[target]["nonfinite"]
    candidates, ranked, gaps = [], [], []
    if target_invalid:
        gaps.append(f"Verify {target_invalid} invalid or nonfinite original values in target {target!r}.")
    for entry in association["overall"]:
        name = entry["predictor"]
        counts = columns[name]
        risks = []
        unusable = counts["invalid_numeric"] + counts["nonfinite"]
        if unusable:
            risks.append("invalid_or_nonfinite_values")
            gaps.append(f"Verify {unusable} invalid or nonfinite values in candidate {name!r} against the original table.")
        if _possible_encoding(name, entry["observed_numeric_levels"], entry["integral_pairs"], entry["n"]):
            risks.append("possible_numeric_encoding")
            gaps.append(f"Supply a data definition confirming whether {name!r} is a quantitative measure or a code.")
        candidate = {**entry, "audit_counts": counts, "risks": risks}
        candidates.append(candidate)
        if entry["pearson_r"] is not None and not risks:
            ranked.append(candidate)
        if entry["reason"] == "insufficient_pairs" and contract["comparison_basis"] == "same_observed_rows":
            gaps.append(f"Candidate {name!r} has fewer than three complete pairs. Supply comparable observations or request separate-pair screening.")
    target_sample = max(association["overall"], key=lambda item: item["n"])
    if _possible_encoding(target, target_sample["observed_target_levels"], target_sample["integral_target_pairs"], target_sample["n"]):
        gaps.append(f"Supply the original definition confirming that target {target!r} is quantitative.")
    samples = {item["pair_sample_sha256"] for item in ranked}
    if len(samples) > 1 and contract["comparison_basis"] == "same_observed_rows":
        gaps.append("Candidate columns used different paired rows. Request ranking each column on its own complete pairs, or provide common observations.")
    if not ranked:
        gaps.append("No eligible numeric candidate has a defined Pearson coefficient. Supply more paired observations or nonconstant measurements.")
    if not contract["bounded_question"]:
        gaps.append("This result can answer a descriptive question about the supplied table only. Additional population or causal claims require a sampling or identification design and independent evidence.")
    ranked.sort(key=lambda row: (-abs(row["pearson_r"]), row["predictor"]))
    rank, reference = 0, None
    ranked_names = {}
    for index, row in enumerate(ranked, 1):
        magnitude = abs(row["pearson_r"])
        if reference is None or not math.isclose(magnitude, reference, rel_tol=0, abs_tol=1e-12):
            rank, reference = index, magnitude
        ranked_names[row["predictor"]] = rank
    for row in candidates:
        row["measured_rank"] = ranked_names.get(row["predictor"])
    leading = [name for name, rank in ranked_names.items() if rank == 1]
    screening = {"target": target, "rows": audit["profile"]["rows"], "candidates": candidates,
                 "without_finite_values": excluded, "comparison_basis": contract["comparison_basis"], "same_paired_rows": len(samples) == 1,
                 "provisional_leaders": leading, "winners": leading if not gaps else [], "missing_evidence": gaps,
                 "audit_action_id": primary["id"], "audit_result_sha256": primary["result_sha256"],
                 "association_action_id": action["id"], "association_result_sha256": action["result_sha256"],
                 "citation": association["evidence_refs"][0], "tie_tolerance": 1e-12}
    return {"schema_version":"workbench-study-outcome-v1", "status":"answered" if not gaps else "checkpoint",
            "scope":SCOPE, "action_ids":[primary["id"],action["id"]], "findings":{"pearson_screening":screening},
            "limitations":["Absolute Pearson r describes linear association among captured complete pairs only. "
                           "It carries no population, causal, predictive or clinical validation.",
                           "Numeric coding without a distinct field name or few repeated integer levels may still require original field definitions."]}
