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
  score?: number;
  anchor_hits?: string[];
  anti_pattern_boost?: boolean;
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

interface AssetsCatalogResponse {
  ready?: boolean;
  ui_presets: UIPresetItem[];
  business_modules: BusinessModuleItem[];
  enforcers?: Array<{ id?: string; description?: string; severity?: string }>;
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
  lastMissionCreated: { run_id: string; agy_command: string; ar_swe_command: string } | null;
  reviewer: string;
}

const state: WorkbenchState = {
  dispatches: [],
  decisions: [],
  evolution: [],
  cycles: [],
  fastLoop: null,
  budget: null,
  assets: { ready: false, ui_presets: [], business_modules: [], enforcers: [] },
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
    throw new Error("API " + url + " 返回非 JSON (" + String(res.status) + ")");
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

function closeDrawer(): void {
  const backdrop = $("ar-doc-backdrop");
  const drawer = $("ar-doc-drawer");
  backdrop.classList.remove("open");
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

function openDocDrawer(docPath: string, title: string, subtitle = "", kicker = "工作区文档预览"): void {
  drawerPathCurrent = docPath;
  const seq = ++drawerSeq;
  $("ar-doc-kicker").textContent = kicker;
  $("ar-doc-title").textContent = title;
  const subEl = $("ar-doc-subtitle");
  subEl.textContent = subtitle;
  subEl.hidden = !subtitle;
  $("ar-doc-path").textContent = docPath;
  $("ar-doc-size").textContent = "加载中…";
  $("ar-doc-body").replaceChildren(el("p", "ar-muted", "正在安全读取文件内容…"));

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
  $("ar-doc-kicker").textContent = "本机与宿主 CLI 实时探测";
  $("ar-doc-title").textContent = "环境工具链探测报告";
  const subEl = $("ar-doc-subtitle");
  subEl.textContent = "实时检测本机编译栈、Docker 沙盒与 Windows Antigravity / 原厂 Agent";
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
      left.append(
        el("strong", "", p.name + " "),
        el("span", "ar-mono ar-muted", "(" + p.binary + ")")
      );
      if (p.version) left.append(el("div", "ar-mono ar-muted", p.version));
      if (p.detail) left.append(el("div", "ar-muted", p.detail));
      if (p.path) left.append(el("div", "ar-mono ar-muted", p.path));

      const pillCls = p.status === "ready" ? "ar-pill sage" : (p.status === "broken" ? "ar-pill rose" : "ar-pill sand");
      const pillTxt = p.status === "ready" ? "就绪" : (p.status === "broken" ? "异常" : "未安装");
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

function stageBadge(rec: DispatchRecord, decMap: Map<string, DecisionRecord>): { cls: string; text: string } {
  const dec = decMap.get(rec.plan.run_id);
  if (dec?.decision === "approve") return { cls: "ar-pill sage", text: "已通过" };
  if (dec?.decision === "reject") return { cls: "ar-pill sand", text: "已打回" };
  if (dec?.decision === "rollback") return { cls: "ar-pill rose", text: "已回滚" };
  if (rec.plan.current_stage === "TRIPPED") return { cls: "ar-pill rose", text: "门禁拦截" };
  if (rec.plan.current_stage === "DELIVERED") return { cls: "ar-pill sand", text: "待验收" };
  if (rec.plan.current_stage === "INTAKE") return { cls: "ar-pill plum", text: "已立项" };
  return { cls: "ar-pill", text: rec.plan.current_stage };
}

function updateChromeCapsules(): void {
  const probesEl = $("ar-probes-capsule");
  const ready = state.probes.ready_count;
  const total = state.probes.total_count;
  const agy = state.probes.probes.find((p) => p.id === "agy");
  const dotCls = ready > 0 ? (agy?.available ? "ar-dot sage" : "ar-dot sand") : "ar-dot rose";
  probesEl.replaceChildren(
    el("span", dotCls),
    el("span", "", total ? "环境 " + String(ready) + "/" + String(total) + (agy?.available ? " · agy 就绪" : "") : "环境待探测")
  );

  const budEl = $("ar-budget-capsule");
  if (!state.budget) {
    budEl.replaceChildren(el("span", "ar-dot sand"), el("span", "", "预算账本就绪"));
  } else {
    const b = state.budget;
    const cost = typeof b.settled_usd === "number" ? "$" + b.settled_usd.toFixed(2) : "待定";
    budEl.replaceChildren(
      el("span", b.status === "tripped" ? "ar-dot rose" : "ar-dot sage"),
      el("span", "", "今日 " + String(b.runs_today) + " 次 · 费用 " + cost)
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
    tree.replaceChildren(el("p", "ar-muted", "暂无真实任务"));
    return;
  }
  const sorted = [...state.dispatches].sort((a, b) => queuePriority(a, decMap) - queuePriority(b, decMap));
  const items = sorted.map((rec) => {
    const btn = el("button", "ar-tree-item" + (rec.plan.run_id === state.selectedRunID ? " active" : ""));
    btn.type = "button";
    const st = stageBadge(rec, decMap);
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
      patchCache.set(runID, { loading: false, error: err instanceof Error ? err.message : "读取补丁失败" });
      onDone();
    });
}

function renderInboxPage(container: HTMLElement): void {
  const decMap = decisionMapByRun();
  const sorted = [...state.dispatches].sort((a, b) => queuePriority(a, decMap) - queuePriority(b, decMap));

  if (!sorted.length) {
    const empty = el("section", "ar-card ar-stack");
    empty.append(
      el("h2", "", "收件箱暂无待审核任务"),
      el("p", "ar-muted", "工作区已清理，前往「需求派单与流水线」发起首个真实需求，或用命令行 ./bin/ar-swe run 执行隔离改造。")
    );
    const goBtn = el("button", "ar-btn ar-btn-primary", "去发起真实需求 →");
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
  const deliveredOk = sorted.filter((d) => d.plan.current_stage === "DELIVERED").length;

  const kpis = el("dl", "ar-kpi-grid");
  const addKpi = (label: string, val: string, note: string): void => {
    const box = el("div", "ar-kpi-card");
    box.append(el("dt", "", label), el("dd", "", val), el("small", "", note));
    kpis.append(box);
  };
  addKpi("需我注意力拍板", String(needAttention) + " 项", "失败阻塞与待验收成品会自动置顶");
  addKpi("真实交付通过", String(deliveredOk) + " / " + String(sorted.length) + " 项", "已剥离自测空壳，仅保留真实工单");
  addKpi("自进化闭环轮次", String(state.cycles.length) + " 轮", state.fastLoop ? "快环已在线抑制 " + String(state.fastLoop.blamed_card_ids?.length || 0) + " 张坑卡" : "拍板/打回后自动刷新卡权");

  const split = el("div", "ar-inbox-layout");
  const queuePanel = el("div", "ar-queue-panel");
  sorted.forEach((rec) => {
    const item = el("button", "ar-queue-item" + (rec.plan.run_id === active.plan.run_id ? " is-selected" : ""));
    item.type = "button";
    const top = el("div", "ar-row-between");
    const badge = stageBadge(rec, decMap);
    const gates = rec.plan.gates || rec.proof?.gates || [];
    const passed = gates.filter((g) => g.passed).length;
    top.append(el("span", badge.cls, badge.text), el("span", "ar-mono ar-muted", gates.length ? String(passed) + "/" + String(gates.length) + " 门禁" : rec.plan.tier));
    const title = el("div", "ar-queue-title", rec.plan.title || rec.plan.run_id);
    const sub = el("div", "ar-mono ar-muted", rec.plan.run_id + " · " + (rec.plan.owned_paths?.[0] || ""));
    item.append(top, title, sub);
    item.addEventListener("click", () => {
      state.selectedRunID = rec.plan.run_id;
      updateChromeCapsules();
      renderInboxPage(container);
    });
    queuePanel.append(item);
  });

  // Right Pane: Focus Review Desk
  const desk = el("section", "ar-card ar-focus-desk");
  const plan = active.plan;
  const proof = active.proof;
  const avail = new Set(active.available_artifacts || []);
  const dec = decMap.get(plan.run_id);
  const badge = stageBadge(active, decMap);

  const head = el("div", "ar-focus-header");
  const hLeft = el("div");
  hLeft.append(
    el("span", "ar-kicker", plan.run_id + " · " + plan.tier + (plan.fast_lane ? " · L1 快车道" : "") + (proof?.delivery_branch ? " · 分支 " + proof.delivery_branch : "")),
    el("h2", "", proof?.problem_solved || plan.title)
  );
  const hRight = el("div", "ar-row-gap");
  hRight.append(el("span", badge.cls, badge.text));
  if (proof?.tamper_checked) {
    hRight.append(el("span", "ar-pill plum", "裁判防篡改已验"));
  }
  head.append(hLeft, hRight);
  desk.append(head);

  // 1. Intent & Owned Paths & Injected Assets
  const intentBox = el("div", "ar-stack");
  if (active.mission?.acceptance_criteria) {
    intentBox.append(el("p", "", "验收标准：" + active.mission.acceptance_criteria));
  }
  const pathRow = el("div", "ar-row-gap");
  pathRow.append(el("span", "ar-muted", "改动范围："));
  (plan.owned_paths || []).forEach((p) => pathRow.append(el("span", "ar-pill ar-mono", p)));
  intentBox.append(pathRow);

  const assetIDs = plan.injected_asset_ids || [];
  if (assetIDs.length) {
    const assetRow = el("div", "ar-row-gap");
    assetRow.append(el("span", "ar-muted", "注入经验卡："));
    assetIDs.forEach((id) => assetRow.append(el("span", "ar-pill", id)));
    intentBox.append(assetRow);
  }
  if (proof?.trip_reason) {
    const warn = el("div", "ar-pill rose");
    warn.style.whiteSpace = "normal";
    warn.textContent = "拦截原因：" + proof.trip_reason;
    intentBox.append(warn);
  }
  desk.append(intentBox);

  // 2. Gates Strip
  const gates = plan.gates || proof?.gates || [];
  if (gates.length) {
    const gateStrip = el("div", "ar-gate-strip");
    gates.forEach((g) => {
      const chip = el("div", "ar-gate-chip");
      const gTop = el("div", "ar-row-between");
      gTop.append(
        el("strong", "", g.name),
        el("span", g.passed ? "ar-pill sage" : "ar-pill rose", g.passed ? "通过" : "失败")
      );
      chip.append(gTop, el("small", "", g.level + (g.duration_ms ? " · " + String(g.duration_ms) + "ms" : "")));
      gateStrip.append(chip);
    });
    desk.append(gateStrip);
  }

  // 3. Inline Diff Preview
  if (avail.has("changes.patch")) {
    const diffHead = el("div", "ar-row-between");
    diffHead.append(el("strong", "", "真实代码 Diff 预览 (changes.patch)"));
    const drawerBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "在右侧抽屉放大 ↗");
    drawerBtn.type = "button";
    drawerBtn.addEventListener("click", () => {
      openDocDrawer("runs/dispatch/" + plan.run_id + "/changes.patch", "补丁 Diff · " + plan.run_id, plan.title, "代码改动实证");
    });
    const proofBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "查看完整证据包 JSON");
    proofBtn.type = "button";
    proofBtn.addEventListener("click", () => {
      openDocDrawer("runs/dispatch/" + plan.run_id + "/proof_bundle.json", "证据包 · " + plan.run_id, plan.title, "完整运行审计");
    });
    const btns = el("div", "ar-row-gap");
    btns.append(drawerBtn);
    if (avail.has("proof_bundle.json")) btns.append(proofBtn);
    diffHead.append(btns);
    desk.append(diffHead);

    ensureInlinePatchLoaded(plan.run_id, () => {
      if (state.selectedRunID === plan.run_id && parseRouteHash().route === "inbox") {
        renderInboxPage(container);
      }
    });
    const cached = patchCache.get(plan.run_id);
    if (cached?.content) {
      desk.append(renderDiffElement(cached.content));
    } else if (cached?.error) {
      desk.append(el("p", "ar-muted", cached.error));
    } else {
      desk.append(el("p", "ar-muted", "正在加载内嵌 Diff…"));
    }
  } else if (active.mission?.agy_command) {
    const cmdWrap = el("div", "ar-stack");
    cmdWrap.append(el("strong", "", "待领单执行指令（可直接丢给 Windows agy / 隔离工作区）"));
    cmdWrap.append(el("div", "ar-cmd-box", active.mission.agy_command));
    const cpBtn = el("button", "ar-btn ar-btn-sm", "复制 agy 领单指令");
    cpBtn.type = "button";
    cpBtn.style.alignSelf = "flex-start";
    cpBtn.addEventListener("click", () => copyText(active.mission?.agy_command || "", "agy 领单指令"));
    cmdWrap.append(cpBtn);
    desk.append(cmdWrap);
  } else {
    desk.append(el("p", "ar-muted", "本次运行未产生源码补丁（已拦截或无改动）。"));
  }

  // 4. Human Attention Signoff Bar (Fast-Loop Trigger)
  const signoff = el("div", "ar-signoff-bar");
  const blamePanel = el("div", "ar-blame-panel");
  blamePanel.hidden = true;
  const blamedSet = new Set<string>();
  if (assetIDs.length) {
    blamePanel.append(el("strong", "", "勾选本次误导或无用的资产卡（提交后快环立刻在线降权）："));
    const chips = el("div", "ar-row-gap");
    assetIDs.forEach((aid) => {
      const lbl = el("label", "ar-blame-chip");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.addEventListener("change", () => {
        if (cb.checked) blamedSet.add(aid);
        else blamedSet.delete(aid);
      });
      lbl.append(cb, el("span", "ar-mono", aid));
      chips.append(lbl);
    });
    blamePanel.append(chips);
  }
  const noteInput = document.createElement("input");
  noteInput.type = "text";
  noteInput.className = "ar-input";
  noteInput.placeholder = "填写打回修改意见（例如：未处理并发超时 / 样式与选定风格不符）";

  const confirmRow = el("div", "ar-row-gap");
  const confirmReject = el("button", "ar-btn ar-btn-sand", "确认打回并触发快环更新");
  confirmReject.type = "button";
  const cancelReject = el("button", "ar-btn ar-btn-ghost", "取消");
  cancelReject.type = "button";
  cancelReject.addEventListener("click", () => { blamePanel.hidden = true; });
  confirmRow.append(confirmReject, cancelReject);
  blamePanel.append(noteInput, confirmRow);

  const btnBar = el("div", "ar-row-between");
  const leftBtns = el("div", "ar-row-gap");
  const approveBtn = el("button", "ar-btn ar-btn-primary", "通过并强化命中资产");
  approveBtn.type = "button";
  const rejectBtn = el("button", "ar-btn ar-btn-sand", "打回重做 / 标坑卡");
  rejectBtn.type = "button";
  const rollbackBtn = el("button", "ar-btn ar-btn-rose", "登记回滚");
  rollbackBtn.type = "button";
  leftBtns.append(approveBtn, rejectBtn, rollbackBtn);
  btnBar.append(leftBtns, el("span", "ar-muted", dec ? "最近审定：" + dec.decision + " by " + dec.reviewer : "点击后自动触发快环权重与目录刷新"));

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
          ? "已通过并加强命中资产权重"
          : (decision === "reject" ? "已打回；快环已在线抑制 " + String(suppressed) + " 张被标坑资产卡" : "已登记回滚");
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
  rejectBtn.addEventListener("click", () => { blamePanel.hidden = !blamePanel.hidden; });
  confirmReject.addEventListener("click", () => postDecision("reject", Array.from(blamedSet), noteInput.value.trim()));
  rollbackBtn.addEventListener("click", () => postDecision("rollback", [], "requested rollback from inbox"));

  signoff.append(btnBar, blamePanel);
  desk.append(signoff);

  split.append(queuePanel, desk);
  container.replaceChildren(kpis, split);
}

function renderDispatchPage(container: HTMLElement): void {
  const wrap = el("div", "ar-dispatch-grid");

  // Left: Mission Intake Form
  const formCard = el("section", "ar-card ar-stack");
  formCard.append(el("h2", "", "+ 新建需求单 & 绑定资产"), el("p", "ar-muted", "提交后写入持久化队列并生成可直接丢给 agy.exe 或 ar-swe 的执行指令。"));

  const titleInput = document.createElement("input");
  titleInput.className = "ar-input";
  titleInput.placeholder = "一句话描述需求或 Bug（如：给工作台增加键盘快捷键）";

  const criteriaArea = document.createElement("textarea");
  criteriaArea.className = "ar-textarea";
  criteriaArea.placeholder = "验收标准（1-2 句人话）：例如按 / 聚焦搜索、按 Esc 关闭抽屉、通过全部单测";

  const targetInput = document.createElement("input");
  targetInput.className = "ar-input";
  targetInput.placeholder = "主修改文件或目录（可选，如 internal/api/server.go）";

  const stackSelect = document.createElement("select");
  stackSelect.className = "ar-select";
  [["go", "Go 后端与底座"], ["typescript", "TypeScript 前端"], ["python", "Python 脚本"]].forEach(([v, lbl]) => {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = lbl;
    stackSelect.append(opt);
  });

  // UI Preset Picker
  let selectedPreset = state.assets.ui_presets[0]?.id || "";
  const presetBox = el("div", "ar-stack");
  presetBox.style.gap = "6px";
  presetBox.append(el("strong", "", "选择项目 UI 视觉风格"));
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

  // Business Modules Picker
  const selectedMods = new Set<string>();
  const modBox = el("div", "ar-stack");
  modBox.style.gap = "6px";
  modBox.append(el("strong", "", "勾选可复用后端业务模块"));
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
    lbl.append(cb, el("span", "", mid));
    modChips.append(lbl);
  });
  modBox.append(modChips);

  const submitBtn = el("button", "ar-btn ar-btn-primary", "立项并生成领单指令");
  submitBtn.type = "button";
  submitBtn.addEventListener("click", () => {
    const t = titleInput.value.trim();
    if (!t) {
      showToast("请先填写需求标题", true);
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
          agy_command: res.mission?.agy_command || "",
          ar_swe_command: res.mission?.ar_swe_command || "",
        };
        state.selectedRunID = res.record.run_id;
        showToast("已建立需求单 " + res.record.run_id);
        return reloadAll();
      })
      .catch((err: unknown) => {
        submitBtn.disabled = false;
        showToast(err instanceof Error ? err.message : "派单失败", true);
      });
  });

  formCard.append(titleInput, criteriaArea, targetInput, stackSelect, presetBox, modBox, submitBtn);

  if (state.lastMissionCreated) {
    const box = el("div", "ar-stack");
    box.style.gap = "8px";
    box.append(el("strong", "", "最新生成指令 (" + state.lastMissionCreated.run_id + ")"));
    box.append(el("div", "ar-cmd-box", state.lastMissionCreated.agy_command));
    const cp1 = el("button", "ar-btn ar-btn-sm", "复制 agy 领单命令");
    cp1.type = "button";
    cp1.addEventListener("click", () => copyText(state.lastMissionCreated?.agy_command || "", "agy 命令"));
    const cp2 = el("button", "ar-btn ar-btn-sm", "复制 ar-swe 隔离命令");
    cp2.type = "button";
    cp2.addEventListener("click", () => copyText(state.lastMissionCreated?.ar_swe_command || "", "ar-swe 命令"));
    const row = el("div", "ar-row-gap");
    row.append(cp1, cp2);
    box.append(row);
    formCard.append(box);
  }

  // Right: 4-Column Kanban
  const decMap = decisionMapByRun();
  const cols: Array<{ key: string; title: string; items: DispatchRecord[] }> = [
    { key: "intake", title: "待启动 / 已立项", items: [] },
    { key: "running", title: "后台施工中", items: [] },
    { key: "review", title: "待我验收", items: [] },
    { key: "done", title: "已终审 / 拦截", items: [] },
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
      colEl.append(el("p", "ar-muted", "空"));
    } else {
      c.items.forEach((rec) => {
        const card = el("button", "ar-kanban-card");
        card.type = "button";
        const b = stageBadge(rec, decMap);
        card.append(
          el("div", "ar-row-between", ),
          el("strong", "", rec.plan.title || rec.plan.run_id),
          el("span", "ar-mono ar-muted", rec.plan.run_id)
        );
        const topRow = card.firstElementChild as HTMLElement;
        topRow.append(el("span", b.cls, b.text), el("span", "ar-pill", rec.plan.tier));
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
    el("h2", "", "快/慢双环自进化真实运转面板"),
    el("p", "ar-muted", "快环在每次拍板/打回后在线调整资产召回权重；慢环调用 reflect_gepa_sim.py 与 evolve_recipe.py 从真实运行轨迹提炼经验与新配方。")
  );
  const runBtn = el("button", "ar-btn ar-btn-primary", "▶ 立即运行一轮完整自进化");
  runBtn.type = "button";
  runBtn.addEventListener("click", () => {
    runBtn.disabled = true;
    runBtn.textContent = "正在执行反思与配方演化…";
    void fetchJSON<{ ok: boolean; cycle: EvolutionCycleResult }>("/api/v1/evolve", { method: "POST" })
      .then((res) => {
        showToast("自进化完成：分析 " + String(res.cycle.runs_analyzed) + " 条轨迹，生成 " + String(res.cycle.evolved_candidates) + " 个候选配方");
        return reloadAll();
      })
      .catch((err: unknown) => {
        runBtn.disabled = false;
        runBtn.textContent = "▶ 立即运行一轮完整自进化";
        showToast(err instanceof Error ? err.message : "运行失败", true);
      });
  });
  hero.append(hCopy, runBtn);

  const loops = el("div", "ar-loop-grid");
  // Fast loop card
  const fastCard = el("section", "ar-card ar-stack");
  fastCard.append(el("span", "ar-kicker", "FAST LOOP · ONLINE TELEMETRY & BLAME SUPPRESSION"), el("h3", "", "快环：资产权重在线更新与坑卡抑制"));
  if (state.fastLoop) {
    const cnt = state.fastLoop.counts || {};
    fastCard.append(el("p", "", "全库手艺卡：" + String(state.fastLoop.total_cards) + " 张 · 健康保留 " + String(cnt["keep"] || 0) + " · 被标坑/降权 " + String(cnt["demote_stale"] || 0)));
    const suppressed = state.fastLoop.blamed_card_ids || [];
    if (suppressed.length) {
      const sRow = el("div", "ar-row-gap");
      sRow.append(el("span", "ar-muted", "已被下轮召回实时屏蔽的坑卡："));
      suppressed.forEach((id) => sRow.append(el("span", "ar-pill rose ar-mono", id)));
      fastCard.append(sRow);
    } else {
      fastCard.append(el("p", "ar-muted", "当前无被人工标记误导的卡片；在收件箱打回时勾选坑卡即可实时屏蔽。"));
    }
    const catBtn = el("button", "ar-btn ar-btn-ghost ar-btn-sm", "查看实时目录 catalog_live.json");
    catBtn.type = "button";
    catBtn.style.alignSelf = "flex-start";
    catBtn.addEventListener("click", () => openDocDrawer("runs/catalog_live.json", "实时资产健康目录", "包含点击命中与坑卡标记"));
    fastCard.append(catBtn);
  } else {
    fastCard.append(el("p", "ar-muted", "尚未触发快环刷新；在收件箱拍板或点击右上角立即运行自进化即可生成。"));
  }

  // Slow loop card
  const slowCard = el("section", "ar-card ar-stack");
  slowCard.append(el("span", "ar-kicker", "SLOW LOOP · REFLECTION & RECIPE EVOLUTION"), el("h3", "", "慢环：轨迹反思提炼与配方演化"));
  const latestCycle = state.cycles.length ? state.cycles[state.cycles.length - 1] : null;
  if (latestCycle) {
    slowCard.append(
      el("p", "", "最新周期：" + latestCycle.cycle_id + "（" + date(latestCycle.recorded_at) + "）"),
      el("p", "", "分析真实轨迹 " + String(latestCycle.runs_analyzed) + " 条 · 新生 OKS 草稿 " + String(latestCycle.drafts_emitted) + " 张 · 候选配方 " + String(latestCycle.evolved_candidates) + " 个"),
      el("p", "ar-mono", "基线适应度 " + latestCycle.base_fitness.toFixed(4) + " → 最佳候选 " + (latestCycle.best_candidate_id || "-") + " (" + latestCycle.best_fitness.toFixed(4) + ")")
    );
    const btnRow = el("div", "ar-row-gap");
    const refBtn = el("button", "ar-btn ar-btn-sm", "查看反思报告 reflection.json");
    refBtn.type = "button";
    refBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.reflection_rel_path, "轨迹反思与 OKS 提炼", latestCycle.cycle_id));
    const evoBtn = el("button", "ar-btn ar-btn-sm", "查看配方演化 evolve_summary.json");
    evoBtn.type = "button";
    evoBtn.addEventListener("click", () => openDocDrawer("runs/" + latestCycle.evolve_summary_rel_path, "配方演化统计", latestCycle.cycle_id));
    btnRow.append(refBtn, evoBtn);
    slowCard.append(btnRow);
  } else {
    slowCard.append(el("p", "ar-muted", "尚未运行慢环演化；点击右侧按钮即可基于真实运行目录执行一轮。"));
  }
  loops.append(fastCard, slowCard);

  // Timeline
  const tlCard = el("section", "ar-card ar-stack");
  tlCard.append(el("h3", "", "真实任务运行与演进台账 (" + String(state.evolution.length) + ")"));
  if (!state.evolution.length) {
    tlCard.append(el("p", "ar-muted", "暂无真实运行记录。"));
  } else {
    const ol = el("ol", "ar-timeline");
    [...state.evolution].reverse().forEach((ev) => {
      const li = el("li", "ar-timeline-item");
      const top = el("div", "ar-row-between");
      const left = el("div", "ar-row-gap");
      left.append(
        el("span", ev.status === "delivered" ? "ar-pill sage" : "ar-pill rose", ev.status === "delivered" ? "通过交付" : "门禁拦截"),
        el("strong", "", ev.title || ev.run_id),
        el("span", "ar-pill", "门禁 " + String(ev.gates_passed) + "/" + String(ev.gates_total))
      );
      top.append(left, el("span", "ar-mono ar-muted", ev.run_id + " · " + date(ev.recorded_at)));
      li.append(top);
      const assetLine = el("div", "ar-row-gap");
      assetLine.append(el("span", "ar-muted", "注入卡片："));
      (ev.injected_asset_ids || []).forEach((id) => assetLine.append(el("span", "ar-pill ar-mono", id)));
      li.append(assetLine);
      ol.append(li);
    });
    tlCard.append(ol);
  }

  container.replaceChildren(hero, loops, tlCard);
}

function renderVaultPage(container: HTMLElement): void {
  const bar = el("div", "ar-card ar-row-between");
  bar.style.marginBottom = "16px";
  const tabs = el("div", "ar-tabs");
  const tabDefs: Array<[VaultTab, string]> = [
    ["ui", "UI 视觉定调 (" + String(state.assets.ui_presets.length) + ")"],
    ["modules", "后端业务模块包 (" + String(state.assets.business_modules.length) + ")"],
    ["oks", "OKS 经验卡审批 (" + String(state.drafts.total_drafts) + " 草稿 / " + String(state.wiki.total_cards) + " 活跃)"],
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
  filterInput.placeholder = "过滤当前库中的卡片或模块…";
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
        card.append(el("span", "ar-kicker", p.archetype || "UI PRESET"), el("h3", "", p.title || p.id || ""));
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
          const a = el("a", "ar-btn ar-btn-ghost ar-btn-sm", ds.name || "参考");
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
        top.append(el("strong", "ar-mono", mid), el("span", m.sqlite_ok === false ? "ar-pill rose" : "ar-pill sage", m.sqlite_wal ? "SQLite WAL 就绪" : "Schema 就绪"));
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
    const cols = el("div", "ar-loop-grid");
    const dCard = el("section", "ar-card ar-stack");
    dCard.append(el("h3", "", "待审经验草稿 (drafts/ · " + String(state.drafts.total_drafts) + ")"));
    state.drafts.drafts
      .filter((d) => !q || d.candidate_id.toLowerCase().includes(q))
      .forEach((d) => {
        const row = el("div", "ar-timeline-item");
        const top = el("div", "ar-row-between");
        top.append(el("strong", "ar-mono", d.candidate_id), el("span", d.promotable ? "ar-pill sage" : "ar-pill sand", d.promotable ? "可晋升" : "证据不足"));
        row.append(top, el("small", "ar-muted", "证据数 " + String(d.evidence_count) + (d.blockers?.length ? " · " + d.blockers.join("; ") : "")));
        const pBtn = el("button", "ar-btn ar-btn-sm ar-btn-primary", "签字晋升至 wiki/");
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
              showToast("已晋升：" + out.wiki_path);
              return reloadAll();
            })
            .catch((err: unknown) => {
              pBtn.disabled = false;
              showToast(err instanceof Error ? err.message : "晋升失败", true);
            });
        });
        row.append(pBtn);
        dCard.append(row);
      });

    const wCard = el("section", "ar-card ar-stack");
    wCard.append(el("h3", "", "线上活跃规则卡 (wiki/ · " + String(state.wiki.total_cards) + ")"));
    state.wiki.cards
      .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
      .forEach((c) => {
        const row = el("div", "ar-timeline-item");
        row.append(el("strong", "ar-mono", c.candidate_id), el("p", "", c.proposed_anti_pattern), el("small", "ar-muted", c.failure_pattern));
        const depBtn = el("button", "ar-btn ar-btn-sm", "减法归档");
        depBtn.type = "button";
        depBtn.addEventListener("click", () => {
          depBtn.disabled = true;
          void fetchJSON<{ deprecated_path: string }>("/api/v1/oks/deprecate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ candidate_id: c.candidate_id, reason: "retired in workbench vault", signoff: state.reviewer || "feng" }),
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
    body.replaceChildren(cols);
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
    inbox: { title: "注意力收件箱", sub: "左队列按阻塞/待验收置顶 · 右侧一屏对齐意图、内嵌 Diff 与拍板触发快环" },
    dispatch: { title: "需求派单与流水线", sub: "绑定 UI 视觉风格与后端模块，一键生成 agy / ar-swe 隔离执行单" },
    evolution: { title: "自进化实证台", sub: "真实追踪快环卡权刷新与慢环 reflect_gepa_sim / evolve_recipe 演化效果" },
    vault: { title: "资产与模块金库", sub: "浏览 UI 定调、建表 SQL 与蓝图、以及 OKS 经验卡签字晋升或淘汰" },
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
      fetchSafe<AssetsCatalogResponse>("/api/v1/assets", { ready: false, ui_presets: [], business_modules: [], enforcers: [] }),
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
    $("ar-state-message").textContent = err instanceof Error ? err.message : "请确认 ar serve 正在运行";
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
