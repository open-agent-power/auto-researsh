# Auto Research 核心文档导航（`docs/core/` · v2.0 封版）

> **防跑偏 30 秒速查**：
> - **唯一远端主仓与活跃分支**：`https://github.com/open-agent-power/auto-researsh.git` · 分支 **`main`**
> - **核心定位收口（v2.0 制片人模式）**：不再自建底层 Coding Agent Harness（执行交给 Antigravity / Codex / Claude Code 等宿主）；嫁接 **`media-autoresearch`** 已跑通的「Skills + OKS + 物理门禁 + 九宫格验片」与本仓已落地的 **`ar check-boundaries` / 无网 Docker 隔离裁判 / `eval_stats.py` / `internal/domain`**，专注攻克软件持续演进中的**体验对齐、防腐烂、垂类知识治理与分级验证**。
> - **3 个防膨胀阀门**：① L1 低风险运维走短路快车道；② 知识淘汰靠「代码锚点死链检测 + 人工打回显式勾选」（不做脆性多卡自动扣分）；③ 外部源先接 Context7/Docs/GitHub，面板起步用 GitHub PR 原生视觉证据卡。
> - **封笔纪律**：本轮 `v2.0` 文档正式封版，**停止继续叠规划文档**；后续推进只认**可运行命令、仓外验证结果与真实体验证据**。

## 核心文档清单（永远保持 ≤ 5 份高信噪比文档）

| 文档 | 核心内容 | 何时必看 |
| :--- | :--- | :--- |
| **[核心原则、防腐机制与解耦红线（v2.0）](principles.md)** | 三不原则 + L1 快车道防过度脚手架 + 4 把机械防腐手术刀 + 4 条低耦合硬红线 | 审视流程是否过重、模块是否耦合、知识卡是否腐烂时 |
| **[系统架构总览（v2.0）](architecture.md)** | 4 活资产 × 6 阶段闭环（含 L1 短路）+ 双仓资产切分 + 5 类 SWE 资产卡 + 双层知识库 + 双视角界面 | 设计接口、配置垂类 OKS 与外部源、落实验证与证据卡时 |
| **[分工、落地节奏与防膨胀规程（v2.0）](execution-and-division.md)** | 3 个防膨胀阀门实操规程 + 诚实可行性实底 + 期末后 1 号试验田落地步骤 + A/B 协作边界 | 团队对齐分工、挑选试验田、验收推进门槛时 |
| **[开源复用、标杆项目与参考清单（v2.0）](reuse-catalog.md)** | 自动化运维/评测/防腐 6 大标杆（Symphony / `gh-aw` / StrongDM / Anthropic Evals / Compound Engineering 等）+ 仓外参考仓 + 许可禁区 | 引入外部工具、设计门禁/验证或核对开源协议红线前 |
| **[当前试验台账](../experiments/README.md)** | 每轮真实跑测结果、人类使用摩擦与 4 类归因标签；过期即移入 `docs/archive/experiments/` | 每次实跑后留痕、排查下一痛点前 |
| **[OKS 本地知识库与依据管理](../../kb/oks/README.md)** | 冷热分层、`repo:`/`paper:` 溯源建卡、Code-Anchored 死链检腐与 `deprecated` 剪枝 | 沉淀工程资产卡或执行周期 Refresh 除腐时 |
