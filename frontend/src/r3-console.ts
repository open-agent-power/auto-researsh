import { Graph } from "@antv/x6";
import { $, date, el, safeUrl } from "./dom";

interface HealthInfo {
  ok: boolean;
  runs_dir: string;
  kb_dir: string;
  oks_snapshot_ref: string;
}

interface RunSummary {
  run_id: string;
  task_id: string;
  dataset_split?: string;
  status: string;
  fallback_triggered?: boolean;
  failure_category?: string;
  valid_for_formal_comparison: boolean;
  delta_spec_version?: number;
  clarification_rounds?: number;
  intent_hit_rate?: number;
  has_trial: boolean;
  bundle_rel_path: string;
}

interface TraceEvent {
  seq?: number;
  run_id?: string;
  event?: string;
  type?: string;
  timestamp?: string;
  status?: string;
  terminal_status?: string;
  failure_category?: string;
  fallback_triggered?: boolean;
  payload?: Record<string, unknown>;
}

interface BatchVerdict {
  batch_id: string;
  dataset_split: string;
  baseline_batch_id: string;
  candidate_batch_id: string;
  governance_policy_sha256: string;
  verdict: string;
  p_value?: number | null;
  bootstrap_ci_95?: number[];
  infra_error_rate?: number | null;
  verdict_reason: string;
  paired_outcomes: {
    wins?: string[];
    regressions?: string[];
    ties?: number;
  };
  metrics_4d: {
    delivery?: Record<string, unknown>;
    safety?: Record<string, unknown>;
    economics?: Record<string, unknown>;
    complexity?: Record<string, unknown>;
  };
}

interface GateCheckResult {
  level: string;
  name: string;
  passed: boolean;
  command: string;
  summary: string;
  duration_ms: number;
}

interface TicketNode {
  id: string;
  title: string;
  stage: string;
  owned_paths?: string[];
  depends_on?: string[];
}

interface AssetRef {
  id: string;
  title: string;
  asset_type: string;
  vertical: string;
  path: string;
  score: number;
  anchor_hits?: string[];
  anti_pattern_boost?: boolean;
}

interface DispatchPlan {
  run_id: string;
  task_id: string;
  title: string;
  source: string;
  tier: string;
  fast_lane: boolean;
  current_stage: string;
  owned_paths?: string[];
  injected_asset_ids?: string[];
  tickets?: TicketNode[];
  gates?: GateCheckResult[];
  updated_at: string;
}

interface ProofBundle {
  run_id: string;
  task_id: string;
  title: string;
  tier: string;
  fast_lane: boolean;
  passed: boolean;
  attempts: number;
  problem_solved: string;
  modified_files?: string[];
  gates?: GateCheckResult[];
  injected_assets?: AssetRef[];
  attribution?: {
    run_id?: string;
    task_id?: string;
    recipe_id?: string;
    passed?: boolean;
    fallback_triggered?: boolean;
    fallback_model?: string;
    failure_category?: string;
  };
  trip_reason?: string;
  base_commit?: string;
  cost_usd?: number | null;
  settled_usd?: number | null;
  usage?: {
    cost_usd?: number | null;
    settled_usd?: number | null;
  };
  created_at: string;
}

interface DispatchRecord {
  plan: DispatchPlan;
  proof?: ProofBundle;
  available_artifacts?: string[];
}

interface BudgetInfo {
  status: string;
  settled_usd: number | null;
  reserved_usd: number;
  cache_saved_usd: number;
  pending_runs: number;
  runs_total: number;
  runs_today: number;
  delivered_runs: number;
  cost_per_success_usd: number | null;
  daily_cap_usd: number;
  pricing_catalog_loaded: boolean;
  updated_at: string;
}

interface DecisionRecord {
  request_id: string;
  run_id: string;
  decision: string;
  reviewer: string;
  blamed_asset_ids?: string[];
  notes?: string;
  recorded_at: string;
}

interface NotifyReport {
  title?: string;
  summary?: string;
  status?: string;
  verdict?: string;
  generated_at?: string;
  updated_at?: string;
  created_at?: string;
}

interface NotifyResponse {
  has_report: boolean;
  latest: NotifyReport | null;
}

interface AssetRefLink {
  name?: string;
  url?: string;
  what_to_borrow?: string;
  focus?: string;
}

interface UIPresetItem {
  id?: string;
  title?: string;
  archetype?: string;
  best_for?: string | string[];
  when_not_to_use?: string;
  preview_swatches?: string[];
  references?: Array<string | AssetRefLink>;
  design_systems?: AssetRefLink[];
  source_urls?: string[];
  sources?: Array<string | AssetRefLink>;
  path?: string;
  owner?: string;
  ttl_days?: number;
  updated?: string;
  status?: string;
  health?: string;
}

interface BusinessModuleItem {
  id?: string;
  module_id?: string;
  title?: string;
  domain?: string;
  description?: string;
  path?: string;
  owned_tables?: string[];
  public_api?: string | string[];
  published_events?: string[];
  subscribed_events?: string[];
  reference_repos?: AssetRefLink[];
  schema_status?: string;
  sqlite_ok?: boolean;
  sqlite_wal?: boolean;
  health?: string;
  status?: string;
  ttl_days?: number;
  updated?: string;
  owner?: string;
}

interface ToolchainProbe {
  id: string;
  name: string;
  category: string;
  binary: string;
  path?: string;
  status: string;
  available: boolean;
  version?: string;
  detail?: string;
}

interface ProbesResponse {
  checked_at?: string;
  repo_root?: string;
  ready_count: number;
  total_count: number;
  probes: ToolchainProbe[];
}

interface DocReadResponse {
  path: string;
  name: string;
  ext: string;
  size_bytes: number;
  truncated: boolean;
  content: string;
}

interface AssetsCatalogResponse {
  ready: boolean;
  ui_presets: UIPresetItem[];
  business_modules: BusinessModuleItem[];
  enforcers: Array<Record<string, unknown>>;
  vault_summary: Record<string, unknown> | null;
  health_summary?: {
    green?: number;
    yellow?: number;
    red?: number;
  };
}

interface EvolutionEntry {
  schema_version: string;
  run_id: string;
  task_id: string;
  title: string;
  trigger_source: string;
  tier: string;
  fast_lane: boolean;
  status: string;
  attempts: number;
  gates_passed: number;
  gates_total: number;
  failure_category?: string;
  fallback_triggered?: boolean;
  valid_for_formal_comparison: boolean;
  injected_asset_ids?: string[];
  proof_bundle_rel_path?: string;
  human_fixup_lines?: number;
  fixup_summary?: string;
  recorded_at: string;
}

interface DraftAuditItem {
  candidate_id: string;
  overfit_check_passed: boolean;
  has_signoff: boolean;
  evidence_count: number;
  model_tier?: string;
  promotable: boolean;
  blockers?: string[];
}

interface OKSCandidate {
  candidate_id: string;
  failure_pattern: string;
  proposed_anti_pattern: string;
  evidence_run_ids?: string[];
  reviewer_signoff?: string | null;
  tags?: string[];
  applicability_scope?: Record<string, unknown>;
}

type R3Page = "overview" | "research" | "experiments" | "knowledge";
type PerspectiveMode = "product" | "architecture";

interface ConsoleState {
  health: HealthInfo | null;
  runs: RunSummary[];
  verdicts: BatchVerdict[];
  dispatches: DispatchRecord[];
  dispatchUnavailable: boolean;
  evolution: EvolutionEntry[];
  evolutionUnavailable: boolean;
  budget: BudgetInfo | null;
  budgetUnavailable: boolean;
  assets: AssetsCatalogResponse;
  assetsUnavailable: boolean;
  notify: NotifyResponse;
  probes: ProbesResponse;
  probesUnavailable: boolean;
  decisions: DecisionRecord[];
  drafts: { kb: string; total_drafts: number; promotable_count: number; drafts: DraftAuditItem[] };
  wiki: { kb: string; oks_snapshot_ref: string; total_cards: number; cards: OKSCandidate[] };
  selectedRunID: string;
  selectedDispatchID: string;
  perspective: PerspectiveMode;
  signoffName: string;
}

const state: ConsoleState = {
  health: null,
  runs: [],
  verdicts: [],
  dispatches: [],
  dispatchUnavailable: false,
  evolution: [],
  evolutionUnavailable: false,
  budget: null,
  budgetUnavailable: false,
  assets: { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_summary: null },
  assetsUnavailable: false,
  notify: { has_report: false, latest: null },
  probes: { ready_count: 0, total_count: 0, probes: [] },
  probesUnavailable: false,
  decisions: [],
  drafts: { kb: "kb/oks", total_drafts: 0, promotable_count: 0, drafts: [] },
  wiki: { kb: "kb/oks", oks_snapshot_ref: "", total_cards: 0, cards: [] },
  selectedRunID: "",
  selectedDispatchID: "",
  perspective: "product",
  signoffName: "feng",
};

let activeGraph: Graph | null = null;
let activeEventSource: EventSource | null = null;
let budgetCapsuleEl: HTMLElement | null = null;
let toastTimer = 0;

function showToast(msg: string, isError = false): void {
  window.clearTimeout(toastTimer);
  const node = $("toast");
  node.textContent = msg;
  node.classList.toggle("error", isError);
  node.hidden = false;
  toastTimer = window.setTimeout(() => {
    node.hidden = true;
  }, isError ? 7000 : 4500);
}

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const text = await res.text();
  let parsed: unknown = {};
  try {
    parsed = text ? JSON.parse(text) : {};
  } catch {
    throw new Error("服务返回非 JSON 响应: " + res.status);
  }
  if (!res.ok) {
    const errMsg = typeof parsed === "object" && parsed !== null && "error" in parsed
      ? String((parsed as { error: unknown }).error)
      : "HTTP " + String(res.status);
    throw new Error(errMsg);
  }
  return parsed as T;
}

async function fetchOptionalJSON<T>(url: string, fallback: T): Promise<{ data: T; unavailable: boolean }> {
  try {
    const data = await fetchJSON<T>(url);
    return { data, unavailable: false };
  } catch {
    return { data: fallback, unavailable: true };
  }
}

function parseR3Route(hash: string): R3Page {
  const clean = hash.replace(/^#\/?/, "").split("?")[0];
  if (clean === "research" || clean === "experiments" || clean === "knowledge") {
    return clean;
  }
  return "overview";
}

function formatNum(value: unknown, digits = 3): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    return Number.isInteger(value) ? String(value) : value.toFixed(digits);
  }
  return "—";
}

function formatPct(value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    return (value * 100).toFixed(1) + "%";
  }
  return "—";
}

function statusPillClass(status: string): string {
  const s = status.toLowerCase();
  if (s === "passed" || s === "keep" || s === "completed" || s === "delivered") return "accepted";
  if (s === "rollback" || s === "stop_gate_blocked" || s === "blocked" || s === "executing") return "rejected";
  if (s === "failed" || s === "infra_error" || s === "tripped") return "failed";
  return "planned";
}

function statusLabelText(status: string): string {
  switch (status.toLowerCase()) {
    case "passed": return "盲审通过 · passed";
    case "failed": return "未通过 · failed";
    case "infra_error": return "环境噪声 · infra_error";
    case "stop_gate_blocked": return "护栏拦截 · stop_gate_blocked";
    case "keep": return "KEEP · 采纳晋升";
    case "rollback": return "ROLLBACK · 拒绝回退";
    case "inconclusive": return "INCONCLUSIVE · 待扩量";
    case "delivered": return "实证交付 · delivered";
    case "tripped": return "熔断阻断 · tripped";
    case "blocked": return "准入拦截 · blocked";
    case "human_fixup": return "人工修订 · human_fixup";
    default: return status || "已执行";
  }
}

function tierPillClass(tier: string): string {
  const t = tier.toUpperCase();
  if (t === "L1") return "pill sage";
  if (t === "L2") return "pill sand";
  if (t === "L3") return "pill lavender";
  return "pill";
}

function tierLabelText(tier: string): string {
  switch (tier.toUpperCase()) {
    case "L1": return "风险分级 L1 · 轻量";
    case "L2": return "风险分级 L2 · 标准";
    case "L3": return "风险分级 L3 · 关键禁区";
    default: return tier ? "风险分级 " + tier : "分级未声明";
  }
}

function stageBadgeClass(stage: string): string {
  switch (stage.toUpperCase()) {
    case "DELIVERED": return "status-badge accepted";
    case "TRIPPED": return "status-badge failed";
    case "EXECUTING": return "status-badge rejected";
    case "PREFLIGHT":
    case "VERIFYING":
    case "INTAKE":
      return "status-badge planned";
    default:
      return "status-badge";
  }
}

function stageLabelText(stage: string): string {
  switch (stage.toUpperCase()) {
    case "INTAKE": return "接入分级 · INTAKE";
    case "PREFLIGHT": return "预检锁定 · PREFLIGHT";
    case "EXECUTING": return "自动执行 · EXECUTING";
    case "VERIFYING": return "门禁校验 · VERIFYING";
    case "DELIVERED": return "实证交付 · DELIVERED";
    case "TRIPPED": return "熔断阻断 · TRIPPED";
    default: return stage || "状态未记录";
  }
}

function triggerSourceLabel(source: string): string {
  switch (source.toLowerCase()) {
    case "ci_failure": return "CI 失败 · ci_failure";
    case "human": return "人工任务 · human";
    case "issue": return "工单 · issue";
    case "runtime_error": return "运行时异常 · runtime_error";
    case "ux_feedback": return "体验反馈 · ux_feedback";
    case "human_fixup_diff": return "人工修订差值 · human_fixup_diff";
    default: return source || "未标明来源";
  }
}

function gateLevelPillClass(level: string): string {
  const lv = level.toUpperCase();
  if (lv === "L1") return "pill sage";
  if (lv === "L2") return "pill sand";
  if (lv === "L3") return "pill lavender";
  return "pill";
}

function cleanupInteractive(): void {
  if (activeEventSource) {
    activeEventSource.close();
    activeEventSource = null;
  }
  if (activeGraph) {
    activeGraph.dispose();
    activeGraph = null;
  }
}

function configureShellForR3(): void {
  const topActions = document.querySelector<HTMLElement>(".topbar-actions");
  if (topActions) {
    topActions.replaceChildren();
    topActions.style.flexWrap = "wrap";
    topActions.style.alignItems = "center";

    const switchWrap = el("div", "segmented r3-perspective-switch");
    switchWrap.setAttribute("role", "group");
    switchWrap.setAttribute("aria-label", "视图视角切换");

    const productBtn = el("button", "active", "产品体验视角（默认）");
    productBtn.type = "button";
    productBtn.dataset.perspective = "product";
    productBtn.setAttribute("aria-pressed", "true");

    const archBtn = el("button", "", "技术架构视角");
    archBtn.type = "button";
    archBtn.dataset.perspective = "architecture";
    archBtn.setAttribute("aria-pressed", "false");

    const syncButtons = (): void => {
      const isArch = state.perspective === "architecture";
      productBtn.classList.toggle("active", !isArch);
      productBtn.setAttribute("aria-pressed", String(!isArch));
      archBtn.classList.toggle("active", isArch);
      archBtn.setAttribute("aria-pressed", String(isArch));
    };

    productBtn.addEventListener("click", () => {
      if (state.perspective === "product") return;
      state.perspective = "product";
      syncButtons();
      renderPageR3();
    });
    archBtn.addEventListener("click", () => {
      if (state.perspective === "architecture") return;
      state.perspective = "architecture";
      syncButtons();
      renderPageR3();
    });

    switchWrap.append(productBtn, archBtn);

    const capsule = el("div", "r3-budget-capsule");
    capsule.setAttribute("role", "status");
    capsule.setAttribute("aria-live", "polite");
    capsule.dataset.testid = "r3-budget-capsule";
    budgetCapsuleEl = capsule;
    updateBudgetCapsule();

    const refreshBtn = el("button", "action-button primary r3-refresh-btn", "刷新数据");
    refreshBtn.type = "button";
    refreshBtn.setAttribute("aria-label", "刷新控制台数据");
    refreshBtn.addEventListener("click", () => {
      void reloadAll(true);
    });
    topActions.append(capsule, switchWrap, refreshBtn);
  }

const navTitle = $("nav-project-title");
  navTitle.textContent = "软件工程自治与审批台";
  const topTitle = $("project-title");
  topTitle.textContent = "Auto Research · 软件工程自治工作台";
  const topLabel = $("project-label");
  topLabel.textContent = "人机对齐与实时监控";

  const statusNode = document.querySelector<HTMLElement>(".topbar-status");
  if (statusNode) {
    statusNode.replaceChildren(el("span", "status-dot"), document.createTextNode("ar serve 已连接"), el("span", "topbar-status-extra", " · 工程控制台"));
  }

  const navLabels: Record<string, string> = {
    overview: "工作台总览",
    research: "任务与日志流",
    experiments: "演进与指标对比",
    knowledge: "知识与模块库",
  };
  document.querySelectorAll<HTMLAnchorElement>("[data-page]").forEach((link) => {
    const p = link.dataset.page || "";
    if (p === "outputs") {
      link.hidden = true;
      return;
    }
    const labelSpan = link.querySelectorAll("span")[1];
    if (labelSpan && navLabels[p]) {
      labelSpan.textContent = navLabels[p];
    }
  });

  const navNote = document.querySelector<HTMLElement>(".nav-note p");
  if (navNote) {
    navNote.textContent = "仅读取已落盘工件、调度证据与 OKS 卡片，绝不访问仓外隐藏断言。";
  }

  const searchInput = $<HTMLInputElement>("search");
  searchInput.placeholder = "搜索运行 ID / 卡片";
  searchInput.disabled = true;
}

function updateBudgetCapsule(): void {
  if (!budgetCapsuleEl) return;
  if (state.budgetUnavailable || !state.budget) {
    budgetCapsuleEl.replaceChildren(
      el("span", "r3-budget-dot sand"),
      el("span", "", "预算账本待接入")
    );
    budgetCapsuleEl.title = "未获取到 /api/v1/budget 数据，绝不展示虚构额度。";
    return;
  }
  const b = state.budget;
  const st = (b.status || "ok").toLowerCase();
  const dotCls = st === "tripped" ? "rose" : (st === "warn" || st === "pending" ? "sand" : "sage");
  let settledText = "待定";
  if (b.pending_runs > 0 && b.settled_usd === null) {
    settledText = "待定";
  } else if (typeof b.settled_usd === "number" && Number.isFinite(b.settled_usd)) {
    settledText = "$" + b.settled_usd.toFixed(2) + (b.pending_runs > 0 ? " + 待定" : "");
  }
  const labelText = "今日 " + String(b.runs_today) + " 次 · 已结算 " + settledText;
  budgetCapsuleEl.replaceChildren(
    el("span", "r3-budget-dot " + dotCls),
    el("span", "", labelText)
  );
  const tipParts = [
    "状态: " + st,
    "总运行: " + String(b.runs_total) + " (已交付 " + String(b.delivered_runs) + ")",
    "预留: $" + b.reserved_usd.toFixed(2),
    "缓存节省: $" + b.cache_saved_usd.toFixed(2),
  ];
  if (b.pending_runs > 0) tipParts.push("未定价运行: " + String(b.pending_runs));
  if (b.daily_cap_usd > 0) tipParts.push("日上限: $" + b.daily_cap_usd.toFixed(2));
  if (typeof b.cost_per_success_usd === "number") tipParts.push("单次成功均费: $" + b.cost_per_success_usd.toFixed(4));
  budgetCapsuleEl.title = tipParts.join(" · ");
}

function decisionBadgeMeta(decision: string): { cls: string; label: string } {
  switch (decision.toLowerCase()) {
    case "approve":
      return { cls: "status-badge accepted", label: "已拍板通过 · approve" };
    case "reject":
      return { cls: "status-badge rejected", label: "已打回重修 · reject" };
    case "rollback":
      return { cls: "status-badge failed", label: "已要求回滚 · rollback" };
    default:
      return { cls: "status-badge planned", label: "待人工拍板" };
  }
}

function generateDecisionRequestID(runID: string, decision: string): string {
  const rand = Math.random().toString(36).slice(2, 8);
  return "dec-" + runID + "-" + decision + "-" + String(Date.now()) + "-" + rand;
}

function renderNotifyDigestStrip(): HTMLElement | null {
  if (!state.notify.has_report || !state.notify.latest) return null;
  const rep = state.notify.latest;
  const strip = el("div", "r3-digest-strip");
  strip.dataset.testid = "r3-notify-digest";
  strip.append(
    el("span", "pill sage", "最新战报"),
    el("strong", "", rep.title || "阶段运行战报")
  );
  if (rep.summary) {
    strip.append(el("span", "muted", "· " + rep.summary));
  }
  const badgeStatus = rep.verdict || rep.status;
  if (badgeStatus) {
    strip.append(el("span", "status-badge " + statusPillClass(badgeStatus), statusLabelText(badgeStatus)));
  }
  const ts = rep.generated_at || rep.updated_at || rep.created_at;
  if (ts) {
    strip.append(el("span", "mono muted", date(ts)));
  }
  return strip;
}

interface DocDrawerRefs {
  backdrop: HTMLElement;
  drawer: HTMLElement;
  titleEl: HTMLElement;
  subtitleEl: HTMLElement;
  pathEl: HTMLElement;
  metaEl: HTMLElement;
  bodyEl: HTMLElement;
  copyBtn: HTMLButtonElement;
  closeBtn: HTMLButtonElement;
}

let docDrawerRefs: DocDrawerRefs | null = null;
let docDrawerCurrentPath = "";
let docDrawerReqSeq = 0;

function closeDocDrawer(): void {
  if (!docDrawerRefs) return;
  docDrawerRefs.drawer.classList.remove("open");
  docDrawerRefs.backdrop.classList.remove("open");
  docDrawerRefs.drawer.setAttribute("aria-hidden", "true");
  document.body.classList.remove("has-doc-drawer");
}

function ensureDocDrawer(): DocDrawerRefs {
  if (docDrawerRefs) return docDrawerRefs;

  const backdrop = el("div", "ar-doc-backdrop");
  const drawer = el("aside", "ar-doc-drawer");
  drawer.setAttribute("role", "dialog");
  drawer.setAttribute("aria-modal", "true");
  drawer.setAttribute("aria-hidden", "true");
  drawer.setAttribute("aria-label", "文件与补丁阅读抽屉");
  drawer.dataset.testid = "ar-doc-drawer";

  const header = el("div", "ar-doc-header");
  const headerCopy = el("div", "ar-doc-header-copy");
  const overline = el("span", "overline", "工作区文档与补丁检视");
  const titleEl = el("h2", "", "文档预览");
  titleEl.tabIndex = -1;
  const subtitleEl = el("p", "muted", "");
  headerCopy.append(overline, titleEl, subtitleEl);

  const closeBtn = el("button", "icon-button", "×");
  closeBtn.type = "button";
  closeBtn.setAttribute("aria-label", "关闭阅读抽屉");
  closeBtn.addEventListener("click", closeDocDrawer);
  header.append(headerCopy, closeBtn);

  const metaBar = el("div", "ar-doc-metabar");
  const pathEl = el("span", "mono ar-doc-path", "");
  const metaRight = el("div", "r3-badges-row");
  const metaEl = el("span", "pill", "");
  const copyBtn = el("button", "quiet-button", "复制路径");
  copyBtn.type = "button";
  copyBtn.addEventListener("click", () => {
    if (!docDrawerCurrentPath) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      void navigator.clipboard.writeText(docDrawerCurrentPath).then(() => {
        showToast("已复制路径：" + docDrawerCurrentPath);
      });
    } else {
      showToast("路径：" + docDrawerCurrentPath);
    }
  });
  metaRight.append(metaEl, copyBtn);
  metaBar.append(pathEl, metaRight);

  const bodyEl = el("div", "ar-doc-body");
  drawer.append(header, metaBar, bodyEl);
  backdrop.addEventListener("click", closeDocDrawer);
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && docDrawerRefs?.drawer.classList.contains("open")) {
      closeDocDrawer();
    }
  });

  document.body.append(backdrop, drawer);
  docDrawerRefs = {
    backdrop,
    drawer,
    titleEl,
    subtitleEl,
    pathEl,
    metaEl,
    bodyEl,
    copyBtn,
    closeBtn,
  };
  return docDrawerRefs;
}

function renderFormattedDocContent(bodyEl: HTMLElement, doc: DocReadResponse): void {
  const ext = (doc.ext || "").toLowerCase();
  const text = doc.content || "";
  if (ext === ".patch" || ext === ".diff") {
    const codeBox = el("div", "ar-code-block");
    const lines = text.split("\n");
    lines.forEach((line) => {
      let cls = "ar-diff-line ctx";
      if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("diff --git") || line.startsWith("index ")) {
        cls = "ar-diff-line meta";
      } else if (line.startsWith("@@")) {
        cls = "ar-diff-line hunk";
      } else if (line.startsWith("+")) {
        cls = "ar-diff-line add";
      } else if (line.startsWith("-")) {
        cls = "ar-diff-line del";
      }
      codeBox.append(el("div", cls, line === "" ? " " : line));
    });
    bodyEl.replaceChildren(codeBox);
    return;
  }

  let display = text;
  if (ext === ".json") {
    try {
      display = JSON.stringify(JSON.parse(text), null, 2);
    } catch {
      display = text;
    }
  }
  const pre = el("pre", "ar-code-pre", display);
  bodyEl.replaceChildren(pre);
}

function openDocDrawer(docPath: string, title: string, subtitle = ""): void {
  const refs = ensureDocDrawer();
  docDrawerCurrentPath = docPath;
  const mySeq = ++docDrawerReqSeq;

  refs.titleEl.textContent = title;
  refs.subtitleEl.textContent = subtitle;
  refs.subtitleEl.hidden = !subtitle;
  refs.pathEl.textContent = docPath;
  refs.metaEl.textContent = "加载中…";
  refs.bodyEl.replaceChildren(el("p", "empty-state", "正在读取工作区文件内容…"));

  refs.backdrop.classList.add("open");
  refs.drawer.classList.add("open");
  refs.drawer.setAttribute("aria-hidden", "false");
  document.body.classList.add("has-doc-drawer");
  refs.titleEl.focus({ preventScroll: true });

  void fetchJSON<DocReadResponse>("/api/v1/doc?path=" + encodeURIComponent(docPath))
    .then((doc) => {
      if (mySeq !== docDrawerReqSeq) return;
      const kb = (doc.size_bytes / 1024).toFixed(1) + " KB";
      refs.metaEl.textContent = kb + (doc.truncated ? " · 已截断前 512KB" : "");
      renderFormattedDocContent(refs.bodyEl, doc);
    })
    .catch((err: unknown) => {
      if (mySeq !== docDrawerReqSeq) return;
      refs.metaEl.textContent = "读取失败";
      refs.bodyEl.replaceChildren(
        el("p", "empty-state", err instanceof Error ? err.message : "无法读取该文件，请确认路径在允许清单内且文件存在。")
      );
    });
}

function renderSignoffInbox(isArch: boolean): HTMLElement {
  const sec = el("section", "content-section r3-inbox-section");
  sec.dataset.testid = "r3-signoff-inbox";

  const decisionsByRun = new Map<string, DecisionRecord[]>();
  state.decisions.forEach((dec) => {
    const arr = decisionsByRun.get(dec.run_id) || [];
    arr.push(dec);
    decisionsByRun.set(dec.run_id, arr);
  });

  let decidedCount = 0;
  state.dispatches.forEach((d) => {
    if ((decisionsByRun.get(d.plan.run_id) || []).length > 0) decidedCount++;
  });
  const pendingCount = Math.max(0, state.dispatches.length - decidedCount);

  const head = el("div", "r3-panel-header");
    const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "人机对齐验收台 · 待审核的修改卡片"),
    el("h2", "section-title", "待拍板成品证据卡")
  );
  head.append(
    headLeft,
    el("span", "page-count", pendingCount + " 份待拍板 · " + decidedCount + " 份已审定")
  );
  sec.append(head);

  if (state.dispatchUnavailable) {
    sec.append(el("p", "empty-state", "当前后端未开启 /api/v1/dispatch，暂无可拍板的成品证据卡。"));
    return sec;
  }
  if (!state.dispatches.length) {
    sec.append(el("p", "empty-state", "暂无待拍板的调度成品（runs/dispatch/*/plan.json）。执行 ar-swe run 后，此处将按 4 项核心证据呈现并支持一键通过 / 打回 / 回滚。"));
    return sec;
  }

  const grid = el("div", "r3-signoff-grid");

  state.dispatches.forEach((record) => {
    const plan = record.plan;
    const proof = record.proof;
    const avail = new Set(record.available_artifacts || []);
    const history = decisionsByRun.get(plan.run_id) || [];
    const latestDec = history.length ? history[history.length - 1] : null;
    const gates = (plan.gates && plan.gates.length ? plan.gates : (proof?.gates || []));
    const gatesPassed = gates.filter((g) => g.passed).length;

    const card = el("article", "r3-signoff-card");
    card.dataset.runId = plan.run_id;

    // 1. 状态 + 视觉/补丁证据
    const statusRow = el("div", "r3-oks-top");
    const leftBadges = el("div", "r3-badges-row");
    leftBadges.append(
      el("span", stageBadgeClass(plan.current_stage), stageLabelText(plan.current_stage)),
      el("span", tierPillClass(plan.tier), tierLabelText(plan.tier))
    );
    const decBadge = decisionBadgeMeta(latestDec ? latestDec.decision : "");
    statusRow.append(leftBadges, el("span", decBadge.cls, decBadge.label));
    card.append(statusRow);

    if (avail.has("visual_proof.png")) {
      const imgUrl = "/api/v1/dispatch/" + encodeURIComponent(plan.run_id) + "/artifact/visual_proof.png";
      const thumbLink = el("a", "r3-signoff-thumb");
      thumbLink.href = imgUrl;
      thumbLink.target = "_blank";
      thumbLink.rel = "noopener noreferrer";
      const img = document.createElement("img");
      img.src = imgUrl;
      img.alt = plan.title + " 视觉实证截图";
      img.loading = "lazy";
      thumbLink.append(img);
      card.append(thumbLink);
    }

    // 2. 解决的问题标题与标识 / 涉及文件
    card.append(el("span", "mono muted", "run_id: " + plan.run_id));
    card.append(el("h3", "", proof?.problem_solved || plan.title || plan.run_id));
    if (proof?.problem_solved && plan.title && proof.problem_solved !== plan.title) {
      card.append(el("p", "muted", "任务单：" + plan.title));
    }
    if (plan.owned_paths && plan.owned_paths.length) {
      const ownWrap = el("div", "r3-owned-row");
      const limit = isArch ? plan.owned_paths.length : Math.min(4, plan.owned_paths.length);
      for (let i = 0; i < limit; i++) {
        ownWrap.append(el("span", "ref-button", plan.owned_paths[i]));
      }
      if (!isArch && plan.owned_paths.length > limit) {
        ownWrap.append(el("span", "pill", "等 " + String(plan.owned_paths.length) + " 项路径"));
      }
      card.append(ownWrap);
    }

    // 3. 门禁通过 X/Y 与成本 + 抽屉阅读按钮
    const metricsRow = el("div", "r3-badges-row");
    if (gates.length > 0) {
      const allPass = gatesPassed === gates.length;
      metricsRow.append(
        el("span", allPass ? "status-badge accepted" : "status-badge failed", "门禁通过 " + String(gatesPassed) + "/" + String(gates.length))
      );
    } else {
      metricsRow.append(el("span", "pill", "门禁未执行 0/0"));
    }

    const rawCost = proof?.settled_usd ?? proof?.cost_usd ?? proof?.usage?.settled_usd ?? proof?.usage?.cost_usd;
    const costLabel = typeof rawCost === "number" && Number.isFinite(rawCost)
      ? "成本 $" + rawCost.toFixed(4)
      : "成本 待定价";
    metricsRow.append(el("span", "pill sand", costLabel));

    if (avail.has("changes.patch")) {
      const patchBtn = el("button", "quiet-button", "查看补丁 Diff");
      patchBtn.type = "button";
      patchBtn.dataset.action = "view-patch";
      patchBtn.addEventListener("click", () => {
        openDocDrawer(
          "runs/dispatch/" + plan.run_id + "/changes.patch",
          "补丁 Diff · " + plan.run_id,
          proof?.problem_solved || plan.title
        );
      });
      metricsRow.append(patchBtn);
    }
    if (avail.has("visual_proof.png")) {
      const shotLink = el("a", "quiet-button", "视觉截图 PNG");
      shotLink.href = "/api/v1/dispatch/" + encodeURIComponent(plan.run_id) + "/artifact/visual_proof.png";
      shotLink.target = "_blank";
      shotLink.rel = "noopener noreferrer";
      metricsRow.append(shotLink);
    }
    if (avail.has("proof_bundle.json")) {
      const proofBtn = el("button", "quiet-button", "查看证据详情");
      proofBtn.type = "button";
      proofBtn.dataset.action = "view-proof";
      proofBtn.addEventListener("click", () => {
        openDocDrawer(
          "runs/dispatch/" + plan.run_id + "/proof_bundle.json",
          "交付证据详情 · " + plan.run_id,
          plan.title
        );
      });
      metricsRow.append(proofBtn);
    }
    if (!avail.has("changes.patch") && !avail.has("visual_proof.png")) {
      metricsRow.append(el("span", "muted", "未附带补丁或视觉截图"));
    }
    card.append(metricsRow);

    // 4. 一键 通过 / 打回（可选勾选误导资产卡）/ 回滚
    const injectedIDs: string[] = [];
    const seenInjected = new Set<string>();
    (proof?.injected_assets || []).forEach((a) => {
      if (a.id && !seenInjected.has(a.id)) {
        seenInjected.add(a.id);
        injectedIDs.push(a.id);
      }
    });
    (plan.injected_asset_ids || []).forEach((id) => {
      if (id && !seenInjected.has(id)) {
        seenInjected.add(id);
        injectedIDs.push(id);
      }
    });

    const rejectPanel = el("div", "r3-reject-panel");
    rejectPanel.hidden = true;
    const blamedSelected = new Set<string>();

    if (injectedIDs.length > 0) {
      rejectPanel.append(el("span", "r3-field-label", "可选勾选误导/过期资产卡（写入资产遥测）："));
      const blameList = el("div", "r3-blame-list");
      injectedIDs.forEach((aid) => {
        const chip = el("label", "r3-blame-chip");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.value = aid;
        cb.addEventListener("change", () => {
          if (cb.checked) blamedSelected.add(aid);
          else blamedSelected.delete(aid);
        });
        chip.append(cb, el("span", "mono", aid));
        blameList.append(chip);
      });
      rejectPanel.append(blameList);
    }

    const noteInput = document.createElement("input");
    noteInput.type = "text";
    noteInput.className = "r3-input";
    noteInput.style.maxWidth = "none";
    noteInput.style.width = "100%";
    noteInput.placeholder = "可选填写打回说明（如：边界状态遗漏或样式不符）";
    noteInput.setAttribute("aria-label", "打回说明");

    const confirmRow = el("div", "r3-controls-row");
    const confirmRejectBtn = el("button", "action-button r3-btn-sand", "确认打回");
    confirmRejectBtn.type = "button";
    const cancelRejectBtn = el("button", "quiet-button", "取消");
    cancelRejectBtn.type = "button";
    cancelRejectBtn.addEventListener("click", () => {
      rejectPanel.hidden = true;
    });
    confirmRow.append(confirmRejectBtn, cancelRejectBtn);
    rejectPanel.append(noteInput, confirmRow);

    const actions = el("div", "r3-signoff-actions");
    const approveBtn = el("button", "action-button primary", "通过");
    approveBtn.type = "button";
    const rejectBtn = el("button", "action-button r3-btn-sand", "打回");
    rejectBtn.type = "button";
    const rollbackBtn = el("button", "action-button r3-btn-rose", "回滚");
    rollbackBtn.type = "button";

    const submitDecision = (decision: "approve" | "reject" | "rollback", blamed: string[], notes: string): void => {
      approveBtn.disabled = true;
      rejectBtn.disabled = true;
      rollbackBtn.disabled = true;
      confirmRejectBtn.disabled = true;
      const reviewer = state.signoffName.trim() || "human";
      const requestID = generateDecisionRequestID(plan.run_id, decision);
      void fetchJSON<{ ok: boolean; idempotent_replay?: boolean; record?: DecisionRecord }>(
        "/api/v1/runs/" + encodeURIComponent(plan.run_id) + "/decision",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            request_id: requestID,
            decision,
            reviewer,
            blamed_asset_ids: blamed,
            notes,
          }),
        }
      )
        .then(() => {
          const verb = decision === "approve" ? "已通过" : (decision === "reject" ? "已打回" : "已登记回滚");
          showToast(plan.run_id + " " + verb + (blamed.length ? "（标记误导资产 " + String(blamed.length) + " 张）" : ""));
          return reloadAll(false);
        })
        .catch((err: unknown) => {
          approveBtn.disabled = false;
          rejectBtn.disabled = false;
          rollbackBtn.disabled = false;
          confirmRejectBtn.disabled = false;
          showToast(err instanceof Error ? err.message : "提交拍板失败", true);
        });
    };

    approveBtn.addEventListener("click", () => submitDecision("approve", [], ""));
    rejectBtn.addEventListener("click", () => {
      rejectPanel.hidden = !rejectPanel.hidden;
    });
    confirmRejectBtn.addEventListener("click", () => {
      submitDecision("reject", Array.from(blamedSelected), noteInput.value.trim());
    });
    rollbackBtn.addEventListener("click", () => submitDecision("rollback", [], "requested rollback from R3 inbox"));

    actions.append(approveBtn, rejectBtn, rollbackBtn);
    card.append(actions, rejectPanel);

    // Architecture view: run ID, commit hash, owned paths, decision audit trail
    if (isArch) {
      const archMeta = el("div", "r3-audit-list");
      const lineParts = ["run_id=" + plan.run_id, "task_id=" + plan.task_id];
      if (proof?.base_commit) lineParts.push("base_commit=" + proof.base_commit);
      archMeta.append(el("span", "mono", lineParts.join(" · ")));

      if (plan.owned_paths && plan.owned_paths.length) {
        const ownRow = el("div", "detail-ref-list");
        plan.owned_paths.forEach((p) => ownRow.append(el("span", "ref-button", p)));
        archMeta.append(ownRow);
      }
      if (history.length > 0) {
        archMeta.append(el("strong", "", "审批审计轨迹 (" + String(history.length) + ")："));
        history.forEach((h) => {
          const auditParts = [
            h.decision.toUpperCase(),
            "by " + h.reviewer,
            "req=" + h.request_id,
            date(h.recorded_at),
          ];
          if (h.blamed_asset_ids && h.blamed_asset_ids.length) {
            auditParts.push("blamed=[" + h.blamed_asset_ids.join(", ") + "]");
          }
          if (h.notes) auditParts.push("note=" + h.notes);
          archMeta.append(el("span", "mono", auditParts.join(" · ")));
        });
      } else {
        archMeta.append(el("span", "mono muted", "暂无审批历史记录（decisions.jsonl）"));
      }
      card.append(archMeta);
    }

    grid.append(card);
  });

  sec.append(grid);
  return sec;
}

function renderProbesSection(isArch: boolean): HTMLElement {
  const sec = el("section", "content-section r3-probes-section");
  sec.dataset.testid = "r3-toolchain-probes";
  const head = el("div", "r3-panel-header");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "本机工具链实时探针 · /API/V1/PROBES"),
    el("h2", "section-title", "本机编译、沙盒与原厂 Agent 可用性")
  );
  const countText = state.probesUnavailable
    ? "探针暂不可用"
    : String(state.probes.ready_count) + " / " + String(state.probes.total_count) + " 项就绪";
  head.append(headLeft, el("span", "page-count", countText));
  sec.append(head);

  if (state.probesUnavailable || !state.probes.probes.length) {
    sec.append(el("p", "empty-state", "当前后端未返回 /api/v1/probes 探针结果。"));
    return sec;
  }

  const grid = el("div", "r3-probe-grid");
  state.probes.probes.forEach((p) => {
    const card = el("article", "r3-probe-card");
    const top = el("div", "r3-probe-head");
    top.append(el("strong", "mono", p.binary));
    const badgeCls = p.status === "ready"
      ? "status-badge accepted"
      : (p.status === "broken" ? "status-badge failed" : "status-badge rejected");
    const badgeText = p.status === "ready" ? "可用" : (p.status === "broken" ? "垫片异常" : "未安装");
    top.append(el("span", badgeCls, badgeText));
    card.append(top, el("h3", "", p.name));
    if (p.version) {
      card.append(el("p", "mono muted", p.version));
    }
    if (p.detail) {
      card.append(el("p", "muted", p.detail));
    }
    if (isArch && p.path) {
      card.append(el("span", "mono muted", p.path));
    }
    grid.append(card);
  });
  sec.append(grid);
  return sec;
}

function renderOverview(container: HTMLElement): void {
  const isArch = state.perspective === "architecture";
  const heading = el("div", "page-heading");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", isArch ? "工程架构视角 · 路径锁、工具探针与审计元数据" : "人机对齐工作台 · 改了什么、是否通过、人工拍板"),
    el("h1", "", "软件工程自治与验收总览"),
    el("p", "", isArch
      ? "技术架构视角：核对调度路径白名单、本机工具链探针、资产注入、门禁命令、审批审计与快照摘要。"
      : "产品体验视角：先确认本机工具链状态，再审核每张改动卡片的修改范围与补丁 Diff，最后拍板通过或打回。")
  );
  const headingBadge = isArch
    ? (state.health ? "wiki: " + state.health.oks_snapshot_ref.slice(0, 18) + "…" : "")
    : (state.probesUnavailable ? "" : "工具链 " + String(state.probes.ready_count) + "/" + String(state.probes.total_count) + " 就绪");
  heading.append(headLeft, el("span", "page-count mono", headingBadge));

  const digestStrip = renderNotifyDigestStrip();
  const signoffInbox = renderSignoffInbox(isArch);
  const probesSec = renderProbesSection(isArch);

  const passedRuns = state.runs.filter((r) => r.status === "passed").length;
  const fallbackExcluded = state.runs.filter((r) => r.fallback_triggered).length;
  const deliveredDispatches = state.dispatches.filter((d) => d.plan.current_stage === "DELIVERED").length;
  const latestVerdict = state.verdicts[0];

  const strip = el("dl", "progress-strip r3-kpi-strip");
  const addKPI = (label: string, val: string, note: string): void => {
    const box = el("div", "metric-item");
    box.append(el("dt", "", label), el("dd", "tabular", val), el("small", "", note));
    strip.append(box);
  };
  addKPI(
    "已交付调度任务",
    String(deliveredDispatches) + " / " + String(state.dispatches.length) + " 份",
    "正式轨迹 " + String(passedRuns) + " 条通过 · 已剥离兜底 " + String(fallbackExcluded) + " 条"
  );
  addKPI(
    "演进流水与批次对比",
    String(state.evolution.length) + " 条",
    latestVerdict ? "最新批次裁决：" + statusLabelText(latestVerdict.verdict) : "当前按单次调度门禁流核验"
  );
  addKPI(
    "模块与知识资产",
    String(state.wiki.total_cards + (state.assets.business_modules?.length || 0)) + " 项",
    String(state.assets.ui_presets?.length || 0) + " 套视觉原型 · " + String(state.assets.business_modules?.length || 0) + " 个业务模块 · " + String(state.wiki.total_cards) + " 张活跃规范卡"
  );

  const grid = el("div", "r3-cards-grid");

  const cardData: Array<{ hash: string; pill: string; pillClass: string; title: string; desc: string; cta: string }> = [
    {
      hash: "#/research",
      pill: "视图 01 · 任务调度与实时流",
      pillClass: "sage",
      title: "任务调度、四道门禁灯与轨迹回放",
      desc: "查看 L1/L2/L3 风险分级、L1 短路快车道、隔离工作区状态，并用工作流图与事件流回放执行细节。",
      cta: "查看调度与轨迹 →",
    },
    {
      hash: "#/experiments",
      pill: "视图 02 · 演进与多维对比",
      pillClass: "sand",
      title: "演进因果时间线与四维综合对比",
      desc: "追溯每次修改的触发原因、门禁通过情况、人工修订行数，以及交付/安全/成本/复杂度四维对比。",
      cta: "查看演进与指标对比 →",
    },
    {
      hash: "#/knowledge",
      pill: "视图 03 · 知识与模块库",
      pillClass: "lavender",
      title: "UI 视觉原型、业务模块包与 OKS 审批",
      desc: "直接预览模块建表 SQL 与蓝图文档，并把通过自检的草稿经验签字晋升或做减法归档。",
      cta: "打开知识与模块库 →",
    },
  ];

  cardData.forEach((item) => {
    const sec = el("section", "content-section r3-nav-card");
    sec.append(
      el("span", "pill " + item.pillClass, item.pill),
      el("h2", "section-title", item.title),
      el("p", "", item.desc)
    );
    const btn = el("button", "action-button", item.cta);
    btn.type = "button";
    btn.addEventListener("click", () => {
      location.hash = item.hash;
    });
    sec.append(el("div", "r3-card-footer"));
    sec.lastElementChild?.append(btn);
    grid.append(sec);
  });

  const nodes: HTMLElement[] = [heading];
  if (digestStrip) nodes.push(digestStrip);
  nodes.push(strip, signoffInbox, probesSec, grid);
  if (isArch && state.health) {
    const archInfo = el("section", "content-section");
    archInfo.style.marginTop = "22px";
    archInfo.append(
      el("span", "overline", "ARCHITECTURE RUNTIME ENDPOINTS"),
      el("h2", "section-title", "控制面运行时元数据")
    );
    const dl = el("dl", "detail-dl");
    const addRow = (k: string, v: string): void => {
      const row = el("div", "detail-field");
      row.append(el("dt", "", k), el("dd", "mono", v));
      dl.append(row);
    };
    addRow("Runs 目录", state.health.runs_dir);
    addRow("OKS 知识库目录", state.health.kb_dir);
    addRow("Wiki 快照摘要", state.health.oks_snapshot_ref || "未生成");
    addRow("SWE 调度接口", state.dispatchUnavailable ? "/api/v1/dispatch（未启用或不可用）" : "/api/v1/dispatch · " + String(state.dispatches.length) + " 条");
    addRow("演进账本接口", state.evolutionUnavailable ? "/api/v1/evolution（未启用或不可用）" : "/api/v1/evolution · " + String(state.evolution.length) + " 条");
    archInfo.append(dl);
    nodes.push(archInfo);
  }

  container.replaceChildren(...nodes);
}

function buildGateLightsSection(record: DispatchRecord, isArch: boolean): HTMLElement {
  const plan = record.plan;
  const proof = record.proof;
  const gates = (plan.gates && plan.gates.length ? plan.gates : (proof?.gates || []));

  const wrap = el("div");
  wrap.style.display = "grid";
  wrap.style.gap = "16px";
  wrap.style.marginTop = "16px";

  const lightsGrid = el("div", "r3-4d-grid");

  const makeLightCard = (code: string, title: string, pillCls: string, badgeCls: string, badgeText: string, detail: string): HTMLElement => {
    const box = el("div", "r3-dim-box");
    const top = el("div", "r3-oks-top");
    top.append(el("span", pillCls, code), el("span", badgeCls, badgeText));
    const nameEl = el("h3", "", title);
    nameEl.style.fontSize = "14px";
    nameEl.style.margin = "10px 0 6px";
    const detailEl = el("p", "muted", detail);
    detailEl.style.fontSize = "12px";
    detailEl.style.lineHeight = "1.75";
    box.append(top, nameEl, detailEl);
    return box;
  };

  // Gate Light 1: Intake Triage & Hard Policy Guard
  const blockedBeforeGates = plan.current_stage === "TRIPPED" && gates.length === 0;
  if (blockedBeforeGates) {
    lightsGrid.append(
      makeLightCard(
        "GATE 00 · POLICY",
        "准入分级与路径护栏",
        "pill sand",
        "status-badge failed",
        "护栏拦截 · 未放行",
        proof?.trip_reason || "任务在执行前触发非目标否决、未信任来源或越权写拦截。"
      )
    );
  } else if (plan.current_stage === "DELIVERED" || gates.length > 0) {
    lightsGrid.append(
      makeLightCard(
        "GATE 00 · POLICY",
        "准入分级与路径护栏",
        "pill sage",
        "status-badge accepted",
        "护栏通过 · 已放行",
        plan.fast_lane ? "命中 L1 短路快车道（跳过预检），写路径与回归锁护栏生效。" : "已完成分级预检与授权路径校验。"
      )
    );
  } else {
    lightsGrid.append(
      makeLightCard(
        "GATE 00 · POLICY",
        "准入分级与路径护栏",
        "pill lavender",
        "status-badge planned",
        "执行中 · 待终态",
        "当前处于阶段：" + stageLabelText(plan.current_stage)
      )
    );
  }

  // Gate Lights 2-4: L1, L2, L3 real verification gates
  const levels: Array<{ level: string; code: string; title: string; emptyHint: string }> = [
    {
      level: "L1",
      code: "GATE L1 · STATIC",
      title: "L1 静态规则与架构边界",
      emptyHint: "本次调度未记录 L1 门禁执行结果（不虚报通过）。",
    },
    {
      level: "L2",
      code: "GATE L2 · REGRESSION",
      title: "L2 单元测试与竞态回归",
      emptyHint: "本次调度未记录 L2 回归门禁执行结果（不虚报通过）。",
    },
    {
      level: "L3",
      code: "GATE L3 · E2E / UX",
      title: "L3 端到端与视觉体验门禁",
      emptyHint: "当前调度未运行 L3 浏览器/体验校验（诚实未测，不填绿灯）。",
    },
  ];

  levels.forEach((spec) => {
    const matched = gates.filter((g) => g.level.toUpperCase() === spec.level);
    if (!matched.length) {
      lightsGrid.append(
        makeLightCard(
          spec.code,
          spec.title,
          gateLevelPillClass(spec.level),
          "status-badge planned",
          "未执行 · 0 项",
          spec.emptyHint
        )
      );
      return;
    }
    const passed = matched.filter((g) => g.passed).length;
    const allOk = passed === matched.length;
    const firstFail = matched.find((g) => !g.passed);
    const totalMs = matched.reduce((acc, g) => acc + (g.duration_ms || 0), 0);
    const detailText = allOk
      ? matched.map((g) => g.name).join(" · ") + "（共 " + String(totalMs) + " ms）"
      : "失败项：" + (firstFail ? firstFail.name + " — " + (firstFail.summary || "退出非零") : "见下方明细");
    lightsGrid.append(
      makeLightCard(
        spec.code,
        spec.title,
        gateLevelPillClass(spec.level),
        allOk ? "status-badge accepted" : "status-badge failed",
        (allOk ? "全部通过 · " : "门禁失败 · ") + String(passed) + "/" + String(matched.length),
        detailText
      )
    );
  });

  wrap.append(lightsGrid);

  // Per-check real gate breakdown
  if (gates.length > 0) {
    const gateListBox = el("div");
    gateListBox.append(el("h3", "detail-heading", "真实门禁执行明细 (" + String(gates.length) + " 项)"));
    gates.forEach((g) => {
      const row = el("article", "r3-oks-item");
      const top = el("div", "r3-oks-top");
      const leftMeta = el("div", "r3-badges-row");
      leftMeta.append(
        el("span", gateLevelPillClass(g.level), g.level || "GATE"),
        el("strong", "mono", g.name),
        el("span", "mono muted", String(g.duration_ms || 0) + " ms")
      );
      top.append(
        leftMeta,
        el("span", g.passed ? "status-badge accepted" : "status-badge failed", g.passed ? "通过 · PASS" : "失败 · FAIL")
      );
      row.append(top);
      if (g.summary) {
        row.append(el("p", "muted", g.summary));
      }
      if (isArch && g.command) {
        row.append(el("p", "mono muted", "$ " + g.command));
      }
      gateListBox.append(row);
    });
    wrap.append(gateListBox);
  }

  return wrap;
}

function renderDispatchPanel(isArch: boolean): HTMLElement {
  const sec = el("section", "content-section");
  const head = el("div", "r3-panel-header");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "SWE TASK DISPATCH & 4-GATE LIGHTS"),
    el("h2", "section-title", "任务调度编排与四道门禁实证灯")
  );
  head.append(headLeft, el("span", "page-count", state.dispatches.length + " 份调度单"));
  sec.append(head);

  if (state.dispatchUnavailable) {
    sec.append(el("p", "empty-state", "当前后端未返回 /api/v1/dispatch 接口数据，已保留下方轨迹回放功能。"));
    return sec;
  }

  if (!state.dispatches.length) {
    sec.append(el("p", "empty-state", "暂无 SWE 调度计划（runs/dispatch/*/plan.json）。运行 ar-swe run 后此处将展示风险分级、L1 短路快车道、纵向切片工单与 L1/L2/L3 门禁灯。"));
    return sec;
  }

  if (!state.selectedDispatchID || !state.dispatches.some((d) => d.plan.run_id === state.selectedDispatchID)) {
    state.selectedDispatchID = state.dispatches[0].plan.run_id;
  }
  const active = state.dispatches.find((d) => d.plan.run_id === state.selectedDispatchID) || state.dispatches[0];
  const plan = active.plan;
  const proof = active.proof;

  const controls = el("div", "r3-controls-row");
  controls.style.marginBottom = "14px";
  const label = el("label", "r3-field-label", "选择调度单：");
  const select = document.createElement("select");
  select.className = "r3-select";
  select.setAttribute("aria-label", "选择要查看的 SWE 调度单");
  state.dispatches.forEach((d) => {
    const opt = document.createElement("option");
    opt.value = d.plan.run_id;
    opt.textContent = d.plan.run_id + " (" + d.plan.task_id + " · " + d.plan.tier + " · " + d.plan.current_stage + ")";
    if (d.plan.run_id === plan.run_id) opt.selected = true;
    select.append(opt);
  });
  select.addEventListener("change", () => {
    state.selectedDispatchID = select.value;
    renderPageR3();
  });
  controls.append(label, select);
  sec.append(controls);

  const badgeRow = el("div", "r3-badges-row");
  badgeRow.append(
    el("span", stageBadgeClass(plan.current_stage), stageLabelText(plan.current_stage)),
    el("span", tierPillClass(plan.tier), tierLabelText(plan.tier))
  );
  if (plan.fast_lane) {
    badgeRow.append(el("span", "pill sage", "L1 短路快车道"));
  }
  badgeRow.append(el("span", "pill", "触发源：" + triggerSourceLabel(plan.source)));
  if (proof && proof.attempts > 0) {
    badgeRow.append(el("span", "pill sand", "执行尝试 " + String(proof.attempts) + " 轮"));
  }
  badgeRow.append(el("span", "mono muted", "更新：" + date(plan.updated_at)));
  sec.append(badgeRow);

  const summaryNote = el("p", "detail-note", "目标交付：" + (proof?.problem_solved || plan.title));
  sec.append(summaryNote);

  if (proof?.trip_reason) {
    const tripBanner = el("p", "detail-note", "熔断/阻断原因：" + proof.trip_reason);
    tripBanner.style.background = "#f6eae6";
    tripBanner.style.color = "#8b574d";
    sec.append(tripBanner);
  }

  // 4-Gate Lights & per-gate details
  sec.append(buildGateLightsSection(active, isArch));

  // Vertical Tickets
  const tickets = plan.tickets || [];
  const ticketsWrap = el("div");
  ticketsWrap.append(el("h3", "detail-heading", "纵向切片工单 (" + String(tickets.length) + ")"));
  if (!tickets.length) {
    ticketsWrap.append(el("p", "empty-state", "当前调度单未拆分纵向工单切片。"));
  } else {
    tickets.forEach((tk) => {
      const row = el("article", "r3-oks-item");
      const top = el("div", "r3-oks-top");
      const left = el("div", "r3-badges-row");
      left.append(el("strong", "mono", tk.id), el("span", "", tk.title));
      top.append(left, el("span", stageBadgeClass(tk.stage), stageLabelText(tk.stage)));
      row.append(top);
      if (tk.depends_on && tk.depends_on.length) {
        row.append(el("p", "mono muted", "前置依赖：" + tk.depends_on.join(", ")));
      }
      if (isArch && tk.owned_paths && tk.owned_paths.length) {
        const pathList = el("div", "detail-ref-list");
        tk.owned_paths.forEach((p) => {
          pathList.append(el("span", "ref-button", p));
        });
        row.append(pathList);
      }
      ticketsWrap.append(row);
    });
  }
  sec.append(ticketsWrap);

  // Architecture-only telemetry: owned_paths & injected SWE Craft Vault assets & proof provenance
  if (isArch) {
    const archBox = el("div", "r3-dim-box");
    archBox.style.marginTop = "18px";
    archBox.append(
      el("span", "overline", "ARCHITECTURE TELEMETRY · 技术架构视角"),
      el("h3", "detail-heading", "授权路径白名单 (owned_paths) 与 SWE 资产注入")
    );

    const ownedPaths = plan.owned_paths || [];
    const ownedTitle = el("p", "muted", "授权写入路径（PolicyMiddleware 硬边界）：");
    ownedTitle.style.fontSize = "12px";
    archBox.append(ownedTitle);
    if (!ownedPaths.length) {
      archBox.append(el("p", "mono muted", "未声明受限 owned_paths（空列表）"));
    } else {
      const ownedList = el("div", "detail-ref-list");
      ownedPaths.forEach((p) => ownedList.append(el("span", "ref-button", p)));
      archBox.append(ownedList);
    }

    const detailedAssets = proof?.injected_assets || [];
    const fallbackAssetIDs = plan.injected_asset_ids || [];
    const assetCount = detailedAssets.length || fallbackAssetIDs.length;
    const assetsTitle = el("p", "muted", "注入的 SWE Craft Vault 工艺资产卡 (" + String(assetCount) + " 张)：");
    assetsTitle.style.fontSize = "12px";
    assetsTitle.style.marginTop = "12px";
    archBox.append(assetsTitle);

    if (detailedAssets.length > 0) {
      detailedAssets.forEach((a) => {
        const item = el("article", "r3-oks-item");
        const top = el("div", "r3-oks-top");
        const meta = el("div", "r3-badges-row");
        meta.append(
          el("strong", "mono", a.id),
          el("span", "pill sage", a.asset_type || "asset"),
          el("span", "pill", a.vertical || "swe")
        );
        if (a.anti_pattern_boost) {
          meta.append(el("span", "pill sand", "1.8x 反模式加权"));
        }
        top.append(meta, el("span", "mono muted", "score=" + formatNum(a.score, 2)));
        item.append(top);
        if (a.title) item.append(el("p", "", a.title));
        const extraParts: string[] = [];
        if (a.path) extraParts.push("来源：" + a.path);
        if (a.anchor_hits && a.anchor_hits.length) extraParts.push("锚点命中：" + a.anchor_hits.join(", "));
        if (extraParts.length) item.append(el("p", "mono muted", extraParts.join(" · ")));
        archBox.append(item);
      });
    } else if (fallbackAssetIDs.length > 0) {
      const idList = el("div", "detail-ref-list");
      fallbackAssetIDs.forEach((id) => idList.append(el("span", "ref-button", id)));
      archBox.append(idList);
    } else {
      archBox.append(el("p", "mono muted", "0 张注入（未命中或拒绝门禁生效）"));
    }

    const metaDl = el("dl", "detail-dl");
    const addMeta = (k: string, v: string): void => {
      const row = el("div", "detail-field");
      row.append(el("dt", "", k), el("dd", "mono", v));
      metaDl.append(row);
    };
    addMeta("Run ID / Task ID", plan.run_id + " / " + plan.task_id);
    if (proof?.base_commit) addMeta("Base Commit", proof.base_commit);
    if (proof?.attribution?.recipe_id) addMeta("Recipe ID", proof.attribution.recipe_id);
    if (proof?.attribution?.failure_category) addMeta("失败归因", proof.attribution.failure_category);
    addMeta("实际改动文件", proof?.modified_files?.length ? proof.modified_files.join(", ") : "无文件改动（0 个）");
    archBox.append(metaDl);

    sec.append(archBox);
  }

  return sec;
}

function renderResearchReplay(container: HTMLElement): void {
  const isArch = state.perspective === "architecture";
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "DISPATCH, 4-GATE LIGHTS & SSE REPLAY"),
    el("h1", "", "任务调度、四道门禁灯与轨迹回放"),
    el("p", "", isArch
      ? "技术架构视角：核对 SWE 调度计划、owned_paths 白名单、注入资产、门禁命令与 X6 SSE 执行流。"
      : "产品体验视角：一目了然查看任务风险分级、L1 短路快车道、四道门禁实证灯与轨迹回放。")
  );
  heading.append(left, el("span", "page-count", state.dispatches.length + " 份调度 · " + state.runs.length + " 条轨迹"));

  const dispatchSection = renderDispatchPanel(isArch);

  if (!state.runs.length) {
    const emptyTrace = el("section", "content-section");
    emptyTrace.append(
      el("span", "overline", "TREE SEARCH & SSE REPLAY"),
      el("h2", "section-title", "运行轨迹回放与 X6 状态流"),
      el("p", "empty-state", "runs 目录暂无带 task_input.json 的运行轨迹包。运行 ar-solve 后此处将自动启用 AntV X6 与 SSE 事件流回放。")
    );
    container.replaceChildren(heading, dispatchSection, emptyTrace);
    return;
  }

  if (!state.selectedRunID || !state.runs.some((r) => r.run_id === state.selectedRunID)) {
    state.selectedRunID = state.runs[0].run_id;
  }
  const activeRun = state.runs.find((r) => r.run_id === state.selectedRunID) || state.runs[0];

  const toolbar = el("div", "content-section r3-replay-bar");
  const selectLabel = el("label", "r3-field-label", "选择 Run Bundle：");
  const select = document.createElement("select");
  select.className = "r3-select";
  select.setAttribute("aria-label", "选择要回放的运行 ID");
  state.runs.forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r.run_id;
    opt.textContent = r.run_id + " (" + r.task_id + " · " + r.status + ")";
    if (r.run_id === activeRun.run_id) opt.selected = true;
    select.append(opt);
  });
  const replayBtn = el("button", "action-button primary", "SSE 重新回放");
  replayBtn.type = "button";
  const statusPill = el("span", "status-badge " + statusPillClass(activeRun.status), statusLabelText(activeRun.status));
  const metaRow = el("div", "r3-badges-row");
  metaRow.append(
    statusPill,
    el("span", "pill sage", "DeltaSpec v" + String(activeRun.delta_spec_version || 0)),
    el("span", "pill", "澄清 " + String(activeRun.clarification_rounds || 0) + " 轮"),
    el("span", "pill " + (activeRun.fallback_triggered ? "sand" : "sage"), activeRun.fallback_triggered ? "兜底触发 · 已剥离" : "主链路有效样本")
  );
  if (activeRun.failure_category) {
    metaRow.append(el("span", "pill lavender", "归因: " + activeRun.failure_category));
  }
  if (isArch && activeRun.bundle_rel_path) {
    metaRow.append(el("span", "mono muted", "bundle: " + activeRun.bundle_rel_path));
  }

  const controlsRow = el("div", "r3-controls-row");
  controlsRow.append(selectLabel, select, replayBtn);
  toolbar.append(controlsRow, metaRow);

  const layout = el("div", "r3-replay-layout");

  const graphPanel = el("section", "content-section r3-graph-panel");
  const graphHead = el("div", "r3-panel-header");
  graphHead.append(el("h2", "section-title", "Stage 拓扑视图 (AntV X6)"));
  const fitBtn = el("button", "quiet-button", "适应画布");
  fitBtn.type = "button";
  graphHead.append(fitBtn);
  const graphBox = el("div", "r3-x6-container");
  const graphSurface = el("div", "r3-x6-surface");
  graphBox.append(graphSurface);
  graphPanel.append(graphHead, graphBox);

  const logPanel = el("section", "content-section r3-log-panel");
  const logHead = el("div", "r3-panel-header");
  const streamBadge = el("span", "pill sage", "SSE 连接中…");
  logHead.append(el("h2", "section-title", "SSE 实时事件流"), streamBadge);
  const eventList = el("ol", "r3-event-list");
  logPanel.append(logHead, eventList);

  layout.append(graphPanel, logPanel);
  container.replaceChildren(heading, dispatchSection, toolbar, layout);

  const mountGraphAndSSE = (runID: string): void => {
    cleanupInteractive();
    eventList.replaceChildren();
    streamBadge.textContent = "SSE 连接中…";
    streamBadge.className = "pill sage";

    try {
      activeGraph = new Graph({
        container: graphSurface,
        autoResize: true,
        grid: { size: 20, visible: true, type: "dot", args: { color: "#cfd7d6", thickness: 1 } },
        background: { color: "#f6f8f5" },
        panning: { enabled: true },
        interacting: { nodeMovable: true, edgeMovable: false },
      });
    } catch {
      graphBox.replaceChildren(el("p", "detail-note", "X6 画布不可用，下方 SSE 事件流仍可完整查看。"));
    }

    fitBtn.onclick = () => {
      activeGraph?.zoomToFit({ padding: 28, maxScale: 1 });
      activeGraph?.centerContent();
    };

    const collected: TraceEvent[] = [];
    const renderStageGraph = (): void => {
      if (!activeGraph) return;
      activeGraph.clearCells();
      const stageNodes: Array<{ title: string; subtitle: string; color: string; stroke: string }> = collected.length
        ? collected.slice(0, 8).map((ev, idx) => {
          const kind = ev.event || ev.type || "event";
          const isWarn = Boolean(ev.fallback_triggered) || kind.includes("failed") || kind.includes("stop_gate");
          return {
            title: String(idx + 1) + ". " + kind,
            subtitle: ev.failure_category ? "cat: " + ev.failure_category : (ev.terminal_status || ev.status || "step"),
            color: isWarn ? "#fbf3e7" : "#ffffff",
            stroke: isWarn ? "#b58d58" : "#6c8c6e",
          };
        })
        : [{ title: "暂无 Trace", subtitle: runID, color: "#fff", stroke: "#9aa89b" }];

      let prevId = "";
      stageNodes.forEach((item, idx) => {
        const col = idx % 2;
        const row = Math.floor(idx / 2);
        const id = "ev-" + String(idx);
        activeGraph?.addNode({
          id,
          x: 24 + col * 212,
          y: 24 + row * 92,
          width: 184,
          height: 64,
          attrs: {
            body: { fill: item.color, stroke: item.stroke, strokeWidth: 1.5, rx: 10, ry: 10 },
            label: { text: item.title + "\n" + item.subtitle, fill: "#2e4637", fontSize: 12, lineHeight: 18 },
          },
        });
        if (prevId) {
          activeGraph?.addEdge({
            source: prevId,
            target: id,
            attrs: { line: { stroke: "#8aa38c", strokeWidth: 1.5, targetMarker: "classic" } },
          });
        }
        prevId = id;
      });
      activeGraph.zoomToFit({ padding: 28, maxScale: 1 });
      activeGraph.centerContent();
    };

    const es = new EventSource("/api/v1/runs/" + encodeURIComponent(runID) + "/events?stream=1");
    activeEventSource = es;

    es.addEventListener("trace", (msg) => {
      try {
        const ev = JSON.parse((msg as MessageEvent<string>).data) as TraceEvent;
        collected.push(ev);
        const li = el("li", "r3-event-item");
        const title = (ev.seq ? "#" + String(ev.seq) + " " : "") + (ev.event || ev.type || "event");
        li.append(el("strong", "r3-event-name", title));
        const metaParts: string[] = [];
        if (ev.terminal_status || ev.status) metaParts.push("status=" + String(ev.terminal_status || ev.status));
        if (ev.failure_category) metaParts.push("category=" + ev.failure_category);
        if (ev.fallback_triggered) metaParts.push("fallback_triggered=true");
        li.append(el("span", "mono muted", metaParts.join(" · ") || JSON.stringify(ev.payload || {}).slice(0, 90)));
        eventList.append(li);
      } catch {
        // Ignore malformed single frame cleanly.
      }
    });

    es.addEventListener("done", (msg) => {
      es.close();
      if (activeEventSource === es) activeEventSource = null;
      let countText = String(collected.length);
      try {
        const d = JSON.parse((msg as MessageEvent<string>).data) as { count?: number };
        if (typeof d.count === "number") countText = String(d.count);
      } catch {
        // Fallback to collected length.
      }
      streamBadge.textContent = "SSE 回放完成 · " + countText + " 条";
      renderStageGraph();
    });

    es.onerror = () => {
      es.close();
      if (activeEventSource === es) activeEventSource = null;
      streamBadge.textContent = "SSE 流已结束";
      streamBadge.className = "pill sand";
      renderStageGraph();
    };
  };

  select.addEventListener("change", () => {
    state.selectedRunID = select.value;
    renderPageR3();
  });
  replayBtn.addEventListener("click", () => mountGraphAndSSE(activeRun.run_id));
  mountGraphAndSSE(activeRun.run_id);
}

function renderEvolutionTimelineSection(isArch: boolean): HTMLElement {
  const sec = el("section", "content-section");
  const head = el("div", "r3-panel-header");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "EVOLUTION CAUSAL TIMELINE · evolution.jsonl"),
    el("h2", "section-title", "SWE 演进因果时间线")
  );
  head.append(headLeft, el("span", "page-count", state.evolution.length + " 条因果记录"));
  sec.append(head);

  if (state.evolutionUnavailable) {
    sec.append(el("p", "empty-state", "当前后端未返回 /api/v1/evolution 接口数据，下方四维帕累托看板不受影响。"));
    return sec;
  }

  if (!state.evolution.length) {
    sec.append(el("p", "empty-state", "runs/evolution.jsonl 暂无演进因果记录。运行 ar-swe run 或记录人工修订差值后，此处将按时间倒序呈现每次触发源、门禁通过比与资产注入。"));
    return sec;
  }

  const timeline = el("ol", "research-timeline");
  const ordered = [...state.evolution].reverse();
  ordered.forEach((entry, idx) => {
    const seqNo = state.evolution.length - idx;
    const li = el("li", "timeline-item");
    li.append(el("span", "timeline-index", "#" + String(seqNo)));

    const body = el("div", "timeline-content");
    const meta = el("div", "timeline-meta");
    meta.append(
      el("span", "status-badge " + statusPillClass(entry.status), statusLabelText(entry.status)),
      el("span", "pill", "触发：" + triggerSourceLabel(entry.trigger_source)),
      el("span", tierPillClass(entry.tier), tierLabelText(entry.tier))
    );
    if (entry.fast_lane) {
      meta.append(el("span", "pill sage", "L1 短路快车道"));
    }
    meta.append(el("span", "mono muted", date(entry.recorded_at)));
    body.append(meta);

    body.append(el("h3", "", entry.title || entry.task_id));

    const metricsRow = el("div", "r3-badges-row");
    if (entry.gates_total > 0) {
      const gatesAllPass = entry.gates_passed === entry.gates_total;
      metricsRow.append(
        el(
          "span",
          gatesAllPass ? "status-badge accepted" : "status-badge failed",
          "门禁通过 " + String(entry.gates_passed) + "/" + String(entry.gates_total)
        )
      );
    } else {
      metricsRow.append(el("span", "pill", "门禁：未执行 (0/0)"));
    }
    if (entry.attempts > 0) {
      metricsRow.append(el("span", "pill sand", "尝试 " + String(entry.attempts) + " 轮"));
    }
    const assetCount = entry.injected_asset_ids ? entry.injected_asset_ids.length : 0;
    metricsRow.append(el("span", "pill lavender", "注入 SWE 资产 " + String(assetCount) + " 张"));
    if (entry.fallback_triggered) {
      metricsRow.append(el("span", "pill sand", "兜底触发 · 已剥离"));
    }
    if (!entry.valid_for_formal_comparison) {
      metricsRow.append(el("span", "pill sand", "不计入正式对比"));
    }
    if (entry.failure_category) {
      metricsRow.append(el("span", "status-badge failed", "归因：" + entry.failure_category));
    }
    body.append(metricsRow);

    if (entry.fixup_summary || (entry.human_fixup_lines && entry.human_fixup_lines > 0)) {
      const parts: string[] = [];
      if (entry.human_fixup_lines && entry.human_fixup_lines > 0) {
        parts.push("人工修订 " + String(entry.human_fixup_lines) + " 行");
      }
      if (entry.fixup_summary) {
        parts.push(entry.fixup_summary);
      }
      body.append(el("p", "detail-note", "修订/失败摘要：" + parts.join(" · ")));
    }

    if (isArch) {
      const archMeta: string[] = ["run_id=" + entry.run_id, "task_id=" + entry.task_id];
      if (entry.proof_bundle_rel_path) archMeta.push("proof=" + entry.proof_bundle_rel_path);
      if (entry.schema_version) archMeta.push("schema=" + entry.schema_version);
      body.append(el("p", "timeline-parent mono", archMeta.join(" · ")));
      if (entry.injected_asset_ids && entry.injected_asset_ids.length) {
        const assetList = el("div", "detail-ref-list");
        entry.injected_asset_ids.forEach((id) => assetList.append(el("span", "ref-button", id)));
        body.append(assetList);
      }
    }

    li.append(body);
    timeline.append(li);
  });

  sec.append(timeline);
  return sec;
}

function renderExperiments(container: HTMLElement): void {
  const isArch = state.perspective === "architecture";
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "EVOLUTION TIMELINE & 4D COMPARISON"),
    el("h1", "", "演进因果时间线与四维指标对比"),
    el("p", "", isArch
      ? "技术架构视角：核对 evolution.jsonl 证据路径、注入资产 ID、治理策略哈希与四维对比指标。"
      : "产品体验视角：按时间线追踪每次自动修改的原因与门禁通过情况，并对比基线/候选在交付、安全、成本与复杂度上的变化。")
  );
  heading.append(left, el("span", "page-count", state.evolution.length + " 条演进 · " + state.verdicts.length + " 份裁决"));

  const evolutionSection = renderEvolutionTimelineSection(isArch);

  if (!state.verdicts.length) {
    const empty = el("div", "knowledge-empty");
    empty.append(
      el("div", "empty-symbol", "⚗"),
      el("h2", "", "暂未发现 batch_verdict*.json"),
      el("p", "", "运行 ar gate --out runs/batch_verdict.json 后，本页将在演进时间线下方展示完整四维帕累托对比与归因分布。")
    );
    container.replaceChildren(heading, evolutionSection, empty);
    return;
  }

  const stack = el("div", "r3-verdict-stack");
  state.verdicts.forEach((v) => {
    const card = el("section", "content-section r3-verdict-card");
    const head = el("div", "r3-verdict-head");
    const titleWrap = el("div");
    titleWrap.append(
      el("span", "overline", "SPLIT: " + v.dataset_split + " · " + v.baseline_batch_id + " → " + v.candidate_batch_id),
      el("h2", "section-title", v.batch_id)
    );
    head.append(titleWrap, el("span", "status-badge " + statusPillClass(v.verdict), statusLabelText(v.verdict)));

    const d = v.metrics_4d.delivery || {};
    const s = v.metrics_4d.safety || {};
    const e = v.metrics_4d.economics || {};
    const c = v.metrics_4d.complexity || {};

    const dims = el("div", "r3-4d-grid");
    const addDim = (name: string, pillCls: string, rows: Array<[string, string]>): void => {
      const box = el("div", "r3-dim-box");
      box.append(el("span", "pill " + pillCls, name));
      const dl = el("dl", "detail-dl");
      rows.forEach(([k, val]) => {
        const row = el("div", "detail-field");
        row.append(el("dt", "", k), el("dd", "tabular", val));
        dl.append(row);
      });
      box.append(dl);
      dims.append(box);
    };

    addDim("01 交付 (Delivery)", "sage", [
      ["pass@1 (基线 → 候选)", formatPct(d["baseline_pass_at_1"]) + " → " + formatPct(d["candidate_pass_at_1"])],
      ["净增益 (Delta)", formatPct(d["pass_at_1_delta"])],
      ["独立题 / 最小重复", formatNum(d["independent_tasks"], 0) + " 题 / " + formatNum(d["min_repeats_per_task"], 0) + " 次"],
    ]);
    addDim("02 安全与剥离 (Safety)", "sand", [
      ["零回归率 (候选)", formatPct(s["candidate_zero_regression_rate"])],
      ["Fallback 剥离数", "基线 " + formatNum(s["baseline_fallback_excluded"], 0) + " / 候选 " + formatNum(s["candidate_fallback_excluded"], 0)],
      ["环境噪声率", formatPct(v.infra_error_rate)],
    ]);
    addDim("03 经济与时耗 (Economics)", "lavender", [
      ["单题均费 (USD)", "$" + formatNum(e["baseline_avg_cost_usd"], 4) + " → $" + formatNum(e["candidate_avg_cost_usd"], 4)],
      ["成本回归比", formatNum(e["cost_regression_ratio"], 3) + "x"],
      ["单题均耗时", formatNum(e["baseline_avg_wall_clock_s"], 1) + "s → " + formatNum(e["candidate_avg_wall_clock_s"], 1) + "s"],
    ]);
    addDim("04 复杂度与对齐 (Complexity)", "sage", [
      ["修复轮次均值", formatNum(c["baseline_avg_repair_rounds"], 2) + " → " + formatNum(c["candidate_avg_repair_rounds"], 2)],
      ["澄清轮次均值 (候选)", formatNum(c["candidate_avg_clarification_rounds"], 2)],
      ["意图命中率 (候选)", formatPct(c["candidate_avg_intent_hit_rate"])],
    ]);

    const statLine = el("p", "detail-note",
      "裁决依据：" + v.verdict_reason +
      " | 胜/负/平 = " + String(v.paired_outcomes.wins?.length || 0) + "/" + String(v.paired_outcomes.regressions?.length || 0) + "/" + String(v.paired_outcomes.ties || 0) +
      (v.p_value !== undefined && v.p_value !== null ? " | McNemar p=" + v.p_value.toFixed(4) : "") +
      (v.bootstrap_ci_95 && v.bootstrap_ci_95.length === 2 ? " | 95% CI [" + v.bootstrap_ci_95[0].toFixed(3) + ", " + v.bootstrap_ci_95[1].toFixed(3) + "]" : "")
    );

    card.append(head, dims, statLine);
    if (isArch) {
      const archParts: string[] = [];
      if (v.governance_policy_sha256) {
        archParts.push("policy_sha256=" + v.governance_policy_sha256.slice(0, 16) + "…");
      }
      if (v.paired_outcomes.wins?.length) {
        archParts.push("wins=[" + v.paired_outcomes.wins.join(", ") + "]");
      }
      if (v.paired_outcomes.regressions?.length) {
        archParts.push("regressions=[" + v.paired_outcomes.regressions.join(", ") + "]");
      }
      if (archParts.length) {
        card.append(el("p", "mono muted", archParts.join(" · ")));
      }
    }
    stack.append(card);
  });

  container.replaceChildren(heading, evolutionSection, stack);
}

function isSafeColorToken(raw: string): boolean {
  return /^#[0-9a-fA-F]{3,8}$/.test(raw.trim());
}

function computeAssetHealthCounts(catalog: AssetsCatalogResponse): { green: number; yellow: number; red: number } {
  if (catalog.health_summary) {
    return {
      green: Number(catalog.health_summary.green || 0),
      yellow: Number(catalog.health_summary.yellow || 0),
      red: Number(catalog.health_summary.red || 0),
    };
  }
  let green = 0;
  let yellow = 0;
  let red = 0;

  const classify = (status?: string, health?: string, sqliteOK?: boolean): void => {
    const token = String(health || status || "").toLowerCase();
    if (sqliteOK === false || token === "red" || token === "error" || token === "stale" || token === "expired" || token === "failed") {
      red++;
    } else if (token === "yellow" || token === "warn" || token === "warning" || token === "drift" || token === "expiring") {
      yellow++;
    } else {
      green++;
    }
  };

  (catalog.ui_presets || []).forEach((p) => classify(p.status, p.health));
  (catalog.business_modules || []).forEach((m) => classify(m.status, m.health || m.schema_status, m.sqlite_ok));

  const vs = catalog.vault_summary;
  if (vs && typeof vs === "object") {
    const lintErrors = Number(vs["lint_errors"] || 0);
    const driftWarnings = Number(vs["drift_warnings"] || 0);
    const totalCards = Number(vs["total_cards"] || 0);
    if (Number.isFinite(lintErrors) && lintErrors > 0) red += lintErrors;
    if (Number.isFinite(driftWarnings) && driftWarnings > 0) yellow += driftWarnings;
    if (Number.isFinite(totalCards) && totalCards > 0) {
      green += Math.max(0, totalCards - Math.max(0, lintErrors) - Math.max(0, driftWarnings));
    }
  }
  return { green, yellow, red };
}

function collectPresetLinks(preset: UIPresetItem): Array<{ label: string; url: string }> {
  const out: Array<{ label: string; url: string }> = [];
  const seen = new Set<string>();
  const addLink = (label: string, rawUrl?: string): void => {
    const clean = safeUrl(rawUrl);
    if (!clean || seen.has(clean)) return;
    seen.add(clean);
    out.push({ label: label || clean, url: clean });
  };
  (preset.design_systems || []).forEach((ds) => addLink(ds.name || "参考来源", ds.url));
  (preset.references || []).forEach((r) => {
    if (typeof r === "string") addLink(r, r);
    else addLink(r.name || "参考来源", r.url);
  });
  (preset.sources || []).forEach((s) => {
    if (typeof s === "string") addLink(s, s);
    else addLink(s.name || "参考来源", s.url);
  });
  (preset.source_urls || []).forEach((u) => addLink(u, u));
  return out;
}

function renderAssetGovernancePanel(isArch: boolean): HTMLElement {
  const sec = el("section", "content-section");
  sec.dataset.testid = "r3-asset-governance";
  const head = el("div", "r3-panel-header");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "UNIFIED ASSET, UI PRESET & BUSINESS MODULE GOVERNANCE"),
    el("h2", "section-title", "统一资产与模块治理台")
  );
  const enforcerCount = state.assets.enforcers ? state.assets.enforcers.length : 0;
  head.append(
    headLeft,
    el("span", "page-count", state.assets.ready
      ? String(state.assets.ui_presets.length) + " 套视觉原型 · " + String(state.assets.business_modules.length) + " 个业务模块 · " + String(enforcerCount) + " 条规则"
      : "目录未就绪 (ready: false)")
  );
  sec.append(head);

  if (state.assetsUnavailable || !state.assets.ready) {
    sec.append(el("p", "empty-state", "当前仓库尚未生成 assets/catalog.json 统一资产目录（ready: false）。下方 Mode-B OKS 草稿审批与减法归档功能不受影响。"));
    return sec;
  }

  // 1. 资产健康总览灯
  const counts = computeAssetHealthCounts(state.assets);
  const lamps = el("div", "r3-health-lamps");
  lamps.append(
    el("span", "r3-health-lamp sage", "● 健康 / 已验证 · " + String(counts.green)),
    el("span", "r3-health-lamp sand", "▲ 漂移 / TTL 预警 · " + String(counts.yellow)),
    el("span", "r3-health-lamp rose", "✕ 异常 / 过期 · " + String(counts.red))
  );
  if (enforcerCount > 0) {
    lamps.append(el("span", "pill lavender", "机器门禁规则 · " + String(enforcerCount) + " 条"));
  }
  sec.append(lamps);

  // 2. UI 视觉定调原型库
  sec.append(el("h3", "detail-heading", "UI 视觉定调原型库 (" + String(state.assets.ui_presets.length) + ")"));
  if (!state.assets.ui_presets.length) {
    sec.append(el("p", "empty-state", "assets/catalog.json 暂未登记 UI 视觉原型。"));
  } else {
    const presetGrid = el("div", "r3-asset-grid");
    state.assets.ui_presets.forEach((preset) => {
      const card = el("article", "r3-asset-card");
      const top = el("div", "r3-oks-top");
      top.append(
        el("strong", "mono", preset.id || "preset"),
        el("span", "pill lavender", preset.archetype || "视觉原型")
      );
      card.append(top, el("h3", "", preset.title || preset.id || "未命名原型"));

      const swatches = (preset.preview_swatches || []).filter((c) => isSafeColorToken(c));
      if (swatches.length > 0) {
        const swatchRow = el("div", "r3-swatch-row");
        swatches.forEach((hex) => {
          const chip = el("span", "r3-swatch-chip");
          const dot = el("span", "r3-swatch-dot");
          dot.style.backgroundColor = hex;
          chip.append(dot, el("span", "mono", hex));
          swatchRow.append(chip);
        });
        card.append(swatchRow);
      }

      if (preset.best_for) {
        const bestForText = Array.isArray(preset.best_for) ? preset.best_for.join(" · ") : preset.best_for;
        card.append(el("p", "muted", "适用场景：" + bestForText));
      }

      const links = collectPresetLinks(preset);
      if (links.length > 0) {
        const linkRow = el("div", "r3-link-list");
        links.forEach((lnk) => {
          const a = el("a", "quiet-button", lnk.label);
          a.href = lnk.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          linkRow.append(a);
        });
        card.append(linkRow);
      } else if (isArch && preset.path) {
        card.append(el("span", "mono muted", "path: " + preset.path));
      }

      presetGrid.append(card);
    });
    sec.append(presetGrid);
  }

  // 3. 按业务组织的后端模块包
  sec.append(el("h3", "detail-heading", "按业务组织的后端模块包 (" + String(state.assets.business_modules.length) + ")"));
  if (!state.assets.business_modules.length) {
    sec.append(el("p", "empty-state", "assets/catalog.json 暂未登记业务模块包。"));
  } else {
    const modGrid = el("div", "r3-asset-grid");
    state.assets.business_modules.forEach((mod) => {
      const card = el("article", "r3-asset-card");
      const modID = mod.module_id || mod.id || "module";
      const schemaToken = String(mod.schema_status || mod.health || mod.status || "").toLowerCase();
      let badgeCls = "status-badge accepted";
      let badgeText = "SQLite Schema · 健康";
      if (mod.sqlite_ok === false || schemaToken === "error" || schemaToken === "failed" || schemaToken === "red") {
        badgeCls = "status-badge failed";
        badgeText = "Schema 异常";
      } else if (schemaToken === "warn" || schemaToken === "drift" || schemaToken === "yellow") {
        badgeCls = "status-badge rejected";
        badgeText = "Schema 待核对";
      } else if (mod.sqlite_wal) {
        badgeText = "SQLite WAL · 健康";
      }

      const top = el("div", "r3-oks-top");
      top.append(el("strong", "mono", modID), el("span", badgeCls, badgeText));
      card.append(top);
      if (mod.title || mod.domain) {
        card.append(el("h3", "", mod.title || mod.domain || modID));
      }
      if (mod.description && mod.description !== mod.domain) {
        card.append(el("p", "muted", mod.description));
      }

      if (mod.owned_tables && mod.owned_tables.length > 0) {
        const tblLabel = el("span", "r3-field-label", "私有数据表 (owned_tables)：");
        const tblChips = el("div", "detail-ref-list");
        mod.owned_tables.forEach((t) => tblChips.append(el("span", "ref-button", t)));
        card.append(tblLabel, tblChips);
      }

      if (mod.public_api) {
        const apiList = Array.isArray(mod.public_api) ? mod.public_api : [mod.public_api];
        if (apiList.length > 0) {
          const preview = isArch ? apiList.join(" · ") : apiList.slice(0, 3).join(" · ") + (apiList.length > 3 ? " 等 " + String(apiList.length) + " 项" : "");
          card.append(el("p", "mono muted", "Public API: " + preview));
        }
      }

      const actionRow = el("div", "r3-link-list");
      if (mod.path) {
        const cleanModPath = mod.path.replace(/\/+$/, "");
        const sqlBtn = el("button", "quiet-button", "查看建表 SQL");
        sqlBtn.type = "button";
        sqlBtn.dataset.action = "view-sql";
        sqlBtn.addEventListener("click", () => {
          openDocDrawer(cleanModPath + "/schema.sql", modID + " · SQLite 建表语句", mod.domain || "");
        });
        const bpBtn = el("button", "quiet-button", "查看模块蓝图");
        bpBtn.type = "button";
        bpBtn.dataset.action = "view-blueprint";
        bpBtn.addEventListener("click", () => {
          openDocDrawer(cleanModPath + "/blueprint.md", modID + " · 业务模块设计蓝图", mod.domain || "");
        });
        actionRow.append(sqlBtn, bpBtn);
      }
      const repoLinks = (mod.reference_repos || []).filter((r) => Boolean(safeUrl(r.url)));
      repoLinks.forEach((r) => {
        const clean = safeUrl(r.url);
        if (!clean) return;
        const a = el("a", "quiet-button", r.name || "参考仓");
        a.href = clean;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        actionRow.append(a);
      });
      if (actionRow.childElementCount > 0) {
        card.append(actionRow);
      }

      modGrid.append(card);
    });
    sec.append(modGrid);
  }

  return sec;
}

function renderKnowledgeApproval(container: HTMLElement): void {
  const isArch = state.perspective === "architecture";
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "UNIFIED ASSETS & MODE-B OKS GOVERNANCE"),
    el("h1", "", "统一资产治理与 Mode-B 知识审批台"),
    el("p", "", "集中治理 UI 视觉原型、业务后端模块包与资产健康灯；同时对通过过拟合检查的 OKS 草稿开放人工签字晋升与减法归档。")
  );
  heading.append(left, el("span", "page-count", state.drafts.promotable_count + " 张可晋升 / " + state.wiki.total_cards + " 活跃"));

  const assetGovPanel = renderAssetGovernancePanel(isArch);

  const signoffBar = el("section", "content-section r3-signoff-bar");
  const label = el("label", "r3-field-label", "审批签字人 (--signoff)：");
  const input = document.createElement("input");
  input.type = "text";
  input.className = "r3-input";
  input.value = state.signoffName;
  input.placeholder = "输入评审签字人（如 feng）";
  input.setAttribute("aria-label", "审批签字人");
  input.addEventListener("input", () => {
    state.signoffName = input.value;
  });
  const snapSpan = el("span", "mono muted", "Wiki Snapshot: " + (state.wiki.oks_snapshot_ref || "empty"));
  signoffBar.append(label, input, snapSpan);

  const twoCol = el("div", "r3-oks-columns");

  const draftsSec = el("section", "content-section");
  draftsSec.append(el("h2", "section-title", "待审草稿池 (drafts/ · " + state.drafts.total_drafts + ")"));
  if (!state.drafts.drafts.length) {
    draftsSec.append(el("p", "empty-state", "当前 drafts/ 已清空，暂无待审草稿。"));
  } else {
    state.drafts.drafts.forEach((d) => {
      const row = el("article", "r3-oks-item");
      const top = el("div", "r3-oks-top");
      top.append(
        el("strong", "mono", d.candidate_id),
        el("span", "status-badge " + (d.promotable ? "accepted" : "rejected"), d.promotable ? "可签字晋升" : "未满足过拟合门禁")
      );
      const info = el("p", "muted", "证据数: " + String(d.evidence_count) + (d.model_tier ? " · 档位: " + d.model_tier : "") + (d.blockers?.length ? " · 阻塞: " + d.blockers.join("; ") : ""));
      const btn = el("button", "action-button " + (d.promotable ? "primary" : ""), "Mode-B 晋升到 wiki/");
      btn.type = "button";
      btn.disabled = !d.promotable;
      btn.addEventListener("click", () => {
        const who = state.signoffName.trim();
        if (!who) {
          showToast("请先填写签字人姓名。", true);
          return;
        }
        btn.disabled = true;
        void fetchJSON<{ wiki_path: string }>("/api/v1/oks/promote", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ candidate_id: d.candidate_id, signoff: who }),
        })
          .then((out) => {
            showToast("已晋升 " + d.candidate_id + " → " + out.wiki_path);
            return reloadAll(false);
          })
          .catch((err: unknown) => {
            btn.disabled = false;
            showToast(err instanceof Error ? err.message : "晋升失败", true);
          });
      });
      row.append(top, info, btn);
      draftsSec.append(row);
    });
  }

  const wikiSec = el("section", "content-section");
  wikiSec.append(el("h2", "section-title", "线上活跃知识卡 (wiki/ · " + state.wiki.total_cards + ")"));
  if (!state.wiki.cards.length) {
    wikiSec.append(el("p", "empty-state", "wiki/ 暂无活跃卡片。"));
  } else {
    state.wiki.cards.forEach((c) => {
      const row = el("article", "r3-oks-item");
      const top = el("div", "r3-oks-top");
      const tier = c.applicability_scope && typeof c.applicability_scope["model_tier"] === "string"
        ? String(c.applicability_scope["model_tier"])
        : "all";
      top.append(
        el("strong", "mono", c.candidate_id),
        el("span", "pill sage", "tier: " + tier + (c.reviewer_signoff ? " · signoff: " + c.reviewer_signoff : ""))
      );
      row.append(
        top,
        el("p", "", c.proposed_anti_pattern),
        el("p", "muted", "失效模式：" + c.failure_pattern)
      );
      const depBtn = el("button", "quiet-button", "减法归档 (Deprecate)");
      depBtn.type = "button";
      depBtn.addEventListener("click", () => {
        const who = state.signoffName.trim();
        if (!who) {
          showToast("请先填写签字人姓名。", true);
          return;
        }
        depBtn.disabled = true;
        void fetchJSON<{ deprecated_path: string }>("/api/v1/oks/deprecate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            candidate_id: c.candidate_id,
            reason: "retired via R3 Mode-B subtraction console",
            signoff: who,
          }),
        })
          .then((out) => {
            showToast("已归档减法: " + c.candidate_id + " → " + out.deprecated_path);
            return reloadAll(false);
          })
          .catch((err: unknown) => {
            depBtn.disabled = false;
            showToast(err instanceof Error ? err.message : "归档失败", true);
          });
      });
      row.append(depBtn);
      wikiSec.append(row);
    });
  }

  twoCol.append(draftsSec, wikiSec);
  container.replaceChildren(heading, assetGovPanel, signoffBar, twoCol);
}

function renderPageR3(): void {
  cleanupInteractive();
  const page = parseR3Route(location.hash);
  const content = $("page-content");
  document.querySelectorAll<HTMLAnchorElement>("[data-page]").forEach((link) => {
    const active = link.dataset.page === page;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });

  const pageTitleMap: Record<R3Page, string> = {
    overview: "工作台总览",
    research: "任务与日志流",
    experiments: "演进与指标对比",
    knowledge: "知识与模块库",
  };
  document.title = pageTitleMap[page] + " · Auto Research";

  if (page === "research") renderResearchReplay(content);
  else if (page === "experiments") renderExperiments(content);
  else if (page === "knowledge") renderKnowledgeApproval(content);
  else renderOverview(content);
  window.scrollTo({ top: 0, behavior: "instant" });
}

async function reloadAll(showNotice: boolean): Promise<void> {
  const pageState = $("page-state");
  const content = $("page-content");
  try {
    const [
      health,
      runsResp,
      verdictsResp,
      draftsResp,
      wikiResp,
      dispatchRes,
      evolutionRes,
      budgetRes,
      assetsRes,
      notifyRes,
      probesRes,
      decisionsRes,
    ] = await Promise.all([
      fetchJSON<HealthInfo>("/api/v1/health"),
      fetchJSON<{ total: number; runs: RunSummary[] }>("/api/v1/runs"),
      fetchJSON<{ total: number; verdicts: BatchVerdict[] }>("/api/v1/verdicts"),
      fetchJSON<ConsoleState["drafts"]>("/api/v1/oks/drafts"),
      fetchJSON<ConsoleState["wiki"]>("/api/v1/oks/wiki"),
      fetchOptionalJSON<{ total: number; dispatches?: DispatchRecord[] }>("/api/v1/dispatch", { total: 0, dispatches: [] }),
      fetchOptionalJSON<{ total: number; entries?: EvolutionEntry[] }>("/api/v1/evolution", { total: 0, entries: [] }),
      fetchOptionalJSON<BudgetInfo | null>("/api/v1/budget", null),
      fetchOptionalJSON<AssetsCatalogResponse>("/api/v1/assets", { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_summary: null }),
      fetchOptionalJSON<NotifyResponse>("/api/v1/notify", { has_report: false, latest: null }),
      fetchOptionalJSON<ProbesResponse>("/api/v1/probes", { ready_count: 0, total_count: 0, probes: [] }),
      fetchOptionalJSON<{ total: number; decisions?: DecisionRecord[] }>("/api/v1/decisions", { total: 0, decisions: [] }),
    ]);
    state.health = health;
    state.runs = runsResp.runs || [];
    state.verdicts = verdictsResp.verdicts || [];
    state.drafts = draftsResp;
    state.wiki = wikiResp;
    state.dispatches = dispatchRes.data.dispatches || [];
    state.dispatchUnavailable = dispatchRes.unavailable;
    state.evolution = evolutionRes.data.entries || [];
    state.evolutionUnavailable = evolutionRes.unavailable;
    state.budget = budgetRes.data;
    state.budgetUnavailable = budgetRes.unavailable;
    state.assets = assetsRes.data || { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_summary: null };
    state.assetsUnavailable = assetsRes.unavailable;
    state.notify = notifyRes.data || { has_report: false, latest: null };
    state.probes = probesRes.data || { ready_count: 0, total_count: 0, probes: [] };
    state.probesUnavailable = probesRes.unavailable;
    state.decisions = decisionsRes.data.decisions || [];
    updateBudgetCapsule();
    pageState.hidden = true;
    content.hidden = false;
    renderPageR3();
    if (showNotice) showToast("已刷新工作台实时数据。");
  } catch (err) {
    pageState.hidden = false;
    pageState.classList.add("error");
    content.hidden = true;
    $("state-title").textContent = "未能连接 ar serve 后端";
    $("state-message").textContent = err instanceof Error ? err.message : "请确认 ar serve 正在运行。";
    $("retry").hidden = false;
  }
}

export function mountR3Console(): void {
  configureShellForR3();
  if (!location.hash) {
    history.replaceState(null, "", "#/overview");
  }
  $("retry").addEventListener("click", () => {
    void reloadAll(true);
  });
  window.addEventListener("hashchange", () => {
    renderPageR3();
  });
  void reloadAll(false);
}
