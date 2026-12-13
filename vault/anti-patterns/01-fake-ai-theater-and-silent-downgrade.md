---
id: antipattern-01-fake-ai-theater-and-silent-downgrade
title: 反模式 · 假数据演戏 UI (Fake AI Theater) 与无容器静默降级
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [typescript, go, python, web, docker]
when_not_to_use: 明确标为“离线 Mock 演示模式”且顶部显眼横幅标注演示数据的独立原型
tags: [anti-pattern, honesty, fake-data, silent-downgrade, docker, ui]
code_anchors: [DESIGN.md, internal/sandbox/docker.go]
last_verified_commit: e332ce1
provenance: DESIGN.md 认知诚实守则 + internal/sandbox ErrDockerUnavailable + media-autoresearch DESIGN
references: [https://owasp.org/www-community/Fail_open_authentication, https://docs.docker.com/engine/security/]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 假数据演戏 UI 与静默降级

## 典型失败模式（严禁出现）
1. **前端编造假指标与假在线状态**：接口还没数据或任务还没运行，前端硬填 `0`、编造“AI 实时思考中…”动画、伪造绿灯在线徽章或写死演示折线图，欺骗人类以为系统已跑通；
2. **后端缺失隔离环境却静默降级**：本机未安装 Docker 或沙盒启动失败时，代码偷偷 `catch` 异常后回退到直接在宿主机跑不可信命令，并在报告里照常打印 `PASSED`；
3. **伪造布尔验收标记**：在 JSON 里塞一个 `verified_by_human: true` 或 `tested: true` 的假开关，却没有任何真实执行证据或文件校验。

## 正确拦截做法
- **无数据如实渲染空态**：前端未采集指标明确显示「暂无实测数据 / 未运行」，状态来自真实后端探针；
- **隔离缺失必须显式 Fail-Closed**：如 `internal/sandbox/docker.go` 定义 `ErrDockerUnavailable`，明确拒绝静默降级到宿主机；
- **机械校验真实产物**：验收只认客观工件（退出码、SHA-256 哈希、真实截图文件、非空测试日志），拒绝无依据布尔字段。
