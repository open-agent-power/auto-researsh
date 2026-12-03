# P3 · 项目检索按原件身份限定范围

上一批开发查询暴露出新读成员记录先占满结果窗口的问题。本轮在六个真实项目上冻结十五条新查询，按已保存选区复核目标原件、片段和缺件情形。资料包括原稿及成员表、GovInfo 原段及运行回执、NumPy 比较、Fairlearn 切分和 OpenML 复现。未使用上一轮六条排序开发查询。每个限定请求的文档 ID 和原件 SHA 由调用方提供，判别目标的实际文字另存在题标。

三种路线共用原 FTS 字段、冻结项目及每次最多两个片段。第一种用原有项目返回的首条。第二种在原有的两条返回内筛同一精确身份。第三种先限定选区和原件再检索。十一条有明确相关片段，首条满足身份及内容判据的数量分别为 **6、10、11**。B1 原表一例在原有窗口外，先限定来源后实际返回第 3 页表格。已知出处的检索可用该入口，尚需单独验证根据问题识别出处的能力。

三条身份负例覆盖文档与另版论文 SHA 配对、请求未读过的原代码选区、把别项目选区带到当前项目，均明确拒绝。第四条在有效选区内无词法命中，正常返回空证据。三条负例在不限定来源时各返回两份其他片段。检索保持原状态，既有索引、预算及原请求账本均沿用。

## 使用与验证

`ResearchProject.knowledge`、`GET /api/project/knowledge` 和 `run_research_project.py knowledge` 支持成对提交原回复中的 `source.id` 与 `source.sha256`。文档 ID 对应已提取的一个精确选区。HTTP 参数为 `document_id`、`source_sha256`，CLI 参数分别为 `--document-id`、`--source-sha256`。返回的 `source_scope` 包含该选区的提取文本身份，位置见 `evidence[].source.metadata.locator`。无匹配时 `evidence` 为空。错配或不可用返回 `INVALID_SOURCE_SELECTION`，缺少 HTTP 配对返回 `INVALID_QUERY`。

两个独立进程的十五项完整结果字节一致。十五项均经六个本机真实 HTTP 工作台验证，另核六次缺一项身份的拒绝。CLI 复核正常命中、错误版本及有效范围无结果。开发检查中知识相关 71 项和项目运行时 1 项通过。证据位于 `runs/project-source-scope-20261122/` 的 `frozen-design.json`、`results.json`、`results-replay.json`、`http-results.json` 及 `cli-results.json`。

~~~powershell
$r = 'runs/project-source-scope-20261122'
.venv/Scripts/python.exe -B scripts/evaluate_project_source_scope.py --design "$r/frozen-design.json" --runs runs --output "$r/results-new.json"
~~~

## 知道来源后的证据判断

三个真实项目各使用一个固定选区，分别问一条原文能直接回答的问题和一条需要新增证据的问题。六题均实际拿到精确选区。直接采用任何命中通过 3 / 6。本机固定摘要的 Qwen3 4B 在六次单调用中通过 **5 / 6**，原文不足以支持因果或换机器复现时能等待。唯一错例把 Fairlearn 同一数据集第二切分的平衡准确率用到了另一套数据。实际用量为 953 输入和 69 输出 Tokens。本探针只记录使用或等待建议，错例未用于生成项目结论。异进程使用同一请求和原回复重放一致。

`sufficiency-design.json` 保留事前判据，`sufficiency-model/` 保留全部原请求、提取证据、回复与评分。

~~~powershell
.venv/Scripts/python.exe -B scripts/evaluate_scoped_evidence_use.py --design "$r/sufficiency-design.json" --runs runs --output "$r/sufficiency-model"
~~~
