# Auto Research 核心文档导航（`docs/core/`）

> **防跑偏 30 秒速查**：
> - **唯一活跃分支**：`feat/go-engine-v1`（主仓 `https://github.com/open-agent-power/auto-research-agentarts`）
> - **唯一活跃代码区**：`cmd/ar/`、`internal/`、`contracts/`、`eval_packs/`、`recipes/`、`workers/python/`
> - **历史冻结代码区**：`src/autoresearch/`（仅供方法/口径对照，不往里加新轮子）
> - **极简分工一句话**：**A 线造工具 / 造参赛选手，B 线做考场 / 出真题 / 独立评测**

## 核心文档清单（永远保持 ≤ 5 份高信噪比文档）

| 文档 | 核心内容 | 何时必看 |
| :--- | :--- | :--- |
| **[核心原则与双轨松紧机制](principles.md)** | 3 大产品锚点 + **日常快跑（90% 极速迭代）vs 正式定版（10% 严谨门槛）** + 及时归档纪律 | 对“严格还是快跑”拿不准、准备加新模块或归档文档时 |
| **[系统架构总览](architecture.md)** | 纯 Go 执行闭环（`scheduler → agentloop → stopgates → aci → store`）、`WorkspaceExecutor` 解耦、双层记忆与隔离边界 | 设计接口、拆包、核对单向依赖与环境隔离时 |
| **[分工、里程碑与 8 项纠偏](execution-and-division.md)** | **A = 选手 / B = 裁判** 的零重叠目录分工、M1–M4 与 P2 滚动里程碑、前 4 周平替方案 | A/B 协作对齐、接下一棒任务、核对 P2 边界时 |
| **[开源复用与许可避雷清单](reuse-catalog.md)** | `MIT/Apache-2.0/BSD-3` 可直接复用轮子清单 + `FSL`/`AGPL` 禁拷贝红线 | 想引入任何外部依赖或参考框架前 |
| **[当前试验台账](../experiments/README.md)** | 每轮真题跑测结果、真实使用感与 Top 痛点；失效/被替代条目及时归档 | 每次跑完新实验、准备挑下一个痛点改代码前 |
