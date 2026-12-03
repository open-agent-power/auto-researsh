# W04 · data-to-paper 社交网络数字回链

固定 data-to-paper 1.1.22，提交 `81df14c4b9600466e645c3b2b336cc54daa3df3a`，代码为 MIT。两份数据档、项目配置和说明与该提交的 Git blob 一致。数据源由上游记为 Fink 等的公开互动图及 FRAC 成员资料，本轮在本机核对数据，独立数据分发条款待核。最初访问的手稿直链返回 404，随后通过补充仓树找到两个固定版本，核对见下节。 [上游案例和数据](https://github.com/Technion-Kishony-lab/data-to-paper/tree/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/projects/social_network)

## 原版运行及本地适配

在隔离 Python 3.11 环境从固定源安装并实际运行原仓库回放测试，两项均通过。随后对上游两份固定社交网络档独立计数，并用 NetworkX 3.2.1 核对。475 条成员记录全部出现在边中，13,289 条边记录对应 13,289 个不同的有向节点对。本轮只做数量核对。 [原回放测试](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/tests/functional/conversation/test_replay.py)

用上游 `NumericReferenceableText` 给四项计数生成 LaTeX 出处，再调用实际数值引用检查函数。计数适配为已登记的量名、来源锚点及有符号值逐项匹配。

| 运行输入 | 原版数值检查 | 本项目计数检查 |
| --- | --- | --- |
| 四项真实计数和正确引用 | 通过 | 通过 |
| 正确出处、数值错误 | 拒绝 | 拒绝 |
| 引用目标不存在 | 拒绝 | 拒绝 |
| 边数符号翻转 | 通过 | 拒绝 |
| 记录数和去重对数相等时，引用记录数作为去重对数 | 通过 | 拒绝 |

回放用上游原动作日志函数。原样保存含活会话的动作后，11 条消息在重放时变为 22 条。适配复用原动作类型，重放目标换为空会话，再用同一上游入口恢复 12 个动作及完整的 **11 条原消息**。只处理当次程序自行生成的本地日志。两个独立进程的四项计数、逐案决定和 LaTeX 链接输出逐字节一致。 [原引用检查](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/base_steps/base_products_conversers.py#L328) · [原回放入口](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/conversation/replay.py)

覆盖范围为真实源数据的数字回链，以及原动作在本机重放。等值错引用已作为观察进入同一个工作台项目，记录原始规划、实际出处核对和缺件等待。 [工作台接续](w04-agent-laboratory-reference-plan-20261122.md#工作台和复跑)

## 已发布手稿源链

从补充仓 `3704b0508192ff1f68b33be2ef282249f10f1254` 取得带回链的 Manuscript B，从 `dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d` 取得 B1 手稿、HTML 运行回执与同源 Dataset B。四份原件均按 Git blob 校验，两份 PDF 各 21 页可提取原水印文本。早版 459 个命名目标，49 处内部跳转均可解析。后版 B1 未保留命名目标，23 处内部跳转均无法解析。B1 的 HTML 出现后版题名，早版题名没有出现。 [早版带回链手稿](https://github.com/rkishony/data-to-paper-supplementary/blob/3704b0508192ff1f68b33be2ef282249f10f1254/Supplementary%20Data-chained%20Manuscripts/Supplementary%20Data-chained%20Manuscript%20B.pdf) · [B1 手稿](https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/Supplementary%20Manuscripts/manuscriptB1.pdf)

早版正文第 3 页把 13,289 次互动连到第 17 页 `R0a` 的观察数，交互数另列在 `R2a`。两项恰好同值，第 17 页原链接还可转到第 14 页结果代码，两项都取边表行数。直接重算补充数据得到 543 条成员表记录、475 个实际活跃端点、13,289 条边和 13,289 个不同有向对。算术附注 `exp(1.59)` 可独立复算为 4.903749。 [Dataset B](https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/Supplementary%20Datasets/Supplementary%20Dataset%20B.zip)

B1 日志按端点行号连接成员表，再计议院交叉表，并使用 SciPy 的连续性校正卡方。补充仓和程序仓的原始边表逐字节相同，成员表分别有 543、475 行。按记录方法在两份输入上分别复跑，程序仓的四格 `10115 / 472 / 1139 / 1563` 及 χ² 4726.986475 与 B1 手稿和日志吻合。补充仓四格 `9780 / 632 / 1282 / 1595`，χ² 3934.997018。两次计算均由独立公式复核，浮点 p 下溢为 0。历史运行的成员文件身份、图边独立性和原研究完整重跑仍待验。 [B1 运行回执](https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/Supplementary%20Runs/runB1.html)

## 同一项目接续原档和数据版本

工作台项目 `project-ecf58bd6c9ba4902a6cb116ad81e495c` 保存两份原 PDF、两个原成员文件和相同的边文件。首轮用 `tabular-source-first` 实际读取早版第 3、17 页与 B1 第 3 页。适配脚本核对早版的实际原链接和提取文本后保存第二版计划，明确 `R0a` 与 `R2a` 的区别，并安排读取两个成员版本。

第二轮读取两份成员表中同一个实际端点的议院记录及原边样例。按文件版本、发起议院与接收议院分组，原生工具核对 8 组共 26,578 个展开行。适配脚本以工具输出的组计数复算 χ²，并与原输出逐格对照。项目仍待补历史 B1 成员文件身份。两个进程重放 9 个原请求，状态只含两次来源读取、两次本地工具及两版计划。四个导出文件按长度和摘要核验。`published-workbench-verified/workflow-result.json` 保存两个来源行动、组计数行动及实际匹配结果。

项目内检索 `interactions observations 13289` 首位返回早版第 17 页。`Chamber Target 10115 472` 前两位是后读取的成员行，原表为第三。只用 `10115 472` 时首位返回 B1 第 3 页。三条查询回执保存在同目录，排序表现限于本案实际读入的选区。本次接续使用已有配方与明确规则，模型调用为零。

另用三个已有项目的六条开发查询对照词项覆盖重排。B1 混合词、GovInfo §450.326 和钢材 1038 °C 原记录分别从第三升到第一。GovInfo §450.324 的正确段落从第二降到第四。两条原稿相关查询保持第一。开发题、原返回和候选顺序收录在 `retrieval-development-design.json` 和 `retrieval-development-comparison.json`。后续用独立查询检验来源身份和精确定位，再决定候选是否适用。

## 早版两项回归复算

按早版第 13、14 页的原公式，用既有隔离环境 pandas 2.0.3、statsmodels 0.14.6 分别在两个成员版本上拟合。边表固定。Logistic 每臂 13,289 行。Poisson 以发送者及同议院标记聚合，程序仓输入 797 行，补充仓输入 843 行。程序仓成员表的两项拟合共 18 个系数、标准误及 z 值均与论文的显示精度吻合。补充仓只吻合 1 个。

程序仓输入的同议院系数为 1.588851，直接取指数为 4.898117。论文换算用显示值 1.59，得到 4.903749。两版成员表都满足可拟合条件，来源不同会改变统计结果。两个正式进程的结果 JSON 字节一致。历史模型运行的输入身份与研究流程完整重放仍待验。 [早版统计表及原代码](https://github.com/rkishony/data-to-paper-supplementary/blob/3704b0508192ff1f68b33be2ef282249f10f1254/Supplementary%20Data-chained%20Manuscripts/Supplementary%20Data-chained%20Manuscript%20B.pdf)

## 复跑

`runs/data-to-paper-social-network-20261122/` 保存锁定源、依赖、官方测试日志、数字出处和运行回执。实跑目录为 `trace-v4/` 与 `trace-replay/`，其中的 JSON、LaTeX 源和本机动作各自保留。

~~~powershell
$r = 'runs/data-to-paper-social-network-20261122'
& "$r/.venv/Scripts/python.exe" -B scripts/run_data_to_paper_social_trace.py "$r/upstream" "$r/trace-new"
.venv/Scripts/python.exe -B scripts/inspect_data_to_paper_archive.py --archive "$r/supplement-dcd6ff7" --project-inputs "$r/upstream" --output "$r/supplement-dcd6ff7/archive-audit-new.json"
.venv/Scripts/python.exe -B scripts/run_data_to_paper_archive_workbench.py --archive "$r/supplement-dcd6ff7" --inputs "$r/upstream" --root "$r/published-workbench-verified"
$env:OPENBLAS_NUM_THREADS = '1'
& "$r/.venv/Scripts/python.exe" -B scripts/replay_data_to_paper_regressions.py --archive "$r/supplement-dcd6ff7" --inputs "$r/upstream" --output "$r/supplement-dcd6ff7/v0-regression-new.json"
~~~

已发布手稿及两种成员表的两次独立审计输出 `archive-audit-stats-final.json`、`archive-audit-stats-final-replay.json` 字节一致。
