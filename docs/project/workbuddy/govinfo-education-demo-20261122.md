
# GovInfo 教育卷自主追引演示

研究问题来自固定的 2025 年 Title 34 第一卷开发题。以整卷 1,200 个条文跑带章节标题的 BM25，首条命中 § 32.4 讨论收到通知后的回应，并引用 § 32.3。正确依据是 § 32.3 第 1 段，其中规定至少提前 30 天。云端草稿用两轮模型决策及三个工具节点，从观察、引用到原文定位保存完整过程。 [年度原件](https://www.govinfo.gov/app/details/CFR-2025-title34-vol1) · [AgentArts 草稿](https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/agent-center/app-flow/flow?id=b90816a9-9f5a-45e6-a885-0ef3023a6526&tabId=)

## 实际云端对照

两臂在同一未发布草稿运行，使用相同问题、输入原件、工具、模型、两个模型节点和一个后续读取槽。固定规则在看到可用的明确引文时追引，否则等待。自适应臂自行判断引文是否与问题有关。两条正例引用相同首轮观察 ID，均找到 § 32.3 第 1 段。同预算时这个单案例的结果持平。

| 实跑 | 结果 | 后续读取 | 运行时间 | 实测模型 Tokens |
| --- | --- | ---: | ---: | ---: |
| 自适应正例 | § 32.3 第 1 段，30 天 | 1 | 26.95 秒 | 2,810 |
| 固定对照 | § 32.3 第 1 段，30 天 | 1 | 23.41 秒 | 2,590 |
| 目标原文缺失复跑 | 记录等待和缺失依据 | 0 | 29.23 秒 | 2,905 |

缺失输入首跑止于第二模型节点，无输出。第一模型节点主计量 825 Tokens。随后用同一输入再次运行并取得上表等待结果。额外两次正例运行用于录制，节点计量分别为 2,635 和 2,786 Tokens。所有可见节点计量合计 **14,551 Tokens**。套餐由 **3.49 万增至 5.14 万 / 200 万 Tokens**，**CU 0 / 20**，应用由 **4 / 50 增至 5 / 50**。最终现金结算未知。

开发运行目录为 `runs/agentarts-govinfo-education-20261122/`。其中 `agentarts-demo.mp4` 是实际试运行的逐帧录制，时长 39 秒，附中文字幕。`console-results.json` 拥有三个成功运行和首次失败的控制台摘录，`video-run-receipts.json` 保存额外正例的结果。`run-design.json` 保存事前协议以及输入与代码 SHA-256。

## 工作台接续

原文和云端结果在本机核对后，用正常来源登记进入同一个教育卷项目 `project-bf0888c44ada40198db8a0643210400c`。项目先审计整卷结构，接着通过既有 `tabular-source-first` 配方读取已登记的原文及云端输出。重复提交同一登记和读取请求均保留原状态。项目报告目录中的 PDF、Markdown、原输入和校验清单绑定同一项目快照。 [本机工作台](http://127.0.0.1:18798/#/knowledge)

本机 OKS 用独立资料库查询 § 32.4，并使用实际首轮观察引用的节号查询 § 32.3，后者同时召回 `oks://wiki/legal/strategies/govinfo-follow-reference.md`。两条 Raw 在各自检索中都排第三，按准确节号和年度原件定位后读取，所得原文与云端结果逐字相同。回执为 `oks-live-recall.json`。

云端实际读取草稿中预置的原文切片。远程运行中实时查 OKS、AgentArts 原生 API 自动回流与正式发布仍待验收。此实验是使用事前固定题目的开发对照。三个真实用户任务、复核耗时和方案收益需要另外取证。AgentArts 公开 API 的模型和凭据前提见平台文档。 [调试工作流](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0051.html) · [API 接入](https://support.huaweicloud.com/bestpractice-agentarts/agentarts_06_0022.html)

## 复跑

以下命令从产品根目录执行。输入为 GovInfo 年度固定 XML、本轮控制台摘录与本机 OKS。工具任务输出单独保存在新的本机目录。

```powershell
$xml = "runs/w05-govinfo-education-20261122/CFR-2025-title34-vol1.xml"
$record = "runs/agentarts-govinfo-education-20261122/console-results.json"
.venv/Scripts/python.exe agentarts/build_govinfo_education.py --xml $xml --output runs/govinfo-education-rebuild
.venv/Scripts/python.exe scripts/register_govinfo_education_runs.py --xml $xml --receipts $record --root runs/govinfo-education-rebuild/workbench
oks init runs/govinfo-education-rebuild/oks --no-set-default --no-git
.venv/Scripts/python.exe scripts/recall_govinfo_education.py --xml $xml --receipts $record --kb runs/govinfo-education-rebuild/oks
```

云端将三个生成的 Python 文件按查询、观察、追引接入三个代码节点，模型系统提示使用 [同一版本提示](../../../agentarts/govinfo-education-prompts.json)。调用关系为开始→查询→模型一→观察→模型二→追引→结束。两个模型的用户提示引用对应上游的 `result`。查询样例来自生成目录。

已在空目录重建三个代码节点且逐字节一致，重新建工作台完成登记与重复提交，重新初始化独立 OKS 资料库并命中原文。初赛候选材料位于 ICT 工作区 `outputs/auto-research/参赛材料/`。Word 沿用队伍信息，作品部分已更新并逐页检查。团队合照待补。ZIP 解压后离线核对 19 个文件的 SHA-256，并用保存的模型决定重放三个工具结果。

## OpenML 续交

OpenML task 3 的两条公开预测在 3,196 个原始案例及官方十折上逐行复核，正确率分别为 93.8360% 和 87.4218%。工作台按实际审计结果继续分组，保存 413 条不同判断的折内计数。新导出的 `runs/openml-cc18-chess-20261122/report/` 包含 PDF、Markdown、输入、JSON 和清单。四项文件的大小和 SHA-256 均已核对。结论适用于核验保存结果，无新增模型训练或平台用量。 [OpenML 任务](https://www.openml.org/t/3)

## 实时读取公开来源的探针

独立三节点草稿试跑开始→HTTP GET→结束，请求公开的 § 32.3 XML。开启异常忽略时，结束节点显示成功，HTTP 节点实际返回空正文和状态 0。关闭异常忽略，并分别使用带及不带前导斜杠的路径复查，均在 HTTP 节点停止，未获得响应正文。相同来源的本机请求先取得 200，后续复查超时。当前无法确认平台失败原因。记录在 `http-probe.json` 与 `http-probe.png`。该探针新增一份未提交草稿，主流程保留原版本。控制台显示 6 / 50 应用、0 / 20 CU，MaaS 仍为 5.14 万 / 200 万 Tokens。 [HTTP 节点文档](https://support.huaweicloud.com/lowcode-agentarts/http_node.html) · [探针草稿](https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/agent-center/app-flow/flow?id=9f9176bb-c48e-437c-b7e4-e91fb656aa84&from=)
