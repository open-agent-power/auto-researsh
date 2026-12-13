---
id: fullstack-06-github-actions-safe-outputs-and-auto-triage
title: GitHub Actions 最小权限、Safe Outputs 与故障自动分诊
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [yaml, github-actions, go, python, ops, security]
when_not_to_use: 完全离线、无 Git Forge 托管与外部 Issue/PR 触发的单机私有仓库
tags: [github-actions, safe-outputs, triage, ci-security, permissions, oidc]
code_anchors: [internal/sweflow/modules.go, internal/sweflow/engine.go, cmd/ar-swe/main.go]
last_verified_commit: 55eabf8
provenance: GitHub Agentic Workflows Safe Outputs 架构 + internal/sweflow 风险分级分诊实践
references: [https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions, https://github.github.io/gh-aw/, https://docs.github.com/en/actions/using-jobs/assigning-permissions-to-jobs]
verified_runs: 1
updated: 2026-12-13
---

# GitHub Actions 最小权限、Safe Outputs 与故障自动分诊

## 1. 安全自动化流水线铁律
1. **读写作业物理隔离（Safe Outputs）**：执行推理或分诊的 Job 默认锁死 `permissions: { contents: read }` 且不接触写 Token；所有外部副作用（贴标签、发评论、开 Draft PR）仅输出经 Schema 校验的 JSON 工件，交由受限下游 Job 确定性执行。
2. **杜绝表达式注入与 `pull_request_target` 提权**：严禁在 `run:` Shell 里直接内联 `${{ github.event.issue.title }}`（一律走 `env:` 变量传参）；禁止在带写权限的 `pull_request_target` 中 checkout 并执行外部 Fork 代码；所有第三方 Action 固定到完整 40 位 Commit SHA。
3. **L1/L2/L3 自动风险分诊**：接入 `sweflow.Triage` 扫描变更路径与来源可信度，命中 `.github/workflows/`、`contracts/`、`eval_packs/` 或鉴权逻辑即升格 L3 阻断自动改写并转人工审批。

## 正反对照
```yaml
# BAD: 全局写权限 + 动态 tag + Shell 表达式注入（恶意 Issue 标题可直接 RCE）
permissions: write-all
steps:
  - uses: actions/checkout@v4
  - run: echo "Triage: ${{ github.event.issue.title }}"

# GOOD: 最小只读权限 + 40位 SHA 锁定 + env 传递不可信输入 + 分离输出工件
permissions:
  contents: read
steps:
  - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
  - env:
      ISSUE_TITLE: ${{ github.event.issue.title }}
    run: ./bin/ar-swe triage --title "$ISSUE_TITLE" --out triage-artifact.json
```

## 验收检查
- 运行 `go test -count=1 ./internal/sweflow/...` 验证 L3 敏感路径硬阻断；CI 静态扫描确认工作流零 `write-all`、零未固定 SHA Action、零 `${{ github.event.* }}` 内联 Shell。
