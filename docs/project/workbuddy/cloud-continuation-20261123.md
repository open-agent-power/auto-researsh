# 11 月 23 日 · 云电脑执行回执

北京时间 18:42 从 `75b1048` 接手。仓库与远端一致。主控负责契约、集成和工作台，另有上游复现、接入、独审和检索评测成员，各用独立工作区。旧 Windows 原件和本轮重建的项目分别保留身份。当前云电脑未挂载旧运行目录，历史配额账延续原记录。

## 当前阶段

| 阶段 | 本轮实测 | 待验收 |
| --- | --- | --- |
| P0 · 接手 | GitHub、工作树、运行环境和租约已核验。已绑定本机的三小时继续任务。 | 首次计划触发为 21:42。 |
| P1 · 上游复算 | M4 118/245 直跑与正常项目派发的六个分数一致，原 ID 重放，两个报告的四个文件均经核验。BEIR 原 Elasticsearch 在独立本机索引处理 300 题，三次排名内容一致。 | 后续展示沿原数据研究用途，公开分发原件的许可仍待证。 |
| P2 · 配方库 | 在新云重建 Matbench、Fairlearn、NumPy ASV、BEIR、OR-Tools、OpenML、M4，以及 data-to-paper B1 和 Agent Laboratory 的可执行部分。 | 原 AMMExpress 训练、B1 原整篇模型及文献工作流、完整 Agent Laboratory YAML 仍为部分验收。GPT Researcher 用固定输入在本机重建。 |
| P3 · 两轮与对照 | 材料原生评分后读完整原件，缺件等待，跨进程重放。美国联邦法规真实 OKS 召回后经工作台完成两轮。独立 HMDA 和 FCC 评测均已实跑。 | 材料新案例的 AgentArts 中国站实际运行、云端实时 OKS 和原生平台回流待验。 |
| P4 · 复现与演示 | 独立干净环境安装 wheel，读取实际前端、两轮工件与 4 页报告。GovInfo 与 Matbench 平台节点均从正式原件在本机重建两次。 | 旧控制台原回执、平台录像、队伍 Word 及合照待接续。正式提交渠道仍需按官方通知核对。 |

## P2 新云证据

| 配方 | 新工作区结果 |
| --- | --- |
| M4 | ESRNN 118 的 sMAPE 9.328443、MASE 0.893046、OWA 0.440163，FFORMA 245 为 11.505702、0.818598、0.483841。原项目派发与直接评分逐项一致。 [输入授权和证据路径](m4-input-rights-20261123.md) |
| BEIR | 原 Elasticsearch nDCG@10 0.69064、Recall@20 0.85494，固定较早版本直跑与后来版本词法兼容运行排名一致。论文 nDCG@10 0.665 留作公开参照。 [回执](w04-beir-scifact-official-20261123.md) |
| OR-Tools | 原最小例工期 11。FT06 与 LA01 同输入工期一致，固定追加求解 4 次、按需 2 次。FT06 四轮的 13 个原请求在无求解器环境重放。 |
| Fairlearn | 固定原 10,500 条预测、指标和审计在两个进程字节一致。工作台重算两次留出的 48 个混淆单元并重放 6 请求。HMDA 另行训练、评分和核对数据身份。 [HMDA 回执](p3-fairlearn-cross-dataset-20261123.md) |
| OpenML | Weka 两配置各重训 3,196 条官方折内预测，标签全部对上。工作台重算 413 条分歧、93 条共同错例。 |
| NumPy | 同两发布版在 Linux CPU 上共测量 120 个计时样本。广播新版两次耗时为旧版 92.74% 与 89.31%，一次达到 ASV 改善判据。历史 Windows 观察保留。 |
| data-to-paper | 用原历史运行器复跑 B1 探索、分析和制表，卡方 4726.986475，两张表 PDF 完整编译。完整 B1 会话待原记录。 [回执](w04-data-to-paper-b1-replay-20261123.md) |
| Agent Laboratory | 固定 500 条原参考答案的解析和评分通过。原结构化答案有一条规范化差异，已定位。 [回执](w04-agent-laboratory-math500-preflight-20261123.md) |

现行 [清单](recipe-manifest-20261122.json) 记录可见云端文件与实际范围。原件、预算、失败和每次请求的工作目录见 `runs/continuous-20261123/` 及各复跑文档。GitHub 提交携带代码、确定的输入身份和汇总。外发时保留满足分发条件的工件。

## OKS 与浏览器

本机从 [固定 Open Knowledge Studio v0.6.23](https://github.com/open-agent-power/open-knowledge-studio/tree/300f507b6e5594f1a2d30d1307f23a249dca0d35) 安装 CLI。在独立资料库用 `oks recall` 取到 Title 17 § 19.01 原件标题、`tabular-source-first` 和 `tabular-group-first`。实际主审计覆盖 757 条。同输入、授权和证据下，固定做分组，接续读回原件 `[Reserved]`。留出该原件后保留主审计，零次追加读取。三个原请求均已核对重放。复跑使用 [OKS 工作台入口](../../../scripts/run_oks_recipe_batch.py)。

Chromium 在 1440×900 和 390×844 检查了两臂并排或堆叠、四个已完成工件、缺件和只读刷新。已保存 22.72 秒的本地浏览器实际对照录像 `runs/continuous-20261123/local-demo-video/workbench-two-arm-local.mp4`。又从网页附入完整公开 Citrine 原档，单次提交完成审计与来源读取，原文件 SHA、选区和原结果可读回。 [浏览与 HTTP 使用说明](../../local-workbench.md#有界配方运行与对照)

## 接续位置

后台计划复核绑定当前云电脑，每三小时对照总纲、阶段验收和已结算用量。AgentArts 控制台网页可访问，当前桌面浏览器未建立可核验的控制台会话。下一轮优先保留正在进行的固定上游验证，随后复核可用平台会话与套餐用量。新增付费平台调用为零，历史现金结算按原记录保留。
