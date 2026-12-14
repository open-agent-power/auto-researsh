---
id: fullstack-12-feature-flags-kill-switch-and-slo-burn-guard
title: Feature Flags 灰度开关、Kill-Switch 与 SLO 错误预算联动配方
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, typescript, sqlite, observability]
when_not_to_use: 永不动态切换的纯静态编译期常量
tags: [fullstack, feature-flags, kill-switch, ab-testing, slo, rollback]
code_anchors: [assets/business-modules/08-observability-feature-flags-and-ab/schema.sql, assets/business-modules/08-observability-feature-flags-and-ab/scaffolds/flags_eval.go, internal/api/server.go]
last_verified_commit: 45a479a
provenance: Unleash / OpenFeature 灰度治理与本仓 08 模块可观测规范
references: [https://openfeature.dev/, https://sre.google/workbook/alerting-on-slos/]
verified_runs: 1
updated: 2026-12-14
---

# Feature Flags 灰度开关、Kill-Switch 与 SLO 错误预算联动配方

高风险 UI 改版与新进化策略上线必须经过带版本快照的灰度开关控制，并允许在 SLO 错误预算燃烧超标时秒级触发 Kill-Switch 回退。

## 落地要点
1. **Kill-Switch 绝对优先**：求值先检查 `kill_switch == 1 || enabled == 0`，立即短路返回安全基线。
2. **SHA-256 确定性粘性分桶**：以 `(flag_key, tenant_id, subject_id)` 计算 0..9999 基点桶，严禁 `math/rand` 造成用户刷新闪烁。
3. **脱敏曝光 + 不可变快照**：曝光表仅落盘 `subject_hash`（64 位十六进制）并按 `(experiment_id, tenant_id, subject_hash)` 去重；每次发布写入 `flag_config_snapshots` 保障一键回滚。
