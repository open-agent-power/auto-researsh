import { el } from "./dom";

type Obj = Record<string, unknown>;
type Bookmark = { id: string; projectId: string };
type Host = {
  read(id: string): Promise<Obj | null>;
  resume(id: string, revision: number): Promise<void>;
  methodTitle(id: string): string;
};

const key = "autoresearch.local-public-topic.v1";
const idPattern = /^[A-Za-z0-9_.:-]{1,160}$/;
const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const text = (value: unknown): string => typeof value === "string" ? value : "";
const amount = (value: unknown): number => typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : 0;
const hints: Record<string, string> = {
  OKS_NO_MATCH: "请在本机核准目录中补入覆盖该课题的原件和审核配方，再继续原课题。",
  OKS_ENTRY_AMBIGUOUS: "请先在本机核准目录中明确适用的原件和配方，再继续原课题。",
  METHOD_NOT_AUTHORIZED: "请补入能在原授权工具和额度内使用的原件和配方。",
  PUBLIC_TOPIC_SEARCH_UNCONFIRMED: "上一次本机检索结果未确认。可明确继续原课题。",
  RESEARCH_LIBRARY_DISABLED: "请启用本机核准的研究资料目录，再继续原课题。",
};

function restore(): Bookmark | null {
  try {
    const value = object(JSON.parse(sessionStorage.getItem(key) ?? "null"));
    const id = text(value.id), projectId = text(value.projectId);
    if (idPattern.test(id) && (projectId === "" || idPattern.test(projectId))) return { id, projectId };
  } catch { /* The original topic still exists in the workbench. */ }
  return null;
}

export function createLocalResearchTopic(host: Host) {
  const element = el("section", "local-panel research-delivery"); element.hidden = true;
  const panel = el("div"), open = el("button", "text-button", "打开本机待补资料的课题"); open.type = "button";
  const question = el("p"), guidance = el("p", "detail-note"), originalGrant = el("p", "detail-note"), used = el("p", "detail-note");
  const controls = el("div", "local-actions"), resume = el("button", "action-button", "用原课题与额度重新查找"), check = el("button", "text-button", "读取保存的课题");
  resume.type = check.type = "button";
  controls.append(resume, check);
  panel.append(el("h3", "section-title", "待补资料的课题"), question, guidance, originalGrant, used, controls);
  element.append(open, panel);
  let bookmark = restore(), saved: Obj = {}, projectId = "", disabled = true, enabled = false, loading = false, checkedId = "";
  let openedForProject: string | null = null;

  function canReadHere(): boolean {
    return !!bookmark && (bookmark.projectId === projectId || openedForProject === projectId);
  }

  function remember(next: Bookmark | null): void {
    bookmark = next;
    try { if (next) sessionStorage.setItem(key, JSON.stringify(next)); else sessionStorage.removeItem(key); }
    catch { /* Workbench storage is authoritative. */ }
  }

  function render(): void {
    element.hidden = !enabled || !bookmark;
    panel.hidden = element.hidden || !canReadHere();
    open.hidden = element.hidden || !panel.hidden;
    if (panel.hidden) {
      question.textContent = guidance.textContent = originalGrant.textContent = used.textContent = "";
      return;
    }
    question.textContent = text(saved.question);
    guidance.textContent = hints[text(saved.code)] ?? (saved.request_id
      ? "请核对已登记的原件和适用配方。材料到位后，可按原授权继续。" : "正在核对本机保存的课题。");
    const grant = object(saved.authorization), usage = object(saved.usage);
    const methods = Array.isArray(grant.allowed_methods) ? grant.allowed_methods.filter((item): item is string => typeof item === "string").map(host.methodTitle) : [];
    originalGrant.textContent = saved.request_id ? `原授权最多 ${amount(grant.max_actions)} 项行动、${amount(grant.max_tool_calls)} 次工具、${amount(grant.max_evidence_reads)} 次研究读证及 ${amount(grant.max_fit_attempts)} 次拟合。${methods.length ? "可用工具为" + methods.join("、") + "。" : ""}` : "";
    used.textContent = saved.request_id ? `累计已用 ${amount(usage.oks_lookups)} 次本机 OKS 查询、${amount(usage.official_http_gets)} 次公开取件、${amount(usage.local_tool_calls)} 次研究工具、${amount(usage.evidence_reads)} 次研究读证、${amount(usage.fit_attempts)} 次拟合。${amount(usage.unconfirmed_searches) ? "另有 " + amount(usage.unconfirmed_searches) + " 次本机检索结果未确认。" : ""}` : "";
    resume.disabled = disabled || loading || !saved.request_id;
    check.disabled = loading;
  }

  async function refresh(): Promise<void> {
    if (!bookmark || loading || !enabled || !canReadHere()) return;
    const id = bookmark.id;
    checkedId = id; loading = true; render();
    try {
      const record = await host.read(id), result = object(record?.result), topic = object(result.topic_intake);
      if (bookmark?.id !== id) return;
      if (topic.request_id === id && topic.status === "waiting") saved = topic;
      else if (topic.request_id === id && topic.status === "started") remember(null);
      else throw Error("原课题记录待核对。");
    } catch {
      if (bookmark?.id === id) saved = { code: "PUBLIC_TOPIC_SEARCH_UNCONFIRMED" };
    } finally { loading = false; render(); }
  }

  resume.addEventListener("click", () => {
    if (!resume.disabled && bookmark && saved.request_id === bookmark.id) void host.resume(bookmark.id, amount(saved.lookup_revision));
  });
  check.addEventListener("click", () => { void refresh(); });
  open.addEventListener("click", () => { openedForProject = projectId; render(); void refresh(); });

  return { element,
    accept(result: Obj): boolean {
      const topic = object(result.topic_intake), id = text(topic.request_id);
      if (!idPattern.test(id) || id !== result.request_id || topic.schema_version !== "local-workbench-public-topic-v1") return false;
      if (topic.status === "started") {
        if (bookmark?.id === id) { remember(null); saved = {}; render(); }
        return false;
      }
      if (topic.status !== "waiting" || result.project_id !== null) return false;
      if (bookmark?.id !== id) remember({ id, projectId });
      saved = topic; checkedId = id; render(); return true;
    },
    update(active: string, available: boolean, locked: boolean) {
      if (projectId !== active) openedForProject = null;
      projectId = active; enabled = available; disabled = locked; render();
      if (bookmark && canReadHere() && bookmark.id !== checkedId) void refresh();
    },
  };
}
