import { el } from "./dom";
import { createPrivateCsvRoleFields, type CsvColumns } from "./private-csv-roles";
import { renderResearchDelivery } from "./local-research-delivery";
import { readResearchOriginal, ResearchStartError } from "./research-original";

type Obj = Record<string, unknown>;
type PassageDocument = { file: string; sha: string; line?: string };
const optionValue = (doc: PassageDocument): string => doc.line ? doc.sha + ":" + doc.line : doc.sha;
type Binding = { adaptiveId: string; projectId: string; activeProjectId: string; sourceSha256: string; enabled: boolean; autoLocate: boolean; roles?: CsvColumns; passageFile?: string; passageDocuments?: PassageDocument[]; lookupSha?: string; requestId?: string };
type Marker = { parent: string; id: string; bodySha256: string | null };
type SupplyRoute = "research-start-supply" | "research-start-supply-resume" | "research-start-roles" | "research-start-roles-resume" | "research-start-passages" | "research-start-passages-resume";
type Host = {
  submit(route: SupplyRoute, body: Obj): Promise<Obj>;
  read(id: string): Promise<Obj | null>;
  locate(body: Obj): Promise<Obj>;
  activate(projectId: string): Promise<void>;
  changed(): void;
  encode(bytes: Uint8Array): string;
  sha256(bytes: Uint8Array): Promise<string>;
  requestId(): string;
};
const storageKey = "autoresearch.local-research-supply.v1";
const isId = (value: unknown): value is string => typeof value === "string" && /^[A-Za-z0-9_.:-]{1,160}$/.test(value);
const isHash = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const obj = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};

function field(name: string, element: HTMLElement): HTMLElement {
  const label = el("label", "local-field"); label.append(el("span", "local-label", name), element); return label;
}

function readMarker(): Marker | null {
  try {
    const seen = obj(JSON.parse(sessionStorage.getItem(storageKey) ?? "null"));
    if (isId(seen.id) && isId(seen.parent) && (seen.bodySha256 === null || isHash(seen.bodySha256)))
      return { id: seen.id, parent: seen.parent, bodySha256: seen.bodySha256 };
  } catch { /* Accepted supply can still be found through the original run. */ }
  return null;
}

export function createLocalResearchSupply(host: Host): {
  element: HTMLElement; update(binding: Binding, locked: boolean, recoverLocked: boolean): void; pending(): boolean; parentId(): string; hasResult(parent: string, project: string): boolean;
} {
  const section = el("section", "research-supply"); section.hidden = true;
  const editor = el("details", "local-advanced"), summary = el("summary", "", "补交已指定的原件并继续"); editor.append(summary);
  const form = el("form"), fields = el("fieldset", "local-fieldset"), source = el("input"), origin = el("input"), note = el("input"), lines = el("input"), purpose = el("input");
  const companion = el("input"); companion.type = "file"; companion.accept = ".gz,.csv,.json,.txt,application/gzip";
  const companionField = field("配套成分表（用于自动定位）", companion), manualFields = el("div", "local-fieldset");
  source.type = "file"; source.accept = ".txt,.md,.json,.csv,text/plain";
  for (const control of [origin, note, lines, purpose]) { control.type = "text"; control.required = true; }
  source.required = true; origin.maxLength = 2000; note.maxLength = 500; purpose.maxLength = 400;
  lines.pattern = "[1-9][0-9]*(?:-[1-9][0-9]*)?"; lines.placeholder = "12-18";
  const expected = el("p", "detail-note");
  manualFields.append(field("原件出处 URL 或本地标识", origin), field("使用许可或访问说明", note),
    field("允许读取的行号范围", lines), field("希望用原件核对什么", purpose));
  const sourceField = field("缺失的文本原件", source), roleFields = createPrivateCsvRoleFields();
  const passage = el("div", "local-fieldset"), passageLines = el("input"), openOriginal = el("a", "text-button", "下载已封存的私密原件");
  const viewLines = el("button", "text-button", "查看带行号的原文"), numbered = el("pre", "private-source-lines");
  const chooseDocument = el("select"), docField = field("选择本项目中的原件", chooseDocument);
  const passageLabel = field("确认要读取的行号", passageLines);
  passageLines.required = true; passageLines.type = "text"; passageLines.maxLength = 32;
  viewLines.type = "button"; numbered.hidden = true;
  passage.append(docField, openOriginal, viewLines, numbered, passageLabel); fields.append(expected, sourceField, companionField, manualFields, roleFields.element, passage);
  const submit = el("button", "action-button primary", "按原授权补交并读证"); submit.type = "submit";
  form.append(fields, submit); editor.append(form); section.append(editor);
  const switchProject = el("button", "text-button", "切回等待补证的原项目"), check = el("button", "text-button", "核对原补证请求"), resume = el("button", "action-button", "继续原补证请求");
  switchProject.type = check.type = resume.type = "button";
  const status = el("p", "detail-note"); status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
  const open = el("a", "text-button", "查看同项目补证结果和原件 →"); open.href = "#/research?focus=recipe-batch";
  const actions = el("div", "local-actions"), deliveryView = el("div", "research-delivery"); actions.append(switchProject, check, resume, open); section.append(status, deliveryView, actions);
  let binding: Binding = { adaptiveId: "", projectId: "", activeProjectId: "", sourceSha256: "", enabled: false, autoLocate: false };
  let marker = readMarker(), record: Obj | null = null, complete = false, busy = false, checked = false, locked = true, recoverLocked = true, lookedUp = "";
  let completedReceipt: Obj = {};
  let documentChoices = "";
  const passageMode = (): boolean => !!binding.passageFile || !!binding.passageDocuments?.length;
  const selectedDocument = () => binding.passageDocuments?.find(doc => optionValue(doc) === chooseDocument.value);
  const active = (): boolean => binding.projectId === binding.activeProjectId;
  const forStudy = (): boolean => !!marker && marker.parent === binding.adaptiveId;
  const pending = (): boolean => !!marker && !complete && (!binding.adaptiveId || forStudy());

  function setMarker(next: Marker | null): void {
    marker = next;
    try { if (marker) sessionStorage.setItem(storageKey, JSON.stringify(marker)); else sessionStorage.removeItem(storageKey); }
    catch { /* Server-side accepted requests are durable. */ }
  }

  function controls(): void {
    const known = forStudy(), pendingHere = known && !complete, canRetry = pendingHere && checked && !record && !!marker?.bodySha256;
    section.hidden = !binding.enabled || !isHash(binding.sourceSha256);
    editor.hidden = !active() || complete || pendingHere && !canRetry;
    const choices = active() ? binding.passageDocuments ?? [] : [], key = JSON.stringify(choices);
    if (documentChoices !== key) {
      documentChoices = key; const empty = el("option", "", "请选择原件"); empty.value = ""; chooseDocument.replaceChildren(empty);
      for (const doc of choices) { const option = el("option", "", doc.line ? doc.file + " · 第 " + doc.line + " 行" : doc.file); option.value = optionValue(doc); chooseDocument.append(option); }
      numbered.textContent = ""; numbered.hidden = true;
    }
    chooseDocument.required = choices.length > 0; chooseDocument.disabled = docField.hidden = !chooseDocument.required;
    const roles = !!binding.roles, selectPassage = passageMode(), pdf = /\.pdf$/i.test(binding.passageFile ?? "");
    passage.hidden = !selectPassage; passageLines.disabled = !selectPassage || !!binding.lookupSha; passageLabel.hidden = !!binding.lookupSha; viewLines.hidden = pdf;
    docField.querySelector("span")!.textContent = binding.lookupSha ? "选择与分组结果对应的候选原件" : "选择本项目中的原件";
    passageLabel.querySelector("span")!.textContent = pdf ? "确认要读取的页码或页内字符范围" : "确认要读取的行号";
    passageLines.placeholder = pdf ? "例如 2 或 2:5-15" : "例如 4 或 4-6";
    passageLines.pattern = pdf ? "[1-9][0-9]?(?::(0|[1-9][0-9]{0,5})-[1-9][0-9]{0,5})?" : "[1-9][0-9]*(?:-[1-9][0-9]*)?";
    if (selectPassage && active() && (!choices.length || selectedDocument())) {
      openOriginal.href = "/api/local-workbench/research-start/" + encodeURIComponent(binding.adaptiveId) + "/private-original" + (selectedDocument() ? "/" + selectedDocument()!.sha : "");
      openOriginal.download = selectedDocument()?.file ?? binding.passageFile!;
    } else { openOriginal.removeAttribute("href"); numbered.textContent = ""; numbered.hidden = true; }
    openOriginal.hidden = !openOriginal.hasAttribute("href"); viewLines.disabled = openOriginal.hidden;
    summary.textContent = binding.lookupSha ? "确认分组对应的原件并继续" : selectPassage ? pdf ? "确认私密页并继续研究" : "确认私密段落并继续研究" : roles ? "补充列用途并继续实验" : "补交已指定的原件并继续";
    roleFields.update(active() ? binding.roles : undefined);
    source.required = !roles && !selectPassage; source.disabled = sourceField.hidden = roles || selectPassage;
    companionField.hidden = !binding.autoLocate || selectPassage;
    const automatic = binding.autoLocate && !!companion.files?.length;
    manualFields.hidden = roles || selectPassage || automatic;
    for (const control of [origin, note, lines, purpose]) control.disabled = roles || selectPassage || automatic;
    fields.disabled = busy || locked; submit.disabled = fields.disabled;
    submit.textContent = selectPassage ? "按原授权读取并继续" : roles ? canRetry ? "用相同列重试原请求" : "按原授权继续实验" : canRetry ? "用相同原件重试原补证" : "按原授权补交并读证";
    switchProject.hidden = active() || pendingHere || complete;
    switchProject.disabled = busy || locked;
    check.hidden = !pendingHere; check.disabled = busy;
    const retryReport = renderResearchDelivery(deliveryView, completedReceipt, binding.activeProjectId, roles || selectPassage);
    resume.hidden = !retryReport && (!pendingHere || !record || !["preparing", "incomplete"].includes(String(record.status)));
    resume.disabled = busy || recoverLocked || !active();
    resume.textContent = retryReport ? "继续生成补证报告" : "继续原补证请求";
    open.hidden = !complete || !active();
    expected.textContent = binding.lookupSha ? "候选来自本次分组后的私有检索。核对原件后，研究将沿用原结果，再读取所选段落 1 次。" : selectPassage ? "使用原文件和本项目剩余的原件读取、工具及行动额度。" : roles ? "选择原表中的列。继续实验沿用此项目尚未使用的工具和拟合额度。" : "使用本项目剩余的一次原件读取。原件 SHA-256 为 " + binding.sourceSha256;
  }

  function accept(receipt: Obj): void {
    if (!!binding.roles !== (receipt.kind === "private_csv_roles") || passageMode() !== (receipt.kind === (binding.lookupSha ? "private_observed_record" : "private_passage_lines")) || (binding.lookupSha && receipt.lookup_result_sha256 !== binding.lookupSha) || receipt.request_id !== marker?.id || receipt.adaptive_request_id !== binding.adaptiveId || receipt.project_id !== binding.projectId)
      throw Error("补证回执身份待核对。");
    completedReceipt = receipt; complete = true; form.reset(); editor.open = false;
    const reads = obj(obj(receipt.batch).usage).evidence_reads;
    status.textContent = binding.lookupSha ? "已在原项目保存候选确认、原文和研究回执。" : passageMode() ? "已保存原项目的段落选择和研究回执。" : binding.roles ? "已保存本次列用途与实验回执。" : receipt.status === "completed" && reads === 1 ? "已在原项目读取补交的原件。"
      : "已保存补证回执，请查看原项目的结果或停点。";
  }

  async function lookup(): Promise<void> {
    if (!forStudy() || !marker || busy) return;
    const id = marker.id; lookedUp = id; busy = true; controls();
    try {
      record = await host.read(id); checked = true;
      if (!record) {
        status.textContent = "尚未取得本次补证回执，可继续核对原请求。";
        if (marker.bodySha256) editor.open = true;
      } else {
        const intent = obj(record.intent);
        if (intent.request_id !== id || intent.adaptive_request_id !== binding.adaptiveId || intent.project_id !== binding.projectId)
          throw Error("补交资料的保存身份待核对。");
        if (record.status === "completed") accept(obj(record.result));
        else status.textContent = "补证已登记，沿原请求核对或继续。";
      }
    } catch { checked = false; status.textContent = "补证记录待核对。"; }
    finally { busy = false; controls(); host.changed(); }
  }

  async function run(route: SupplyRoute, body: Obj): Promise<void> {
    try {
      const receipt = await host.submit(route, body);
      if (receipt.status === "needs_review") { status.textContent = "读取结果待核对，原项目已保留额度预留。"; }
      else accept(receipt);
    } catch (error) {
      const message = error instanceof Error ? error.message : "补证执行未确认。";
      try { record = marker ? await host.read(marker.id) : null; checked = true; } catch { checked = false; }
      if (record?.status === "completed") accept(obj(record.result));
      else if (!record && checked && (["research-start-supply", "research-start-roles", "research-start-passages"].includes(route)) && error instanceof ResearchStartError && error.preflightRejected) {
        setMarker(null); status.textContent = message; editor.open = true;
      } else status.textContent = message + " 保留原补证请求核对。";
    }
  }

  async function locate(file: File, reference: File): Promise<Obj | null> {
    if (!file.size || file.size > 2.5 * 1024 * 1024 || !reference.size || reference.size > 2.5 * 1024 * 1024)
      throw Error("原件与配套成分表须各小于 2.5 MiB。");
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (await host.sha256(bytes) !== binding.sourceSha256) throw Error("所选原件与原项目等待的 SHA-256 不一致。");
    const encoded = host.encode(bytes), result = await host.locate({ adaptive_request_id: binding.adaptiveId, original_base64: encoded,
      companion_base64: host.encode(new Uint8Array(await reference.arrayBuffer())) });
    if (result.adaptive_request_id !== binding.adaptiveId || result.project_id !== binding.projectId || result.expected_source_sha256 !== binding.sourceSha256)
      throw Error("自动定位回执的项目或原件身份待核对。");
    if (result.status === "waiting") {
      const count = Array.isArray(result.candidates) ? result.candidates.length : 0;
      status.textContent = count > 1 ? `找到 ${count} 个相符记录，仍需确定试样身份。` : "未定位到唯一原始记录，等待补证。";
      return null;
    }
    const template = obj(result.evidence_template), attached = obj(template.source);
    if (result.status !== "selection_ready" || !isId(attached.id) || !Array.isArray(template.selections) || !Array.isArray(template.remaining_questions))
      throw Error("暂未取得可读取的唯一原件选区。");
    return { sources: [{ ...attached, bytes_base64: encoded }], selections: template.selections, remaining_questions: template.remaining_questions };
  }

  async function sourceEvidence(file: File): Promise<Obj | null> {
    const reference = binding.autoLocate ? companion.files?.[0] : undefined;
    if (reference) return locate(file, reference);
    const capture = await readResearchOriginal(file, { origin: origin.value, license: note.value, lines: lines.value, purpose: purpose.value }, host.encode);
    if (await host.sha256(capture.bytes) !== binding.sourceSha256) throw Error("所选原件与原项目等待的 SHA-256 不一致。");
    return capture.evidence;
  }

  form.addEventListener("submit", event => { event.preventDefault(); void (async () => {
    const file = source.files?.[0];
    if (!binding.roles && !passageMode() && !file || busy || locked || !active() || !form.reportValidity()) return;
    busy = true; controls();
    try {
      const retrying = forStudy() && !complete, id = retrying && marker ? marker.id : host.requestId();
      const base = { request_id: id, adaptive_request_id: binding.adaptiveId };
      const body: Obj = passageMode() ? { ...base, source_sha256: binding.sourceSha256,
        ...(selectedDocument() ? { document_sha256: selectedDocument()!.sha } : {}),
        ...(binding.lookupSha ? { lookup_result_sha256: binding.lookupSha } : {}),
        locator: { kind: /\.pdf$/i.test(binding.passageFile ?? "") ? "pdf_page" : "text_lines", value: selectedDocument()?.line ?? passageLines.value.trim() } } : binding.roles ? { ...base, source_sha256: binding.sourceSha256, roles: roleFields.read() }
        : { ...base, evidence: await sourceEvidence(file!) };
      if (!binding.roles && !passageMode() && !body.evidence) return;
      const bodySha256 = await host.sha256(new TextEncoder().encode(JSON.stringify(body)));
      if (retrying && bodySha256 !== marker?.bodySha256) throw Error(binding.roles ? "请恢复同一请求中的列用途。" : "请恢复同一份原件、选区及说明。");
      if (locked || !active()) throw Error("原项目状态已有变化，请先核对。");
      setMarker({ parent: binding.adaptiveId, id, bodySha256 }); lookedUp = id; checked = false; record = null;
      status.textContent = "正在按原授权补证…"; host.changed();
      await run(passageMode() ? "research-start-passages" : binding.roles ? "research-start-roles" : "research-start-supply", body);
    } catch (error) { status.textContent = error instanceof Error ? error.message : "准备原件未完成。"; }
    finally { busy = false; controls(); host.changed(); }
  })(); });
  viewLines.onclick = () => { void (async () => {
    if (!active() || !passageMode() || !openOriginal.hasAttribute("href")) return;
    if (!numbered.hidden) { numbered.hidden = true; numbered.textContent = ""; return; }
    const id = binding.adaptiveId, digest = selectedDocument()?.sha ?? binding.sourceSha256;
    try {
      const response = await fetch(openOriginal.href, { cache: "no-store", credentials: "same-origin", signal: AbortSignal.timeout(10000) });
      if (!response.ok) throw Error("请在资料所属项目中查看原件。");
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (!bytes.length || bytes.length > 16384 || await host.sha256(bytes) !== digest) throw Error("原件与已保存的文件指纹不一致。");
      if (!active() || binding.adaptiveId !== id || (selectedDocument()?.sha ?? binding.sourceSha256) !== digest) return;
      const rows = new TextDecoder("utf-8", { fatal: true }).decode(bytes).split(/\r\n|\r|\n/);
      if (rows.at(-1) === "") rows.pop();
      numbered.textContent = rows.map((line, i) => String(i + 1) + "  " + line).join("\n"); numbered.hidden = false;
    } catch (error) { if (active() && binding.adaptiveId === id) status.textContent = error instanceof Error ? error.message : "原件读取失败。"; }
  })(); };
  chooseDocument.onchange = () => { numbered.textContent = ""; numbered.hidden = true; passageLines.value = ""; controls(); };
  companion.addEventListener("change", controls);
  switchProject.onclick = () => { if (!switchProject.disabled) void host.activate(binding.projectId); };
  check.onclick = () => { void lookup(); };
  resume.onclick = () => { void (async () => {
    if (!marker || busy || resume.disabled) return;
    busy = true; controls();
    try { await run(passageMode() ? "research-start-passages-resume" : binding.roles ? "research-start-roles-resume" : "research-start-supply-resume", { request_id: marker.id }); }
    finally { busy = false; controls(); host.changed(); }
  })(); };

  return { element: section, pending, parentId: () => marker?.parent ?? "",
    hasResult: (parent, project) => complete && binding.enabled && active() && completedReceipt.adaptive_request_id === parent
      && completedReceipt.project_id === project && isId(project),
    update(next, lock, recoverLock) {
    if (binding.adaptiveId !== next.adaptiveId) { complete = checked = false; completedReceipt = {}; numbered.textContent = ""; numbered.hidden = true; record = null; lookedUp = ""; form.reset(); status.textContent = ""; }
    binding = next; locked = lock; recoverLocked = recoverLock;
    if (isId(next.requestId) && (marker?.parent !== next.adaptiveId || marker.id !== next.requestId)) {
      setMarker({ parent: next.adaptiveId, id: next.requestId, bodySha256: null }); complete = false;
    }
    controls();
    if (binding.enabled && forStudy() && marker?.id !== lookedUp) void lookup();
  } };
}
