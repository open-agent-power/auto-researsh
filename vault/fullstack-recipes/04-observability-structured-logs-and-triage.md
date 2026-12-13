---
id: fullstack-04-observability-structured-logs-and-triage
title: 结构化可观测日志、关联追踪 ID 与故障自动分诊
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, python, typescript, backend, ops]
when_not_to_use: 一次性打印几行调试结果即销毁的临时草稿脚本
tags: [observability, logging, tracing, triage, incident, sentry]
code_anchors: [internal/store/store.go, internal/domain/domain.go, internal/api/server.go]
last_verified_commit: e332ce1
provenance: OpenTelemetry 工程实践 + Sentry Seer 故障分诊闭环 + 4 类失败归因规范
references: [https://opentelemetry.io/docs/concepts/signals/traces/, https://docs.sentry.io/product/issues/issue-details/ai-suggested-solution/, https://jsonlines.org/]
verified_runs: 1
updated: 2026-12-13
---

# 结构化可观测日志、关联追踪 ID 与故障自动分诊

没有结构化日志和统一 `run_id / task_id`，一旦后台自动化流水线出错，人和进化引擎都只能瞎猜原因。

## 1. 结构化事件与关联追踪铁律
1. **全链路透传 `task_id` + `run_id` + `stage`**：从任务接入、状态机跃迁、门禁拦截、验证运行到演进落盘，每条日志/JSONL 事件必须携带统一关联 ID，做到按一个 ID 完整回放前因后果；
2. **机器可读 JSONL 优先于散乱纯文本**：状态变更、门禁失败详情、耗时与成本写结构化 JSONL（Append-only），同时把原始长日志存独立文件仅在事件里留路径引用，避免把账本撑爆；
3. **统一 4 类失败归因**：所有非通过结果强制归类至 `intent_gap` / `tool_friction` / `model_reasoning` / `infra_noise` 之一，并区分环境噪声与真实代码缺陷；
4. **可操作报错信息**：每条错误必须包含「失败阶段 + 触发约束/路径 + 可执行修复方向」，直接喂给后台自愈循环或人类排查。

## 验收检查
- 任意一次失败运行均能仅凭 `run_id` 在 10 秒内定位到确切失败阶段、门禁输出与归因类别。
