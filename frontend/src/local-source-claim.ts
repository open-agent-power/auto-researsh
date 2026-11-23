import { el } from "./dom";

type Obj = Record<string, unknown>;
type SavedSelection = { actionId: string; selectionId: string; originalHref: string; label: string };
const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const objects = (value: unknown): Obj[] => Array.isArray(value) ? value.map(object) : [];
const string = (value: unknown): string => typeof value === "string" ? value : "";
const isId = (value: unknown): value is string => /^[A-Za-z0-9_.:-]{1,160}$/.test(string(value));
const isHash = (value: unknown): value is string => /^[a-f0-9]{64}$/.test(string(value));

const units = { hour: "小时", day: "天", "business day": "工作日", "calendar day": "日历日", workweek: "工作周", week: "周", month: "月", year: "年" };
const relations = { "": "核对原文数值", lt: "小于", lte: "不超过", gt: "大于", gte: "不少于" };
const waitReasons: Record<string, string> = {
  no_scoped_occurrence: "没有找到同时符合所填原文条件和主张短语的数值。", ambiguous_occurrence: "符合的原文位置不唯一，请补充限定短语。",
  exception_scope_unresolved: "原文含例外或触发条件。请补充所问情形适用的原文限定和期限。",
  duration_relation_unstated: "该数值附近没有可核对的明确比较关系。请补充原文限定。",
  unsupported_quantity_form: "命中的数值写法需人工核对。", candidate_budget_exceeded: "选区包含过多候选，请选择更具体的原文选区。",
  invalid_claim: "请核对整数、单位和原文短语。", identity_unconfirmed: "原件或已保存选区的身份需核对。",
};

function field(title: string, control: HTMLElement): HTMLElement {
  const row = el("label", "local-field"); row.append(el("span", "local-label", title), control); return row;
}

export function createLocalSourceClaimPanel(host: { verify(body: Obj): Promise<Obj> }): {
  element: HTMLElement; update(description: Obj, project: Obj): void;
} {
  const section = el("section", "local-panel content-section source-claim-check"); section.hidden = true;
  const editor = el("details", "local-advanced"); editor.append(el("summary", "", "核对已读原文中的期限")); section.append(editor);
  const form = el("form"), fields = el("fieldset", "local-fieldset"), selection = el("select");
  const amount = el("input"), unit = el("select"), relation = el("select"), condition = el("textarea"), claim = el("textarea"), suffix = el("input");
  amount.type = "number"; amount.min = "0"; amount.max = "999999999"; amount.step = "1"; amount.required = true;
  for (const [id, label] of Object.entries(units)) { const option = el("option", "", label); option.value = id; unit.append(option); }
  for (const [id, label] of Object.entries(relations)) { const option = el("option", "", label); option.value = id; relation.append(option); }
  condition.required = claim.required = true; condition.rows = claim.rows = 2;
  condition.maxLength = claim.maxLength = 2000; suffix.maxLength = 700;
  const amounts = el("div", "local-form-grid"); amounts.append(field("要核对的整数", amount), field("时间单位", unit), field("比较关系", relation));
  fields.append(field("已保存原文选区", selection), amounts, field("原文条件短语（每行一项）", condition),
    field("原文主张短语（每行一项）", claim), field("紧随数字和单位的原文字词（可选）", suffix));
  const button = el("button", "action-button", "核对原文"); button.type = "submit";
  const result = el("div", "source-claim-result"); result.setAttribute("role", "status"); result.setAttribute("aria-live", "polite");
  form.append(fields, button, result); editor.append(el("p", "detail-note", "在同一原文句中核对所填条件与整数期限。结果只反映字面匹配。"), form);
  const entries = new Map<string, SavedSelection>();
  let projectId = "", snapshot = "", busy = false, token = 0;

  function update(description: Obj, project: Obj): void {
    const currentId = string(project.id), currentSnapshot = string(project.snapshot_ref);
    if (currentId === projectId && currentSnapshot === snapshot && !section.hidden && description.enabled === true) return;
    projectId = currentId; snapshot = currentSnapshot; token++; busy = false; fields.disabled = button.disabled = false;
    result.replaceChildren(); entries.clear(); selection.replaceChildren();
    if (description.enabled !== true || !isId(projectId) || !isHash(snapshot)) { section.hidden = true; return; }
    for (const action of objects(project.evidence_actions)) {
      if (action.status !== "completed" || action.command !== "research.source-selection" || !isId(action.id)) continue;
      for (const observation of objects(action.observations)) {
        const ref = objects(observation.evidence_refs)[0] ?? {}, locator = object(ref.locator);
        if (observation.kind !== "source_observed" || locator.kind !== "text_lines" || !isId(observation.selection_id)
            || !isId(ref.source_id) || !isHash(ref.receipt_snapshot_sha256)) continue;
        const key = `${action.id}/${observation.selection_id}`, label = `${ref.source_id} · ${locator.value} 行`;
        const originalHref = `/api/project/evidence-source/${ref.receipt_snapshot_sha256}/${encodeURIComponent(ref.source_id)}`;
        entries.set(key, { actionId: action.id, selectionId: observation.selection_id, originalHref, label });
        const option = el("option", "", label); option.value = key; selection.append(option);
      }
    }
    section.hidden = !entries.size;
  }

  form.addEventListener("submit", event => { event.preventDefault(); void (async () => {
    const entry = entries.get(selection.value);
    if (busy || !entry || !form.reportValidity()) return;
    const ownToken = ++token;
    const phrases = (value: string): string[] => value.split(/\r?\n/).map(item => item.trim()).filter(Boolean);
    const body = { project_id: projectId, snapshot_ref: snapshot, action_id: entry.actionId, selection_id: entry.selectionId,
      claim: { proposal: [amount.valueAsNumber, unit.value], conditions: phrases(condition.value), claim_anchors: phrases(claim.value),
        ...(relation.value ? { relation: relation.value } : {}),
        ...(suffix.value.trim() ? { after_quantity: suffix.value.trim() } : {}) } };
    busy = true; fields.disabled = button.disabled = true; result.replaceChildren(el("p", "detail-note", "正在核对保存的原件与选区…"));
    try {
      const verified = await host.verify(body);
      if (ownToken !== token) return;
      const state = string(verified.status), raw = string(verified.raw);
      if (verified.schema_version !== "source-claim-verification-v1" || verified.interpretation_status !== "literal_phrase_match_only"
          || !["supported", "rejected", "waiting"].includes(state)) throw Error("没有取得身份完整的核对结果。");
      const relationText = string(verified.relation_text), quoted = relationText || raw;
      const message = state === "waiting" ? waitReasons[string(verified.reason)] ?? "原文核对待确认。"
        : `${verified.relation_matches_proposal === false ? "原文比较关系与主张不符" :
          state === "supported" ? (relationText ? "原文数值及比较关系一致" : "字面数值一致") : "字面数值不符"}。按该条件找到「${quoted}」。`;
      result.replaceChildren(el("p", "notice", message));
      if (state !== "waiting") {
        const original = el("a", "text-button", `下载原件 · ${entry.label} ↓`); original.href = entry.originalHref; result.append(original);
      }
    } catch (error) {
      if (ownToken === token) result.replaceChildren(el("p", "notice error", error instanceof Error ? error.message : "原文复核未完成。"));
    } finally {
      if (ownToken === token) { busy = false; fields.disabled = button.disabled = false; }
    }
  })(); });
  return { element: section, update };
}
