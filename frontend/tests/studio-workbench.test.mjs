import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { build } from "esbuild";

class FakeNode {
  constructor(tag, ns = "") {
    this.tagName = tag.toUpperCase();
    this.ns = ns;
    this.children = [];
    this.attrs = {};
    this.className = "";
    this._text = "";
    this.href = "";
    this.target = "";
    this.rel = "";
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
  }
  getAttribute(k) {
    return this.attrs[k];
  }
  set textContent(v) {
    this._text = String(v);
  }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  get childElementCount() {
    return this.children.filter((c) => typeof c !== "string").length;
  }
  append(...nodes) {
    for (const n of nodes) {
      if (typeof n === "string") {
        const t = new FakeNode("#text");
        t.textContent = n;
        this.children.push(t);
      } else {
        this.children.push(n);
      }
    }
  }
  appendChild(node) {
    this.children.push(node);
    return node;
  }
}

globalThis.document = {
  createElement: (tag) => new FakeNode(tag),
  createElementNS: (ns, tag) => new FakeNode(tag, ns),
  createTextNode: (text) => {
    const n = new FakeNode("#text");
    n.textContent = text;
    return n;
  },
};

async function importTS(entry) {
  const res = await build({
    entryPoints: [entry],
    bundle: true,
    write: false,
    platform: "node",
    format: "esm",
  });
  const url = "data:text/javascript;base64," + Buffer.from(res.outputFiles[0].contents).toString("base64");
  return import(url);
}

const helpers = await importTS("src/workbench-helpers.ts");
const icons = await importTS("src/icons.ts");
const md = await importTS("src/markdown.ts");

// 1. Dual theme & feedback note formatting
assert.equal(helpers.normalizeTheme("dark"), "dark");
assert.equal(helpers.normalizeTheme("light"), "light");
assert.equal(helpers.normalizeTheme(null), "light");
assert.equal(helpers.formatFeedbackNotes(["审美不够精致", "布局拥挤"], "顶部间距太窄"), "[审美不够精致 · 布局拥挤] 顶部间距太窄");
assert.equal(helpers.formatFeedbackNotes(["逻辑问题"], ""), "[逻辑问题]");
assert.equal(helpers.formatFeedbackNotes([], "需要支持快捷键"), "需要支持快捷键");
assert.equal(helpers.isSafeColor("#F8F7F4"), true);
assert.equal(helpers.isSafeColor("red; background:url(x)"), false);

// 2. Preset skeleton palette derivation (light & dark presets)
const lightPal = helpers.extractPresetPalette(["#F8F7F4", "#FFFFFF", "#047857", "#B45309"]);
assert.equal(lightPal.isDark, false);
assert.equal(lightPal.canvas, "#F8F7F4");
assert.equal(lightPal.accent, "#047857");
const darkPal = helpers.extractPresetPalette(["#0B0C0F", "#13151A", "#34D399"]);
assert.equal(darkPal.isDark, true);
assert.equal(darkPal.surface, "#13151A");

// 3. Visual health defensive extraction (screenshots vs degraded_static_audit vs skipped_non_ui)
assert.equal(helpers.extractVisualHealth(null), null);
const degraded = helpers.extractVisualHealth({
  available_artifacts: [],
  visual_health: {
    status: "degraded_static_audit",
    summary: "No headless browser detected; static bundle verified",
    dom_health: { checks_passed: 4, checks_total: 4, console_errors: 0, non_empty_root: true },
  },
});
assert.equal(degraded.status, "degraded_static_audit");
assert.equal(degraded.metrics.length, 3);

// 4. Benchmarks defensive extraction (missing/empty vs real Exp-1 + Exp-3)
assert.equal(helpers.extractBenchmarksData(null).ready, false);
assert.equal(helpers.extractBenchmarksData({ ready: false }).ready, false);
const bench = helpers.extractBenchmarksData({
  generated_at: "2026-12-14T13:00:00Z",
  exp1: {
    vault_catch_rate: 0.95,
    baseline_catch_rate: 0.25,
    mcnemar_p: 0.0002,
    bootstrap_ci_95: [0.55, 0.85],
  },
  exp3: {
    false_recall_rate: 0.031,
    total_queries: 32,
    blamed_suppression_rate: 1.0,
  },
});
assert.equal(bench.ready, true);
assert.equal(bench.exp1.primaryMetric, "95.0%");
assert.match(bench.exp1.statsText, /McNemar p = 0\.0002/);
assert.equal(bench.exp3.primaryMetric, "3.1%");
assert.match(bench.exp3.statsText, /32 条跨栈难负例查询/);

// 5. Human summary defensive extraction
const hsStr = helpers.extractHumanSummary({ human_summary: "学会了避免 CSS transition: all" });
assert.equal(hsStr.headline, "学会了避免 CSS transition: all");
const hsObj = helpers.extractHumanSummary({
  human_summary: { headline: "本轮完成 4 项复盘", learned: ["优先双主题 token"], avoided: ["卡片嵌套"], gains: "通过率提升" },
});
assert.equal(hsObj.learned.length, 1);
assert.equal(hsObj.avoided.length, 1);

// 6. 16px SVG icons (stroke-width 1.75, zero emoji)
for (const name of ["inbox", "sparkles", "trending-up", "layers", "check", "message-square", "rotate-ccw", "sun", "moon", "sliders", "columns", "maximize"]) {
  const svg = icons.svgIcon(name);
  assert.equal(svg.tagName, "SVG");
  assert.equal(svg.getAttribute("width"), "16");
  assert.equal(svg.getAttribute("stroke-width"), "1.75");
  assert.ok(svg.children.length > 0, `icon ${name} must have geometry`);
}

// 7. XSS-safe Markdown drawer renderer
const docNode = md.renderMarkdownDocument("---\nid: ui-01\nstatus: verified\n---\n# 标题\n\n正文 **加粗** 和 `code` 与 [危险](javascript:alert(1)) 和 [安全](https://example.com)\n\n```ts\nconst x = 1;\n```\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n");
assert.match(docNode.textContent, /标题/);
assert.match(docNode.textContent, /加粗/);
assert.match(docNode.textContent, /const x = 1/);
assert.doesNotMatch(JSON.stringify(docNode), /javascript:alert/);

// 8. Shell contract & Policy-as-Code verification on index.html and styles.css
const html = readFileSync("index.html", "utf8");
assert.ok(html.includes("<body>"), "index.html must keep bare <body> for Go server injection");
assert.ok(!html.includes("ar-sidebar-tree"), "sidebar must not render duplicate task list");
assert.ok(!html.includes("ar-kpi-grid"), "top KPI white boxes must be removed");
assert.ok(html.includes("ar-status-ribbon"), "40px status ribbon must exist");
assert.ok(html.includes("ar-sidebar-backdrop"), "mobile sidebar backdrop must exist");

const css = readFileSync("src/styles.css", "utf8");
assert.ok(css.includes('[data-theme="dark"]'), "Obsidian Pro dark theme selector must exist");
assert.ok(!/#7c3aed/i.test(css), "forbidden color must not exist in styles.css");
assert.ok(!/transition\s*:\s*all\b/i.test(css), "forbidden transition: all must not exist in styles.css");
assert.match(css, /\.ar-evo-3col\s*>\s*\*/, "evolution grid children must enforce min-width: 0");
assert.match(css, /\.ar-evo-3col\s+\.ar-pill[\s\S]*overflow-wrap:\s*anywhere/, "long evolution pills must wrap safely");
assert.match(css, /\.ar-lightbox-bar\s+\.ar-btn/, "lightbox bar buttons must define explicit high-contrast styling");
assert.match(css, /\.ar-theme-toggle:hover\s*\{[^}]*var\(--ar-surface-hover\)[^}]*var\(--ar-ink\)/, "theme toggle hover must use semantic surface-hover & ink vars");
assert.match(css, /\[data-theme="dark"\]\s+\.ar-seg-btn\.active[\s\S]*var\(--ar-surface-hover\)[\s\S]*var\(--ar-hairline-strong\)/, "dark theme segmented active button must have crisp elevated contrast");
assert.match(css, /@media\s*\(max-width:\s*820px\)[\s\S]*is-mobile-drawer-open[\s\S]*\.ar-sidebar-backdrop\.open[\s\S]*\.ar-status-ribbon\s*\{[^}]*flex-wrap:\s*wrap/, "mobile breakpoint must collapse sidebar into drawer with backdrop and wrap status ribbon");

// 9. Exact backend contract alignment (VisualHealthReport, EvolutionHumanSummary, benchmark_swe_evolution.py)
const realVH = helpers.extractVisualHealth({
  available_artifacts: ["visual_health.json"],
  visual_health: {
    status: "degraded_static_audit",
    capture_mode: "static_audit",
    reason: "headless Chromium/Playwright unavailable; static audit passed",
    checks: ["html_non_empty", "root_mount_present", "asset_refs_valid"],
    errors: [],
    dom_metrics: {
      non_empty_body: true,
      root_mount_present: true,
      asset_refs_valid: true,
      console_error_count: 0,
    },
    passed: true,
  },
});
assert.equal(realVH.status, "degraded_static_audit");
assert.equal(realVH.summary, "headless Chromium/Playwright unavailable; static audit passed");
assert.ok(realVH.metrics.some((m) => m.label === "结构体检" && m.value === "3/3"));
assert.ok(realVH.metrics.some((m) => m.label === "资源引用" && m.value === "完整"));

const realBench = helpers.extractBenchmarksData({
  ready: true,
  generated_at: "2026-12-14T13:12:00Z",
  exp1: {
    name: "Exp-1: SWE Vault + Policy-as-Code Enforcer vs Bare Baseline",
    n_tasks: 20,
    baseline_interception_rate: 0.1,
    candidate_interception_rate: 1.0,
    mcnemar_exact_p_value: 0.000008,
    pass_rate_delta_bootstrap_ci: { mean_delta: 0.9, ci_low: 0.75, ci_high: 1.0 },
  },
  exp3: {
    name: "Exp-3: Cross-Stack Hard Negatives, Broken Anchor & Blamed Card Anti-Pollution",
    total_queries: 36,
    false_recall_rate: 0.0,
    broken_anchor_detection_rate: 1.0,
    blamed_demotion_rate: 1.0,
  },
});
assert.equal(realBench.ready, true);
assert.equal(realBench.exp1.primaryMetric, "100.0%");
assert.equal(realBench.exp1.baselineMetric, "裸基线 10.0%");
assert.match(realBench.exp1.statsText, /McNemar p = 0\.000008/);
assert.match(realBench.exp1.statsText, /95% CI \[75\.0%, 100\.0%\]/);
assert.equal(realBench.exp3.primaryMetric, "0.0%");
assert.match(realBench.exp3.statsText, /36 条跨栈难负例查询/);
assert.match(realBench.exp3.statsText, /打回防污染 100\.0%/);

const realHS = helpers.extractHumanSummary({
  human_summary: {
    headline: "复盘 4 次修改并产出 2 个候选",
    learned_items: ["优先使用 SQLite WAL"],
    eliminated_items: ["淘汰旧规则"],
    metrics_summary: "适应度从 0.5000 提升至 0.8500",
  },
});
assert.equal(realHS.learned[0], "优先使用 SQLite WAL");
assert.equal(realHS.avoided[0], "淘汰旧规则");
assert.equal(realHS.gains, "适应度从 0.5000 提升至 0.8500");

console.log("studio workbench UI: themes, icons, markdown, split-slider helpers, benchmarks & policy checks passed");
