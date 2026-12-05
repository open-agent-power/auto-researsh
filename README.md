# Auto Research

**高性能自主科学推进与软件工程闭环研究引擎**——以 **Go 纯控制面与执行内环 + Python 重脑反思/统计 + 物理隔离盲审评测** 为核心，通过动态配方约束、多 Worktree 树搜索、零 CGO SQLite WAL 保守账本与四维帕累托裁决，持续演化真正好用的自主研究与工程修复系统。

---

## 快速导航（防跑偏，先看 `docs/core/`）

| 入口 | 说明 |
| :--- | :--- |
| **[`docs/core/README.md`](docs/core/README.md)** | **唯一活跃核心文档夹导航**（30 秒速查全局） |
| **[`docs/core/principles.md`](docs/core/principles.md)** | 核心原则与双轨松紧机制（日常快跑 1–3 题 vs 定版才严） |
| **[`docs/core/architecture.md`](docs/core/architecture.md)** | 系统架构：纯 Go 执行内环 + `WorkspaceExecutor` 解耦 + 隔离沙盒与代理 |
| **[`docs/core/execution-and-division.md`](docs/core/execution-and-division.md)** | **A/B 极简分工**：A 线造工具/选手，B 线做考场/出真题/独立评测 |
| **[`docs/core/reuse-catalog.md`](docs/core/reuse-catalog.md)** | 开源可复用轮子与许可证避雷清单 |
| **[`docs/experiments/README.md`](docs/experiments/README.md)** | 当前有效试验台账（过期即归档至 `docs/archive/experiments/`） |
| **[`eval_packs/README.md`](eval_packs/README.md)** | 防污染评测题库、3 道黄金烟测（Python / Go / JS）与采题路线 |
| **[`kb/oks/README.md`](kb/oks/README.md)** | 轻量本地 OKS 资料库（冷热三层分离，不拖慢 Git 仓） |

---

## 极简分工（运动员与裁判员物理隔离）

| 线别 | 一句话职责 | 核心代码目录 | 交付物 |
| :--- | :--- | :--- | :--- |
| **A 线 · 造工具 / 选手** | 把能真实修 Bug 的 Agent 造出来，让它好用、稳定、越用越强 | `internal/agentloop/`、`internal/aci/`、`internal/stopgates/`、`internal/scheduler/`、`internal/store/`、`internal/recipe/`、`workers/python/reflect_gepa_sim.py` | 标准 `runs/<run_id>/` 答卷（补丁 + 轨迹） |
| **B 线 · 做考场 / 评测** | 守住交卷规范、出防污染真题、搭断网 Docker 考场、独立盲审与统计裁决 | `contracts/`、`internal/contracts/`、`eval_packs/`、`internal/evalpack/`、`internal/sandbox/`、`internal/proxy/`、`internal/judge/`、`internal/gate/`、`internal/oks/`、`workers/python/eval_stats.py` | 客观 `task_trial.json` / `batch_verdict.json` 成绩单 |

> 防火墙保证：`ar check-boundaries` 强制检查 `agentloop / aci / stopgates / scheduler` 绝不反向导入 `judge / gate`。

---

## 快速上手

### 1. 运行全仓 Go 竞态测试与静态构建

```bash
go test -count=1 -race ./...
go vet ./...
CGO_ENABLED=0 go build -o bin/ar ./cmd/ar
./bin/ar version
./bin/ar check-boundaries
```

### 2. 常用 `ar` CLI 命令

```bash
# 1) 校验 run 工件目录的 5 条跨文件 SHA-256 不变量
./bin/ar validate --run-dir runs/<run_id>

# 2) 确定性冻结研究配方（支持 experimental_params 扩展槽）
./bin/ar freeze --recipe recipes/swe/R-SWE-02-DEFECT-REPAIR.json --run-dir runs/<run_id> --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ

# 3) 物理隔离独立盲审（需通过环境变量指定仓外隐藏测试目录，严禁入 Git）
AR_EVAL_SECRETS_DIR=/path/to/off_repo_secrets ./bin/ar judge --run-dir runs/<run_id>

# 4) 汇总四维帕累托裁决（含 McNemar / Bootstrap 95% CI）
./bin/ar gate --baseline-dir runs/base --candidate-dir runs/cand --governance eval_packs/governance.yaml

# 5) 轻量本地 OKS 知识检索与 Mode B 晋升
./bin/ar oks snapshot --kb kb/oks
./bin/ar oks recall --kb kb/oks --query "worktree cache" --top-k 3
./bin/ar oks promote --kb kb/oks --candidate-id <id> --signoff <reviewer>
```

---

## 仓库目录结构

```text
auto-research-agentarts/
├── cmd/
│   ├── ar/                 # 单二进制主控制面 CLI（validate / freeze / judge / gate / oks / check-boundaries）
│   └── ar-aci/             # A 线本地受控 ACI HTTP/MCP 网关入口
├── contracts/              # 语言无关 JSON Schema（v0.4+，唯一真相源）
├── eval_packs/             # governance.yaml、catalog.yaml（3 语黄金烟测）及公开回归
├── recipes/                # 可版本化研究配方（如 R-SWE-02-DEFECT-REPAIR.json）
├── kb/oks/                 # 轻量本地 OKS 经验卡片（drafts/ -> wiki/，不存大文件）
├── internal/               # Go 高性能底座与执行引擎（13 个核心包全覆盖单测）
├── workers/python/         # 无状态 Python 重脑：eval_stats.py（McNemar/Bootstrap）、GEPA 反思等
├── docs/
│   ├── core/               # 唯一活跃核心文档
│   ├── experiments/        # 当前有效试验卡片
│   └── archive/            # 只读历史文档与过期实验归档
└── src/autoresearch/       # [历史冻结参考区] 早期跨学科 Python 平台与 Sprint 1 原型，待按需吸收
```

---

## 安全与归档约定

1. **绝不进 Git 的内容**：真实 API Key、私有临时隧道地址、`$AR_EVAL_SECRETS_DIR` 仓外隐藏断言、大体积参考仓库（放本机 `$AR_LIBRARY_DIR`）、运行日志 `runs/`。
2. **历史分支已完整通过 Tag 归档**，本仓仅保留唯一主线分支 `main`：
   - `archive/interdisciplinary-20261121`：原 Python 跨学科平台冻结基线（`73e848e`）
   - `archive/pre-go-main-20261203`：Go 迁移前的历史 `main` 快照（`14c280d`）
   - `archive/swe-sprint1-python-20261205`：Sprint 1 Python 原型分支完整归档（`bb3c0a6`）
