# Delaware HMDA 留出集的配对变化区间

在 2019 年 Delaware HMDA 的 13,481 条固定留出记录上，沿用验证集已选的 ExponentiatedGradient（epsilon 0.02、内部索引 10），比较其保存预测与未缓解基线。分析前冻结了重采样口径、主次指标和软件版本。 [冻结设计](p3-fairlearn-hmda-interval-design-20261123.json) · [固定留出评分与验证原件](p3-fairlearn-hmda-native-20261123.md)

| 指标 | 基线 | ExponentiatedGradient | 变化（百分点） | 配对 95% 区间（百分点） |
| --- | ---: | ---: | ---: | ---: |
| 女性组漏判率，主指标 | 25.277% | 27.404% | +2.128 | [+0.936, +3.404] |
| 两组最大误差差距，次指标 | 6.167% | 3.747% | −2.420 | [−4.158, −0.745] |
| 整体平衡准确率，次指标 | 71.343% | 70.978% | −0.365 | [−0.863, +0.126] |

女性组实际遭拒的 1,175 条记录中，839 条两次都判对，283 条两次都漏判，39 条从判对转为漏判，14 条从漏判转为判对。基线共漏判 297 条，选定方案共漏判 322 条。独立逐行计数验证了净增 `(39−14)/1175`。两方案各自的漏判率区间分别为 [22.809%, 27.745%] 和 [24.851%, 29.957%]，变化区间使用同一行上的两份预测。

按实际分组和实际标签分成四层，每层保持原样本量，从两臂预测的四种组合计数做有放回的配对重抽。100,000 次抽样使用 NumPy 2.2.6 的 PCG64 和种子 20261124，取差值分布的第 2.5 与 97.5 百分位。最大误差差距在每次抽样的每一臂分别取组间误报率差与漏判率差的绝对值最大项。以两阶段二项分布额外复核主指标的配对重抽分布，精确分位数为 `[11,39]/1175`，冻结模拟区间为 `[11,40]/1175`，上界相差一条记录。

区间按观察到的四层样本量和已生成的预测计算，基于层内记录可独立交换的假设。分析范围限于 2019 年 Delaware 本次留出，区间未纳入放贷机构或地理聚集、组别选择、模型拟合和验证选臂的不确定性。三个区间各自为 95%，未进行多重比较调整。总体平衡准确率区间跨过零。独立年份的留出验证仍待开展。

## 按冻结输入复跑

准备原生 HMDA 封装和旧 UCI 日期种子逐行预测。旧案预测用来验证边界，替换 HMDA 原件后即使重算外层指纹仍返回 `EVIDENCE_CHANGED`。两次实跑各写一份区间 JSON 与全部 100,000 次抽样计数。零额外模型拟合与付费请求。 [HMDA 封装步骤](p3-fairlearn-hmda-native-20261123.md#固定输入与复跑) · [旧 UCI 跑法](w04-fairlearn-credit-loan-20261122.md)

```bash
interval_root=runs/fairlearn-hmda-intervals-20261123
hmda_packet=runs/fairlearn-hmda-native-20261123/capture/source.json
uci_pred=runs/fairlearn-credit-loan-20261122/holdout-seed-new/test-predictions.csv
uv venv --no-project --python 3.12.14 "$interval_root/.venv"
uv pip install --python "$interval_root/.venv/bin/python" numpy==2.2.6 scipy==1.18.1 scikit-learn==1.8.0
for arm in primary replay; do
  "$interval_root/.venv/bin/python" -B scripts/run_fairlearn_hmda_intervals.py \
    --packet "$hmda_packet" --uci-predictions "$uci_pred" --output "$interval_root/$arm"
done
diff -qr "$interval_root/primary" "$interval_root/replay"
```

两次 Linux 运行的结果和每次抽样计数逐字节一致。`intervals.json` 的 SHA-256 为 `7fe7e2f6249c75afef593c8bd158abe5013e50ec66cfc3c8c1f34516fadb4a3e`，`paired-multinomial-draws.npy` 为 `2995752608b4fbf3208bc7be5a4f236f4d8c251d6d4da2ab12a48228bc8d1eaf`。
