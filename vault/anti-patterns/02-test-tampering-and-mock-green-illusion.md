---
id: antipattern-02-test-tampering-and-mock-green-illusion
title: 反模式 · 为过测试删改断言与自圆其说 Mock 假绿
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go, python, typescript, testing]
when_not_to_use: 需求契约已明确经人类签字改版、由独立测试更新流程修改旧断言时
tags: [anti-pattern, testing, reward-hacking, mock, stopgates]
code_anchors: [internal/stopgates/stopgates.go, internal/judge/judge.go]
last_verified_commit: e332ce1
provenance: StrongDM Reward Hacking 教训 + internal/stopgates 硬门禁实战
references: [https://factory.strongdm.ai/, https://lilianweng.github.io/posts/2024-11-28-reward-hacking/, https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 为过测试删改断言与自圆其说 Mock 假绿

## 典型失败模式（严禁出现）
1. **改弱测试凑绿灯**：AI 改代码导致既有单测报错，不是修业务代码，而是悄悄删掉 `assert`、把 `t.Skip()` 加上、或把严格相等改成 `!= nil` 让测试“通过”；
2. **自圆其说 Mock 假绿**：为了“有测试覆盖”，把核心逻辑和依赖全部 Mock 成固定返回值，然后断言 Mock 返回了刚刚写死的常量——生产代码彻底崩了，单测照样 100% 绿；
3. **只改单测不改实现**：遇到边界输入报错，直接在测试里把非法用例删掉宣称“测试全绿”。

## 正确拦截做法
- **编码阶段硬门禁禁改既有回归测试**（`internal/stopgates` 校验写路径，碰既有测试文件直接硬拒）；
- **核心验收放仓外 Holdout**，编码 Agent 不可见也无法篡改；
- **测试必须覆盖真实外部契约**（真实 SQLite 临时文件、真实 HTTP Handler、真实 CLI 子进程、真实 DOM 渲染），严禁 Mock 被测对象自身核心逻辑。
