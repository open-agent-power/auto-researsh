---
id: fullstack-07-worktree-isolation-and-merge-queue-automation
title: Git Worktree 物理隔离、独占路径所有权与合并队列编排
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, git, ops, agents, ci]
when_not_to_use: 单人单分支顺序修改的小型任务（无需多 Worker 并行改动仓库）
tags: [worktree, isolation, disjoint-paths, merge-queue, parallel-agents, gocache]
code_anchors: [internal/scheduler/worktree.go, internal/sweflow/engine.go, internal/sweflow/modules.go]
last_verified_commit: 55eabf8
provenance: internal/scheduler/worktree.go 实战 + OpenAI Symphony 隔离编排范式
references: [https://git-scm.com/docs/git-worktree, https://github.com/openai/symphony, https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue]
verified_runs: 1
updated: 2026-12-13
---

# Git Worktree 物理隔离、独占路径所有权与合并队列编排

## 1. 并行多 Worker 零冲突铁律
1. **一任务一 Worktree + 独立构建缓存**：并行 Worker 严禁共享同一仓库工作目录；统一经 `WorktreePool.AcquireNode` 从冻结 `base_commit` 派生独立 `git worktree`，并用 `IsolatedNodeEnv` 隔离每节点专属 `GOCACHE`/`TMPDIR`，根绝并发 `go test -race` 缓存损坏。
2. **启动前硬校验独占路径（Disjoint File Ownership）**：派发多角色子任务前必须通过 `ValidateDisjointOwnedPaths` 确认各 Worker 负责目录两两不相交；收口时按 `git diff --name-only` 复核，越界改动直接拒收。
3. **串行合并队列 + 必然清理**：独立 Worktree 验证通过后进入 FIFO 串行合并队列，在最新 `main` 集成快照上重跑边界门禁与回归测试；任务结束无论成败均 `defer wp.Release(node)` 并回收孤立 worktree，避免磁盘泄露。

## 正反对照
```go
// BAD: 多 Worker 并发改同一仓库目录且共用宿主机 GOCACHE，互相踩脏工作区
go runWorker(ctx, repoRoot, taskA)
go runWorker(ctx, repoRoot, taskB)

// GOOD: 先校验不重叠写集 → 分配隔离 Worktree 与缓存 → 结束强制释放
if err := scheduler.ValidateDisjointOwnedPaths(assignments); err != nil {
    return err
}
node, err := pool.AcquireNode(ctx, "node-a", baseCommit)
if err != nil { return err }
defer pool.Release(ctx, node.NodeID)
cmd.Env = scheduler.IsolatedNodeEnv(os.Environ(), node.BuildCacheDir)
```

## 验收检查
```bash
go test -count=1 -race ./internal/scheduler/...
```
- 单元测试覆盖：重叠写集被拒绝、每节点分配独立 `GOCACHE`、`Release` 后目录与 `git worktree list` 零残留。
