# Auto Research 计划纲领与工程指导书（v1.0）

> **文档状态**：`Proposed / Execution Guide v1.0`（2026-12-05）。配合 [核心架构收敛书](architecture-go-v1.md) 与 [开源复用与参考调研清单](reuse-and-references-v1.md) 使用，定义“不重复造轮子”的复用边界、真正要自研的创新核心、**事件驱动的滚动里程碑队列（长期演进，做完一项紧接下一项，不绑死日历周数）**与人机并行协作规范。当前仅作计划纲领，不代表目标模块已上线。
>
> **唯一主仓**：`https://github.com/open-agent-power/auto-research-agentarts`

---

## 1. 第一原则：减少重复造轮子，把火力集中在真正有创新的模块

原则很简单：**市面上已有工业级开源实现的基础件，一律直接复用或薄封装；我们的研发精力 100% 投入到“自主科学推进 + 动态约束 + 客观盲审 + 跨垂类经验移植”这 4 块真正的创新核心，并用真实实践和严格对照验证效果。**

### 1.1 复用清单（不自研、薄封装）

| 能力领域 | 直接复用的成熟组件 | 我们的接入方式 |
| :--- | :--- | :--- |
| **本地/云端模型推理** | `vLLM`（OpenAI 兼容 API + Automatic Prefix Caching） | 跑在 Google Ultra / Colab A100+ 上，通过统一 OpenAI 兼容协议接入 |
| **模型微调与 RL** | `Unsloth` / HuggingFace `TRL` + `PEFT`（LoRA / RFT / GRPO） | 作为 `workers/python/` 无状态训练脚本，由 Go 调度器异步触发 |
| **隔离沙盒运行时** | `Rootless Docker` + `gVisor (runsc)`（参考 Dagger `container-use`） | Go `internal/sandbox` 薄封装容器生命周期、只读挂载与 cgroup 配额 |
| **代码静态理解与诊断** | `Tree-sitter` + 现成语言工具（`gopls` / `pyright` / `tsc --noEmit`） | 接入 Go `internal/aci`，在 `apply_edit` 后自动触发亚秒级诊断 |
| **存储、契约与协议** | `modernc.org/sqlite`（纯 Go 零 CGO）、标准 `net/http`、成熟 JSON Schema 库、`MCP` / `OpenAI` 协议 | 不手写底层数据库引擎、不造私有 RPC 协议 |
| **统计检验与科研算子** | `SciPy` / `NumPy` / `statsmodels` / `Playwright` | 封装在 `workers/python/` 与垂类裁判中 |
| **前端图形基座** | 仓库现有 `frontend/`（TypeScript + AntV X6 + `DESIGN.md` 令牌） | 直接升级对接 Go `internal/api`，不另起炉灶 |

### 1.2 自研创新核心（我们的真正护城河，必须做深并实证）

1. **创新模块 1：`Recipe ↔ 6 大 Harness 原语` 动态约束引擎**
   - 把人类协作中的隐性经验抽象为阶段性动态参数（工具围栏、Prefix-Cache 友好上下文编译、OKS/SIM 注入、步数与分支度、防盲从/反迎合硬门禁、强弱模型路由），**用真实 A/B 对照验证动态约束是否真的降低幻觉并提升成功率**。
2. **创新模块 2：Event-Sourced 耐久控制面 + `SWE-Search` 树搜索（Go 硬底座）**
   - 不可变事件流 + 原子保守账本（`RESERVED` → `UNKNOWN_PENDING` 冻结 + 全局美元/CU 熔断）+ 多 Worktree 并行树搜索与混合验证（硬测试信号 + 软 Critic 剪枝）+ AAW × 受控蜂群协同。
3. **创新模块 3：物理隔离盲审裁判 + 四维帕累托裁决（`judge` + `gate`）**
   - 5 条 SHA-256 跨文件不变量 + 过程轨迹审计 + 仓外 `$AR_EVAL_SECRETS_DIR` 只读盲审 + 回归一票否决 + 全链路端到端成本核算。
4. **创新模块 4：双轨跨垂类经验移植与进化引擎（`MAP-Elites + GEPA + OKS/SIM + RFT`）**
   - 非参数轨（AWM 抽象流程 + ExpeL 反模式 + Google SIM 按共性 Harness 问题聚类的自改进记忆）与参数轨（隔离裁判 `passed` 轨迹在 Colab A100 上训 Qwen2.5-Coder LoRA/GRPO），**必须在跨栈垂类 1 → 垂类 2 上跑严格对照验证正迁移**。

---

## 2. 人机并行共创与互相学习规范

由于你在同步推进，我也在并行落地，为避免踩文件、互相覆盖或上下文割裂，约定以下极简协同纪律：

1. **严格文件所有权（单文件单写者）**：
   - 任何一轮开工前先写明各自负责的目录/文件（例如你改 `docs/swe/` 或 Python 实验脚本，我改 `cmd/ar/` 与 `internal/`），不并发改同一文件。
2. **共享真相源靠 Git + 契约，不靠长聊天记忆**：
   - 所有接口变更先落 `contracts/*.schema.json` 或小粒度 Commit；每次阶段性跑通或踩坑，都把“做了什么、实测结果、踩了什么坑、下次怎么防”写进极短的复盘条目（天然喂给后续的 SIM/OKS）。
3. **验证先于宣称**：
   - 每个模块落地必须带**可重复执行的单测 + 3 题黄金烟测（Canary）或真实运行工件**；负结果和失败轨迹原样保留，作为双方互相学习的最高价值素材。

---

## 3. 长期滚动里程碑队列（按依赖推进，做完一项紧接下一项）

> **推进原则**：这是一个长期演进任务，**不绑死固定日历时间**。每完成一个里程碑并通过其验收门槛（Gate），立即拉取下一里程碑；若某条外部依赖（如 Colab CU、远端推送）暂时阻塞，立即切到队列中无依赖冲突的并行项继续推进。

### M1 · 基线对齐 + Go 最小硬底座起跑
- **目标**：仓库对齐到 `open-agent-power/main`，Go 最小单二进制 `ar` 能跑通契约校验与事件账本。
- **关键交付**：
  1. 对齐主线 A 的 Sprint 1 Python 原型提交至 `open-agent-power/main`（保留旧跨学科平台归档标签 `archive/interdisciplinary-20261121`）；
  2. 初始化 Go 模块（`go.mod` + `cmd/ar`）：落 `internal/contracts`（兼容 v0.4 的 8 份 Schema + 5 条 SHA-256 核验）与 `internal/store`（事件溯源存储接口 + SQLite WAL 原子账本 + `UNKNOWN_PENDING` + 熔断阈值）；
  3. 跑通 Go 单元测试，并直接拿主线 A 的 CP0 工件目录做交叉校验通过。
- **退出门槛（Gate M1）**：`go test ./...` 全绿；`ar validate --run-dir <cp0>` 与 Python 校验器结论逐项一致。

### M2 · ACI 工具围栏 + 隔离裁判 + CP0 首题双栈贯通
- **目标**：Python 内环策略接入 Go 的 ACI 工具网关、硬门禁与独立裁判，同时接通 Colab A100 vLLM 端点。
- **关键交付**：
  1. 落 `internal/recipe`（动态参数冻结与 6 原语映射）、`internal/aci`（4 原子工具 + 路径锁 + 编辑后自动轻量静态诊断）与 `internal/stopgates`（3 道硬门禁 + `HARD_RESET`）；
  2. 落 `internal/judge`（Tier 1 Worktree 独立裁判，挂载仓外 `$AR_EVAL_SECRETS_DIR`）；
  3. 跑通 Colab A100 `Qwen2.5-Coder`（vLLM + Prefix Cache 静态前缀结构）动态端点注册与掉线切 Gemini 兜底；
  4. 完成首题 `more_itertools_exactly_n_negative`（及 3 道黄金烟测题）的端到端闭环。
- **退出门槛（Gate M2）**：3 道黄金烟测全过；人工注入“删断言 / 越权写 / 超预算 / 断连” 4 类负例 100% 被 Go 底座正确拦截并保留账本。

### M3 · 多 Worktree 并发树搜索 + 安全沙盒 + 垂类 1 批量实测
- **目标**：从“单题能跑”升级到“并发树搜索 + 物理隔离盲审 + 垂类 1（15+ 题）四维帕累托首跑”。
- **关键交付**：
  1. 落 `internal/scheduler`（多 Git Worktree 并发批跑、`SWE-Search` $K$ 分支并行探索 + 混合打分剪枝、断连续跑）；
  2. 落 `internal/sandbox`（Tier 2 Rootless Docker + gVisor `runsc` + 预建底座镜像缓存）与 `internal/proxy`（Go 外置 Egress 域名白名单与密钥代理）；
  3. 落 `internal/gate`（四维帕累托裁决）+ `workers/python/eval_stats.py`（McNemar / Bootstrap CI）；
  4. 在**垂类 1（Python/Go 后端与库，15+ 私有/防污染题）**完成基线与候选配方对照批跑，产出首份正式 `batch_verdict.json`。
- **退出门槛（Gate M3）**：批次 `infra_error_rate <= 5%`；密钥在沙盒内不可见；产出完整可复核的四维帕累托报告（无论 `keep` 或 `rollback` 均如实留证）。

### M4 · 双轨经验移植（AWM/SIM + RFT）+ TS 拍板台 + 垂类 2 移植首测
- **目标**：验证“学到的经验真的能跨垂类移植”，并上线最小可用 TS 决策工作台。
- **关键交付**：
  1. 落 `workers/python/reflect_gepa_sim.py`：从垂类 1 轨迹中提炼脱敏后的 **AWM 流程模板** + **Google SIM 自改进记忆** 入 `drafts/`；
  2. 落 `workers/python/train_rft_lora.py`：消费垂类 1 盲审 `passed` 轨迹，在 Colab GPU 上跑通首轮 Qwen2.5-Coder RFT LoRA（增量 Checkpoint 落持久存储）；
  3. 落 Go `internal/api` + TS 前端 3 个核心页（事件流回放、MAP-Elites 四维看板、Mode B 审批台）；
  4. 在**垂类 2（TS Web 微应用，Playwright E2E 裁判）**上执行首轮 **A/B 移植对照**（带垂类 1 经验 vs 空白基线）。
- **退出门槛（Gate M4）**：完成至少 1 轮真实 Mode B 人工审核晋升（`drafts/→wiki/`）；给出垂类 1 → 垂类 2 的真实迁移实测数据（含正迁移/负迁移与端到端总成本对比）。

### M5+ · 长期持续演进（跨模块与跨科研领域扩展）
- 接入 `SWE-PRD` 模块（`Spec Compiler` + 下游 `Dispute` 反向打回）与受控蜂群（AAW × Swarm）多角色协作；
- 引入 `Dream-RSI` 历史事件流离线重放剪枝，降低大规模探索成本；
- 扩展至更多科研/大模型训练垂直域（材料、表格、算法优化、GRPO 训练闭环），持续扩充 MAP-Elites 帕累托档案。

---

## 4. A 线与 B 线详细分工、文件所有权与滚动并行表

延续飞书主文档的双线职责基因，但按 **“Go 硬底座 + Python 软智能”** 重新切清文件所有权，确保**零文件冲突、零重复造轮子、严格交叉验收**：

### 4.1 职责与代码目录所有权（单目录单主责）

| 维度 | 主线 A（李昱鹏）· 执行、探索与策略进化 | 主线 B（陈向东）· 契约、账本、隔离裁判与记忆底座 |
| :--- | :--- | :--- |
| **一句话定位** | 让 Agent **干得快、干得准、会多路探索、能从失败里进化** | 让平台 **管得住、算得清、盲审绝对客观、经验跨代可复用** |
| **Go 模块所有权** | `internal/aci/`（4 工具 + 路径锁 + LSP/Tree-sitter 诊断）<br>`internal/stopgates/`（3 道硬门禁 + `HARD_RESET`）<br>`internal/scheduler/`（多 Worktree 并发、`SWE-Search` 树搜索、Colab 端点动态注册与掉线切 Gemini 兜底） | `internal/contracts/`（Schema + 5 条 SHA-256 核验）<br>`internal/store/`（纯 Go SQLite WAL 事件流 + 原子账本 + 全局熔断）<br>`internal/recipe/`（配方冻结与 6 原语映射）<br>`internal/sandbox/` & `internal/proxy/`（Tier 1/2 隔离 + 外置凭据代理）<br>`internal/judge/` & `internal/gate/`（物理隔离盲审 + 四维帕累托）<br>`internal/api/`（供 TS 前端用的 HTTP/SSE 网关） |
| **Python & 数据所有权** | `workers/python/agent_loop/`（复用 Sprint 1 策略循环 + Prefix-Cache 友好 `ContextCompiler` + S1 `Spec Compiler`）<br>`workers/python/reflect_gepa_sim.py`（GEPA 反思器）<br>`workers/python/train_rft_lora.py`（Colab A100 RFT/GRPO 训练脚本） | `contracts/`（8 份 v0.4+ Schema 维护）<br>`eval_packs/`（防污染采题 + 3 题黄金烟测 + 垂类 1/2 题池 + 仓外隐藏断言）<br>`workers/python/eval_stats.py`（McNemar / Bootstrap 统计）<br>双层记忆库 `OKS / SIM` 存储与检索（`kb_public`/`kb_private`、`drafts/→wiki/`） |
| **核心验收责任** | 验收 B 线的 `contracts` / `store` / `judge` / `gate` 接口可用性与真实回放 | 独立复验 A 线的运行产物、硬门禁拦截、树搜索结果与 LoRA 盲审涨点 |

### 4.2 双方唯一耦合面（靠契约锁死，不互相改对方源码）
1. **`contracts/*.schema.json`**：任何字段增改须 A/B 共同评审确认；
2. **`cmd/ar` 公共接口**：B 线提供 `store`（事件追加/预算预留）与 `recipe`（冻结参数）接口，A 线的 `aci` / `scheduler` / `agent_loop` 只调用接口，不直连 SQLite 文件；
3. **`runs/<run_id>/` 工件目录**：A 线只写执行产物，B 线 `judge` 只读校验并产出 `task_trial.json` 与 `batch_verdict.json`。

### 4.3 滚动里程碑并行推进表（A / B 互不空等，过门即接下一项）

| 里程碑 | 主线 A（李昱鹏）并行任务 | 主线 B（陈向东）并行任务 | 汇合验收门槛（Gate） |
| :--- | :--- | :--- | :--- |
| **M1** | 推送 Sprint 1 本地 10 提交至 `open-agent-power/main`；整理 Python `agent_loop` 为 Prefix-Cache 静态前缀结构；准备 Colab A100 vLLM 启动与端点注册脚本 | 初始化 `go.mod` 与 `cmd/ar`；落地 `internal/contracts`（Schema + 5 条 SHA-256）与 `internal/store`（事件流 + 原子账本 + 熔断）；准备 3 道黄金烟测题 | `ar validate` 通过主线 A 的 CP0 工件目录，与 Python 校验器结论 100% 一致 |
| **M2** | 落地 Go `internal/aci`（4 工具 + 路径锁 + LSP/类型诊断）与 `internal/stopgates`（3 硬门禁 + `HARD_RESET`）；接通 Python 策略循环 + Colab A100 vLLM 端点 | 落地 Go `internal/recipe`（6 原语冻结映射）与 `internal/judge`（Tier 1 Worktree 独立裁判，挂仓外隐藏断言）；搭建垂类 1 首批题包 | 跑通 CP0 + 3 道黄金烟测端到端闭环；4 类负例（删断言/越权/超预算/断连）100% 拦截 |
| **M3** | 落地 Go `internal/scheduler`（多 Worktree 并发批跑 + `SWE-Search` $K$ 分支树搜索 + 混合打分剪枝）；执行垂类 1（15+ 题）基线与候选对照批跑 | 落地 Go `internal/sandbox`（Tier 2 Rootless Docker + gVisor + 预建底座镜像）、`internal/proxy`（密钥外置代理）、`internal/gate`（四维帕累托）与 `eval_stats.py` | 垂类 1 跑出首份正式 `batch_verdict.json`（`infra_error <= 5%`，密钥在沙盒内不可见） |
| **M4** | 落地 `reflect_gepa_sim.py` 与 `train_rft_lora.py`，在 Colab GPU 上跑通垂类 1 轨迹 RFT LoRA；执行垂类 2 移植对照批跑 | 落地 OKS/SIM 双层记忆存储与检索、Go `internal/api`（HTTP/SSE）与垂类 2（TS Web 微应用 + Playwright E2E）题包及裁判；协同上线 TS 前端 3 核心页 | 完成首轮 Mode B 人工审核晋升（`drafts/→wiki/`）；拿到垂类 1 → 垂类 2 真实 A/B 迁移实测报告 |

---

## 5. 质量与防翻车检查清单（每周退出必查）

- [ ] **是否造了不该造的轮子？** 检查新增代码是否重复实现了 vLLM / Docker / LSP / SQLite / Schema 校验等已有组件。
- [ ] **Prefix Cache 命中了吗？** 检查 `ContextCompiler` 是否把动态内容误塞进了静态前缀之前。
- [ ] **端到端成本账真实吗？** 反思、重试、整理、训练 CU 是否全部记入账本，无 `unknown` 归零。
- [ ] **三态与隔离守住了吗？** 执行态 / 裁判态 / 晋升态严格分离；Tier 2 绝不静默降级 Tier 1。
- [ ] **黄金烟测过关了吗？** 3 道固定烟测题在每次合入 `main` 前均通过。
