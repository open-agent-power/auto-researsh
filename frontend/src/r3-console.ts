import { Graph } from "@antv/x6";
import { $, date, el } from "./dom";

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
  created_at: string;
}

interface DispatchRecord {
  plan: DispatchPlan;
  proof?: ProofBundle;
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
  drafts: { kb: "kb/oks", total_drafts: 0, promotable_count: 0, drafts: [] },
  wiki: { kb: "kb/oks", oks_snapshot_ref: "", total_cards: 0, cards: [] },
  selectedRunID: "",
  selectedDispatchID: "",
  perspective: "product",
  signoffName: "feng",
};

let activeGraph: Graph | null = null;
let activeEventSource: EventSource | null = null;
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

    const refreshBtn = el("button", "action-button primary r3-refresh-btn", "刷新数据");
    refreshBtn.type = "button";
    refreshBtn.setAttribute("aria-label", "刷新控制台数据");
    refreshBtn.addEventListener("click", () => {
      void reloadAll(true);
    });
    topActions.append(switchWrap, refreshBtn);
  }

  const navTitle = $("nav-project-title");
  navTitle.textContent = "R3 轻量人机决策台";
  const topTitle = $("project-title");
  topTitle.textContent = "Auto Research · Go Control Plane (R3)";
  const topLabel = $("project-label");
  topLabel.textContent = "控制面实时看板";

  const statusNode = document.querySelector<HTMLElement>(".topbar-status");
  if (statusNode) {
    statusNode.replaceChildren(el("span", "status-dot"), document.createTextNode("ar serve 已连接"), el("span", "topbar-status-extra", " · R3 决策视图"));
  }

  const navLabels: Record<string, string> = {
    overview: "控制总览",
    research: "调度与轨迹",
    experiments: "帕累托与演进",
    knowledge: "OKS 审批",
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

function renderOverview(container: HTMLElement): void {
  const isArch = state.perspective === "architecture";
  const heading = el("div", "page-heading");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", isArch ? "R3 CONTROL PLANE · ARCHITECTURE VIEW" : "R3 HUMAN-IN-THE-LOOP CONSOLE"),
    el("h1", "", "研究与 SWE 控制总览"),
    el("p", "", isArch
      ? "技术架构视角：展示调度路径白名单、SWE Craft Vault 资产注入、门禁命令与完整快照元数据。"
      : "产品体验视角：聚焦任务交付结论、四道门禁实证灯、演进因果摘要与 Mode-B OKS 知识审批。")
  );
  heading.append(headLeft, el("span", "page-count mono", state.health ? state.health.oks_snapshot_ref.slice(0, 26) + "…" : ""));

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
    "调度单与运行轨迹",
    String(state.dispatches.length) + " / " + String(state.runs.length),
    deliveredDispatches + " 交付调度 · " + passedRuns + " 通过轨迹 · " + fallbackExcluded + " 兜底已剥离"
  );
  addKPI(
    "演进记录与帕累托裁决",
    String(state.evolution.length) + " / " + String(state.verdicts.length),
    latestVerdict ? "最新裁决：" + statusLabelText(latestVerdict.verdict) : (state.evolution.length ? "已有实测演进记录，暂无批次裁决" : "暂无演进与批次裁决")
  );
  addKPI(
    "OKS 活跃知识卡",
    String(state.wiki.total_cards),
    state.drafts.promotable_count + " 张可晋升 / " + state.drafts.total_drafts + " 草稿"
  );

  const grid = el("div", "r3-cards-grid");

  const cardData: Array<{ hash: string; pill: string; pillClass: string; title: string; desc: string; cta: string }> = [
    {
      hash: "#/research",
      pill: "VIEW 01 · DISPATCH & X6 SSE",
      pillClass: "sage",
      title: "任务调度、四道门禁灯与轨迹回放",
      desc: "查看 L1/L2/L3 风险分级、L1 短路快车道、纵向切片工单与真实门禁灯，并配合 AntV X6 与 SSE 回放执行轨迹。",
      cta: "进入调度与轨迹 →",
    },
    {
      hash: "#/experiments",
      pill: "VIEW 02 · EVOLUTION & 4D PARETO",
      pillClass: "sand",
      title: "演进因果时间线与四维帕累托",
      desc: "追溯 evolution.jsonl 触发源、门禁通过比与人工修订差值，并对比 Delivery / Safety / Economics / Complexity 四维裁决。",
      cta: "查看演进与帕累托 →",
    },
    {
      hash: "#/knowledge",
      pill: "VIEW 03 · MODE-B GOVERNANCE",
      pillClass: "lavender",
      title: "Mode-B OKS 审批与减法台",
      desc: "审核 drafts/ 过拟合自检结果并签字晋升至 wiki/，或对失效/冲突卡片执行 Deprecate 减法归档。",
      cta: "打开审批台 →",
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

  const nodes: HTMLElement[] = [heading, strip, grid];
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
    el("span", "overline", "EVOLUTION TIMELINE & 4D PARETO BOARD"),
    el("h1", "", "演进因果时间线与四维帕累托裁决"),
    el("p", "", isArch
      ? "技术架构视角：核对 evolution.jsonl 证据路径、注入资产 ID、治理策略哈希与四维帕累托指标。"
      : "产品体验视角：按因果时间线追踪交付门禁与修订摘要，并对比隔离裁判生成的四维帕累托裁决。")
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

function renderKnowledgeApproval(container: HTMLElement): void {
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "MODE-B OKS GOVERNANCE & SUBTRACTION"),
    el("h1", "", "Mode-B 知识审批与减法台"),
    el("p", "", "仅对通过过拟合检查（overfit_check_passed: true）的草稿开放人工签字晋升；失效卡支持直接归档减法。")
  );
  heading.append(left, el("span", "page-count", state.drafts.promotable_count + " 张可晋升 / " + state.wiki.total_cards + " 活跃"));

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
  container.replaceChildren(heading, signoffBar, twoCol);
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
    const [health, runsResp, verdictsResp, draftsResp, wikiResp, dispatchRes, evolutionRes] = await Promise.all([
      fetchJSON<HealthInfo>("/api/v1/health"),
      fetchJSON<{ total: number; runs: RunSummary[] }>("/api/v1/runs"),
      fetchJSON<{ total: number; verdicts: BatchVerdict[] }>("/api/v1/verdicts"),
      fetchJSON<ConsoleState["drafts"]>("/api/v1/oks/drafts"),
      fetchJSON<ConsoleState["wiki"]>("/api/v1/oks/wiki"),
      fetchOptionalJSON<{ total: number; dispatches?: DispatchRecord[] }>("/api/v1/dispatch", { total: 0, dispatches: [] }),
      fetchOptionalJSON<{ total: number; entries?: EvolutionEntry[] }>("/api/v1/evolution", { total: 0, entries: [] }),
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
    pageState.hidden = true;
    content.hidden = false;
    renderPageR3();
    if (showNotice) showToast("已刷新 R3 控制面实时数据。");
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
