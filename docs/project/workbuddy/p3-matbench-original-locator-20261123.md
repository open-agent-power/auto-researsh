# Matbench 钢材评分后的原件定位

对已完成的 `materials.matbench-steels-published-score` 工件重新核对五折的 312 条公开预测、原材料数据实测值和绝对误差，从中选最大误差样本。输入包括完整 Citrine v3 原件和 Figshare companion。沿原追溯规则，先用公式和实测屈服强度连到 companion，再按 13 元素重量百分比及同一实测强度查 Citrine。此为事后回链，试样身份须独立核实。 [原数据与评分](w04-matbench-steels-20261122.md) · [Citrine 原件](https://citrination.com/datasets/153092/version/3/file/548651) · [Figshare companion](https://ndownloader.figshare.com/files/13354691)

`matbench_original_locator.locate` 读取有界原字节。它核对原生工件信封指纹、数据与评分器身份，并用从固定上游预测独立生成的摘要核对每条样本的折和预测值。`selection_ready` 返回一个现有 `text_lines` 选区以及对应的 JSON Pointer。多个或零个精确记录均为 `waiting`，多个候选保留各自的原件定位。`Temperature` 来源于 `Yield strength, YS` 属性附带的条件，温度对应的工艺或试验阶段留待补证。

| 同一真实已完成工件 | 定位结果 | 字段值 |
| --- | --- | --- |
| 自动选中 `mb-steels-101`，误差 1142.922329 MPa | `/542`，51047–51141 行 | 屈服强度 1233.3 MPa，Temperature 816 °C |
| 独立样本 `mb-steels-050` | `/561`，52840–52934 行 | 屈服强度 1288.4 MPa，Temperature 982 °C |
| 多重匹配 `mb-steels-058` | `/248`，25162–25268 行。`/257`，26125–26231 行 | 两条均为 1382.2 MPa、1038 °C，保留待区分 |
| 缺匹配 `mb-steels-139` | 等待匹配的原始试验或工艺记录 | 保留缺项 |

从工作台归档取得已完成评分动作的 JSON，再以固定输入运行下列命令。`--diagnostic-row` 仅用于同一工件上的对照。命令输出定位回执；这轮没有新评分、拟合、网络调用或工作台派发。

```bash
python -B scripts/locate_matbench_steels_original.py \
  --score-artifact "$r/score-artifact.json" \
  --original "$r/steeldata_final-autopif_new.json" \
  --companion "$r/steel_strength.json.gz" \
  --output "$r/largest-original.json"
PYTHONPATH=src MATBENCH_ORIGINAL_LOCATOR_INPUTS="$r" \
  python -B -m unittest discover -s tests -p test_matbench_original_locator.py
```

实际重新启动命令后，最大误差定位回执逐字节相同。原追溯脚本迁移复用匹配代码后，输出逐字节相同，仍为 156 条零匹配、152 条唯一匹配、4 条多重匹配。改写某条公开预测并重新封存外层指纹的控制仍被固定预测摘要拦下。

## 原件读取后的字段核对

`verify_saved_matbench_fields` 使用宿主已保存的项目快照、原件读取工件、映射收据和原始字节，连同定位回执，核对固定五折预测的最大误差样本。定位回执中的动作、方案、行和 JSON Pointer 必须与已保存评分、来源动作及原文一致。

- `fields.yield_strength` 保存 **1233.3 MPa**，原值在 `/542/properties/0/scalars`。
- `fields.temperature` 保存 **816 °C**，原值在 `/542/properties/0/conditions/0/scalars`，属于同一屈服强度属性附带的条件。
- `citation` 绑定原文 SHA-256、51047–51141 行、已保存的评分及原件读取动作。`interpretation` 同时保留工艺或试验阶段与试样身份待证。

独立项目在同一原版 Citrine 档案实际读取 `/83`。该条也有 816 °C，实测屈服强度为 2356.4 MPa；以它提交目标样本的字段核对返回 `identity_unconfirmed`，没有字段投影或引用。改写原件 SHA 同样等待；已核原件上的错误单位和数值主张返回 `rejected`。这些核对的新增工具动作和新增来源动作均为 0。

用保存了 `preview-stock.json` 和 `manager/` 的真实项目复核。`manager/` 中需有同项目已完成的源动作。

```bash
PYTHONPATH=src MATBENCH_FIELD_VERIFICATION_INPUTS="$r" \
  python -B -m unittest discover -s tests -p test_matbench_field_verification.py
```

工作台可通过 `GET /api/local-workbench/recipe-batch/<batch_request_id>/matbench-fields/<source_action_id>.json` 读取同样的字段。服务从已完成批次绑定原件读取动作，从同一项目打开实际首轮评分工件及原件。请求只含批次和动作标识。项目切换后仍能沿原批次核对。未确认的来源范围和选区返回 `waiting` 与空字段。
