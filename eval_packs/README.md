# Auto Research 防污染评测题库与盲审考场规划（`eval_packs/`）

本目录归口 **主线 B（考场与独立评测）** 维护，遵循 [`docs/core/principles.md`](../docs/core/principles.md) 的**“日常快跑用 1–3 题黄金烟测、正式定版再用 15+ 题走盲审”**双轨纪律。

---

## 1. 防污染与隔离铁律

1. **仓内仅存公开元信息，隐藏断言永远仓外挂载**：
   - `eval_packs/` 下只存公开 `catalog.yaml`、`governance.yaml` 与公开回归样例（如 `smoke/more_itertools_exactly_n.py`）；
   - 所有盲审验收用隐藏测试放在仓外 `$AR_EVAL_SECRETS_DIR/<dataset_split>/<task_id>/`，仅在 `internal/judge` 或 Docker 裁判阶段只读挂载，**严禁入 Git、严禁暴露给执行期 Agent 或公开 Google Drive 共享目录**。
2. **严格 Group Split 防泄漏**：
   - 同一 `group_id`（同一上游仓库或同一母项目）绝不同时出现在 `dev`、`validation` 与 `sealed_holdout` 之间。
3. **双轨使用方式**：
   - **Mode 1 日常快跑**：只跑 `smoke/`（3 题黄金烟测），验证工具手感、编译速度与直觉有效即可；
   - **Mode 2 正式定版**：跑 `dev/`（15+ 独立题 × ≥3 次重复）→ `ar gate` 计算四维帕累托 + McNemar/Bootstrap 显著性。

---

## 2. 2025–2026 防污染开源基准调研与复用清单

我们不自己从零手造全部评测基座，以下经许可核对的开源数据集可按阶段直接筛选采题（须锁定模型知识截止日期之后的 commit / 自建变体）：

| 开源基准 | 来源 / 仓 | 许可证 | 覆盖语言与规模 | 建议在 Auto Research 中的用途 |
| :--- | :--- | :--- | :--- | :--- |
| **SWE-rebench V2** | `nebius/SWE-rebench-V2`（GitHub: `SWE-rebench/SWE-rebench-V2`） | `CC-BY-4.0`（同时遵守各源仓许可） | Python / Go / TS / JS / Rust 等滚动窗口新鲜 GitHub Issue | **垂类 1 主采题池**：按日期过滤模型训练截断后的新鲜 PR，防背题污染 |
| **Multi-SWE-bench（含 mini）** | `ByteDance-Seed/Multi-SWE-bench` & `Multi-SWE-bench_mini` | 数据 `CC0` / 工具 `Apache-2.0` | Go / TS / JS / Rust / Java / C / C++（1,600+ 人工校验实例） | 精选 **Go 与 TypeScript 样本** 充实垂类 1（Go）与垂类 2（TS） |
| **SWE-bench-Live & MultiLang** | `microsoft/SWE-bench-Live`（RepoLaunch 自动建环管线） | 遵循上游 `SWE-bench` 与各源仓许可 | Python / Go / TS / JS 等持续更新任务 | 参考其 `RepoLaunch` 自动化环境建镜像脚本，降低 `infra_error` |
| **SWE-smith** | `SWE-bench/SWE-smith` | **`MIT`** | Python 为主的大规模 `fail2pass` 合成任务生成器 | **私有防污染扩题利器**：基于自有仓库或冷门 OSS 自动生成未公开的 `fail2pass` 私有题 |
| **SWE-PolyBench** | `AmazonScience/SWE-PolyBench`（含 `500` / `Verified`） | 按仓库/数据集说明 | Python / TS / JS / Java（2,110 实例） | 补充 TypeScript/JS 仓级重构与接口修复题 |

---

## 3. 分批采题路线（先 3 题跑起来，再扩 15+ 题）

1. **P0 · 3 道黄金烟测（`split: smoke`，日常快跑必过）**：
   - `more_itertools_exactly_n_negative`（Python，已合入）
   - 待补第 2 题：小型 **Go** 单包并发/边界 Bug 修复题（测试 `go test -race` + `go vet`）
   - 待补第 3 题：小型 **Python 或 TypeScript** 多文件局部依赖修复题（测试 `pyright` / `tsc --noEmit`）
2. **P1 · 垂类 1（`split: dev`，16 题：8 Python + 8 Go 开源仓库任务，已落入 `catalog.yaml`）**：
   - 精选 permissive 许可、可离线 `--network=none`（Python `python3 -m unittest` / Go stdlib `go test -race ./...`）稳定复现的 8 个 Python 仓库与 8 个 Go 仓库，共 16 个互不重叠的 `group_id`（与 `smoke`、`validation`、`sealed_holdout` 严格隔离），每题均锁定 `repo_url`、`base_commit`、`upstream_source_sha256`、`owned_paths` 与 `public_test_cmd`；
   - 通过 `./bin/ar eval-pack check`（默认校验 `eval_packs/catalog.yaml` 的 `--require-dev-min 15` 与 Group Split 隔离）及仓外 `$AR_EVAL_SECRETS_DIR/dev/<task_id>/` 校验。
3. **P2 · 垂类 2（`split: validation`，TypeScript Web 微应用 + Playwright E2E）**：
   - 验证垂类 1 非参数经验（AWM/SIM）向跨栈 TS/E2E 任务的正迁移，同样走独立盲审。

---

## 4. 与 Google Drive OKS 知识库的边界

- 可同步到 Google Drive `AutoResearch-OKS/` 的公开资料：核心架构文档（`docs/core/`）、`eval_packs/catalog.yaml`（公开题目索引）、经验卡片（`drafts/→wiki/`）与公开 Benchmark 调研报告；
- **严禁上传至公开/共享 Drive 文件夹的内容**：`$AR_EVAL_SECRETS_DIR` 隐藏断言原文、真实 API Key 与临时 Colab 私有隧道凭据。
