# W04 · Longley 最小二乘校准与条件数诊断

## 配方卡

### 卡 11 · Statsmodels Longley OLS

- **原入口** `examples/python/ols.py` 的 Multicollinearity 部分。按示例用 `load_pandas`、`add_constant` 和 `OLS.fit()` 拟合，并复算原例的列长度归一化条件数。固定 Statsmodels 0.14.6，提交 `40e6a84d26ac74623c6b94b718f0987ef0351c53`，BSD-3-Clause。 [原例](https://github.com/statsmodels/statsmodels/blob/40e6a84d26ac74623c6b94b718f0987ef0351c53/examples/python/ols.py#L169) · [代码许可](https://github.com/statsmodels/statsmodels/blob/40e6a84d26ac74623c6b94b718f0987ef0351c53/LICENSE.txt)
- **输入与原件** 1947–1962 年 16 条年度记录，`TOTEMP` 为模型响应，六个原字段为 `GNPDEFL`、`GNP`、`UNEMP`、`ARMED`、`POP` 和 `YEAR`。原数据按上游声明属公有领域。NIST 直接下载的 ASCII 源与 Statsmodels 归档规范化换行后逐字节一致。实际模型库中的 CSV、加载器和 OLS 源码均与 Git 固定版的摘要一致。 [数据及声明](https://github.com/statsmodels/statsmodels/blob/40e6a84d26ac74623c6b94b718f0987ef0351c53/statsmodels/datasets/longley/data.py) · [NIST 原件](https://www.itl.nist.gov/div898/strd/lls/data/LINKS/DATA/Longley.dat)
- **原产物和评价** 每行与 NIST 原数据核对。校准比较 7 个系数、7 个标准误、R²、残差标准差和 5 个方差分析量，另核对两个自由度。相对容差 `1e-8`，绝对容差 `1e-12`。输入身份、精确参数、容差和本机预算在 [事前设计](../../../examples/research-designs/statsmodels-longley-conditioning.json) 固定。
- **失败条件与反馈分支** 原件、数据版本或数值校准有差异时停止。原例归一化条件数超过 20 时，调用同一 OLS 方法拟合标准化预测字段，按原行配对比较拟合值，容差 `1e-6`。20 是此例沿用的诊断阈值。
- **ICT 改造点** 把触发原因与原模型证据带回同一工作台项目。完成表格质量检查后，[配方](../../../examples/research-recipes/longley-condition-check.json) 优先执行与 `YEAR` 的数值关联，再接续 NIST 原件读取。`YEAR` 只作描述性诊断目标，原 OLS 的响应是 `TOTEMP`。

## 实跑

23 项校准核对均通过。R² 为 `0.9954790045772952`，原证书为 `0.995479004577296`。模型和残差自由度分别为 6 和 9。原始矩阵条件数约 `4.8593 × 10⁹`，按原例列长度归一化后为 `56240.8691`。

原例的条件数触发第二次拟合。标准化设计矩阵条件数为 `110.5442`，16 条拟合值的最大绝对差为 `1.5993 × 10⁻⁸`，通过事前容差。两次独立进程各完成两次 CPU 拟合，回执与输入 CSV 逐字节一致。回执 SHA-256 为 `86aa58fbfcbf7313c7b6c692e9521072790a06c1c42d4f89d2c5776785455882`。修改 NIST 原件的负例在拟合前被拒绝。

工作台新项目 `project-2af311b931d844af88ac34ac499557dd` 原生完成质量检查、五组 Pearson 配对和一次原件读取。与独立 NumPy 计算的差小于 `1e-12`。其中 `GNP`、`POP` 和 `GNPDEFL` 与年份的样本相关系数分别为 `0.995273`、`0.993953` 和 `0.991149`。凭已登记选区和原件摘要可回查 NIST 的 R²。第二进程重放 7 个原请求，快照保持 `8ab9b7faf59fe335e16e98c707eb2223541474a7ddef408d33a87c01d9701a7a`，四份报告导出文件按清单验过。两次本机工具、一次原件读取，模型/API 调用为零。

本卡的完整最小例覆盖原 OLS 数值校准、同样本条件诊断和原证据接续。拟合使用独立 Python，工作台执行资料和数值审计。校准限于这 16 条年度记录，外推和因果解释仍需其他设计。历史候选的原回执继续按各自范围登记。

## 复跑

在项目根目录执行。工作台命令使用已安装项目及 `sources,reports` 扩展的 Python。

```sh
r="$(pwd)/runs/statsmodels-longley-20261123"
mkdir -p "$r"
pin=40e6a84d26ac74623c6b94b718f0987ef0351c53
curl -fSL "https://raw.githubusercontent.com/statsmodels/statsmodels/$pin/examples/python/ols.py" -o "$r/ols.py"
curl -fSL 'https://www.itl.nist.gov/div898/strd/lls/data/LINKS/DATA/Longley.dat' -o "$r/Longley-official.dat"
uv venv --no-project --python 3.12.14 "$r/.venv"
uv pip install --python "$r/.venv/bin/python" statsmodels==0.14.6 numpy==2.2.6 scipy==1.16.3 pandas==2.3.3
for out in primary replay; do
  "$r/.venv/bin/python" -B scripts/run_statsmodels_longley.py --bundle "$r" --run "$r/$out"
done
cmp "$r/primary/fit-receipt.json" "$r/replay/fit-receipt.json"
python -B scripts/run_statsmodels_longley.py --bundle "$r" --run "$r/primary" --workbench "$r/workbench" > "$r/workbench-receipt.json"
python -B scripts/run_statsmodels_longley.py --bundle "$r" --run "$r/primary" --workbench "$r/workbench" > "$r/workbench-replay.json"
```
