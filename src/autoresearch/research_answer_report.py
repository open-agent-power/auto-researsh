"""Read-only cover projection for an automatic report bound to one signed conclusion."""

from hashlib import sha256
from html import escape
from math import isfinite
import re

from .contracts import canonical
from .research_project import require


PROFILE = "research-answer-v1"
_STATUS = {"completed": "已核对登记的课题问题", "checkpoint": "已保存阶段研究结果",
           "partial_waiting": "等待补充资料，已保存阶段结果", "action_limit": "已保存获准步数内的阶段结果"}
_CHECKS = {"random_cv": "随机划分留出", "group_cv": "留组验证", "negative_control": "折内置换负对照"}
_PEARSON_REASONS = {"insufficient_pairs": "有效数值配对不足", "constant_both": "两个字段在可用样本中均为常量",
                    "constant_predictor": "比较字段在可用样本中为常量", "constant_target": "目标字段在可用样本中为常量"}


def _number(value):
    if type(value) is int:
        return str(value)
    return f"{value:.9g}" if type(value) is float and isfinite(value) else "未计算"


def _line(locator):
    if locator.get("kind") == "text_lines":
        return "第 " + str(locator["value"]) + " 行"
    return str(locator.get("kind", "")) + " " + str(locator.get("value", ""))


def _selection(report, *, actions, source_sha, locator, receipt_sha=None, selection_id=None, content=None):
    matches = []
    for event in report["action_results"]:
        if event["status"] != "completed" or event["action_id"] not in actions:
            continue
        result = (event.get("tool_result") or {}).get("result") or {}
        if receipt_sha is not None and result.get("receipt_snapshot_sha256") != receipt_sha:
            continue
        for selected in result.get("selections", []):
            source = selected.get("source", {})
            text = (selected.get("extraction") or {}).get("text")
            if (source.get("sha256") != source_sha or selected.get("locator") != locator or not text
                    or selection_id is not None and selected.get("id") != selection_id
                    or content is not None and text.rstrip("\r\n") != content):
                continue
            matches.append({"text": text, "source": source, "locator": locator})
    return matches[0] if len(matches) == 1 else None


def _prediction(outcome):
    if type(outcome.get("checks")) is not dict:
        return []
    target = outcome.get("scope") or {}
    label = str(target.get("target") or "目标字段待证")
    if target.get("target_unit") is not None:
        label += "，单位 " + str(target["target_unit"])
    lines = ["预测目标 " + label + "。"]
    for key, label in _CHECKS.items():
        row = outcome["checks"].get(key)
        if row is None:
            continue
        if row.get("status") != "computed":
            lines.append(label + "未得到可用比较。" + str(row.get("reason") or ""))
            continue
        counts = "可比较 " + _number(row.get("n")) + " 行，排除 " + _number(row.get("excluded")) + " 行。"
        if key == "negative_control":
            retained = "支持" if row.get("alignment_supported") is True else "未见支持" if row.get("alignment_supported") is False else "未形成判断"
            lines.append(label + "对保存配对的支持状态为" + retained + "。置换误差中位数 "
                         + _number(row.get("permutation_median")) + "。" + counts)
        else:
            lines.append(label + "的平均绝对误差（MAE）为 " + _number(row.get("candidate_mae"))
                         + "，训练折均值基线为 " + _number(row.get("reference_mae")) + "。" + counts)
    return lines


def _pearson(finding):
    if not finding:
        return []
    lines = []
    for row in finding["overall"]:
        counts = f"有效配对 {row['n']} 行，排除 {row['excluded']} 行。"
        pair = f"{row['predictor']} 与 {finding['target']} 的样本 Pearson r"
        if row["pearson_r"] is None:
            reason = _PEARSON_REASONS.get(row["reason"], row["reason"] or "未记录原因")
            lines.append(f"{pair} 无法计算（{reason}）。{counts}")
        else:
            lines.append(f"{pair} 为 {_number(row['pearson_r'])}。{counts}")
    return lines


def _findings(report, outcome):
    rows, quotes = [], []
    findings = outcome.get("findings") or {}
    rows.extend(_pearson(findings.get("pearson")))
    new = findings.get("hmda_held_out")
    prior = findings.get("historical_uci")
    if type(new) is dict and type(prior) is dict:
        baseline = new["native_scores"]["unmitigated"]
        selected = new["native_scores"][new["validation_selection"]["arm"]]
        old_before = prior["scores"]["unmitigated"]["balanced_accuracy"]
        old_after = prior["scores"][prior["selected_arm"]]["balanced_accuracy"]
        rows.extend([f"旧台湾 UCI 研究的 {prior['rows']} 条留出记录衡量信用卡次月违约。归档的平衡准确率由 {old_before:.6f} 变为 {old_after:.6f}。",
                     f"2019 特拉华 HMDA 的 {new['rows']} 条留出记录衡量房贷拒绝。重算的组间最大误差率差距由 "
                     f"{baseline['equalized_odds_difference']:.6f} 变为 {selected['equalized_odds_difference']:.6f}。",
                     f"女性组漏判率由 {baseline['by_group']['female']['false_negative_rate']:.6f} 变为 "
                     f"{selected['by_group']['female']['false_negative_rate']:.6f}。",
                     "跨数据可复用指标定义、预先冻结的选臂规则与分组核查步骤。换总体、目标或年份需要重新计算分母、误判率、漏判率、差距、平衡准确率和区间。"])
        for label, key in (("Delaware HMDA 验证选臂原文", "hmda-criteria"), ("历史台湾 UCI 留出汇总", "uci-baseline-summary")):
            cite = next(ref for ref in findings["originals"] if ref["selection_id"] == key)
            exact = _selection(report, actions=outcome["action_ids"], source_sha=cite["source_sha256"], locator=cite["locator"],
                               receipt_sha=cite["receipt_snapshot_sha256"], selection_id=key)
            require(exact is not None, "EVIDENCE_CHANGED", "The aggregate conclusion must cite both saved originals.")
            quotes.append({**exact, "label": label})
    heading = findings.get("heading")
    if heading:
        cite = heading["citation"]
        exact = _selection(report, actions=outcome["action_ids"], source_sha=cite["source_sha256"], locator=cite["locator"],
                           receipt_sha=cite["receipt_snapshot_sha256"], selection_id=cite["selection_id"], content=heading["text"])
        require(exact is not None, "EVIDENCE_CHANGED", "The conclusion's heading does not match one saved original selection.")
        rows.append("条文 § " + heading["section"] + " 的归档标题为「" + heading["text"] + "」。")
        quotes.append({**exact, "label": "公开归档标题"})
    rule = findings.get("source_protocol")
    if rule and rule.get("status") == "evaluated" and rule.get("measure") == "zero_count_over_all_rows":
        exact = _selection(report, actions=[rule["source_action_id"]], source_sha=rule["source_sha256"], locator=rule["locator"])
        require(exact is not None, "EVIDENCE_CHANGED", "The conclusion's protocol does not match one saved original selection.")
        zeros, total = rule["zero_count"], rule["rows"]
        require(type(zeros) is int and type(total) is int and 0 <= zeros <= total and total > 0,
                "EVIDENCE_CHANGED", "Invalid original denominator in the saved protocol result.")
        rows.append(f"{rule['field']} 有 {zeros}/{total} 个零值（约占全部记录 {100 * zeros / total:.2f}%）。"
                    + "原方案阈值为 " + _number(rule["threshold_percent"]) + "%，"
                    + ("超过阈值，触发分组核查。" if rule["group_check_required"] is True else "未超过阈值，未触发分组核查。"))
        quotes.append({**exact, "label": "项目内方案原文"})
    elif type(findings.get("rows")) is int:
        total = findings["rows"]
        counts = findings.get("numeric_zero_counts") or {}
        if counts:
            data = "、".join(f"{field} {count}/{total}" for field, count in list(counts.items())[:3])
            rows.append(f"核对了 {total} 条记录。零值计数按全部记录计算，{data}。")
        else:
            rows.append(f"核对了 {total} 条记录。")
    grouped = findings.get("grouped_zeros") or {}
    fields = [rule["field"]] if rule and rule.get("field") in grouped else list(grouped)[:1]
    for field in fields:
        entry = grouped[field]
        line = f"{field} 的零值出现在 {entry['affected_groups']} 个已记录分组。"
        first = next(iter(entry.get("top_groups", [])), None)
        if first and first.get("recorded_labels"):
            line += ("其中分组 " + " / ".join(first["recorded_labels"]) + " 有 "
                     + str(first["count"]) + " 个零值。")
        rows.append(line)
    objective = outcome.get("objective") or {}
    official = objective.get("original_evidence", [])[:1] if objective.get("dataset") == "uci_auto_mpg" else []
    original_refs = [(item, "官方目标定义原文") for item in official]
    private_passage = (outcome.get("private_passage") or {}).get("observation")
    if private_passage:
        original_refs.append((private_passage, "补充的项目私密原文"))
    for item, label in original_refs:
        cite = item["citation"]
        exact = _selection(report, actions=[item["action_id"]], source_sha=cite["source_sha256"], locator=cite["locator"],
                           receipt_sha=cite["receipt_snapshot_sha256"], selection_id=cite["selection_id"])
        require(exact is not None, "EVIDENCE_CHANGED", "The prediction conclusion cites a selection different from its saved original.")
        quotes.append({**exact, "label": label})
    return rows, quotes


def _bound_original(report, conclusion):
    locator = conclusion.get("original_resolution") or {}
    original, selection = locator.get("original"), locator.get("selection")
    if not original or not selection:
        return None
    actions = [step["action_id"] for step in conclusion["steps"] if step["status"] == "completed" and step.get("action_id")]
    found = _selection(report, actions=actions, source_sha=original["sha256"], locator=selection["locator"],
                       selection_id=selection.get("id"))
    return {**found, "label": "已核对的归档原文"} if found else None


def _read_original(report, conclusion):
    ids = {step["action_id"] for step in conclusion["steps"] if step["status"] == "completed"
           and step.get("method_id") in {"research.source-selection", "p02.source-mapping-check"}}
    for event in report["action_results"]:
        if event["status"] != "completed" or event["action_id"] not in ids:
            continue
        for item in event["tool_result"]["result"].get("selections", []):
            if item.get("extraction", {}).get("text"):
                return {"label": "本阶段读取的原文选区", "text": item["extraction"]["text"],
                        "source": item["source"], "locator": item["locator"]}
    return None


def cover(report, signed, *, private):
    value, digest = signed["value"], signed["sha256"]
    require(sha256(canonical(value).encode("utf-8")).hexdigest() == digest
            and value["project_id"] == report["project_id"] and value["snapshot_ref"] == report["project_snapshot_ref"],
            "EVIDENCE_CHANGED", "The original conclusion does not bind this report snapshot.")
    outcome = value.get("outcome") or {}
    results, quotes = _findings(report, outcome)
    results.extend(_prediction(outcome))
    if not quotes and (original := _bound_original(report, value) or _read_original(report, value)) is not None:
        quotes.append(original)
    budget, use = report["project"]["budget"], value["usage"]
    actual = "本阶段实际用了 " + _number(use.get("local_tool_calls")) + " 次本地工具和 " + _number(use.get("evidence_reads")) + " 次原件读取。"
    limits = [f"{_number(budget[key])} 次{label}" for key, label in (("local_tool_call_limit", "本地工具"), ("evidence_read_limit", "原件读取"))
              if type(budget.get(key)) is int]
    if limits:
        actual += "项目上限为 " + "和 ".join(limits) + "。"
    if "fit_attempts" in outcome:
        actual += "项目拟合累计 " + _number(outcome["fit_attempts"]) + " / " + _number(budget.get("fit_limit")) + " 次。"
    missing = list(dict.fromkeys([*(value["stop"].get("missing_evidence") or []), *value["remaining_questions"]]))
    limitations = list(outcome.get("limitations", []))
    if (outcome.get("findings") or {}).get("pearson", {}).get("overall"):
        limitations.insert(0, "Pearson r 描述这批有效配对的线性关联，因果关系仍待独立证据。")
    stage = {"request_id": value["request_id"], "kind": value["kind"], "status": value["batch_status"],
             "stop": value["stop"], "remaining_questions": missing, "result_sha256": digest}
    return {"question": report["project"]["registration"]["goal"], "private": private, "outcome": _STATUS[value["kind"]],
            "results": results, "quotes": quotes, "budget": actual, "missing": missing,
            "limitations": limitations, "sha256": digest, "stage": stage}


def citation(quote):
    src = quote["source"]
    return quote["label"] + "（" + _line(quote["locator"]) + "，原件 SHA-256 " + src["sha256"] + "）"


def markdown(view):
    # Never interpret original lines as Markdown or HTML.
    def text(value):
        return re.sub(r"([\\`*_\[\]{}])", r"\\\1", escape(str(value))).replace("\n", " ")

    lines = ["# 研究答案", "", text(view["question"]), ""]
    if view["private"]:
        lines += ["**项目内成果，含私密资料。**", ""]
    lines += [text(view["outcome"]), ""]
    for line in view["results"]:
        lines.extend([text(line), ""])
    for quote in view["quotes"]:
        lines.extend(["### " + text(citation(quote)), ""])
        url = quote["source"].get("url", "")
        if re.fullmatch(r"https://[^\s<>]+", url):
            lines.extend(["<" + url + ">", ""])
        raw = quote["text"]
        if len(raw) > 3000:
            raw = raw[:3000]
            truncated = True
        else:
            truncated = False
        fence = "`" * max(3, max((len(run) + 1 for run in re.findall(r"`+", raw)), default=0))
        lines.extend([fence + "text\n" + raw + ("" if raw.endswith("\n") else "\n") + fence, ""])
        if truncated:
            lines.extend(["原文节选。完整选区保存在报告 JSON。", ""])
    lines += ["## 用量与待证项", "", text(view["budget"]), ""]
    lines.extend("- " + text(item) for item in view["missing"])
    lines.append("")
    for limit in view["limitations"]:
        lines.extend([text(limit), ""])
    lines.extend(["结论 SHA-256 `" + view["sha256"] + "`", ""])
    return lines
