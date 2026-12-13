---
id: fullstack-03-hardened-shared-docker-and-local-probes
title: 强化只读断网 Docker 沙盒、共享底座镜像与真实本机探针
asset_type: fullstack-recipe
vertical: swe-backend
status: verified
applies_to: [docker, go, python, node, linux]
when_not_to_use: 明确获准运行在纯可信本地单测且无不可信代码执行的场景
tags: [docker, sandbox, security, shared-images, probes, isolation]
code_anchors: [internal/sandbox/docker.go, docker/python.Dockerfile, docker/go.Dockerfile, docker/node-playwright.Dockerfile]
last_verified_commit: e332ce1
provenance: internal/sandbox + docker/*.Dockerfile + media-autoresearch probes.py
references: [https://docs.docker.com/engine/security/, https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html, https://github.com/dagger/container-use]
verified_runs: 1
updated: 2026-12-13
---

# 强化只读断网 Docker 沙盒、共享底座镜像与真实本机探针

## 1. 强化容器默认安全基线
运行任何待测代码或 Agent 产出的补丁时，容器参数必须默认锁死：
- `--network=none`（物理断网，杜绝数据外泄与联网作弊）；
- `--read-only` + 受控可写工作区/临时缓存挂载（`BuildCacheDir`）；
- `--user 65532:65532`（非 root 最小权限运行）；
- `--cpus=2 --memory=2g --pids-limit=256`（防止死循环或 Fork Bomb 拖死宿主机）；
- 严禁透传任何敏感 API Key 或 `$AR_EVAL_SECRETS_DIR` 环境变量。

## 2. 共享底座镜像策略（严禁一题一镜像爆盘）
- 只维护 **3 个预构建共享底座镜像**：
  1. `docker/python.Dockerfile`（Python 单测与数据/脚本任务）
  2. `docker/go.Dockerfile`（Go 构建与 `-race` 后端任务）
  3. `docker/node-playwright.Dockerfile`（TS Web 应用与 Playwright 视觉 E2E 验证）
- 严禁为 15 道考题分别构建 15 个 GB 级镜像；任务差异通过只读源码挂载与轻量依赖层解决。

## 3. 真实本机探针（拒绝盲跑与假就绪）
- 启动服务或评测前，探针必须实时探测宿主机工具链（`docker info`、`go version`、`playwright`、磁盘余量、关键端口与仓库状态）并如实回报；
- 探针报缺失时给出精确缺失项与修复提示，绝不静默降级或伪装 `已就绪`。

## 验收检查
- 无网容器内尝试外联公网返回失败、尝试写 `/etc` 返回只读错误、缺失 Docker 时返回明确 `ErrDockerUnavailable`。
