"""Read-only cover projection for an automatic report bound to one signed conclusion."""

from hashlib import sha256
from html import escape
from math import isfinite
import re

from . import fairlearn_holdout_objective as holdout
from . import grouped_quality_adapter as grouped, method_registry as registry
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


def _conditional_quality(outcome):
    if outcome.get("scope") != "conditional_group_or_pearson":
        return []
    finding = (outcome.get("findings") or {}).get("conditional_quality")
    if type(finding) is not dict or finding.get("action_id") not in outcome.get("action_ids", []):
        return []
    field, dimension = finding.get("column"), finding.get("group_column")
    counts, method = finding.get("observed_counts"), finding.get("selected_method_id")
    if (type(field) is not str or not field or type(dimension) is not str or not dimension
            or type(counts) is not dict or set(counts) not in ({"zero"}, {"empty", "declared_missing"})
            or any(type(value) is not int or value < 0 for value in counts.values())):
        return []
    events = {"zero": "零值", "empty": "空白", "declared_missing": "声明缺失"}
    observed = "、".join(f"{label} {counts[event]} 条" for event, label in events.items() if event in counts)
    if method == registry.NUMERIC and not any(counts.values()):
        return [f"审计在 {field} 中记录了{observed}。条件未触发，工作台执行了 Pearson 相关分析。"]
    if method != grouped.TOOL_ID or not any(counts.values()):
        return []
    concentration, ungrouped = finding.get("concentration"), finding.get("ungrouped_counts")
    if (type(concentration) is not dict or type(ungrouped) is not dict
            or set(concentration) != set(counts) or set(ungrouped) != set(counts)):
        return []
    rows = [f"审计在 {field} 中记录了{observed}。条件触发，工作台按 {dimension} 执行了分组核查。"]
    for event, count in counts.items():
        if not count:
            continue
        entry, unassigned = concentration[event], ungrouped[event]
        affected = entry.get("affected_groups") if type(entry) is dict else None
        if (type(affected) is not int or type(unassigned) is not int
                or not 0 <= unassigned <= count or not 0 <= affected <= count - unassigned
                or entry.get("total") != count - unassigned):
            return []
        line = f"{events[event]}记录涉及 {affected} 个已记录分组，另有 {unassigned} 条缺少分组值。"
        top = entry.get("top_groups")
        if type(top) is list and 0 < len(top) <= min(5, affected):
            displayed = [group.get("count") if type(group) is dict else None for group in top]
            if all(type(value) is int and value > 0 for value in displayed):
                omitted = affected - len(displayed)
                remaining = count - unassigned - sum(displayed)
                if (omitted == 0 and remaining == 0) or (omitted > 0 and remaining >= omitted):
                    label = f"仅展示 {len(displayed)}/{affected} 个分组" if omitted else "各分组"
                    line += f"{label}的记录数为 " + "、".join(map(str, displayed)) + "。"
        rows.append(line)
    return rows


def _screening(finding):
    if not finding:
        return []
    lines = _pearson({"target": finding["target"], "overall": finding["candidates"]})
    common = finding.get("common_sample")
    if common:
        pairwise = _pearson({"target": finding["target"], "overall": finding["pairwise"]["candidates"]})
        if "n" in common:
            basis = "各字段已采用同一批行，直接沿用结果。" if common["status"] == "reused_identical_pairs" else "从原表重新计算共同完整行。"
            lines = [basis + f"共同配对 {common['n']} 行，排除 {common['excluded']} 行。", *lines,
                     "首轮各字段分别使用自己的完整配对。", *pairwise]
        else:
            lines = ["共同完整行比较尚未得到结果。以下为首轮各字段的配对。", *pairwise]
    winners = finding["winners"]
    if winners:
        labels = "、".join(winners)
        lines.insert(0, "本表 |Pearson r| 最大的数值列为 " + labels + ("（并列）。" if len(winners) > 1 else "。"))
    elif finding["provisional_leaders"]:
        lines.insert(0, "已保存数值比较，排名仍需核对资料或配对范围。")
    for row in finding["candidates"]:
        risks = row["risks"]
        if risks:
            labels = {"invalid_or_nonfinite_values": "含非法或非有限值", "possible_numeric_encoding": "可能是数字编码"}
            lines.append(row["predictor"] + "：" + "、".join(labels[risk] for risk in risks) + "。")
    if not finding["same_paired_rows"] and finding["comparison_basis"] == "each_complete_pairs":
        lines.append("按每列各自的完整配对比较，覆盖行可能不同。")
    return lines


def _findings(report, outcome):
    rows, quotes = [], []
    findings = outcome.get("findings") or {}
    method = findings.get("method_selection") or {}
    if method.get("basis") == "sample_linear_association" and method.get("statistic") == "pearson_r":
        rows.append("工作台根据课题中的样本线性关联目标，选择了 Pearson r。")
    conditional = _conditional_quality(outcome)
    rows.extend(conditional)
    rows.extend(_pearson(findings.get("pearson")))
    rows.extend(_screening(findings.get("pearson_screening")))
    new = findings.get("hmda_held_out")
    prior = findings.get("historical_uci")
    if type(new) is dict and type(prior) is dict:
        comparison = findings.get("holdout_comparison")
        if comparison:
            rows.extend(holdout.report_lines(comparison))
        else:
            baseline = new["native_scores"]["unmitigated"]
            selected = new["native_scores"][new["validation_selection"]["arm"]]
            old_before = prior["scores"]["unmitigated"]["balanced_accuracy"]
            old_after = prior["scores"][prior["selected_arm"]]["balanced_accuracy"]
            arm = new["validation_selection"]["arm"]
            rows.extend([
                f"2019 特拉华 HMDA 的 {new['rows']} 条留出记录衡量房贷拒绝。"
                f"以下均为重算的留出结果，按未缓解基线与验证集选定的方案（{arm}）列出。",
                f"平衡准确率由 {baseline['overall']['balanced_accuracy']:.6f} 变为 "
                f"{selected['overall']['balanced_accuracy']:.6f}。",
                f"组间最大误差率差距由 {baseline['equalized_odds_difference']:.6f} 变为 "
                f"{selected['equalized_odds_difference']:.6f}。",
            ])
            for group, label in (("female", "女性组"), ("male", "男性组")):
                rows.append(f"{label}漏判率由 {baseline['by_group'][group]['false_negative_rate']:.6f} 变为 "
                            f"{selected['by_group'][group]['false_negative_rate']:.6f}。")
            rows.extend([
                f"旧台湾 UCI 研究的 {prior['rows']} 条留出记录衡量信用卡次月违约。"
                f"归档的平衡准确率由 {old_before:.6f} 变为 {old_after:.6f}。",
                "跨数据可复用指标定义、预先冻结的选臂规则与分组核查步骤。"
                "换总体、目标或年份需要重新计算分母、误判率、漏判率、差距、平衡准确率和区间。",
            ])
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
    jobshop = findings.get("jobshop_availability")
    if jobshop:
        cite = jobshop["citation"]
        exact = _selection(report, actions=[jobshop["original_action_id"]], source_sha=cite["source_sha256"],
                           locator=cite["locator"], receipt_sha=cite["receipt_snapshot_sha256"], selection_id=cite["selection_id"])
        require(exact is not None and all(jobshop[key] in outcome["action_ids"] for key in ("schedule_action_id", "original_action_id")),
                "EVIDENCE_CHANGED", "The Job Shop answer must match the saved schedule and official job routes.")
        machine, ready = next(iter(jobshop["machine_available_at"].items()))
        rows.append(f"官方 OR-Tools 样例共有 {jobshop['operations']} 道工序，原最优工期为 {jobshop['baseline_makespan']}。")
        if jobshop["decision"] == "keep":
            rows.append(f"机器 {machine} 从时刻 {ready} 可用时，原排程满足约束，沿用工期 {jobshop['makespan']}，新增求解 0 次。")
        else:
            rows.append(f"机器 {machine} 从时刻 {ready} 可用时，原排程有 {len(jobshop['conflicts'])} 处冲突。"
                        f"一次 CP-SAT 重排认证新最优工期为 {jobshop['makespan']}。")
        quotes.append({**exact, "label": "OR-Tools 官方示例工序"})
    matbench = findings.get("matbench_original_fields")
    if matbench:
        cite = matbench["citation"]
        exact = _selection(report, actions=[cite["action_id"]], source_sha=cite["source_sha256"], locator=cite["locator"],
                           receipt_sha=cite["receipt_snapshot_sha256"], selection_id=cite["selection_id"])
        require(exact is not None and cite["action_id"] in outcome["action_ids"] and cite["score_action_id"] in outcome["action_ids"]
                and sha256(exact["text"].encode()).hexdigest() == cite["exact_text_sha256"], "EVIDENCE_CHANGED",
                "The literal Matbench conclusion must cite this saved score and exact source selection.")
        direction = {"maximum_held_out_overprediction": "高估", "maximum_held_out_underprediction": "低估"}.get(matbench.get("selection_basis"))
        fold = matbench.get("requested_fold")
        scope = (fold + " ") if fold else ""
        require(cite.get("requested_fold") == fold, "EVIDENCE_CHANGED", "The cited original must refer to the requested fold.")
        label = "最大留出误差" if direction is None else f"{scope}最大留出{direction}"
        rows.append(f"{label}所在行 {cite['row_id']} 对应 Citrine v3 原档 {cite['record_json_pointer']}，{_line(cite['locator'])}。")
        if direction is not None:
            rows.append(f"该行的预测值减实测值为 {matbench['signed_error_mpa']:+.6g} MPa。")
        for key, label in (("temperature", "温度字段"), ("yield_strength", "屈服强度字段")):
            if key in matbench["fields"]:
                saved = matbench["fields"][key]
                rows.append(f"原档{label}记录为 {saved['value']} {saved['unit']}。")
        quotes.append({**exact, "label": "匹配的 Citrine v3 原档"})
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
    grouped = {} if conditional else (findings.get("grouped_zeros") or {})
    fields = [rule["field"]] if rule and rule.get("field") in grouped else list(grouped)[:1]
    for field in fields:
        entry = grouped[field]
        line = f"{field} 的零值出现在 {entry['affected_groups']} 个已记录分组。"
        first = next(iter(entry.get("top_groups", [])), None)
        if first and first.get("recorded_labels"):
            line += ("其中分组 " + " / ".join(first["recorded_labels"]) + " 有 "
                     + str(first["count"]) + " 个零值。")
        rows.append(line)
    instrument = findings.get("group_record") or {}
    if instrument.get("lookup_count") == 1 and instrument.get("group_label"):
        rows.append(f"分组结果指向 {instrument['group_label']}，该组有 {instrument['basis']['zero_count']} 个零值。项目内再次检索 1 次。")
        if instrument.get("status") == "PRIVATE_RECORD_AMBIGUOUS":
            rows.append("查到多个匹配的仪器记录，仍需确认对应的原件。")
        if instrument.get("status") == "original_read":
            exact = _selection(report, actions=[instrument["evidence_action_id"]], source_sha=instrument["source_sha256"],
                               locator=instrument["locator"], selection_id="project-private-observed-record",
                               content=instrument["exact_text"].rstrip("\r\n"))
            require(exact is not None, "EVIDENCE_CHANGED", "The instrument record differs from the confirmed original observation.")
            if instrument.get("manual_selection"):
                rows.append("研究者确认了原检索中的候选，接续阶段沿用该次检索并读取原件 1 次。")
            quotes.append({**exact, "label": "按已观测分组核对的仪器记录"})
    objective = outcome.get("objective") or {}
    official = objective.get("original_evidence", [])[:1] if objective.get("dataset") == "uci_auto_mpg" else []
    original_refs = [(item, "官方目标定义原文") for item in official]
    private_passage = (outcome.get("private_passage") or {}).get("observation")
    if private_passage:
        original_refs.append((private_passage, "补充的项目私密原文"))
    for item in findings.get("uci_public_originals", []):
        label = "UCI 官方 CSV 原件" if item["citation"]["selection_id"].endswith("-original") else "UCI 官方发布与许可说明"
        original_refs.append((item, label))
    private_context = findings.get("uci_private_passage")
    if private_context:
        original_refs.append((private_context, "随附的项目私密方法资料"))
        rows.append("已核对随附方法资料的原文选区，并将它与公开表格计算的相关系数分别列出。")
    for item, label in original_refs:
        cite = item["citation"]
        exact = _selection(report, actions=[item["action_id"]], source_sha=cite["source_sha256"], locator=cite["locator"],
                           receipt_sha=cite["receipt_snapshot_sha256"], selection_id=cite["selection_id"])
        require(exact is not None and ("selection_sha256" not in item or sha256(exact["text"].encode()).hexdigest() == item["selection_sha256"]),
                "EVIDENCE_CHANGED", "The original citation differs from its saved selection.")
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
    resolution = value.get("original_resolution") or {}
    if resolution.get("code") in ("NO_EXACT_CITRINE_MATCH", "MULTIPLE_EXACT_CITRINE_MATCHES") and resolution.get("requested_fold"):
        row = resolution["row"]
        require(row["fold"] == resolution["requested_fold"], "EVIDENCE_CHANGED", "The unresolved row must belong to the requested fold.")
        error = row["published_prediction_mpa"] - row["yield_strength_mpa"]
        direction = "高估" if error > 0 else "低估"
        results.append(f"{resolution['requested_fold']} 内最大{direction}为 {row['row_id']}，预测值减实测值 {error:+.6g} MPa。")
        results.append("核准的 Citrine 归档记录未能唯一对应这一行，仍需原始出处。")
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
            **({"pdf_quote_limit": 3} if (outcome.get("findings") or {}).get("uci_private_passage") else {}),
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
