import { el } from "./dom";

export type CsvRoles = { target: string; features: string[]; groups: string[] };
export type CsvColumns = CsvRoles & { header: string[] };

export function createPrivateCsvRoleFields() {
  const element = el("div", "local-fieldset");
  const target = el("select"), features = el("select"), groups = el("select");
  features.multiple = groups.multiple = true;
  for (const [label, control] of [["预测目标列", target], ["特征列（可多选）", features], ["分组列（可选，可多选）", groups]] as const) {
    control.setAttribute("aria-label", label);
    const item = el("label", "local-field"); item.append(el("span", "local-label", label), control); element.append(item);
  }
  let signature = "";
  return { element, update(columns?: CsvColumns) {
    element.hidden = !columns;
    for (const control of [target, features, groups]) control.disabled = !columns;
    const next = JSON.stringify(columns ?? null);
    if (signature === next) return;
    signature = next;
    for (const control of [target, features, groups]) control.replaceChildren();
    if (!columns) return;
    const empty = el("option", "", "选择预测目标"); empty.value = ""; target.append(empty);
    for (const [control, selected] of [[target, [columns.target]], [features, columns.features], [groups, columns.groups]] as const) {
      for (const name of columns.header) {
        const option = el("option", "", name); option.value = name; option.defaultSelected = selected.includes(name); control.append(option);
      }
      if (control.multiple) control.size = Math.min(5, Math.max(2, columns.header.length));
    }
  }, read(): CsvRoles {
    const selected = (control: HTMLSelectElement) => Array.from(control.selectedOptions, option => option.value);
    const roles = { target: target.value, features: selected(features), groups: selected(groups) };
    if (!roles.target || !roles.features.length) throw Error("请选择一个预测目标和至少一个特征列。");
    if (roles.features.length > 16 || roles.groups.length > 8) throw Error("本次最多可选 16 个特征列和 8 个分组列。");
    const all = [roles.target, ...roles.features, ...roles.groups];
    if (new Set(all).size !== all.length) throw Error("预测目标、特征和分组须使用不同的列。");
    return roles;
  } };
}
