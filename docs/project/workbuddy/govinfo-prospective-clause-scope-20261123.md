# 独立原文验证缺席限定与条件后项

四个未纳入先前题册的条文来自 2025 年度 CFR。先按 `36eea00` 冻结 11 个请求、支持或等待状态、原文短语与六个数字的确切位置，再用 `71bd691` 固化比较脚本。普通条件、例外条件、条件触发与后项分别给定。使用了已缓存且哈希一致的 Title 17 第一卷与 Title 29 第三卷。 [冻结题册](../../../examples/research-designs/govinfo-prospective-clause-scope.json) · [Title 17 原件](https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml) · [Title 29 原件](https://www.govinfo.gov/bulkdata/CFR/2025/title-29/CFR-2025-title29-vol3.xml)

在守门修改前的 `a441c0a` 与加入 `ed4c2df` 的两份代码中，复用同一次原生来源动作、同一回执和同一项目快照。保持最多八个整数时长候选，核对了候选列表及固定基线的逐题输出完全相同。每个基线候选的 BM25 窗口保留前后各八个词，查询由原问句与显式条件、主张和相邻尾词组成。 [核对脚本](../../../scripts/score_govinfo_prospective_clause_scope.py) · [字面复核器](../../../src/autoresearch/source_claim_verification.py)

| 指标（11 题） | 固定候选窗 BM25 | 修改前字面复核 | 修改后字面复核 |
| --- | ---: | ---: | ---: |
| 状态与位置严格通过 | 7 | 7 | 10 |
| 错误支持 | 4 | 4 | 1 |
| 等待 | 1 | 1 | 4 |
| 其中在已知数字上等待 | 0 | 0 | 0 |
| 逻辑段落读取 | 10 | 10 | 10 |

## 由实际条文触发的结果

- 17 CFR § 37.203(f)(2) 明写 `Absent mitigating factors, a timely manner is no later than 12 months after the date that an investigation is opened`。询问是否在缓和因素存在时仍有同一个固定上限，原复核器支持 `[151,160)` 的 `12 months`，加入范围限制后等待。明确给出 `absent mitigating factors` 的普通情形仍得到同一个位置。
- 17 CFR § 3.61(b) 以 `Absent extraordinary circumstances` 开头，规定既有时限超过七天时，延长动议须至少提前五天。两处均在明确给出缺席限定时保持支持。只问例外实际存在时，修改前仍支持 `[312,325)` 的 `five (5) days`，修改后等待。
- 17 CFR § 12.16 首段保留两个正例。第一个是送达后 `[7,14)` 的 `25 days`；另一个是 `additional time (not to exceed 10 days absent extraordinary circumstances)` 的 `[145,152)`。修改后两处仍可准确定位。
- 29 CFR § 825.111(a)(3) 写 `unless the employee has physically worked for at least one year at a facility of a secondary employer, in which case the employee's worksite is that location`。询问另有一个一年实施期限时，修改前误把 `[301,309)` 的 `one year` 用于后项；修改后等待。直接问条件要求的工作时长仍准确命中一年。同一段扣留时始终等待。
- 剩余错例出现在 § 37.203(f)(2) 第二句的 `Mitigating factors that may reasonably justify an investigation taking longer than 12 months to complete include the complexity of the investigation`。两版都支持以 `[292,301)` 的 `12 months` 作存在复杂性时的最大时限。原句只列出可说明超过 12 个月的因素。该错例保留。

位置为规范化段落的零起点字符区间，右端不计入。两个方法看到完全相同的标注来源。题目由同一人按目标结构选取、封存和评阅。结果仅说明这些给定短语、已读段落及例外结构，未度量自动抽取用户意图的能力。

## 明确比较关系后的错例复核

`9d80aac` 保留原有数值核对，增加显式比较关系选择。浏览器在同一已读原文中分别提交「不超过 12 个月」和「大于 12 个月」。前者得到 `duration_relation_mismatch`，后者得到支持。两个回执的字面跨度相同，直接显示原文 `longer than 12 months`。若找不到邻接的明确比较词，选择了比较关系的请求进入等待。这个追加检查使用新输入字段，11 条冻结对照的结果保持原记录。

浏览器发出两次只读核对请求，原快照、经理库文件字节和来源用量一致。回执位于 `runs/continuous-20261123-second/asset-scope-browser/verification.json`。

独审核查 `no greater than` 和 `no fewer than` 时，发现只匹配后缀可能改变方向。`eb3351e` 将完整短语及其原字符位置留在回执，遇到临近否定仍不能明确归属的表达则等待。独立复验八条对照，两个否定短语按正确方向通过、按相反方向拒绝，未知结构继续等待。

## 复核运行

用带 Workbench 依赖的同一 Python 环境。先在 `a441c0a` 加入本次新题册和脚本运行 baseline，再在 `ed4c2df` 加入相同的两个文件运行 after，共用本机 `$RUN`。脚本会拒绝改变的题册、原件、项目快照、来源动作、候选和固定臂结果。

```bash
python -B scripts/score_govinfo_prospective_clause_scope.py baseline \
  --title17 "$CFR17_XML" --title29 "$CFR29_XML" --output "$RUN"
python -B scripts/score_govinfo_prospective_clause_scope.py after \
  --title17 "$CFR17_XML" --title29 "$CFR29_XML" --output "$RUN"
```

两次使用同一个来源动作，复测新增来源动作 0。新本机文件共 375,260 字节，未观察到网络连接或套接字绑定，模型与付费调用为 0。`runs/prospective-clause-scope/baseline.json` 的 SHA-256 为 `388cfc87373437076f385ea5d3e4217c4fa07ee366c0c18ec2fb959543303ed3`，`after.json` 为 `9c0183470c38a55dc9629f56d9b5d8e7546c723ed79afd6b989e2ab60c006a80`。
