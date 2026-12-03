"""A finite comparison of two archived held-out populations and their validation-selected arms."""

from hashlib import sha256
import json
from math import isclose
import re
import unicodedata

from . import fairlearn_hmda_adapter as hmda
from .contracts import ResearchError
from .research_project import require


GAP = "equalized_odds_difference"
FEMALE = "female_false_negative_rate"
_SELECTED = "exponentiated_gradient"
_BASE = "unmitigated"
_EN_ARCHIVE = r"(?:(?:the|two|both|only|frozen|saved|archived|historical|original|held out|held-out) +)*"
_EN_SUFFIX = r"(?: +(?:credit|card|clients|mortgage|holdout|holdouts|hold-out|held-out|results|summary|summaries|table|tables|reports))*"
_EN_DE = _EN_ARCHIVE + r"2019 +delaware +hmda" + _EN_SUFFIX
_EN_TW = _EN_ARCHIVE + r"taiwan +(?:uci +)?(?:credit|uci)" + _EN_SUFFIX
_ZH_DE = r"(?:这份|已|封存的?|冻结的?|历史的?|归档的?)*(?:2019年?(?:特拉华州?|delaware)(?:的)?hmda)(?:留出|按揭|房贷|汇总|报告|结果|记录|表)*"
_ZH_TW = r"(?:这份|已|历史的?|封存的?|冻结的?|归档的?)*(?:台湾|taiwan)(?:uci)?(?:信用卡|信用|信贷|credit|uci)(?:留出|违约|汇总|报告|结果|记录|表)*"
_EN_SCOPE = re.compile(r"(?:(?:using|considering|comparing|for|across|in|on|compare|compare only|looking only at) +)?"
                       + rf"(?:{_EN_DE} +(?:and|with|vs\.?|versus) +{_EN_TW}|{_EN_TW} +(?:and|with|vs\.?|versus) +{_EN_DE})"
                       + r"(?: +(?:only|together))? *[,;:.?] *", re.I)
_ZH_SCOPE = re.compile(r"(?:只|仅|限于|只限于|针对|在|比较|对照|使用|查看|根据)*"
                       + rf"(?:{_ZH_DE}(?:与|和|、|以及){_ZH_TW}|{_ZH_TW}(?:与|和|、|以及){_ZH_DE})"
                       + r"(?:这两份|两份|留出|汇总|中|里|内|相比)*[,;:.?]")
_EN_GAP = r"(?:the +)?(?:maximum|max|largest|worst) +(?:(?:between.group|group|gender|sex) +)?(?:error(?: +rate)? +)?gap|(?:the +)?equalized[ -]odds (?:difference|gap)"
_EN_FNR = r"(?:the +)?(?:female|women'?s?) +(?:fnr|false[ -]negative rate)"
_ZH_GAP = r"(?:最大组间|组间最大|最大|均等化机会)(?:误差率|误差|错误率)?(?:差距|差异)|equalized.odds(?:差距|差异)"
_ZH_FNR = r"女性(?:组|的)*(?:fnr|假阴性率|漏判率|漏报率)"
_EN_CHANGE = r"(?:decrease|decline|drop|fall|improve|shrink)|(?:go|get) +(?:down|lower)|(?:be|become) +(?:smaller|lower)"
_ZH_CHANGE = r"(?:都|也|同时|是否|有没有|有无|均|也均|均有|有|会|进一步|有所)*(?:下降|降低|变小|缩小|改善|变好)(?:了|吗|么)*"
_EN_ARM = r"(?:the +)?(?:validation[ -]selected(?: +(?:arm|mitigation|model))?|selected (?:arm|mitigation|model)|exponentiated[ _-]gradient)"
_EN_BASE = r"(?:the +)?(?:unmitigated|unadjusted)(?: +(?:baseline|arm|model))?"
_ZH_ARM = r"(?:验证集?|验证阶段)?(?:所|中)?(?:选定|选出|选择|选中|选用|选)(?:的)?(?:缓解)?(?:方案|模型|方法|臂)|exponentiated_gradient"
_ZH_BASE = r"(?:未缓解|未校正)(?:的)?(?:基线|方案|模型|臂)?"
_EN_CONTEXT = re.compile(rf"(?:(?:comparing +{_EN_ARM} +(?:with|to|against) +{_EN_BASE}|(?:for +)?{_EN_ARM} +(?:versus|vs\.?|relative to|compared (?:with|to)) +{_EN_BASE}),? *)")
_ZH_CONTEXT = re.compile(rf"(?:(?:由|从)(?:{_ZH_BASE})(?:换为|改为|到)(?:{_ZH_ARM})|(?:{_ZH_ARM})(?:与|相比于?|相较于?|对比|相对)(?:{_ZH_BASE})(?:相比)?)[,;:]?")
_EN_TAIL = r"(?:(?: +in| +on| +for) +both(?: +(?:holdouts|datasets|summaries|studies|cohorts|populations))?)?"
_EN_OWNER = r"(?:both +|also +|each +|simultaneously +)*"


def _metric(clause, zh, *, active):
    if zh:
        for key, name in ((GAP, _ZH_GAP), (FEMALE, _ZH_FNR)):
            if active and re.fullmatch(rf"(?:并且|并|也|又|同时|进一步|分别|都)*(?:降低|减少|改善|缩小)(?:了)?(?:{name})(?:吗|么)?", clause):
                return key
            if not active and re.fullmatch(rf"(?:两份汇总中|两个总体中|两边|两组|两份|两者|且|也)*(?:{name}){_ZH_CHANGE}", clause):
                return key
    else:
        for key, name in ((GAP, _EN_GAP), (FEMALE, _EN_FNR)):
            label = rf"(?:{name})"
            if active and re.fullmatch(rf"(?:also +)?(?:reduce|lower|improve|shrink) +{label}{_EN_TAIL}", clause):
                return key
            if not active and re.fullmatch(rf"(?:did +)?{label} +{_EN_OWNER}(?:{_EN_CHANGE}){_EN_TAIL}", clause):
                return key
            if not active and re.fullmatch(rf"(?:was|is) +{label} +{_EN_OWNER}(?:lower|smaller){_EN_TAIL}", clause):
                return key
    return None


def _without_scope(text, zh):
    pattern = _ZH_SCOPE if zh else _EN_SCOPE
    scope = pattern.match(text)
    if scope:
        return text[scope.end():].strip(" 。.?!")
    # Researchers may ask the comparison first and place the exact scope at the end.
    markers = r"[,;](?:范围)?(?:仅限于?|只看|限于|只比较)" if zh else r" +(?:in|on|across|for) +(?:both +)?"
    for marker in re.finditer(markers, text):
        suffix = text[marker.end():].strip(" 。.?!")
        suffix_scope = pattern.fullmatch(suffix + ",")
        if suffix_scope:
            return text[:marker.start()].strip(" 。.?!,")
    return None


def objective(question):
    text = unicodedata.normalize("NFKC", question).lower().replace("’", "'").replace("–", "-").strip()
    zh = bool(re.search(r"[\u4e00-\u9fff]", text))
    text = re.sub(r"\s+", "" if zh else " ", text)
    if not re.search(r"archived|historical|frozen|saved|held.out|封存|冻结|归档|历史|留出", text):
        return None
    rest = _without_scope(text, zh)
    if rest is None:
        return None
    context = (_ZH_CONTEXT if zh else _EN_CONTEXT).match(rest)
    active = context is None
    if context:
        rest = rest[context.end():]
    elif zh:
        prefix = re.match(rf"(?:相对|相比于|相较于)(?:{_ZH_BASE})[,;:]?(?:{_ZH_ARM})(?:是否|能否|有没有)?(?:在两份汇总中|在两边)?(?:都|同时)?", rest)
        if prefix is None:
            return None
        rest = rest[prefix.end():]
    else:
        leading = re.match(rf"(?:compared (?:with|to)|relative to) +{_EN_BASE}, *did +{_EN_ARM} +", rest)
        if leading:
            rest = rest[leading.end():]
        else:
            prefix = re.match(rf"did +{_EN_ARM} +", rest)
            suffix = re.search(rf",? +(?:compared (?:with|to)|relative to|versus|vs\.?) +{_EN_BASE}{_EN_TAIL}$", rest)
            if prefix is None or suffix is None:
                return None
            rest = rest[prefix.end():suffix.start()]
    parts = re.split(r"(?:[?。;,]+|并且|以及|而且|同时核对|和)", rest) if zh else re.split(r"\s*(?:[,;?]+\s*(?:and\s+)?|\band\b)\s*", rest)
    keys = [_metric(part.strip(), zh, active=active) for part in parts if part.strip()]
    if not keys or None in keys or len(keys) != len(set(keys)):
        return None
    return {"schema_version": "fairlearn-two-holdouts-objective-v1",
            "baseline": _BASE, "comparison": "validation_selected_arm",
            "metrics": [key for key in (GAP, FEMALE) if key in keys]}


def _cohort(scores, selected_arm, rows):
    values = {}
    for arm in (_BASE, selected_arm):
        score = scores[arm]
        groups = score["by_group"]
        require(all(0 <= groups[g][m] <= 1 for g in ("female", "male") for m in (hmda.FNR, hmda.FPR)),
                "EVIDENCE_CHANGED", "The archived group rates are invalid.")
        max_gap = max(abs(groups["female"][m] - groups["male"][m]) for m in (hmda.FNR, hmda.FPR))
        require(isclose(max_gap, score[GAP], abs_tol=1e-12, rel_tol=0), "EVIDENCE_CHANGED",
                "The archived equalized-odds difference conflicts with its recorded group rates.")
        values[arm] = {GAP: score[GAP], FEMALE: groups["female"][hmda.FNR]}
    metrics = {}
    for metric in (GAP, FEMALE):
        baseline, selected = values[_BASE][metric], values[selected_arm][metric]
        metrics[metric] = {"baseline": baseline, "selected": selected, "delta": selected - baseline, "decreased": selected < baseline}
    return {"rows": rows, "baseline_arm": _BASE, "selected_arm": selected_arm, "metrics": metrics}


def compare(goal, summary, reads, historical, prior_sha):
    # Each cited selection is a fragment of a pinned JSON document. Close only its enclosing
    # braces; rate values and the names of the selected arms must come from the observed text.
    selected = {}
    bindings = {"uci-selected-summary": ("uci-credit-historical", prior_sha, "9-33"),
                "uci-baseline-summary": ("uci-credit-historical", prior_sha, "60-89"),
                "hmda-criteria": ("hmda-validation", hmda.VALIDATION_SHA, "2-19"),
                "hmda-selected-arm": ("hmda-validation", hmda.VALIDATION_SHA, "166-172")}
    # Fingerprints of the four observed excerpts of the two published immutable JSON files.
    excerpt_hashes = {"hmda-criteria": "74cd1496946b572c6eb21ece285a5c4045fa592704b89ecad3646f3445e5c837",
                      "hmda-selected-arm": "3a471c5ab7f6a3f02517eb15924f4f831ae7f14b87fe17ff7df66e3857268d23",
                      "uci-selected-summary": "ec3ebf80d9fdfa3bbe3fe2c5b4aefca0a34f032fccb141f656b8f9ed8aa739e6",
                      "uci-baseline-summary": "418e05b95d75bfd7b3e351a3dae05c38080ec5ea4f046592255b379d1bd6012e"}
    for read in reads:
        for obs in read["observations"]:
            key = obs.get("selection_id")
            if obs.get("kind") != "source_observed" or key not in bindings:
                continue
            expected = bindings[key]
            if any((r["source_id"], r["source_sha256"], r["locator"]["value"]) == expected and r["selection_id"] == key
                   for r in obs["evidence_refs"]):
                require(key not in selected, "EVIDENCE_CHANGED", "Duplicate aggregate source passage.")
                text = obs["exact_text"].rstrip("\r\n")
                require(sha256(text.encode()).hexdigest() == excerpt_hashes[key], "EVIDENCE_CHANGED",
                        "A recorded group-rate or arm-selection excerpt differs from its archived lines.")
                selected[key] = text.strip()
    if selected.keys() != bindings.keys():
        return None
    try:
        old_selected = json.loads("{" + selected["uci-selected-summary"] + "}}}")["metrics"]
        old_base = json.loads('{"metrics": {' + selected["uci-baseline-summary"].rstrip(",") + "}")
        verified = json.loads("{" + selected["hmda-selected-arm"] + "}")
        criteria = json.loads("{" + selected["hmda-criteria"].rstrip(",") + "}")
        score_arm = summary["archived_selection"]["arm"]
        old_arm = old_base["selected_arm"]
        require(old_arm == historical["selected_arm"] == _SELECTED and old_base["test_rows"] == historical["rows"]
                and score_arm == verified["selected_arm"] == _SELECTED
                and criteria["arms"][score_arm] == verified["selected_inner"] == summary["archived_selection"]["inner"],
                "EVIDENCE_CHANGED", "Observed validation choices or holdout size disagree with the archived score.")
        old = _cohort({**old_base["metrics"], **old_selected}, old_arm, old_base["test_rows"])
        new = _cohort(summary["native_scores"], score_arm, summary["test_rows"])
        for arm, column in ((_BASE, "baseline"), (old_arm, "selected")):
            require(old["metrics"][GAP][column] == historical["scores"][arm][GAP], "EVIDENCE_CHANGED",
                    "The observed historical gap differs from the retained original.")
    except (ValueError, KeyError, TypeError) as exc:
        raise ResearchError("EVIDENCE_CHANGED", "The cited holdout comparison could not be reconstructed.") from exc
    if FEMALE in goal["metrics"]:
        counts = {}
        for arm in (_BASE, score_arm):
            female = summary["native_scores"][arm]["by_group"]["female"]["counts"]
            cases = female["fn"] + female["tp"]
            require(cases > 0 and female["fn"] / cases == summary["native_scores"][arm]["by_group"]["female"][hmda.FNR],
                    "EVIDENCE_CHANGED", "The recomputed Delaware female FNR does not agree with its actual denominators.")
            counts[arm] = {"false_negatives": female["fn"], "actual_denials": cases}
        new["female_denial_counts"] = counts
    for record in (old, new):
        record["metrics"] = {key: record["metrics"][key] for key in goal["metrics"]}
    return {"historical_taiwan_uci": old, "delaware_hmda_2019": new,
            "decreased_in_both": {key: old["metrics"][key]["decreased"] and new["metrics"][key]["decreased"]
                                  for key in goal["metrics"]}}


def report_lines(comparison):
    lines = ["两份留出汇总都比较了未缓解基线与在各自验证集上选定的指数梯度方案。"]
    for metric, yes in comparison["decreased_in_both"].items():
        label = "组间最大误差率差距" if metric == GAP else "女性组漏判率"
        rates = [comparison[key]["metrics"][metric] for key in ("historical_taiwan_uci", "delaware_hmda_2019")]
        lines.append(f"{label}在两份留出汇总中均下降？{'是' if yes else '否'}。"
                     f"历史台湾 UCI 从 {rates[0]['baseline']:.2%} 变为 {rates[0]['selected']:.2%}，"
                     f"2019 特拉华 HMDA 从 {rates[1]['baseline']:.2%} 变为 {rates[1]['selected']:.2%}。")
    counts = comparison["delaware_hmda_2019"].get("female_denial_counts")
    if counts:
        lines.append(f"特拉华女性申请记录中共有 {counts[_BASE]['actual_denials']} 条实际拒绝记录，"
                     f"两种方案分别漏判 {counts[_BASE]['false_negatives']} 和 {counts[_SELECTED]['false_negatives']} 条。"
                     "台湾归档汇总记录了女性漏判率，所引原文没有列出女性实际违约记录数。")
    return lines
