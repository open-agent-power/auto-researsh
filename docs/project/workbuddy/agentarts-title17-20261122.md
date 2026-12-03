# AgentArts GovInfo 两轮试运行

2026-11-22 在西南-贵阳一的独立任务型草稿中完成。开始于北京时间 13:39:46，结束于 13:40:34，界面耗时 47.91 秒。已在另一标签重开草稿核实 7 个节点、6 条连接和开发中状态。 [打开草稿](https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/agent-center/app-flow/flow?id=4d646f1a-1dea-40bc-ba59-4d19b3afd0a9&from=)

## 实际调用链

| 环节 | 实际结果 |
| --- | --- |
| 来源检索 `代码_2` | 从本次固定的两条公开资料中匹配 GovInfo 原件说明和 § 19.01 的原文标题。检索输出进入首轮模型。 |
| 第一轮 `大模型 → 代码` | openPangu-2.0-Flash 选 `audit_paragraph_markers` 并引用来源。工具扫描全部 757 条，发现 44 条没有 `P` 标记，生成观察编号。 |
| 第二轮 `大模型_1 → 代码_1` | 模型收到首轮真实观察，原样引用观察编号，选择 `group_zero_by_part`。工具根据编号、输入指纹及首轮计数校验资格，随后实际执行。 |
| 结果 `结束` | 44 条、15 个 Part。与本地逐组重算完全一致。Part 23 有 9 条，Part 1 有 8 条。缺少 XML 标记是结构计数。 |

全图从一次研究问题输入自动运行到结束。控制台节点原文、两轮选择、输入指纹、计数和调用链截图保存在本机 `runs/agentarts-title17-20261122/`。其中 `cloud-success.json` 是控制台字段摘录，`cloud-local-verification.json` 是复核结果。GovInfo 输入使用上一轮固定的公开数据。 [GovInfo 年度归档](https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml) · [本地基线](local-loop-20261122.md#govinfo-两轮与出处回查)

## 用量与工程复核

- 两个模型调用分别显示 2,070 和 2,856 Tokens，总计 4,926。两个节点的最大回复长度设为 512，实际输出计量分别为 1,560 和 2,019。该设置不能用作包含思考在内的费用上限。
- 套餐页面显示 MaaS 从约 2.15 万增至约 2.64 万／200 万 Tokens，CU 前后均为 0／20，应用由 2／50 增至 3／50。用户在本轮报告 30 元剩余预算。未发生购买或新建托管运行时，最终现金账单待结算。 [计费说明](https://support.huaweicloud.com/price-agentarts/agentarts_08_0003.html)
- 前两次整图尝试都停在检索节点，调用链未进入模型。第一次返回沙箱禁用 `type()`。第二次返回系统异常，未提供细因。替换为受支持的静态代码并确认检索节点单测通过后，第三次整图成功。失败回执保留。 [代码节点说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0067.html)

本次验收范围是一条公开数据的两轮研究闭环。检索使用草稿内的小型资料集合，结果已落盘为研究回执。OKS 接入、回执自动回流、独立 BM25/RM3 实验和跨领域收益仍待验收。上一轮本地固定配方对照得到同样的计数。

## 回到工作台与检索试点

- 原 GovInfo 项目 `project-25ba0c36dd5840188a9efc3667bf15b0` 已登记实际回执。连续导入返回同一 ID，首次 `replayed=false`、第二次 `replayed=true`，项目执行库文件前后逐字节一致。平台回执区显示 1 次、4,926 Tokens。控制台摘录保留原来源和现金结算缺失。 [操作入口](../../local-workbench.md#将-agentarts-两轮回执登记到已有项目)
- 桌面 1440×900 与手机 390×844 实测查看。首轮观察、第二轮模型引用和工具结果可逐项核对同一编号。15 个 Part 合计 44 条，原始理由及摘录可展开，查看过程零 POST。截图在 `runs/agentarts-title17-20261122/workbench-receipt-*.png`。
- W05 在同一固定年度卷准备 8 道检索试点候选题。文件独立分为查询、候选条文及原文定位、评审口径，目录为 `runs/w05-govinfo-title17-6j4pp2b3/retrieval-pilot-intake/`。例如 Part 10 的期限计算题以 § 10.5 为候选直接依据，§ 12.5 讨论相同问题但适用 Part 12，留作范围混淆项。候选依据均由固定 XML 核出。正式题标、排名差值和样本量仍待核定。
