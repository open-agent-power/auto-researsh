# Auto Research — 软件工程全生命周期文档入口

本目录是 **Auto Research 软件工程全生命周期（SWE Lifecycle）** 长期推进的唯一正式文档区，与原研究平台文档物理隔离，职责单一、互不混写。

## 核心文档

| 文档 | 用途 | 适用场景 |
| :--- | :--- | :--- |
| [PRD.md](PRD.md) | **产品需求文档** | 愿景定位、人机协同边界、P0–P2 全生命周期功能需求、治理门槛与双周交付路线 |
| [SPEC.md](SPEC.md) | **技术规格说明书** | 4 大子系统架构、单向依赖防火墙、8 份 `v0.4` 契约与 `runs/<run_id>/` 协议、模块接口与状态机 |
| [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md) | **任务清单与单元测试矩阵** | 开工决策项、Sprint 1–6 可认领任务与交付验收表、L0–L3 分层单元测试规范 |
| [mini-swe-agent-a1.md](mini-swe-agent-a1.md) | **CP0 首题选型与运行证据** | `more-itertools` 首题基线、版本、运行记录与复现命令 |

## 可编辑矢量图表（`assets/`）

以下 SVG 均保留标准 `<text>` 文本与 `<g>` 分组，可直接用于文档渲染，也可拖入 **Figma / Inkscape / Draw.io / PowerPoint（右键“转换为形状”）** 逐元素修改：

- [assets/swe-lifecycle-roadmap.svg](assets/swe-lifecycle-roadmap.svg)：软件工程全生命周期闭环（嵌入 `PRD.md`）
- [assets/system-architecture.svg](assets/system-architecture.svg)：四大子系统架构与单向依赖防火墙（嵌入 `SPEC.md`）
- [assets/harness-state-machine.svg](assets/harness-state-machine.svg)：Harness 受控执行有界状态机（嵌入 `SPEC.md`）

## 归档与参考资料（`reference/`）

早期背景总纲、调研与论文储备已归档至 `reference/`，仅作历史溯源与 P3 储备，**不再作为当前 SWE 施工依据**：

- [Auto-Research.md](reference/Auto-Research.md)（v0.4 原始架构总纲）
- [Auto-research自进化论文研究计划.md](reference/Auto-research自进化论文研究计划.md)（材料序贯实验自进化与负迁移研究草案，P3 储备）
- [自进化科研系统实现调研.md](reference/自进化科研系统实现调研.md)
- [自进化科研论文目录.md](reference/自进化科研论文目录.md)
- `reference/Auto Research 学习卡.html`
