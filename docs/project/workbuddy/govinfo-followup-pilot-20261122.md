
# GovInfo 追引与改查试点

本轮用 GovInfo 2025 年教育卷和证券卷验证一个决定。给定已经读过的条文和一次后续读取机会，应沿现有引用、在同一 Part 内另查，还是等待指定原件。两卷 XML、13 个问题、对应原文段落及三种规则在首次排名前留档。入口条文按场景预选，覆盖直接引用可用、引用服务于另一目的、指定原文缺失。 [教育卷](https://www.govinfo.gov/app/details/CFR-2025-title34-vol1) · [证券卷](https://www.govinfo.gov/app/details/CFR-2025-title17-vol3) · [冻结题目与判据](../../../examples/research-designs/govinfo-followup-pilot.json)

## 本地对照

三臂使用相同原件、首轮观察和 Part 范围，第二轮最多打开一条。已明确要求准确节号时，三臂都仅可打开该节，缺件时等待。其余题以实际打开预先标注的条文为成功。全文排名沿用既有 BM25，索引含标题层级和正文。融合使用固定常数 60 的标准 RRF，合并全文排名与仅按节标题产生的排名。 [RRF 原论文](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)

| 规则 | 成功 | 取得标注出处 | 按要求等待 |
| --- | ---: | ---: | ---: |
| 可用同章引用优先，缺引用时用章内 BM25 | 7 / 13 | 5 / 11 | 2 / 2 |
| 章内正文 BM25 | 8 / 13 | 6 / 11 | 2 / 2 |
| 章内正文与标题排名融合 | 12 / 13 | 10 / 11 | 2 / 2 |

- 工资抵扣案的入口 § 31.9 首段引用听证申请规则 § 31.5。问题需要的是抵扣前通知内容，融合选择 § 31.3，并保留原文。
- 直接拨款禁止支出案保留为回归错例。正文 BM25 将 § 75.532 排在第一，融合却选择了 § 75.600。该例说明融合可能打破已有正确排序，需要在新题上比较守住正文首候选的办法。
- 逐题记录保留所见原文、引用目标、两路排名、实际打开的节和结果。`results.json` 与本机第二次运行的 `replay.json` 字节一致。

## AgentArts 模型诊断

一次 openPangu-2.0-Flash 开发态调用处理本地试点后的 4 例诊断。输入含问题、已见段落、候选标题和证据编号。原文答案与评价标签保持在本机。模型选择三个节号和一次等待，本机校验编号、章范围、候选及准确节号要求，再执行三次原文读取。错误观察编号、不存在的候选、缺指定原件时尝试改读相邻节均被拒绝。

| 案例 | 模型下一步 | 本机核对 |
| --- | --- | --- |
| 工资抵扣前通知 | 改读 § 31.3 | 打开预先标注的通知条文 |
| 拒绝减免后的听证 | 追到 § 32.6 | 打开预先标注的听证申请条文 |
| 直接拨款用途 | 改读 § 75.532 | 命中融合规则失手处的原文 |
| 电子提交规则缺页 | 等待 § 81.12 | 零次后续读取 |

云端调用 25.88 秒、3,528 Tokens，CU 为 0 / 20，套餐显示由 5.14 万到 5.5 万 / 200 万 Tokens。新增一个未提交的诊断草稿。此次只在云端生成决定，实际原文读取及评价发生在本机。模型诊断样本按试点结果选入，四例是开发验证。金额待结算。 [AgentArts 草稿](https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/agent-center/app-flow/flow?id=34a18661-e824-4a78-8513-8974a5fc8773&from=)

## 复跑

从产品根目录运行。第一次执行使用尚不存在的文件作为输出。

```powershell
$edu = 'runs/w05-govinfo-education-20261122/CFR-2025-title34-vol1.xml'
$sec = 'runs/w05-govinfo-title17-vol3-20261122/CFR-2025-title17-vol3.xml'
$out = 'runs/govinfo-followup-pilot-20261122'
.venv/Scripts/python.exe -B scripts/run_govinfo_followup_pilot.py --design examples/research-designs/govinfo-followup-pilot.json --archive education $edu --archive securities $sec --output "$out/replay-local.json"
.venv/Scripts/python.exe -B scripts/govinfo_followup_model_probe.py --results "$out/results.json" --archive education $edu --archive securities $sec --replies "$out/model-replies.json" --output "$out/model-replay.json"
```

## 适用范围

本轮是有预选首条和已知章范围的开发挑战。下一轮独立评测应让首条从实际排序产生，并核对首条来源与任务范围是否一致。正式采用仍需新题、独立复核及实际用户的接续与耗时证据。

复查保存的排序时发现，先前带层级标题的两个 12 题样本，首条 Part 与标注条文一致。另三批合计 32 道早期开发题，正文 BM25 首条有 4 道跨到错误 Part，RM3 有 5 道。不同批次的语料和选题有差异，这组观察用于说明范围错误需要单独核对。逐题记录见 `retrieval-scope-audit.json`。
