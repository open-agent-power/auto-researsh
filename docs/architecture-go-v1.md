# Auto Research 核心架构收敛书（v1.0 · 定版目标架构）

> **文档状态**：`Proposed / Target Architecture v1.0`（2026-12-05 定版）。本文档定义下一阶段实际可行的目标架构与工程边界，**不代表以下 Go 控制面、新沙盒代理或进化模块已经实现**。当前仓库已有实现为截至 `73e848e`（2026-11-21）的 Python 跨学科平台及待推送的 Sprint 1 Python 原型。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-research-agentarts`  
> **配套执行纲领**：[计划纲领与工程指导书（v1.0）](execution-guide-v1.md)  
> **人类对齐视图**：飞书主文档《Auto Research — 软件工程全生命周期主文档（PRD · SPEC · Sprint 协同台账）》（`v0.4.2`）

---

## 1. 产品定位与第一性原理

### 1.1 一句话定位
- **长期内核（North Star）**：**高性能自主科学推进研究引擎（Auto Research Engine）**——统一承载「研究假设 → 可版本化配方（Recipe）→ 受控执行（Harness）→ 物理隔离真值裁判（Judge）→ 四维帕累托裁决 → 双层记忆复利（OKS + SIM）」。
- **首个打穿的旗舰闭环**：**软件工程全生命周期闭环（SWE Lifecycle）**，从强客观裁判的 `SWE-Dev` 切入，逐步扩展 `SWE-PRD`（含下游反向打回）及其他科研/大模型训练领域。

### 1.2 核心第一性原理（为什么这样设计）
1. **防双向幻觉与防盲从**：真实科研/开发中，人一开始往往理不清全部需求，只能按阶段判断，且中间判断可能“看起来像对的实则有误”。平台不靠超长 Prompt，而是通过**按阶段生效的动态约束参数**从物理层管住 Agent 能用什么工具、能看什么上下文、注入哪些前人经验、何时强制停机交由人拍板。
2. **四层能力封装**：`原子 Tools（ACI） → Skills / 子工作流 → Recipe（对工作流的高级封装 + 动态约束参数包） → 外置 Governance / 隔离 Judge`。
3. **三条前沿实证底线**：
   - **过程轨迹审计优于结果抽查**：只审最终补丁/报告准确率仅 ~53%，必须把带时间戳的不可变事件流（Event Log）纳入裁判与 Mode B 审查；
   - **全链路端到端成本记账**：必须计入生成、试错、反思整理与重试的全部成本，避免“记忆变短但总 Token 翻倍”的假优化；
   - **不求单一全局最优，维护帕累托档案**：用 `MAP-Elites + GEPA` 保留不同问题域与成本/复杂度生态位的精英配方，用 `SIM（自改进记忆）` 按共性 Harness 问题沉淀跨模型换代的改进经验。

---

## 2. 实际可行的黄金技术切分：Go 扛硬底座 · Python 扛软智能 · TS 扛工作台

不为了换语言而重写全部 AI 实验代码，而是按**“硬底座（稳、并发、安全、跨平台）”**与**“软智能（快变、反思、统计、训练）”**做清晰解耦：

| 层级 | 语言 / 形态 | 负责的核心模块 | 核心原则 |
| :--- | :--- | :--- | :--- |
| **契约与工件层** | JSON Schema + YAML + `runs/<run_id>/` | 8 份 v0.4+ 契约（双层 Envelope：统一外层 + 按域插拔 Payload）、`governance.yaml`、5 条 SHA-256 跨文件不变量 | 唯一真相源，语言无关 |
| **高性能硬底座** | **Go**（单二进制 `ar` / `ard`，本机 `go 1.27.4`） | **Event-Sourced 状态机、纯 Go 零 CGO SQLite WAL 原子账本 `store`、多 Worktree/容器并发调度 `scheduler`、ACI 工具与 `stop_gates` 执行网关、Tier 1/2 物理隔离沙盒与 `Egress Proxy`、独立盲审裁判 `judge`、前端 HTTP/SSE `api`** | 彻底消灭 Python `fcntl`、GIL、超时挂死与依赖地狱；密钥永不进沙盒 |
| **软智能与计算面** | **Python**（无状态插件 / Worker，`>=3.11`） | **内环 LLM 决策循环（短期复用并渐进接入 Go 工具/账本）、外环 `GEPA` 反思器与 `SIM` 记忆聚类、`Dream-RSI` 离线事件流重放、统计检验（McNemar / Bootstrap CI）、大模型训练与跨学科科研算子** | 保留最快实验迭代速度与 PyTorch/科研生态，不再承担底座服务与文件锁 |
| **人机决策工作台** | **TypeScript**（`frontend/`） | 事件流轨迹回放画布、`MAP-Elites` 四维帕累托看板、**Mode B 人工拍板台**（需求歧义、OKS/SIM 审核、Recipe `keep/rollback`、反向打回裁决） | 只读展示与显式人工审批信号，绝不隐式触发执行 |

---

## 3. 终极 6 层系统骨架

```mermaid
flowchart TB
    UI["TypeScript 工作台 | 轨迹回放 · MAP-Elites 看板 · Mode B 拍板"] -->|"HTTP / SSE / Signal"| API["Go API 网关 (cmd/ar · internal/api)"]

    subgraph L6["Layer 6 · 进化与双层记忆 (Python 外环 + Go 存储)"]
        ARCHIVE["MAP-Elites 帕累托配方档案 | 按 Domain x 生态位保留精英"]
        EVOLVE["GEPA 反思器 + Dream-RSI 重放 | 读失败轨迹提定向候选"]
        MEM["双层记忆 | 内环 OKS (任务反模式) + 外环 SIM (共性 Harness 问题)"]
    end

    subgraph L5["Layer 5 · 物理隔离治理与裁判 (Go 编排 + Python 统计)"]
        JUDGE["独立盲审裁判 judge | 核 5 条 SHA-256 + 挂载 $AR_EVAL_SECRETS_DIR"]
        GATE["四维帕累托裁决 gate | 安全一票否决 · 5% 故障红线 · 全链路成本"]
        STAT["Python 统计 Worker | McNemar · Bootstrap 95% CI"]
        JUDGE --> GATE
        GATE --> STAT
    end

    subgraph L4["Layer 4 · 可插拔业务模块 (Domain Modules)"]
        MOD["SWE-Dev (L1 机器裁判) / SWE-PRD (L2 门禁+Mode B) / ML-Train & 科研"]
        BP["双向契约 | 正向 Handoff 工件 + 反向 Dispute/Blocker 打回"]
    end

    subgraph L23["Layer 2 & 3 · Go 高性能硬底座 + Recipe 动态映射"]
        RECIPE["recipe 引擎 | 结构骨架 + 动态参数 -> 映射 6 大 Harness 原语"]
        ESM["Event-Sourced 状态机 + 原子账本 store | SQLite WAL · 幂等 · UNKNOWN_PENDING"]
        SCHED["并发调度 scheduler | 多 Worktree 槽位批跑 · 异步长任务心跳 · Mode B 挂起唤醒"]
        ACI["ACI 工具与 stop_gates 执行网关 | 路径锁 · 禁删断言 · HARD_RESET"]
        API --> ESM
        API --> SCHED
        RECIPE --> ACI
        SCHED --> ESM
    end

    subgraph L1["Layer 1 · 安全沙盒与异构算子"]
        SANDBOX["Tier 1 Worktree 冒烟 / Tier 2 Rootless Docker + gVisor (runsc)"]
        PROXY["Go 外置 Egress Proxy | 沙盒断网 · 域名白名单 · 沙盒外注入密钥"]
        PYW["Python 软智能与算子 | LLM 策略循环 · 模型训练 · 科研计算"]
        ACI --> SANDBOX
        SANDBOX --> PROXY
        SCHED --> PYW
        PYW -->|"受控调用 ACI / 记账"| ACI
    end

    ESM -->|"只读工件 runs/run_id/"| JUDGE
    GATE --> ARCHIVE
    ARCHIVE --> EVOLVE
    EVOLVE --> MEM
    MEM -.-> RECIPE
    MOD --> RECIPE
```

---

## 4. 核心模块工程规格（怎么做才真的能落地）

### 4.1 Go 硬底座核心模块（`cmd/ar` + `internal/`）

1. **`internal/contracts`（契约与哈希守门人）**
   - 100% 向下兼容飞书 v0.4 的 8 份 JSON Schema；同时支持双层 Envelope（统一外层字段 + `domain` 内层载荷）。
   - 强制校验 5 条跨文件 SHA-256 不变量（`recipe_content_sha256`、`resolved_recipe_sha256`、双仓 commit 分离、`run_id` 防覆盖、`patch_sha256`），任一不符直接非零退出。
2. **`internal/store`（事件溯源 + 原子账本）**
   - 采用纯 Go 零 CGO 的 SQLite 驱动（`modernc.org/sqlite`，WAL 模式），对外抽象 `Store` 接口（未来多机无缝切 Postgres）。
   - **Event-Sourced 事件流**：每一步 `PromptSent`、`ToolCalled`、`StopGateBlocked`、`HardReset`、`HumanSignal` 均以不可变事件落盘 + 定期快照，支持时间旅行回放、断连恢复与 `Dream-RSI` 离线重放。
   - **保守预算账本**：写前原子预留 `RESERVED`，`request_id` 幂等禁重发，崩溃/超时未回执一律转 `UNKNOWN_PENDING` 按预估上限冻结，永不自动归零退还。
3. **`internal/recipe`（动态约束映射器）**
   - 配方拆为两层：**稳定结构骨架**（Stage Graph + 绑定的 Skills / ACI 工具集 / 裁判等级）+ **动态参数向量**。
   - 确定性冻结为 `resolved_recipe.json`，将参数精确映射到 **6 大 Harness 控制原语**：`ContextCompiler`（视野/截断/重置摘要）、`ToolPolicy`（ACI 白名单与 `owned_paths` 写锁）、`MemoryHook`（OKS 召回策略）、`LoopControl`（步数/粒度/并发）、`StopGates & Recovery`（硬拦截与反盲从停机）、`ModelRouter`（按阶段选模型）。
4. **`internal/aci` & `internal/stopgates`（受控工具与硬门禁网关）**
   - 对外暴露标准本地接口（CLI / 本地 HTTP / MCP），供 Python 策略循环或后续 Go 循环调用。
   - 提供 LLM 友好的 **ACI 原语**（带行号窗口阅读、精确编辑、受控搜索、有界命令执行），内置三道硬门禁（禁删改断言/加 skip、禁越权路径写、禁超行未验证改动）与 `HARD_RESET`（`git reset --hard` + 清空污染上下文 + 保留失败摘要与累计预算）。
5. **`internal/scheduler`（高并发耐久调度器）**
   - 管理“任务 × 配置 × 重复序号”固定槽位，基于多 Git Worktree 实现真并行批跑（重叠 `owned_paths` 服务端直接拒派）。
   - **统一兼容短任务与长任务**：支持 `AwaitingSignal`（等 Mode B 人工拍板，可安全释放容器）与 `AwaitingJob`（等 Python GPU 训练/重计算心跳回执，重启按 `job_id` 对账续跑）。
6. **`internal/sandbox` & `internal/proxy`（物理隔离与防泄露边界）**
   - **Tier 1**：本地独立 Worktree，仅限可信源 `smoke` 冒烟；
   - **Tier 2**：Rootless Docker + gVisor（`runsc`）隔离容器，禁外网、限 CPU/RAM/PID、只读挂载基线与仓外 `$AR_EVAL_SECRETS_DIR`，宿主无容器运行时直接报错中止，**严禁静默降级**；
   - **Go 外置 Egress Proxy**：所有 LLM API Key 与 GitHub Token 留在沙盒外部，沙盒仅允许通过代理访问白名单域名，由代理在外侧注入鉴权头。
7. **`internal/judge` & `internal/gate`（独立裁判与四维帕累托）**
   - `judge` 与执行侧物理隔离，先验 5 条 SHA-256 与过程轨迹完整性，再运行隐藏断言与全量既有回归，输出 6 种标准终态（`passed / failed / patch_apply_failed / stop_gate_blocked / budget_exceeded / infra_error`）。
   - 支持**裁判分级插件**：`L1` 强客观机器裁判（SWE-Dev / 训练）、`L2` 规则门禁（SWE-PRD 一致性检查）、`L3` 延迟人类/外部数据裁判（Mode B）。
   - `gate` 聚合并执行四维帕累托裁决（安全回归一票否决、故障率 `>5%` 整批作废、独立题 `<15` 或重复 `<3` 必判 `inconclusive`、计入全链路端到端成本），必要时调用 Python 统计 Worker 算 McNemar / Bootstrap 95% CI。

### 4.2 Python 软智能与进化面（`workers/python/`）
- **内环决策循环（短期复用）**：直接复用并精简主线 A 的 Sprint 1 LLM 循环，通过 Go 提供的 ACI/Store 网关执行工具与记账，无需停工等待全量重写。
- **外环进化引擎**：实现 **MAP-Elites 帕累托档案 + GEPA 反思诊断 + 双层记忆（内环 OKS + 外环 Google SIM）**，读取失败轨迹并生成定向配方/知识候选，经 `gate` 盲审和 Mode B 审核后晋升。
- **科学计算与大模型训练 Worker**：按标准 JSON 输入输出协议执行 PyTorch 训练、科学数据算子与统计学检验。

### 4.3 TypeScript 工作台（`frontend/`）
- 直连 Go `internal/api`（HTTP + SSE），第一版只聚焦 **3 个高价值页面**：
  1. **事件流与轨迹回放页**：实时查看 Stage 切换、ACI 工具调用、硬门禁拦截与 `HARD_RESET`；
  2. **MAP-Elites 四维帕累托看板**：按配方簇对比安全性、交付率（`pass@1`/`pass^3`）、端到端成本与复杂度；
  3. **Mode B 人工拍板台**：集中处理需求歧义确认、下游 `Dispute` 反向打回、OKS `drafts/→wiki/` 与 SIM 审核、Recipe `keep/rollback` 签字。

---

## 5. 仓库目录与物理隔离规范（同仓过渡，暂不拆仓）

```text
auto-research-agentarts/
├── contracts/              # 语言无关 JSON Schema（v0.4+，唯一真相源）
├── eval_packs/             # catalog.yaml、governance.yaml（不含隐藏断言）
├── cmd/ar/                 # Go 单二进制入口（ar CLI + ard Daemon）
├── internal/               # Go 高性能硬底座（严禁反向依赖 src/autoresearch）
│   ├── contracts/          # Schema 与 5 条 SHA-256 核验
│   ├── store/              # 纯 Go SQLite WAL 事件溯源与原子账本
│   ├── recipe/             # 配方冻结与 6 大 Harness 原语映射
│   ├── aci/                # 受控工具执行与路径锁
│   ├── stopgates/          # 三道硬门禁与 HARD_RESET
│   ├── scheduler/          # 多 Worktree 并发批跑与异步长任务调度
│   ├── sandbox/            # Tier 1 Worktree / Tier 2 Rootless Docker + gVisor
│   ├── proxy/              # Go 外置 Egress 域名白名单与凭据代理
│   ├── judge/              # 物理隔离盲审裁判与轨迹审计
│   ├── gate/               # 四维帕累托裁决器
│   └── api/                # HTTP / SSE 服务
├── workers/python/         # 轻量 Python：LLM 策略循环、GEPA/SIM 外环、统计与训练 Worker
├── frontend/               # TypeScript 决策工作台
├── docs/
│   ├── architecture-go-v1.md   # 本总架构收敛书
│   └── swe/                    # SWE 专项 PRD / SPEC / TASKS_AND_TESTS
└── src/autoresearch/       # [历史冻结参考区] 旧跨学科 Python 平台与 Sprint 1 原型
```

---

## 6. 务实的 3 阶段最小可行落地路径（MVP 怎么切第一刀）

1. **阶段 1（第 1–2 周 · 最小硬底座闭环）**
   - 接收主线 A 推入 `open-agent-power/main` 的 Sprint 1 Python 原型作为 CP0 对标基准；
   - 初始化 Go 模块，先落 4 个最高价值硬模块：**`contracts`（Schema+SHA-256）+ `store`（纯 Go SQLite WAL 事件流与原子账本）+ `aci/stopgates`（受控工具网关与硬重置）+ `judge`（Tier 1 独立裁判）**；
   - Python 内环策略循环直接对接 Go 网关，在首题 `more_itertools_exactly_n_negative`（CP0）上跑通并产出 100% 通过校验的 `runs/<run_id>/`。
2. **阶段 2（第 3–4 周 · 并发、安全与四维帕累托）**
   - Go 补齐 `scheduler`（多 Worktree 并发批跑与断连续跑）、`sandbox`（Tier 2 Rootless Docker + gVisor）、`proxy`（密钥外置代理）与 `gate`（四维帕累托）；
   - Python 接上统计 Worker（McNemar / Bootstrap）与首批 `GEPA + SIM` 反思诊断脚本，跑通 15+ 题 `SWE-Dev` 批评测并产出首份正式 `batch_verdict.json`。
3. **阶段 3（第 5–6 周 · 工作台与跨模块/跨领域扩展）**
   - TS 前端接通 Go `api`，上线轨迹回放、帕累托看板与 Mode B 审批台；
   - 接入第二个可插拔模块 `SWE-PRD`（含下游 `Dispute` 反向打回）以及第一个 Python 科研/训练 Worker，完成“自主科研引擎 + SWE 旗舰闭环”的全链路贯通。

### 团队双线分工建议
- **主线 A（李昱鹏）**：Python 内环策略与 `GEPA` 反思器 + Go `aci`/`stopgates`/`scheduler`（执行、护栏与并发批跑）；
- **主线 B（陈向东）**：Go `contracts`/`store`/`recipe`/`sandbox`/`proxy`/`judge`/`gate`（契约、账本、沙盒、盲审与帕累托）+ OKS/SIM 记忆与 Python 统计/科研 Worker；
- **前端**：TS 工作台对接 Go `internal/api`。

---

## 7. v1.1 深化补充：超越 Harness 的闭环发动机、算力飞轮与受控蜂群

为避免系统停留在“仅仅是一个稳健的 Harness 壳子”，本节明确打通软件工程自闭环、跨垂类经验移植、多级显卡算力协同以及多 Agent 协作机制的落地规格。

### 7.1 超越 Harness 的三大闭环发动机
1. **`Spec Compiler`（规格驱动起点 · SDD）**：S1 阶段将模糊需求编译为结构化 `spec.json`（`invariants`、`non_goals`、`acceptance_criteria`、`ambiguities`）。任一 `severity == "high"` 歧义触发 `AwaitingHumanSignal` 暂停交 Mode B 拍板，严禁带着模糊前提进入编码。
2. **`SWE-Search` 树搜索 + 混合验证（超越线性重试）**：Go `scheduler` 为同一任务派生 $K=3\text{–}4$ 个并行 Git Worktree，并发调用本地显卡 vLLM 探索不同实现路径；由混合价值函数（`硬信号：编译/测试/回归通过率` + `软信号：Critic 根因对齐度`）剪枝死路，最优分支送入物理隔离 `judge`。
3. **双轨跨垂类经验移植（防负迁移）**：
   - **非参数轨道（AWM + ExpeL + Google SIM）**：严禁直接迁移原始代码 Diff；抽离仓库名与路径后，沉淀**通用子流程模板（AWM）**、**自然语言反模式（ExpeL）**与**按共性 Harness 故障聚类的自改进记忆（SIM）**，存入 SQLite FTS5 + 向量索引；
   - **参数轨道（RFT LoRA / GRPO）**：所有通过物理隔离 `judge` 且零 `stop_gate` 违规的 `trace.jsonl` 自动脱敏入库，离线在 GPU 上对本地模型做 RFT LoRA 或基于测试真值奖励的 GRPO，再经 `validation` 盲审与四维帕累托验证后晋升。

### 7.2 两个跨栈起步垂类（验证“学会经验 → 成功移植”）
- **垂类 1（练兵场）**：Python / Go 后端 API、CLI 与数据处理库（规格清晰、单测与回归 100% 客观，快速积累首批高质量轨迹与 AWM/SIM/LoRA 资产）。
- **垂类 2（移植验收场）**：TypeScript 全栈 Web 微应用（或数据处理/ML Pipeline），采用 `tsc + 接口集成 + Playwright E2E` 裁判，通过严格的 **A/B 对照（带垂类 1 移植经验 vs 空白基线）** 验证正迁移、杜绝过拟合。

### 7.3 算力梯队协同（Google Ultra / Colab 易失 GPU + 强推理 API）
- **核心前提**：A100 40GB 及更高规格显卡均来自 **Google AI Ultra / Colab 云端临时实例**（会空闲断连、超时回收、公网隧道 URL 变更、重启清空本地盘、消耗 CU）。
- **控制面与算力面解耦**：Go 控制面（`ard` + SQLite 事件流/账本）运行在常驻 Linux 节点；Colab GPU 仅作为**可随时拔线的无状态推理/训练 Worker**，启动后注册临时端点，断连时 Go 调度器按槽位保断点或自动切回 API 兜底。
- **训练与冷启动防丢**：Qwen2.5 权重缓存于持久盘/网盘避免重复下载烧 CU；RFT/GRPO 训练按步数增量落盘 Checkpoint 到持久存储。
- **强弱协同**：Colab GPU 跑 vLLM（Qwen2.5-Coder 多分支并行探索）与离线 RFT/GRPO 训练；Ultra 强推理 API 精准用于 S1 规格澄清、GEPA/SIM 反思提炼与困难分支 Critic。

### 7.4 容易漏掉的 5 项生产级工程红线
1. **代码理解基础设施（Tree-sitter Repo Map + LSP 诊断）**：Go ACI 层在 `apply_edit` 后自动触发轻量 LSP/类型检查（`gopls`/`pyright`/`tsc --noEmit`），亚秒级拦截类型与引用错误，避免只靠纯文本 `grep` 盲改。
2. **Prefix Cache 友好编译**：`ContextCompiler` 严格遵循“静态前缀在前（系统契约 + 工具定义 + 冻结 Repo Map），动态内容在后（OKS/SIM 召回 + 实时报错）”，最大化 vLLM 与 Gemini API 的前缀缓存命中率。
3. **环境可复现与预建底座镜像**：评测题按仓库预构建不可变底座镜像（Digest 锁定）+ 本地包缓存代理，避免每次现装依赖触发超时与 `infra_error`。
4. **防题库污染（Task Harvester）**：持续从模型知识截断日期后的新 PR 或自有真实项目生成私有 `fail2pass` 题包，不依赖可能已被预训练背过的老题。
5. **全局熔断与黄金烟测（Circuit Breaker & Canary）**：Go `store` 强制设置单批/单日美元与 CU 硬上限及连续故障熔断；任何底座、配方或 LoRA 变更先过 3 题黄金烟测再放行大批量跑。

### 7.5 多 Agent 协同：AAW 动态工作流 × 受控蜂群（Controlled Swarm）
融合已有 **Adaptive Agent Workflow（AAW）** 的角色纪律与 **蜂群（Swarm）** 的高并发协同形态，作为 Go 引擎原生的多 Agent 协作模型：
1. **共享事件黑板（Shared Board）**：基于 `internal/store` 的不可变事件流，Coordinator 与各专职 Worker（Architect / Author / Critic / Verifier）共享契约、阻塞与产物引用，不靠主控逐条人工转述。
2. **按角色物理隔离工作区**：写代码的 Author 各自持有独立 `git worktree` + `owned_paths` 写锁；读代码/独立评审的 Verifier 只读共享视图，彻底杜绝并发覆盖与“自己审自己”。
3. **异构模型按角色绑定**：规划/评审节点绑强模型（Ultra），高频编码/检索/测试节点绑本地 A100 Qwen2.5，支持按配额或任务难度动态切模。
4. **事件驱动唤醒（零空转）**：Worker 交付后进入 `waiting` 休眠（零 Token 消耗），仅在被 `@mention`、收到下游 `Dispute` 打回或 Mode B 人工信号时唤醒。
5. **防卡死监控（Stall Monitor）**：轻量定时巡检器识别死循环或长时间无进展节点，自动触发 `HARD_RESET` 或交由 Coordinator/Mode B 介入。

