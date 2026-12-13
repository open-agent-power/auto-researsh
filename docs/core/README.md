# Auto Research 核心文档导航（`docs/core/` · v2.2）

> **防跑偏 30 秒速查**：
> - **唯一远端主仓与活跃分支**：`https://github.com/open-agent-power/auto-researsh.git` · 分支 **`main`**
> - **核心定位（v2.2 极薄棘轮控制壳 + 4 层可执行资产 + 注意力对齐看板）**：
>   1. **极薄 Karpathy 棘轮与不可变裁判（`internal/sweflow` + `project-harness.json`）**：高频编码外包给现成强宿主执行器（[worker_adapter.py](../../scripts/worker_adapter.py)），Go 控制面只管多项目解耦、Worktree 隔离与 `changes.patch`/隔离分支导出、门禁前不可变测试/规则 SHA-256 防篡改、三态预算与同错熔断（[pricing-catalog.json](../../config/pricing-catalog.json)）；
>   2. **4 层可执行工程资产，告别纯 `.md` 约束**：
>      - **UI 视觉定调原型库**（[assets/ui-references/](../../assets/ui-references/README.md)）：立项选定即通过 `swe_vault.py freeze-ui` 冻结为 W3C Design Tokens 与 CSS 变量；
>      - **按业务组织的后端模块包**（`assets/business-modules/`：`01-iam-workspace` / `02-billing-quota-ledger` / `03-workflow-control-plane`）：含真实 `sqlite3` 实测的 `schema.sql`、`module.manifest.json`（独占表/公共接口/事件）、契约 Schema、业务级 `enforcers.json` 与验收矩阵；
>      - **Policy-as-Code 机械硬门禁**（[rules.json](../../vault/enforcers/rules.json) + 业务模块规则）与 **改造版 OKS 治理**（`L0–L3` 预算截断、`signal` 报错精准召回、`TTL`/漂移体检、`capture-fixup` 隐式纠偏与统一 [assets/catalog.json](../../assets/catalog.json)）；
>   3. **人类注意力对齐工作台（`internal/api` + `frontend/src/r3-console.ts`）**：顶栏极简预算胶囊、总览页待拍板成品证据卡（`POST /api/v1/runs/{id}/decision` 幂等回写遥测）与统一资产健康灯；底层保持 `internal/domain.DomainPack` 隔离，**先跑透软件工程闭环，长期平滑迁移至科研与材料自动化**。

## 核心文档清单（永远保持 ≤ 5 份高信噪比文档）

| 文档 | 核心内容 | 何时必看 |
| :--- | :--- | :--- |
| **[核心原则、防腐机制与解耦红线（v2.1）](principles.md)** | 拒绝纯 Skills 与责任转移 + 人的 4 项核心注意力 + 5 大工程盲区防线 + 4 把防腐手术刀 + 4 条低耦合红线 | 审视流程是否烦人、防止项目腐烂或模块耦合时 |
| **[系统架构总览（v2.1）](architecture.md)** | Go 硬控制面（状态机/硬拦截）+ Web 实时驾驶舱 + 4 路自动演进信号 + 5 组 SWE 手艺资产卡 + 双层防腐知识治理 | 改造工作台、实现后端硬门禁、建设 SWE 资产库时 |
| **[分工、落地节奏与资产建设（v2.1）](execution-and-division.md)** | 首要任务（SWE 手艺资产建设）+ 3 个防膨胀阀门 + 诚实可行性实底 + A/B 协作边界 | 安排下一轮动手建设、核对分工与验收标准时 |
| **[开源复用、标杆项目与参考清单（v2.1）](reuse-catalog.md)** | 硬控制面/实时控台/在线进化/评测/运维标杆清单 + 仓外参考仓 + 许可禁区 | 引入成熟工程机制、选型参考或核对协议红线前 |
| **[当前试验台账](../experiments/README.md)** | 真实实跑对比数据、失败归因与改进记录；过期即移入 `docs/archive/experiments/` | 每次实跑后留痕、对照前后真实收益时 |
| **[OKS 本地知识库与依据管理](../../kb/oks/README.md)** | 垂类资产卡治理、`code_anchors` 代码锚点死链检腐与淘汰机制 | 沉淀手艺卡或执行周期除腐体检时 |
