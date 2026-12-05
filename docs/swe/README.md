# Auto Research — 软件工程全生命周期文档入口

本目录是 **Auto Research 软件工程全生命周期（SWE Lifecycle）** 长期推进的唯一正式文档区。本项目固定且仅在远端分支 **`origin/swe-lifecycle`** 上独立开发与演进（不向旧研究平台 `main` 分支合入）。

## 核心文档

| 文档 | 用途 | 适用场景 |
| :--- | :--- | :--- |
| [PRD.md](PRD.md) | **产品需求文档** | 愿景定位、人机协同边界、P0–P2 全生命周期功能需求、治理门槛与双周交付路线 |
| [SPEC.md](SPEC.md) | **技术规格说明书** | 4 大子系统架构、单向依赖防火墙、8 份 `v0.4` 契约与 `runs/<run_id>/` 协议、模块接口与状态机 |
| [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md) | **任务清单与单元测试矩阵** | 开工决策项、Sprint 1–6 可认领任务与交付验收表、L0–L3 分层单元测试规范 |
| [mini-swe-agent-a1.md](mini-swe-agent-a1.md) | **CP0 首题选型与运行证据** | `more-itertools` 首题基线、版本、运行记录与复现命令 |
| [飞书协同主文档](https://bcntk7dgswe2.feishu.cn/docx/SvkSdqSuNomEtyxzq27ccxLPnsd) | **在线主文档与周期台账** | 一站式整合 PRD / SPEC / Sprint 进度台账与可编辑画板（`SvkSdqSuNomEtyxzq27ccxLPnsd`） |

## 可编辑矢量图表（`assets/`）

以下 SVG 均保留标准 `<text>` 文本与 `<g>` 分组，可直接用于文档渲染，也可拖入 **Figma / Inkscape / Draw.io / PowerPoint（右键“转换为形状”）** 逐元素修改：

- [assets/swe-lifecycle-roadmap.svg](assets/swe-lifecycle-roadmap.svg)：软件工程全生命周期闭环（嵌入 `PRD.md`）
- [assets/system-architecture.svg](assets/system-architecture.svg)：四大子系统架构与单向依赖防火墙（嵌入 `SPEC.md`）
- [assets/harness-state-machine.svg](assets/harness-state-machine.svg)：Harness 受控执行有界状态机（嵌入 `SPEC.md`）

## 周期收口与飞书文档同步规范

参照协作体系的 [OKS 注意力交接理念（Discuss → Goal → Learning）](https://my.feishu.cn/wiki/Nt8AwfNZ8iFnjzkGeuVc2gs8nqd) 与 [材料科研自动化建设方案](https://my.feishu.cn/wiki/NlziwvdEWiSxmikVbHNc9BOYn5e)，遵循**「人的职责是作出判断，Agent 的职责是开展工作并提供证据，OKS / 飞书主文档交接注意力」**与**「飞书协作交接 · Git 仓锁契约与证据 · OKS 组织可复用知识」**的三载体分工：

1. **三态严格分离**：飞书汇报必须将 **执行状态**（补丁已导出 / 门禁拦截 / 预算耗尽）、**独立裁判状态**（`passed` / `failed` / 待第二人复验）、**知识与配方晋升状态**（`drafts` 待审 / `inconclusive` / `rollback` / `keep` 已拍板）分开记录，绝不将“跑完公开测试”记作“盲审通过”或“配方晋升”。
2. **每周期阶段汇报固定四问**：每个工作周期（Sprint / 阶段里程碑）收口后，除更新 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md) 外，必须在[飞书协同主文档](https://bcntk7dgswe2.feishu.cn/docx/SvkSdqSuNomEtyxzq27ccxLPnsd)（`SvkSdqSuNomEtyxzq27ccxLPnsd`）的「周期阶段汇报（Discuss → Goal → Learning）」章节追加或更新本期记录，清晰回答：
   - **哪些能力或认识已得到实证支持**（附提交号、`run_id` 与验证范围）；
   - **哪些存在冲突、回归或负向结果**（如实保留负例与失败边界）；
   - **哪些关键证据仍然缺失**（如未过第二人复验、未上 Tier 2 容器或题量未满 15 题）；
   - **下一周期需要什么人工判断与重点目标（Next Goal）**。

```powershell
# 1. 先按章节或关键词定位目标 block ID（禁止全篇 overwrite，保护内嵌画板与评论）
lark-cli docs +fetch --as user --doc SvkSdqSuNomEtyxzq27ccxLPnsd --scope outline --max-depth 2 --detail with-ids

# 2. 按 block_insert_after / block_replace / str_replace 增量写入最新周期汇报与台账状态
lark-cli docs +update --as user --doc SvkSdqSuNomEtyxzq27ccxLPnsd --command block_insert_after --block-id <汇报锚点ID> --content "<本期阶段汇报 XML>"
```

## 归档与参考资料（`reference/`）

早期背景总纲、调研与论文储备已归档至 `reference/`，仅作历史溯源与 P3 储备，**不再作为当前 SWE 施工依据**：

- [Auto-Research.md](reference/Auto-Research.md)（v0.4 原始架构总纲）
- [Auto-research自进化论文研究计划.md](reference/Auto-research自进化论文研究计划.md)（材料序贯实验自进化与负迁移研究草案，P3 储备）
- [自进化科研系统实现调研.md](reference/自进化科研系统实现调研.md)
- [自进化科研论文目录.md](reference/自进化科研论文目录.md)
- `reference/Auto Research 学习卡.html`
