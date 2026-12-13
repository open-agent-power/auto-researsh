---
id: ui-08-forms-validation-and-optimistic-ux
title: 表单确定性校验、幂等提交与可回滚乐观更新
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, react, vue, html, web]
when_not_to_use: 纯只读数据看板或无写操作提交的静态文档页
tags: [forms, validation, optimistic-ui, idempotency, accessibility, ux]
code_anchors: [frontend/src/r3-console.ts, frontend/src/api.ts, DESIGN.md]
last_verified_commit: 55eabf8
provenance: React 19 useActionState/useOptimistic 实践 + DESIGN.md 幂等原 ID 恢复与防丢草稿约定
references: [https://react.dev/reference/react/useOptimistic, https://react.dev/reference/react/useActionState, https://www.w3.org/WAI/ARIA/apg/practices/names-and-descriptions/]
verified_runs: 1
updated: 2026-12-13
---

# 表单确定性校验、幂等提交与可回滚乐观更新

劣质表单有三大杀手：用户刚敲第一个字就飘红报错、双击提交发出两条脏写、乐观更新写死成功却悄悄吞掉服务端 `409 Conflict`。

## 核心规则
1. **早奖晚罚校验 + 无障碍错误绑定**：首次输入在 `blur` 或 `submit` 触发报错，纠错期间实时消红；错误控件必须挂 `aria-invalid="true"` 与 `aria-describedby="<err-id>"`，提交校验失败时自动把焦点移到首个非法输入框。
2. **稳定幂等键与单飞锁（In-Flight Guard）**：表单起草时生成 `client_request_id`（仅成功后轮换）；请求发出时按钮进入 `disabled` + `aria-busy="true"`；遇到超时/网络未知状态沿原 ID 核对，严禁换新 ID 重发或清空草稿。
3. **有界乐观更新（仅限低风险可逆操作）**：收藏/置顶/筛选标签可用 `useOptimistic` 瞬时反馈并标注待确认态，服务端失败时自动回滚至权威快照；**计费、删除、审批晋升等不可逆操作禁止乐观假成功**，必须等待服务端回执落盘。

## 正反对照
```tsx
// BAD: 每次提交换新 ID + 盲目乐观覆盖且吞错 + onChange 即刻报错
async function onSubmit(note: string) {
  setItems((prev) => [...prev, { id: crypto.randomUUID(), note }]);
  await fetch("/api/v1/notes", { method: "POST", body: JSON.stringify({ note }) }); // 失败未回滚
}

// GOOD: 稳定幂等键 + useOptimistic 自动回滚 + 无障碍错误关联
const [items, formAction, isPending] = useActionState(async (prev: Note[], fd: FormData) => {
  const res = await postNote({ requestId: draftReqId, text: String(fd.get("text") ?? "") });
  if (!res.ok) { setFieldErr("保存失败，草稿已保留，请重试"); return prev; } // 自动回滚 optimistic 视图
  rotateDraftReqId(); return [...prev, res.note];
}, initialItems);
const [viewItems, addOptimistic] = useOptimistic(items, (cur, n: Note) => [...cur, n]);
```

## 验收检查
- 连续双击提交按钮在 Network 仅产生 1 条带固定幂等键的请求；模拟服务端返回 `400/409/500` 时用户草稿 100% 保留、焦点自动落至首个 `aria-invalid="true"` 控件且乐观视图准确回滚。
