---
id: ui-02-five-state-ui-completeness
title: 前端五态完整性与表单防丢草稿手艺
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, react, vue, html, web]
when_not_to_use: 静态纯展示文档页（无异步请求与用户表单输入）
tags: [ui, ux, five-states, loading, empty-state, error-handling, forms]
code_anchors: [frontend/src/r3-console.ts, DESIGN.md]
last_verified_commit: e332ce1
provenance: 现代 Web 交互工程标准 + DESIGN.md 草稿保留条款
references: [https://www.nngroup.com/articles/empty-state-interface-design/, https://web.dev/articles/cls, https://developer.mozilla.org/en-US/docs/Web/API/AbortController]
verified_runs: 1
updated: 2026-12-13
---

# 前端五态完整性与表单防丢草稿手艺

AI 写前端最常见的半成品病是“只写了数据刚好齐全时的 Normal 态”，一上线遇到慢接口、空库或 500 报错直接白屏或吞掉用户输入。任何数据视图与操作表单必须默认交付完整五态：

## 1. 五态硬标准
1. **Loading 态（加载中）**：
   - 禁止全屏转圈阻断页面导航；使用与最终布局同高度的**骨架屏（Skeleton）**防布局抖动（CLS）；
   - 局部提交按钮进入 `disabled + "提交中..."`，防止双击重复发请求。
2. **Empty 态（真实空数据）**：
   - 严禁往空表里填假 `0`、假折线或占位 Demo 卡片（违反认知诚实）；
   - 空态明确说明“为什么是空的 + 下一步可执行动作”（例如：`尚无演进记录：运行一次验证流后自动生成` + 引导入口）。
3. **Normal 态（正常展示）**：主信息一眼可读，次要元数据折叠进抽屉或二级展开区。
4. **Error 态（可恢复错误）**：
   - 明确展示**人话原因 + 重试按钮**（绝不把原始 `TypeError: Cannot read properties of undefined` 甩给用户，也不静默白屏）。
5. **Partial Failure 态（局部失败降级）**：
   - 仪表盘 4 个模块里如果只有 1 个接口挂了，其余 3 个正常渲染，挂掉的卡片单独显示「加载失败 · 点击重试」，绝不拖垮整页。

## 2. 表单与切换页防丢草稿铁律
- 请求失败、校验不通过或切换 Tab 页时，**必须保留用户已输入的全部草稿内容与选项**，绝不因重新渲染清空表单；
- 写操作必须携带幂等 `request_id` 或禁用提交按钮直至收到回执。

## 正反对照
```ts
// BAD: 接口一报错整页崩溃，且提交失败直接 reset 表单
const data = await fetchJSON("/api/v1/runs");
renderAll(data.runs);

// GOOD: 局部容错 + 明确空态 + 提交失败保留草稿
try {
  setLoading(panel, true);
  const res = await fetchJSON<RunsResp>("/api/v1/runs");
  if (!res.runs?.length) return renderEmpty(panel, "暂无运行记录，执行首次任务后显示。");
  renderRuns(panel, res.runs);
} catch (err) {
  renderRecoverableError(panel, "运行列表加载失败，请检查本地服务是否已启动。", () => loadRuns());
} finally {
  setLoading(panel, false);
}
```

## 验收检查
- 断网/空目录/接口返回 500 三种场景均能优雅展示对应态；表单提交失败后输入内容 100% 保留。
