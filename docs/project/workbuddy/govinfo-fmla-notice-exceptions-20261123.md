# FMLA 通知期限与例外的独立原文核对

固定的 2025 年度 29 CFR 第三卷中，§ 825.300 的六个段落未纳入之前的 FMLA 核对。此次先从官方原件冻结 16 条问句、条件、断言、原文及证据状态，再实际运行两臂。十条有具体数值与位置，六条的范围没有可答固定数字或被扣留。`378406c` 冻结题目，`475684a` 冻结比较脚本，两者均先于首次排名。 [官方 XML](https://www.govinfo.gov/bulkdata/CFR/2025/title-29/CFR-2025-title29-vol3.xml) · [题册](../../../examples/research-designs/govinfo-fmla-notice-exceptions-holdout.json) · [比较脚本](../../../scripts/score_govinfo_notice_scope_holdout.py)

两臂复用同一次原生来源动作，并且每题只使用指定的完整段落。每个数字候选使用安装包已有的时长语法和最多八项的上限。固定臂使用每个数字前后各八个词的 BM25，把问句、显式条件、主张短语和可选尾限定合为查询，选定位置后才比较断言。字面臂调用已安装的保存来源复核器。它同时验证来源、动作、回执与选区的身份，然后比较显式短语。 [生产复核函数](../../../src/autoresearch/source_claim_verification.py)

| 指标（共 16 题） | 固定候选窗 BM25 | 保存来源字面复核 |
| --- | ---: | ---: |
| 状态与位置严格通过 | 12 | 12 |
| 错误支持 | 4 | 2 |
| 等待 | 2 | 4 |
| 其中在已知数字上等待 | 0 | 1 |
| 未解决题上给出判断 | 4 | 3 |
| 逻辑段落读取 | 15 | 15 |

## 精确原文与错例

- § 825.300(b)(1) 的初次资格通知明确写 `within five business days, absent extenuating circumstances`。两个方法都能在通常范围用 `[263,281)` 驳回把同段 12 个月用作初次通知期限的断言。只给出 `extenuating circumstances` 短语并询问该情况实际存在时，两臂仍支持同样的五个工作日。字面命中保留了这项错例。
- § 825.300(b)(3) 的资格未变分支写 `no additional eligibility notice is required`。固定臂误用下一句资格改变后的五个工作日。字面臂落回同句 `[106,114)` 的 `12-month` 并驳回五日断言。该数字描述适用期间，仍未提供附加通知的时限。
- § 825.300(d)(1) 的充分信息触发期限命中 `five business days` `[478,496)`。每个事由的重复指定通知周期命中 `12-month` `[621,629)`。两臂都取到了相应词面和位置。
- § 825.300(d)(5) 的书面变更通知以收到首次后续休假通知起算。两臂在原条件 `the designation notice changes` 下命中 `five business days` `[191,209)`。把条件改为同义表述后，字面臂等待，固定臂仍命中。扣留该段时，两臂均等待并记零次段落读取。
- § 825.300(d)(6) 的 `30-day` `[763,769)` 由 `no more often than once` 与 `only if leave was taken in that period` 限定。未休假的问句中，固定臂仍支持 30 天，字面臂等待。同段 `[1055,1063)` 的 `one week` 属于下一发薪日太近时的触发条件。原文规定 `the notice must be no later than the subsequent payday`。两臂误将一周当成例外下的书面通知期限。
- § 825.300(d)(3) 的已书面列明政策情况仍要求 `oral notice no later than with the designation notice`。该段无可解析的固定日数，两臂都等待。

以上位置使用 GovInfo XML 规范化后段落的零起点字符区间，末端不计入。16 题由同一人查原文、封存和执行，问句共享部分段落，例外与同义改写是有意加入的检验。结果限于此给定条件和精确选区。

## 复跑

使用已缓存的官方 XML，SHA-256 为 `e46e5b7492b6692142409542823d16a2cb9d169a79e28085fbab5155dec39207`。从带原生 Workbench 依赖的 Python 环境执行。

```bash
PYTHONHASHSEED=0 python -B scripts/score_govinfo_notice_scope_holdout.py --xml "$CFR_XML" --output "$RUN"
PYTHONHASHSEED=42 python -B scripts/score_govinfo_notice_scope_holdout.py --xml "$CFR_XML" --output "$RUN" --replay
cmp "$RUN/verification.json" "$RUN/replay.json"
```

本轮一次盘点、一次共享来源动作，复核与重放均新增来源动作 0；没有模型、付费或外部网络请求。官方缓存 6,136,897 字节，两轮原始结果与项目合计低于 1 MB。两次结果的 SHA-256 同为 `8b76a48d6d4a48f7e427298a17565ae1ee63321dc678110dd41860abb502f20e`。本机忽略产物位于 `runs/fmla-notice-heldout/`。
