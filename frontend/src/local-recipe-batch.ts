import { renderResearchFindings } from "./local-research-delivery";
import { el, numeric, safeUrl } from "./dom";
import { progressFeedback } from "./project-view";

type Obj = Record<string, unknown>;
type Mode = "fixed" | "adaptive";
type Host = {
  read(path: string): Promise<Obj>;
  submit(body: Obj, recover: boolean): Promise<Obj | null>;
  canRecover(body: Obj): boolean;
  methodTitle(id: string): string;
  encode(bytes: Uint8Array): string;
};
type MatbenchSelection = { id: string; sourceId: string; lines: string };
type ActionSummary = { text: string; sourceIds: string[]; excerpts?: { label: string; text: string }[];
  matbenchSelections?: MatbenchSelection[]; matbenchFields?: Obj };

const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const objects = (value: unknown): Obj[] => Array.isArray(value) ? value.map(object) : [];
const string = (value: unknown): string => typeof value === "string" ? value : "";
const strings = (value: unknown): string[] => Array.isArray(value) ? value.filter((item): item is string => typeof item === "string" && !!item) : [];
const count = (value: unknown): string => typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? String(value) : "未记录";
const isHash = (value: unknown): value is string => /^[a-f0-9]{64}$/.test(string(value));
const isId = (value: unknown): value is string => /^[A-Za-z0-9_.:-]{1,160}$/.test(string(value));
const maxFileBytes = 2.5 * 1024 * 1024;
const matbenchSourceSnapshot = "38e6a6553f2a88d82e06aabdaf27ba15cc94f0854eb53207689f9d85d430230e";
const citrineOriginalSha256 = "32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5";
const modeLabels: Record<Mode, string> = { fixed: "固定流程", adaptive: "按证据接续" };
const statusLabels: Record<string, string> = {
  completed: "已完成", waiting: "等待补证", limit_reached: "达到授权上限", blocked: "当前条件阻断",
  failed: "执行失败", needs_review: "待核对原请求", not_authorized: "超出本次授权", interrupted: "已中断",
  incomplete: "待接续", preparing: "已预留", running: "执行中", prepared: "已准备",
};
const stopLabels: Record<string, string> = {
  ACTION_LIMIT: "已执行到本次授权上限。", MISSING_EVIDENCE: "当前结果需要补齐原件才能继续。",
  RESEARCH_OBJECTIVE_MET: "已用保存的证据回答本次课题。", RESEARCH_CHECKS_COMPLETE: "已完成本次可执行的核查。",
  SOURCE_ALREADY_EXTRACTED: "原选区已经读取，可以核对保存的摘录。", BUDGET_EXHAUSTED: "本次行动所需的项目额度已用完。",
  MULTIPLE_EXACT_CITRINE_MATCHES: "Citrine 原档有多个精确匹配，试样身份待独立核对。",
  NO_EXACT_CITRINE_MATCH: "Citrine 原档中没有精确匹配，待补原始试验记录。",
};

const batchOf = (record: Obj): Obj => object(object(record.result).batch);
const modeOf = (record: Obj): string => string(object(record.body).mode);
const recordPath = (id: string): string => "/api/local-workbench/recipe-batch/" + encodeURIComponent(id) + ".json";

/** The backend binds the input, available evidence, methods and starting limits into the same digest. */
export function matchingRecipeBatch(record: Obj, records: Obj[]): Obj | undefined {
  const digest = batchOf(record).comparison_sha256;
  const mode = modeOf(record);
  const intended = record.comparison_batch_request_id;
  if (!isHash(digest) || (mode !== "fixed" && mode !== "adaptive")) return undefined;
  const comparable = records.filter(other => other.project_id !== record.project_id && batchOf(other).comparison_sha256 === digest);
  const opposite = mode === "fixed" ? "adaptive" : "fixed";
  if (isId(intended)) return comparable.find(other => other.request_id === intended && modeOf(other) === opposite
    && other.comparison_batch_request_id === record.request_id);
  if (intended !== undefined) return undefined;
  const unlinked = comparable.filter(other => other.comparison_batch_request_id === undefined);
  if (unlinked.some(other => modeOf(other) === mode)) return undefined;
  const candidates = unlinked.filter(other => modeOf(other) === opposite);
  return candidates.length === 1 ? candidates[0] : undefined;
}

function label(title: string, control: HTMLElement): HTMLElement {
  const row = el("label", "local-field"); row.append(el("span", "local-label", title), control); return row;
}

function link(title: string, href: string, external = false): HTMLAnchorElement {
  const anchor = el("a", "text-button", title); anchor.href = href;
  if (external) { anchor.target = "_blank"; anchor.rel = "noopener"; }
  return anchor;
}

function summarizeArtifact(artifact: Obj, actionId: string, resultSha: string, method: string): ActionSummary {
  const tool = object(artifact.tool_result), result = object(tool.result);
  if (artifact.action_id !== actionId || artifact.sha256 !== resultSha || tool.tool_id !== method || tool.status !== "completed")
    throw Error("原行动工件身份不一致。");
  if (["research.source-selection", "p02.source-mapping-check"].includes(method)) {
    const selections = objects(result.selections);
    const excerpts = selections.slice(0, 4).flatMap(selection => {
      const raw = string(object(selection.extraction).text), locator = object(selection.locator);
      if (!raw) return [];
      const text = raw.length <= 1600 ? raw : raw.slice(0, 1600) + "…";
      return [{ label: `${string(object(selection.source).id)} · ${string(locator.value)}`, text }];
    });
    const matbenchSelections = method === "research.source-selection" && artifact.source_snapshot_sha256 === matbenchSourceSnapshot
      ? selections.flatMap(selection => {
        const source = object(selection.source), locator = object(selection.locator), lines = string(locator.value);
        return source.sha256 === citrineOriginalSha256 && isId(source.id) && isId(selection.id) && locator.kind === "text_lines"
          && /^[1-9]\d{0,5}(?:-[1-9]\d{0,5})?$/.test(lines) ? [{ id: selection.id, sourceId: source.id, lines }] : [];
      }) : [];
    return { text: `保存了 ${selections.length} 个原文选区。`, excerpts, matbenchSelections,
      sourceIds: [...new Set(selections.map(selection => object(selection.source).id).filter(isId))] };
  }
  if (method === "materials.matbench-steels-published-score") {
    const summary = object(result.summary), mae = object(object(summary.aggregates).mae), worst = objects(summary.worst_rows)[0];
    const discrepancy = worst ? `最大误差 ${numeric(worst.absolute_error_mpa)} MPa，样本 ${string(worst.row_id)}。` : "";
    return { text: `复算 ${count(summary.rows)} 条预测和 ${count(summary.verified_scores)} 项官方折内分数。五折 MAE ${numeric(mae.mean)} MPa。${discrepancy}`, sourceIds: [] };
  }
  if (method === "data.fairlearn-hmda-saved-score") {
    const summary = object(result.summary), contrast = object(summary.validation_selected_contrast);
    const change = (value: unknown): string => typeof value === "number" ? numeric(value * 100) + " 个百分点" : "未记录";
    const femaleFNR = object(object(contrast.group_rate_deltas).female).false_negative_rate;
    return { text: `复算 ${count(summary.test_rows)} 条留出预测。最大组间误差差距变化 ${change(contrast.equalized_odds_delta)}，平衡准确率变化 ${change(contrast.balanced_accuracy_delta)}，女性组漏判率变化 ${change(femaleFNR)}。`, sourceIds: [] };
  }
  if (method === "forecast.m4-hourly-recompute") {
    const metrics = objects(result.metrics).map(metric => `${string(metric.metric)} ${numeric(metric.recomputed)}`);
    const status = result.upstream_assertions_held === true ? "与发布断言一致。" : "发布断言需核对。";
    return { text: `官方预测评分 ${metrics.join("，")}，${status}`, sourceIds: [] };
  }
  return { text: progressFeedback(tool, false), sourceIds: [] };
}

function matbenchFieldReadback(data: Obj | undefined, selections: MatbenchSelection[], actionId: string): HTMLElement {
  const readback = object(data), citation = object(readback.citation), locator = object(citation.locator);
  const fields = object(readback.fields), temperature = object(fields.temperature), strength = object(fields.yield_strength);
  const interpretation = object(readback.interpretation);
  const selection = selections.find(item => item.id === citation.selection_id && item.sourceId === citation.source_id && item.lines === locator.value);
  const directional = ["maximum_held_out_overprediction", "maximum_held_out_underprediction"].includes(string(citation.selection_basis));
  const pointer = string(citation.record_json_pointer);
  const metricsToShow = [["原件 Temperature", temperature, "°C"], ["屈服强度", strength, "MPa"]] as const;
  const present = metricsToShow.filter(([, field, unit]) => /^-?\d+(?:\.\d+)?$/.test(string(field.value)) && field.unit === unit);
  const valuesAvailable = directional ? present.some(([, , unit]) => unit === "MPa") : present.length === metricsToShow.length;
  if (readback.schema_version !== "matbench-original-field-verification-v1" || readback.status !== "supported"
    || citation.action_id !== actionId || citation.source_sha256 !== citrineOriginalSha256 || (directional ? !/^\/\d+$/.test(pointer) : pointer !== "/542")
    || !selection || locator.kind !== "text_lines" || !valuesAvailable) {
    const note = readback.reason === "identity_unconfirmed" ? "目标样本选区未通过核验。"
      : readback.status === "waiting" ? "原件字段待核验。" : "暂未读到原件字段核验。";
    return el("p", "", note);
  }
  const read = el("section", "recipe-batch-field-readback"); read.setAttribute("aria-label", "已核对的原件字段");
  const metrics = el("dl", "recipe-batch-metrics");
  for (const [title, raw] of present) {
    const row = el("div", ""); row.append(el("dt", "", title), el("dd", "", `${string(raw.value)} ${string(raw.unit)}`)); metrics.append(row);
  }
  read.append(el("p", "recipe-batch-observation", "已核对的原件字段"), metrics,
    el("p", "", `Citrine v3 · ${pointer} · 第 ${selection.lines.replace("-", "–")} 行`));
  const originals = el("ul", "recipe-batch-evidence");
  for (const [key, label] of [["specimen_identity", "试样身份待独立核对。"], ["temperature_stage", "温度所属工艺或试验阶段待补证。"]]) {
    const item = object(interpretation[key]), description = string(object(item.requested_original).description);
    if (item.status === "waiting") originals.append(el("li", "", description ? `${label}${description}` : label));
  }
  if (originals.childElementCount) {
    read.append(el("p", "recipe-batch-observation", "待补原件"), originals);
    const catalog = object(readback.dataset_records), href = safeUrl(catalog.url), title = string(catalog.label);
    if (href && title) read.append(link(title + " ↗", href, true));
  }
  return read;
}

export function createLocalRecipeBatchPanel(host: Host): { element: HTMLElement; update(description: Obj, project: Obj): void; setLocked(value: boolean): void } {
  const section = el("section", "local-panel content-section recipe-batch"); section.hidden = true;
  section.append(el("h2", "section-title", "配方运行与对照"));
  const form = el("form", "recipe-batch-form"), fields = el("fieldset", "local-fieldset");
  const question = el("textarea"); question.rows = 2; question.required = true; question.maxLength = 512;
  const mode = el("select"), limit = el("select");
  for (const key of ["adaptive", "fixed"] as const) {
    const option = el("option", "", modeLabels[key]); option.value = key; mode.append(option);
  }
  for (const [key, title] of [["", "选择本次上限"], ["1", "最多 1 次行动"], ["2", "最多 2 次行动"]]) {
    const option = el("option", "", title); option.value = key; limit.append(option);
  }
  limit.required = true;
  const settings = el("div", "local-form-grid"); settings.append(label("执行方式", mode), label("行动上限", limit));
  const methods = el("div", "local-batch-methods"), sources = el("div", "local-batch-sources");
  const scope = el("details", "local-advanced"), scopeHash = el("input"), scopeId = el("input");
  scopeHash.pattern = "[a-f0-9]{64}"; scopeHash.maxLength = 64;
  scopeId.maxLength = 160;
  scope.append(el("summary", "", "限定到知识索引中的原件（可选）"),
    label("资料内容 SHA-256", scopeHash), label("索引文档 ID（如有多个版本）", scopeId));
  const upload = el("details", "local-advanced"), file = el("input"), sourceUrl = el("input"), license = el("input"), locator = el("input"), need = el("input");
  file.type = "file"; file.accept = ".txt,.md,.json,.csv,text/plain";
  sourceUrl.type = "url"; sourceUrl.maxLength = 2000;
  license.maxLength = 500; locator.pattern = "[1-9][0-9]*(?:-[1-9][0-9]*)?"; locator.placeholder = "例如 12-18"; need.maxLength = 400;
  upload.append(el("summary", "", "随本次授权附原件（可选）"), label("文本原件 · 最大 2.5 MiB", file), label("原件出处 URL", sourceUrl),
    label("使用许可或访问说明", license), label("允许读取的行号范围", locator), label("希望通过原件核对什么", need));
  const uploadStatus = el("p", "detail-note"); uploadStatus.setAttribute("role", "status"); upload.append(uploadStatus);
  const start = el("button", "action-button primary", "按授权运行配方"); start.type = "submit";
  fields.append(label("研究问题", question), settings, el("h3", "", "本次允许的工具"), methods,
    el("h3", "", "本次可读取的资料包"), sources, upload, scope);
  form.append(fields, start);
  const newRun = el("details", "local-advanced"); newRun.append(el("summary", "", "授权一次新运行"), form);
  const history = el("div", "recipe-batch-history"); section.append(history, newRun);

  let current: Obj = {}, projectId = "", locked = true, readingFile = false;
  const allowed = new Set<string>(), receipts = new Set<string>();
  const summaries = new Map<string, Promise<ActionSummary>>();
  let resumeButtons: { control: HTMLButtonElement; body: Obj }[] = [];

  function controls(): void {
    fields.disabled = locked || readingFile || !projectId || typeof current.state_version !== "number";
    const attached = file.files?.[0];
    for (const control of [sourceUrl, license, locator, need]) control.disabled = !attached;
    const incomplete = attached && (!safeUrl(sourceUrl.value) || !license.value.trim() || !locator.value.trim() || !need.value.trim());
    start.disabled = fields.disabled || !!incomplete || !question.value.trim() || !limit.value || !allowed.size || !!scopeId.value.trim() && !scopeHash.value.trim();
    for (const { control, body } of resumeButtons) control.disabled = !host.canRecover(body);
  }

  function checkbox(group: HTMLElement, title: string, key: string, selected: Set<string>): void {
    const row = el("label", "local-checkbox"), input = el("input");
    input.type = "checkbox"; input.checked = selected.has(key);
    input.addEventListener("change", () => { if (input.checked) selected.add(key); else selected.delete(key); controls(); });
    row.append(input, el("span", "", title)); group.append(row);
  }

  function updateScope(): void {
    methods.replaceChildren(); sources.replaceChildren();
    const methodIds = new Set(objects(current.method_options).map(option => string(option.method_id)).filter(Boolean));
    for (const id of allowed) if (!methodIds.has(id)) allowed.delete(id);
    for (const id of methodIds) checkbox(methods, host.methodTitle(id), id, allowed);
    if (!methodIds.size) methods.append(el("p", "detail-note", "当前没有可授权的项目工具。"));
    const unread = objects(current.registered_evidence).filter(receipt => ["registered_unread", "unread"].includes(string(receipt.read_status)) && isHash(receipt.receipt_snapshot_sha256));
    const hashes = new Set(unread.map(receipt => string(receipt.receipt_snapshot_sha256)));
    for (const hash of receipts) if (!hashes.has(hash)) receipts.delete(hash);
    for (const receipt of unread) {
      const hash = string(receipt.receipt_snapshot_sha256);
      checkbox(sources, `资料包 ${count(receipt.ordinal)} · ${count(receipt.source_count)} 份原件 · ${count(receipt.selection_count)} 个选区`, hash, receipts);
    }
    if (!unread.length) sources.append(el("p", "detail-note", "当前没有已登记的未读资料包。"));
  }

  function evidenceLinks(target: HTMLElement, knowledge: Obj): void {
    for (const hit of objects(knowledge.evidence).slice(0, 5)) {
      const source = object(hit.source), metadata = object(source.metadata), original = object(metadata.locator);
      const locator = object(hit.location ?? hit.locator);
      const href = safeUrl(source.source_url || source.url || hit.source_url || hit.url);
      const title = string(hit.title || source.title || hit.document_id || source.document_id) || "原件";
      const entry = el("li", "");
      entry.append(href ? link(title, href, true) : el("span", "", title));
      const position = original.kind === "text_lines" && string(original.value) ? `登记选区 ${string(original.value)} 行`
        : typeof locator.line_start === "number" ? `摘录内第 ${locator.line_start}–${locator.line_end ?? locator.line_start} 行`
        : typeof locator.page === "number" ? `第 ${locator.page} 页` : string(locator.label || locator.value || hit.anchor);
      if (position) entry.append(el("span", "detail-note", " · " + position));
      const excerpt = string(hit.quote);
      if (excerpt) {
        const detail = el("details", "");
        detail.append(el("summary", "", "查看命中摘录"), el("pre", "project-source-text", excerpt));
        if (string(metadata.license_note)) detail.append(el("p", "detail-note", string(metadata.license_note)));
        entry.append(detail);
      }
      target.append(entry);
    }
  }

  function showActionResult(item: HTMLElement, path: string, batchPath: string, actionId: string, resultSha: string, method: string, eager: boolean): void {
    const value = el("p", "recipe-batch-observation");
    const display = (): void => { void (async () => {
      value.textContent = "正在读取保存的结果…";
      try {
        let summary = summaries.get(path);
        if (!summary) {
          if (summaries.size >= 12) summaries.delete(summaries.keys().next().value!);
          summary = host.read(path).then(async artifact => {
            const result = summarizeArtifact(artifact, actionId, resultSha, method);
            if (result.matbenchSelections?.length) {
              result.matbenchFields = await host.read(`${batchPath}/matbench-fields/${encodeURIComponent(actionId)}.json`).catch(() => undefined);
            }
            return result;
          });
          summaries.set(path, summary);
        }
        const { text, sourceIds, excerpts, matbenchSelections, matbenchFields } = await summary;
        if (!item.isConnected) return;
        value.textContent = text;
        for (const source of sourceIds) value.after(link("下载保存原件 ↓", `${batchPath}/originals/${encodeURIComponent(actionId)}/${encodeURIComponent(source)}`));
        if (excerpts?.length) {
          const details = el("details", ""); details.append(el("summary", "", "查看已读原文"));
          for (const excerpt of excerpts) details.append(el("p", "detail-note", excerpt.label), el("pre", "project-source-text", excerpt.text));
          value.after(details);
        }
        if (matbenchSelections?.length) value.after(matbenchFieldReadback(matbenchFields, matbenchSelections, actionId));
      } catch {
        summaries.delete(path);
        value.textContent = "行动结果暂未读到，仍可下载原记录核对。";
      }
    })(); };
    if (eager) { item.append(value); display(); }
    else {
      const details = el("details", ""); details.append(el("summary", "", "查看保存结果"), value);
      details.addEventListener("toggle", () => { if (details.open && !value.textContent) display(); }); item.append(details);
    }
  }

  function rationaleText(reason: string): string {
    const fixed: Record<string, string> = {
      "The source packet and project's registered evaluation identify the initial analysis.": "资料包与已登记的评价范围匹配，先做首轮分析。",
      "The fixed workflow requests the predefined grouped review after its initial audit.": "固定流程按预先设定的顺序核对分组。",
      "The fixed workflow measures the association after its scheduled grouped missingness review.": "固定流程完成分组核查后计算相关系数。",
    };
    const coverage = /^The committed audit supports at least (\d+) of (\d+) captured rows for this check; it has the highest available conservative coverage in the authorized card match\.$/.exec(reason);
    if (coverage) return "已保存的审计表明，这项核查至少覆盖 " + coverage[1] + " / " + coverage[2] + " 行，在本次允许的方法中，它能保证覆盖的行数最多。";
    return fixed[reason] ?? reason;
  }

  function arm(record: Obj, eager: boolean, paired = false): HTMLElement {
    const view = el("section", "recipe-batch-arm"), body = object(record.body), batch = batchOf(record);
    const mode = string(body.mode) as Mode, status = string(record.status), stop = object(batch.stop), usage = object(batch.usage);
    view.append(el("h4", "", modeLabels[mode] ?? "保存运行"),
      el("p", "recipe-batch-state", statusLabels[status] ?? (status || "状态待核对")));
    const metrics = el("dl", "recipe-batch-metrics");
    for (const [name, value] of [["工具调用", usage.local_tool_calls], ["资料读取", usage.evidence_reads], ["行动上限", body.max_actions]]) {
      const entry = el("div", ""); entry.append(el("dt", "", String(name)), el("dd", "", count(value))); metrics.append(entry);
    }
    view.append(metrics);
    if (paired && object(batch.outcome).status) renderResearchFindings(view, object(record.result));
    const steps = el("ol", "recipe-batch-steps");
    for (const step of objects(batch.steps)) {
      const item = el("li", ""), parent = object(step.parent), response = object(step.response);
      const child = object(object(response.result).child ?? object(parent.result).child);
      const state = string(step.status), method = string(step.method_id);
      item.append(el("h5", "", `${host.methodTitle(method)} · ${statusLabels[state] ?? (state || "状态待核对")}`));
      const decision = object(step.recipe_decision), reason = string(step.reason || decision.reason || decision.rationale || object(parent.selection_proposal).rationale);
      const rationale = rationaleText(reason);
      if (rationale) item.append(el("p", "", rationale));
      const stepArtifact = child.id || child.action_id || object(child.action).id || step.action_id;
      if (state === "completed" && isId(record.request_id) && isId(stepArtifact)) {
        const batchPath = `/api/local-workbench/recipe-batch/${encodeURIComponent(record.request_id)}`;
        const href = `${batchPath}/artifacts/${encodeURIComponent(stepArtifact)}.json`;
        if (isHash(child.result_sha256)) showActionResult(item, href, batchPath, stepArtifact, child.result_sha256, method, eager);
        item.append(link("下载原行动 JSON", href));
      } else if (state === "failed" && string(object(child.failure).code)) {
        item.append(el("p", "detail-note", "执行回执 · " + string(object(child.failure).code)));
      }
      steps.append(item);
    }
    if (steps.childElementCount) view.append(steps);
    const why = stopLabels[string(stop.code)] ?? string(stop.reason);
    if (why) view.append(el("p", "recipe-batch-stop", why));
    const missing = strings(stop.missing_evidence);
    const unresolved = strings(batch.remaining_questions).filter(question => !missing.includes(question));
    if (missing.length || unresolved.length) {
      const detail = el("details", "recipe-batch-questions"); detail.open = !!missing.length || unresolved.length === 1;
      const list = el("ul", "recipe-batch-evidence");
      for (const item of [...missing, ...unresolved]) list.append(el("li", "", item));
      detail.append(el("summary", "", missing.length ? "待补原件" : "待核对问题"), list); view.append(detail);
    }
    const links = el("ul", "recipe-batch-evidence"); evidenceLinks(links, object(batch.knowledge));
    if (links.childElementCount) view.append(el("h5", "", `检索出处 · ${links.childElementCount} 条摘录`), links);
    if (isId(record.request_id)) view.append(link("下载原运行记录 JSON", recordPath(record.request_id)));
    if (record.resume_via_research_start !== true && record.project_id === projectId
      && ["preparing", "incomplete"].includes(string(record.record_status)) && body.request_id === record.request_id) {
      const resume = el("button", "action-button", "核对并继续原运行"); resume.type = "button";
      resume.addEventListener("click", () => { if (host.canRecover(body)) void host.submit(body, true); });
      view.append(resume); resumeButtons.push({ control: resume, body });
    }
    return view;
  }

  function savedRuns(records: Obj[]): void {
    resumeButtons = []; history.replaceChildren();
    const currentRecords = records.filter(record => record.project_id === projectId);
    if (!currentRecords.length) return;
    const shown = new Set<string>();
    for (const record of currentRecords) {
      const id = string(record.request_id);
      if (shown.has(id)) continue;
      shown.add(id);
      const other = matchingRecipeBatch(record, records), group = el("section", "recipe-batch-result"), eager = !history.childElementCount;
      group.append(el("h3", "", string(object(record.body).question) || "保存的研究问题"));
      const columns = el("div", other ? "recipe-batch-columns paired" : "recipe-batch-columns");
      if (other) {
        shown.add(string(other.request_id));
        group.append(el("p", "detail-note", "两次运行的输入、资料、工具和起始额度已核对一致。"));
        const [fixed, adaptive] = modeOf(record) === "fixed" ? [record, other] : [other, record];
        columns.append(arm(fixed, eager, true), arm(adaptive, eager, true));
      } else columns.append(arm(record, eager));
      group.append(columns); history.append(group);
    }
  }

  form.addEventListener("input", controls);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (start.disabled || !form.reportValidity()) return;
    const body: Obj = {
      project_id: projectId, expected_state_version: current.state_version, question: question.value.trim(), mode: mode.value,
      allowed_methods: [...allowed], source_receipt_sha256s: [...receipts], max_actions: Number(limit.value),
      knowledge_scope: scopeHash.value.trim() ? { source_sha256: scopeHash.value.trim(), document_id: scopeId.value.trim() || null } : null,
    };
    const attached = file.files?.[0];
    uploadStatus.textContent = "";
    if (attached) {
      if (attached.size === 0 || attached.size > maxFileBytes) { uploadStatus.textContent = "请选择大小在 2.5 MiB 内的非空原件。"; return; }
      const source = safeUrl(sourceUrl.value), lines = locator.value.trim(), claim = need.value.trim(), rights = license.value.trim();
      if (!source) return;
      readingFile = true; controls();
      try {
        const bytes = new Uint8Array(await attached.arrayBuffer());
        const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
        const [startLine, endLine = startLine] = lines.split("-").map(Number);
        if (endLine < startLine || endLine > text.split(/\r\n?|\n/).length) throw Error("请核对授权行号是否存在。");
        body.evidence = { sources: [{ id: "run-original", file_name: attached.name, bytes_base64: host.encode(bytes),
          url: source, media_type: "text/plain", license_note: rights }],
        selections: [{ id: "run-selection", source_id: "run-original", locator: { kind: "text_lines", value: lines }, claim }], remaining_questions: [] };
      } catch (error) {
        uploadStatus.textContent = error instanceof TypeError ? "原件必须使用 UTF-8 文本编码。" : error instanceof Error ? error.message : "原件无法读取。";
        return;
      } finally { readingFile = false; controls(); }
      if (locked || projectId !== body.project_id || current.state_version !== body.expected_state_version) return;
    }
    void host.submit(body, false);
  });

  return { element: section, setLocked(value) { locked = value; controls(); }, update(description, project) {
    current = project;
    const id = string(project.id);
    section.hidden = !id || !Array.isArray(description.recipe_batches);
    if (projectId !== id) {
      const goal = string(project.goal);
      projectId = id; question.value = goal.length <= question.maxLength ? goal : ""; scopeHash.value = ""; scopeId.value = ""; limit.value = "";
      file.value = ""; sourceUrl.value = ""; license.value = ""; locator.value = ""; need.value = ""; uploadStatus.textContent = ""; upload.open = false;
      allowed.clear(); receipts.clear(); summaries.clear();
      newRun.open = !objects(description.recipe_batches).some(record => record.project_id === id);
    }
    updateScope(); savedRuns(objects(description.recipe_batches)); controls();
  } };
}
