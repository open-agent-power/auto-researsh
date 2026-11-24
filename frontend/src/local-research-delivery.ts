import { el } from "./dom";

type Obj = Record<string, unknown>;
const object = (value: unknown): Obj => value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const names: Record<string, string> = {
  "report.pdf": "下载 PDF 报告", "research-result.json": "本轮研究结果 JSON", "report.md": "Markdown", "report.json": "报告 JSON", "input.json": "复现输入",
};
const kinds: Record<string, string> = {
  action_limit: "达到行动上限，已保存阶段报告。", partial_waiting: "仍需补充证据，已保存阶段报告。",
  checkpoint: "已保存阶段报告。", completed: "研究成果报告已交付。",
};

function showFindings(container: HTMLElement, batch: Obj): void {
  const outcome = object(batch.outcome), findings = object(outcome.findings), heading = object(findings.heading);
  if (typeof heading.text === "string" && typeof heading.section === "string" && object(heading.citation).source_sha256)
    container.append(el("p", "recipe-batch-observation", "已核对的原文标题 · " + heading.text));
  const paragraphGroup = object(object(findings.grouped_zeros).paragraph_count);
  const leaders = Array.isArray(paragraphGroup.top_groups) ? paragraphGroup.top_groups.map(object) : [];
  const leader = leaders[0];
  if (leader && Array.isArray(leader.recorded_labels) && leader.recorded_labels.every(value => typeof value === "string")
      && typeof leader.count === "number" && typeof paragraphGroup.total === "number" && paragraphGroup.total > 0)
    container.append(el("p", "recipe-batch-observation", "直接段落数为零的条目中，计数居首的分组 " + leader.recorded_labels.join(" / ")
      + " 占 " + String(leader.count) + " / " + String(paragraphGroup.total) + " 条（按原表分组）。"));
  const checks = object(outcome.checks);
  for (const [key, label] of [["random_cv", "随机划分"], ["group_cv", "按组划分"]]) {
    const score = object(checks[key]);
    if (score.status === "computed" && typeof score.candidate_mae === "number" && typeof score.reference_mae === "number")
      container.append(el("p", "recipe-batch-observation", label + " · 平均绝对误差 "
        + String(Number(score.candidate_mae.toPrecision(5))) + "，训练折均值基线 " + String(Number(score.reference_mae.toPrecision(5))) + "。"));
  }
}

export function renderResearchDelivery(container: HTMLElement, receipt: Obj, activeProjectId: string): boolean {
  container.replaceChildren(); container.hidden = true;
  const delivery = object(receipt.delivery), id = receipt.request_id;
  if (typeof id !== "string" || !/^[A-Za-z0-9_.:-]{1,160}$/.test(id) || !activeProjectId
      || receipt.project_id !== activeProjectId || delivery.project_id !== activeProjectId) return false;
  const status = delivery.status;
  if (!["pending", "available", "needs_review", "unavailable"].includes(String(status))) return false;
  container.hidden = false;
  const caption = status === "available" ? kinds[String(delivery.kind)] ?? "已保存本次运行报告。"
    : status === "pending" ? "成果报告待生成。" : status === "needs_review" ? "原报告请求待核查。" : "当前报告未生成。";
  container.append(el("p", "detail-note", caption));
  showFindings(container, object(receipt.batch));
  const downloads = object(delivery.downloads), actions = el("div", "local-actions");
  for (const [file, title] of Object.entries(names)) {
    if (status !== "available" && file !== "research-result.json") continue;
    const path = "/api/local-workbench/research-delivery/" + encodeURIComponent(id) + "/" + file;
    if (downloads[file] !== path && downloads[file] !== "/api/local-workbench/research-delivery/" + id + "/" + file) continue;
    const link = el("a", "text-button", title); link.href = path; link.download = file; actions.append(link);
  }
  if (actions.childElementCount) container.append(actions);
  return delivery.resumable === true && status !== "available";
}
