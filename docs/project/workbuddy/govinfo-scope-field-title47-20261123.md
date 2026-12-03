# FCC 法规候选中的适用范围核对

2026-11-23 · W05 · 新卷本地对照

## 事前封存

在排名前直接核对 GovInfo 2025 年 Title 47 第一卷的条文和段落。冻结 12 道取证题、两道精确来源等待控制、目标段落的定位短语及可能混淆的条文。输入含 1,293 个条文，原始 XML 为 6,783,943 字节。两次从 GovInfo 下载逐字节一致，SHA-256 为 `d549a74d16ec7afd471be68e87e6bc6274bf3495ed68fcbe7e18773c24327479`。题册提交 `99e0689`、评分实现提交 `75726cf` 在原始工作分支均先于第一次排名。 [GovInfo 年度原件](https://www.govinfo.gov/app/details/CFR-2025-title47-vol1) · [冻结题册](../../../examples/research-designs/govinfo-scope-field-title47.json)

三臂共享全卷 BM25 首份原文、至多六个相同的后续候选、原文和一次追加读取额度。候选来自正文、标题、融合与首条引用。固定融合选择下一条候选。字段臂按提问给出的字段类型排首条与候选段落。范围臂先按提问给出的 Part、Subpart 筛去范围外候选，再用同一字段规则。范围来自请求，题标只参与验证与评分。精确指定的原件缺失，或和申请范围矛盾时，三臂均等待。

严格命中要求最终选择的原文确实包含冻结的目标段落。沿用首份原文时，要指到目标段。另计原记录是否已经包含目标节，以保留首份证据对结果的贡献。两道控制须以相应的理由等待，追加读取为零。阅读计数是选择后实际提取原文的逻辑动作。每臂共享 14 次首份读取。构建索引和匹配候选段落使用同一份本机 XML，单列于预算解释。

## 实跑结果

| 方法 | 最终选证严格命中 | 首证或后续原文保留目标节 | 等待正确 | 追加读取 | 范围外追加读取 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 固定正文与标题融合后改查 | 0 / 12 | 11 / 12 | 2 / 2 | 12 | 7 |
| 字段段落排序 | 8 / 12 | 12 / 12 | 2 / 2 | 4 | 1 |
| 先限定 Part、Subpart，再按字段排序 | 8 / 12 | 12 / 12 | 2 / 2 | 3 | 0 |

首份原文已有 11 个目标节，另一个目标在共享候选内。固定改查的严格分数反映其每次把后续原文选作用于回答的证据。它的保留记录仍含 11 个目标节，两项分数描述各自的对象。

- **相同文字、不同范围。** § 6.11 与 § 7.11 第 3 段逐字相同，均写明按请求以替代格式提供文档时不加价。提问指定 Part 7。字段臂追加读了 Part 6，范围臂沿用首份 § 7.11，省掉一次范围外读取。范围臂未指到第 3 段，严格计为未通过。
- **同一范围内的不同期限。** 制造商答复无障碍投诉的目标是 § 14.36 第 4 段的二十天。两种字段策略均改读 § 14.32 第 13 段的三十天，该条规定消费者在争议协助未和解时开始投诉的期限。两条同属 Part 14 Subpart D。
- **同一原文里的相关段落。** 全国预警测试的通知期在 § 11.61 第 17 段，两种字段策略各沿用同节中的错段，目标仍未定位。§ 10.220 第 1 段的 `sixty (60) days` 也未匹配原时长正则，两臂均转读 § 10.250。
- **一次追加取证有效。** 塔架完工通知题实际首条是 Part 17 Subpart A 的 § 17.4。两种字段策略均追加读到 Subpart C 的 § 17.57 第 1 段，取回完工后五天的依据。固定融合追加读了灯光记录条文。

明确范围在本试验少读一次范围外原文，严格命中未增加。题目按难例取样并由同一开发者标注，结果适用于这个有界取证对照。当前继续保留原默认策略，后续可用独立题集检验字段表达、正确原文的段落定位，以及缺少显式范围时的处理。

## 复跑与工件

从仓库根目录执行。运行只使用 Python 标准库和仓库本地代码，模型、外部推理 API、付费用量均为零。

```bash
mkdir -p runs/govinfo-title47
curl -fLsS https://www.govinfo.gov/bulkdata/CFR/2025/title-47/CFR-2025-title47-vol1.xml \
  -o runs/govinfo-title47/CFR-2025-title47-vol1.xml
PYTHONHASHSEED=0 python -B scripts/score_govinfo_scope_field.py \
  --design examples/research-designs/govinfo-scope-field-title47.json \
  --xml runs/govinfo-title47/CFR-2025-title47-vol1.xml --output runs/govinfo-title47/primary.json
PYTHONHASHSEED=42 python -B scripts/score_govinfo_scope_field.py \
  --design examples/research-designs/govinfo-scope-field-title47.json \
  --xml runs/govinfo-title47/CFR-2025-title47-vol1.xml --output runs/govinfo-title47/replay.json
cmp runs/govinfo-title47/primary.json runs/govinfo-title47/replay.json
```

两次运行的逐题 JSON 完全一致，SHA-256 为 `0e89189b6390e3bd6425f35ca3e21d39770f248a9f6beb84459566539e26f471`。记录含 14 条请求摘要、共同首条、逐题候选、所选原文、证据文本、关联段号与等待理由。另从 XML 核对同文字错例和全部成功引用，检查追加读取回执与计数一致。改动 XML 字节和改错题标定位均拒绝评分。 [评分入口](../../../scripts/score_govinfo_scope_field.py)
