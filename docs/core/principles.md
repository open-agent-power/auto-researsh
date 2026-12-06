# Auto Research 核心原则、双轨松紧与解耦红线（v1.2）

> 写这份文档只为一件事：**既不被死板流程拖死进度，也不因为随手乱试陷入“颅内高潮 / 假提效”——并确保团队始终围绕“把人类模糊想法变成真实可用软件、沉淀可复利配方资产”前进。**

---

## 一、三大产品锚点（一切取舍的原点）

1. **使用感与真实有效第一**：不仅代码补丁能过测试，更重要的是接得住人类一开始说不清的模糊意图，用最少反例和返工做出真正好用、符合预期的软件。只要超过三成失败卡在工具难用或需求跑偏，立刻停掉新花样，先修体验与对齐机制。
2. **极致做减法与底盘封板**：用最少、最轻的架构达成效果。**现有 14 个 Go 核心包正式封板为领域无关底盘（Chassis），不再继续堆厚底层工具**；后续只围绕核心闭环增量构建轻量可插拔模块：
   - 纯 Go 内环 `agentloop` 消灭 Go ↔ Python 跨进程胶水；
   - 无状态 CLI（`go vet` / `pyright --outputjson` / `tsc --noEmit`）替代常驻 LSP（LSP 入 P2）；
   - 标准强化 Docker（`--network=none --read-only --user`，共享 **3 个基础底座镜像**：Python / Go / Node+Playwright）替代早期 gVisor（gVisor 入 P2）；
   - 前期纯 CLI + `runs/` JSON 闭环替代前端与 API（M4+ 套壳）；
   - 进化优先走**非参数小样本演化**（OpenEvolve + ShinkaEvolve + GEPA + OKS），攒够 100+ 盲审轨迹再在 P2 训 LoRA。
3. **“防拐杖变牢笼（Crutch-to-Cage）”与奥卡姆剪枝**：
   - 严苛约束对弱模型（如 32B）是防错拐杖，但写死在底盘里对强模型或跨学科任务就是牢笼。**阶段流转和约束松紧度必须由 Recipe（配方）动态控制，不锁死在内核**；
   - 配方进化引入**奥卡姆复杂度剪枝**：同等交付与安全指标下，阶段更少、约束更轻、耗时更短的配方永远胜出，严防越改越臃肿（Bloat）。

---

## 二、核心解法：双轨松紧机制（彻底解决“太严拖死 vs 太松幻觉”）

按场景切为两档速度：**平时 90% 时间轻装快跑，只有 10% 定版宣称时才动重锤。**

### 模式 1 · 日常快跑模式（90% 开发与探索时间 — 极速、零官僚）
> 适用场景：A 线调工具手感、试意图反例澄清、改 `experimental_params`、验证新进化假设是不是废话。

- **只守 3 条不可破的物理底线**：
  1. **不准删改或跳过测试**（`stopgates` 硬拦截，防止自欺）；
  2. **选手方不偷看 B 线仓外隐藏断言与模拟器完整答案**（保持真盲审意义）；
  3. **API Key / 私有隧道 URL 绝不写进 Git**（只走环境变量）。
- **其余全部放开、怎么快怎么来**：
  - 高频实验参数直接放进 Recipe 的 `experimental_params`，免改 Schema、免评审；
  - 挑 **1–3 道真实任务** 顺手跑一下，看真实补丁质量、意图命中与工具手感就能决定留或弃；
  - **绝对不拿“15 道独立题 + 3 次重复 + McNemar p 值”去卡日常试错！**

### 模式 2 · 正式定版 / 晋升门槛（10% 关键节点 — 才动重锤）
> 适用场景：**仅当**你要把某个候选配方固化为默认主配方、在周会宣布“显著优于基线”、或准备做参数微调/对外汇报结论时。

- **此时必须同时满足 4 件事（缺一不可）**：
  1. **独立盲审**：B 线 `judge` 验完 5 条 SHA-256，既有回归测试零回退（一票否决）；
  2. **端到端总账与干净对照**：把生成、澄清、重试、树搜索分支、反思与 GPU 时长全算进总账；**凡触发兜底切模型的试次（`fallback_triggered: true`）自动剥离出正式对照统计，绝不串账**；
  3. **足够样本**：`<15` 道独立题时如实写“**初步有效（小样本待扩量）**”，不拿 3 题波动当普遍规律；
  4. **单页试验卡留痕**：把结论和 4 类一级失败归因写进 [实验台账](../experiments/README.md)。

---

## 三、行动必有依据、失败必有归因、知识定期减法

1. **行动必有依据（OKS 溯源闭环）**：每拆解完 1 个开源参考仓或读完 1 篇论文，不写长篇读后感，直接总结 `< 2 KB` 的标准 OKS 依据卡放进 `kb/oks/drafts/`（`evidence_run_ids` 标注 `repo:<owner/name>@<sha>` 或 `paper:<slug>`），人工审核后 `ar oks promote` 进 `wiki/`。此后新增模块或调整配方，直接引用对应的 **`OKS-xxx`** 编号。
2. **失败 4 类一级归因标签**：所有失败轨迹统一打标归因，避免盲目乱改——`intent_gap`（意图未对齐）/ `tool_friction`（工具或编辑手感差）/ `model_reasoning`（模型推理能力不足）/ `infra_noise`（环境/Docker/隧道故障）。
3. **及时归档与 OKS 定期做减法**：
   - `docs/core/` 永远只保留核心导航与 4–5 份高信噪比文档；
   - `docs/experiments/` 中被新基线替代或证伪的记录，当天 `git mv` 移入 `docs/archive/experiments/`；
   - `kb/oks/wiki/` 卡片须标注适用模型档位（`model_tier`），一旦模型换代或发现卡片互掐/拖后腿，及时标记 `deprecated` 并移出活跃召回池。

---

## 四、极简解耦与防腐化红线（4 条硬约束）

除上述产品原则外，只额外守住这 **4 条低耦合硬线**（能用脚本自动检查的不靠口头喊，其余一律放手快跑）：

1. **4 层单向依赖矩阵（`ar check-boundaries` 长期看门）**：
   - **底层契约零反向依赖**：`internal/contracts` 与 `internal/domain` 仅依赖 Go 标准库（及单向基础定义），**严禁** import 任何实现包（`agentloop` / `aci` / `scheduler` / `sandbox` / `judge` / `gate` / `store`）；
   - **执行侧隔离评测侧**：`agentloop` / `aci` / `stopgates` / `scheduler` **严禁** import `judge` / `gate` / `evalpack`；
   - **考场侧不调选手代码**：`judge` / `gate` / `evalpack` **严禁** import `agentloop` / `aci` / `scheduler`，只通过 `runs/` 工件与契约数据交互；
   - **调度/内环只认 `domain.DomainPack` 接口**：禁止在内核写死 `domain.SWEPack` 具体类型，具体插件只在 `cmd/` 入口装配注入。
2. **跨语言契约遵循「Additive-Only（只增不破坏）」**：
   - `contracts/*.schema.json` 与 `runs/<run_id>/` 工件做小迭代时**只允许追加可选字段**（如 `fallback_triggered`、`failure_category`），读写双方对缺失字段必须有安全默认值，禁止原地改名或删旧字段；只有破坏性改版时才联合升级 `schema_version`。
3. **`internal/*` 禁全局可变状态与散读环境变量**：
   - 严禁包内 `var globalClient / defaultCfg`（避免多 Worktree 并发竞态与测试污染）；
   - 环境变量与 CLI 参数只在 `cmd/` 入口读取并组装注入；所有外部 I/O（LLM、Docker、FS、模拟用户）必须经由接口（`WorkspaceExecutor`、`UserSimulator` 等）并显式透传 `context.Context`。
4. **`cmd/` 极薄 + 禁跨线“顺手重构”**：
   - `cmd/ar` / `cmd/ar-solve` 只负责参数解析与装配，不写业务逻辑，降低 A/B 线争抢 `main.go` 的概率；
   - 不顺手改或批量格式化对方职责目录代码；修改跨线契约先更新 `internal/contracts` / `internal/domain` 并附带兼容单测。
