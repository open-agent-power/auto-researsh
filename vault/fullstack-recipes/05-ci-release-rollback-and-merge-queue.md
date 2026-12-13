---
id: fullstack-05-ci-release-rollback-and-merge-queue
title: 串行合并队列、零破坏发布与一键回滚契约
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, python, typescript, git, ci, ops]
when_not_to_use: 个人实验分支上的探索性草稿提交
tags: [ci, release, rollback, merge-queue, worktree, ops]
code_anchors: [cmd/ar/main.go, scripts/swe_vault.py]
last_verified_commit: e332ce1
provenance: OpenAI Symphony Proof-of-Work + 串行集成防语义冲突实践
references: [https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue, https://github.com/openai/symphony, https://go.dev/cmd/go/#hdr-Compile_packages_and_dependencies]
verified_runs: 1
updated: 2026-12-13
---

# 串行合并队列、零破坏发布与一键回滚契约

## 1. 防语义冲突的合并流水线
1. **合并前必跑集成快照验证（Merge Queue）**：独立 Worktree/分支即使各自测试全绿，合入 `main` 前仍须在 `main + candidate` 集成快照上再跑一次 L1 物理/边界门禁 + L2 回归全集，拦截跨模块语义冲突；
2. **每次交付必附可回滚锚点**：每份 `ProofBundle` 与 `evolution.jsonl` 必须记录 `base_commit` 与 `result_commit`（或 `checkpoint_id`），任何线上回归可在 10 秒内 `git revert` 干净回退；
3. **发版与配置解耦**：新增高风险策略或演进出的新配方一律通过版本化配置文件（`recipes/` / `vault/`）受控切换，严禁靠改硬编码开关赌上线；
4. **静态单二进制与依赖锁定**：Go 侧支持 `CGO_ENABLED=0 go build` 单文件交付，前端构建产物统一由 `frontend/` 编译生成，严禁手改构建产物造成源码漂移。

## 验收检查
- 任意提交合入主干前均过 `ar check-boundaries` + `swe_vault.py lint` + 目标包 `-race` 回归，且保留完整回滚锚点。
