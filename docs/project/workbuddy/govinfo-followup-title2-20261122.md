# 联邦资助原文的后续行动对照

本轮按 [P3 的同预算对照要求](continuous-plan.md#阶段交付)，考察 Agent 读到真实首份材料以后，能否保留已有证据、改查一条原文，或在指定原件缺失时等待。

## 第一轮

使用 GovInfo 2025 年 Title 2 第一卷。冻结 8 道开发题，其中 3 道来自前次排序诊断，4 道题此前未运行，1 道移除任务指定原件做等待检查。两臂共有同一条按显式 Subpart 检索产生的首证、最多六个候选标题和一个后续读取机会。固定路线用原正文与标题融合，排除已读条文。Agent 可以保留首证并指出具体段落。评分时原文和段落答案单独保留，未附到模型包。 [官方年度原件](https://www.govinfo.gov/app/details/CFR-2025-title2-vol1) · [题目和判据](../../../examples/research-designs/govinfo-followup-title2.json)

AgentArts 会话过期，云用量未对账。实际在本机 Ollama 使用 Qwen3 4B 的固定量化版本。通用 JSON 输出的首四份回执均截断于输出上限，未派发原文读取，随后停止这一路。加字段约束后另跑全部八题，生成 996 个输出 Tokens。

| 路线 | 满足证据判据或正确等待 | 后续原文读取 |
| --- | ---: | ---: |
| 固定范围内正文与标题融合 | 7 / 8 | 7 |
| 本机 Agent，字段约束 | 2 / 8 | 2 |

模型补到了固定路线错失的设备记录条文 § 200.334，也正确改查到审计频率 § 200.504。五次 `keep` 同时给了不相容的节号，一次指定原件缺失时试图读取别的节号，六次都被拒绝且零读取。查阅权题的理由还把记录保留义务当成了查阅权，属于证据判断错误。首次模型输入按原字节重放一致，评分入口的范围类型已统一为 JSON 自带的数组。

证据保存在 `runs/govinfo-followup-title2-20261122`。 [实际模型版本](https://ollama.com/library/qwen3:4b)

## 第二轮

使用同一八题、同一观察、同一候选和同一评价。模型只选一个操作 ID。选项绑定到已读段落、候选原文或等待，宿主据此附原观察编号。指定原件被移除时，唯一允许选项是等待。八份输出均符合动作契约，通过 **5 / 8**，后续读取 **0**。四道题准确沿用原段落，一道等待由操作范围约束。其余三题都把不能直接支持问题的首证当成充分材料。相比固定路线的 **7 / 8**，本地模型少读资料伴随少解决两题。整条固定检索保留为默认。模型生成 600 Tokens，八次调用的服务端耗时合计约 193 秒。

两种模型模式的评分和本机实际读取可用已存输出逐题重放，重放文件各自一致。两轮结果及官方原文分别登记到本机工作台；每轮登记和原控制器读取用原 ID 重放，均保留一笔读取。项目为 `project-4f9fb23cf73a4493b09181d348df1711` 和 `project-7c3440a3cc3a484f9553ceebc5d09211`，报告在 `report-schema` 与 `report-action`。

下一条资料研究验证应在未使用的新题上先冻结“首证是否足以回答”的判据和固定流程，避免把动作合法性当作证据充分性。正式收益、真实研究者耗时及同输入的 AgentArts 回执仍待取得。

## 复跑

```powershell
$r = 'runs/govinfo-followup-title2-20261122'
$xml = 'runs/govinfo-passage-title2-20261122/CFR-2025-title2-vol1.xml'
$design = 'examples/research-designs/govinfo-followup-title2.json'
.venv/Scripts/python.exe -B scripts/run_govinfo_followup_decisions.py score --design $design --xml $xml --packet "$r/model-input.json" --run "$r/action-receipts" --output "$r/recheck.json"
.venv/Scripts/python.exe -B scripts/register_govinfo_followup_workbench.py --design $design --xml $xml --results "$r/action-results.json" --root "$r/workbench-action"
```
