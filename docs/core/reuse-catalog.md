# Auto Research 开源复用、前沿标杆与参考清单（v2.2）

> **文档状态**：`Active Reference Catalog v2.2`（2026-12-14 更新）。贯彻**“外部事实走实时权威源、本地参考源码浅克隆到仓外 `$AR_LIBRARY_DIR`、结论沉淀为轻指针资产卡与原生重构代码、绝不把第三方源码塞进本 Git 仓”**原则。

---

## 1. 2025–2026 硬控制面、实时控台、演进引擎与运维核心标杆

| 能力维度 | 标杆项目 / 工程范式 | 核心机制 | 我们直接吸收什么 |
| :--- | :--- | :--- | :--- |
| **硬拦截与持久化状态机** | **OpenHands 生产架构** / **Temporal & Restate** / **LangGraph Checkpoints** | 拒绝纯 Prompt Skills 管治理；用 FSM + Policy Middleware 按状态物理开关工具权限，每步落 Checkpoint 支持断电恢复与回滚 | 确立 Go 后端作为硬控制面：`internal/store` SQLite WAL 做 Checkpoint，`internal/stopgates` 做硬拦截中间件 |
| **实时驾驶舱与交互协议** | **Vibe Kanban** / **Conductor** / **AG-UI Protocol** | 多任务看板分发 + 独立 Worktree 进度监控 + 结构化 SSE 状态流与交互式决策微件 | 升级现有 `internal/api`（SSE）+ `frontend/src/r3-console.ts` 为任务分发拓扑、进度灯与成品验收控台 |
| **自动运维编排** | **OpenAI Symphony** / **GitHub Agentic Workflows (`gh-aw`)** | `Poll → Dispatch → Resolve → Land` + `WORKFLOW.md` + **Safe Outputs 权限隔离**（只读沙盒推理，受限作业筛查落盘） | L1 低风险运维闭环、白名单权限隔离与 Proof-of-Work 交付契约 |
| **生产反馈闭环** | **Sentry Seer + Autofix** | 串联分布式 Trace/面包屑做根因定位 → 自动修复 PR + 外部伪造异常投毒筛查 | 线上报错与真实运行异常自动入账，严防不可信输入提示词注入 |
| **防作弊体验验证** | **StrongDM Software Factory** + **Playwright CLI/MCP** | 仓外不可见 **Holdout Scenarios** + 满意度评测 + 仅在前端改动时自动截对比图与 DOM 溢出断言 | 仓外语义级 Holdout 防 Reward Hacking + 仅 UI 变动产出改前/改后对比图，纯后端跑确定性测试/契约门禁 |
| **Agent 评测工程** | **Anthropic《Demystifying Evals for AI Agents》** + **Promptfoo** / **Inspect AI** / **Braintrust** | Code + Model + Human 三层裁判；Capability vs Regression 双集；`pass@k` vs `pass^k`；Production-to-Eval 回路 | 日常 PR 跑 `k=1`，核心基线跑 `pass^3`；真实翻车与 `Human Fixup Diff` 一键固化为永久 Regression 用例 |
| **双速真实演进引擎** | **Contextual Bandit + Dynamic Thompson Sampling** / **EvoAgentX**（**GEPA + TextGrad + AFlow**） | 快环用带时间衰减的贝叶斯多臂老虎机在线优化策略/记忆选择；慢环用文本错误梯度 + 帕累托演化 + 工作流图变异 | 彻底告别“写复盘文档”假进化：快环按 4 路自动信号在线更新策略权重，慢环用 `evolve_recipe.py` 经 Holdout 验证升级配方 |
| **复利档案除腐** | **EveryInc `Compound Engineering`** + **Code-Anchored Staleness** | `/ce-compound-refresh` 定期清理；资产卡绑定 `code_anchors` 文件路径，PR 改锚定文件即触发漂移标 `stale` | 放弃易误杀的脆性多卡自动扣分，改采「代码锚点死链自动标 `stale` + 人工打回显式勾选」 |
| **强模型极简快车道** | **Microsoft *Freehand*** + **Codex / Claude Code 实证** | 过度脚手架造成强模型 Token 拖累与 Prompt Drag | 确立 **L1 短路快车道** 与后端上下文精准编译 |
| **实时 API 真值源** | **Context7** / 官方 Docs MCP / GitHub Code Search | 实时按版本检索框架官方文档与源码 | 第 1 步接入的外部实时源，消灭本地抄写的过期 API 教程 |

---

## 2. 仓外本地参考库拉取规范（`$AR_LIBRARY_DIR`）

所有外部源码与论文 PDF **严禁放进本 Git 仓**，按需浅克隆至仓库外部目录（默认 `~/autoresearch-library/`）：

```bash
export AR_LIBRARY_DIR="${AR_LIBRARY_DIR:-$HOME/autoresearch-library}"
mkdir -p "$AR_LIBRARY_DIR/references" "$AR_LIBRARY_DIR/papers"
```

### 2.1 本地仓外已浅克隆拆解 + 按需拆解参考仓（位于 `~/autoresearch-library/references/`）

| 对接模块 | 开源项目 | 许可证（实查） | 本地路径 / 状态 | 拆解目标与已落地机制 |
| :--- | :--- | :--- | :--- | :--- |
| **Go+SQLite 单体架构与 PRAGMA** | [`pocketbase/pocketbase`](https://github.com/pocketbase/pocketbase) | **`MIT`** | `references/pocketbase`（已浅克隆） | `core/db_connect.go` 确定性 PRAGMA 顺序（`busy_timeout` 先于 `WAL` + `foreign_keys=ON` + `temp_store=MEMORY` + `cache_size`）、双连接池读写分离；已吸收进 `internal/store/sqlite.go` 与 `assets/business-modules/` |
| **复利工程与选择性档案刷新** | [`EveryInc/compound-engineering-plugin`](https://github.com/EveryInc/compound-engineering-plugin) | **`MIT`** | `references/compound-engineering-plugin`（已浅克隆） | `refresh-and-discoverability.md` 选择性淘汰（锚点漂移/矛盾/被替代/人工打回才触发降级）+ 可发现性检查；已吸收进 `swe_vault.py refresh [--apply-stale]` |
| **实时事件流与双向通信协议** | [`ag-ui-protocol/ag-ui`](https://github.com/ag-ui-protocol/ag-ui) | **`MIT`** | `references/ag-ui`（已浅克隆） | `sdks/community/go/pkg/core/events/` 标准化 `RUN_STARTED`/`STEP_STARTED`/`TOOL_CALL_START`/`RUN_FINISHED`/`RUN_ERROR` 与 `interrupt` 语义；已吸收进 `internal/api/server.go` SSE 与 `POST /api/v1/dispatch` |
| **硬控制面与事件流** | [`All-Hands-AI/OpenHands`](https://github.com/All-Hands-AI/OpenHands) | `MIT` | 按需浅克隆 | 事件溯源状态机、工具拦截中间件与安全边界设计 |
| **CI 评测卡口与轨迹审阅** | [`promptfoo/promptfoo`](https://github.com/promptfoo/promptfoo) / [`UKGovernmentBEIS/inspect_ai`](https://github.com/UKGovernmentBEIS/inspect_ai) | `MIT` / `MIT` | 按需浅克隆 | YAML 回归门禁与多轮 Agent 轨迹审阅 |
| **双速演进与配方优化** | [`EvoAgentX/EvoAgentX`](https://github.com/EvoAgentX/EvoAgentX) / [`codelion/openevolve`](https://github.com/codelion/openevolve) / [`SakanaAI/ShinkaEvolve`](https://github.com/SakanaAI/ShinkaEvolve) / [`stanfordnlp/dspy`](https://github.com/stanfordnlp/dspy) | `MIT` / `Apache-2.0` | 按需浅克隆 | GEPA 帕累托演化、TextGrad 错误梯度、新颖性拒绝去重（支撑 `evolve_recipe.py`） |
| **容器沙盒与防污染采题** | [`dagger/container-use`](https://github.com/dagger/container-use) / [`SWE-bench/SWE-smith`](https://github.com/SWE-bench/SWE-smith) / [`multi-swe-bench/multi-swe-bench`](https://github.com/multi-swe-bench/multi-swe-bench) | `Apache-2.0` / `MIT` | 按需浅克隆 | 强化隔离沙盒与防污染 `fail2pass` 考题构建 |

---

## 3. 本仓已确定复用的成熟底座组件

| 能力领域 | 选定组件 | 许可证 | 落点 |
| :--- | :--- | :--- | :--- |
| **纯 Go 原子存储** | [`modernc.org/sqlite`](https://pkg.go.dev/modernc.org/sqlite) | `BSD-3-Clause` | `internal/store`（零 CGO WAL 账本与 FSM Checkpoint） |
| **本地/Colab 模型推理** | [`vllm-project/vllm`](https://github.com/vllm-project/vllm) | `Apache-2.0` | Colab A100+（OpenAI API + Prefix Cache，配合 Gemini 兜底） |
| **无状态静态与边界门禁** | `go vet` / `pyright --outputjson` / `tsc --noEmit` + `ar check-boundaries` | `MIT/BSD/Apache-2.0` | L1 确定性物理与单向依赖防火墙 |
| **隔离沙盒运行时** | 标准强化 Docker（`--network=none --read-only --user`，3 个共享基础镜像） | `Apache-2.0` | `internal/sandbox/` + `docker/*.Dockerfile` |
| **Web 控台、E2E 与统计** | `@antv/x6` / `Playwright` / Python `eval_stats.py`（McNemar / Bootstrap） | `MIT / Apache-2.0` | `frontend/src/r3-console.ts`、L3 截帧对比与 `internal/gate` |
| **轻知识库引擎** | Open Knowledge Studio (`oks` CLI + FTS5 + `sync_oks.py`) | 团队自有/内部 | SWE 5 组垂类手艺资产召回、生命周期与死链检腐 |

---

## 4. 受限或明确不拷贝的项目（License & 风险红线）

| 项目 | 许可证 / 风险 | 处置结论 |
| :--- | :--- | :--- |
| **DeepSeek Harness (`dsh`)** | 需逐一核验其开源仓及 `Cordis` 组件具体许可证条款 | **未核实前不直接拷贝源码，仅借鉴架构思路** |
| [`charmbracelet/crush`](https://github.com/charmbracelet/crush) | **`FSL-1.1-MIT`**（非宽松开源，两年延迟转 MIT） | **仅作黑盒体验参考，严禁拷贝或衍生源码** |
| **Unsloth 可选 Studio/UI 组件** | **`AGPL-3.0`** | 远期若用仅限核心 Apache-2.0 库，严禁引入 AGPL UI |
| 历史 G0 审计受限上游（见 `../archive/legacy-interdisciplinary/execution/g0/upstream/reuse-matrix.md`） | 如 `AI-Scientist` 受限条款、`karpathy/autoresearch` 缺许可文本 | 保持 `inspiration_only`，绝不拷贝源码进入产品树 |
