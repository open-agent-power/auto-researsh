# Auto Research 核心原则、防腐机制与解耦红线（v2.0 封版）

> **核心守则**：既不被重型框架与流程官僚拖死，也不放任 AI 在多轮迭代中把项目写烂。**本轮 `v2.0` 文档正式封版后不再叠写规划文档，一切后续进展只认运行命令与实测证据。**

---

## 一、三不原则（止损边界）

1. **不再自建底层 Coding Agent Harness**：底层写代码、跑终端、管理上下文直接交给宿主 Agent（Antigravity / Codex / Claude Code + 现成 Skills），吃满原厂模型与 Harness 联合训练的红利。实证研究（如 Microsoft *Freehand* 与 Codex/Claude Code 多模型评测）反复证明：**脚手架是弱模型的拐杖，过度脚手架只会给强模型带来 Token 拖累与指令冲突（Prompt Drag）**。
2. **不幻想“100% 无人值守造软件”**：高风险新功能与产品手感必须保留极简人工拍板点（制片人模式），只对 L1 低风险运维放开高度自治。
3. **不把易过期的外部资料抄成死文本塞进本地库**：框架 API、SDK 用法与前沿文献全部走实时权威源检索，本地垂类库只存**外部查不到的实战资产卡 + 外部原文轻指针**。

---

## 二、自适应双轨速度：L1 短路快车道 vs L2/L3 完整闭环

防审批疲劳、防重流程拖慢强模型，按任务风险直接分流：

- **L1 短路快车道（低风险维护：修明确报错、小 Bug、补单测、清死代码与过期档案）**：
  - **直接跳过 S1 反例选择题和 S2 复杂切片**，走极速直通线：`痛点输入 → 独立 Worktree 修改 → L1/L2 确定性物理与回归门禁全过 → 自动开 Draft PR（附精简证据摘要）`。
- **L2 / L3 完整制片人闭环（中/高风险：新功能、高歧义体验变更、跨模块/核心契约修改）**：
  - 必过 **介入 B（体验边界反例签字 + `Explicit Non-Goals` 确认）** 与 **介入 E（Proof-of-Work 证据卡终审）**。
- **日常探索（Mode 1）vs 正式定版（Mode 2）**：
  - 日常 90% 探索守 3 条物理底线（不删改回归测试、不偷看仓外 Holdout 断言、密钥绝不入 Git），1–3 题看真实结果即可决策；
  - 只有固化默认主配方、晋升核心资产或对外宣布显著更优时，才启用 Mode 2（独立盲审 + 剥离 `fallback_triggered` 与 `infra_noise` + 统计检验与端到端算账）。

---

## 三、防止项目腐烂的 4 把机械手术刀

AI 持续迭代会同时引发 4 类腐烂，凡能靠脚本机械拦截的，绝不靠口头提醒：

1. **防架构与代码腐烂**：
   - **单向依赖防火墙**（`ar check-boundaries` 越界即红灯）；
   - **五层倒金字塔纠错**（沿用 `media-autoresearch` 的 `verify-and-evolve`：同类错误踩第 2 次必须下沉到 **Layer 1 可复用组件 → Layer 2 Schema → Layer 3 物理 Linter → Layer 4 行为回归单测**，严禁条件反射往 `AGENTS.md` 叠警告文字）；
   - 定期清理死代码与废弃配置（Zero Dead Code）。
2. **防需求与功能腐烂**：
   - `Project Profile` 中强制写死 **`Explicit Non-Goals`（本项目明确不需要什么）**，分诊与方案评审命中 Non-Goals 一票否决；
   - **奥卡姆减法门禁**：任何进化提案若增加代码/配置复杂度却无真实痛点缓解或指标提升，默认拒绝。
3. **防测试与评测腐烂**：
   - **测试所有权隔离**：编码 Agent 禁止擅自删改或削弱既有回归断言（除非 `DeltaSpec` 显式变更并经人工确认）；
   - **仓外 Holdout 场景**：核心端到端用户场景存放在编码 Agent 不可见的目录，根除 Reward Hacking；
   - 核心主路径盯 **`pass^k`（连续多次全过）**，而非偶尔碰巧过一次的 `pass@k`。
4. **防知识库与档案腐烂（放弃脆性多卡自动扣分，改用双铁证）**：
   - 一次任务往往同时召回 3–4 张 OKS 卡，纯脚本自动扣分存在严重的多因归因噪声，极易误杀好卡；
   - 改为**两条确定性除腐铁证**：① **Code-Anchored 死链漂移检测**（每张卡声明 `code_anchors` 文件/符号路径与 `last_verified_commit`，PR 改动对应锚点或删除 API 时由 CI / `/compound-refresh` 自动标 `stale`）；② **人工打回显式勾选**（介入 E 人工打回时可选勾选“是否被某张旧卡误导”，精确淘汰零误杀）。

---

## 四、极简解耦与防腐化工程红线（4 条硬约束）

1. **4 层单向依赖矩阵（`ar check-boundaries` 看门）**：
   - **底层契约零反向依赖**：`internal/contracts` 与 `internal/domain` 仅依赖标准库（及单向基础定义），严禁 import 任何实现包（`agentloop` / `aci` / `scheduler` / `sandbox` / `judge` / `gate` / `store`）；
   - **执行侧隔离评测侧**：`agentloop` / `aci` / `stopgates` / `scheduler` 严禁 import `judge` / `gate` / `evalpack`；
   - **考场侧不反向调选手包**：`judge` / `gate` / `evalpack` 严禁 import `agentloop` / `aci` / `scheduler`，只通过 `runs/` 工件与契约交互；
   - **内核只认 `domain.DomainPack` 接口**：禁止在调度或内核写死具体领域插件（如 `domain.SWEPack`），具体插件只在 `cmd/` 入口装配注入。
2. **跨语言契约 `Additive-Only`（只增不破坏）**：
   - `contracts/*.schema.json` 与 `runs/<run_id>/` 工件小迭代只允许追加可选字段（如 `fallback_triggered`、`failure_category`），读写双方对缺失字段须安全兜底，禁止原地改名或删旧字段；破坏性改版须联合升级 `schema_version`。
3. **`internal/*` 禁全局可变状态与散读环境变量**：
   - 严禁包内 `var globalClient / defaultCfg`（避免多 Worktree 并发 `-race` 竞态与测试串状态）；
   - 环境变量与 CLI 参数只在 `cmd/` 入口读取装配注入；所有外部 I/O（LLM、Docker、FS、模拟用户）必须过接口并显式透传 `context.Context`。
4. **`cmd/` 极薄 + 禁跨线“顺手重构”**：
   - `cmd/ar` / `cmd/ar-solve` 只做参数解析与依赖组装，不堆业务逻辑；
   - 改己方模块时不顺手重构或批量格式化对方职责目录；跨线接口调整先更新 `internal/contracts` / `internal/domain` 并附带兼容单测。
