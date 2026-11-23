# Auto Research 配方库索引 · 2026-11-20

- 维护人：`upstream`（上游工作流 Agent）· 本文件 owner：upstream（只写本文件；共享状态/计划由主控集成）
- 依据：P2 验收（`continuous-plan.md` 第 36 行）——「十个或更多上游工作流的版本化配方，带原入口、数据与许可、典型输入、原产物、失败条件、反馈分支和 ICT 改造点；每条入库配方有可重跑的最小例和本项目调用记录；条件不足的候选标明阻塞及可替代来源；至少覆盖资料研究、数据评测和工程计算」
- **2026-11-22 验收**：10 张均有实际调用记录，6 张完整最小例，4 张部分实跑。直跑与项目原生执行同输入对照已核 2 张。 [现行 P2 验收](p2-evidence-intake-20261122.md)
- **2026-11-23 更新**：BEIR 补齐原 Elasticsearch，Matbench 原包完成有界单折训练，首批累计 8 张有最小例实跑证据。旧 Windows 运行目录未迁入云电脑，现行清单的旧日志路径仍需接续。 [BEIR 三次运行与原版失败](w04-beir-scifact-official-20261123.md)
- OR-Tools 已由控制器求解，M4 已调用官方评分器复算，OpenML 已核保存预测，BEIR 已做本地检索与上游评分，GPT Researcher 已在同一项目接续取证，Fairlearn 已完成原版与独立留出适配。各条目的验收范围见下表。

## 1. 配方卡总表（10 张）

| # | 配方 | 文档与锚点 | 固定版本/提交 | 覆盖类别 | 状态 | 本项目调用记录 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Matbench `matbench_steels` | [发布预测和覆盖诊断](w04-matbench-steels-20261122.md) | AMMExpress v2020 / 评分源 `2d69448…` | 数据评测 | 官方五折已复算，原包完成有界单折训练，原生项目评分后接续读证 | [原训练](w04-matbench-ammexpress-fit-20261123.md) · [两轮工作台](p3-recipe-workbench-20261123.md) |
| 2 | Fairlearn Credit Loan | [原版及适配](w04-fairlearn-credit-loan-20261122.md) | Fairlearn `0.16.0.dev0` / `2fa7fec1…` / MIT | 数据评测 | 原版、留出和独立 HMDA 均已运行并保留分项权衡 | [跨数据集实测与原件身份](p3-fairlearn-cross-dataset-20261123.md) |
| 3 | NumPy ASV 版本对照 | [固定基准双版本](w04-numpy-asv-20261122.md) | NumPy 2.2.6 / 2.3.5；ASV 0.6.5 | 工程计算 | 已双顺序实测并复算 ASV 比较，工作台可读原计时和待复查信号 | [工作台回执](w04-numpy-asv-20261122.md#工作台接续) |
| 4 | BEIR SciFact `evaluate_bm25.py` | [原词法入口复跑](w04-beir-scifact-official-20261123.md) | BEIR `7e8fac1…` 直跑、`ef83d293…` 兼容、Elasticsearch 7.17.29 | 数据评测 | 原后端、原评分器及逐题原排名重放已验 | [同输入的原生变体](w04-beir-scifact-official-20261123.md#同输入结果) |
| 5 | OR-Tools Job Shop | `w04c-recipe-cards-20261120.md` 卡5 | or-tools commit `100f66e6…` / blob `a79406fe…` / Apache-2.0 | 工程计算 | 独立 FT06、LA01 已验，FT06 同项目四轮接续及重放已验 | [排程与复跑](w04-ortools-jobshop-20261122.md) |
| 6 | OpenML-CC18 | [Weka 公开流程复现](w04-openml-chess-20261122.md) | study 99，task 3，Weka 3.7.10，flow 77/58 | 数据评测 | 公开两配置各重训官方十折，逐行对照及工作台分组通过 | [新训练回执](w04-openml-chess-20261122.md) |
| 7 | GPT Researcher 本地资料 | [固定入口及适配](w04-gpt-researcher-local-20261122.md) | `5cdad9cb…` / 0.15.1 / MIT | 资料研究 | 两臂已跑，缺件后在同一工作台项目读证并重放 | [工作台和报告](w04-gpt-researcher-local-20261122.md#同一个工作台项目接续) |
| 8 | data-to-paper `social_network` | [回链与回放](w04-data-to-paper-social-network-20261122.md) | 1.1.22 / `81df14c…` / MIT | 真实计数、原回放及两版原手稿已审计，完整原研究待重跑 | [手稿原链](w04-data-to-paper-social-network-20261122.md#已发布手稿源链) |
| 9 | Agent Laboratory YAML 例 | [原规划与有限接续](w04-agent-laboratory-reference-plan-20261122.md) | commit `d9017d90…` / MIT | 资料研究 | 原计划角色、本机模型、出处分支与重放已跑，MATH500 全流程待验 | [实际计划和工作台](w04-agent-laboratory-reference-plan-20261122.md) |
| 10 | M4 Hourly 官方评分 | `w04c-recipe-cards-20261120.md` 卡10 | datasetsforecast `1.1.0`，公开提交 118/245 | 数据评测 | 两个提交由官方评分器在原项目复算，六项对上 | [控制器和报告](local-loop-20261122.md#m4-官方评分进入项目控制器) |

文档路径均相对于 `docs/project/workbuddy/`。证据目录：`runs/continuous-20261120/upstream/w02/`、`w04/`、`w04b/`、`w04c/`。

## 2. 固定版本/提交一览

| 配方 | 锚定强度 | 值 |
| --- | --- | --- |
| OR-Tools Job Shop | 强（commit+blob+size+URL） | `100f66e6242ab8bf8d32feb8f3bf086db66ae2b5` / `a79406febd49176474364c5697f41eee1d91e849` |
| BEIR SciFact | 强（commit+脚本 SHA） | `ef83d29307061c65d04b035b4f4e7c18bd8374af` |
| Agent Laboratory | 强（commit，g0） | `d9017d90e329112d2a80b7712f37ee9094d2cd27` |
| Matbench | 强（固定原预测、折、目标和评分模块） | 原结果 `0.1.0` / 评分源 `2d69448adcdad77c074ffb87619e17ac14366f39` |
| Fairlearn | 强（提交、样本、依赖均固定） | `0.16.0.dev0` / `2fa7fec1eb2bb3b1adb34d8e41061a1940539533` |
| NumPy ASV | 强（发布提交、ASV 和基准内容固定） | `2b686f65…` / `c3d60fc8…`；ASV 0.6.5 |
| OpenML-CC18 | 强（任务、原十折、公开 flow、Weka 修订） | study 99，task 3，3.7.10 / 9186 和 9785 |
| M4 Hourly | 中（PyPI 最新，官方页版本缺） | `datasetsforecast 1.1.0` |
| GPT Researcher | 强（commit、版本、归档摘要） | `5cdad9cb434754188b78bd998df18dd8d502cf7e` / 0.15.1 |
| data-to-paper | 强（提交、输入与回链源码固定） | `81df14c4b9600466e645c3b2b336cc54daa3df3a` / 1.1.22 |

## 3. 三类实跑证据

- **资料研究，3 / 3 有实跑回执**。GPT Researcher 已按原项目续作，data-to-paper 已跑真实数据数字回链及回放，Agent Laboratory 已跑原计划阶段与有限接续。 [数据回链](w04-data-to-paper-social-network-20261122.md) · [本地计划](w04-agent-laboratory-reference-plan-20261122.md)
- **数据评测，5 / 5 有实跑回执**。OpenML、M4 和 Matbench 已复核或复算发布预测。BEIR 已执行原生排序、保存审计和上游评分。Fairlearn 已实跑原版与两次留出切分。
- **工程计算，2 / 2 有实跑回执**。OR-Tools 具备原版运行、独立基准、原生派发和同项目接续。NumPy 两个基准已实际计时、复算，工作台保留 120 个原始计时和待复查信号。

## 4. 缺件与下一验收

| 配方 | 主要缺件 | 下一验收方式 |
| --- | --- | --- |
| Matbench | 温度字段阶段、加工与热处理资料、完整发布搜索 | 官方单折已跑原包有界训练，完整发布搜索另行验收 |
| Fairlearn | 独立 HMDA 已换数据集，选中配置与差距降幅有变化 | 若继续检验外推，按新用途固定人群、标签、阈值与成本 |
| NumPy ASV | 本机两基准以外待验 | 工作台已记录广播同向偏慢及比较范围，按实际需要扩机器或输入 |
| BEIR | 产品原生派发原 Elasticsearch | 用项目边界绑定独立索引及原始检索工件 |
| OR-Tools | 真实团队排程与采集反馈 | 沿已验项目绑定读取真实设备观察，保留旧计划及重排证据 |
| OpenML-CC18 | 项目内直接派发训练或第二个任务 | 任务 3 已实际重训。沿同样的固定输入和划分做项目调用对照 |
| GPT Researcher | 第二个独立问题及新资料 | 沿工作台原生取证配方复核新的错对象或缺件分支 |
| data-to-paper | 整篇研究的原工作流重跑与回执恢复 | 原报告、输入分歧、B1 复算和早版回归均已核对。工作台保存真实错引用和两次来源读取 |
| Agent Laboratory | 完整原 YAML 实验和独立规划收益 | 先对照另一真实研究，复核阶段选择、实际工具结果、预算和重放 |
| M4 Hourly | 公开分发原数据与预测归档的条款 | 现有本地评分回执与上游数值继续作为验收依据 |

## 5. P2 差距与接续

11 月 23 日可访问的云电脑中，BEIR 原后端和 Matbench 原包有界单折最小例已补齐。现行清单仍要求 data-to-paper 整篇原流程和 Agent Laboratory 完整 YAML。跨机验收另需核对清单所列旧日志。 [11 月 22 日验收](p2-evidence-intake-20261122.md)

## 6. 证据路径

- 补卡：`docs/project/workbuddy/w04c-recipe-cards-20261120.md`
- 原 4 卡：`docs/project/workbuddy/w04b-recipe-cards-20261120.md`
- 候选骨架与来源：`docs/project/workbuddy/w04-upstream-candidates-20261120.md`、`runs/continuous-20261120/upstream/w04/preflight-and-sources.md`
- W02 决策与复算草案：`docs/project/workbuddy/w02-m4-upstream-20261120.md`、`runs/continuous-20261120/upstream/w02/`、`runs/continuous-20261120/upstream/w04b/w02-dependency-decision.json`
- OR-Tools 身份：`runs/continuous-20261120/upstream/w04b/ortools-identity.md`
- 本轮证据：`runs/continuous-20261120/upstream/w04c/`

## 7. 11 月 20 日首轮历史记录

- 全程零现金只读：未安装、未下载数据集、未实跑、未重建索引、未调用模型、未改源码/冻结包、未 push、未外发；未碰 5 个在途文件、`continuous-status.md`、`integration-receipts.md`。
- 未验证量（各 release/commit、许可、样本数、SciFact NDCG@10、OR-Tools 排程数值、下载体量、YAML 入口等）写 unknown，无猜测。
- OR-Tools 官方页抓取失败、curl schannel TLS 失败已如实登记；未反复重试。
