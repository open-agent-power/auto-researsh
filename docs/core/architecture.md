# Auto Research 核心架构收敛书（v1.2 · 定版目标架构）

> **文档状态**：`Proposed / Target Architecture v1.2`（2026-12-05 修订）。本文档定义下一阶段实际可行的目标架构与工程边界，已完成模块以 `internal/` 代码与测试为准，未落地模块保持 `Proposed` 标记。当前仅对标主仓 `feat/go-engine-v1` 与截至 `73e848e`（2026-11-21）的历史归档对照。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-research-agentarts`  
> **核心原则**：[核心原则与双轨松紧机制（v1.0）](principles.md)  
> **配套分工纲领**：[分工、里程碑与 8 项纠偏（v1.2）](execution-and-division.md)  
> **历史归档区**：[历史归档说明](../archive/README.md)（仅只读追溯，不干扰当前工程）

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

## 2. 实际可行的黄金技术切分：Go 扛硬底座与执行内环 · Python 扛重脑反思与统计 · TS 扛工作台

按**“高频执行与硬底座一体化收归 Go”**与**“低频重脑反思/统计/训练留在 Python”**做极简解耦，彻底消灭每步思考、调工具、记账都要 Go ↔ Python 跨进程通信的胶水协议与死锁隐患：

| 层级 | 语言 / 形态 | 负责的核心模块 | 核心原则 |
| :--- | :--- | :--- | :--- |
| **契约与工件层** | JSON Schema + YAML + `runs/<run_id>/` | 8 份 v0.4+ 契约（核心强校验 + `experimental_params: map[string]any` 扩展槽）、`governance.yaml`、5 条 SHA-256 跨文件不变量、`WorkspaceExecutor` 接口 | 唯一真相源，既锁死底线又不卡实验微调 |
| **高性能硬底座 & 执行内环** | **Go**（单二进制 `ar` / `ard`） | **Event-Sourced 状态机与 SQLite WAL 原子账本 `store`、动态配方 `recipe`、纯 Go LLM 内环 `agentloop`（直连 vLLM / Gemini OpenAI HTTP API）、多 Worktree 树搜索 `scheduler`（每节点独立构建缓存 + `git clean -fdx`）、ACI 工具网关 `aci`（基于 `WorkspaceExecutor` + 无状态 CLI 诊断）、硬门禁 `stopgates`、Tier 1/2 隔离 `sandbox`（前 4 周标准强化 Docker，gVisor 入 P2）与 `Egress Proxy`、独立盲审 `judge`、四维帕累托 `gate`**；`api` 在 M4+ 按需接入 | `scheduler → agentloop → stopgates → aci → store` 纯 Go 闭环，零跨进程胶水与 `fcntl`/GIL 泥潭 |
| **低频重脑智能面** | **Python**（无状态批处理 Worker，`>=3.11`） | **外环 `GEPA` 反思器与 `AWM/SIM` 记忆提炼（`reflect_gepa_sim.py`）、统计学检验 `eval_stats.py`（McNemar / Bootstrap CI）、公开题库采集与基线脚本**；离线 `RFT LoRA / GRPO`（`train_rft_lora.py`）与科研重算子移入 **P2**（攒够 100+ 盲审 `passed` 轨迹后触发） | 只做低频批处理重脑与科学算子，不再承担高频执行循环与底座锁 |
| **人机决策工作台** | **TypeScript**（`frontend/`，**M4+ 接入**） | 事件流轨迹回放画布、`MAP-Elites` 四维帕累托看板、**Mode B 人工拍板台** | 前 3 周专注纯 CLI + `runs/` JSON 闭环；M3 跑通后再套前端壳，绝不阻塞核心链路 |

---

## 3. 终极 6 层系统骨架

```mermaid
flowchart TB
    UI["TS 工作台 (M4+ 套壳) | 轨迹回放 · MAP-Elites · Mode B"] -.->|"HTTP / SSE (M4+)"| API["Go API 网关 internal/api (M4+)"]
    CLI["Go CLI (ar) + runs/ JSON 工件 | M1-M3 核心通路"] --> ESM

    subgraph L6["Layer 6 · 非参数进化与双层记忆 (Python 外环 + SQLite FTS5)"]
        ARCHIVE["MAP-Elites 帕累托配方档案 | 按 Domain x 生态位保留精英"]
        EVOLVE["GEPA 反思 + Recipe 变异 | 读失败轨迹提候选 (RFT/GRPO 入 P2)"]
        MEM["双层记忆 | 内环 OKS (任务反模式) + 外环 SIM (共性 Harness 问题)"]
    end

    subgraph L5["Layer 5 · 物理隔离治理与裁判 (Go 编排 + Python 统计)"]
        JUDGE["独立盲审裁判 judge | 核 5 条 SHA-256 + 挂载 $AR_EVAL_SECRETS_DIR"]
        GATE["四维帕累托裁决 gate | 安全一票否决 · 5% 故障红线 · 全链路成本"]
        STAT["Python 统计 Worker (eval_stats.py) | McNemar · Bootstrap 95% CI"]
        JUDGE --> GATE
        GATE --> STAT
    end

    subgraph L4["Layer 4 · 可插拔业务模块 (Domain Modules)"]
        MOD["SWE-Dev (L1 机器裁判) / SWE-PRD (L2 门禁+Mode B) / ML & 科研"]
        BP["双向契约 | 正向 Handoff 工件 + 反向 Dispute/Blocker 打回"]
    end

    subgraph L23["Layer 2 & 3 · 纯 Go 高性能控制面与执行闭环"]
        RECIPE["recipe 引擎 | 核心强校验 + experimental_params 扩展槽 -> 6 原语"]
        ESM["Event-Sourced 状态机 + 原子账本 store | SQLite WAL · UNKNOWN_PENDING"]
        SCHED["并发调度 scheduler | 树搜索 Worktree + 独立构建缓存 GOCACHE/TMPDIR"]
        LOOP["纯 Go 内环 agentloop | 直连 vLLM/Gemini OpenAI HTTP + Prefix Cache"]
        ACI["ACI 工具与 stopgates | WorkspaceExecutor + 无状态 CLI 诊断 + git clean -fdx"]
        API -.-> ESM
        RECIPE --> LOOP
        SCHED --> LOOP
        LOOP --> ACI
        SCHED --> ESM
    end

    subgraph L1["Layer 1 · 物理隔离执行与异构算力"]
        EXEC["contracts.WorkspaceExecutor | Tier 1 Worktree <-> Tier 2 标准强化 Docker"]
        PROXY["Go 外置 Egress Proxy | 沙盒断网 · 域名白名单 · 沙盒外注入密钥"]
        VLLM["Colab A100 vLLM (OpenAI HTTP) / Gemini API 兜底"]
        ACI --> EXEC
        EXEC --> PROXY
        LOOP --> VLLM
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

1. **`internal/contracts`（契约、哈希守门人与 `WorkspaceExecutor` 抽象）**
   - 100% 向下兼容飞书 v0.4 的 8 份 JSON Schema；同时在 Recipe 与 ResolvedRecipe Schema 中预留 **`experimental_params: map[string]any`** 扩展槽——核心不可变字段（模型、预算、步数、未验证 diff 上限、工具集）强校验，实验期微调参数进扩展槽，**照常计入 `recipe_content_sha256` 保复现但不阻塞实验迭代**。
   - **Day-1 定义 `WorkspaceExecutor` 接口（`internal/contracts/executor.go`）**：统一约束 `WorkspaceRoot / ReadFile / WriteFile / ListFiles / Exec`（含独立 `BuildCacheDir`），让 `internal/aci` 零感知宿主机或容器底层，M3 切入 Docker 时 `aci` 代码零改动。
   - 强制校验 5 条跨文件 SHA-256 不变量（`recipe_content_sha256`、`resolved_recipe_sha256`、双仓 commit 分离、`run_id` 防覆盖、`patch_sha256`），任一不符直接非零退出。
2. **`internal/store`（事件溯源 + 原子账本）**
   - 采用纯 Go 零 CGO 的 SQLite 驱动（`modernc.org/sqlite`，WAL 模式）并抽象 `Store` 接口（当前已有 `FileStore` 零依赖兜底）。
   - **Event-Sourced 事件流** + **保守预算账本**（写前 `RESERVED`、`request_id` 幂等、超时/崩溃转 `UNKNOWN_PENDING` 冻结、全局美元/CU 硬熔断）。
3. **`internal/recipe`（动态约束映射器）**
   - 确定性冻结为 `resolved_recipe.json`，将核心参数与 `experimental_params` 一并透传映射到 **6 大 Harness 控制原语**（`ContextCompiler` / `ToolPolicy` / `MemoryHook` / `LoopControl` / `StopGates` / `ModelRouter`）。
4. **`internal/agentloop`（纯 Go LLM 执行内环 · 新划归 Go）**
   - 直接以 Go 调用 vLLM / Gemini 的 OpenAI 兼容 HTTP API，彻底取代跨进程 Python `agent_loop`，打通 `scheduler → agentloop → stopgates → aci → store` 纯 Go 纵向闭环。
   - 内置 Prefix-Cache 友好上下文拼接器与 S1 阶段 `Spec Compiler`（发现 `high` 歧义挂起交人拍板）；被 `ar check-boundaries` 纳入执行防火墙，严禁导入 `judge`/`gate`。
5. **`internal/aci` & `internal/stopgates`（受控工具与硬门禁网关）**
   - `aci` 通过 `contracts.WorkspaceExecutor` 执行阅读（行号窗口）、精确替换（`owned_paths` 锁）、受控搜索与有界命令，**编辑后调用无状态 CLI 诊断（`go vet` / `pyright --outputjson` / `tsc --noEmit`）**；常驻 LSP（`gopls` 等）移入 **P2**，省去多 Worktree 下 90% 僵尸进程与索引管理成本。
   - `stopgates` 强制三道硬门禁（禁删改断言/加 skip、禁越权路径写、禁超行未验证改动）；`HARD_RESET` 强制执行 `git reset --hard` + **`git clean -fdx`（保留只读依赖缓存目录）**，清除编译残余但保留累计预算与失败摘要。
6. **`internal/scheduler`（高并发树搜索与独立构建隔离调度器）**
   - 管理“任务 × 配置 × 重复序号”固定槽位与 `SWE-Search` $K$ 分支并行树搜索，重叠 `owned_paths` 服务端直接拒派。
   - **节点级环境防污染**：每个并行 Worktree / 树节点强制绑定独立的临时构建与缓存目录（`GOCACHE`、`TMPDIR`、`PYTHONPYCACHEPREFIX`），杜绝仅靠 `git worktree` 引发的跨分支测试污染。
   - 兼容 `AwaitingSignal`（Mode B 人工信号）与 `AwaitingJob`（Python 外环批处理/P2 训练长任务心跳），统筹 Colab A100 vLLM 动态端点注册与断线自动切回 Gemini API 兜底。
7. **`internal/sandbox` & `internal/proxy`（物理隔离与防泄露边界）**
   - **Tier 1**：本地独立 Worktree，仅限可信源 `smoke` 冒烟；
   - **Tier 2（前 4 周稳妥基线）**：采用**标准 Docker 强隔离**（`--network=none` + `--read-only` 根文件系统 + 非 root `--user` + CPU/RAM/PID 硬限额 + 只读挂载基线与仓外 `$AR_EVAL_SECRETS_DIR`），宿主无 Docker 直接报错中止，**严禁静默降级**；**Rootless Docker + gVisor（`runsc`）移入 P2** 演进，避免前期因内核与挂载权限卡死主流程；
   - **Go 外置 Egress Proxy**：API Key 与 GitHub Token 留在容器外侧，沙盒仅允许经代理解析白名单域名并由外侧注头。
8. **`internal/judge` & `internal/gate`（独立裁判与四维帕累托）**
   - `judge` 先验 5 条 SHA-256 与过程轨迹完整性，再运行隐藏断言与全量既有回归，输出 6 种标准终态（`passed / failed / patch_apply_failed / stop_gate_blocked / budget_exceeded / infra_error`）；支持 `L1 / L2 / L3` 裁判分级。
   - `gate` 聚合并执行四维帕累托裁决（安全回归一票否决、故障率 `>5%` 整批作废、独立题 `<15` 或重复 `<3` 必判 `inconclusive`、计入全链路端到端成本），必要时调用 `workers/python/eval_stats.py` 算 McNemar / Bootstrap 95% CI。

### 4.2 Python 低频重脑智能面（`workers/python/`）
- **保留低频、批处理、高迭代收益模块**（不再运行高频内环 `agent_loop`）：
  - **`reflect_gepa_sim.py`**：外环 **GEPA 反思器 + AWM 子流程抽象 + Google SIM 自改进记忆 + Recipe 参数/扩展槽变异**，作为前 4 周小样本（15–50 题）进化主力；
  - **`eval_stats.py`**：配对 McNemar 检验与 Bootstrap 95% 置信区间统计脚本；
  - **公开题库采集与基线运行器**：基于近期 PR / 公共基准生成公开 `catalog.yaml` 题包并跑零样本基线（严禁触碰仓外 `$AR_EVAL_SECRETS_DIR`）；
  - **`train_rft_lora.py`（P2）**：待攒够 **100+ 经隔离裁判 `passed` 轨迹** 后，在 H100/G4 或 Colab 高配 GPU 上启动离线 RFT LoRA / GRPO 训练，不在前 4 周小样本期强上防过拟合与 OOM。

### 4.3 TypeScript 工作台（`frontend/`）与 `internal/api`（M4+ 套壳）
- **M1–M3 关键路径移出 API 与前端**：前 3 周聚焦用 **纯 CLI（`ar`）+ `runs/<run_id>/` JSON 工件** 打通「Go 执行 → SQLite 账本 → Docker 盲审 → 四维帕累托出分」最小闭环；
- **M4+ 套壳上线** `internal/api`（HTTP + SSE）与 `frontend/` **3 个高价值页面**：事件流与轨迹回放页、MAP-Elites 四维帕累托看板、Mode B 人工拍板台。

---

## 5. 仓库目录与物理隔离规范（同仓过渡，暂不拆仓）

```text
auto-research-agentarts/
├── contracts/              # 语言无关 JSON Schema（v0.4+，含 experimental_params 扩展槽）
├── eval_packs/             # catalog.yaml、governance.yaml（不含仓外隐藏断言）
├── recipes/                # 可版本化源配方（如 R-SWE-02-DEFECT-REPAIR.json）
├── cmd/ar/                 # Go 单二进制入口（ar CLI + ard Daemon）
├── internal/               # Go 高性能硬底座 & 执行内环（严禁反向依赖 src/autoresearch）
│   ├── contracts/          # Schema、WorkspaceExecutor 接口与 5 条 SHA-256 核验
│   ├── store/              # SQLite WAL / FileStore 事件溯源与原子账本
│   ├── recipe/             # 配方冻结、experimental_params 透传与 6 原语映射
│   ├── agentloop/          # 纯 Go LLM 内环、Prefix Cache 编译与 S1 Spec Compiler
│   ├── aci/                # 基于 WorkspaceExecutor 的受控工具 + 无状态 CLI 诊断
│   ├── stopgates/          # 三道硬门禁与 git clean -fdx HARD_RESET
│   ├── scheduler/          # 多 Worktree 并发树搜索（节点独立构建缓存隔离）
│   ├── sandbox/            # Tier 1 Worktree / Tier 2 标准强化 Docker（gVisor 入 P2）
│   ├── proxy/              # Go 外置 Egress 域名白名单与凭据代理
│   ├── judge/              # 物理隔离盲审裁判与轨迹审计
│   ├── gate/               # 四维帕累托裁决器
│   └── api/                # HTTP / SSE 服务（M4+ 接入）
├── workers/python/         # 轻量 Python 重脑：GEPA/SIM 反思、eval_stats 统计、P2 RFT 训练
├── frontend/               # TypeScript 决策工作台（M4+ 套壳）
├── docs/
│   ├── core/                   # 唯一活跃核心文档夹（principles / architecture / execution-and-division / reuse-catalog）
│   ├── experiments/            # 当前有效试验台账（过期即移 archive/experiments/）
│   └── archive/                # 只读历史归档（legacy-interdisciplinary + 过期试验）
└── src/autoresearch/           # [历史冻结参考区] 旧跨学科 Python 平台与 Sprint 1 原型
```

---

## 6. 务实的 3 阶段最小可行落地路径（纯 CLI 先打穿，前端与重训练入后续）

1. **阶段 1（M1–M2 · 纯 Go 执行闭环与 Tier 1 盲审）**
   - 吸收 Sprint 1 Schema/评测包作为基线，落 `contracts`（含 `WorkspaceExecutor` + `experimental_params`）、`store`、`recipe`、`judge`、`aci`、`stopgates`；
   - 主线 A 直接写纯 Go `internal/agentloop` 接入 OpenAI 兼容 HTTP（Colab A100 vLLM / Gemini 兜底），在 **3 道黄金烟测** 上用纯 CLI（`ar`）+ `runs/<run_id>/` 打通「Go 执行 → 账本 → Tier 1 盲审」。
2. **阶段 2（M3 · 并发树搜索 + 标准强化 Docker + 垂类 1 首跑）**
   - Go 补齐 `scheduler`（多 Worktree + 独立 `GOCACHE/TMPDIR` + `SWE-Search`）、`sandbox`（标准 Docker `--network=none --read-only --user`）、`proxy`（密钥外置代理）与 `gate`（四维帕累托）；
   - Python 落 `eval_stats.py`（McNemar / Bootstrap）并跑通 15+ 题 `SWE-Dev` 批跑，产出首份正式 `batch_verdict.json`（**零前端依赖**）。
3. **阶段 3（M4 & P2 · 非参数进化、TS 工作台与重型 P2 升级）**
   - **M4 主打稳健非参数进化**：落 Python `reflect_gepa_sim.py`（GEPA + OKS/SIM + Recipe 变异），先在垂类 2（TS Web 微应用 + Playwright E2E）验证正迁移，同时可并行给 `runs/` 套上 Go `internal/api` + TS 3 核心页；
   - **P2 演进项**（不卡前 4 周主线）：常驻 LSP（`gopls` 等）、Rootless Docker + gVisor（`runsc`）、积满 **100+ 盲审 `passed` 轨迹** 后的 RFT LoRA / GRPO 训练（`train_rft_lora.py`）。

### 团队双线极简切分（A 造工具/选手 · B 做考场/评测）
- **主线 A（李昱鹏 · 选手/工具侧）**：纯 Go 执行引擎与探索（`agentloop` / `aci` / `stopgates` / `scheduler`）、使用/演进 `store` 与 `recipe`（首版已由 B 搭好交付）、Python 进化反思（`reflect_gepa_sim.py` / P2 `train_rft_lora.py`），产出标准 `runs/<run_id>/` 答卷；
- **主线 B（陈向东 · 考场/评测侧）**：交卷协议与执行接口（`contracts` / `WorkspaceExecutor`）、题库与仓外秘密断言（`eval_packs` / `$AR_EVAL_SECRETS_DIR`）、标准强化 Docker 考场（`sandbox` / `proxy`）、盲审阅卷与裁决（`judge` / `gate` / `eval_stats.py`），输出客观 `task_trial.json` 与 `batch_verdict.json`（前 3 周不背 `internal/api/` 与前端）。

---

## 7. v1.1 深化补充：超越 Harness 的闭环发动机、算力飞轮与受控蜂群

为避免系统停留在“仅仅是一个稳健的 Harness 壳子”，本节明确打通软件工程自闭环、跨垂类经验移植、多级显卡算力协同以及多 Agent 协作机制的落地规格。

### 7.1 超越 Harness 的三大闭环发动机
1. **`Spec Compiler`（规格驱动起点 · SDD）**：S1 阶段将模糊需求编译为结构化 `spec.json`（`invariants`、`non_goals`、`acceptance_criteria`、`ambiguities`）。任一 `severity == "high"` 歧义触发 `AwaitingHumanSignal` 暂停交 Mode B 拍板，严禁带着模糊前提进入编码。
2. **`SWE-Search` 树搜索 + 混合验证（超越线性重试）**：Go `scheduler` 为同一任务派生 $K=3\text{–}4$ 个并行 Git Worktree，并发调用本地显卡 vLLM 探索不同实现路径；由混合价值函数（`硬信号：编译/测试/回归通过率` + `软信号：Critic 根因对齐度`）剪枝死路，最优分支送入物理隔离 `judge`。
3. **非参数优先的跨垂类经验移植（M4 主打非参数 · 参数轨入 P2 防负迁移）**：
   - **非参数轨道（M4 主力：AWM + ExpeL + Google SIM + Recipe 变异）**：严禁直接迁移原始代码 Diff；抽离仓库名与路径后，沉淀**通用子流程模板（AWM）**、**自然语言反模式（ExpeL）**与**按共性 Harness 故障聚类的自改进记忆（SIM）**，配合 `experimental_params` 轻量试错，在小样本（15–50 题）下最稳妥出效；
   - **参数轨道（P2：RFT LoRA / GRPO）**：所有通过物理隔离 `judge` 且零 `stop_gate` 违规的 `trace.jsonl` 自动脱敏入库；**攒够 100+ 有效轨迹后** 再于高配 GPU 上对本地模型做 RFT LoRA 或基于测试真值奖励的 GRPO，避免早期样本过少导致 32B 过拟合或 A100 40G OOM。

### 7.2 两个跨栈起步垂类（验证“学会经验 → 成功移植”）
- **垂类 1（练兵场）**：Python / Go 后端 API、CLI 与数据处理库（规格清晰、单测与回归 100% 客观，快速积累首批高质量轨迹与 AWM/SIM/LoRA 资产）。
- **垂类 2（移植验收场）**：TypeScript 全栈 Web 微应用（或数据处理/ML Pipeline），采用 `tsc + 接口集成 + Playwright E2E` 裁判，通过严格的 **A/B 对照（带垂类 1 移植经验 vs 空白基线）** 验证正迁移、杜绝过拟合。

### 7.3 算力梯队协同（Google Ultra / Colab 易失 GPU + 强推理 API）
- **核心前提**：A100 40GB 及更高规格显卡均来自 **Google AI Ultra / Colab 云端临时实例**（会空闲断连、超时回收、公网隧道 URL 变更、重启清空本地盘、消耗 CU）。
- **控制面与算力面解耦**：Go 控制面（`ard` + SQLite 事件流/账本）运行在常驻 Linux 节点；Colab GPU 仅作为**可随时拔线的无状态推理/训练 Worker**，启动后注册临时端点，断连时 Go 调度器按槽位保断点或自动切回 API 兜底。
- **训练与冷启动防丢**：Qwen2.5 权重缓存于持久盘/网盘避免重复下载烧 CU；RFT/GRPO 训练按步数增量落盘 Checkpoint 到持久存储。
- **强弱协同**：Colab GPU 跑 vLLM（Qwen2.5-Coder 多分支并行探索）与离线 RFT/GRPO 训练；Ultra 强推理 API 精准用于 S1 规格澄清、GEPA/SIM 反思提炼与困难分支 Critic。

### 7.4 容易漏掉的 5 项生产级工程红线
1. **无状态 CLI 静态诊断与节点隔离缓存（LSP 入 P2）**：Go `aci` 在 `apply_edit` 后自动调用无状态 CLI 检查（`go vet` / `pyright --outputjson` / `tsc --noEmit`），避免常驻 LSP 的僵尸进程与索引卡顿；同时 `scheduler` 为每个树节点挂载独立 `GOCACHE` / `TMPDIR` 并在 `HARD_RESET` 时执行 `git clean -fdx`（保留只读依赖缓存），消除构建产物跨分支污染。
2. **Prefix Cache 友好编译**：Go `internal/agentloop` 严格遵循“静态前缀在前（系统契约 + 工具定义 + 冻结 Recipe/OKS 快照），动态轨迹追加在后”，最大化 vLLM 与 Gemini API 的前缀缓存命中率。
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

