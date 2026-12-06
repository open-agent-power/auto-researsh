import { Graph } from "@antv/x6";
import { $, el } from "./dom";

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

interface ConsoleState {
  health: HealthInfo | null;
  runs: RunSummary[];
  verdicts: BatchVerdict[];
  drafts: { kb: string; total_drafts: number; promotable_count: number; drafts: DraftAuditItem[] };
  wiki: { kb: string; oks_snapshot_ref: string; total_cards: number; cards: OKSCandidate[] };
  selectedRunID: string;
  signoffName: string;
}

const state: ConsoleState = {
  health: null,
  runs: [],
  verdicts: [],
  drafts: { kb: "kb/oks", total_drafts: 0, promotable_count: 0, drafts: [] },
  wiki: { kb: "kb/oks", oks_snapshot_ref: "", total_cards: 0, cards: [] },
  selectedRunID: "",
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
  if (s === "passed" || s === "keep" || s === "completed") return "accepted";
  if (s === "rollback" || s === "stop_gate_blocked") return "rejected";
  if (s === "failed" || s === "infra_error") return "failed";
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
    default: return status || "已执行";
  }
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
    const refreshBtn = el("button", "action-button primary r3-refresh-btn", "刷新数据");
    refreshBtn.setAttribute("aria-label", "刷新控制台数据");
    refreshBtn.addEventListener("click", () => {
      void reloadAll(true);
    });
    topActions.append(refreshBtn);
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
    research: "轨迹回放",
    experiments: "四维帕累托",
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
    navNote.textContent = "仅读取已落盘工件与 OKS 卡片，绝不访问仓外隐藏断言。";
  }

  const searchInput = $<HTMLInputElement>("search");
  searchInput.placeholder = "搜索运行 ID / 卡片";
  searchInput.disabled = true;
}

function renderOverview(container: HTMLElement): void {
  const heading = el("div", "page-heading");
  const headLeft = el("div");
  headLeft.append(
    el("span", "overline", "R3 HUMAN-IN-THE-LOOP CONSOLE"),
    el("h1", "", "研究控制总览"),
    el("p", "", "集中查看轨迹回放、Mode-2 四维帕累托裁决与 Mode-B OKS 知识晋升状态。")
  );
  heading.append(headLeft, el("span", "page-count mono", state.health ? state.health.oks_snapshot_ref.slice(0, 26) + "…" : ""));

  const passedCount = state.runs.filter((r) => r.status === "passed").length;
  const fallbackExcluded = state.runs.filter((r) => r.fallback_triggered).length;
  const latestVerdict = state.verdicts[0];

  const strip = el("dl", "progress-strip r3-kpi-strip");
  const addKPI = (label: string, val: string, note: string): void => {
    const box = el("div", "metric-item");
    box.append(el("dt", "", label), el("dd", "tabular", val), el("small", "", note));
    strip.append(box);
  };
  addKPI("已采集运行轨迹", String(state.runs.length), passedCount + " 通过 · " + fallbackExcluded + " 兜底已剥离");
  addKPI("四维帕累托裁决", String(state.verdicts.length), latestVerdict ? "最新：" + statusLabelText(latestVerdict.verdict) : "暂无批次裁决报告");
  addKPI("OKS 活跃知识卡", String(state.wiki.total_cards), state.drafts.promotable_count + " 张可晋升 / " + state.drafts.total_drafts + " 草稿");

  const grid = el("div", "r3-cards-grid");

  const cardData: Array<{ hash: string; pill: string; pillClass: string; title: string; desc: string; cta: string }> = [
    {
      hash: "#/research",
      pill: "VIEW 01 · X6 + SSE",
      pillClass: "sage",
      title: "树搜索与事件流回放",
      desc: "按 Stage 构建 AntV X6 节点流，并通过 EventSource SSE 实时回放 trace.jsonl、DeltaSpec 版本与意图命中率。",
      cta: "进入轨迹回放 →",
    },
    {
      hash: "#/experiments",
      pill: "VIEW 02 · MODE-2 PARETO",
      pillClass: "sand",
      title: "四维帕累托对比看板",
      desc: "展示 Delivery / Safety / Economics / Complexity 四维指标、fallback_triggered 剥离数、4 类失败归因与 McNemar p 值。",
      cta: "查看帕累托看板 →",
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
    btn.addEventListener("click", () => {
      location.hash = item.hash;
    });
    sec.append(el("div", "r3-card-footer"));
    sec.lastElementChild?.append(btn);
    grid.append(sec);
  });

  container.replaceChildren(heading, strip, grid);
}

function renderResearchReplay(container: HTMLElement): void {
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "TREE SEARCH & SSE REPLAY"),
    el("h1", "", "运行轨迹回放与 X6 状态流"),
    el("p", "", "选择任意运行包并通过 GET /api/v1/runs/{run_id}/events?stream=1 以 SSE 逐条重放执行事件。")
  );
  heading.append(left, el("span", "page-count", state.runs.length + " 条轨迹"));

  if (!state.runs.length) {
    const empty = el("div", "knowledge-empty");
    empty.append(
      el("div", "empty-symbol", "⌁"),
      el("h2", "", "runs 目录暂无轨迹"),
      el("p", "", "请先运行 ar-solve 或带 --runs-dir 启动 ar serve 以查看 SSE 回放。")
    );
    container.replaceChildren(heading, empty);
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

  const controlsRow = el("div", "r3-controls-row");
  controlsRow.append(selectLabel, select, replayBtn);
  toolbar.append(controlsRow, metaRow);

  const layout = el("div", "r3-replay-layout");

  const graphPanel = el("section", "content-section r3-graph-panel");
  const graphHead = el("div", "r3-panel-header");
  graphHead.append(el("h2", "section-title", "Stage 拓扑视图 (AntV X6)"));
  const fitBtn = el("button", "quiet-button", "适应画布");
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
  container.replaceChildren(heading, toolbar, layout);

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

function renderExperiments(container: HTMLElement): void {
  const heading = el("div", "page-heading");
  const left = el("div");
  left.append(
    el("span", "overline", "4D PARETO & ATTRIBUTION BOARD"),
    el("h1", "", "Mode-2 四维帕累托裁决看板"),
    el("p", "", "展示隔离裁判汇总后的交付、零回归安全、经济性与复杂度四维表现，及 fallback 剥离情况。")
  );
  heading.append(left, el("span", "page-count", state.verdicts.length + " 份裁决"));

  if (!state.verdicts.length) {
    const empty = el("div", "knowledge-empty");
    empty.append(
      el("div", "empty-symbol", "⚗"),
      el("h2", "", "暂未发现 batch_verdict*.json"),
      el("p", "", "运行 ar gate --out runs/batch_verdict.json 后，本页将自动展示完整四维帕累托对比与归因分布。")
    );
    container.replaceChildren(heading, empty);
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
    stack.append(card);
  });

  container.replaceChildren(heading, stack);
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
    const [health, runsResp, verdictsResp, draftsResp, wikiResp] = await Promise.all([
      fetchJSON<HealthInfo>("/api/v1/health"),
      fetchJSON<{ total: number; runs: RunSummary[] }>("/api/v1/runs"),
      fetchJSON<{ total: number; verdicts: BatchVerdict[] }>("/api/v1/verdicts"),
      fetchJSON<ConsoleState["drafts"]>("/api/v1/oks/drafts"),
      fetchJSON<ConsoleState["wiki"]>("/api/v1/oks/wiki"),
    ]);
    state.health = health;
    state.runs = runsResp.runs || [];
    state.verdicts = verdictsResp.verdicts || [];
    state.drafts = draftsResp;
    state.wiki = wikiResp;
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
