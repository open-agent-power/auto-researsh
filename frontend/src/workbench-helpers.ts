export type StudioTheme = "light" | "dark";

export const FEEDBACK_TAGS = [
  "审美不够精致",
  "布局拥挤",
  "交互不顺手",
  "逻辑问题",
] as const;

export interface VisualHealthData {
  status: string;
  mode: string;
  summary: string;
  passed?: boolean;
  beforePath?: string;
  afterPath?: string;
  singlePath?: string;
  metrics: Array<{ label: string; value: string }>;
}

export interface BenchmarkExpSummary {
  ready: boolean;
  label: string;
  title: string;
  primaryMetric: string;
  baselineMetric: string;
  statsText: string;
  detail: string;
}

export interface BenchmarksViewData {
  ready: boolean;
  generatedAt: string;
  exp1: BenchmarkExpSummary | null;
  exp3: BenchmarkExpSummary | null;
  rawPath: string;
}

export interface PresetSkeletonColors {
  canvas: string;
  surface: string;
  subtle: string;
  accent: string;
  accentSoft: string;
  ink: string;
  isDark: boolean;
}

export function isSafeColor(raw: string): boolean {
  return /^#[0-9a-fA-F]{3,8}$/.test(raw.trim());
}

export function normalizeTheme(raw: string | null | undefined): StudioTheme {
  return raw === "dark" ? "dark" : "light";
}

export function formatFeedbackNotes(tags: string[], note: string): string {
  const cleanTags = tags.map((t) => t.trim()).filter(Boolean);
  const cleanNote = note.trim();
  if (cleanTags.length && cleanNote) {
    return "[" + cleanTags.join(" · ") + "] " + cleanNote;
  }
  if (cleanTags.length) {
    return "[" + cleanTags.join(" · ") + "]";
  }
  return cleanNote;
}

function isDarkHex(hex: string): boolean {
  const h = hex.replace("#", "").trim();
  if (h.length !== 3 && h.length !== 6) return false;
  const full = h.length === 3 ? h[0] + h[0] + h[1] + h[1] + h[2] + h[2] : h;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return luma < 110;
}

export function extractPresetPalette(swatches: string[] | undefined): PresetSkeletonColors {
  const safe = (swatches || []).filter(isSafeColor);
  const canvas = safe[0] || "#F8F7F4";
  const surface = safe[1] || (isDarkHex(canvas) ? "#161922" : "#FFFFFF");
  const accent = safe[2] || "#047857";
  const accentSoft = safe[3] || safe[2] || "#B45309";
  const isDark = isDarkHex(canvas);
  return {
    canvas,
    surface,
    subtle: isDark ? "#20242F" : "#EDEBE6",
    accent,
    accentSoft,
    ink: isDark ? "#E5E7EB" : "#111827",
    isDark,
  };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function pickString(obj: Record<string, unknown> | null, ...keys: string[]): string {
  if (!obj) return "";
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim() !== "") return v.trim();
  }
  return "";
}

function pickNumber(obj: Record<string, unknown> | null, ...keys: string[]): number | null {
  if (!obj) return null;
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "number" && Number.isFinite(v)) return v;
  }
  return null;
}

export function extractVisualHealth(record: unknown): VisualHealthData | null {
  const rec = asRecord(record);
  if (!rec) return null;
  const proof = asRecord(rec.proof);
  const rawVH = asRecord(rec.visual_health) || asRecord(proof?.visual_health);
  const avail = Array.isArray(rec.available_artifacts)
    ? rec.available_artifacts.filter((x): x is string => typeof x === "string")
    : [];

  const status = pickString(rawVH, "status", "mode", "verdict");
  const summary = pickString(rawVH, "reason", "summary", "message", "detail");
  const mode = pickString(rawVH, "capture_mode", "mode", "engine");
  const passed = typeof rawVH?.passed === "boolean" ? rawVH.passed : undefined;

  const metrics: Array<{ label: string; value: string }> = [];
  if (rawVH) {
    const dom = asRecord(rawVH.dom_metrics) || asRecord(rawVH.dom_health) || asRecord(rawVH.metrics) || rawVH;
    const checksTotal = pickNumber(dom, "checks_total", "total_checks");
    const checksPassed = pickNumber(dom, "checks_passed", "passed_checks");
    if (checksTotal !== null && checksPassed !== null) {
      metrics.push({ label: "结构体检", value: String(checksPassed) + "/" + String(checksTotal) });
    } else if (Array.isArray(rawVH.checks)) {
      const okCount = rawVH.checks.length;
      const errCount = Array.isArray(rawVH.errors) ? rawVH.errors.length : 0;
      if (okCount + errCount > 0) {
        metrics.push({ label: "结构体检", value: String(okCount) + "/" + String(okCount + errCount) });
      }
    }
    const consoleErrors = pickNumber(dom, "console_error_count", "console_errors", "error_count");
    if (consoleErrors !== null) {
      metrics.push({ label: "控制台报错", value: String(consoleErrors) });
    }
    const nonEmpty = typeof dom.non_empty_root === "boolean"
      ? dom.non_empty_root
      : (typeof dom.non_empty_body === "boolean" ? dom.non_empty_body : dom.root_mount_present);
    if (typeof nonEmpty === "boolean") {
      metrics.push({ label: "首屏挂载", value: nonEmpty ? "正常" : "空白风险" });
    }
    if (typeof dom.asset_refs_valid === "boolean") {
      metrics.push({ label: "资源引用", value: dom.asset_refs_valid ? "完整" : "有断链" });
    }
  }

  const hasBefore = avail.includes("before_proof.png");
  const hasAfter = avail.includes("after_proof.png");
  const hasSingle = avail.includes("visual_proof.png");

  if (!rawVH && !hasBefore && !hasAfter && !hasSingle) {
    return null;
  }

  return {
    status: status || (hasAfter || hasSingle ? "visual_captured" : "checked"),
    mode: mode || (status === "degraded_static_audit" ? "static_audit" : "browser_proof"),
    summary,
    passed,
    beforePath: hasBefore ? "before_proof.png" : undefined,
    afterPath: hasAfter ? "after_proof.png" : undefined,
    singlePath: hasSingle ? "visual_proof.png" : undefined,
    metrics,
  };
}

export function extractHumanSummary(cycle: unknown): { headline: string; learned: string[]; avoided: string[]; gains: string } {
  const obj = asRecord(cycle);
  if (!obj) {
    return { headline: "暂无自进化复盘记录", learned: [], avoided: [], gains: "" };
  }
  const hs = obj.human_summary;
  if (typeof hs === "string" && hs.trim()) {
    return { headline: hs.trim(), learned: [], avoided: [], gains: "" };
  }
  const hsObj = asRecord(hs);
  if (hsObj) {
    const headline = pickString(hsObj, "summary", "headline", "title", "learned_summary") || "已完成新一轮真实任务复盘";
    const rawLearned = Array.isArray(hsObj.learned) ? hsObj.learned : hsObj.learned_items;
    const rawAvoided = Array.isArray(hsObj.avoided) ? hsObj.avoided : hsObj.eliminated_items;
    const learned = Array.isArray(rawLearned) ? rawLearned.filter((x): x is string => typeof x === "string") : [];
    const avoided = Array.isArray(rawAvoided) ? rawAvoided.filter((x): x is string => typeof x === "string") : [];
    const gains = pickString(hsObj, "gains", "metrics_summary", "improvement", "delta");
    return { headline, learned, avoided, gains };
  }
  const runs = pickNumber(obj, "runs_analyzed") ?? 0;
  const cand = pickNumber(obj, "evolved_candidates") ?? 0;
  const drafts = pickNumber(obj, "drafts_emitted") ?? 0;
  return {
    headline: "已复盘 " + String(runs) + " 次真实修改记录，提炼出 " + String(cand) + " 套优化候选流程" + (drafts > 0 ? "（含 " + String(drafts) + " 条新规则草稿）" : "") + "。",
    learned: [],
    avoided: [],
    gains: "",
  };
}

function fmtPct(v: number | null): string {
  if (v === null) return "—";
  const pct = v <= 1 && v >= 0 ? v * 100 : v;
  return pct.toFixed(1) + "%";
}

export function extractBenchmarksData(raw: unknown): BenchmarksViewData {
  const root = asRecord(raw);
  if (!root || root.ready === false) {
    return { ready: false, generatedAt: "", exp1: null, exp3: null, rawPath: "" };
  }

  const generatedAt = pickString(root, "generated_at", "recorded_at", "created_at");
  const rawPath = pickString(root, "report_rel_path", "path");

  const exp1Obj = asRecord(root.exp1) || asRecord(root.exp_1) || asRecord(asRecord(root.experiments)?.exp1);
  const exp3Obj = asRecord(root.exp3) || asRecord(root.exp_3) || asRecord(asRecord(root.experiments)?.exp3);

  let exp1: BenchmarkExpSummary | null = null;
  if (exp1Obj) {
    const vaultRate = pickNumber(exp1Obj, "candidate_interception_rate", "vault_catch_rate", "treatment_rate", "with_vault_rate", "treatment_pass_rate");
    const baseRate = pickNumber(exp1Obj, "baseline_interception_rate", "baseline_catch_rate", "baseline_rate", "bare_rate", "baseline_pass_rate");
    const pVal = pickNumber(exp1Obj, "mcnemar_exact_p_value", "mcnemar_p", "p_value");
    const ciArr = Array.isArray(exp1Obj.bootstrap_ci_95) ? exp1Obj.bootstrap_ci_95.filter((n): n is number => typeof n === "number") : [];
    const ciObj = asRecord(exp1Obj.pass_rate_delta_bootstrap_ci);
    const ciLow = ciArr.length === 2 ? ciArr[0] : pickNumber(ciObj, "ci_low");
    const ciHigh = ciArr.length === 2 ? ciArr[1] : pickNumber(ciObj, "ci_high");
    const nTasks = pickNumber(exp1Obj, "n_tasks");
    const statParts: string[] = [];
    if (nTasks !== null) statParts.push(String(nTasks) + " 组配对缺陷样本");
    if (pVal !== null) statParts.push("McNemar p = " + pVal.toFixed(6).replace(/0+$/, "").replace(/\.$/, ""));
    if (ciLow !== null && ciHigh !== null) statParts.push("95% CI [" + fmtPct(ciLow) + ", " + fmtPct(ciHigh) + "]");
    exp1 = {
      ready: true,
      label: "EXP-1 · 门禁与手艺库拦截对比",
      title: pickString(exp1Obj, "title", "name") || "SWE Vault + Enforcer vs 裸基线缺陷拦截",
      primaryMetric: fmtPct(vaultRate),
      baselineMetric: "裸基线 " + fmtPct(baseRate),
      statsText: statParts.join(" · ") || pickString(exp1Obj, "verdict", "status") || "配对样本已核验",
      detail: pickString(exp1Obj, "summary", "human_summary") || "启用手艺资产与 Policy-as-Code 门禁后的配对缺陷拦截实测。",
    };
  }

  let exp3: BenchmarkExpSummary | null = null;
  if (exp3Obj) {
    const falseRecall = pickNumber(exp3Obj, "false_recall_rate", "hard_negative_false_recall_rate", "misrecall_rate");
    const suppressRate = pickNumber(exp3Obj, "blamed_demotion_rate", "blamed_suppression_rate", "suppression_rate", "demotion_rate");
    const totalQ = pickNumber(exp3Obj, "total_queries", "queries_count", "sample_count");
    const anchorHits = pickNumber(exp3Obj, "broken_anchor_detection_rate", "anchor_check_rate");
    const statParts: string[] = [];
    if (totalQ !== null) statParts.push(String(totalQ) + " 条跨栈难负例查询");
    if (suppressRate !== null) statParts.push("打回防污染 " + fmtPct(suppressRate));
    if (anchorHits !== null) statParts.push("断锚检出 " + fmtPct(anchorHits));
    exp3 = {
      ready: true,
      label: "EXP-3 · 跨栈抗误召回与防污染",
      title: pickString(exp3Obj, "title", "name") || "难负例误召回率与打回降权实测",
      primaryMetric: fmtPct(falseRecall),
      baselineMetric: "阈值 ≤ 5.0%",
      statsText: statParts.join(" · ") || "抗污染回归已验证",
      detail: pickString(exp3Obj, "summary", "human_summary") || "验证跨技术栈检索不误召回、打回经验卡 100% 降权与断锚识别。",
    };
  }

  return {
    ready: Boolean(exp1 || exp3),
    generatedAt,
    exp1,
    exp3,
    rawPath,
  };
}
