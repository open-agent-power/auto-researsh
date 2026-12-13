---
id: ui-09-high-density-tables-filtering-and-pagination
title: 高密度数据表、可复现筛选与服务端分页规范
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, react, vue, web]
when_not_to_use: 少于 5 条记录的简单键值对摘要或视觉卡片展示流
tags: [table, pagination, filtering, sorting, virtualization, high-density]
code_anchors: [frontend/src/styles.css, frontend/src/r3-console.ts, DESIGN.md]
last_verified_commit: 55eabf8
provenance: 高密度工程工作台表格实践 + DESIGN.md 实验中心表格规范
references: [https://www.w3.org/WAI/ARIA/apg/patterns/table/, https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric, https://developer.mozilla.org/en-US/docs/Web/API/URLSearchParams]
verified_runs: 1
updated: 2026-12-13
---

# 高密度数据表、可复现筛选与服务端分页规范

实验台、日志表和评测列表信息密度高，常见灾难是一次把 5000 行全塞进 DOM 卡死页面、数字居中对齐导致小数点乱跳、以及在第 4 页切筛选条件后页码未重置造成“假空表”。

## 核心规则
1. **列对齐与扫描节奏**：文本列左对齐，数值/延迟/费用列一律右对齐并开启 `font-variant-numeric: tabular-nums`；使用 `position: sticky; top: 0` 冻结表头，长 ID/路径用等宽字体 + 单行截断并附完整 `title`，行高固定（`40–48px`）防止滚动跳动。
2. **筛选/排序/分页全量 URL 化与页码归零**：查询词、状态过滤、`sort=wall_clock_s:desc` 和 `cursor`/`page` 统一序列化进 `URLSearchParams`，保证链接可分享、刷新不丢上下文；**变更任意筛选条件必须重置 `page=1`（清空 cursor）**，且空筛选结果必须区分“库真为空”与“筛选无命中（附一键清空筛选）”。
3. **服务端分页与 DOM 行数封顶**：超 100 行数据默认服务端分页（动态流优先 keyset cursor 防跳行重复）；单屏挂载 `<tr>` 封顶 `<= 100` 行，超大只读流采用虚拟滚动并维护 `aria-rowcount` / `aria-sort`。

## 正反对照
```ts
// BAD: 改筛选不重置页码 + 全量 DOM 渲染 + 丢失 URL 状态
function onStatusChange(status: string) { state.status = status; renderAllRows(all5000Rows); }

// GOOD: 筛选变更重置分页 + URL 单一驱动 + 语义排序与等宽数字列
function updateQuery(patch: Partial<TableQuery>, resetPage = true) {
  const next = new URLSearchParams(location.search);
  for (const [k, v] of Object.entries(patch)) v ? next.set(k, String(v)) : next.delete(k);
  if (resetPage) { next.set("page", "1"); next.delete("cursor"); }
  history.replaceState(null, "", `?${next.toString()}`);
  return fetchPage(next); // 服务端限流 page_size <= 50
}
// 表头: <th scope="col" aria-sort="descending">耗时 (s)</th>
// 单元格: <td class="tabular" style="text-align:right">1.42</td>
```

## 验收检查
- 2000 条记录压测下同屏 DOM `<tr>` `<= 100`；在第 3 页切换筛选条件自动归零至第 1 页且刷新后筛选/排序 100% 复现；`390×844` 视口由 `.table-scroll` 局部横滚，整页 `scrollWidth <= clientWidth`。
