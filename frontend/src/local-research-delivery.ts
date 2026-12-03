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
const conditionLabels: Record<string, string> = { empty: "空值", declared_missing: "标记缺失值", zero: "零值" };

function showStatistics(container: HTMLElement, findings: Obj, stopCode: unknown): void {
  const conditional = object(findings.conditional_quality);
  const counts = object(conditional.observed_counts), concentration = object(conditional.concentration);
  const ungrouped = object(conditional.ungrouped_counts);
  if (typeof conditional.column === "string" && typeof conditional.group_column === "string" && typeof conditional.action_id === "string") {
    const grouped = conditional.selected_method_id === "data.grouped-quality-profile";
    const pearsonSelected = conditional.selected_method_id === "data.numeric-association";
    const observations: string[] = [];
    for (const [kind, label] of Object.entries(conditionLabels)) {
      const count = counts[kind], detail = object(concentration[kind]), groups = detail.affected_groups;
      if (typeof count !== "number" || !Number.isSafeInteger(count) || count < 0) continue;
      let display = label + " " + count + " 个";
      if (grouped && count > 0 && typeof groups === "number" && Number.isSafeInteger(groups) && groups > 0) {
        display += "，涉及 " + groups + " 个分组";
        const saved = Array.isArray(detail.top_groups) ? detail.top_groups.map(row => object(row).count) : [];
        if (saved.length && saved.length <= groups && saved.every((value): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0)
            && saved.reduce((total, value) => total + value, 0) <= count)
          display += "（" + (saved.length < groups ? "前 " + saved.length + " 组" : "各组") + "计数 " + saved.join("、") + "）";
      }
      const unassigned = ungrouped[kind];
      if (grouped && typeof unassigned === "number" && Number.isSafeInteger(unassigned) && unassigned > 0 && unassigned <= count)
        display += "，其中 " + unassigned + " 条缺少分组值";
      observations.push(display);
    }
    if (observations.length && (grouped || pearsonSelected))
      container.append(el("p", "recipe-batch-observation", "审计记录 " + conditional.column + " 的" + observations.join("、")
        + (grouped ? "。按 " + conditional.group_column + " 核查分布。" : "。按课题条件计算 Pearson 相关。")));
  }
  const pearson = object(findings.pearson), rows = Array.isArray(pearson.overall) ? pearson.overall.map(object) : [];
  for (const row of rows) {
    if (typeof row.predictor !== "string" || typeof pearson.target !== "string" || typeof row.n !== "number" || typeof row.excluded !== "number") continue;
    const estimate = typeof row.pearson_r === "number" ? "为 " + shortNumber(row.pearson_r)
      : "未定义（" + (pearsonReasons[String(row.reason)] ?? "未取得可计算的配对") + "）";
    container.append(el("p", "recipe-batch-observation", row.predictor + " 与 " + pearson.target + " 的样本 Pearson r " + estimate
      + "。有效配对 " + row.n + " 行，排除 " + row.excluded + " 行。"));
  }
  const citedTable = object(pearson.citation);
  const autoMpgArchive = "https://archive.ics.uci.edu/static/public/9/auto+mpg.zip";
  if (rows.length && citedTable.url === autoMpgArchive) {
    const original = el("a", "text-button", "打开资料包登记的 UCI 原件");
    original.href = autoMpgArchive;
    original.target = "_blank";
    original.rel = "noopener noreferrer";
    container.append(original);
  }
  const threshold = object(findings.zero_threshold);
  if (typeof threshold.field === "string" && typeof threshold.group_column === "string" && typeof threshold.zero_count === "number"
      && typeof threshold.rows === "number" && threshold.rows > 0 && typeof threshold.observed_percent === "number"
      && typeof threshold.threshold_percent === "number" && typeof threshold.exceeds === "boolean" && typeof threshold.grouped === "boolean"
      && threshold.audit_action_id && threshold.source_action_id) {
    container.append(el("p", "recipe-batch-observation", threshold.field + " 的零值为 " + String(threshold.zero_count) + " / " + String(threshold.rows)
      + "（" + shortNumber(threshold.observed_percent) + "%），" + (threshold.exceeds ? "超过" : "未超过") + "原方案 " + shortNumber(threshold.threshold_percent) + "% 的阈值。"));
    if (threshold.grouped && threshold.group_action_id && typeof threshold.group_count === "number")
      container.append(el("p", "recipe-batch-observation", "已按 " + threshold.group_column + " 核对 " + String(threshold.group_count) + " 个分组。"
        + (typeof threshold.unassigned_zero_count === "number" && threshold.unassigned_zero_count > 0 ? "其中 " + String(threshold.unassigned_zero_count) + " 个零值缺少组别。" : "")));
    else if (threshold.exceeds && !threshold.grouped && threshold.group_column_present === false)
      container.append(el("p", "recipe-batch-observation", "已超过阈值，仍需补充 " + threshold.group_column + " 的分组记录。"));
    else if (threshold.exceeds && !threshold.grouped && threshold.pending_method === "data.grouped-quality-profile"
      && ["ACTION_LIMIT", "NOT_AUTHORIZED", "BUDGET_EXHAUSTED"].includes(String(stopCode)))
      container.append(el("p", "recipe-batch-observation", (stopCode === "NOT_AUTHORIZED" ? "本次授权未包含分组工具" : "本次额度已用尽")
        + "，尚未按 " + threshold.group_column + " 分组。"));
    else if (!threshold.exceeds && !threshold.grouped)
      container.append(el("p", "recipe-batch-observation", "按原方案，本轮无需按 " + threshold.group_column + " 分组。"));
    return;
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

function showGroupOriginal(container: HTMLElement, receipt: Obj, findings: Obj): void {
  const record = object(findings.group_record);
  if (record.scope !== "original_project_collection" || (record.lookup_count !== 0 && record.lookup_count !== 1)) return;
  const basis = object(record.basis), threshold = object(findings.zero_threshold);
  if (typeof record.group_label === "string" && typeof basis.zero_count === "number" && typeof threshold.group_column === "string")
    container.append(el("p", "recipe-batch-observation", threshold.group_column + " 中零值最多的组是 " + record.group_label + "，共 " + String(basis.zero_count) + " 个零值。"));
  const messages: Record<string, string> = {
    not_required: "本轮未超过原方案阈值，无需再查组别原件。", group_evidence_incomplete: "需先补齐分组证据，才能查对应原件。",
    PRIVATE_RECORD_GROUP_TIE: "零值最多的组并列，尚未确定要核对哪一组原件。",
    PRIVATE_RECORD_GROUP_COORDINATE_REQUIRED: "需要能定位原始记录的组别标识。",
    PRIVATE_FOLLOWUP_NOT_AUTHORIZED: "本次预算未授权再检索项目原件。", PRIVATE_RECORD_COLLECTION_REQUIRED: "需要本项目已保存的对应原始记录。",
    PRIVATE_RECORD_AMBIGUOUS: "项目内有多个符合该组别的原始记录，尚待确认。", PRIVATE_RECORD_NOT_FOUND: "在本项目已保存的原件中未找到可核对的对应记录。",
    PRIVATE_FOLLOWUP_LOOKUP_UNKNOWN: "原查找请求的结果尚待核对。",
  };
  if (record.lookup_count === 1) {
    const lookup = el("p", "detail-note", "已根据实际分组结果再次检索本项目原件 1 次。");
    if (typeof record.query === "string" && record.query) lookup.append(document.createTextNode(" 检索式 "), el("code", "private-source-digest", record.query));
    container.append(lookup);
  }
  if (object(record.manual_selection).new_lookups === 0 && record.evidence_action_id)
    container.append(el("p", "detail-note", "研究者已从原候选中确认这份记录。本次继续读取原件 1 次，沿用上次检索结果。"));
  if (messages[String(record.status)]) container.append(el("p", "recipe-batch-observation", messages[String(record.status)]));
  const where = object(record.locator), parentId = receipt.command === "research_supply" ? receipt.adaptive_request_id : receipt.request_id;
  if (record.status !== "original_read" || !record.evidence_action_id || typeof record.exact_text !== "string" || !record.exact_text.trim()
      || where.kind !== "text_lines" || typeof where.value !== "string" || typeof record.source_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(record.source_sha256)) return;
  container.append(el("p", "recipe-batch-observation", "已核对原始记录第 " + where.value + " 行。"), el("pre", "project-source-text", record.exact_text));
  if (typeof parentId === "string" && /^[A-Za-z0-9_.:-]{1,160}$/.test(parentId)) {
    const link = el("a", "text-button", "下载这条记录所属的原件"); link.download = "";
    link.href = "/api/local-workbench/research-start/" + encodeURIComponent(parentId) + "/private-original/" + record.source_sha256; container.append(link);
  }
}

function showScreening(container: HTMLElement, findings: Obj): void {
  const screen = object(findings.pearson_screening);
  if (typeof screen.target !== "string" || !Array.isArray(screen.candidates)) return;
  const winners = Array.isArray(screen.winners) ? screen.winners.filter((name): name is string => typeof name === "string") : [];
  if (winners.length) container.append(el("p", "recipe-batch-observation", winners.length === 1
    ? "与 " + screen.target + " 的样本线性关联最强的是 " + winners[0] + "。"
    : "与 " + screen.target + " 的样本线性关联并列居首的字段为 " + winners.join("、") + "。"));
  const addRows = (values: unknown[]) => {
    const rows = el("ul", "recipe-batch-evidence");
    for (const value of values) {
      const row = object(value);
      if (typeof row.predictor !== "string" || typeof row.n !== "number") continue;
      const valueText = typeof row.pearson_r === "number" ? "r = " + shortNumber(row.pearson_r)
        : pearsonReasons[String(row.reason)] ?? "相关系数未定义";
      rows.append(el("li", "", row.predictor + " · " + valueText + " · 有效配对 " + row.n + " 行"));
    }
    if (rows.childElementCount) container.append(rows);
  };
  const common = object(screen.common_sample), pairwise = object(screen.pairwise);
  if (typeof common.n === "number") {
    const basis = common.status === "reused_identical_pairs" ? "各字段使用同一批行，沿用首轮" : "已在共同完整行重新计算";
    container.append(el("p", "detail-note", basis + " · " + common.n + " 行 · 排除 " + String(common.excluded) + " 行"));
  } else if (common.status) {
    container.append(el("p", "detail-note", "共同完整行比较尚未完成。"));
  }
  addRows(screen.candidates);
  if (common.status && common.status !== "reused_identical_pairs" && Array.isArray(pairwise.candidates)) {
    container.append(el("p", "detail-note", "首轮按各字段的完整配对计算。"));
    addRows(pairwise.candidates);
  }
  if (!common.status && screen.same_paired_rows === false) container.append(el("p", "detail-note", "不同字段的完整配对覆盖不同原表行。"));
}

function showDiscoveredDataset(container: HTMLElement, receipt: Obj, findings: Obj): void {
  const library = object(receipt.library);
  const refs = Array.isArray(findings.uci_public_originals)
    ? findings.uci_public_originals.map(row => object(object(row).citation)) : [];
  if (library.provider !== "uci-energy-directory" && !refs.length) return;
  const source = object(library.source), directory = object(library.directory);
  if (typeof source.title === "string" && typeof source.dataset_id === "number" && typeof source.rows === "number") {
    container.append(el("p", "recipe-batch-observation", "从公开目录选中 " + source.title + "，原表 " + source.rows + " 行。"
      + (typeof directory.candidate_count === "number" ? "检索目录中的 " + directory.candidate_count + " 项。" : "")));
  }
  const method = object(findings.method_selection);
  if (method.method_id === "data.numeric-association" && method.basis === "sample_linear_association" && method.action_id)
    container.append(el("p", "detail-note", "按课题选择 Pearson 系数，衡量两项测量在原表样本中的线性关联。"));
  const columns = Array.isArray(source.columns) ? source.columns.map(object).filter(col => typeof col.source_name === "string" && typeof col.description === "string") : [];
  if (columns.length) container.append(el("p", "detail-note", "出版说明的字段为 "
    + columns.map(col => String(col.source_name) + " " + String(col.description)).join("、") + "。"));
  const sources = el("div", "local-actions");
  for (const [declared, name, prefix] of [[source.publication_url, "打开 UCI 出版说明", "https://archive.ics.uci.edu/dataset/"],
    [source.csv_url, "下载 UCI 官方原表", "https://archive.ics.uci.edu/static/public/"]]) {
    const value = declared ?? refs.find(ref => typeof ref.url === "string" && ref.url.startsWith(String(prefix)))?.url;
    if (typeof value !== "string" || !value.startsWith(String(prefix))) continue;
    const anchor = el("a", "text-button", String(name));
    anchor.href = value; anchor.target = "_blank"; anchor.rel = "noopener noreferrer";
    sources.append(anchor);
  }
  const passage = object(findings.uci_private_passage), citation = object(passage.citation);
  if (!receipt.private_source && citation.source_id === "project-private-note") {
    const link = savedOriginalLink(receipt, passage.action_id, citation.source_id, "下载本次核对的项目私密原件");
    if (link) sources.append(link);
  }
  if (sources.childElementCount) container.append(sources);
}

function savedOriginalLink(receipt: Obj, action: unknown, source: unknown, label: string): HTMLAnchorElement | null {
  const batch = receipt.batch_request_id;
  const identity = /^[a-zA-Z0-9_.:-]{1,160}$/;
  if (typeof batch !== "string" || typeof action !== "string" || typeof source !== "string"
      || !identity.test(batch) || !identity.test(action) || !identity.test(source)) return null;
  const link = el("a", "text-button", label);
  link.href = "/api/local-workbench/recipe-batch/" + encodeURIComponent(batch)
    + "/originals/" + encodeURIComponent(action) + "/" + encodeURIComponent(source);
  link.download = "";
  return link;
}

function showHoldoutComparison(container: HTMLElement, findings: Obj, receipt: Obj): void {
  const comparison = object(findings.holdout_comparison);
  if (!Object.keys(comparison).length) return;
  for (const [key, label] of [["historical_taiwan_uci", "台湾信用违约"], ["delaware_hmda_2019", "2019 特拉华房贷拒绝"]]) {
    const cohort = object(comparison[key]), metrics = object(cohort.metrics), statements: string[] = [];
    for (const [id, name] of [["equalized_odds_difference", "组间最大误差率差距"], ["female_false_negative_rate", "女性漏判率"]]) {
      const metric = object(metrics[id]);
      if (typeof metric.baseline !== "number" || typeof metric.selected !== "number") continue;
      statements.push(name + "从 " + (100 * metric.baseline).toFixed(2) + "% 变为 " + (100 * metric.selected).toFixed(2) + "%");
    }
    if (statements.length && typeof cohort.rows === "number")
      container.append(el("p", "recipe-batch-observation", label + "（留出 " + cohort.rows + " 条）。" + statements.join("，") + "。"));
  }
  const citations = Array.isArray(findings.originals) ? findings.originals.map(object) : [];
  const steps = Array.isArray(object(receipt.batch).steps) ? (object(receipt.batch).steps as unknown[]).map(object) : [];
  const sourceAction = steps.find(step => step.method_id === "research.source-selection" && step.status === "completed");
  const child = object(object(object(sourceAction?.parent).result).child);
  const originals = el("div", "local-actions");
  for (const [source, label] of [["hmda-validation", "下载 HMDA 验证汇总原件"], ["uci-credit-historical", "下载台湾旧研究汇总原件"]]) {
    if (!citations.some(ref => ref.source_id === source && typeof ref.source_sha256 === "string")) continue;
    const link = savedOriginalLink(receipt, child.id, source, label);
    if (link) originals.append(link);
  }
  if (originals.childElementCount) container.append(originals);
}

export function renderResearchFindings(container: HTMLElement, receipt: Obj): void {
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
  if (privateSource.lookup_count === 1 && privateLocator.kind === "pdf_page" && typeof privateLocator.value === "string")
    container.append(el("p", "recipe-batch-observation", "项目私密知识库已召回 PDF 原文，页码 " + privateLocator.value + "。"));
  const documents = privateSource.schema_version === "project-private-document-collection-v1" && Array.isArray(privateSource.documents)
    ? privateSource.documents.map(object).filter(doc => typeof doc.file_name === "string" && /^[a-f0-9]{64}$/.test(String(doc.sha256))) : [];
  if (documents.length) {
    const originals = el("details", "local-advanced"); originals.append(el("summary", "", "本项目的 " + String(documents.length) + " 份私密原件"));
    for (const doc of documents) {
      const link = el("a", "text-button", "下载 " + String(doc.file_name)); link.download = String(doc.file_name);
      link.href = "/api/local-workbench/research-start/" + encodeURIComponent(String(receipt.request_id)) + "/private-original/" + String(doc.sha256); originals.append(link);
    }
    container.append(originals);
    if (privateSource.status === "selected" && typeof privateSource.file_name === "string")
      container.append(el("p", "recipe-batch-observation", "已选原件 · " + privateSource.file_name));
  } else if (typeof privateSource.file_name === "string" && typeof privateSource.sha256 === "string" && /^[a-f0-9]{64}$/.test(privateSource.sha256)) {
    const link = el("a", "text-button", "下载本项目私密原件"); link.download = privateSource.file_name;
    link.href = "/api/local-workbench/research-start/" + encodeURIComponent(String(receipt.request_id)) + "/private-original"; container.append(link);
  }
  const choice = object(privateSource.automatic_selection);
  if (privateSource.status === "waiting" && (choice.code === "PROJECT_PRIVATE_NO_MATCH" || choice.code === "PROJECT_PRIVATE_AMBIGUOUS")) {
    const pdf = /\.pdf$/i.test(String(privateSource.file_name ?? ""));
    const reason = pdf && choice.code === "PROJECT_PRIVATE_NO_MATCH" && choice.candidate_count === 0 ? "原件没有符合上限的可检索文本页。未执行 OCR。"
      : choice.code === "PROJECT_PRIVATE_AMBIGUOUS" ? pdf ? "PDF 中有多个相符页，请核对原件并确认页码。" : "私密知识库中有多个相符段落。"
      : "私密知识库未找到可确认的相关段落。";
    container.append(el("p", "recipe-batch-observation", reason + (typeof choice.candidate_count === "number" ? "已检索 " + String(choice.candidate_count) + (pdf ? " 个候选页。" : " 个候选段落。") : "")));
    if (typeof privateSource.sha256 === "string") {
      const details = el("details", "local-advanced"); details.append(el("summary", "", "核对私密原件指纹"), el("code", "private-source-digest", privateSource.sha256)); container.append(details);
    }
  }
  const declared = object(receipt.private_passage), confirmed = object(declared.locator);
  if (typeof confirmed.value === "string" && ["text_lines", "pdf_page"].includes(String(confirmed.kind)))
    container.append(el("p", "recipe-batch-observation", "本项目已确认原件" + (confirmed.kind === "pdf_page" ? "页码" : "行号") + " " + confirmed.value + "。"));
  if (typeof declared.file_name === "string" && typeof receipt.expected_source_sha256 === "string" && receipt.expected_source_sha256 !== declared.sha256)
    container.append(el("p", "recipe-batch-observation", "已确认原件 · " + declared.file_name));
  const stop = object(batch.stop);
  if (Array.isArray(stop.missing_evidence)) {
    for (const gap of stop.missing_evidence) if (typeof gap === "string") container.append(el("p", "detail-note", "还需补充 · " + gap));
  }
  const outcome = object(batch.outcome), findings = object(outcome.findings), heading = object(findings.heading);
  const resolution = object(batch.original_resolution), resolvedRow = object(resolution.row);
  if (["NO_EXACT_CITRINE_MATCH", "MULTIPLE_EXACT_CITRINE_MATCHES"].includes(String(resolution.code))
      && typeof resolution.requested_fold === "string" && typeof resolvedRow.row_id === "string"
      && typeof resolvedRow.published_prediction_mpa === "number" && typeof resolvedRow.yield_strength_mpa === "number") {
    const residual = resolvedRow.published_prediction_mpa - resolvedRow.yield_strength_mpa;
    container.append(el("p", "recipe-batch-observation", resolution.requested_fold + " 内最大" + (residual > 0 ? "高估" : "低估")
      + "样本 " + resolvedRow.row_id + "。预测值减实测值 " + residual.toPrecision(6) + " MPa，原档待补证。"));
  }
  if (outcome.scope === "ortools_minimal_jobshop_availability") {
    const scheduling = object(findings.jobshop_availability), citation = object(scheduling.citation);
    const release = Object.entries(object(scheduling.machine_available_at)), locator = object(citation.locator);
    const [machine, ready] = release[0] ?? [];
    if (release.length === 1 && typeof ready === "number" && typeof scheduling.makespan === "number"
        && typeof scheduling.baseline_makespan === "number" && typeof scheduling.solver_calls === "number"
        && (scheduling.decision === "keep" || scheduling.decision === "reschedule")
        && locator.kind === "text_lines" && typeof locator.value === "string") {
      const conflicts = Array.isArray(scheduling.conflicts) ? scheduling.conflicts.length : 0;
      const decision = scheduling.decision === "keep" ? "原排程可沿用" : "原排程有 " + conflicts + " 处冲突，已重排";
      container.append(el("p", "recipe-batch-observation", "机器 " + machine + " 从时刻 " + ready + " 可用时，" + decision
        + "。最优工期 " + scheduling.makespan + "，原工期 " + scheduling.baseline_makespan
        + "，新增求解 " + scheduling.solver_calls + " 次。"));
      container.append(el("p", "detail-note", "工序依据 · OR-Tools 官方示例第 " + locator.value + " 行。"));
    }
  }
  if (outcome.scope === "matbench_largest_error_archive_fields" || outcome.scope === "matbench_directional_error_archive_fields") {
    const original = object(findings.matbench_original_fields), citation = object(original.citation);
    const locator = object(citation.locator), fields = object(original.fields);
    const direction = original.selection_basis === "maximum_held_out_underprediction" ? "低估"
      : original.selection_basis === "maximum_held_out_overprediction" ? "高估" : null;
    if (citation.source_id === "matbench-citrine-v3" && typeof citation.row_id === "string"
        && typeof citation.record_json_pointer === "string" && locator.kind === "text_lines" && typeof locator.value === "string") {
      const scope = typeof original.requested_fold === "string" ? original.requested_fold + " " : "";
      container.append(el("p", "recipe-batch-observation", scope + "最大留出" + (direction ?? "误差") + "样本 " + citation.row_id
        + " 对应 Citrine v3 原档 " + citation.record_json_pointer + "，第 " + locator.value + " 行。"));
      if (direction && typeof original.signed_error_mpa === "number")
        container.append(el("p", "detail-note", "该行预测值减实测值 · " + original.signed_error_mpa.toPrecision(6) + " MPa。"));
      const cite = savedOriginalLink(receipt, citation.action_id, citation.source_id, "下载核对过的 Citrine 原档");
      if (cite) container.append(cite);
      const temperature = object(fields.temperature), yieldStrength = object(fields.yield_strength);
      if (typeof temperature.value === "string" && typeof temperature.unit === "string") {
        container.append(el("p", "recipe-batch-observation", "原档温度 · " + temperature.value + " " + temperature.unit + "。"));
        if (temperature.stage === null)
          container.append(el("p", "detail-note", "温度所属工艺或试验阶段待补证。"));
      }
      if (typeof yieldStrength.value === "string" && typeof yieldStrength.unit === "string")
        container.append(el("p", "recipe-batch-observation", "原档屈服强度 · " + yieldStrength.value + " " + yieldStrength.unit + "。"));
    }
  }
  if (typeof heading.text === "string" && typeof heading.section === "string" && object(heading.citation).source_sha256)
    container.append(el("p", "recipe-batch-observation", "已核对的原文标题 · " + heading.text));
  const paragraphGroup = object(object(findings.grouped_zeros).paragraph_count);
  const leaders = Array.isArray(paragraphGroup.top_groups) ? paragraphGroup.top_groups.map(object) : [];
  const leader = leaders[0];
  if (leader && Array.isArray(leader.recorded_labels) && leader.recorded_labels.every(value => typeof value === "string")
      && typeof leader.count === "number" && typeof paragraphGroup.total === "number" && paragraphGroup.total > 0)
    container.append(el("p", "recipe-batch-observation", "直接段落数为零的条目中，计数居首的分组 " + leader.recorded_labels.join(" / ")
      + " 占 " + String(leader.count) + " / " + String(paragraphGroup.total) + " 条（按原表分组）。"));
  showStatistics(container, findings, stop.code);
  showHoldoutComparison(container, findings, receipt);
  showScreening(container, findings);
  showDiscoveredDataset(container, receipt, findings);
  showGroupOriginal(container, receipt, findings);
  showComparisons(container, outcome);
  const sourceChecks = object(outcome.objective).original_evidence;
  if (object(receipt.library).entry_id === "uci-auto-mpg-ridge" && Array.isArray(sourceChecks)) {
    const official = sourceChecks.map(item => object(object(item).citation)).find(cite => cite.source_id === "uci-auto-mpg-names");
    const locator = object(official?.locator);
    if (locator.kind === "text_lines" && typeof locator.value === "string")
      container.append(el("p", "recipe-batch-observation", "已核对 UCI 数据集原始说明，第 " + locator.value + " 行。"));
  }
}

function showAllowance(container: HTMLElement, batch: Obj, followup: boolean): void {
  const budget = object(batch.budget), usage = object(batch.usage);
  const count = (used: unknown, limit: unknown): string => typeof used === "number" && typeof limit === "number"
    ? used + " / " + limit : "";
  const tools = count(budget.local_tool_calls_used ?? usage.local_tool_calls, budget.local_tool_call_limit);
  const reads = count(budget.evidence_reads_used ?? usage.evidence_reads, budget.evidence_read_limit);
  if (!tools || !reads) return;
  const counters = el("dl", "recipe-batch-metrics");
  const metrics = [[followup ? "累计工具调用" : "工具调用", tools], [followup ? "累计原件读取" : "原件读取", reads]];
  const fits = count(budget.fit_attempts_used, budget.fit_limit);
  if (fits && (Number(budget.fit_limit) > 0 || Number(budget.fit_attempts_used) > 0)) metrics.push(["拟合尝试", fits]);
  for (const [label, amount] of metrics) {
    const item = el("div", ""); item.append(el("dt", "", label), el("dd", "", amount)); counters.append(item);
  }
  container.append(counters);
  if (Number(budget.local_tool_calls_reserved) > 0 || Number(budget.evidence_reads_reserved) > 0 || Number(budget.fits_reserved) > 0)
    container.append(el("p", "detail-note", "有已预留额度等待运行回执。"));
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
  renderResearchFindings(container, receipt);
  showAllowance(container, object(receipt.batch), typeof receipt.adaptive_request_id === "string" && typeof receipt.kind === "string");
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
