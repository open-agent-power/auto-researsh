---
id: ui-06-react-ts-component-composition
title: React 与 TypeScript 组件组合、可辨识联合与边界防腐
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, react, web]
when_not_to_use: 无组件化视图层的纯静态脚本、CLI 工具或单文件静态展示页
tags: [react, typescript, composition, discriminated-union, props, components]
code_anchors: [frontend/tsconfig.json, frontend/src/types.ts, frontend/src/r3-console.ts]
last_verified_commit: 55eabf8
provenance: React 19 官方组合范式 + TypeScript strict 契约实践
references: [https://react.dev/learn/passing-props-to-a-component, https://www.typescriptlang.org/docs/handbook/2/narrowing.html#discriminated-unions, https://react.dev/reference/react/use]
verified_runs: 1
updated: 2026-12-13
---

# React 与 TypeScript 组件组合、可辨识联合与边界防腐

AI 生成组件最常陷入“布尔 Props 爆炸 + 可选字段互斥组合地狱”，导致调用侧能拼出 `isLoading && error && data` 这类不可能状态，并把内部请求逻辑硬塞进展示组件。

## 核心规则
1. **组合插槽取代布尔开关爆炸**：单组件超过 3 个视觉/行为布尔 prop 时，立刻拆为 `children` / 命名插槽（`header`、`actions`）或复合子组件，让调用方声明结构而非传配置树。
2. **可辨识联合锁定合法状态（Discriminated Unions）**：互斥态（加载/错误/就绪、按钮/链接）必须用字面量 `kind` 标签建模，并在渲染分支用 `never` 穷尽检查，靠 `tsc --strict` 消灭非法组合。
3. **显式扩展原生属性、禁止脏透传与 `any`**：封装原生标签使用 `ComponentPropsWithoutRef<"button">`，先解构自定义字段再透传剩余原生属性；展示组件只收数据与 `onXxx` 回调，禁止内部直连 `fetch` 或原地修改 props。

## 正反对照
```tsx
// BAD: 布尔爆炸 + 非法状态可共存 + any 破口
interface CardProps { isLoading?: boolean; error?: string; data?: any[]; showFooter?: boolean; }
function RunCard({ isLoading, error, data, ...rest }: CardProps) { return <div {...rest}>{data?.length}</div>; }

// GOOD: 可辨识联合 + 插槽组合 + 精确原生属性边界
type PanelState<T> =
  | { kind: "loading" }
  | { kind: "error"; message: string; onRetry: () => void }
  | { kind: "ready"; items: readonly T[] };

interface ActionBtnProps extends Omit<React.ComponentPropsWithoutRef<"button">, "type"> {
  tone?: "primary" | "quiet";
}
function ActionBtn({ tone = "quiet", className = "", ...btn }: ActionBtnProps) {
  return <button type="button" data-tone={tone} className={`action-button ${className}`} {...btn} />;
}
```

## 验收检查
- `tsc --noEmit --strict` 零错误且新增组件零 `as any`；单组件布尔 prop `<= 3` 个，互斥状态联合体在 `switch` 具备 `const _: never = state` 穷尽兜底。
