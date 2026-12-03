
# GovInfo 适用范围验证与取证入口

## 新资料和真实首条

本轮固定新的 GovInfo 2025 Title 5 第一卷，索引含 1,781 条可定位记录。17 道题、原文段落和规则均在首次排名前封存。所有方法都从全文 BM25 的真实首条开始，最多打开一条原文。部分题用同一句问题搭配不同 Part，检验取证能否遵守使用者给出的适用范围。题目标注由开发者核对。 [官方原件](https://www.govinfo.gov/app/details/CFR-2025-title5-vol1) · [冻结题目](../../../examples/research-designs/govinfo-scope-routing-title5.json)

| 方法 | 原始判据通过 | 错误 Part 读取 | 应等待时读取 |
| --- | ---: | ---: | ---: |
| 继承首条命中的 Part | 7 / 17 | 7 | 2 |
| 全卷 BM25 | 7 / 17 | 7 | 2 |
| 使用已知 Part 后运行 BM25 | 14 / 17 | 0 | 0 |
| 使用已知 Part 后融合正文与标题排序 | 12 / 17 | 0 | 0 |
| 使用已知 Part 并限制融合候选 | 13 / 17 | 0 | 0 |

首条排序有 7 道落在错误 Part。比如相同的书面通知问题在全卷首先命中 § 432.105，指定减员范围以后实际打开 § 351.801。指定债权收取范围能改掉错误 Part，但 BM25 仍误读同范围内的 § 179.213。目标原文是 § 179.206。范围核对解决跨 Part 误读，Part 内的证据相关性仍需评价。

## 融合修正和题标复核

采用上一轮固定的 RRF，要求融合首位也在全文 BM25 前五，超出前五时取全文首位。该规则在新卷首次排名前封存，选择受上轮已知错例启发。旧开发题从 12 / 13 提升到 13 / 13，修正了 § 75.532 被泛化标题挤掉的问题。新卷从 12 / 17 到 13 / 17，同卷按范围做 BM25 为 14 / 17。新取证入口采用按范围 BM25。 [RRF 原论文](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)

实际复查发现两道题需要修正。一题只给了 Part 575，就要求单一激励记录规则；招聘激励和延长派驻激励都有相应规定。另一题问了训练记录中的地址和隶属字段，所标原文列的是姓名、组织、金额等。原始 17 题和结果保留。事后暂剔两题时，三种已知范围策略分别为 14 / 15、12 / 15、13 / 15。这个核对用于暴露题标问题，下一轮仍需新题和独立复核。

## 取证入口和工作台

新增 [按范围读取命令](../../../scripts/read_govinfo_scoped.py)。它能按提供的 Part 或 Subpart 编号和正式标题缩小范围。相同问题在招聘激励范围实际打开 § 575.113，在延长派驻激励范围实际打开 § 575.515。修正后的训练记录题实际打开 § 410.503。指定条文超范围、指定原件缺失、Subpart 跨多个 Part 或 Part 未知时，四项实际检查均返回零次读取。

项目 `project-08f55993cdeb4e0d963c63d65ed6feb2` 通过正常来源登记保存三段原文和等待结果。登记与已有读取配方各重放一次，状态保持。报告的 PDF、JSON、Markdown 和输入均校验通过。该轮仅本地运行。 [工作台](http://127.0.0.1:18799/#/knowledge)

## 问句范围与段落定位

取证命令现在也能处理问句开头明确写出的 `Under Part 537, …` 和 `Within Subpart B of Part 179, …`。它按编号核对范围，编号未知、列出多个候选或与命令参数冲突时返回等待。封存的八道题通过七道，含五道取证题中的四道和全部三道等待题。上一轮七个命令调用的选择及读取结果逐项复核一致。 [冻结题目](../../../examples/research-designs/govinfo-explicit-scope-query-title5.json)

唯一失败发生在正确的 Subpart 内。问请求原件首页应怎么标记，整条 BM25 选了收费条文 § 294.109。事后用相同五道取证题比较单段 BM25，五道都命中目标条文，四道定位到正确段落，其中标记题命中 § 294.108 第 2 段。贷款资格题落到同条第 5 段，目标是第 2 段。两种算法均为一次取证，阅读单位分别为整条和一段，结果用于诊断保留。取证默认仍按整条排序。

## 新卷验证

在 GovInfo 2025 Title 2 第一卷的 1,469 条可定位记录上重新验证。先从原件确定 8 道联邦资助取证题及其证据段落、2 道应该等待的控制题，再封存题目和两种算法。题目覆盖书面披露、财务报告、记录、项目结项、间接成本和审计。仍由开发者标注，适用 Subpart 明写在问题里。 [官方原件](https://www.govinfo.gov/app/details/CFR-2025-title2-vol1) · [冻结题目](../../../examples/research-designs/govinfo-passage-title2.json)

一次整条读取命中 6 / 8 条文，这六条都包含标注段落。一次单段读取也命中 6 / 8 条文，其中 5 道选到了标注段落。两种方法都找错设备记录保留和超出最低期限后的查阅权。半年报期限题命中 § 200.328 时，段落排序误选了同条的最终报告期限。两道等待题均零读取，逐题输出重放字节一致。因此保留整条取证。新卷的失败用于下一轮研究任务，验证首份证据无法回答问题时能否根据原文线索选择一个有依据的后续动作。

## 复跑

```powershell
$r = 'runs/govinfo-scope-routing-20261122'
$xml = "$r/CFR-2025-title5-vol1.xml"
.venv/Scripts/python.exe -B scripts/run_govinfo_scope_routing.py --design examples/research-designs/govinfo-scope-routing-title5.json --xml $xml --output "$r/recheck.json" --prior runs/govinfo-followup-pilot-20261122/results.json --fusion-output "$r/recheck-fusion.json"
.venv/Scripts/python.exe -B scripts/read_govinfo_scoped.py --xml $xml --query "Which rule says what records an agency must keep when it determines it will provide the benefit?" --part "Part 575" --subpart "Recruitment Incentives"
.venv/Scripts/python.exe -B scripts/run_govinfo_scope_query_check.py --design examples/research-designs/govinfo-explicit-scope-query-title5.json --xml $xml
.venv/Scripts/python.exe -B scripts/run_govinfo_scope_query_check.py --design examples/research-designs/govinfo-passage-title2.json --xml runs/govinfo-passage-title2-20261122/CFR-2025-title2-vol1.xml
```

Title 5 的 `runs/govinfo-scope-routing-20261122` 和 Title 2 的 `runs/govinfo-passage-title2-20261122` 分别保留逐题排名、已读原文、等待原因、冻结清单和重放结果。未明写编号的范围识别和使用者核对耗时仍待验证。
