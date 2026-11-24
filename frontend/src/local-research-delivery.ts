import { el } from "./dom";

type Obj = Record<string, unknown>;
const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const names: Record<string, string> = {
  "report.pdf": "下载 PDF 报告", "research-result.json": "本轮研究结果 JSON", "report.md": "Markdown", "report.json": "报告 JSON", "input.json": "复现输入",
};
const kinds: Record<string, string> = {
  action_limit: "达到行动上限，已保存阶段报告。", partial_waiting: "仍需补充证据，已保存阶段报告。",
  checkpoint: "已保存阶段报告。", completed: "研究成果报告已交付。",
};

const shortNumber = (value: number): string => String(Number(value.toPrecision(5)));
const splitNames: Record<string, string> = { random_cv: "随机划分", group_cv: "按组划分" };
const pearsonReasons: Record<string, string> = {
  insufficient_pairs: "有效数值配对不足", constant_both: "两个字段均为常量", constant_predictor: "特征列为常量", constant_target: "目标列为常量",
};

function showStatistics(container: HTMLElement, findings: Obj): void {
  const pearson = object(findings.pearson), rows = Array.isArray(pearson.overall) ? pearson.overall.map(object) : [];
  for (const row of rows) {
    if (typeof row.predictor !== "string" || typeof pearson.target !== "string" || typeof row.n !== "number" || typeof row.excluded !== "number") continue;
    const estimate = typeof row.pearson_r === "number" ? "为 " + shortNumber(row.pearson_r)
      : "未定义（" + (pearsonReasons[String(row.reason)] ?? "未取得可计算的配对") + "）";
    container.append(el("p", "recipe-batch-observation", row.predictor + " 与 " + pearson.target + " 的样本 Pearson r " + estimate
      + "。有效配对 " + row.n + " 行，排除 " + row.excluded + " 行。"));
  }
  const rule = object(findings.source_protocol);
  if (rule.status === "evaluated" && rule.measure === "zero_count_over_all_rows" && typeof rule.field === "string"
      && typeof rule.zero_count === "number" && typeof rule.rows === "number" && rule.rows > 0 && typeof rule.threshold_percent === "number"
      && typeof rule.group_check_required === "boolean" && rule.source_action_id) {
    container.append(el("p", "recipe-batch-observation", rule.field + " 的零值占 " + rule.zero_count + " / " + rule.rows
      + "（" + (100 * rule.zero_count / rule.rows).toFixed(2) + "%）。按原方案 " + rule.threshold_percent + "% 的阈值，本轮"
      + (rule.group_check_required ? "需要" : "无需") + "分组核查。"));
  }
}

function showComparisons(container: HTMLElement, outcome: Obj): void {
  const checks = object(outcome.checks), objective = object(outcome.objective);
  const bounded = objective.scope === "captured_table" && objective.metric === "MAE" && objective.reference === "training_fold_mean";
  const answers = bounded ? object(objective.answers) : {};
  const relation: Record<string, string> = { lower: "低于", higher: "高于", equal: "等于" };
  for (const [key, label] of Object.entries(splitNames)) {
    const answer = object(answers[key]), score = object(checks[key]), compared = relation[String(answer.result)];
    if (compared && typeof answer.candidate_mae === "number" && typeof answer.reference_mae === "number" && typeof answer.n === "number" && answer.action_id) {
      container.append(el("p", "recipe-batch-observation", label + " · 在本表的 " + answer.n + " 行有效样本中，Ridge 平均绝对误差 "
        + shortNumber(answer.candidate_mae) + "，" + compared + "训练折均值基线 " + shortNumber(answer.reference_mae) + "。"));
    } else if (score.status === "computed" && typeof score.candidate_mae === "number" && typeof score.reference_mae === "number")
      container.append(el("p", "recipe-batch-observation", label + " · 平均绝对误差 "
        + shortNumber(score.candidate_mae) + "，训练折均值基线 " + shortNumber(score.reference_mae) + "。"));
  }
  if (bounded && objective.status === "answers_pending") {
    const missing = Array.isArray(objective.missing_checks) ? objective.missing_checks.map(key => splitNames[String(key)]).filter(Boolean) : [];
    if (objective.original_evidence_pending === true) missing.push("核对原件");
    if (missing.length) container.append(el("p", "detail-note", "仍待完成 · " + missing.join("、")));
  }
}

function showFindings(container: HTMLElement, receipt: Obj): void {
  const batch = object(receipt.batch), csv = object(object(receipt.selection).project_private_csv);
  if (typeof csv.file_name === "string" && typeof csv.sha256 === "string" && /^[a-f0-9]{64}$/.test(csv.sha256)) {
    const roles = object(csv.roles), features = Array.isArray(roles.features) ? roles.features.filter((name): name is string => typeof name === "string") : [];
    if (typeof roles.target === "string" && features.length)
      container.append(el("p", "recipe-batch-observation", "预测目标 " + roles.target + " · 特征 " + features.join("、")));
    const lookup = object(receipt.private_csv_oks);
    if (lookup.status === "recalled" && lookup.lookup_count === 1)
      container.append(el("p", "recipe-batch-observation", "已在项目私密知识库中检索到原表和配方。"));
    const link = el("a", "text-button", "下载本项目原始 CSV"); link.download = csv.file_name;
    link.href = "/api/local-workbench/research-start/" + encodeURIComponent(String(receipt.request_id)) + "/private-csv-original";
    container.append(link);
  }
  const privateSource = object(receipt.private_source ?? object(receipt.library).private_source), privateLocator = object(privateSource.locator);
  if (privateSource.lookup_count === 1 && privateLocator.kind === "text_lines" && typeof privateLocator.value === "string")
    container.append(el("p", "recipe-batch-observation", "项目私密知识库已召回第 " + privateLocator.value + " 行。"));
  const stop = object(batch.stop);
  if (Array.isArray(stop.missing_evidence)) {
    for (const gap of stop.missing_evidence) if (typeof gap === "string") container.append(el("p", "detail-note", "还需补充 · " + gap));
  }
  const outcome = object(batch.outcome), findings = object(outcome.findings), heading = object(findings.heading);
  if (typeof heading.text === "string" && typeof heading.section === "string" && object(heading.citation).source_sha256)
    container.append(el("p", "recipe-batch-observation", "已核对的原文标题 · " + heading.text));
  const paragraphGroup = object(object(findings.grouped_zeros).paragraph_count);
  const leaders = Array.isArray(paragraphGroup.top_groups) ? paragraphGroup.top_groups.map(object) : [];
  const leader = leaders[0];
  if (leader && Array.isArray(leader.recorded_labels) && leader.recorded_labels.every(value => typeof value === "string")
      && typeof leader.count === "number" && typeof paragraphGroup.total === "number" && paragraphGroup.total > 0)
    container.append(el("p", "recipe-batch-observation", "直接段落数为零的条目中，计数居首的分组 " + leader.recorded_labels.join(" / ")
      + " 占 " + String(leader.count) + " / " + String(paragraphGroup.total) + " 条（按原表分组）。"));
  showStatistics(container, findings);
  showComparisons(container, outcome);
  const sourceChecks = object(outcome.objective).original_evidence;
  if (object(receipt.library).entry_id === "uci-auto-mpg-ridge" && Array.isArray(sourceChecks)) {
    const official = sourceChecks.map(item => object(object(item).citation)).find(cite => cite.source_id === "uci-auto-mpg-names");
    const locator = object(official?.locator);
    if (locator.kind === "text_lines" && typeof locator.value === "string")
      container.append(el("p", "recipe-batch-observation", "已核对 UCI 数据集原始说明，第 " + locator.value + " 行。"));
  }
}

export function renderResearchDelivery(container: HTMLElement, receipt: Obj, activeProjectId: string, containsPrivateMaterial = false): boolean {
  container.replaceChildren(); container.hidden = true;
  const delivery = object(receipt.delivery), id = receipt.request_id;
  if (typeof id !== "string" || !/^[A-Za-z0-9_.:-]{1,160}$/.test(id) || !activeProjectId
      || receipt.project_id !== activeProjectId || delivery.project_id !== activeProjectId) return false;
  const status = delivery.status;
  if (!["pending", "available", "needs_review", "unavailable"].includes(String(status))) return false;
  container.hidden = false;
  const stage = object(object(receipt.batch).stop).code === "PRIVATE_CSV_INPUT_REQUIRED" ? "实验条件待补，已保存阶段报告。" : kinds[String(delivery.kind)];
  const caption = status === "available" ? stage ?? "已保存本次运行报告。"
    : status === "pending" ? "成果报告待生成。" : status === "needs_review" ? "原报告请求待核查。" : "当前报告未生成。";
  container.append(el("p", "detail-note", caption));
  const privateProject = containsPrivateMaterial || !!(receipt.private_source || object(receipt.library).private_source || object(receipt.selection).project_private_csv);
  if (privateProject) container.append(el("p", "detail-note", "本项目的成果文件可能包含私密资料引文。"));
  showFindings(container, receipt);
  const downloads = object(delivery.downloads), actions = el("div", "local-actions");
  for (const [file, title] of Object.entries(names)) {
    if (status !== "available" && file !== "research-result.json") continue;
    const path = "/api/local-workbench/research-delivery/" + encodeURIComponent(id) + "/" + file;
    if (downloads[file] !== path && downloads[file] !== "/api/local-workbench/research-delivery/" + id + "/" + file) continue;
    const link = el("a", "text-button", file === "input.json" && privateProject ? "复现输入（含项目私密原件）" : title); link.href = path; link.download = file; actions.append(link);
  }
  if (actions.childElementCount) container.append(actions);
  return delivery.resumable === true && status !== "available";
}
