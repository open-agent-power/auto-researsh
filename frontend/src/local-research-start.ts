import { el } from "./dom";
import { createLocalResearchSupply } from "./local-research-supply";
import { renderResearchDelivery } from "./local-research-delivery";
import { createLocalResearchTopic } from "./local-research-topic";
import { readProjectPrivateFiles, readResearchOriginal, ResearchStartError } from "./research-original";

type Obj = Record<string, unknown>;
type Marker = { id: string; bodySha256: string | null; comparisonId?: string; publicFailure?: string };
export type StartRoute = "research-start" | "research-start-library" | "research-start-resume" | "research-start-compare" | "research-start-supply" | "research-start-supply-resume" | "research-start-roles" | "research-start-roles-resume" | "research-start-passages" | "research-start-passages-resume";
type Host = {
  command(route: StartRoute, body: Obj): Promise<Obj>;
  read(id: string, kind?: "research-start-supply"): Promise<Obj | null>;
  locate(body: Obj): Promise<Obj>;
  activate(projectId: string): Promise<void>;
  changed(): void;
  methodTitle(id: string): string;
  encode(bytes: Uint8Array): string;
  sha256(bytes: Uint8Array): Promise<string>;
  requestId(): string;
};

const key = "autoresearch.local-research-start.v1";
const hashPattern = /^[0-9a-f]{64}$/;
const requestPattern = /^[A-Za-z0-9_.:-]{1,160}$/;
const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const string = (value: unknown): string => typeof value === "string" ? value : "";
const statuses: Record<string, string> = {
  completed: "已保存结果", waiting: "等待所需原件", limit_reached: "达到授权上限", blocked: "当前条件阻断",
  failed: "执行失败", needs_review: "原请求待核查", interrupted: "原运行中断", incomplete: "原运行待接续", preparing: "原请求已登记",
};
const publicFailures: Record<string, string> = {
  HTTP_ERROR: "官方归档未返回所需原件。",
  FETCH_UNKNOWN: "未能确认公开原件已完整接收。",
  ARCHIVE_MISMATCH: "官方归档与核准的文件指纹不符。",
  EGRESS_INVALID: "当前网络配置无法访问核准的官方归档。",
  ASSET_CHANGED: "本机公开资料与核准的指纹不符。",
  UNSAFE_CACHE: "当前缓存目录无法保存已核准的公开原件。",
  ENTRY_UNSUPPORTED: "此资料入口不支持公开摄取。",
};
function publicFailureReason(code: string): string {
  const suffix = /^(?:(?:GOVINFO|UCI)_PUBLIC|UCI_DIRECTORY)_([A-Z_]+)$/.exec(code)?.[1];
  return suffix && Object.hasOwn(publicFailures, suffix) ? publicFailures[suffix] : "";
}
function publicFailureMessage(id: string, code: string): string {
  return (publicFailureReason(code) || "公开资料摄取待核对。") + " 原请求 " + id + "。可用原资料核对同一次摄取。";
}
const sourceNames: Record<string, string> = {
  "matbench-steels-published-source-v1": "Matbench 钢材评分包",
  "fairlearn-hmda-saved-source-v1": "Fairlearn HMDA 留出预测包",
  "m4-hourly-source-v1": "M4 Hourly 官方评分压缩包",
  "tabular-quality-source-v1": "表格质量包",
};
const m4Encoding = "m4-hourly-gzip-base64-v1";
const matbenchMethod = "materials.matbench-steels-published-score";
const sourceMethod = "research.source-selection";
const commonMethod = "data.numeric-common-association";
const topicEntry = "@topic", discoveryEntry = "@public-discovery";
const uciDirectory = "uci-energy-directory";
const privateCsvEntry = "@private-csv", privateCsvEncoding = "project-private-csv-v1";
const fitMethods = new Set(["data.ridge-random-validation", "data.ridge-group-validation", "data.prediction-negative-control"]);
const topicHint = "此入口检索本机已登记的原件和配方。";
const publicTopicLabel = "按课题查找公开数据";
const matbenchHint = "先复算 Matbench 钢材公开预测，再核查 Citrine v3 原件。工具调用和原件读取各至少 1 次，至少允许 2 次行动。保留五折评分和来源读取两项工具。";

function field(label: string, control: HTMLElement, hint?: string): HTMLElement {
  const wrapper = el("label", "local-field"); wrapper.append(el("span", "local-label", label), control);
  if (hint) wrapper.append(el("small", "detail-note", hint));
  return wrapper;
}

function input(maxLength: number): HTMLInputElement {
  const control = el("input"); control.type = "text"; control.maxLength = maxLength; return control;
}

function amount(value: number, minimum: number): HTMLInputElement {
  const control = el("input"); control.type = "number"; control.defaultValue = String(value);
  control.min = String(minimum); control.required = true; control.step = "1"; return control;
}

function readMarker(): Marker | null {
  try {
    const value = object(JSON.parse(sessionStorage.getItem(key) ?? "null"));
    const id = string(value.id), bodySha256 = value.bodySha256 === null ? null : string(value.bodySha256);
    if (!requestPattern.test(id) || bodySha256 !== null && !hashPattern.test(bodySha256)) return null;
    const comparisonId = string(value.comparisonId);
    const publicFailure = string(value.publicFailure);
    return { id, bodySha256, ...(requestPattern.test(comparisonId) ? { comparisonId } : {}),
      ...(publicFailureReason(publicFailure) ? { publicFailure } : {}) };
  } catch { return null; }
}

export function createLocalResearchStart(host: Host): {
  element: HTMLElement; update(config: Obj, project: Obj, pendingRequests?: Obj[]): void;
  setLocked(start: boolean, recover: boolean): void; scopeTopic(active: string): void; pending(): boolean;
} {
  const section = el("section", "local-panel content-section local-research-start"); section.hidden = true;
  const editor = el("details", "local-advanced"), summary = el("summary", "section-title", "从问题和资料开始研究"); editor.append(summary);
  const form = el("form"), fields = el("fieldset", "local-fieldset");
  const question = el("textarea"); question.rows = 3; question.required = true;
  const source = el("input"); source.type = "file"; source.accept = ".json,application/json"; source.required = true;
  const entry = el("select"), libraryField = field("资料入口", entry), fileField = field("已登记格式的资料包", source);
  const csvFile = el("input"); csvFile.type = "file"; csvFile.accept = ".csv,text/csv";
  const csvField = field("项目私密 CSV", csvFile);
  const csvHint = el("p", "detail-note");
  entry.setAttribute("aria-label", "资料入口");
  const libraryHint = el("p");
  libraryHint.id = "research-start-library-scope"; libraryHint.hidden = true;
  const sourceHint = el("p", "detail-note");
  const capTools = amount(2, 1), capReads = amount(1, 0), capActions = amount(2, 1), fitLimit = amount(0, 0);
  const fitField = field("本地拟合次数上限", fitLimit, "验证的每折各使用一次标准化拟合和一次 Ridge 拟合。");
  const privateFile = el("input"); privateFile.type = "file"; privateFile.accept = ".txt,.md";
  const privateField = field("项目私密资料（可选）", privateFile, "仅在本机原项目内使用。支持 16 KiB 内的 UTF-8 文本或 Markdown。");
  const privateLines = input(32); privateLines.pattern = "[1-9][0-9]*(?:-[1-9][0-9]*)?"; privateLines.placeholder = "留空读取全文，或填 2-4";
  const privateRange = field("私密资料读取范围", privateLines, "从第 1 行起，可选择最多 256 行。");
  const removePrivate = el("button", "text-button", "移除私密资料"); removePrivate.type = "button";
  const privateOptions = el("div", "local-fieldset"); privateOptions.append(privateRange, removePrivate);
  const publicGrant = el("input"); publicGrant.type = "checkbox";
  const publicField = el("label", "local-checkbox"), publicLabel = el("span");
  const discoveryCap = amount(0, 0);
  const discoveryField = field("公开取件上限", discoveryCap, "冷启动最多三次，依次查目录、读出版说明和取原表。上限为 0 时仅用本机缓存。");
  publicField.append(publicGrant, publicLabel);
  const budget = input(500); budget.required = true; budget.defaultValue = "local-research:cpu-only";
  const presets = el("div", "research-budget-presets"); presets.setAttribute("role", "group"); presets.setAttribute("aria-label", "常用预算");
  const presetChoices = [{ title: "资料核查", tools: 3, reads: 2, actions: 5, fits: 0 },
    { title: "本地模型验证", tools: 5, reads: 1, actions: 6, fits: 20 }].map(plan => {
    const use = el("button", "action-button research-budget-choice"), detail = el("small"); use.type = "button";
    use.append(el("strong", "", plan.title), detail); presets.append(use); return { plan, use, detail };
  });
  const followupAllowance = el("input"); followupAllowance.type = "checkbox";
  const followupField = el("label", "local-checkbox");
  followupField.append(followupAllowance, el("span", "", "允许根据新结果在本项目原件中再检索一次，读原件与工具调用均计入本次额度。"));
  const followupPresetNote = el("small", "", "含根据结果再检索本项目原件 1 次，沿用本次读证和工具额度。");
  const commonPresetNote = el("small", "", "允许在同一批完整记录上复算相关系数，沿用本次工具和行动额度。");
  followupPresetNote.hidden = commonPresetNote.hidden = true;
  presetChoices[0].use.append(commonPresetNote, followupPresetNote);
  const limits = el("div", "local-form-grid");
  limits.append(field("工具调用上限", capTools), field("原件读取上限", capReads), field("连续行动上限", capActions));
  const options = el("details", "local-advanced"), methodList = el("div", "local-batch-methods");
  const restartGrant = el("input"); restartGrant.type = "checkbox";
  const restartField = el("label", "local-checkbox"); restartField.append(restartGrant, el("span", "", "服务重启后按原预算继续本项目"));
  options.append(el("summary", "", "本次许可的工具与预算归属"), field("预算归属", budget), fitField, followupField, restartField, methodList);

  const more = el("details", "local-advanced"), original = el("input"), originalUrl = input(2000);
  original.type = "file"; original.accept = ".txt,.md,.json,.csv,text/plain";
  const license = input(500), lines = input(32), purpose = input(400), knowledgeHash = input(64);
  lines.pattern = "[1-9][0-9]*(?:-[1-9][0-9]*)?"; lines.placeholder = "12-18";
  knowledgeHash.pattern = "[0-9a-f]{64}";
  const originalFields = [originalUrl, license, lines, purpose];
  more.append(el("summary", "", "限定本次可读取的原件（可选）"), field("资料库原件 SHA-256", knowledgeHash),
    field("也可随请求附原件", original, "UTF-8 文本，最大 2.5 MiB。"), field("原件出处 URL 或本地标识", originalUrl), field("使用许可或访问说明", license),
    field("允许读取的行号范围", lines), field("希望用原件核对什么", purpose));
  fields.append(field("研究问题", question), libraryField, libraryHint, fileField, sourceHint, csvField, csvHint, privateField, privateOptions, publicField, discoveryField, presets, limits, options, more);
  const note = el("p", "detail-note"), submit = el("button", "action-button primary", "授权并开始研究"); submit.type = "submit";
  form.append(fields, note, submit); editor.append(form); section.append(editor);
  const resultView = el("div", "research-start-receipt"), status = el("p", "detail-note");
  status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
  const actions = el("div", "local-actions"), check = el("button", "text-button", "核对原运行"), resume = el("button", "action-button", "继续原运行");
  check.type = resume.type = "button";
  const newAfterPublicFailure = el("button", "text-button", "另起一项研究"); newAfterPublicFailure.type = "button";
  const openResult = el("a", "text-button", "查看研究行动和原件 →"); openResult.href = "#/research?focus=recipe-batch";
  const compare = el("button", "action-button", "按同等预算运行固定对照"), checkComparison = el("button", "text-button", "核对固定对照");
  const deliveryView = el("div", "research-delivery"), comparisonNote = el("p", "detail-note"); comparisonNote.setAttribute("role", "status");
  compare.type = checkComparison.type = "button";
  actions.append(check, resume, compare, checkComparison, openResult, newAfterPublicFailure); resultView.append(status, deliveryView, actions, comparisonNote); resultView.hidden = true; section.append(resultView);
  const supply = createLocalResearchSupply({ submit: host.command, read: id => host.read(id, "research-start-supply"),
    locate: host.locate, activate: host.activate, changed: host.changed, encode: host.encode, sha256: host.sha256, requestId: host.requestId });
  const earlierStage = el("details", "local-advanced"); earlierStage.append(el("summary", "", "查看补证前的阶段记录与报告")); earlierStage.hidden = true;
  section.append(supply.element, earlierStage);

  let config: Obj = {}, projectId = "", marker = readMarker(), record: Obj = {}, receipt: Obj = {};
  let busy = false, locked = true, recoverLocked = true, notFound = false, terminal = false, lookedUp = "", optionsKey = "", initialized = false;
  let comparisonRecord: Obj | null = null, comparisonReceipt: Obj = {}, comparisonChecked = false, libraryKey = "";
  let topicProjectId = "";
  const chosen = new Set<string>();
  let positiveFitBudget = false;
  const originalPending = (): boolean => !!marker && !terminal;
  const comparisonPending = (): boolean => !!marker?.comparisonId && !comparisonReceipt.project_id;
  const pending = (): boolean => originalPending() || comparisonPending() || supply.pending();
  const recoverable = (): boolean => record.resumable === true || ["preparing", "incomplete", "interrupted"].includes(string(record.status));
  const topicDraft = createLocalResearchTopic({ read: host.read, resume: resumeRetainedTopic, methodTitle: host.methodTitle });
  section.append(topicDraft.element);

  function store(next: Marker | null): void {
    marker = next;
    try { if (marker) sessionStorage.setItem(key, JSON.stringify(marker)); else sessionStorage.removeItem(key); }
    catch { /* Accepted requests remain available in the manager. */ }
  }

  function controls(): void {
    topicDraft.update(topicProjectId, config.retain_public_topics === true, busy || locked || pending());
    const allowOriginalRetry = originalPending() && notFound && !!marker?.bodySha256;
    fields.disabled = busy || locked || pending() && !allowOriginalRetry;
    const csv = entry.value === privateCsvEntry, fromLibrary = !!entry.value && !csv;
    const byTopic = entry.value === topicEntry, discovery = entry.value === discoveryEntry;
    const discoverySource = object(config.public_discovery);
    const discoveryMethods = Array.isArray(discoverySource.allowed_methods) ? discoverySource.allowed_methods.map(string) : [];
    discoveryCap.max = String(Number(discoverySource.max_http_gets) || 0);
    discoveryField.hidden = discoveryCap.disabled = !discovery;
    fitField.hidden = fitLimit.disabled = discovery || !(Number(config.max_fit_attempts) > 0);
    presetChoices[1].use.hidden = discovery || fitLimit.disabled || !Array.isArray(config.allowed_methods)
      || !config.allowed_methods.includes("data.ridge-random-validation");
    const entries = Array.isArray(config.library_entries) ? config.library_entries.map(object) : [];
    const selected = entries.find(item => item.entry_id === entry.value), matbenchLibrary = object(selected?.scope).dataset === "matbench_steels";
    const eligibleEntries = byTopic ? entries : selected ? [selected] : [];
    const supports = (item: Obj, key: string) => typeof item[key] === "boolean" ? item[key] === true : typeof object(item.scope).section === "string";
    const csvNotes = csv && object(config.private_csv).method_notes_enabled === true;
    commonPresetNote.hidden = !csv || !Array.isArray(config.allowed_methods) || !config.allowed_methods.includes(commonMethod);
    const discoveryPrivate = discovery && discoverySource.project_private_text_enabled === true;
    const privateSupported = discoveryPrivate || csvNotes || config.project_private_enabled === true && eligibleEntries.some(item => supports(item, "project_private_enabled"));
    const publicEntries = eligibleEntries.filter(item => supports(item, "public_intake_enabled"));
    const publicSupported = config.public_intake_enabled === true && publicEntries.length > 0;
    const providers = new Set(publicEntries.map(item => object(item.scope).dataset === "uci_auto_mpg" ? "UCI" : typeof object(item.scope).section === "string" ? "GovInfo" : ""));
    const provider = providers.size === 1 ? [...providers][0] : "";
    publicLabel.textContent = "允许从" + (provider ? " " + provider + " 官方归档" : "匹配条目的核准官方来源") + "摄取缺少的公开原件（最多一次网络请求）";
    const uciLibrary = object(selected?.scope).dataset === "uci_auto_mpg";
    const privateCount = privateFile.files?.length ?? 0, hasPrivate = privateCount > 0;
    const collectionLimit = discovery ? 1 : Number(object(config.project_private_documents).max_documents) || (csvNotes ? 4 : 1);
    privateFile.multiple = collectionLimit > 1 && privateSupported;
    const followupEligible = csvNotes && Number(object(config.private_csv).max_private_followup_lookups) === 1 && privateCount >= 3
      && privateCount <= collectionLimit && Array.from(privateFile.files ?? []).every(file => /\.(?:txt|md)$/i.test(file.name));
    followupField.hidden = followupAllowance.disabled = followupPresetNote.hidden = !followupEligible;
    if (!followupEligible) followupAllowance.checked = false;
    const pdfEnabled = config.project_private_pdf_enabled === true && eligibleEntries.some(item => item.project_private_pdf_enabled === true);
    const isPdf = /\.pdf$/i.test(privateFile.files?.[0]?.name ?? ""), autoPassages = discoveryPrivate || csvNotes || config.project_private_auto_passages === true;
    privateFile.accept = pdfEnabled ? ".txt,.md,.pdf" : ".txt,.md";
    privateField.querySelector("small")!.textContent = pdfEnabled ? "仅在本项目使用。文本或 Markdown 上限 16 KiB，带文本层的 PDF 上限 128 KiB、16 页。" : "仅在本机原项目内使用。支持 16 KiB 内的 UTF-8 文本或 Markdown。";
    if (privateFile.multiple) privateField.querySelector("small")!.textContent += " 可同时选择最多 " + String(collectionLimit) + " 份不同文本，总计 16 KiB。";
    privateLines.placeholder = isPdf ? "自动检索，或填页码 2" : autoPassages ? "自动检索，或填 2-4" : "留空读取全文，或填 2-4";
    privateLines.pattern = isPdf ? "[1-9][0-9]?(?::(0|[1-9][0-9]{0,5})-[1-9][0-9]{0,5})?" : "[1-9][0-9]*(?:-[1-9][0-9]*)?";
    privateRange.querySelector("small")!.textContent = isPdf ? "可指定物理页码或页内字符范围，例如 2:0-15。页内字符从 0 起，包含起点，截止位置不计入。"
      : autoPassages ? "留空由项目知识库按课题召回段落。指定范围时最多 256 行。" : "从第 1 行起，可选择最多 256 行。";
    privateField.hidden = !privateSupported && !hasPrivate; privateFile.disabled = !privateSupported;
    privateOptions.hidden = !hasPrivate; privateRange.hidden = discovery || privateCount > 1; privateLines.disabled = discovery || !hasPrivate || privateCount > 1 || !privateSupported;
    publicField.hidden = publicGrant.disabled = !publicSupported;
    for (const checkbox of methodList.querySelectorAll<HTMLInputElement>("input")) {
      checkbox.disabled = discovery ? !discoveryMethods.includes(checkbox.value)
        : fitMethods.has(checkbox.value) && (fitLimit.disabled || !(fitLimit.valueAsNumber > 0));
    }
    const missingNotesGrant = csvNotes && hasPrivate && (capActions.valueAsNumber < 2 || capReads.valueAsNumber < 1 || !chosen.has(sourceMethod));
    const discoveryIncomplete = discovery && (discoveryMethods.some(method => !chosen.has(method)) || capActions.valueAsNumber < 3
      || capTools.valueAsNumber < 2 || capReads.valueAsNumber < 1);
    const incompatibleGrant = discoveryIncomplete || missingNotesGrant || matbenchLibrary && (!(capTools.valueAsNumber >= 1) || !(capReads.valueAsNumber >= 1)
      || capActions.valueAsNumber < 2 || !chosen.has(matbenchMethod) || !chosen.has(sourceMethod))
      || uciLibrary && (capTools.valueAsNumber < 2 || capActions.valueAsNumber < 2 || !(fitLimit.valueAsNumber > 0)
        || !chosen.has("data.tabular-quality-audit") || !chosen.has("data.ridge-random-validation") || !chosen.has(sourceMethod));
    libraryHint.hidden = !discovery && !byTopic && !matbenchLibrary && !uciLibrary && !hasPrivate;
    libraryHint.textContent = discovery ? "从 UCI 能源公开目录查找两项测量，按课题选择分析方法并核对出版说明。需要两次工具、一次原件读取和至少三次行动。" +
      (hasPrivate && discoveryPrivate ? " 随附方法资料由本机检索相关段落。" : "")
      : missingNotesGrant ? "同时使用私表与方法资料需至少两次行动、一次原件读取，并允许来源读取工具。" : csvNotes && hasPrivate ? "方法资料与 CSV 一同保存在本项目。工作台按题检索原文并应用可核对的规则。" : hasPrivate && !privateSupported ? "此入口暂不支持私密资料。可更换资料入口，或移除附件后提交。"
      : matbenchLibrary ? matbenchHint : uciLibrary ? "从 UCI 官方资料核验油耗预测。至少授权两次工具调用、两次行动，保留表格审计、随机交叉验证和来源读取工具。请在工具预算开放拟合次数，随机五折共需 10 次。" : topicHint + (discoverySource.source === uciDirectory ? " 想从公开目录找原件，请选「" + publicTopicLabel + "」。" : "");
    if (!libraryHint.hidden) entry.setAttribute("aria-describedby", libraryHint.id);
    else entry.removeAttribute("aria-describedby");
    csvField.hidden = csvHint.hidden = csvFile.disabled = !csv; csvFile.required = csv;
    source.required = !fromLibrary && !csv; fileField.hidden = sourceHint.hidden = more.hidden = !source.required;
    source.disabled = original.disabled = knowledgeHash.disabled = !source.required;
    const attached = source.required && !!original.files?.length;
    for (const control of originalFields) { control.disabled = !attached; control.required = attached; }
    const invalidDiscoveryFile = discovery && hasPrivate && (privateCount !== 1 || !/\.(txt|md)$/i.test(privateFile.files?.[0]?.name ?? ""));
    submit.disabled = fields.disabled || incompatibleGrant || invalidDiscoveryFile || hasPrivate && !privateSupported || !chosen.size || !question.value.trim() || source.required && !source.files?.length || csv && !csvFile.files?.length;
    submit.textContent = allowOriginalRetry ? "用原资料重试同一请求" : "授权并开始研究";
    check.hidden = !marker || terminal; check.disabled = busy || config.enabled !== true;
    newAfterPublicFailure.hidden = !marker?.publicFailure || terminal; newAfterPublicFailure.disabled = busy || locked;
    const onFixed = !!projectId && projectId === comparisonReceipt.project_id;
    const retryReport = renderResearchDelivery(deliveryView, onFixed ? comparisonReceipt : receipt, projectId);
    resume.hidden = !(retryReport && !onFixed) && (!originalPending() || !recoverable()); resume.disabled = busy || recoverLocked;
    resume.textContent = retryReport && !onFixed ? "继续生成原成果" : "继续原运行";
    const batch = object(receipt.batch), steps = Array.isArray(batch.steps) ? batch.steps.map(object) : [];
    const stoppedForMissing = receipt.status === "waiting" && object(batch.stop).code === "MISSING_EVIDENCE"
      && steps.length > 0 && steps.every(step => step.status === "completed");
    const authorization = object(receipt.authorization), usage = object(batch.usage), sourceScope = object(object(batch.knowledge).source_scope);
    const canSupply = stoppedForMissing && Number(authorization.max_actions) > steps.length
      && Number(authorization.max_evidence_reads) > Number(usage.evidence_reads);
    const privateCsv = object(object(receipt.selection).project_private_csv), csvRoles = object(privateCsv.roles);
    const header = Array.isArray(privateCsv.header) ? privateCsv.header.filter((name): name is string => typeof name === "string") : [];
    const roleRequestId = string(record.role_supply_request_id), rolesEnabled = object(config.private_csv).roles_enabled === true && header.length > 0
      && (object(batch.stop).code === "PRIVATE_CSV_INPUT_REQUIRED" || requestPattern.test(roleRequestId));
    const privateSource = object(receipt.private_source), autoSelection = object(privateSource.automatic_selection);
    const collection = privateSource.schema_version === "project-private-document-collection-v1";
    const passageDocuments = collection && Array.isArray(privateSource.documents) ? privateSource.documents.map(object)
      .filter(doc => typeof doc.file_name === "string" && hashPattern.test(string(doc.sha256)))
      .map(doc => ({ file: string(doc.file_name), sha: string(doc.sha256) })) : [];
    const followup = object(object(object(batch.outcome).findings).group_record);
    const observedRequestId = string(record.observed_supply_request_id), lookupSha = string(followup.result_sha256);
    const heldCandidates = Array.isArray(followup.hits) ? followup.hits.map(object).flatMap(hit => {
      const doc = passageDocuments.find(item => item.sha === hit.document_sha256), range = object(hit.locator);
      return hit.matches_observed_group === true && doc && range.kind === "text_lines" && /^[1-9][0-9]*(?:-[1-9][0-9]*)?$/.test(string(range.value))
        ? [{ ...doc, line: string(range.value) }] : [];
    }) : [];
    const spareRead = Number(authorization.max_actions) > steps.length
      && Number(authorization.max_evidence_reads) > Number(usage.evidence_reads);
    const observedEnabled = collection && heldCandidates.length > 0
      && followup.status === "PRIVATE_RECORD_AMBIGUOUS" && followup.lookup_count === 1 && hashPattern.test(lookupSha)
      && (requestPattern.test(observedRequestId) || object(config.private_csv).observed_record_supply_enabled === true
        && object(batch.stop).code === followup.status && spareRead);
    const passageRequestId = string(record.passage_supply_request_id);
    const passageSupported = config.project_private_passage_supply_enabled === true
      && (!collection || config.project_private_collection_passage_supply_enabled === true && passageDocuments.length >= 2);
    const passageEnabled = privateSource.status === "waiting"
      && ["PROJECT_PRIVATE_NO_MATCH", "PROJECT_PRIVATE_AMBIGUOUS"].includes(string(autoSelection.code))
      && (requestPattern.test(passageRequestId) || passageSupported && object(batch.stop).code === autoSelection.code && spareRead);
    const names = (value: unknown): string[] => Array.isArray(value) ? value.filter((name): name is string => typeof name === "string") : [];
    supply.update({ adaptiveId: marker?.id ?? "", projectId: string(receipt.project_id), activeProjectId: projectId,
      sourceSha256: string(observedEnabled ? followup.manifest_sha256 : passageEnabled ? privateSource.sha256 : rolesEnabled ? privateCsv.sha256 : sourceScope.source_sha256),
      requestId: observedEnabled ? observedRequestId : passageEnabled ? passageRequestId : rolesEnabled ? roleRequestId : string(record.supply_request_id),
      ...(observedEnabled ? { lookupSha, passageDocuments: heldCandidates } : {}),
      ...(passageEnabled ? { passageFile: string(privateSource.file_name), passageDocuments } : {}),
      ...(rolesEnabled ? { roles: { header, target: string(csvRoles.target), features: names(csvRoles.features), groups: names(csvRoles.groups) } } : {}),
      autoLocate: config.matbench_locator_enabled === true && object(receipt.selection).method_id === matbenchMethod,
      enabled: terminal && (observedEnabled || passageEnabled || rolesEnabled || config.supply_enabled === true && (canSupply || requestPattern.test(string(record.supply_request_id)))) }, locked || busy, recoverLocked || busy);
    const comparable = config.compare_enabled === true && !object(receipt.selection).project_private_csv && !receipt.private_source && !object(receipt.library).private_source && terminal && (receipt.status === "completed" || stoppedForMissing || receipt.status === "waiting" && object(batch.stop).code === "METHOD_SELECTION_WAITING")
      && hashPattern.test(string(batch.comparison_sha256));
    compare.hidden = !(onFixed && retryReport) && (!comparable || !!comparisonReceipt.project_id);
    compare.disabled = busy || (onFixed && retryReport ? recoverLocked : comparisonPending() ? recoverLocked || !comparisonChecked : locked);
    compare.textContent = onFixed && retryReport ? "继续生成固定对照报告" : comparisonPending() ? "按原 ID 继续固定对照" : "按同等预算运行固定对照";
    checkComparison.hidden = !comparisonPending(); checkComparison.disabled = busy;
    openResult.hidden = !projectId || ![receipt.project_id, comparisonReceipt.project_id].includes(projectId);
    openResult.textContent = comparisonReceipt.project_id ? "查看固定与接续对照 →" : "查看研究行动和原件 →";
    const childResult = !onFixed && supply.hasResult(string(receipt.request_id), projectId);
    if (childResult && resultView.parentElement !== earlierStage) { earlierStage.open = false; earlierStage.append(resultView); }
    if (!childResult && resultView.parentElement === earlierStage) section.insertBefore(resultView, supply.element);
    earlierStage.hidden = !childResult;
    resultView.hidden = !status.textContent;
  }

  async function attachment(): Promise<Obj | null> {
    const file = original.files?.[0]; if (!file) return null;
    return (await readResearchOriginal(file, { origin: originalUrl.value, license: license.value, lines: lines.value, purpose: purpose.value }, host.encode)).evidence;
  }

  async function privateCsvPacket(file: File): Promise<Obj> {
    const cap = Number(object(config.private_csv).max_bytes);
    if (!file.size || file.size > cap || !/\.csv$/i.test(file.name))
      throw Error("请选择 " + String(cap / 1024) + " KiB 内带表头的非空 .csv 文件。");
    const bytes = new Uint8Array(await file.arrayBuffer());
    return { encoding: privateCsvEncoding, file_name: file.name, sha256: await host.sha256(bytes), bytes_base64: host.encode(bytes) };
  }

  async function packet(file: File): Promise<Obj> {
    if (!file.size || file.size > Number(config.max_packet_bytes)) throw Error("请选择符合大小上限的非空资料包。");
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (object(config.source_encodings)["m4-hourly-source-v1"] === m4Encoding) {
      let envelope: Obj = {};
      try { envelope = object(JSON.parse(new TextDecoder().decode(bytes))); } catch { /* The host validates original packets. */ }
      if (envelope.encoding === m4Encoding) {
        if (Object.keys(envelope).sort().join() !== "encoding,gzip_sha256,packet_base64,sha256"
            || ![envelope.sha256, envelope.gzip_sha256].every(value => hashPattern.test(string(value)))
            || typeof envelope.packet_base64 !== "string") throw Error("M4 压缩资料包缺少完整的来源指纹。");
        return envelope;
      }
    }
    return { sha256: await host.sha256(bytes), packet_base64: host.encode(bytes) };
  }

  function showReceipt(next: Obj): void {
    if (next.request_id !== marker?.id || !next.project_id) throw Error("回执身份待核对。请保留原请求 ID。");
    receipt = next; terminal = true; notFound = false;
    const selection = object(receipt.selection), outcome = string(receipt.status);
    const title = host.methodTitle(string(selection.method_id));
    const library = object(receipt.library), topicUsage = object(object(receipt.topic_intake).usage);
    const libraryNote = typeof topicUsage.oks_lookups === "number" ? `累计查阅本机资料库 ${topicUsage.oks_lookups} 次。`
      : library.lookup_count === 1 ? "实际查阅资料库 1 次。" : "";
    const acquired = object(library.public_acquisition), privateSource = object(receipt.private_source ?? library.private_source);
    const provider = acquired.entry_id === "uci-auto-mpg-ridge" || acquired.schema_version === "uci-auto-mpg-public-acquisition-v1" ? "UCI" : "GovInfo";
    const publicNote = acquired.mode === "official_http" ? "已从 " + provider + " 获取公开原件。" : acquired.mode === "cache" ? "已采用缓存的公开原件。"
      : acquired.mode === "catalog" ? "已采用目录中的公开原件。" : "";
    const acquiredCount = acquired.http_gets;
    const acquisitionNote = typeof acquiredCount === "number" ? "公开取件 " + acquiredCount + " 次。" : publicNote;
    const privateNote = privateSource.lookup_count === 1 ? "已运行本项目的私密资料检索。" : "";
    const label = object(object(receipt.batch).stop).code === "PRIVATE_CSV_INPUT_REQUIRED" ? "等待补全实验条件" : statuses[outcome] ?? outcome;
    status.textContent = `${label} · 已选${title ? "「" + title + "」" : "配方"}。${libraryNote}${acquisitionNote}${privateNote}`;
  }

  function showComparison(next: Obj): void {
    const comparison = string(object(next.batch).comparison_sha256);
    if (next.request_id !== marker?.comparisonId || next.adaptive_request_id !== marker?.id || !next.project_id
        || !hashPattern.test(comparison) || comparison !== object(receipt.batch).comparison_sha256)
      throw Error("两个运行的来源、工具与起始额度有待核对。");
    comparisonReceipt = next;
    comparisonNote.textContent = "固定对照已保存。两次运行使用相同问题、资料、工具和起始额度。";
  }

  async function reconcileComparison(): Promise<void> {
    if (!marker?.comparisonId) return;
    const saved = await host.read(marker.comparisonId);
    if (saved && object(saved.intent).request_id !== marker.comparisonId) throw Error("固定对照的记录身份有待核对。");
    comparisonRecord = saved; comparisonChecked = true;
    if (saved?.status === "completed") showComparison(object(saved.result));
    else comparisonNote.textContent = saved ? "固定对照待接续。" : "尚未读到固定对照的回执，可按原 ID 核对或继续。";
  }

  async function reconcile(): Promise<void> {
    if (!marker) return;
    const saved = await host.read(marker.id);
    record = saved ?? {}; notFound = !saved;
    if (!saved) {
      status.textContent = marker.publicFailure ? publicFailureMessage(marker.id, marker.publicFailure) : marker.bodySha256 ? "尚未读到原运行。可再次核对，或重新选择相同资料并用原 ID 重试。" : "尚未读到原运行。可按原 ID 再次核对。";
      if (marker.bodySha256) editor.open = true;
      return;
    }
    const intent = object(saved.intent);
    if (intent.request_id !== marker.id) throw Error("保存记录与原 ID 不一致，需核对。");
    const adaptiveId = string(intent.adaptive_request_id);
    if (requestPattern.test(adaptiveId) && adaptiveId !== marker.id && adaptiveId !== marker.comparisonId) {
      store({ id: adaptiveId, bodySha256: null, comparisonId: marker.id });
      lookedUp = adaptiveId;
      await reconcile();
      return;
    }
    const result = object(saved.result);
    if (captureRetainedTopic(result)) return;
    if (saved.status === "completed" && result.request_id === marker.id) {
      showReceipt(result);
      const fixedId = string(saved.comparison_request_id);
      if (requestPattern.test(fixedId)) store({ ...marker, comparisonId: fixedId });
      if (marker?.comparisonId) await reconcileComparison();
    }
    else {
      const current = string(saved.status);
      status.textContent = `${statuses[current] ?? "原运行待核对"} · 原请求 ${marker.id}`;
    }
  }

  async function checkOriginal(): Promise<void> {
    if (!marker || busy) return;
    lookedUp = marker.id; busy = true; controls();
    try { await reconcile(); }
    catch (error) {
      if (error instanceof ResearchStartError) { record = {}; notFound = false; status.textContent = error.message; }
      else status.textContent = "未取得原运行状态，可继续核对原请求。";
    }
    finally { busy = false; controls(); host.changed(); }
  }

  async function execute(route: "research-start" | "research-start-library" | "research-start-resume", body: Obj): Promise<void> {
    try {
      const result = await host.command(route, body);
      if (captureRetainedTopic(result)) return;
      if (route === "research-start-library" && result.status === "waiting" && result.project_id === null) {
        const library = object(result.library), code = string(library.code);
        if (marker && publicFailureReason(code)) {
          store({ ...marker, publicFailure: code }); notFound = true;
          status.textContent = publicFailureMessage(string(body.request_id), code);
          return;
        }
        store(null); notFound = false;
        switch (library.code) {
          case "UCI_DIRECTORY_UNSUPPORTED_QUESTION":
            status.textContent = "请明确两项测量和要回答的样本线性关联问题。"; break;
          case "UCI_DIRECTORY_NO_MATCH":
          case "UCI_DIRECTORY_SCOPE_UNSUPPORTED":
            status.textContent = "UCI 能源目录暂无同时支持这两项测量、具备开放许可和可执行配方的原表。"; break;
          case "UCI_DIRECTORY_AMBIGUOUS":
            status.textContent = "多份公开原表支持这两项测量。请补充所需测量范围。"; break;
          case "UCI_DIRECTORY_GET_LIMIT":
            status.textContent = "本次公开取件预算已到上限，已保存获取回执。"; break;
          case "OKS_NO_MATCH":
            status.textContent = "知识库中没有与课题匹配的已核准条目。可调整课题或上传资料包。"; break;
          case "OKS_ENTRY_AMBIGUOUS":
            status.textContent = "课题匹配多个已核准条目。请缩小问题范围或选择一个具体资料入口。"; break;
          case "GOVINFO_HEADING_AMBIGUOUS": {
            const matches = Array.isArray(library.public_heading_candidates) ? library.public_heading_candidates.map(object) : [];
            const numbers = matches.filter(row => typeof row.section === "string").map(row => "§ " + String(row.section));
            status.textContent = "这个标题在本卷匹配 " + String(library.matching_count) + " 个独立条目。"
              + (numbers.length ? "候选包括 " + numbers.join("、") + "。" : "") + "可补充更具体的标题措辞或节号。"; break;
          }
          case "GOVINFO_HEADING_NOT_FOUND":
            status.textContent = "在 2025 年 CFR 第 17 篇第 1 卷的 733 个独立标题中没有找到这段措辞。请补充其他原始标题或对应资料。"; break;
          case "GOVINFO_SECTION_NOT_FOUND":
            status.textContent = "在本卷找不到所问节号的独立原文标题。可补充正确的年度、卷或该条的原件。"; break;
          case "OKS_QUESTION_SCOPE_MISMATCH":
            status.textContent = "问题需要与这个资料入口的适用范围一致。"; break;
          default:
            status.textContent = body.entry_id ? "未在指定资料入口找到可核验的原件与配方，可补齐资料后再提交。"
              : "知识库未能核验本次研究的原件与配方，可检查资料或上传资料包。";
        }
        return;
      }
      if (["preparing", "incomplete", "interrupted", "needs_review"].includes(string(result.status))) await reconcile();
      else showReceipt(result);
      if (terminal) {
        form.reset(); editor.open = false;
        positiveFitBudget = false; chosen.clear();
        for (const checkbox of methodList.querySelectorAll<HTMLInputElement>("input")) if (checkbox.checked) chosen.add(checkbox.value);
      }
    } catch (error) {
      try { await reconcile(); }
      catch (readError) {
        notFound = false;
        if (readError instanceof ResearchStartError) record = {};
      }
      if (!terminal) {
        const message = error instanceof Error ? error.message : "没有取得完整回执。";
        if (route !== "research-start-resume" && notFound && error instanceof ResearchStartError && error.preflightRejected) {
          store(null); notFound = false;
          status.textContent = message + " 可修改资料或授权再提交。";
        } else status.textContent = message + " 保留原请求核对。";
      }
    }
  }

  function captureRetainedTopic(result: Obj): boolean {
    if (!topicDraft.accept(result)) return false;
    store(null); record = {}; receipt = {}; notFound = false;
    question.value = ""; status.textContent = "";
    return true;
  }

  async function resumeRetainedTopic(id: string, revision: number): Promise<void> {
    if (busy || locked || pending()) return;
    store({ id, bodySha256: null });
    terminal = notFound = false; lookedUp = id;
    busy = true; controls();
    try { await execute("research-start-resume", { request_id: id, lookup_revision: revision }); }
    finally { busy = false; controls(); host.changed(); }
  }

  function presetLimits(plan: typeof presetChoices[number]["plan"]) {
    return { tools: Math.min(plan.tools, Number(config.max_tool_calls)), reads: Math.min(plan.reads, Number(config.max_evidence_reads)),
      actions: Math.min(plan.actions, Number(config.max_actions)), fits: Math.min(plan.fits, Number(config.max_fit_attempts) || 0) };
  }
  for (const { plan, use } of presetChoices) use.addEventListener("click", () => {
    const limits = presetLimits(plan);
    followupAllowance.checked = !followupAllowance.disabled && plan.fits === 0;
    if (!commonPresetNote.hidden) {
      const common = [...methodList.querySelectorAll<HTMLInputElement>("input")].find(item => item.value === commonMethod);
      if (common) {
        common.checked = plan.fits === 0;
        if (common.checked) chosen.add(commonMethod); else chosen.delete(commonMethod);
      }
    }
    capTools.value = String(limits.tools); capReads.value = String(limits.reads); capActions.value = String(limits.actions);
    fitLimit.value = String(limits.fits); fitLimit.dispatchEvent(new Event("input"));
  });

  removePrivate.addEventListener("click", () => { privateFile.value = ""; privateLines.value = ""; controls(); });
  privateFile.addEventListener("change", () => { privateLines.value = ""; followupAllowance.checked = false; controls(); });
  fitLimit.addEventListener("input", () => {
    const enabled = fitLimit.valueAsNumber > 0;
    if (enabled !== positiveFitBudget) {
      for (const checkbox of methodList.querySelectorAll<HTMLInputElement>("input")) {
        if (!fitMethods.has(checkbox.value)) continue;
        checkbox.checked = enabled;
        if (enabled) chosen.add(checkbox.value); else chosen.delete(checkbox.value);
      }
      positiveFitBudget = enabled;
    }
    controls();
  });
  form.addEventListener("input", controls);
  form.addEventListener("submit", event => { event.preventDefault(); void (async () => {
    const csv = entry.value === privateCsvEntry, discovery = entry.value === discoveryEntry;
    const file = csv ? csvFile.files?.[0] : source.files?.[0], entryId = csv ? "" : entry.value;
    if (submit.disabled || !file && !entryId || !form.reportValidity()) return;
    const retrying = originalPending() && notFound;
    const id = retrying && marker ? marker.id : host.requestId();
    const configuredDiscoveryMethods = object(config.public_discovery).allowed_methods;
    const allowedMethods = discovery && Array.isArray(configuredDiscoveryMethods)
      ? configuredDiscoveryMethods.map(string).filter(id => chosen.has(id)) : [...chosen];
    const authorization = { budget_ref: budget.value.trim(), max_tool_calls: capTools.valueAsNumber,
      max_evidence_reads: capReads.valueAsNumber, max_actions: capActions.valueAsNumber, allowed_methods: allowedMethods.sort(),
      ...(!discovery && config.max_fit_attempts && fitLimit.valueAsNumber > 0 ? { max_fit_attempts: fitLimit.valueAsNumber } : {}),
      ...(!followupAllowance.disabled && followupAllowance.checked ? { max_private_followup_lookups: 1 } : {}),
      ...(!restartGrant.disabled && restartGrant.checked ? { resume_on_restart: true } : {}) };
    const submittedQuestion = question.value.trim(), knowledge = knowledgeHash.value.trim();
    const csvNotes = csv && object(config.private_csv).method_notes_enabled === true;
    const privateAttachments = (entryId || csvNotes) && !privateFile.disabled ? Array.from(privateFile.files ?? []) : [];
    const privateSelection = discovery ? "" : privateLines.value, acquirePublic = !publicGrant.disabled && publicGrant.checked;
    busy = true; controls();
    try {
      const privateInput = privateAttachments.length ? { project_private: await readProjectPrivateFiles(privateAttachments, privateSelection, host.encode,
        discovery || csvNotes || config.project_private_auto_passages === true, privateFile.accept.includes(".pdf"),
        discovery ? 1 : Number(object(config.project_private_documents).max_documents) || (csvNotes ? 4 : 1)) } : {};
      const body: Obj = entryId ? { request_id: id, question: submittedQuestion,
        ...(entryId === topicEntry || discovery ? {} : { entry_id: entryId }), authorization, ...privateInput,
        ...(discovery ? { public_discovery: { source: uciDirectory, max_http_gets: discoveryCap.valueAsNumber } } : {}),
        ...(entryId === topicEntry && !privateAttachments.length && !acquirePublic && config.retain_public_topics === true ? { retain_waiting: true } : {}),
        ...(acquirePublic ? { public_intake: { max_http_gets: 1 } } : {}) }
        : { request_id: id, question: submittedQuestion, source: csv ? await privateCsvPacket(file!) : await packet(file!), authorization, ...privateInput,
          evidence: csv ? null : await attachment(), knowledge_scope: !csv && knowledge ? { source_sha256: knowledge, document_id: null } : null };
      const encoded = new TextEncoder().encode(JSON.stringify(body));
      if (encoded.byteLength > Number(config.max_request_bytes)) throw Error("资料包与原件的总请求超过上传上限。");
      const bodySha256 = await host.sha256(encoded);
      if (retrying && bodySha256 !== marker?.bodySha256) throw Error("所选资料、问题或授权与原请求不同，需恢复原内容。");
      if (locked) throw Error("工作台状态已变化，请先核对已有请求。");
      store({ id, bodySha256, ...(retrying && marker?.publicFailure ? { publicFailure: marker.publicFailure } : {}) }); receipt = {}; record = {}; terminal = notFound = false; lookedUp = id;
      comparisonRecord = null; comparisonReceipt = {}; comparisonChecked = false; comparisonNote.textContent = "";
      status.textContent = "已提交本次授权，等待真实运行回执。"; controls(); host.changed();
      await execute(entryId ? "research-start-library" : "research-start", body);
    } catch (error) { status.textContent = error instanceof Error ? error.message : "资料准备未完成。"; }
    finally { busy = false; controls(); host.changed(); }
  })(); });

  newAfterPublicFailure.addEventListener("click", () => {
    if (newAfterPublicFailure.disabled || !marker?.publicFailure) return;
    const priorId = marker.id; store(null); notFound = false; publicGrant.checked = false;
    status.textContent = "上次公开摄取的记录保存在原请求 " + priorId + "。请填写新课题并确认新授权。";
    controls(); host.changed(); editor.open = true; question.focus();
  });
  check.addEventListener("click", () => { void checkOriginal(); });
  checkComparison.addEventListener("click", () => { void checkOriginal(); });
  resume.addEventListener("click", () => { void (async () => {
    if (resume.disabled || !marker || busy) return;
    busy = true; controls();
    try { await execute("research-start-resume", { request_id: marker.id }); }
    finally { busy = false; controls(); host.changed(); }
  })(); });

  compare.addEventListener("click", () => { void (async () => {
    if (compare.disabled || !marker || busy) return;
    const adaptiveId = marker.id, fixedId = marker.comparisonId ?? host.requestId();
    store({ ...marker, comparisonId: fixedId });
    busy = true; controls(); host.changed();
    comparisonNote.textContent = "已授权固定流程，等待对照回执。";
    try {
      const result = comparisonRecord || comparisonReceipt.project_id ? await host.command("research-start-resume", { request_id: fixedId })
        : await host.command("research-start-compare", { request_id: fixedId, adaptive_request_id: adaptiveId });
      if (["preparing", "incomplete", "interrupted", "needs_review"].includes(string(result.status))) await reconcileComparison();
      else showComparison(result);
    } catch (error) {
      try { await reconcile(); }
      catch { comparisonChecked = false; }
      if (!comparisonReceipt.project_id) comparisonNote.textContent = error instanceof Error ? error.message : "固定对照待核对。";
    } finally { busy = false; controls(); host.changed(); }
  })(); });

  return { element: section, pending, setLocked(start, recover) { locked = start; recoverLocked = recover; controls(); },
    scopeTopic(active) { topicProjectId = active; topicDraft.update(active, config.retain_public_topics === true, true); }, update(nextConfig, project, pendingRequests = []) {
    config = nextConfig; section.hidden = config.enabled !== true; topicProjectId = projectId = string(project.id);
    if (section.hidden) return;
    if (!initialized) {
      editor.open = !projectId;
      capActions.defaultValue = String(Math.min(3, Number(config.max_actions)));
      initialized = true;
    }
    restartField.hidden = restartGrant.disabled = config.resume_on_restart_enabled !== true;
    fitField.hidden = !(Number(config.max_fit_attempts) > 0); fitLimit.disabled = fitField.hidden;
    fitLimit.max = String(Number(config.max_fit_attempts) || 0);
    question.maxLength = Number(config.max_question_chars); capTools.max = String(config.max_tool_calls);
    capReads.max = String(config.max_evidence_reads); capActions.max = String(config.max_actions);
    const schemas = Array.isArray(config.source_schemas) ? config.source_schemas.map(string) : [];
    sourceHint.textContent = `支持${schemas.map(schema => sourceNames[schema] ?? schema).join("、")}。单包上限 ${Number(config.max_packet_bytes) / (1024 * 1024)} MiB。`;
    note.textContent = "工作台会核验资料并选择配方，按反馈继续。最多使用上方授权次数。";
    const entries = Array.isArray(config.library_entries) ? config.library_entries.map(object).filter(item => requestPattern.test(string(item.entry_id))) : [];
    const choices = entries.map(item => [string(item.entry_id), string(item.label) || string(item.entry_id)]);
    const catalogAvailable = choices.length > 0;
    const privateCsv = object(config.private_csv), csvEnabled = privateCsv.encoding === privateCsvEncoding && Number(privateCsv.max_bytes) > 0;
    csvHint.textContent = "仅保存在本机原项目内。可上传 " + String(Number(privateCsv.max_bytes) / 1024)
      + " KiB 内带表头的 CSV。比较目标关联时可在课题中要求按共同完整行重新计算，再勾选该工具并允许至少三次行动和工具调用。预测课题请写明目标列、特征列和需要按组验证的列。";
    const discoveryEnabled = object(config.public_discovery).source === uciDirectory;
    const choiceKey = JSON.stringify([choices, csvEnabled, discoveryEnabled]);
    libraryField.hidden = !catalogAvailable && !csvEnabled && !discoveryEnabled;
    if (libraryKey !== choiceKey) {
      const previous = libraryKey ? entry.value : null;
      const defaultEntry = catalogAvailable ? topicEntry : csvEnabled ? privateCsvEntry : discoveryEnabled ? discoveryEntry : "";
      const items = [...(catalogAvailable ? [[topicEntry, "按课题从知识库检索"], ...choices] : []),
        ...(discoveryEnabled ? [[discoveryEntry, publicTopicLabel]] : []),
        ...(csvEnabled ? [[privateCsvEntry, "上传项目私密 CSV"]] : []), ["", "上传已登记格式的资料包"]];
      libraryKey = choiceKey; entry.replaceChildren();
      for (const [id, label] of items) {
        const option = el("option", "", label); option.value = id; option.defaultSelected = id === defaultEntry; entry.append(option);
      }
      entry.value = previous !== null && items.some(([id]) => id === previous) ? previous : defaultEntry;
    }
    const methods = Array.isArray(config.allowed_methods) ? config.allowed_methods.filter((id): id is string => typeof id === "string") : [];
    for (const { plan, use, detail } of presetChoices) {
      const { tools, reads, actions, fits } = presetLimits(plan);
      use.hidden = plan.fits > 0 && (fits < 10 || !methods.includes("data.ridge-random-validation"));
      detail.textContent = tools + " 次工具 · " + reads + " 次读证 · " + actions + " 次行动 · " + fits + " 次拟合";
    }
    if (optionsKey !== JSON.stringify(methods)) {
      optionsKey = JSON.stringify(methods); chosen.clear(); methodList.replaceChildren();
      for (const id of methods) {
        const row = el("label", "local-checkbox"), checkbox = el("input"); checkbox.type = "checkbox"; checkbox.value = id; checkbox.checked = checkbox.defaultChecked = !fitMethods.has(id) && id !== commonMethod;
        if (checkbox.checked) chosen.add(id);
        checkbox.addEventListener("change", () => { if (checkbox.checked) chosen.add(id); else chosen.delete(id); controls(); });
        row.append(checkbox, el("span", "", host.methodTitle(id))); methodList.append(row);
      }
    }
    const activeRequest = projectId ? string(config.active_request_id) : "";
    if (marker && terminal && !busy && !pending() && requestPattern.test(activeRequest)
        && activeRequest !== marker.id && activeRequest !== marker.comparisonId
        && projectId !== receipt.project_id && projectId !== comparisonReceipt.project_id) {
      store({ id: activeRequest, bodySha256: null }); terminal = notFound = false; lookedUp = "";
      record = {}; receipt = {}; comparisonReceipt = {}; comparisonRecord = null; comparisonChecked = false;
      comparisonNote.textContent = ""; status.textContent = "正在读取本项目保存的研究回执。";
    }
    if (!marker) {
      const pendingStart = pendingRequests.filter(item => item.command === "research_start");
      const pendingSupply = pendingRequests.filter(item => item.command === "research_supply");
      const id = pendingSupply.length === 1 ? string(pendingSupply[0].adaptive_request_id)
        : pendingStart.length === 1 ? string(pendingStart[0].request_id) : requestPattern.test(activeRequest) ? activeRequest : supply.parentId();
      if (requestPattern.test(id)) store({ id, bodySha256: null });
    }
    controls();
    if (marker && lookedUp !== marker.id) void checkOriginal();
  } };
}
