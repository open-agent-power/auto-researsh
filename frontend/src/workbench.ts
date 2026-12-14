import { $, date, el, safeUrl } from "./dom";
import { svgIcon, type IconName } from "./icons";
import { renderMarkdownDocument } from "./markdown";
import {
  FEEDBACK_TAGS,
  extractBenchmarksData,
  extractHumanSummary,
  extractPresetPalette,
  extractVisualHealth,
  formatFeedbackNotes,
  isSafeColor,
  normalizeTheme,
  type StudioTheme,
} from "./workbench-helpers";

type WorkbenchRoute = "inbox" | "dispatch" | "evolution" | "vault";
type VaultTab = "ui" | "modules" | "oks";
type CompareMode = "slider" | "side";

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
  visual_health?: unknown;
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
  visual_health?: unknown;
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
  human_summary?: unknown;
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
  focus?: string;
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
  repo_root?: string;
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
  theme: StudioTheme;
  dispatches: DispatchRecord[];
  decisions: DecisionRecord[];
  evolution: EvolutionEntry[];
  cycles: EvolutionCycleResult[];
  fastLoop: FastLoopResult | null;
  benchmarks: unknown;
  budget: BudgetInfo | null;
  assets: AssetsCatalogResponse;
  probes: ProbesResponse;
  drafts: { total_drafts: number; promotable_count: number; drafts: DraftAuditItem[] };
  wiki: { oks_snapshot_ref: string; total_cards: number; cards: OKSCandidate[] };
  selectedRunID: string;
  compareMode: CompareMode;
  splitPercent: number;
  feedbackOpen: boolean;
  feedbackTags: Set<string>;
  vaultTab: VaultTab;
  vaultCategory: string;
  vaultFilter: string;
  lastMissionCreated: { run_id: string; title: string; agy_command: string; ar_swe_command: string } | null;
  reviewer: string;
}

const THEME_STORAGE_KEY = "ar-studio-theme";

function loadSavedTheme(): StudioTheme {
  try {
    return normalizeTheme(window.localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return "light";
  }
}

const state: WorkbenchState = {
  theme: loadSavedTheme(),
  dispatches: [],
  decisions: [],
  evolution: [],
  cycles: [],
  fastLoop: null,
  benchmarks: null,
  budget: null,
  assets: { ready: false, ui_presets: [], business_modules: [], enforcers: [], vault_cards: [] },
  probes: { ready_count: 0, total_count: 0, probes: [] },
  drafts: { total_drafts: 0, promotable_count: 0, drafts: [] },
  wiki: { oks_snapshot_ref: "", total_cards: 0, cards: [] },
  selectedRunID: "",
  compareMode: "slider",
  splitPercent: 50,
  feedbackOpen: false,
  feedbackTags: new Set<string>(),
  vaultTab: "ui",
  vaultCategory: "all",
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

function applyTheme(theme: StudioTheme, persist = true): void {
  state.theme = theme;
  document.documentElement.dataset.theme = theme;
  if (persist) {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage failures in restricted frames.
    }
  }
  const iconSlot = document.getElementById("ar-theme-icon");
  const labelEl = document.getElementById("ar-theme-label");
  const tagEl = document.getElementById("ar-theme-mode-tag");
  if (iconSlot) iconSlot.replaceChildren(svgIcon(theme === "dark" ? "moon" : "sun", 15));
  if (labelEl) labelEl.textContent = theme === "dark" ? "Obsidian Pro" : "Warm Ivory";
  if (tagEl) tagEl.textContent = theme === "dark" ? "暗色" : "浅色";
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

function makeIconBtn(icon: IconName, cls: string, label: string, size = 15): HTMLButtonElement {
  const btn = el("button", cls);
  btn.type = "button";
  btn.append(svgIcon(icon, size), el("span", "", label));
  return btn;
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
      const ext = (doc.ext || "").toLowerCase();
      $("ar-doc-size").textContent = (doc.size_bytes / 1024).toFixed(1) + " KB" + (doc.truncated ? " (截断)" : "");
      if (ext === ".patch" || ext === ".diff") {
        $("ar-doc-body").replaceChildren(renderDiffElement(doc.content));
        return;
      }
      if (ext === ".md") {
        $("ar-doc-body").replaceChildren(renderMarkdownDocument(doc.content));
        return;
      }
      let display = doc.content;
      if (ext === ".json") {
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
  subEl.textContent = "自动检测 Go / Python / Node / Git 及宿主机 Agent CLI 状态";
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

function openLightbox(title: string, items: Array<{ label: string; src: string }>): void {
  const box = $("ar-lightbox");
  $("ar-lightbox-title").textContent = title;
  const controls = $("ar-lightbox-controls");
  const stage = $("ar-lightbox-stage");
  controls.replaceChildren();

  const renderImgs = (subset: Array<{ label: string; src: string }>): void => {
    const imgs = subset.map((it) => {
      const fig = document.createElement("figure");
      fig.className = "ar-compare-frame";
      const cap = el("figcaption", "ar-compare-cap", it.label);
      const img = document.createElement("img");
      img.src = it.src;
      img.alt = it.label;
      fig.append(cap, img);
      return fig;
    });
    stage.replaceChildren(...imgs);
  };

  if (items.length > 1) {
    const btns: HTMLButtonElement[] = [];
    const setActiveBtn = (activeBtn: HTMLButtonElement): void => {
      btns.forEach((btn) => btn.classList.toggle("is-active", btn === activeBtn));
    };
    const allBtn = el("button", "ar-btn ar-btn-sm is-active", "并排对照");
    allBtn.type = "button";
    allBtn.addEventListener("click", () => {
      setActiveBtn(allBtn);
      renderImgs(items);
    });
    btns.push(allBtn);
    controls.append(allBtn);
    items.forEach((it) => {
      const b = el("button", "ar-btn ar-btn-ghost ar-btn-sm", it.label);
      b.type = "button";
      b.addEventListener("click", () => {
        setActiveBtn(b);
        renderImgs([it]);
      });
      btns.push(b);
      controls.append(b);
    });
  }

  renderImgs(items);
  box.hidden = false;
  box.setAttribute("aria-hidden", "false");
  $("ar-lightbox-close").focus({ preventScroll: true });
}

function closeLightbox(): void {
  const box = $("ar-lightbox");
  if (box.hidden) return;
  box.hidden = true;
  box.setAttribute("aria-hidden", "true");
  $("ar-lightbox-stage").replaceChildren();
}

function openCmdK(): void {
  $("ar-cmdk-backdrop").classList.add("open");
  const modal = $("ar-cmdk-modal");
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  const input = $<HTMLInputElement>("ar-global-search");
  input.focus();
  input.select();
  if (!input.value.trim()) {
    renderQuickNavHits();
  }
}

function closeCmdK(): void {
  $("ar-cmdk-backdrop").classList.remove("open");
  const modal = $("ar-cmdk-modal");
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
}

function renderQuickNavHits(): void {
  const results = $("ar-search-results");
  const shortcuts: Array<{ title: string; sub: string; route: string }> = [
    { title: "成果与体验验收", sub: "进入 Before/After 拉杆验收台", route: "#/inbox" },
    { title: "提需求与定风格", sub: "选择视觉原型、业务积木并生成任务单", route: "#/dispatch" },
    { title: "系统成长与实证", sub: "查看自进化周期与 Exp-1/Exp-3 统计实证", route: "#/evolution" },
    { title: "资产与积木库", sub: "浏览 UI 预设、业务表结构与 OKS 卡片", route: "#/vault" },
  ];
  const nodes = shortcuts.map((s) => {
    const btn = el("button", "ar-search-hit");
    btn.type = "button";
    const left = el("div");
    left.append(el("strong", "", s.title), el("small", "", s.sub));
    btn.append(left, svgIcon("arrow-right", 14));
    btn.addEventListener("click", () => {
      closeCmdK();
      location.hash = s.route;
    });
    return btn;
  });
  results.replaceChildren(...nodes);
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
  if (dec?.decision === "reject") return { cls: "ar-pill sand", text: "已提意见" };
  if (dec?.decision === "rollback") return { cls: "ar-pill rose", text: "已回退" };
  if (rec.plan.current_stage === "TRIPPED") return { cls: "ar-pill rose", text: "需要定夺" };
  if (rec.plan.current_stage === "DELIVERED") return { cls: "ar-pill sand", text: "待验收" };
  if (rec.plan.current_stage === "INTAKE") return { cls: "ar-pill slate", text: "待执行" };
  return { cls: "ar-pill", text: "施工中" };
}

function updateStudioChrome(): void {
  const ready = state.probes.ready_count;
  const total = state.probes.total_count;
  const agy = state.probes.probes.find((p) => p.id === "agy");
  const dotCls = ready > 0 ? (agy?.available ? "ar-dot sage" : "ar-dot sand") : "ar-dot rose";

  $("ar-probes-dot").className = dotCls;
  $("ar-probes-label").textContent = total
    ? "环境 " + String(ready) + "/" + String(total) + (agy?.available ? " · agy" : "")
    : "环境待检";

  const budEl = $("ar-budget-capsule");
  if (!state.budget) {
    budEl.replaceChildren(el("span", "ar-dot sage"), el("span", "", "费用统计就绪"));
  } else {
    const b = state.budget;
    const cost = typeof b.settled_usd === "number" ? "$" + b.settled_usd.toFixed(2) : "本地零 API 费";
    budEl.replaceChildren(
      el("span", b.status === "tripped" ? "ar-dot rose" : "ar-dot sage"),
      el("span", "", "今日 " + String(b.runs_today) + " 次 · " + cost)
    );
  }

  const decMap = decisionMapByRun();
  const pendingCount = state.dispatches.filter(
    (d) => !decMap.has(d.plan.run_id) && (d.plan.current_stage === "DELIVERED" || d.plan.current_stage === "TRIPPED")
  ).length;
  const approvedCount = state.dispatches.filter((d) => decMap.get(d.plan.run_id)?.decision === "approve").length;
  const learnedCount = (state.fastLoop?.blamed_card_ids?.length || 0) + state.cycles.length + state.wiki.total_cards;

  const badge = $("ar-inbox-count");
  badge.textContent = String(pendingCount);
  badge.hidden = pendingCount === 0;

  $("ar-rib-pending").textContent = String(pendingCount) + " 项";
  $("ar-rib-approved").textContent = String(approvedCount) + " / " + String(state.dispatches.length);
  $("ar-rib-learned").textContent = String(learnedCount) + " 条";
  $("ar-rib-env").textContent = total
    ? "门禁正常 · 工具链 " + String(ready) + "/" + String(total) + (agy?.available ? " (agy 就绪)" : "")
    : "等待环境探针";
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

function buildSplitSliderCurtain(runID: string, beforeName: string, afterName: string, title: string): HTMLElement {
  const beforeUrl = "/api/v1/dispatch/" + encodeURIComponent(runID) + "/artifact/" + beforeName;
  const afterUrl = "/api/v1/dispatch/" + encodeURIComponent(runID) + "/artifact/" + afterName;

  const stage = el("div", "ar-visual-stage");
  const toolbar = el("div", "ar-stage-toolbar");

  const seg = el("div", "ar-segmented");
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", "对比模式切换");

  const sliderBtn = makeIconBtn("sliders", "ar-seg-btn" + (state.compareMode === "slider" ? " active" : ""), "拉杆对比", 14);
  const sideBtn = makeIconBtn("columns", "ar-seg-btn" + (state.compareMode === "side" ? " active" : ""), "并排对照", 14);
  seg.append(sliderBtn, sideBtn);

  const rightTools = el("div", "ar-row-gap");
  const zoomBtn = makeIconBtn("maximize", "ar-btn ar-btn-ghost ar-btn-sm", "灯箱放大", 14);
  zoomBtn.addEventListener("click", () => {
    openLightbox(title + " · Before / After 对比", [
      { label: "改前 Before", src: beforeUrl },
      { label: "改后 After", src: afterUrl },
    ]);
  });
  rightTools.append(zoomBtn);
  toolbar.append(seg, rightTools);

  const viewport = el("div");

  const renderMode = (): void => {
    sliderBtn.classList.toggle("active", state.compareMode === "slider");
    sideBtn.classList.toggle("active", state.compareMode === "side");

    if (state.compareMode === "side") {
      const grid = el("div", "ar-compare-grid");
      const addSide = (label: string, pillCls: string, url: string): void => {
        const fig = document.createElement("figure");
        fig.className = "ar-compare-frame";
        const cap = document.createElement("figcaption");
        cap.className = "ar-compare-cap";
        cap.append(el("span", "", label), el("span", pillCls, url === beforeUrl ? "Before" : "After"));
        const btn = el("button", "ar-zoom-trigger");
        btn.type = "button";
        btn.setAttribute("aria-label", "放大查看" + label);
        const img = document.createElement("img");
        img.src = url;
        img.alt = label;
        img.loading = "lazy";
        btn.append(img);
        btn.addEventListener("click", () => {
          openLightbox(title + " · " + label, [
            { label: "改前 Before", src: beforeUrl },
            { label: "改后 After", src: afterUrl },
          ]);
        });
        fig.append(cap, btn);
        grid.append(fig);
      };
      addSide("改前旧界面", "ar-pill", beforeUrl);
      addSide("改后新成果", "ar-pill sage", afterUrl);
      viewport.replaceChildren(grid);
      return;
    }

    const curtain = el("div", "ar-split-curtain");
    curtain.style.setProperty("--ar-split-pos", String(state.splitPercent) + "%");
    curtain.dataset.testid = "ar-split-curtain";

    const afterImg = document.createElement("img");
    afterImg.className = "ar-split-base";
    afterImg.src = afterUrl;
    afterImg.alt = "改后新成果";

    const overlay = el("div", "ar-split-overlay");
    const beforeImg = document.createElement("img");
    beforeImg.src = beforeUrl;
    beforeImg.alt = "改前旧界面";
    overlay.append(beforeImg);

    const tagLeft = el("span", "ar-split-tag left", "改前 Before");
    const tagRight = el("span", "ar-split-tag right", "改后 After");
    const divider = el("div", "ar-split-divider");

    const handle = el("button", "ar-split-handle");
    handle.type = "button";
    handle.setAttribute("role", "slider");
    handle.setAttribute("aria-label", "改造前后对比拉杆");
    handle.setAttribute("aria-valuemin", "0");
    handle.setAttribute("aria-valuemax", "100");
    handle.setAttribute("aria-valuenow", String(Math.round(state.splitPercent)));
    handle.append(svgIcon("sliders", 14));

    const setSplit = (pct: number): void => {
      const clamped = Math.max(4, Math.min(96, pct));
      state.splitPercent = clamped;
      curtain.style.setProperty("--ar-split-pos", String(clamped) + "%");
      handle.setAttribute("aria-valuenow", String(Math.round(clamped)));
    };

    const updateFromClientX = (clientX: number): void => {
      const rect = curtain.getBoundingClientRect();
      if (rect.width <= 0) return;
      const ratio = ((clientX - rect.left) / rect.width) * 100;
      setSplit(ratio);
    };

    let dragging = false;
    curtain.addEventListener("pointerdown", (ev) => {
      dragging = true;
      curtain.setPointerCapture(ev.pointerId);
      updateFromClientX(ev.clientX);
    });
    curtain.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      updateFromClientX(ev.clientX);
    });
    curtain.addEventListener("pointerup", (ev) => {
      if (dragging) {
        dragging = false;
        try { curtain.releasePointerCapture(ev.pointerId); } catch { /* ignore */ }
      }
    });
    handle.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        setSplit(state.splitPercent - 5);
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault();
        setSplit(state.splitPercent + 5);
      }
    });

    curtain.append(afterImg, overlay, tagLeft, tagRight, divider, handle);
    viewport.replaceChildren(curtain);
  };

  sliderBtn.addEventListener("click", () => {
    state.compareMode = "slider";
    renderMode();
  });
  sideBtn.addEventListener("click", () => {
    state.compareMode = "side";
    renderMode();
  });

  renderMode();
  stage.append(toolbar, viewport);
  return stage;
}

function getSortedInboxDispatches(): DispatchRecord[] {
  const decMap = decisionMapByRun();
  return [...state.dispatches].sort((a, b) => queuePriority(a, decMap) - queuePriority(b, decMap));
}

function renderInboxPage(container: HTMLElement): void {
  const decMap = decisionMapByRun();
  const sorted = getSortedInboxDispatches();

  if (!sorted.length) {
    const empty = el("section", "ar-surface-panel ar-stack");
    empty.append(
      el("h2", "", "暂无待验收的交付成果"),
      el("p", "ar-muted", "前往「提需求与定风格」选择视觉风格和现成业务积木，生成需求单后，完成的结果会自动汇集到这里。")
    );
    const goBtn = makeIconBtn("arrow-right", "ar-btn ar-btn-primary", "去提一个新需求", 15);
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

  const split = el("div", "ar-inbox-layout");
  const queuePanel = el("div", "ar-queue-panel");
  const qHead = el("div", "ar-queue-head");
  qHead.append(el("span", "", "验收队列 (" + String(sorted.length) + ")"), el("span", "ar-queue-kbd-hint", "J / K 切换"));
  queuePanel.append(qHead);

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
      state.feedbackOpen = false;
      state.feedbackTags.clear();
      renderInboxPage(container);
    });
    queuePanel.append(item);
  });

  const desk = el("section", "ar-focus-desk");
  const mainBlock = el("div", "ar-focus-main");
  const plan = active.plan;
  const proof = active.proof;
  const avail = new Set(active.available_artifacts || []);
  const dec = decMap.get(plan.run_id);
  const badge = plainStageBadge(active, decMap);
  const gates = plan.gates || proof?.gates || [];
  const gatesPassed = gates.filter((g) => g.passed).length;
  const visualHealth = extractVisualHealth(active);

  const head = el("div", "ar-focus-header");
  const hLeft = el("div");
  hLeft.append(
    el("span", "ar-kicker", "成果与体验验收 · " + (plan.updated_at ? date(plan.updated_at) : "刚刚更新")),
    el("h2", "", proof?.problem_solved || plan.title)
  );
  head.append(hLeft, el("span", badge.cls, badge.text));
  mainBlock.append(head);

  // Plain-Chinese Health Summary Strip (with 16px SVG icon, zero emojis)
  if (plan.current_stage === "TRIPPED") {
    const strip = el("div", "ar-health-strip rose");
    const copy = el("span", "ar-health-strip-copy");
    copy.append(svgIcon("alert-triangle", 16), el("span", "", "上线前安全体检未完全通过，需要决定打回重写或回退"));
    strip.append(copy, el("span", "ar-pill rose", "风险拦截"));
    mainBlock.append(strip);
    if (proof?.trip_reason) {
      mainBlock.append(el("p", "ar-muted", "情况说明：" + proof.trip_reason));
    }
  } else if (gates.length > 0 && gatesPassed === gates.length) {
    const strip = el("div", "ar-health-strip sage");
    const copy = el("span", "ar-health-strip-copy");
    copy.append(svgIcon("shield-check", 16), el("span", "", "已通过全部 " + String(gates.length) + " 项上线防退化与安全检查"));
    strip.append(copy, el("span", "ar-pill sage", proof?.tamper_checked ? "防偷改已验" : "体检全绿"));
    mainBlock.append(strip);
  } else {
    const strip = el("div", "ar-health-strip sand");
    const copy = el("span", "ar-health-strip-copy");
    copy.append(svgIcon("file-text", 16), el("span", "", "待交给隔离工作区执行实现"));
    strip.append(copy, el("span", "ar-pill sand", "待执行"));
    mainBlock.append(strip);
  }

  if (active.mission?.acceptance_criteria) {
    mainBlock.append(el("p", "ar-muted", "验收目标：" + active.mission.acceptance_criteria));
  }

  // Visual Proof Stage: Split-Slider Curtain + Side-by-Side + Lightbox
  const hasBefore = avail.has("before_proof.png");
  const hasAfter = avail.has("after_proof.png");
  const hasSingleVisual = avail.has("visual_proof.png");

  if (hasBefore && hasAfter) {
    mainBlock.append(buildSplitSliderCurtain(plan.run_id, "before_proof.png", "after_proof.png", proof?.problem_solved || plan.title));
  } else if (hasSingleVisual || hasAfter || hasBefore) {
    const artName = hasSingleVisual ? "visual_proof.png" : (hasAfter ? "after_proof.png" : "before_proof.png");
    const imgUrl = "/api/v1/dispatch/" + encodeURIComponent(plan.run_id) + "/artifact/" + artName;
    const label = artName === "before_proof.png" ? "改前界面截图" : "改后界面实拍预览";
    const stage = el("div", "ar-visual-stage");
    const bar = el("div", "ar-stage-toolbar");
    bar.append(el("span", "ar-pill sage", label));
    const zoomBtn = makeIconBtn("maximize", "ar-btn ar-btn-ghost ar-btn-sm", "灯箱放大", 14);
    zoomBtn.addEventListener("click", () => openLightbox(plan.title, [{ label, src: imgUrl }]));
    bar.append(zoomBtn);

    const trigger = el("button", "ar-zoom-trigger");
    trigger.type = "button";
    trigger.setAttribute("aria-label", "点击放大查看" + label);
    const img = document.createElement("img");
    img.src = imgUrl;
    img.alt = label;
    trigger.append(img);
    trigger.addEventListener("click", () => openLightbox(plan.title, [{ label, src: imgUrl }]));
    stage.append(bar, trigger);
    mainBlock.append(stage);
  } else if (visualHealth && visualHealth.status !== "skipped_non_ui") {
    const vhRow = el("div", "ar-row-gap");
    const isDegraded = visualHealth.status === "degraded_static_audit";
    vhRow.append(
      el("span", isDegraded ? "ar-pill sand" : "ar-pill sage", isDegraded ? "无浏览器环境 · 静态健康自检" : "视觉健康检查：" + visualHealth.status)
    );
    visualHealth.metrics.forEach((m) => vhRow.append(el("span", "ar-pill", m.label + "：" + m.value)));
    if (visualHealth.summary) vhRow.append(el("span", "ar-muted", visualHealth.summary));
    mainBlock.append(vhRow);
  } else if (active.mission?.agy_command) {
    const cmdWrap = el("div", "ar-stack");
    cmdWrap.append(el("strong", "", "复制执行指令交给代理开始施工"));
    cmdWrap.append(el("div", "ar-cmd-box", active.mission.agy_command));
    const cpBtn = makeIconBtn("copy", "ar-btn ar-btn-sm", "复制执行指令", 14);
    cpBtn.style.alignSelf = "flex-start";
    cpBtn.addEventListener("click", () => copyText(active.mission?.agy_command || "", "执行指令"));
    cmdWrap.append(cpBtn);
    mainBlock.append(cmdWrap);
  } else {
    mainBlock.append(el("p", "ar-muted", "本次修改位于后端或脚本层（无界面截图），全部防退化门禁已在上方核验；可展开下方技术细节查看源码 Diff。"));
  }

  // Bottom Minimalist Signoff Dock (A adopt, R feedback, J/K switch)
  const dock = el("div", "ar-signoff-dock");
  const feedbackDrawer = el("div", "ar-feedback-drawer");
  feedbackDrawer.hidden = !state.feedbackOpen;
  feedbackDrawer.dataset.testid = "ar-feedback-drawer";

  feedbackDrawer.append(el("strong", "", "选择体验问题标签或补充一句说明（系统会自动记住并调优）"));
  const tagRow = el("div", "ar-row-gap");
  const tagButtons: HTMLButtonElement[] = [];
  FEEDBACK_TAGS.forEach((tag) => {
    const tBtn = el("button", "ar-tag-toggle" + (state.feedbackTags.has(tag) ? " selected" : ""), tag);
    tBtn.type = "button";
    tBtn.addEventListener("click", () => {
      if (state.feedbackTags.has(tag)) state.feedbackTags.delete(tag);
      else state.feedbackTags.add(tag);
      tBtn.classList.toggle("selected", state.feedbackTags.has(tag));
    });
    tagButtons.push(tBtn);
    tagRow.append(tBtn);
  });
  feedbackDrawer.append(tagRow);

  const noteInput = document.createElement("input");
  noteInput.type = "text";
  noteInput.className = "ar-input";
  noteInput.id = "ar-feedback-note-input";
  noteInput.placeholder = "补充具体意见（例如：间距太挤、某按钮反馈不明显…）";
  feedbackDrawer.append(noteInput);

  const blamedSet = new Set<string>();
  const assetIDs = plan.injected_asset_ids || [];
  if (assetIDs.length) {
    const advFold = document.createElement("details");
    advFold.className = "ar-tech-fold";
    const advSum = document.createElement("summary");
    advSum.append(svgIcon("chevron-right", 14), el("span", "", "可选归因：标记本次误导的经验卡（可不选）"));
    advFold.append(advSum);
    const chips = el("div", "ar-row-gap");
    assetIDs.forEach((aid) => {
      const lbl = el("label", "ar-tag-toggle");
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
    feedbackDrawer.append(advFold);
  }

  const fbActions = el("div", "ar-row-gap");
  const confirmReject = makeIconBtn("check", "ar-btn ar-btn-sand ar-btn-sm", "提交意见并让系统改进", 14);
  const cancelReject = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "取消");
  cancelReject.type = "button";
  cancelReject.addEventListener("click", () => {
    state.feedbackOpen = false;
    feedbackDrawer.hidden = true;
  });
  fbActions.append(confirmReject, cancelReject);
  feedbackDrawer.append(fbActions);

  const btnBar = el("div", "ar-row-between");
  const leftBtns = el("div", "ar-row-gap");

  const approveBtn = el("button", "ar-btn ar-btn-primary");
  approveBtn.type = "button";
  approveBtn.dataset.action = "approve";
  approveBtn.append(svgIcon("check", 15), el("span", "", "采用这一版"), el("kbd", "ar-kbd-key", "A"));

  const rejectBtn = el("button", "ar-btn ar-btn-sand");
  rejectBtn.type = "button";
  rejectBtn.dataset.action = "reject";
  rejectBtn.append(svgIcon("message-square", 15), el("span", "", "提意见"), el("kbd", "ar-kbd-key", "R"));

  const rollbackBtn = makeIconBtn("rotate-ccw", "ar-btn ar-btn-rose ar-btn-ghost", "回退上一版", 15);
  rollbackBtn.dataset.action = "rollback";

  leftBtns.append(approveBtn, rejectBtn, rollbackBtn);
  const statusHint = dec
    ? "上次决定：" + (dec.decision === "approve" ? "已采用" : dec.decision === "reject" ? "已提意见" : "已回退")
    : "快捷键：A 采用 · R 提意见 · J/K 切卡片";
  btnBar.append(leftBtns, el("span", "ar-muted", statusHint));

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
        state.feedbackOpen = false;
        state.feedbackTags.clear();
        const suppressed = res.fast_loop?.blamed_card_ids?.length || 0;
        const msg = decision === "approve"
          ? "已采用这一版，正反馈已写入资产效用账本"
          : (decision === "reject"
            ? "已记录意见" + (suppressed ? "，并自动抑制 " + String(suppressed) + " 项误导经验" : "")
            : "已登记回退上一版");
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
  rejectBtn.addEventListener("click", () => {
    state.feedbackOpen = !state.feedbackOpen;
    feedbackDrawer.hidden = !state.feedbackOpen;
    if (state.feedbackOpen) noteInput.focus();
  });
  confirmReject.addEventListener("click", () => {
    const formatted = formatFeedbackNotes(Array.from(state.feedbackTags), noteInput.value);
    postDecision("reject", Array.from(blamedSet), formatted || "体验待优化");
  });
  rollbackBtn.addEventListener("click", () => postDecision("rollback", [], "requested rollback from studio inbox"));

  dock.append(btnBar, feedbackDrawer);

  // Default-Collapsed Technical Details (<details>)
  const techFold = document.createElement("details");
  techFold.className = "ar-tech-fold";
  techFold.dataset.testid = "ar-tech-details";
  const techSum = document.createElement("summary");
  techSum.append(
    svgIcon("code", 14),
    el("span", "", "查看底层技术细节：Diff、门禁明细与 RunID (" + plan.run_id + ")")
  );
  techFold.append(techSum);

  const techBody = el("div", "ar-tech-body");
  const metaRow = el("div", "ar-row-gap");
  metaRow.append(el("span", "ar-pill ar-mono", "run_id: " + plan.run_id), el("span", "ar-pill ar-mono", plan.tier));
  if (proof?.delivery_branch) metaRow.append(el("span", "ar-pill slate ar-mono", "分支: " + proof.delivery_branch));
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
    assetRow.append(el("span", "ar-muted", "注入经验卡："));
    assetIDs.forEach((id) => assetRow.append(el("span", "ar-pill", humanCardTitle(id, active))));
    techBody.append(assetRow);
  }

  const drawerBtns = el("div", "ar-row-gap");
  if (avail.has("changes.patch")) {
    const drawerBtn = makeIconBtn("external-link", "ar-btn ar-btn-ghost ar-btn-sm", "在抽屉放大 Diff", 13);
    drawerBtn.addEventListener("click", () => openDocDrawer("runs/dispatch/" + plan.run_id + "/changes.patch", "代码 Diff · " + plan.run_id, plan.title));
    drawerBtns.append(drawerBtn);
  }
  if (avail.has("proof_bundle.json")) {
    const proofBtn = makeIconBtn("file-text", "ar-btn ar-btn-ghost ar-btn-sm", "证据包 JSON", 13);
    proofBtn.addEventListener("click", () => openDocDrawer("runs/dispatch/" + plan.run_id + "/proof_bundle.json", "证据包 · " + plan.run_id, plan.title));
    drawerBtns.append(proofBtn);
  }
  if (avail.has("visual_health.json")) {
    const vhBtn = makeIconBtn("shield-check", "ar-btn ar-btn-ghost ar-btn-sm", "visual_health.json", 13);
    vhBtn.addEventListener("click", () => openDocDrawer("runs/dispatch/" + plan.run_id + "/visual_health.json", "视觉健康报告 · " + plan.run_id, plan.title));
    drawerBtns.append(vhBtn);
  }
  if (drawerBtns.childElementCount > 0) techBody.append(drawerBtns);

  if (avail.has("changes.patch")) {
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
  desk.append(mainBlock, dock, techFold);

  split.append(queuePanel, desk);
  container.replaceChildren(split);
}

function buildMiniSkeleton(swatches: string[] | undefined): HTMLElement {
  const pal = extractPresetPalette(swatches);
  const skel = el("div", "ar-mini-skeleton");
  skel.style.backgroundColor = pal.canvas;

  const rail = el("div", "ar-mini-rail");
  rail.style.backgroundColor = pal.subtle;
  const bar1 = el("div", "ar-mini-bar");
  bar1.style.backgroundColor = pal.accent;
  bar1.style.width = "70%";
  const bar2 = el("div", "ar-mini-bar");
  bar2.style.backgroundColor = pal.ink;
  bar2.style.width = "88%";
  const bar3 = el("div", "ar-mini-bar");
  bar3.style.backgroundColor = pal.ink;
  bar3.style.width = "60%";
  rail.append(bar1, bar2, bar3);

  const main = el("div", "ar-mini-main");
  main.style.backgroundColor = pal.surface;
  const topDots = el("div", "ar-mini-dots");
  [pal.accent, pal.accentSoft, pal.ink].forEach((c) => {
    const d = el("span", "ar-mini-dot");
    d.style.backgroundColor = c;
    topDots.append(d);
  });
  const blocks = el("div", "ar-mini-blocks");
  const b1 = el("div", "ar-mini-block");
  b1.style.backgroundColor = pal.subtle;
  const b2 = el("div", "ar-mini-block");
  b2.style.backgroundColor = pal.accent;
  b2.style.opacity = "0.22";
  blocks.append(b1, b2);

  main.append(topDots, blocks);
  skel.append(rail, main);
  return skel;
}

function renderDispatchPage(container: HTMLElement): void {
  const wrap = el("div", "ar-dispatch-layout");

  const formCol = el("section", "ar-surface-panel ar-stack");
  const formHead = el("div", "ar-stack");
  formHead.style.gap = "4px";
  formHead.append(
    el("span", "ar-kicker", "New Mission · Aesthetic & Blocks"),
    el("h2", "", "提需求与定风格"),
    el("p", "ar-muted", "先选择视觉审美预设与可复用业务积木，再生成隔离环境执行单。")
  );

  const titleInput = document.createElement("input");
  titleInput.className = "ar-input";
  titleInput.placeholder = "想实现什么功能，或优化哪块体验？";

  const criteriaArea = document.createElement("textarea");
  criteriaArea.className = "ar-textarea";
  criteriaArea.placeholder = "验收标准（1–2 句话，例如：支持亮暗主题切换，首屏加载无报错）";

  const rowInputs = el("div", "ar-row-gap");
  const targetInput = document.createElement("input");
  targetInput.className = "ar-input";
  targetInput.style.flex = "1";
  targetInput.placeholder = "目标路径（可留空，由系统分诊）";

  const stackSelect = document.createElement("select");
  stackSelect.className = "ar-select";
  stackSelect.style.width = "180px";
  [["typescript", "前端界面与交互"], ["go", "后端接口与数据"], ["python", "自动化与评测"]].forEach(([v, lbl]) => {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = lbl;
    stackSelect.append(opt);
  });
  rowInputs.append(targetInput, stackSelect);

  let selectedPreset = state.assets.ui_presets[0]?.id || "";
  const presetBox = el("div", "ar-stack");
  presetBox.style.gap = "8px";
  presetBox.append(el("strong", "", "1. 选择界面审美预设（实时色板 + 页面骨架预览）"));
  const presetGrid = el("div", "ar-preset-grid");
  const presetCards: HTMLButtonElement[] = [];

  state.assets.ui_presets.forEach((p) => {
    const pid = p.id || "";
    const card = document.createElement("button");
    card.type = "button";
    card.className = "ar-preset-card" + (pid === selectedPreset ? " active" : "");

    const skel = buildMiniSkeleton(p.preview_swatches);
    const titleRow = el("div", "ar-row-between");
    titleRow.append(el("strong", "", p.title || pid));
    const swatchStrip = el("div", "ar-swatch-strip");
    (p.preview_swatches || []).filter(isSafeColor).slice(0, 5).forEach((hex) => {
      const dot = el("span", "ar-swatch-dot");
      dot.style.backgroundColor = hex;
      dot.title = hex;
      swatchStrip.append(dot);
    });
    titleRow.append(swatchStrip);

    const arch = el("small", "ar-muted", p.archetype || "");
    card.append(skel, titleRow, arch);
    card.addEventListener("click", () => {
      selectedPreset = pid;
      presetCards.forEach((b, idx) => b.classList.toggle("active", (state.assets.ui_presets[idx]?.id || "") === pid));
    });
    presetCards.push(card);
    presetGrid.append(card);
  });
  presetBox.append(presetGrid);

  const selectedMods = new Set<string>();
  const modBox = el("div", "ar-stack");
  modBox.style.gap = "8px";
  modBox.append(el("strong", "", "2. 勾选直接复用的业务积木模块"));
  const modGrid = el("div", "ar-module-grid");

  state.assets.business_modules.forEach((m) => {
    const mid = m.module_id || m.id || "";
    const card = el("label", "ar-module-card");
    const top = el("div", "ar-module-top");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.addEventListener("change", () => {
      if (cb.checked) selectedMods.add(mid);
      else selectedMods.delete(mid);
      card.classList.toggle("selected", cb.checked);
    });
    top.append(cb, el("strong", "", m.title || m.domain || mid));
    card.append(top);

    const meta = el("div", "ar-module-meta");
    (m.owned_tables || []).slice(0, 3).forEach((t) => meta.append(el("span", "ar-pill ar-mono", t)));
    const apis = Array.isArray(m.public_api) ? m.public_api : (m.public_api ? [m.public_api] : []);
    apis.slice(0, 2).forEach((a) => meta.append(el("span", "ar-pill slate ar-mono", a)));
    if (meta.childElementCount > 0) card.append(meta);

    if (m.path) {
      const clean = m.path.replace(/\/+$/, "");
      const links = el("div", "ar-row-gap");
      const sqlBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "表结构 SQL");
      sqlBtn.type = "button";
      sqlBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        openDocDrawer(clean + "/schema.sql", mid + " · schema.sql", m.domain || "");
      });
      const bpBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "接口蓝图");
      bpBtn.type = "button";
      bpBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        openDocDrawer(clean + "/blueprint.md", mid + " · blueprint.md", m.domain || "");
      });
      links.append(sqlBtn, bpBtn);
      card.append(links);
    }
    modGrid.append(card);
  });
  modBox.append(modGrid);

  const submitBtn = makeIconBtn("sparkles", "ar-btn ar-btn-primary", "发起任务并生成执行单", 15);
  submitBtn.addEventListener("click", () => {
    const t = titleInput.value.trim();
    if (!t) {
      showToast("请先填写需求描述", true);
      titleInput.focus();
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
        showToast("已为你建立需求单：" + res.record.run_id);
        return reloadAll();
      })
      .catch((err: unknown) => {
        submitBtn.disabled = false;
        showToast(err instanceof Error ? err.message : "提交失败", true);
      });
  });

  formCol.append(formHead, titleInput, criteriaArea, rowInputs, presetBox, modBox, submitBtn);

  if (state.lastMissionCreated) {
    const box = el("div", "ar-section-block ar-stack");
    box.style.gap = "8px";
    box.append(el("strong", "", "已生成可执行指令：" + state.lastMissionCreated.title));
    box.append(el("div", "ar-cmd-box", state.lastMissionCreated.agy_command));
    const row = el("div", "ar-row-gap");
    const cp1 = makeIconBtn("copy", "ar-btn ar-btn-sm", "复制给 Antigravity", 13);
    cp1.addEventListener("click", () => copyText(state.lastMissionCreated?.agy_command || "", "执行指令"));
    const cp2 = makeIconBtn("terminal", "ar-btn ar-btn-sm", "复制命令行", 13);
    cp2.addEventListener("click", () => copyText(state.lastMissionCreated?.ar_swe_command || "", "隔离命令行"));
    row.append(cp1, cp2);
    box.append(row);
    formCol.append(box);
  }

  const rightCol = el("section", "ar-surface-panel ar-stack");
  rightCol.append(
    el("span", "ar-kicker", "Delivery Pipeline"),
    el("h2", "", "任务流转看板")
  );

  const decMap = decisionMapByRun();
  const cols: Array<{ title: string; items: DispatchRecord[] }> = [
    { title: "刚提的需求", items: [] },
    { title: "AI 施工中", items: [] },
    { title: "做完了等你验", items: [] },
    { title: "已采用或已评", items: [] },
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
  rightCol.append(board);

  wrap.append(formCol, rightCol);
  container.replaceChildren(wrap);
}

function renderEvolutionPage(container: HTMLElement): void {
  const stack = el("div", "ar-stack");

  const hero = el("section", "ar-surface-panel ar-row-between");
  const hCopy = el("div");
  hCopy.append(
    el("span", "ar-kicker", "Self-Evolution & Empirical Proof"),
    el("h2", "", "系统成长与实证账单"),
    el("p", "ar-muted", "追踪本轮学会了什么、绕开了哪些坑、周期收益如何，以及可复现基准测试的配对统计结果。")
  );
  const runBtn = makeIconBtn("play", "ar-btn ar-btn-primary", "触发真实自进化周期", 14);
  runBtn.addEventListener("click", () => {
    runBtn.disabled = true;
    void fetchJSON<{ ok: boolean; cycle: EvolutionCycleResult }>("/api/v1/evolve", { method: "POST" })
      .then((res) => {
        showToast("自进化完成：复盘 " + String(res.cycle.runs_analyzed) + " 次任务，产出 " + String(res.cycle.evolved_candidates) + " 套优化候选");
        return reloadAll();
      })
      .catch((err: unknown) => {
        runBtn.disabled = false;
        showToast(err instanceof Error ? err.message : "触发失败", true);
      });
  });
  hero.append(hCopy, runBtn);

  const latestCycle = state.cycles.length ? state.cycles[state.cycles.length - 1] : null;
  const humanSummary = extractHumanSummary(latestCycle);

  // 3-Column Synthesis: Learned / Pitfalls Avoided / Cycle Gains
  const threeCol = el("div", "ar-evo-3col");

  const learnedPanel = el("section", "ar-surface-panel ar-stack");
  learnedPanel.append(el("span", "ar-kicker", "01 · What Was Learned"), el("h3", "", "本轮学会了什么"));
  learnedPanel.append(el("p", "", humanSummary.headline));
  if (humanSummary.learned.length) {
    humanSummary.learned.forEach((item) => learnedPanel.append(el("span", "ar-pill ar-pill-wrap sage", item)));
  } else if (state.wiki.cards.length) {
    learnedPanel.append(el("p", "ar-muted", "已正式启用 " + String(state.wiki.total_cards) + " 条长期工程准则与避坑规范。"));
  }

  const avoidPanel = el("section", "ar-surface-panel ar-stack");
  avoidPanel.append(el("span", "ar-kicker", "02 · Pitfalls Avoided"), el("h3", "", "避免了什么坑"));
  const suppressed = state.fastLoop?.blamed_card_ids || [];
  if (humanSummary.avoided.length) {
    humanSummary.avoided.forEach((item) => avoidPanel.append(el("span", "ar-pill ar-pill-wrap rose", item)));
  } else if (suppressed.length) {
    avoidPanel.append(el("p", "ar-muted", "以下经验卡因历史打回已被自动降权屏蔽："));
    suppressed.forEach((id) => {
      const tag = el("span", "ar-pill ar-pill-wrap rose", "已绕开：" + humanCardTitle(id));
      avoidPanel.append(tag);
    });
  } else {
    avoidPanel.append(el("p", "ar-muted", "全库共 " + String(state.assets.vault_cards?.length || state.fastLoop?.total_cards || 0) + " 张避坑卡护航；当你在验收台打回方案时，误导卡片会自动在此降权。"));
  }

  const gainsPanel = el("section", "ar-surface-panel ar-stack");
  gainsPanel.append(el("span", "ar-kicker", "03 · Cycle Gains"), el("h3", "", "自进化周期收益"));
  if (latestCycle) {
    gainsPanel.append(
      el("p", "", humanSummary.gains || ("最近周期复盘 " + String(latestCycle.runs_analyzed) + " 条记录，生成 " + String(latestCycle.evolved_candidates) + " 个候选配方。")),
      el("p", "ar-muted", "记录时间：" + date(latestCycle.recorded_at) + (latestCycle.drafts_emitted > 0 ? " · 新规则草稿 " + String(latestCycle.drafts_emitted) + " 条" : ""))
    );
    const techFold = document.createElement("details");
    techFold.className = "ar-tech-fold";
    techFold.dataset.testid = "ar-evo-tech-details";
    const sum = document.createElement("summary");
    sum.append(svgIcon("code", 14), el("span", "", "展开演化报告与适应度明细"));
    techFold.append(sum);
    const body = el("div", "ar-tech-body");
    body.append(
      el("p", "ar-mono ar-muted", "cycle=" + latestCycle.cycle_id + " · base=" + latestCycle.base_fitness.toFixed(4) + " → best=" + (latestCycle.best_candidate_id || "-") + " (" + latestCycle.best_fitness.toFixed(4) + ")")
    );
    const btnRow = el("div", "ar-row-gap");
    const refBtn = makeIconBtn("file-text", "ar-btn ar-btn-ghost ar-btn-sm", "reflection.json", 13);
    refBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.reflection_rel_path, "轨迹反思与 OKS 提炼", latestCycle.cycle_id));
    const evoBtn = makeIconBtn("file-text", "ar-btn ar-btn-ghost ar-btn-sm", "evolve_summary.json", 13);
    evoBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.evolve_summary_rel_path, "配方演化统计", latestCycle.cycle_id));
    btnRow.append(refBtn, evoBtn);
    if (state.fastLoop) {
      const catBtn = makeIconBtn("file-text", "ar-btn ar-btn-ghost ar-btn-sm", "catalog_live.json", 13);
      catBtn.addEventListener("click", () => openDocDrawer("runs/catalog_live.json", "实时资产健康目录", "含命中与降权状态"));
      btnRow.append(catBtn);
    }
    body.append(btnRow);
    techFold.append(body);
    gainsPanel.append(techFold);
  } else {
    gainsPanel.append(el("p", "ar-muted", "点击右上角「触发真实自进化周期」后，将自动汇总收益并生成候选策略。"));
  }

  threeCol.append(learnedPanel, avoidPanel, gainsPanel);

  // Empirical Benchmarks Panel (GET /api/v1/benchmarks/latest)
  const benchPanel = el("section", "ar-surface-panel ar-stack");
  const benchHead = el("div", "ar-row-between");
  const benchLeft = el("div");
  benchLeft.append(
    el("span", "ar-kicker", "Empirical Benchmarks · /api/v1/benchmarks/latest"),
    el("h3", "", "Exp-1 / Exp-3 真实统计实证")
  );
  const benchData = extractBenchmarksData(state.benchmarks);
  benchHead.append(
    benchLeft,
    el("span", benchData.ready ? "ar-pill sage" : "ar-pill", benchData.ready ? "实证就绪 · " + (benchData.generatedAt ? date(benchData.generatedAt) : "已记录") : "等待基准运行")
  );
  benchPanel.append(benchHead);

  if (!benchData.ready) {
    benchPanel.append(el("p", "ar-muted", "当前尚未检测到 runs/benchmarks/latest.json（绝不展示虚构统计数字）。运行 benchmark_swe_evolution.py 后，这里会展示 Exp-1 配对拦截 p 值与 Exp-3 跨栈误召回率。"));
  } else {
    const bGrid = el("div", "ar-bench-grid");
    [benchData.exp1, benchData.exp3].forEach((exp) => {
      if (!exp) return;
      const box = el("div", "ar-section-block ar-stack");
      box.style.borderBottom = "0";
      box.style.padding = "8px 0";
      box.append(el("span", "ar-kicker", exp.label), el("strong", "", exp.title));
      const statRow = el("div", "ar-row-gap");
      statRow.append(el("span", "ar-stat-big", exp.primaryMetric), el("span", "ar-pill sage", exp.baselineMetric));
      box.append(statRow, el("span", "ar-mono ar-muted", exp.statsText), el("p", "ar-muted", exp.detail));
      bGrid.append(box);
    });
    benchPanel.append(bGrid);
  }

  // Historical Delivery Timeline
  const tlPanel = el("section", "ar-surface-panel ar-stack");
  tlPanel.append(el("h3", "", "历史交付与经验沉淀流水 (" + String(state.evolution.length) + ")"));
  if (!state.evolution.length) {
    tlPanel.append(el("p", "ar-muted", "暂无历史交付流水。"));
  } else {
    const ol = el("ol", "ar-timeline");
    [...state.evolution].reverse().forEach((ev) => {
      const li = el("li", "ar-timeline-item");
      const top = el("div", "ar-row-between");
      const left = el("div", "ar-row-gap");
      const ok = ev.status === "delivered" && ev.gates_passed === ev.gates_total;
      left.append(
        el("span", ok ? "ar-pill sage" : "ar-pill rose", ok ? "体检全过" : "风险拦截"),
        el("strong", "", ev.title || ev.run_id)
      );
      top.append(left, el("span", "ar-muted", date(ev.recorded_at)));
      li.append(top);
      if (ev.injected_asset_ids?.length) {
        const assetLine = el("div", "ar-row-gap");
        assetLine.append(el("span", "ar-muted", "参考手艺："));
        ev.injected_asset_ids.forEach((id) => assetLine.append(el("span", "ar-pill", humanCardTitle(id))));
        li.append(assetLine);
      }
      ol.append(li);
    });
    tlPanel.append(ol);
  }

  stack.append(hero, threeCol, benchPanel, tlPanel);
  container.replaceChildren(stack);
}

function renderVaultPage(container: HTMLElement): void {
  const vaultCards = state.assets.vault_cards || [];
  const stack = el("div", "ar-stack");

  const bar = el("div", "ar-surface-panel ar-row-between");
  const tabs = el("div", "ar-tabs");
  const tabDefs: Array<[VaultTab, string]> = [
    ["ui", "UI 审美预设 (" + String(state.assets.ui_presets.length) + ")"],
    ["modules", "业务积木模块 (" + String(state.assets.business_modules.length) + ")"],
    ["oks", "工程手艺与避坑卡 (" + String(vaultCards.length) + " · " + String(state.drafts.total_drafts) + " 待审)"],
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
  filterInput.placeholder = "筛选名称、表结构或规则…";
  filterInput.addEventListener("input", () => {
    state.vaultFilter = filterInput.value.trim().toLowerCase();
    renderVaultPage(container);
  });
  bar.append(tabs, filterInput);

  const q = state.vaultFilter;
  const body = el("div", "ar-stack");

  if (state.vaultTab === "ui") {
    const grid = el("div", "ar-vault-grid");
    state.assets.ui_presets
      .filter((p) => !q || JSON.stringify(p).toLowerCase().includes(q))
      .forEach((p) => {
        const card = el("article", "ar-surface-panel ar-stack");
        card.append(buildMiniSkeleton(p.preview_swatches));
        card.append(el("span", "ar-kicker", p.archetype || "UI 风格"), el("h3", "", p.title || p.id || ""));
        const dots = el("div", "ar-swatch-strip");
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
        if (p.path) {
          const clean = p.path.replace(/\/+$/, "");
          const tokBtn = makeIconBtn("code", "ar-btn ar-btn-ghost ar-btn-sm", "tokens.json", 13);
          tokBtn.addEventListener("click", () => openDocDrawer(clean + "/tokens.json", (p.title || p.id || "Preset") + " · Tokens", p.archetype || ""));
          links.append(tokBtn);
        }
        (p.design_systems || []).slice(0, 2).forEach((ds) => {
          const u = safeUrl(ds.url);
          if (!u) return;
          const a = el("a", "ar-btn ar-btn-ghost ar-btn-sm");
          a.href = u;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.append(svgIcon("external-link", 13), el("span", "", ds.name || "参考系统"));
          links.append(a);
        });
        card.append(links);
        grid.append(card);
      });
    body.append(grid);
  } else if (state.vaultTab === "modules") {
    const grid = el("div", "ar-vault-grid");
    state.assets.business_modules
      .filter((m) => !q || JSON.stringify(m).toLowerCase().includes(q))
      .forEach((m) => {
        const mid = m.module_id || m.id || "module";
        const card = el("article", "ar-surface-panel ar-stack");
        const top = el("div", "ar-row-between");
        top.append(el("strong", "ar-mono", mid), el("span", m.sqlite_ok === false ? "ar-pill rose" : "ar-pill sage", "WAL 规范已验"));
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
          const sqlBtn = makeIconBtn("code", "ar-btn ar-btn-sm", "建表 SQL", 13);
          sqlBtn.addEventListener("click", () => openDocDrawer(clean + "/schema.sql", mid + " · schema.sql", m.domain || ""));
          const bpBtn = makeIconBtn("file-text", "ar-btn ar-btn-sm", "设计蓝图", 13);
          bpBtn.addEventListener("click", () => openDocDrawer(clean + "/blueprint.md", mid + " · blueprint.md", m.domain || ""));
          btns.append(sqlBtn, bpBtn);
        }
        card.append(btns);
        grid.append(card);
      });
    body.append(grid);
  } else {
    if (vaultCards.length) {
      const types = Array.from(new Set(vaultCards.map((c) => c.asset_type).filter(Boolean))).sort();
      const filterBar = el("div", "ar-filter-pills");
      const allBtn = el("button", "ar-filter-pill" + (state.vaultCategory === "all" ? " active" : ""), "全部 (" + String(vaultCards.length) + ")");
      allBtn.type = "button";
      allBtn.addEventListener("click", () => { state.vaultCategory = "all"; renderVaultPage(container); });
      filterBar.append(allBtn);

      types.forEach((t) => {
        const cnt = vaultCards.filter((c) => c.asset_type === t).length;
        const b = el("button", "ar-filter-pill" + (state.vaultCategory === t ? " active" : ""), t + " (" + String(cnt) + ")");
        b.type = "button";
        b.addEventListener("click", () => { state.vaultCategory = t; renderVaultPage(container); });
        filterBar.append(b);
      });
      body.append(filterBar);

      const grid = el("div", "ar-vault-grid");
      vaultCards
        .filter((c) => (state.vaultCategory === "all" || c.asset_type === state.vaultCategory))
        .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
        .forEach((c) => {
          const card = el("article", "ar-surface-panel ar-stack");
          const top = el("div", "ar-row-between");
          const typePill = c.asset_type === "anti-pattern" ? "ar-pill rose" : (c.asset_type === "ui-craft" ? "ar-pill slate" : "ar-pill sage");
          top.append(el("span", typePill, c.asset_type), el("span", "ar-muted", c.vertical));
          card.append(top, el("strong", "", c.title));
          const readBtn = makeIconBtn("file-text", "ar-btn ar-btn-ghost ar-btn-sm", "在抽屉阅读 Markdown", 13);
          readBtn.style.alignSelf = "flex-start";
          readBtn.addEventListener("click", () => {
            if (c.path) openDocDrawer(c.path, c.title, c.vertical + " · " + c.asset_type);
          });
          card.append(readBtn);
          grid.append(card);
        });
      body.append(grid);
    }

    const cols = el("div", "ar-bench-grid");
    const dCard = el("section", "ar-surface-panel ar-stack");
    dCard.append(el("h3", "", "待审经验草稿 (" + String(state.drafts.total_drafts) + ")"));
    state.drafts.drafts
      .filter((d) => !q || d.candidate_id.toLowerCase().includes(q))
      .forEach((d) => {
        const row = el("div", "ar-timeline-item");
        const top = el("div", "ar-row-between");
        top.append(el("strong", "", humanCardTitle(d.candidate_id)), el("span", d.promotable ? "ar-pill sage" : "ar-pill sand", d.promotable ? "可启用" : "待积累"));
        row.append(top, el("small", "ar-muted", "证据 " + String(d.evidence_count) + " 条" + (d.blockers?.length ? " · " + d.blockers.join("; ") : "")));
        const pBtn = makeIconBtn("check", "ar-btn ar-btn-sm ar-btn-primary", "确认启用", 13);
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

    const wCard = el("section", "ar-surface-panel ar-stack");
    wCard.append(el("h3", "", "已启用长期原则 (" + String(state.wiki.total_cards) + ")"));
    state.wiki.cards
      .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
      .forEach((c) => {
        const row = el("div", "ar-timeline-item");
        row.append(el("strong", "", c.proposed_anti_pattern), el("small", "ar-muted", c.failure_pattern));
        const depBtn = makeIconBtn("rotate-ccw", "ar-btn ar-btn-sm ar-btn-ghost", "停用归档", 13);
        depBtn.addEventListener("click", () => {
          depBtn.disabled = true;
          void fetchJSON<{ deprecated_path: string }>("/api/v1/oks/deprecate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ candidate_id: c.candidate_id, reason: "retired in studio workbench", signoff: state.reviewer || "feng" }),
          })
            .then(() => {
              showToast("已归档 " + c.candidate_id);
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
    body.append(cols);
  }

  stack.append(bar, body);
  container.replaceChildren(stack);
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
    inbox: { title: "成果与体验验收", sub: "聚焦交互式 Before/After 画面对比 · 底层技术细节默认折叠" },
    dispatch: { title: "提需求与定风格", sub: "实时预览审美骨架与业务表结构，生成执行单" },
    evolution: { title: "系统成长与实证", sub: "学会了什么、避免了什么坑，以及 Exp-1 / Exp-3 真实统计实证" },
    vault: { title: "资产与积木库", sub: "UI 审美预设、业务积木模块与工程手艺 Markdown 抽屉" },
  };
  $("ar-page-title").textContent = meta[route].title;
  $("ar-page-subtitle").textContent = meta[route].sub;
  document.title = meta[route].title + " · Auto Research Studio";

  updateStudioChrome();
  const shellNode = document.getElementById("ar-shell");
  if (shellNode) {
    shellNode.classList.remove("is-mobile-drawer-open", "is-mobile-nav-open");
  }
  const backdropNode = document.getElementById("ar-sidebar-backdrop");
  if (backdropNode) {
    backdropNode.classList.remove("open");
    backdropNode.setAttribute("aria-hidden", "true");
  }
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
      benchmarksRes,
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
      fetchSafe<unknown>("/api/v1/benchmarks/latest", null),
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
    state.benchmarks = benchmarksRes;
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

function hydrateShellIcons(): void {
  $("ar-brand-icon").replaceChildren(svgIcon("brand", 16));
  $("ar-cmdk-search-icon").replaceChildren(svgIcon("search", 14));
  $("ar-cmdk-modal-icon").replaceChildren(svgIcon("search", 16));
  $("ar-toggle-sidebar").replaceChildren(svgIcon("sidebar", 16));
  $("ar-refresh-icon").replaceChildren(svgIcon("refresh", 14));
  $("ar-doc-close").replaceChildren(svgIcon("x", 16));
  $("ar-license-link").replaceChildren(svgIcon("external-link", 13));

  document.querySelectorAll<HTMLElement>("[data-nav-icon]").forEach((slot) => {
    const name = slot.dataset.navIcon as IconName | undefined;
    if (name) slot.replaceChildren(svgIcon(name, 16));
  });
}

function moveInboxSelection(delta: number): void {
  const sorted = getSortedInboxDispatches();
  if (!sorted.length) return;
  const idx = sorted.findIndex((d) => d.plan.run_id === state.selectedRunID);
  const nextIdx = idx === -1 ? 0 : Math.max(0, Math.min(sorted.length - 1, idx + delta));
  if (sorted[nextIdx].plan.run_id === state.selectedRunID) return;
  state.selectedRunID = sorted[nextIdx].plan.run_id;
  state.feedbackOpen = false;
  state.feedbackTags.clear();
  renderInboxPage($("page-content"));
}

export function mountAttentionWorkbench(): void {
  if (!location.hash) {
    history.replaceState(null, "", "#/inbox");
  }
  hydrateShellIcons();
  applyTheme(state.theme, false);

  const shellEl = $("ar-shell");
  const toggleBtn = $("ar-toggle-sidebar");
  const sidebarEl = $("ar-sidebar");
  const backdropEl = $("ar-sidebar-backdrop");
  const mobileMedia = typeof window.matchMedia === "function" ? window.matchMedia("(max-width: 820px)") : null;
  const isMobileViewport = (): boolean => (mobileMedia ? mobileMedia.matches : window.innerWidth <= 820);
  const setMobileDrawer = (open: boolean): void => {
    shellEl.classList.toggle("is-mobile-drawer-open", open);
    shellEl.classList.toggle("is-mobile-nav-open", open);
    backdropEl.classList.toggle("open", open);
    backdropEl.setAttribute("aria-hidden", open ? "false" : "true");
    if (isMobileViewport()) {
      shellEl.classList.remove("is-collapsed");
      toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
    }
  };
  const closeMobileNav = (): void => {
    setMobileDrawer(false);
  };
  const syncSidebarAria = (): void => {
    const expanded = isMobileViewport()
      ? shellEl.classList.contains("is-mobile-drawer-open")
      : !shellEl.classList.contains("is-collapsed");
    toggleBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
  };
  setMobileDrawer(false);
  syncSidebarAria();

  $("ar-theme-toggle").addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark", true);
  });
  toggleBtn.addEventListener("click", () => {
    if (isMobileViewport()) {
      const nextOpen = !shellEl.classList.contains("is-mobile-drawer-open");
      setMobileDrawer(nextOpen);
    } else {
      setMobileDrawer(false);
      shellEl.classList.toggle("is-collapsed");
    }
    syncSidebarAria();
  });
  backdropEl.addEventListener("click", closeMobileNav);
  sidebarEl.addEventListener("click", (ev) => {
    const target = ev.target as HTMLElement | null;
    if (target?.closest(".ar-nav-link")) {
      closeMobileNav();
    }
  });
  window.addEventListener("resize", () => {
    if (!isMobileViewport()) {
      setMobileDrawer(false);
    }
    syncSidebarAria();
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
  $("ar-lightbox-close").addEventListener("click", closeLightbox);
  $("ar-cmdk-trigger").addEventListener("click", openCmdK);
  $("ar-cmdk-backdrop").addEventListener("click", closeCmdK);
  $("ar-cmdk-close").addEventListener("click", closeCmdK);

  const revInput = $<HTMLInputElement>("ar-reviewer-input");
  revInput.addEventListener("input", () => { state.reviewer = revInput.value.trim() || "feng"; });

  const searchInput = $<HTMLInputElement>("ar-global-search");
  const searchResults = $("ar-search-results");
  searchInput.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    const val = searchInput.value.trim();
    if (!val) {
      renderQuickNavHits();
      return;
    }
    searchTimer = window.setTimeout(() => {
      const seq = ++searchSeq;
      void fetchSafe<{ hits: SearchHit[] }>("/api/v1/search?q=" + encodeURIComponent(val), { hits: [] }).then((res) => {
        if (seq !== searchSeq) return;
        if (!res.hits.length) {
          searchResults.replaceChildren(el("div", "ar-muted", "未找到匹配项"));
          return;
        }
        const nodes = res.hits.map((h) => {
          const btn = el("button", "ar-search-hit");
          btn.type = "button";
          const left = el("div");
          left.append(el("strong", "", h.title), el("small", "", h.kind + " · " + (h.subtitle || h.id)));
          btn.append(left, svgIcon("arrow-right", 14));
          btn.addEventListener("click", () => {
            closeCmdK();
            location.hash = h.route;
            if (h.doc_path) openDocDrawer(h.doc_path, h.title, h.id);
          });
          return btn;
        });
        searchResults.replaceChildren(...nodes);
      });
    }, 150);
  });

  window.addEventListener("keydown", (ev) => {
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k") {
      ev.preventDefault();
      if ($("ar-cmdk-modal").classList.contains("open")) closeCmdK();
      else openCmdK();
      return;
    }
    if (ev.key === "Escape") {
      if (!$("ar-lightbox").hidden) closeLightbox();
      else if ($("ar-cmdk-modal").classList.contains("open")) closeCmdK();
      else if ($("ar-doc-drawer").classList.contains("open")) closeDrawer();
      else if (shellEl.classList.contains("is-mobile-drawer-open") || shellEl.classList.contains("is-mobile-nav-open")) closeMobileNav();
      return;
    }

    const target = ev.target as HTMLElement | null;
    const tag = target?.tagName || "";
    if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || target?.isContentEditable) return;
    if ($("ar-cmdk-modal").classList.contains("open") || $("ar-doc-drawer").classList.contains("open") || !$("ar-lightbox").hidden) {
      return;
    }

    if (ev.key === "/") {
      ev.preventDefault();
      openCmdK();
      return;
    }

    if (parseRouteHash().route !== "inbox") return;
    const key = ev.key.toLowerCase();
    if (key === "j") {
      ev.preventDefault();
      moveInboxSelection(1);
    } else if (key === "k") {
      ev.preventDefault();
      moveInboxSelection(-1);
    } else if (key === "a") {
      ev.preventDefault();
      const approveBtn = document.querySelector<HTMLButtonElement>('[data-action="approve"]');
      approveBtn?.click();
    } else if (key === "r") {
      ev.preventDefault();
      const rejectBtn = document.querySelector<HTMLButtonElement>('[data-action="reject"]');
      rejectBtn?.click();
    }
  });

  window.addEventListener("hashchange", renderActiveRoute);
  void reloadAll();
}
