---
id: ui-05-state-routing-and-render-performance
title: 前端状态单一真相源、URL 路由同步与渲染性能克制
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, react, vue, html, web]
when_not_to_use: 无交互状态的纯静态 HTML 页面
tags: [frontend, state-management, routing, performance, sse, ux]
code_anchors: [frontend/src/r3-console.ts, frontend/src/api.ts]
last_verified_commit: e332ce1
provenance: 现代前端工程实践 + frontend/src/r3-console.ts 单页控制台沉淀
references: [https://developer.mozilla.org/en-US/docs/Web/API/AbortController, https://developer.mozilla.org/en-US/docs/Web/API/EventSource, https://react.dev/learn/choosing-the-state-structure]
verified_runs: 1
updated: 2026-12-13
---

# 前端状态单一真相源、URL 路由同步与渲染性能克制

AI 写前端常把接口返回数据复制三份塞进组件本地 state、全局变量和 DOM 属性，稍微切换页签就出现“列表显示已通过、抽屉还显示待审核”的状态撕裂。

## 1. 状态与路由 4 条铁律
1. **服务端真相 + URL 导航状态分离**：业务实体数据永远以最近一次 API/SSE 返回为单一真相源，**禁止派生计算字段再存一份可变副本**；当前视图、筛选条件与选中对象 ID 同步在 URL Hash/Query，刷新和回退不丢上下文。
2. **竞态请求防串数据（Stale Response Guard）**：快速连续切换列表项或输入搜索词时，旧请求晚返回绝不能覆盖新请求结果（使用 `AbortController` 或单调递增 `requestSeq` 校验）。
3. **写后确定性回源**：执行晋升/驳回/保存后，优先用服务端返回的新快照或定点刷新列表更新视图，绝不盲目乐观写死成功却吞掉服务端 409 冲突。
4. **渲染克制**：大列表/日志流采用分页或窗口截断（如首屏最多渲染 100 条 + 按需加载），避免 SSE 每来一条事件全页销毁重建 DOM。

## 验收检查
- 快速连点切换 5 个不同对象无旧数据闪回覆盖；执行变更操作后刷新页面展示状态完全一致。
