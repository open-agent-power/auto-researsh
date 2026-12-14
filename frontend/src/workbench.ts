import { $, date, el, safeUrl } from "./dom";

type WorkbenchRoute = "inbox" | "dispatch" | "evolution" | "vault";
type VaultTab = "ui" | "modules" | "oks";

interface GateCheckResult {
  level: string;
  name: string;
  passed: boolean;
  command?: string;
  summary?: string;
  duration_ms?: number;
}

interface AssetRef {
  id: string;
  title: string;
  asset_type: string;
  vertical: string;
  path?: string;
}

interface DispatchPlan {
  run_id: string;
  task_id: string;
  title: string;
  source?: string;
  tier: string;
  fast_lane?: boolean;
  current_stage: string;
  owned_paths?: string[];
  injected_asset_ids?: string[];
  gates?: GateCheckResult[];
  updated_at?: string;
}

interface ProofBundle {
  run_id: string;
  task_id: string;
  title: string;
  tier: string;
  passed: boolean;
  attempts: number;
  problem_solved?: string;
  modified_files?: string[];
  gates?: GateCheckResult[];
  injected_assets?: AssetRef[];
  trip_reason?: string;
  base_commit?: string;
  patch_rel_path?: string;
  delivery_branch?: string;
  tamper_checked?: boolean;
  created_at?: string;
}

interface DispatchMissionMeta {
  ui_preset?: string;
  business_modules?: string[];
  acceptance_criteria?: string;
  prompt?: string;
  agy_command?: string;
  ar_swe_command?: string;
}

interface DispatchRecord {
  plan: DispatchPlan;
  proof?: ProofBundle;
  mission?: DispatchMissionMeta;
  available_artifacts?: string[];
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

interface FastLoopResult {
  recorded_at: string;
  total_cards: number;
  counts?: Record<string, number>;
  blamed_card_ids?: string[];
  missing_anchor_ids?: string[];
  needs_review_count?: number;
  catalog_out_rel?: string;
}

interface EvolutionCycleResult {
  cycle_id: string;
  recorded_at: string;
  runs_analyzed: number;
  drafts_emitted: number;
  evolved_candidates: number;
  base_fitness: number;
  best_fitness: number;
  best_candidate_id?: string;
  accepted_novel_candidates?: number;
  fast_loop?: FastLoopResult;
  cycle_rel_path: string;
  reflection_rel_path: string;
  evolve_summary_rel_path: string;
  vault_refresh_rel_path: string;
  candidate_rel_paths?: string[];
  draft_ids?: string[];
}

interface EvolutionEntry {
  run_id: string;
  task_id: string;
  title: string;
  trigger_source: string;
  tier: string;
  fast_lane?: boolean;
  status: string;
  attempts: number;
  gates_passed: number;
  gates_total: number;
  failure_category?: string;
  injected_asset_ids?: string[];
  patch_rel_path?: string;
  delivery_branch?: string;
  recorded_at: string;
}

interface BudgetInfo {
  status: string;
  daily_cap_usd: number;
  settled_usd?: number | null;
  reserved_usd: number;
  cache_saved_usd: number;
  runs_today: number;
  runs_total: number;
  delivered_runs: number;
  pending_runs: number;
}

interface AssetRefLink {
  name?: string;
  url?: string;
  what_to_borrow?: string;
}

interface UIPresetItem {
  id?: string;
  title?: string;
  archetype?: string;
  best_for?: string | string[];
  when_not_to_use?: string;
  preview_swatches?: string[];
  design_systems?: AssetRefLink[];
  references?: Array<string | AssetRefLink>;
  path?: string;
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
  reference_repos?: AssetRefLink[];
  health?: string;
  sqlite_ok?: boolean;
  sqlite_wal?: boolean;
}

interface VaultCardCatalogItem {
  id: string;
  title: string;
  asset_type: string;
  vertical: string;
  status?: string;
  path: string;
  health?: string;
  hit_count?: number;
}

interface AssetsCatalogResponse {
  ready?: boolean;
  ui_presets: UIPresetItem[];
  business_modules: BusinessModuleItem[];
  enforcers?: Array<{ id?: string; description?: string; severity?: string }>;
  vault_cards?: VaultCardCatalogItem[];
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
  ready_count: number;
  total_count: number;
  probes: ToolchainProbe[];
}

interface DraftAuditItem {
  candidate_id: string;
  promotable: boolean;
  evidence_count: number;
  model_tier?: string;
  blockers?: string[];
}

interface OKSCandidate {
  candidate_id: string;
  failure_pattern: string;
  proposed_anti_pattern: string;
  reviewer_signoff?: string | null;
  applicability_scope?: Record<string, unknown>;
}

interface DocReadResponse {
  path: string;
  name: string;
  ext: string;
  size_bytes: number;
  truncated: boolean;
  content: string;
}

interface SearchHit {
  kind: string;
  id: string;
  title: string;
  subtitle?: string;
  route: string;
  doc_path?: string;
}

interface WorkbenchState {
  dispatches: DispatchRecord[];
  decisions: DecisionRecord[];
  evolution: EvolutionEntry[];
  cycles: EvolutionCycleResult[];
  fastLoop: FastLoopResult | null;
  budget: BudgetInfo | null;
  assets: AssetsCatalogResponse;
  probes: ProbesResponse;
  drafts: { total_drafts: number; promotable_count: number; drafts: DraftAuditItem[] };
  wiki: { oks_snapshot_ref: string; total_cards: number; cards: OKSCandidate[] };
  selectedRunID: string;
  vaultTab: VaultTab;
  vaultFilter: string;
  lastMissionCreated: { run_id: string; title: string; agy_command: string; ar_swe_command: string } | null;
  reviewer: string;
}

const state: WorkbenchState = {
  dispatches: [],
  decisions: [],
  evolution: [],
  cycles: [],
  fastLoop: null,
  budget: null,
  assets: { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_cards: [] },
  probes: { ready_count: 0, total_count: 0, probes: [] },
  drafts: { total_drafts: 0, promotable_count: 0, drafts: [] },
  wiki: { oks_snapshot_ref: "", total_cards: 0, cards: [] },
  selectedRunID: "",
  vaultTab: "ui",
  vaultFilter: "",
  lastMissionCreated: null,
  reviewer: "feng",
};

const patchCache = new Map<string, { loading: boolean; content?: string; error?: string }>();
let toastTimer = 0;
let drawerPathCurrent = "";
let drawerSeq = 0;
let searchSeq = 0;
let searchTimer = 0;

function showToast(msg: string, isError = false): void {
  window.clearTimeout(toastTimer);
  const node = $("ar-toast");
  node.textContent = msg;
  node.classList.toggle("error", isError);
  node.hidden = false;
  toastTimer = window.setTimeout(() => {
    node.hidden = true;
  }, isError ? 6500 : 4200);
}

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const raw = await res.text();
  let parsed: unknown = null;
  try {
    parsed = raw ? JSON.parse(raw) : null;
  } catch {
    throw new Error("服务响应格式异常 (" + String(res.status) + ")");
  }
  if (!res.ok) {
    const msg = typeof parsed === "object" && parsed !== null && "error" in parsed
      ? String((parsed as { error: unknown }).error)
      : "HTTP " + String(res.status);
    throw new Error(msg);
  }
  return parsed as T;
}

async function fetchSafe<T>(url: string, fallback: T): Promise<T> {
  try {
    return await fetchJSON<T>(url);
  } catch {
    return fallback;
  }
}

function parseRouteHash(): { route: WorkbenchRoute; params: URLSearchParams } {
  const raw = (location.hash || "#/inbox").replace(/^#\/?/, "");
  const [pathPart, qPart] = raw.split("?");
  const params = new URLSearchParams(qPart || "");
  const clean = (pathPart || "inbox").toLowerCase();
  if (clean === "dispatch" || clean === "research") return { route: "dispatch", params };
  if (clean === "evolution" || clean === "experiments") return { route: "evolution", params };
  if (clean === "vault" || clean === "knowledge") return { route: "vault", params };
  return { route: "inbox", params };
}

function isSafeColor(raw: string): boolean {
  return /^#[0-9a-fA-F]{3,8}$/.test(raw.trim());
}

function copyText(value: string, label: string): void {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    void navigator.clipboard.writeText(value).then(() => showToast("已复制" + label));
  } else {
    showToast(label + "：" + value);
  }
}

function buildCardTitleLookup(): Map<string, VaultCardCatalogItem> {
  const map = new Map<string, VaultCardCatalogItem>();
  (state.assets.vault_cards || []).forEach((c) => {
    if (c.id) map.set(c.id, c);
  });
  return map;
}

function humanCardTitle(id: string, rec?: DispatchRecord): string {
  const catalogMatch = buildCardTitleLookup().get(id);
  if (catalogMatch?.title) return catalogMatch.title;
  const injectedMatch = (rec?.proof?.injected_assets || []).find((a) => a.id === id);
  if (injectedMatch?.title) return injectedMatch.title;
  return id;
}

function closeDrawer(): void {
  $("ar-doc-backdrop").classList.remove("open");
  const drawer = $("ar-doc-drawer");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
  document.body.classList.remove("has-doc-drawer");
}

function renderDiffElement(content: string): HTMLElement {
  const box = el("div", "ar-diff-box");
  content.split("\n").forEach((line) => {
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
    box.append(el("div", cls, line === "" ? " " : line));
  });
  return box;
}

function openDocDrawer(docPath: string, title: string, subtitle = "", kicker = "文档与详情阅读"): void {
  drawerPathCurrent = docPath;
  const seq = ++drawerSeq;
  $("ar-doc-kicker").textContent = kicker;
  $("ar-doc-title").textContent = title;
  const subEl = $("ar-doc-subtitle");
  subEl.textContent = subtitle;
  subEl.hidden = !subtitle;
  $("ar-doc-path").textContent = docPath;
  $("ar-doc-size").textContent = "加载中…";
  $("ar-doc-body").replaceChildren(el("p", "ar-muted", "正在读取文件内容…"));

  $("ar-doc-backdrop").classList.add("open");
  const drawer = $("ar-doc-drawer");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  document.body.classList.add("has-doc-drawer");
  $("ar-doc-title").focus({ preventScroll: true });

  void fetchJSON<DocReadResponse>("/api/v1/doc?path=" + encodeURIComponent(docPath))
    .then((doc) => {
      if (seq !== drawerSeq) return;
      $("ar-doc-size").textContent = (doc.size_bytes / 1024).toFixed(1) + " KB" + (doc.truncated ? " (截断)" : "");
      if (doc.ext === ".patch" || doc.ext === ".diff") {
        $("ar-doc-body").replaceChildren(renderDiffElement(doc.content));
        return;
      }
      let display = doc.content;
      if (doc.ext === ".json") {
        try {
          display = JSON.stringify(JSON.parse(doc.content), null, 2);
        } catch {
          display = doc.content;
        }
      }
      $("ar-doc-body").replaceChildren(el("pre", "ar-code-pre", display));
    })
    .catch((err: unknown) => {
      if (seq !== drawerSeq) return;
      $("ar-doc-size").textContent = "读取失败";
      $("ar-doc-body").replaceChildren(el("p", "ar-muted", err instanceof Error ? err.message : "读取失败"));
    });
}

function openProbesDrawer(): void {
  drawerPathCurrent = "/api/v1/probes";
  drawerSeq++;
  $("ar-doc-kicker").textContent = "本机运行环境检查";
  $("ar-doc-title").textContent = "本机与宿主机 CLI 就绪情况";
  const subEl = $("ar-doc-subtitle");
  subEl.textContent = "系统会自动检测 Go / Python / Git 及 Windows agy.exe 状态";
  subEl.hidden = false;
  $("ar-doc-path").textContent = "/api/v1/probes";
  $("ar-doc-size").textContent = String(state.probes.ready_count) + "/" + String(state.probes.total_count) + " 就绪";

  const list = el("div");
  if (!state.probes.probes.length) {
    list.append(el("p", "ar-muted", "暂无探测结果"));
  } else {
    state.probes.probes.forEach((p) => {
      const row = el("div", "ar-probe-row");
      const left = el("div");
      left.append(el("strong", "", p.name + " "), el("span", "ar-mono ar-muted", "(" + p.binary + ")"));
      if (p.version) left.append(el("div", "ar-mono ar-muted", p.version));
      if (p.detail) left.append(el("div", "ar-muted", p.detail));

      const pillCls = p.status === "ready" ? "ar-pill sage" : (p.status === "broken" ? "ar-pill rose" : "ar-pill sand");
      const pillTxt = p.status === "ready" ? "就绪" : (p.status === "broken" ? "待修复" : "未安装");
      row.append(left, el("span", pillCls, pillTxt));
      list.append(row);
    });
  }
  $("ar-doc-body").replaceChildren(list);
  $("ar-doc-backdrop").classList.add("open");
  const drawer = $("ar-doc-drawer");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  document.body.classList.add("has-doc-drawer");
}

function decisionMapByRun(): Map<string, DecisionRecord> {
  const m = new Map<string, DecisionRecord>();
  state.decisions.forEach((d) => m.set(d.run_id, d));
  return m;
}

function queuePriority(rec: DispatchRecord, decMap: Map<string, DecisionRecord>): number {
  const decided = decMap.has(rec.plan.run_id);
  const st = rec.plan.current_stage;
  if (!decided && st === "TRIPPED") return 0;
  if (!decided && st === "DELIVERED") return 1;
  if (st === "INTAKE" || st === "EXECUTING" || st === "VERIFYING") return 2;
  return 3;
}

function plainStageBadge(rec: DispatchRecord, decMap: Map<string, DecisionRecord>): { cls: string; text: string } {
  const dec = decMap.get(rec.plan.run_id);
  if (dec?.decision === "approve") return { cls: "ar-pill sage", text: "已采用" };
  if (dec?.decision === "reject") return { cls: "ar-pill sand", text: "已打回修改" };
  if (dec?.decision === "rollback") return { cls: "ar-pill rose", text: "已回退" };
  if (rec.plan.current_stage === "TRIPPED") return { cls: "ar-pill rose", text: "需要你定夺" };
  if (rec.plan.current_stage === "DELIVERED") return { cls: "ar-pill sand", text: "待我体验" };
  if (rec.plan.current_stage === "INTAKE") return { cls: "ar-pill plum", text: "刚立项待执行" };
  return { cls: "ar-pill", text: "后台处理中" };
}

function updateChromeCapsules(): void {
  const probesEl = $("ar-probes-capsule");
  const ready = state.probes.ready_count;
  const total = state.probes.total_count;
  const agy = state.probes.probes.find((p) => p.id === "agy");
  const dotCls = ready > 0 ? (agy?.available ? "ar-dot sage" : "ar-dot sand") : "ar-dot rose";
  probesEl.replaceChildren(
    el("span", dotCls),
    el("span", "", total ? "本机环境 " + String(ready) + "/" + String(total) + (agy?.available ? " · agy 就绪" : "") : "环境待检测")
  );

  const budEl = $("ar-budget-capsule");
  if (!state.budget) {
    budEl.replaceChildren(el("span", "ar-dot sage"), el("span", "", "费用统计就绪"));
  } else {
    const b = state.budget;
    const cost = typeof b.settled_usd === "number" ? "$" + b.settled_usd.toFixed(2) : "本地零额外 API 费";
    budEl.replaceChildren(
      el("span", b.status === "tripped" ? "ar-dot rose" : "ar-dot sage"),
      el("span", "", "今日 " + String(b.runs_today) + " 次 · 花费 " + cost)
    );
  }

  const decMap = decisionMapByRun();
  const pendingCount = state.dispatches.filter((d) => !decMap.has(d.plan.run_id) && (d.plan.current_stage === "DELIVERED" || d.plan.current_stage === "TRIPPED")).length;
  const badge = $("ar-inbox-count");
  badge.textContent = String(pendingCount);
  badge.hidden = pendingCount === 0;

  $("ar-tree-count").textContent = String(state.dispatches.length);
  const tree = $("ar-sidebar-tree");
  if (!state.dispatches.length) {
    tree.replaceChildren(el("p", "ar-muted", "暂无成果记录"));
    return;
  }
  const sorted = [...state.dispatches].sort((a, b) => queuePriority(a, decMap) - queuePriority(b, decMap));
  const items = sorted.map((rec) => {
    const btn = el("button", "ar-tree-item" + (rec.plan.run_id === state.selectedRunID ? " active" : ""));
    btn.type = "button";
    const st = plainStageBadge(rec, decMap);
    const titleSpan = el("span", "title", rec.plan.title || rec.plan.run_id);
    btn.append(titleSpan, el("span", st.cls, st.text));
    btn.addEventListener("click", () => {
      state.selectedRunID = rec.plan.run_id;
      location.hash = "#/inbox?run=" + encodeURIComponent(rec.plan.run_id);
    });
    return btn;
  });
  tree.replaceChildren(...items);
}

function ensureInlinePatchLoaded(runID: string, onDone: () => void): void {
  if (patchCache.has(runID)) return;
  patchCache.set(runID, { loading: true });
  void fetchJSON<DocReadResponse>("/api/v1/doc?path=" + encodeURIComponent("runs/dispatch/" + runID + "/changes.patch"))
    .then((doc) => {
      patchCache.set(runID, { loading: false, content: doc.content });
      onDone();
    })
    .catch((err: unknown) => {
      patchCache.set(runID, { loading: false, error: err instanceof Error ? err.message : "读取改动明细失败" });
      onDone();
    });
}

function renderInboxPage(container: HTMLElement): void {
  const decMap = decisionMapByRun();
  const sorted = [...state.dispatches].sort((a, b) => queuePriority(a, decMap) - queuePriority(b, decMap));

  if (!sorted.length) {
    const empty = el("section", "ar-card ar-stack");
    empty.append(
      el("h2", "", "还没有待体验的新成果"),
      el("p", "ar-muted", "去「提需求与定风格」告诉系统你想要什么功能或体验改进，后台完成后会直接把成果摆到这里等你体验拍板。")
    );
    const goBtn = el("button", "ar-btn ar-btn-primary", "去提一个新需求 →");
    goBtn.type = "button";
    goBtn.style.alignSelf = "flex-start";
    goBtn.addEventListener("click", () => { location.hash = "#/dispatch"; });
    empty.append(goBtn);
    container.replaceChildren(empty);
    return;
  }

  if (!state.selectedRunID || !sorted.some((d) => d.plan.run_id === state.selectedRunID)) {
    state.selectedRunID = sorted[0].plan.run_id;
  }
  const active = sorted.find((d) => d.plan.run_id === state.selectedRunID) || sorted[0];

  const needAttention = sorted.filter((d) => !decMap.has(d.plan.run_id) && (d.plan.current_stage === "DELIVERED" || d.plan.current_stage === "TRIPPED")).length;
  const approvedCount = sorted.filter((d) => decMap.get(d.plan.run_id)?.decision === "approve").length;
  const learnedCount = (state.fastLoop?.blamed_card_ids?.length || 0) + (state.cycles.length ? 1 : 0);

  const kpis = el("dl", "ar-kpi-grid");
  const addKpi = (label: string, val: string, note: string): void => {
    const box = el("div", "ar-kpi-card");
    box.append(el("dt", "", label), el("dd", "", val), el("small", "", note));
    kpis.append(box);
  };
  addKpi("待我体验确认", String(needAttention) + " 项", "做完的成品与异常阻塞会排在最前面");
  addKpi("已采用成品", String(approvedCount) + " 项", "共 " + String(sorted.length) + " 次真实需求与修复记录");
  addKpi("系统已学经验", String(learnedCount) + " 条", "每次反馈都会让后续任务更贴合你的体验偏好");

  const split = el("div", "ar-inbox-layout");
  const queuePanel = el("div", "ar-queue-panel");
  sorted.forEach((rec) => {
    const item = el("button", "ar-queue-item" + (rec.plan.run_id === active.plan.run_id ? " is-selected" : ""));
    item.type = "button";
    const top = el("div", "ar-row-between");
    const badge = plainStageBadge(rec, decMap);
    const when = rec.plan.updated_at ? date(rec.plan.updated_at) : "";
    top.append(el("span", badge.cls, badge.text), el("span", "ar-muted", when));
    const title = el("div", "ar-queue-title", rec.proof?.problem_solved || rec.plan.title || "未命名成果");
    item.append(top, title);
    item.addEventListener("click", () => {
      state.selectedRunID = rec.plan.run_id;
      updateChromeCapsules();
      renderInboxPage(container);
    });
    queuePanel.append(item);
  });

  // Right Pane: Outcome-First Experience Desk (Progressive Disclosure)
  const desk = el("section", "ar-card ar-focus-desk");
  const plan = active.plan;
  const proof = active.proof;
  const avail = new Set(active.available_artifacts || []);
  const dec = decMap.get(plan.run_id);
  const badge = plainStageBadge(active, decMap);
  const gates = plan.gates || proof?.gates || [];
  const gatesPassed = gates.filter((g) => g.passed).length;

  const head = el("div", "ar-focus-header");
  const hLeft = el("div");
  hLeft.append(
    el("span", "ar-kicker", "成果与体验验收 · " + (plan.updated_at ? date(plan.updated_at) : "刚刚更新")),
    el("h2", "", proof?.problem_solved || plan.title)
  );
  head.append(hLeft, el("span", badge.cls, badge.text));
  desk.append(head);

  // 1. Plain-Chinese Health Summary Banner (zero internal gate jargon)
  if (plan.current_stage === "TRIPPED") {
    const banner = el("div", "ar-health-banner rose");
    banner.append(
      el("span", "", "⚠️ 上线前安全体检未完全通过，需要你决定是打回重写还是回退"),
      el("span", "ar-pill rose", "拦截风险")
    );
    desk.append(banner);
    if (proof?.trip_reason) {
      desk.append(el("p", "ar-muted", "情况说明：" + proof.trip_reason));
    }
  } else if (gates.length > 0 && gatesPassed === gates.length) {
    const banner = el("div", "ar-health-banner sage");
    banner.append(
      el("span", "", "✅ 已通过全部 " + String(gates.length) + " 项上线防退化与安全检查，未破坏现有功能"),
      el("span", "ar-pill sage", proof?.tamper_checked ? "防偷改验证通过" : "体检全绿")
    );
    desk.append(banner);
  } else {
    const banner = el("div", "ar-health-banner sand");
    banner.append(
      el("span", "", "📝 这是一条刚立项的需求，等待交给 AI 在隔离环境中实现"),
      el("span", "ar-pill sand", "待执行")
    );
    desk.append(banner);
  }

  // Acceptance criteria or experience goal in plain Chinese
  if (active.mission?.acceptance_criteria) {
    desk.append(el("p", "", "当初约定的验收目标：" + active.mission.acceptance_criteria));
  }

  // 2. Before / After Visual Comparison (when screenshots exist)
  const hasBefore = avail.has("before_proof.png");
  const hasAfter = avail.has("after_proof.png");
  const hasSingleVisual = avail.has("visual_proof.png");
  if (hasBefore && hasAfter) {
    const compareWrap = el("div", "ar-stack");
    compareWrap.append(el("strong", "", "界面改前 vs 改后直观对比（点击图片可放大查看）"));
    const grid = el("div", "ar-compare-grid");
    const addCompare = (label: string, pillCls: string, artName: string): void => {
      const fig = document.createElement("figure");
      fig.className = "ar-compare-card";
      const cap = document.createElement("figcaption");
      cap.append(el("span", "", label), el("span", pillCls, artName === "before_proof.png" ? "改造前" : "本次新成果"));
      const imgUrl = "/api/v1/dispatch/" + encodeURIComponent(plan.run_id) + "/artifact/" + artName;
      const a = document.createElement("a");
      a.href = imgUrl;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      const img = document.createElement("img");
      img.src = imgUrl;
      img.alt = label;
      img.loading = "lazy";
      a.append(img);
      fig.append(cap, a);
      grid.append(fig);
    };
    addCompare("改前旧界面", "ar-pill", "before_proof.png");
    addCompare("改后新界面", "ar-pill sage", "after_proof.png");
    compareWrap.append(grid);
    desk.append(compareWrap);
  } else if (hasSingleVisual) {
    const imgUrl = "/api/v1/dispatch/" + encodeURIComponent(plan.run_id) + "/artifact/visual_proof.png";
    const fig = document.createElement("figure");
    fig.className = "ar-compare-card";
    const cap = document.createElement("figcaption");
    cap.append(el("span", "", "改后界面实拍预览"), el("span", "ar-pill sage", "可点击查看大图"));
    const a = document.createElement("a");
    a.href = imgUrl;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    const img = document.createElement("img");
    img.src = imgUrl;
    img.alt = "改后界面实拍预览";
    a.append(img);
    fig.append(cap, a);
    desk.append(fig);
  } else if (active.mission?.agy_command) {
    const cmdWrap = el("div", "ar-stack");
    cmdWrap.append(el("strong", "", "复制下方指令交给你的 AI 助手即可开始执行"));
    cmdWrap.append(el("div", "ar-cmd-box", active.mission.agy_command));
    const cpBtn = el("button", "ar-btn ar-btn-sm", "一键复制执行指令");
    cpBtn.type = "button";
    cpBtn.style.alignSelf = "flex-start";
    cpBtn.addEventListener("click", () => copyText(active.mission?.agy_command || "", "执行指令"));
    cmdWrap.append(cpBtn);
    desk.append(cmdWrap);
  } else {
    desk.append(el("p", "ar-muted", "本次修改主要发生在后台逻辑层（无界面截图），全部上线防退化检查已在上方确认；如需查看具体改了哪几行代码，可展开下方技术细节。"));
  }

  // 3. Minimal Human Feedback Controls (no mandatory asset ID picking!)
  const signoff = el("div", "ar-signoff-bar");
  const rejectPanel = el("div", "ar-blame-panel");
  rejectPanel.hidden = true;
  const blamedSet = new Set<string>();
  const noteInput = document.createElement("input");
  noteInput.type = "text";
  noteInput.className = "ar-input";
  noteInput.placeholder = "用大白话写一句哪里不好用或不符合预期（系统会自动记住并改进）";
  rejectPanel.append(el("strong", "", "告诉系统这次哪里不满意"), noteInput);

  const assetIDs = plan.injected_asset_ids || [];
  if (assetIDs.length) {
    const advFold = document.createElement("details");
    advFold.className = "ar-tech-fold ar-tech-mini";
    const advSum = document.createElement("summary");
    advSum.textContent = "高级选项：指认本次参考错的经验卡（不选也可以，点提交即可）▸";
    advFold.append(advSum);
    const chips = el("div", "ar-row-gap");
    assetIDs.forEach((aid) => {
      const lbl = el("label", "ar-blame-chip");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.addEventListener("change", () => {
        if (cb.checked) blamedSet.add(aid);
        else blamedSet.delete(aid);
      });
      lbl.append(cb, el("span", "", humanCardTitle(aid, active)));
      chips.append(lbl);
    });
    advFold.append(chips);
    rejectPanel.append(advFold);
  }

  const confirmRow = el("div", "ar-row-gap");
  const confirmReject = el("button", "ar-btn ar-btn-sand", "确认打回，让系统记住这次问题");
  confirmReject.type = "button";
  const cancelReject = el("button", "ar-btn ar-btn-ghost", "先不打回");
  cancelReject.type = "button";
  cancelReject.addEventListener("click", () => { rejectPanel.hidden = true; });
  confirmRow.append(confirmReject, cancelReject);
  rejectPanel.append(confirmRow);

  const btnBar = el("div", "ar-row-between");
  const leftBtns = el("div", "ar-row-gap");
  const approveBtn = el("button", "ar-btn ar-btn-primary", "👍 体验满意，采用这一版");
  approveBtn.type = "button";
  const rejectBtn = el("button", "ar-btn ar-btn-sand", "👎 体验不行，提修改意见");
  rejectBtn.type = "button";
  const rollbackBtn = el("button", "ar-btn ar-btn-rose", "↩ 回退上一版");
  rollbackBtn.type = "button";
  leftBtns.append(approveBtn, rejectBtn, rollbackBtn);
  btnBar.append(leftBtns, el("span", "ar-muted", dec ? "你的上次决定：" + (dec.decision === "approve" ? "已采用" : dec.decision === "reject" ? "已打回" : "已回退") : "点完系统会自动记住你的偏好"));

  const postDecision = (decision: "approve" | "reject" | "rollback", blamed: string[], notes: string): void => {
    approveBtn.disabled = true;
    rejectBtn.disabled = true;
    rollbackBtn.disabled = true;
    confirmReject.disabled = true;
    const reqID = "dec-" + plan.run_id + "-" + decision + "-" + String(Date.now());
    void fetchJSON<{ ok: boolean; fast_loop?: FastLoopResult }>("/api/v1/runs/" + encodeURIComponent(plan.run_id) + "/decision", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        request_id: reqID,
        decision,
        reviewer: state.reviewer || "feng",
        blamed_asset_ids: blamed,
        notes,
      }),
    })
      .then((res) => {
        const suppressed = res.fast_loop?.blamed_card_ids?.length || 0;
        const msg = decision === "approve"
          ? "已采用这一版，系统已强化本次表现好的经验"
          : (decision === "reject" ? "已记录你的意见；后台已屏蔽 " + String(suppressed) + " 项误导做法" : "已登记回退上一版");
        showToast(msg);
        return reloadAll();
      })
      .catch((err: unknown) => {
        approveBtn.disabled = false;
        rejectBtn.disabled = false;
        rollbackBtn.disabled = false;
        confirmReject.disabled = false;
        showToast(err instanceof Error ? err.message : "提交失败", true);
      });
  };

  approveBtn.addEventListener("click", () => postDecision("approve", [], ""));
  rejectBtn.addEventListener("click", () => { rejectPanel.hidden = !rejectPanel.hidden; });
  confirmReject.addEventListener("click", () => postDecision("reject", Array.from(blamedSet), noteInput.value.trim()));
  rollbackBtn.addEventListener("click", () => postDecision("rollback", [], "requested rollback from outcome inbox"));

  signoff.append(btnBar, rejectPanel);
  desk.append(signoff);

  // 4. Default-Collapsed Engineering Details (<details>) — hidden under the hood!
  const techFold = document.createElement("details");
  techFold.className = "ar-tech-fold";
  techFold.dataset.testid = "ar-tech-details";
  const techSum = document.createElement("summary");
  techSum.textContent = "查看底层技术细节：代码改动 Diff、门禁明细与运行编号 (" + plan.run_id + ") ▸";
  techFold.append(techSum);

  const techBody = el("div", "ar-tech-body");
  const metaRow = el("div", "ar-row-gap");
  metaRow.append(el("span", "ar-pill ar-mono", "run_id: " + plan.run_id), el("span", "ar-pill ar-mono", plan.tier));
  if (proof?.delivery_branch) metaRow.append(el("span", "ar-pill plum ar-mono", "分支: " + proof.delivery_branch));
  (plan.owned_paths || []).forEach((p) => metaRow.append(el("span", "ar-pill ar-mono", p)));
  techBody.append(metaRow);

  if (gates.length) {
    const gateStrip = el("div", "ar-gate-strip");
    gates.forEach((g) => {
      const chip = el("div", "ar-gate-chip");
      const gTop = el("div", "ar-row-between");
      gTop.append(el("strong", "", g.name), el("span", g.passed ? "ar-pill sage" : "ar-pill rose", g.passed ? "通过" : "失败"));
      chip.append(gTop, el("small", "", g.level + (g.duration_ms ? " · " + String(g.duration_ms) + "ms" : "")));
      gateStrip.append(chip);
    });
    techBody.append(gateStrip);
  }

  if (assetIDs.length) {
    const assetRow = el("div", "ar-row-gap");
    assetRow.append(el("span", "ar-muted", "本次自动参考的手艺卡："));
    assetIDs.forEach((id) => assetRow.append(el("span", "ar-pill", humanCardTitle(id, active))));
    techBody.append(assetRow);
  }

  if (avail.has("changes.patch")) {
    const diffHead = el("div", "ar-row-between");
    diffHead.append(el("strong", "", "源码改动明细 (changes.patch)"));
    const btns = el("div", "ar-row-gap");
    const drawerBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "在抽屉放大 Diff ↗");
    drawerBtn.type = "button";
    drawerBtn.addEventListener("click", () => openDocDrawer("runs/dispatch/" + plan.run_id + "/changes.patch", "代码 Diff · " + plan.run_id, plan.title));
    btns.append(drawerBtn);
    if (avail.has("proof_bundle.json")) {
      const proofBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "查看证据包 JSON");
      proofBtn.type = "button";
      proofBtn.addEventListener("click", () => openDocDrawer("runs/dispatch/" + plan.run_id + "/proof_bundle.json", "证据包 · " + plan.run_id, plan.title));
      btns.append(proofBtn);
    }
    diffHead.append(btns);
    techBody.append(diffHead);

    ensureInlinePatchLoaded(plan.run_id, () => {
      if (state.selectedRunID === plan.run_id && parseRouteHash().route === "inbox") {
        renderInboxPage(container);
      }
    });
    const cached = patchCache.get(plan.run_id);
    if (cached?.content) {
      techBody.append(renderDiffElement(cached.content));
    } else if (cached?.error) {
      techBody.append(el("p", "ar-muted", cached.error));
    } else {
      techBody.append(el("p", "ar-muted", "正在读取改动明细…"));
    }
  }

  techFold.append(techBody);
  desk.append(techFold);

  split.append(queuePanel, desk);
  container.replaceChildren(kpis, split);
}

function renderDispatchPage(container: HTMLElement): void {
  const wrap = el("div", "ar-dispatch-grid");

  const formCard = el("section", "ar-card ar-stack");
  formCard.append(el("h2", "", "+ 提一个新需求或体验问题"), el("p", "ar-muted", "先定视觉风格和想复用的现成模块，再生成执行单交给 AI 去做。"));

  const titleInput = document.createElement("input");
  titleInput.className = "ar-input";
  titleInput.placeholder = "你想做什么新功能，或者觉得哪里不好用？";

  const criteriaArea = document.createElement("textarea");
  criteriaArea.className = "ar-textarea";
  criteriaArea.placeholder = "做到什么程度你才满意？（1–2 句大白话，例如：点保存后立刻生效并给提示）";

  const targetInput = document.createElement("input");
  targetInput.className = "ar-input";
  targetInput.placeholder = "主要涉及页面或文件（不懂可留空，由系统自动判断）";

  const stackSelect = document.createElement("select");
  stackSelect.className = "ar-select";
  [["go", "后端接口与数据"], ["typescript", "前端界面与交互"], ["python", "自动化与评测脚本"]].forEach(([v, lbl]) => {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = lbl;
    stackSelect.append(opt);
  });

  let selectedPreset = state.assets.ui_presets[0]?.id || "";
  const presetBox = el("div", "ar-stack");
  presetBox.style.gap = "6px";
  presetBox.append(el("strong", "", "1. 挑一套界面视觉风格"));
  const presetButtons: HTMLButtonElement[] = [];
  state.assets.ui_presets.forEach((p) => {
    const pid = p.id || "";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ar-preset-chip" + (pid === selectedPreset ? " active" : "");
    const dots = el("span", "ar-swatch-dots");
    (p.preview_swatches || []).filter(isSafeColor).slice(0, 4).forEach((hex) => {
      const d = el("span", "ar-swatch-dot");
      d.style.backgroundColor = hex;
      dots.append(d);
    });
    btn.append(el("span", "", p.title || pid), dots);
    btn.addEventListener("click", () => {
      selectedPreset = pid;
      presetButtons.forEach((b, i) => b.classList.toggle("active", (state.assets.ui_presets[i]?.id || "") === pid));
    });
    presetButtons.push(btn);
    presetBox.append(btn);
  });

  const selectedMods = new Set<string>();
  const modBox = el("div", "ar-stack");
  modBox.style.gap = "6px";
  modBox.append(el("strong", "", "2. 直接复用哪些现成业务模块"));
  const modChips = el("div", "ar-row-gap");
  state.assets.business_modules.forEach((m) => {
    const mid = m.module_id || m.id || "";
    const lbl = el("label", "ar-blame-chip");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.addEventListener("change", () => {
      if (cb.checked) selectedMods.add(mid);
      else selectedMods.delete(mid);
    });
    lbl.append(cb, el("span", "", m.title || m.domain || mid));
    modChips.append(lbl);
  });
  modBox.append(modChips);

  const submitBtn = el("button", "ar-btn ar-btn-primary", "提交需求并生成执行单");
  submitBtn.type = "button";
  submitBtn.addEventListener("click", () => {
    const t = titleInput.value.trim();
    if (!t) {
      showToast("请先写一句话描述你想做什么", true);
      return;
    }
    submitBtn.disabled = true;
    const reqID = "req-" + String(Date.now());
    const targetPaths = targetInput.value.trim() ? [targetInput.value.trim()] : [];
    void fetchJSON<{ record: { run_id: string }; mission?: DispatchMissionMeta }>("/api/v1/dispatch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        request_id: reqID,
        title: t,
        acceptance_criteria: criteriaArea.value.trim(),
        stack: stackSelect.value,
        target_paths: targetPaths,
        source: "human",
        ui_preset: selectedPreset,
        business_modules: Array.from(selectedMods),
      }),
    })
      .then((res) => {
        state.lastMissionCreated = {
          run_id: res.record.run_id,
          title: t,
          agy_command: res.mission?.agy_command || "",
          ar_swe_command: res.mission?.ar_swe_command || "",
        };
        state.selectedRunID = res.record.run_id;
        showToast("已为你建立需求单");
        return reloadAll();
      })
      .catch((err: unknown) => {
        submitBtn.disabled = false;
        showToast(err instanceof Error ? err.message : "提交失败", true);
      });
  });

  formCard.append(titleInput, criteriaArea, targetInput, stackSelect, presetBox, modBox, submitBtn);

  if (state.lastMissionCreated) {
    const box = el("div", "ar-stack");
    box.style.gap = "8px";
    box.append(el("strong", "", "已生成可执行指令：" + state.lastMissionCreated.title));
    box.append(el("div", "ar-cmd-box", state.lastMissionCreated.agy_command));
    const row = el("div", "ar-row-gap");
    const cp1 = el("button", "ar-btn ar-btn-sm", "复制给 Antigravity 执行");
    cp1.type = "button";
    cp1.addEventListener("click", () => copyText(state.lastMissionCreated?.agy_command || "", "执行指令"));
    const cp2 = el("button", "ar-btn ar-btn-sm", "复制命令行隔离执行");
    cp2.type = "button";
    cp2.addEventListener("click", () => copyText(state.lastMissionCreated?.ar_swe_command || "", "隔离命令行"));
    row.append(cp1, cp2);
    box.append(row);
    formCard.append(box);
  }

  const decMap = decisionMapByRun();
  const cols: Array<{ title: string; items: DispatchRecord[] }> = [
    { title: "刚提的需求", items: [] },
    { title: "AI 施工中", items: [] },
    { title: "做完了等你验", items: [] },
    { title: "已采用或打回", items: [] },
  ];
  state.dispatches.forEach((rec) => {
    const dec = decMap.has(rec.plan.run_id);
    const st = rec.plan.current_stage;
    if (st === "INTAKE") cols[0].items.push(rec);
    else if (st === "EXECUTING" || st === "VERIFYING" || st === "PREFLIGHT") cols[1].items.push(rec);
    else if (!dec && st === "DELIVERED") cols[2].items.push(rec);
    else cols[3].items.push(rec);
  });

  const board = el("div", "ar-kanban");
  cols.forEach((c) => {
    const colEl = el("div", "ar-kanban-col");
    const head = el("div", "ar-kanban-head");
    head.append(el("span", "", c.title), el("span", "ar-pill", String(c.items.length)));
    colEl.append(head);
    if (!c.items.length) {
      colEl.append(el("p", "ar-muted", "暂无"));
    } else {
      c.items.forEach((rec) => {
        const card = el("button", "ar-kanban-card");
        card.type = "button";
        const b = plainStageBadge(rec, decMap);
        const topRow = el("div", "ar-row-between");
        topRow.append(el("span", b.cls, b.text), el("span", "ar-muted", rec.plan.updated_at ? date(rec.plan.updated_at) : ""));
        card.append(topRow, el("strong", "", rec.proof?.problem_solved || rec.plan.title));
        card.addEventListener("click", () => {
          state.selectedRunID = rec.plan.run_id;
          location.hash = "#/inbox?run=" + encodeURIComponent(rec.plan.run_id);
        });
        colEl.append(card);
      });
    }
    board.append(colEl);
  });

  wrap.append(formCard, board);
  container.replaceChildren(wrap);
}

function renderEvolutionPage(container: HTMLElement): void {
  const hero = el("section", "ar-card ar-row-between");
  hero.style.marginBottom = "18px";
  const hCopy = el("div");
  hCopy.append(
    el("h2", "", "系统越来越懂你的真实成长账单"),
    el("p", "ar-muted", "你每一次点「满意」或「体验不行」，后台都会自动记住哪些做法好用、哪些做法坑人，并从历史成功经验里提炼更好用的交付流程。")
  );
  const runBtn = el("button", "ar-btn ar-btn-primary", "▶ 立即复盘并进化一次");
  runBtn.type = "button";
  runBtn.addEventListener("click", () => {
    runBtn.disabled = true;
    runBtn.textContent = "正在复盘历史记录…";
    void fetchJSON<{ ok: boolean; cycle: EvolutionCycleResult }>("/api/v1/evolve", { method: "POST" })
      .then((res) => {
        showToast("复盘完成：总结了 " + String(res.cycle.runs_analyzed) + " 次任务，产出了 " + String(res.cycle.evolved_candidates) + " 套优化方案");
        return reloadAll();
      })
      .catch((err: unknown) => {
        runBtn.disabled = false;
        runBtn.textContent = "▶ 立即复盘并进化一次";
        showToast(err instanceof Error ? err.message : "复盘失败", true);
      });
  });
  hero.append(hCopy, runBtn);

  const loops = el("div", "ar-loop-grid");
  // Fast loop card (100% plain human language!)
  const fastCard = el("section", "ar-card ar-stack");
  fastCard.append(el("span", "ar-kicker", "即时记忆 · 避坑学习"), el("h3", "", "系统记住了你否决的做法"));
  const suppressed = state.fastLoop?.blamed_card_ids || [];
  if (suppressed.length) {
    fastCard.append(el("p", "", "以下经验因在你上次验收时产生了误导，已被系统自动标记屏蔽——下次遇到同类需求会自动绕开："));
    const sRow = el("div", "ar-stack");
    sRow.style.gap = "6px";
    suppressed.forEach((id) => {
      const box = el("div", "ar-pill rose");
      box.style.whiteSpace = "normal";
      box.textContent = "已自动绕开：" + humanCardTitle(id);
      sRow.append(box);
    });
    fastCard.append(sRow);
  } else {
    fastCard.append(el("p", "ar-muted", "目前全库共积累 " + String(state.assets.vault_cards?.length || state.fastLoop?.total_cards || 0) + " 条工程避坑与手艺经验；你打回问题后，这里会立刻列出已学会绕开的坑点。"));
  }

  // Slow loop card (plain summary upfront, decimals tucked inside <details>!)
  const slowCard = el("section", "ar-card ar-stack");
  slowCard.append(el("span", "ar-kicker", "定期复盘 · 流程提炼"), el("h3", "", "最近一次自动复盘收获"));
  const latestCycle = state.cycles.length ? state.cycles[state.cycles.length - 1] : null;
  if (latestCycle) {
    slowCard.append(
      el("p", "", "已自动复盘 " + String(latestCycle.runs_analyzed) + " 次真实任务的执行记录，提炼出 " + String(latestCycle.evolved_candidates) + " 个候选工作流改进版本，正等待下一轮真实任务实测胜出。"),
      el("p", "ar-muted", "最近复盘时间：" + date(latestCycle.recorded_at) + (latestCycle.drafts_emitted > 0 ? " · 同时产出 " + String(latestCycle.drafts_emitted) + " 条新规则草稿" : ""))
    );

    const techFold = document.createElement("details");
    techFold.className = "ar-tech-fold";
    techFold.dataset.testid = "ar-evo-tech-details";
    const techSum = document.createElement("summary");
    techSum.textContent = "查看演化引擎底层报告与适应度数据 ▸";
    techFold.append(techSum);

    const techBody = el("div", "ar-tech-body");
    techBody.append(
      el("p", "ar-mono ar-muted", "周期: " + latestCycle.cycle_id + " · 基线先验分 " + latestCycle.base_fitness.toFixed(4) + " → 候选 " + (latestCycle.best_candidate_id || "-") + " (" + latestCycle.best_fitness.toFixed(4) + ")")
    );
    const btnRow = el("div", "ar-row-gap");
    const refBtn = el("button", "ar-btn ar-btn-sm", "查看反思报告 reflection.json");
    refBtn.type = "button";
    refBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.reflection_rel_path, "轨迹反思与 OKS 提炼", latestCycle.cycle_id));
    const evoBtn = el("button", "ar-btn ar-btn-sm", "查看配方演化 evolve_summary.json");
    evoBtn.type = "button";
    evoBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.evolve_summary_rel_path, "配方演化统计", latestCycle.cycle_id));
    btnRow.append(refBtn, evoBtn);
    if (state.fastLoop) {
      const catBtn = el("button", "ar-btn ar-btn-sm", "查看实时目录 catalog_live.json");
      catBtn.type = "button";
      catBtn.addEventListener("click", () => openDocDrawer("runs/catalog_live.json", "实时资产健康目录", "包含点击命中与坑卡标记"));
      btnRow.append(catBtn);
    }
    techBody.append(btnRow);
    techFold.append(techBody);
    slowCard.append(techFold);
  } else {
    slowCard.append(el("p", "ar-muted", "点击右上角「立即复盘并进化一次」，系统会自动分析历史成败并提炼改进方案。"));
  }
  loops.append(fastCard, slowCard);

  // Plain-Chinese timeline
  const tlCard = el("section", "ar-card ar-stack");
  tlCard.append(el("h3", "", "历史交付与经验积累记录 (" + String(state.evolution.length) + ")"));
  if (!state.evolution.length) {
    tlCard.append(el("p", "ar-muted", "暂无历史记录。"));
  } else {
    const ol = el("ol", "ar-timeline");
    [...state.evolution].reverse().forEach((ev) => {
      const li = el("li", "ar-timeline-item");
      const top = el("div", "ar-row-between");
      const left = el("div", "ar-row-gap");
      const ok = ev.status === "delivered" && ev.gates_passed === ev.gates_total;
      left.append(
        el("span", ok ? "ar-pill sage" : "ar-pill rose", ok ? "上线体检全过" : "风险拦截"),
        el("strong", "", ev.title || ev.run_id)
      );
      top.append(left, el("span", "ar-muted", date(ev.recorded_at)));
      li.append(top);
      const assetLine = el("div", "ar-row-gap");
      assetLine.append(el("span", "ar-muted", "本次参考的手艺经验："));
      (ev.injected_asset_ids || []).forEach((id) => assetLine.append(el("span", "ar-pill", humanCardTitle(id))));
      li.append(assetLine);
      ol.append(li);
    });
    tlCard.append(ol);
  }

  container.replaceChildren(hero, loops, tlCard);
}

function renderVaultPage(container: HTMLElement): void {
  const vaultCards = state.assets.vault_cards || [];
  const bar = el("div", "ar-card ar-row-between");
  bar.style.marginBottom = "16px";
  const tabs = el("div", "ar-tabs");
  const tabDefs: Array<[VaultTab, string]> = [
    ["ui", "视觉风格模板 (" + String(state.assets.ui_presets.length) + ")"],
    ["modules", "现成业务模块 (" + String(state.assets.business_modules.length) + ")"],
    ["oks", "避坑手艺卡与审批 (" + String(vaultCards.length) + " 卡 · " + String(state.drafts.total_drafts) + " 待审)"],
  ];
  tabDefs.forEach(([k, lbl]) => {
    const btn = el("button", "ar-tab-btn" + (state.vaultTab === k ? " active" : ""), lbl);
    btn.type = "button";
    btn.addEventListener("click", () => {
      state.vaultTab = k;
      renderVaultPage(container);
    });
    tabs.append(btn);
  });

  const filterInput = document.createElement("input");
  filterInput.type = "search";
  filterInput.className = "ar-input";
  filterInput.style.maxWidth = "260px";
  filterInput.value = state.vaultFilter;
  filterInput.placeholder = "搜索模板、业务模块或避坑经验…";
  filterInput.addEventListener("input", () => {
    state.vaultFilter = filterInput.value.trim().toLowerCase();
    renderVaultPage(container);
  });
  bar.append(tabs, filterInput);

  const q = state.vaultFilter;
  const body = el("div");

  if (state.vaultTab === "ui") {
    const grid = el("div", "ar-vault-grid");
    state.assets.ui_presets
      .filter((p) => !q || JSON.stringify(p).toLowerCase().includes(q))
      .forEach((p) => {
        const card = el("article", "ar-card ar-stack");
        card.append(el("span", "ar-kicker", p.archetype || "UI 风格"), el("h3", "", p.title || p.id || ""));
        const dots = el("div", "ar-swatch-dots");
        (p.preview_swatches || []).filter(isSafeColor).forEach((hex) => {
          const d = el("span", "ar-swatch-dot");
          d.style.backgroundColor = hex;
          d.title = hex;
          dots.append(d);
        });
        card.append(dots);
        if (p.best_for) {
          const bf = Array.isArray(p.best_for) ? p.best_for.join(" · ") : p.best_for;
          card.append(el("p", "ar-muted", bf));
        }
        const links = el("div", "ar-row-gap");
        (p.design_systems || []).forEach((ds) => {
          const u = safeUrl(ds.url);
          if (!u) return;
          const a = el("a", "ar-btn ar-btn-ghost ar-btn-sm", ds.name || "参考设计系统");
          a.href = u;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          links.append(a);
        });
        card.append(links);
        grid.append(card);
      });
    body.replaceChildren(grid);
  } else if (state.vaultTab === "modules") {
    const grid = el("div", "ar-vault-grid");
    state.assets.business_modules
      .filter((m) => !q || JSON.stringify(m).toLowerCase().includes(q))
      .forEach((m) => {
        const mid = m.module_id || m.id || "module";
        const card = el("article", "ar-card ar-stack");
        const top = el("div", "ar-row-between");
        top.append(el("strong", "ar-mono", mid), el("span", m.sqlite_ok === false ? "ar-pill rose" : "ar-pill sage", "建表与规范已验"));
        card.append(top, el("h3", "", m.title || m.domain || mid));
        if (m.description) card.append(el("p", "ar-muted", m.description));
        if (m.owned_tables?.length) {
          const tbl = el("div", "ar-row-gap");
          m.owned_tables.forEach((t) => tbl.append(el("span", "ar-pill ar-mono", t)));
          card.append(tbl);
        }
        const btns = el("div", "ar-row-gap");
        if (m.path) {
          const clean = m.path.replace(/\/+$/, "");
          const sqlBtn = el("button", "ar-btn ar-btn-sm", "查看建表 SQL");
          sqlBtn.type = "button";
          sqlBtn.addEventListener("click", () => openDocDrawer(clean + "/schema.sql", mid + " · 建表 SQL", m.domain || ""));
          const bpBtn = el("button", "ar-btn ar-btn-sm", "查看模块蓝图");
          bpBtn.type = "button";
          bpBtn.addEventListener("click", () => openDocDrawer(clean + "/blueprint.md", mid + " · 设计蓝图", m.domain || ""));
          btns.append(sqlBtn, bpBtn);
        }
        card.append(btns);
        grid.append(card);
      });
    body.replaceChildren(grid);
  } else {
    const stack = el("div", "ar-stack");
    if (vaultCards.length) {
      const craftSec = el("section", "ar-card ar-stack");
      craftSec.append(
        el("h3", "", "软件工程手艺与避坑资产卡 (" + String(vaultCards.length) + " 张)"),
        el("p", "ar-muted", "覆盖 UI 体验、后端架构、全栈闭环、评测回归与高频反模式；AI 施工时按需精确注入，点击任意卡片即可阅读完整正反例。")
      );
      const grid = el("div", "ar-vault-grid");
      vaultCards
        .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
        .forEach((c) => {
          const card = el("article", "ar-timeline-item");
          const top = el("div", "ar-row-between");
          const typePill = c.asset_type === "anti-pattern" ? "ar-pill rose" : (c.asset_type === "ui-craft" ? "ar-pill plum" : "ar-pill sage");
          top.append(el("span", typePill, c.asset_type), el("span", "ar-muted", c.vertical));
          card.append(top, el("strong", "", c.title));
          const readBtn = el("button", "ar-btn ar-btn-sm ar-btn-ghost", "阅读正反例详情");
          readBtn.type = "button";
          readBtn.style.alignSelf = "flex-start";
          readBtn.addEventListener("click", () => {
            if (c.path) openDocDrawer(c.path, c.title, c.vertical + " · " + c.asset_type);
          });
          card.append(readBtn);
          grid.append(card);
        });
      craftSec.append(grid);
      stack.append(craftSec);
    }

    const cols = el("div", "ar-loop-grid");
    const dCard = el("section", "ar-card ar-stack");
    dCard.append(el("h3", "", "待确认纳入的经验草稿 (" + String(state.drafts.total_drafts) + ")"));
    state.drafts.drafts
      .filter((d) => !q || d.candidate_id.toLowerCase().includes(q))
      .forEach((d) => {
        const row = el("div", "ar-timeline-item");
        const top = el("div", "ar-row-between");
        top.append(el("strong", "", humanCardTitle(d.candidate_id)), el("span", d.promotable ? "ar-pill sage" : "ar-pill sand", d.promotable ? "已达标可启用" : "待积累更多证据"));
        row.append(top, el("small", "ar-muted", "实测证据 " + String(d.evidence_count) + " 条" + (d.blockers?.length ? " · " + d.blockers.join("; ") : "")));
        const pBtn = el("button", "ar-btn ar-btn-sm ar-btn-primary", "确认启用这条经验");
        pBtn.type = "button";
        pBtn.disabled = !d.promotable;
        pBtn.addEventListener("click", () => {
          pBtn.disabled = true;
          void fetchJSON<{ wiki_path: string }>("/api/v1/oks/promote", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ candidate_id: d.candidate_id, signoff: state.reviewer || "feng" }),
          })
            .then((out) => {
              showToast("已正式启用经验：" + out.wiki_path);
              return reloadAll();
            })
            .catch((err: unknown) => {
              pBtn.disabled = false;
              showToast(err instanceof Error ? err.message : "启用失败", true);
            });
        });
        row.append(pBtn);
        dCard.append(row);
      });

    const wCard = el("section", "ar-card ar-stack");
    wCard.append(el("h3", "", "已启用的长期原则 (" + String(state.wiki.total_cards) + ")"));
    state.wiki.cards
      .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
      .forEach((c) => {
        const row = el("div", "ar-timeline-item");
        row.append(el("strong", "", c.proposed_anti_pattern), el("small", "ar-muted", c.failure_pattern));
        const depBtn = el("button", "ar-btn ar-btn-sm", "停用并归档");
        depBtn.type = "button";
        depBtn.addEventListener("click", () => {
          depBtn.disabled = true;
          void fetchJSON<{ deprecated_path: string }>("/api/v1/oks/deprecate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ candidate_id: c.candidate_id, reason: "retired in outcome workbench", signoff: state.reviewer || "feng" }),
          })
            .then(() => {
              showToast("已停用并归档 " + c.candidate_id);
              return reloadAll();
            })
            .catch((err: unknown) => {
              depBtn.disabled = false;
              showToast(err instanceof Error ? err.message : "归档失败", true);
            });
        });
        row.append(depBtn);
        wCard.append(row);
      });

    cols.append(dCard, wCard);
    stack.append(cols);
    body.replaceChildren(stack);
  }

  container.replaceChildren(bar, body);
}

function renderActiveRoute(): void {
  const { route, params } = parseRouteHash();
  const qRun = params.get("run");
  if (qRun) state.selectedRunID = qRun;
  const qTab = params.get("tab");
  if (qTab === "ui" || qTab === "modules" || qTab === "oks") state.vaultTab = qTab;

  document.querySelectorAll<HTMLAnchorElement>("[data-route]").forEach((a) => {
    const active = a.dataset.route === route;
    a.classList.toggle("active", active);
    if (active) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });

  const meta: Record<WorkbenchRoute, { title: string; sub: string }> = {
    inbox: { title: "成果与体验验收", sub: "只看做完了什么、前后截图对比与体验好坏 · 底层代码与门禁默认折叠" },
    dispatch: { title: "提需求与定风格", sub: "选界面风格与现成业务模块，生成可执行任务单" },
    evolution: { title: "系统成长账单", sub: "人话追踪系统记住了什么偏好、绕开了哪些坑、新总结了什么改进" },
    vault: { title: "资产与积木库", sub: "视觉风格模板、现成业务模块（带建表 SQL）与工程避坑经验" },
  };
  $("ar-page-title").textContent = meta[route].title;
  $("ar-page-subtitle").textContent = meta[route].sub;
  document.title = meta[route].title + " · Auto Research";

  updateChromeCapsules();
  const content = $("page-content");
  if (route === "dispatch") renderDispatchPage(content);
  else if (route === "evolution") renderEvolutionPage(content);
  else if (route === "vault") renderVaultPage(content);
  else renderInboxPage(content);
}

async function reloadAll(): Promise<void> {
  try {
    const [
      dispatchRes,
      decisionsRes,
      evolutionRes,
      cyclesRes,
      budgetRes,
      assetsRes,
      probesRes,
      draftsRes,
      wikiRes,
    ] = await Promise.all([
      fetchJSON<{ dispatches: DispatchRecord[] }>("/api/v1/dispatch"),
      fetchSafe<{ decisions: DecisionRecord[] }>("/api/v1/decisions", { decisions: [] }),
      fetchSafe<{ entries: EvolutionEntry[] }>("/api/v1/evolution", { entries: [] }),
      fetchSafe<{ cycles: EvolutionCycleResult[]; fast_loop: FastLoopResult | null }>("/api/v1/evolution/cycles", { cycles: [], fast_loop: null }),
      fetchSafe<BudgetInfo | null>("/api/v1/budget", null),
      fetchSafe<AssetsCatalogResponse>("/api/v1/assets", { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_cards: [] }),
      fetchSafe<ProbesResponse>("/api/v1/probes", { ready_count: 0, total_count: 0, probes: [] }),
      fetchSafe<{ total_drafts: number; promotable_count: number; drafts: DraftAuditItem[] }>("/api/v1/oks/drafts", { total_drafts: 0, promotable_count: 0, drafts: [] }),
      fetchSafe<{ oks_snapshot_ref: string; total_cards: number; cards: OKSCandidate[] }>("/api/v1/oks/wiki", { oks_snapshot_ref: "", total_cards: 0, cards: [] }),
    ]);

    state.dispatches = dispatchRes.dispatches || [];
    state.decisions = decisionsRes.decisions || [];
    state.evolution = evolutionRes.entries || [];
    state.cycles = cyclesRes.cycles || [];
    state.fastLoop = cyclesRes.fast_loop || null;
    state.budget = budgetRes;
    state.assets = assetsRes;
    state.probes = probesRes;
    state.drafts = draftsRes;
    state.wiki = wikiRes;

    $("ar-page-state").hidden = true;
    $("page-content").hidden = false;
    renderActiveRoute();
  } catch (err: unknown) {
    $("ar-page-state").hidden = false;
    $("page-content").hidden = true;
    $("ar-state-title").textContent = "未能连接工作台后端";
    $("ar-state-message").textContent = err instanceof Error ? err.message : "请确认服务正在运行";
    $("ar-retry-btn").hidden = false;
  }
}

export function mountAttentionWorkbench(): void {
  if (!location.hash) {
    history.replaceState(null, "", "#/inbox");
  }
  $("ar-toggle-sidebar").addEventListener("click", () => {
    $("ar-shell").classList.toggle("is-collapsed");
  });
  $("ar-probes-capsule").addEventListener("click", openProbesDrawer);
  $("ar-refresh-btn").addEventListener("click", () => {
    patchCache.clear();
    void reloadAll().then(() => showToast("已同步最新工作台状态"));
  });
  $("ar-retry-btn").addEventListener("click", () => { void reloadAll(); });
  $("ar-doc-close").addEventListener("click", closeDrawer);
  $("ar-doc-backdrop").addEventListener("click", closeDrawer);
  $("ar-doc-copy").addEventListener("click", () => copyText(drawerPathCurrent, "路径"));

  const revInput = $<HTMLInputElement>("ar-reviewer-input");
  revInput.addEventListener("input", () => { state.reviewer = revInput.value.trim() || "feng"; });

  const searchInput = $<HTMLInputElement>("ar-global-search");
  const searchResults = $("ar-search-results");
  searchInput.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    const val = searchInput.value.trim();
    if (!val) {
      searchResults.hidden = true;
      return;
    }
    searchTimer = window.setTimeout(() => {
      const seq = ++searchSeq;
      void fetchSafe<{ hits: SearchHit[] }>("/api/v1/search?q=" + encodeURIComponent(val), { hits: [] }).then((res) => {
        if (seq !== searchSeq) return;
        if (!res.hits.length) {
          searchResults.replaceChildren(el("div", "ar-muted", "未找到匹配项"));
          searchResults.hidden = false;
          return;
        }
        const nodes = res.hits.map((h) => {
          const btn = el("button", "ar-search-hit");
          btn.type = "button";
          btn.append(el("strong", "", h.title), el("small", "", h.kind + " · " + (h.subtitle || h.id)));
          btn.addEventListener("click", () => {
            searchResults.hidden = true;
            location.hash = h.route;
            if (h.doc_path) openDocDrawer(h.doc_path, h.title, h.id);
          });
          return btn;
        });
        searchResults.replaceChildren(...nodes);
        searchResults.hidden = false;
      });
    }, 180);
  });

  document.addEventListener("click", (ev) => {
    if (ev.target instanceof Node && !document.querySelector(".ar-search-wrap")?.contains(ev.target)) {
      searchResults.hidden = true;
    }
  });
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if ($("ar-doc-drawer").classList.contains("open")) closeDrawer();
      searchResults.hidden = true;
    }
    const tag = (ev.target as HTMLElement)?.tagName || "";
    if (ev.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(tag)) {
      ev.preventDefault();
      searchInput.focus();
    }
  });
  window.addEventListener("hashchange", renderActiveRoute);
  void reloadAll();
}
