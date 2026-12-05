# Auto Research 计划纲领与工程指导书（v1.1 · 减负与纯 Go 闭环修订版）

> **文档状态**：`Proposed / Execution Guide v1.1`（2026-12-05 修订）。配合 [核心架构收敛书（v1.2）](architecture-go-v1.md) 与 [开源复用与参考调研清单](reuse-and-references-v1.md) 使用，定义“不重复造轮子”的复用边界、真正要自研的创新核心、**纯 CLI 先跑通关键路径的滚动里程碑**，以及**向主线 B 显著减负、让主线 A 拿全高频执行与重脑演化闭环**的人机并行协作规范。
>
> **唯一主仓**：`https://github.com/open-agent-power/auto-research-agentarts`

---

## 0. 开工即对齐：8 项工程、排期与分工纠偏清单

为防止出现 Go ↔ Python 高频跨进程死锁、Worktree 编译污染、Schema 过早锁死及 B 线过载导致 A 线等米下锅，v1.1 明确落地以下 8 项纠偏：

| 序号 | 已识别核心问题 | 对应解法与 4 周稳妥平替 | P2 演进项（不卡当前主线） |
| :--- | :--- | :--- | :--- |
| **1** | `agent_loop` 放 Python、其余底座在 Go 导致高频跨进程通信与死锁 | **把基础 `agentloop` 收归 Go**（`internal/agentloop/` 直连 OpenAI HTTP），打通 `scheduler → agentloop → stopgates → aci → store` 纯 Go 闭环 | Python 专注 GEPA/SIM 反思与统计 |
| **2** | `SWE-Search` 多 `git worktree` 不隔离编译产物与缓存 | 每个树节点绑定独立构建目录（`GOCACHE` / `TMPDIR` / `PYTHONPYCACHEPREFIX`），`HARD_RESET` 强制 `git clean -fdx`（保只读依赖缓存） | — |
| **3** | 早期配方微调改 Schema + 重算哈希拖慢实验 | 核心字段强校验；Schema 与 `internal/recipe` 新增 **`experimental_params: map[string]any`** 扩展槽，计入 SHA-256 保复现且不阻塞调试 | — |
| **4** | B 线背了 8 个 Go 包 + 全量题库/断言 + 前端导致过载 | **给 B 线大幅减负**：M1–M3 砍掉 `internal/api/` 与前端（纯 CLI + `runs/` 跑通闭环）；`eval_stats.py` 与公开题库采集/基线跑测划归 A 线 | `internal/api` + TS 3 核心页移至 M4+ 套壳 |
| **5** | `aci` 先于 `sandbox` 写死宿主机路径导致未来返工 | Week 1 在 `internal/contracts` 先钉死 **`WorkspaceExecutor` 接口**：M2 `aci` 接本地实现，M3 `sandbox` 无缝切 Docker、`aci` 零改动 | — |
| **6** | 多 Worktree + 容器维护 3 种常驻 LSP（`gopls`等）成本过高 | 降维平替为**无状态 CLI 诊断**：直接调 `go vet`、`pyright --outputjson`、`tsc --noEmit`，省掉 90% 僵尸进程与索引管理 | 常驻 LSP 服务移入 **P2** |
| **7** | Rootless Docker + gVisor 宿主机内核与权限兼容坑多 | 前 4 周改用 **标准 Docker 强隔离**（`--network=none --read-only --user`），同样满足物理隔离盲审 | Rootless Docker + gVisor（`runsc`）移入 **P2** |
| **8** | Week 4 小样本强上 `train_rft_lora.py` 极易过拟合与 OOM | M4 聚焦**非参数进化**（GEPA + OKS/SIM 记忆 + Recipe 变异），小样本下最稳出效 | 攒够 **100+ 盲审 `passed` 轨迹** 后用 H100/G4 跑 RFT/GRPO（**P2**） |

---

## 1. 第一原则：减少重复造轮子，把火力集中在真正有创新的模块

原则不变：**市面上已有工业级开源实现的基础件，一律直接复用或薄封装；研发精力 100% 投入到“自主科学推进 + 动态约束 + 客观盲审 + 跨垂类经验移植”这 4 块真正的创新核心，并用真实实践和严格对照验证效果。**

### 1.1 复用清单（不自研、薄封装）

| 能力领域 | 直接复用的成熟组件 | 我们的接入方式 |
| :--- | :--- | :--- |
| **本地/云端模型推理** | `vLLM`（OpenAI 兼容 API + Automatic Prefix Caching） | 跑在 Google Ultra / Colab A100+ 上，Go `internal/agentloop` 通过统一 OpenAI HTTP 协议直连 |
| **模型微调与 RL（P2）** | `Unsloth` / HuggingFace `TRL` + `PEFT`（LoRA / RFT / GRPO） | **P2 阶段** 启用 `workers/python/train_rft_lora.py`，攒够 100+ 盲审 `passed` 轨迹后异步触发 |
| **隔离沙盒运行时** | **前 4 周：标准强化 Docker**（`--network=none --read-only --user`）；**P2**：Rootless + `gVisor (runsc)` | Go `internal/sandbox` 实现 `contracts.WorkspaceExecutor` 接口，封装容器生命周期与只读挂载 |
| **代码静态理解与诊断** | **前 4 周：无状态 CLI**（`go vet` / `pyright --outputjson` / `tsc --noEmit`）；**P2**：`gopls` 常驻 LSP | 挂入 Go `internal/aci` 编辑后自动诊断钩子，无需维护语言服务器进程生命周期 |
| **存储、契约与协议** | `modernc.org/sqlite`（纯 Go 零 CGO）、标准 `net/http`、JSON Schema、OpenAI HTTP / `MCP` | 不手写底层数据库引擎、不造私有 RPC 协议 |
| **统计检验与科研算子** | `SciPy` / `NumPy` / `statsmodels` / `Playwright` | 封装在 `workers/python/` 与垂类裁判中 |
| **前端图形基座（M4+）** | 仓库现有 `frontend/`（TypeScript + AntV X6 + `DESIGN.md` 令牌） | M1–M3 纯 CLI 跑通闭环后，M4+ 再套壳对接 `internal/api` |

### 1.2 自研创新核心（我们的真正护城河，必须做深并实证）

1. **创新模块 1：`Recipe ↔ 6 大 Harness 原语` 动态约束引擎（+ `experimental_params` 快速实验槽）**
   - 把人类协作中的隐性经验抽象为阶段性动态参数（工具围栏、Prefix-Cache 编译、OKS/SIM 注入、步数与分支度、防盲从/反迎合硬门禁、强弱模型路由），同时用 `experimental_params` 放开高频科研微调而不破哈希可复现性。
2. **创新模块 2：纯 Go Event-Sourced 控制面 + `SWE-Search` 树搜索（去 Python 跨进程胶水）**
   - 不可变事件流 + 原子保守账本（`RESERVED` → `UNKNOWN_PENDING` 冻结 + 全局美元/CU 熔断）+ `scheduler → agentloop → stopgates → aci → store` 纯 Go 纵向闭环 + 节点级构建缓存隔离的多 Worktree 并行树搜索。
3. **创新模块 3：物理隔离盲审裁判 + 四维帕累托裁决（`judge` + `gate`）**
   - 5 条 SHA-256 跨文件不变量 + 过程轨迹审计 + 仓外 `$AR_EVAL_SECRETS_DIR` 只读盲审 + 回归一票否决 + 全链路端到端成本核算。
4. **创新模块 4：非参数优先的跨垂类经验移植（`MAP-Elites + GEPA + OKS/SIM`，RFT 入 P2）**
   - M4 优先跑实 **非参数轨**（AWM 抽象流程 + ExpeL 反模式 + Google SIM 自改进记忆 + Recipe 变异），攒够 100+ 盲审 `passed` 轨迹后在 P2 叠加参数轨（RFT LoRA / GRPO），用跨栈垂类 1 → 垂类 2 严格 A/B 对照验证正迁移。

---

## 2. 人机并行共创与互相学习规范

1. **严格文件所有权（单文件单写者）**：
   - 开工前先对齐目录边界，不并发改动同一文件；B 线先在 `internal/contracts` 钉死接口契约（如 `WorkspaceExecutor`、`Store`），A 线专注面向接口实现，互不阻塞。
2. **共享真相源靠 Git + 契约，不靠长聊天记忆**：
   - 核心接口变更落 `contracts/*.schema.json` 与 `internal/contracts/*.go`；高频实验参数走 `experimental_params` 不卡评审流程；每次跑通或踩坑留下极短复盘条目喂给 SIM/OKS。
3. **验证先于宣称**：
   - 每个模块带可重复单测 + **3 题黄金烟测（Canary）**；负结果和失败轨迹原样保留。

---

## 3. 长期滚动里程碑队列（纯 CLI 先打穿，P2 重型能力后置）

> **推进原则**：事件驱动滚动推进，**不绑死日历周数**。M1–M3 关键路径**零前端、零常驻 LSP、零 gVisor、零 LoRA 训练**，集中全部火力先用 **3 道黄金烟测 + 纯 CLI + `runs/` JSON** 打穿「Go 执行 → SQLite 账本 → Docker 盲审 → 四维帕累托」闭环。

### M1 · 基线对齐 + 契约/`WorkspaceExecutor` + Go 最小硬底座
- **目标**：吸收 Sprint 1 Schema/评测包，`ar` 单二进制跑通契约校验、配方冻结（含 `experimental_params`）与事件账本。
- **关键交付**：
  1. 合入 `contracts/*.schema.json`、`eval_packs/` 与样本配方至 `feat/go-engine-v1`；
  2. 落地 `internal/contracts`（5 条 SHA-256、`WorkspaceExecutor` 接口、`experimental_params` 槽位）与 `internal/store`（Event-Sourced 存储接口 + `FileStore`/SQLite WAL 原子账本）；
  3. 同步规划纯 Go `internal/agentloop/` 与 `internal/aci/` 的 `WorkspaceExecutor` 接线。
- **退出门槛（Gate M1）**：`go test -race ./...` 与 `ar check-boundaries` 全绿；`ar freeze` 与 Python 规范化 SHA-256 逐位一致。

### M2 · 纯 Go 执行闭环 + Tier 1 盲审 + 3 题黄金烟测贯通
- **目标**：彻底用纯 Go `internal/agentloop` 取代跨进程 Python `agent_loop`，通过 `WorkspaceExecutor` + 无状态 CLI 诊断跑通端到端 3 题黄金烟测与 4 类负例。
- **关键交付**：
  1. `internal/recipe`（6 原语映射 + `experimental_params` 透传）与 `internal/judge`（Tier 1 Worktree 独立裁判，挂仓外 `$AR_EVAL_SECRETS_DIR`）已就绪；
  2. `internal/agentloop/`（直连 Colab A100 vLLM / Gemini OpenAI HTTP，Prefix Cache 静态前缀结构）+ `internal/aci/`（接入 `WorkspaceExecutor` + 无状态 CLI `go vet`/`pyright`/`tsc --noEmit`）+ `internal/stopgates/`（`git clean -fdx` 保缓存）；
  3. 用纯 CLI 完成 CP0 及 **3 道黄金烟测**端到端闭环。
- **退出门槛（Gate M2）**：3 道黄金烟测全过；人工注入“删断言 / 越权写 / 超预算 / 断连” 4 类负例 100% 被 Go 底座拦截并留证账本。

### M3 · 节点隔离 `SWE-Search` + 标准强化 Docker 沙盒 + 垂类 1 首跑
- **目标**：在**零前端依赖**前提下，打通多 Worktree 并发树搜索、标准 Docker 物理隔离、外置凭据代理与垂类 1（15+ 题）四维帕累托首跑。
- **关键交付**：
  1. `internal/scheduler`（多 Worktree 并发 + 每节点独立 `GOCACHE/TMPDIR` + `SWE-Search` $K$ 分支树搜索与剪枝 + 断连续跑）；
  2. `internal/sandbox`（实现 `contracts.WorkspaceExecutor` 的标准强化 Docker：`--network=none --read-only --user` + 预建底座镜像缓存）与 `internal/proxy`（Go 外置 Egress 域名白名单与凭据注入）；
  3. `internal/gate`（四维帕累托裁决）+ A 线维护的 `workers/python/eval_stats.py`（McNemar / Bootstrap CI）+ A 线公开题库采集与基线跑测，B 线补充仓外隐藏断言；
  4. 垂类 1（15+ 题）基线 vs 候选纯 CLI 批跑，产出首份正式 `batch_verdict.json`。
- **退出门槛（Gate M3）**：`infra_error_rate <= 5%`；容器内不可见任何外部密钥；完整产出四维帕累托裁决报告（`keep` 或 `rollback` 均如实留证）。

### M4 · 非参数进化（GEPA + OKS/SIM）+ 垂类 2 迁移验证 + 前端套壳上线
- **目标**：用小样本下最稳妥的**非参数进化**验证垂类 1 → 垂类 2 正迁移，并在核心闭环稳定后按需套上 TS 3 核心页。
- **关键交付**：
  1. `workers/python/reflect_gepa_sim.py`：从垂类 1 失败/成功轨迹提炼脱敏 **AWM 流程模板**、**Google SIM 自改进记忆** 与 `Recipe` / `experimental_params` 定向变异；
  2. B 线落地轻量 OKS/SIM SQLite FTS5 存储（`drafts/→wiki/`）及垂类 2（TS Web 微应用 + Playwright E2E）仓外隐藏断言裁判；
  3. **A/B 迁移对照**：纯 CLI 跑完带垂类 1 经验 vs 空白基线对照；
  4. 在 M3 CLI 闭环稳定后，再补上 Go `internal/api` + TS 前端 3 核心页（事件回放、MAP-Elites 看板、Mode B 拍板台）。
- **退出门槛（Gate M4）**：完成至少 1 轮真实 Mode B 人工审核晋升；产出垂类 1 → 垂类 2 真实 A/B 迁移与端到端成本实测数据。

### P2 / M5+ · 重型能力平滑演进（不阻塞前 4 周主线）
- **常驻 LSP 增强**：在无状态 CLI 诊断跑通后，按需接入 `gopls` / `pyright-langserver` 提升复杂跨文件重构精度；
- **Tier 2 内核级隔离升级**：在标准强化 Docker 跑通后，平滑叠加 Rootless Docker + `gVisor (runsc)`；
- **参数轨道 RFT / GRPO 训练**：当独立裁判 `passed` 脱敏轨迹累计达到 **100+ 条** 后，启用 `workers/python/train_rft_lora.py` 在 H100/G4 或高配 Colab GPU 上跑 LoRA/GRPO，杜绝小样本过拟合与 40G OOM；
- **`SWE-PRD`（`Spec Compiler` + 下游 `Dispute` 打回）与 `Dream-RSI` 离线重放**持续扩展。

---

## 4. A 线与 B 线再平衡分工与文件所有权（为 B 减负 · 为 A 聚拢闭环）

> **核心调整思路**：把执行内环（`agentloop`）、统计学检验（`eval_stats.py`）和公开题库采集/基线跑测统一交由 A 线闭环负责；B 线砍掉前 3 周前端与 `api` 包袱，专注于 **契约/`WorkspaceExecutor`、账本、Recipe 冻结、Docker 隔离代理、独立盲审裁判与帕累托裁决**，双方节奏彻底对齐、互不卡死。

### 4.1 职责与代码目录所有权（单目录单主责）

| 维度 | 主线 A（李昱鹏）· 纯 Go 执行引擎、并发探索与外环进化 | 主线 B（陈向东 · 已减负）· 契约账本、Docker 隔离、独立盲审与记忆底座 |
| :--- | :--- | :--- |
| **一句话定位** | **让 Agent 纯 Go 跑起来、并发探索、会用统计学与非参数反思自进化** | **守死接口契约、原子账本、标准 Docker 隔离与绝对客观的盲审真值** |
| **Go 模块所有权** | `internal/agentloop/`（**新划归 Go**：纯 Go LLM 循环 + Prefix Cache + S1 `Spec Compiler`）<br>`internal/aci/`（消费 `contracts.WorkspaceExecutor` + 无状态 CLI `go vet`/`pyright`/`tsc --noEmit`；LSP 入 P2）<br>`internal/stopgates/`（3 道硬门禁 + `git clean -fdx` 保只读缓存）<br>`internal/scheduler/`（多 Worktree + 独立 `GOCACHE/TMPDIR` + `SWE-Search` + Colab vLLM/Gemini 兜底） | `internal/contracts/`（8 份 Schema + `WorkspaceExecutor` 接口 + `experimental_params` + 5 条 SHA-256）<br>`internal/store/`（SQLite WAL / FileStore 事件流 + 原子账本 + 全局熔断）<br>`internal/recipe/`（冻结与 6 原语 + `experimental_params` 透传）<br>`internal/sandbox/` & `internal/proxy/`（Tier 1 Worktree ↔ 标准强化 Docker `--network=none --read-only --user` + Egress Proxy；gVisor 入 P2）<br>`internal/judge/` & `internal/gate/`（盲审裁判 + 四维帕累托）<br>*(前 3 周移除 `internal/api/`，M4+ 按需恢复)* |
| **Python & 数据所有权** | `workers/python/reflect_gepa_sim.py`（GEPA + AWM/SIM + Recipe 变异）<br>`workers/python/eval_stats.py`（**从 B 转交 A**：配对 McNemar / Bootstrap 95% CI）<br>**公开题库采集与基线跑测**（`eval_packs/catalog.yaml` 公开条目与基线脚本，不触碰仓外隐藏断言）<br>`workers/python/train_rft_lora.py`（**P2**：100+ 轨迹后启动 RFT/GRPO） | `contracts/`（8 份 Schema 维护）<br>`eval_packs/governance.yaml`、**3 道黄金烟测与仓外 `$AR_EVAL_SECRETS_DIR` 隐藏断言**<br>轻量双层记忆存储 `OKS / SIM`（SQLite FTS5、`drafts/→wiki/`）<br>*(前端 `frontend/` 移出前 3 周关键路径，M4+ 套壳)* |
| **核心验收责任** | 验收 `WorkspaceExecutor` / `store` / `recipe` / `judge` 可用性与端到端执行吞吐 | 独立盲审 A 线产出补丁与轨迹、验证硬门禁与隔离边界、给出正式 `batch_verdict.json` |

### 4.2 双方耦合面（全部通过硬契约解耦）
1. **`contracts/*.schema.json`**：核心字段变更须 A/B 共同确认；实验期动态超参统一放入 **`experimental_params: map[string]any`**，双方免审直接迭代且照常计入哈希。
2. **`contracts.WorkspaceExecutor` & `store.Store` 接口**：Day-1 已在 `internal/contracts/executor.go` 和 `internal/store/store.go` 冻结；A 线仅面向接口开发，B 线在 M3 把执行器底层切换为 Docker 容器时 A 线零返工。
3. **`runs/<run_id>/` 工件目录**：A 线只写执行产物，B 线 `judge` / `gate` 只读核验并输出 `task_trial.json` 与 `batch_verdict.json`。

### 4.3 再平衡后的滚动里程碑并行推进表

| 里程碑 | 主线 A（李昱鹏）并行任务 | 主线 B（陈向东 · 轻装核心）并行任务 | 汇合验收门槛（Gate） |
| :--- | :--- | :--- | :--- |
| **M1** | 接手 Sprint 1 状态，启动纯 Go `internal/agentloop/` 与 `internal/aci/` 对接 `contracts.WorkspaceExecutor`；准备公开题采集脚本 | 吸收 Sprint 1 `contracts/` 与 `eval_packs/`；完成 `WorkspaceExecutor`、`experimental_params`、`internal/recipe`、`internal/judge` (Tier 1) | `go test -race ./...` 全绿；`ar check-boundaries` 零违规；`ar freeze` 与 Python 哈希 100% 一致 |
| **M2** | 落纯 Go `internal/agentloop/`（OpenAI HTTP + Prefix Cache）+ `internal/aci/`（接无状态 CLI `go vet`/`pyright`/`tsc --noEmit`）+ `internal/stopgates/`（`git clean -fdx`）；跑通 3 题黄金烟测执行端 | 升级 `internal/store` 至 `modernc.org/sqlite` WAL；准备 3 道黄金烟测仓外 `$AR_EVAL_SECRETS_DIR` 断言并独立判卷；验收 4 类负例拦截 | **纯 CLI 跑通 3 题黄金烟测闭环**；删断言/越权写/超预算/断连 4 类负例 100% 拦截 |
| **M3** | 落 Go `internal/scheduler/`（多 Worktree + 独立 `GOCACHE/TMPDIR` + `SWE-Search`）+ `workers/python/eval_stats.py`；采集 15+ 公开 `SWE-Dev` 题并跑基线/候选批次 | 落 `internal/sandbox/`（标准强化 Docker 实现 `WorkspaceExecutor`）+ `internal/proxy/` + `internal/gate/`（四维帕累托）；准备 15+ 题仓外隐藏断言与底座镜像 | 垂类 1（15+ 题）产出首份正式 `batch_verdict.json`（零前端依赖、`infra_error <= 5%`、容器内无秘钥） |
| **M4** | 落 `reflect_gepa_sim.py`（GEPA + OKS/SIM + Recipe 变异）；执行垂类 2（TS Web 微应用）A/B 迁移批跑 | 落轻量 OKS/SIM SQLite FTS5 存储（`drafts/→wiki/`）与垂类 2 Playwright 隐藏断言；M3 跑通后按需补 `internal/api` + TS 3 核心页 | 完成 1 轮 Mode B 人工审核晋升；产出垂类 1 → 垂类 2 真实正/负迁移实测报告 |
| **P2** | 攒够 **100+ 盲审 `passed` 轨迹** 后启用 `train_rft_lora.py`（RFT/GRPO）；按需升级 `aci` 接常驻 LSP | 按需升级 `sandbox` 至 Rootless Docker + `gVisor (runsc)`；接入 `SWE-PRD` 裁判与 `Dream-RSI` | 在不破坏既有多维帕累托底线前提下验证高阶能力收益 |

---

## 5. 质量与防翻车检查清单（每次合入前必查）

- [ ] **是否造了不该造的轮子？** 是否误引入常驻 LSP / 重型 gVisor / 小样本 LoRA 等 P2 复杂度卡住 4 周主线？
- [ ] **多 Worktree 环境干净吗？** 每个节点是否绑定独立 `GOCACHE`/`TMPDIR`，`HARD_RESET` 是否执行 `git clean -fdx`（保留只读缓存）？
- [ ] **解耦接口守住了吗？** `internal/aci` 是否只通过 `contracts.WorkspaceExecutor` 读写与执行命令，`agentloop`/`aci`/`stopgates`/`scheduler` 是否零导入 `judge`/`gate`？
- [ ] **三态、隔离与成本账守住了吗？** 端到端全链路（生成 + 重试 + 反思 + CU）均已入账；Docker 绝不静默降级 Tier 1。
- [ ] **黄金烟测过关了吗？** 3 道固定烟测题在每次合入 `main` 前均通过。
