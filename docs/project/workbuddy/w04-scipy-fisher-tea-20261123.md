# W04 · SciPy Fisher 精确检验的原例与取证

### 卡 12 · SciPy Fisher exact TeaTasting

**数据评测。** 固定 SciPy 1.15.3 的 `e29dcb65a2040f04819b426a04b60d44a8f69c04` 和 R 4.5.1 的官方 `fisher.test` Help。SciPy 为 BSD-3-Clause，R 随发布版提供 GPL 许可。输入仅使用帮助页的 TeaTasting 四个汇总计数 `[[3,1],[1,3]]`，保留行 `Guess`、列 `Truth` 和方向 `greater`。未重建原始逐杯顺序。事前提交 `83f32b2` 在两库首跑前保存三尾精确分数、容差、交换列负对照和后续取证判据。 [封存设计](../../../examples/research-designs/scipy-fisher-tea.json) · [R 4.5.1 原例](https://svn.r-project.org/R/tags/R-4-5-1/src/library/stats/man/fisher.test.Rd) · [SciPy 固定源码](https://github.com/scipy/scipy/blob/e29dcb65a2040f04819b426a04b60d44a8f69c04/scipy/stats/_stats_py.py)

使用 SciPy 原 `scipy.stats.fisher_exact` 与 `scipy.stats.contingency.odds_ratio`，独立运行 R 原 `stats::fisher.test`，并在固定边际内用整数枚举 `1,16,36,16,1` 五个权重。R 帮助页写单侧 `p = 0.2429`。实测如下。

| 检查项 | 实际结果 |
| --- | ---: |
| 上尾精确 p | 17 / 70，0.242857142857 |
| 下尾、双侧精确 p | 69 / 70，34 / 70 |
| SciPy 样本优势比 | 9 |
| SciPy 条件优势比 | 6.4083196582 |
| R 条件优势比 | 6.4083088670 |

三组概率在两个实现和整数原算间均通过 `1e-12` 的冻结容差。交换列后下尾等于原上尾。两个条件估计相差约 `1.08e-5`，通过事前的 `1e-4` 容差。用 SciPy 条件估计给固定边际权重加权后，独立均值为 3。两个 SciPy 进程输出逐字节一致，SHA-256 为 `953f6b7bb692924f67214f2dbdde6009dddb9678bfb489ae7cdb0b5112adcd7c`。

**接入和反馈。** 实际估计值差异触发原件核对。在 Workbench 项目 `project-5164f26893fb40459ccb626c5460a81c` 保留问题、两估计值和原资料，原生列质量和分组核对重计 4 格、8 个计数单位。随后同项目实际取证，打开 R Help 第 67–70 行的条件估计定义和 SciPy 两种实际估计，引用可回读原件。把 SciPy 回执摘要配给 R 原文选区时返回 `INVALID_SOURCE_SELECTION`。原生侧用量 2 次本机工具、1 次来源读取、0 次模型与新拟合，7 个原请求在新进程重放后保持快照和报告工件。

**失败条件。** 库版本、原件摘要、方向、边际、留存的精确结果或条件估计超容差时停止登记。原件身份配不上时停在取证边界。该例说明两库的同一检验及各自返回值定义，八个汇总计数只适用于这个例子。SciPy 与 R 的实际执行在固定脚本和隔离容器，项目自身调用的是核对与取证方法。 [SciPy 优势比接口](https://docs.scipy.org/doc/scipy-1.15.3/reference/generated/scipy.stats.contingency.odds_ratio.html) · [R 原方法](https://svn.r-project.org/R/tags/R-4-5-1/src/library/stats/R/fisher.test.R)

## 复跑

从仓库根执行。所有资料和输出保存在忽略目录。R 的独立运行使用 `--network none`，拟合和付费 API 调用均为零。

```bash
r=runs/continuous-20261123-second/scipy-fisher
mkdir -p "$r"
curl -fsSL https://svn.r-project.org/R/tags/R-4-5-1/src/library/stats/man/fisher.test.Rd -o "$r/fisher.test.Rd"
curl -fsSL https://svn.r-project.org/R/tags/R-4-5-1/src/library/stats/R/fisher.test.R -o "$r/fisher.test.R"
printf '%s  %s\n' e82ee08d4c7d0d9ba4d8787384b931e96733742dda736a42ea65f42dbd5babe7 "$r/fisher.test.Rd" | sha256sum --check
sed -n '205,209p' "$r/fisher.test.Rd" > "$r/tea-reference.R"
cat >> "$r/tea-reference.R" <<'RSCRIPT'
stopifnot(as.character(getRversion()) == "4.5.1")
gt <- fisher.test(TeaTasting, alternative="greater")
lt <- fisher.test(TeaTasting, alternative="less")
ts <- fisher.test(TeaTasting, alternative="two.sided")
cat(sprintf('{"r_version":"%s","counts":[[%d,%d],[%d,%d]],"p_values":{"greater":%.17g,"less":%.17g,"two-sided":%.17g},"conditional_odds_ratio":%.17g}\n',
  as.character(getRversion()), TeaTasting[1,1], TeaTasting[1,2], TeaTasting[2,1], TeaTasting[2,2], gt$p.value, lt$p.value, ts$p.value, unname(gt$estimate)))
RSCRIPT
image=docker.io/library/r-base@sha256:a5845a19dbe67a49284a328ad2505cf8688aecaf22e4bbbac581044bbbd11c94
docker run --rm -i --network none --cpus 1 --memory 768m "$image" Rscript --vanilla - \
  < "$r/tea-reference.R" > "$r/r-reference.json"
uv venv --python 3.12 "$r/.venv"
py="$r/.venv/bin/python"
uv pip install --python "$py" numpy==2.2.6 scipy==1.15.3 scikit-learn==1.8.0 \
  h5py==3.16.0 reportlab==4.4.9 pypdf==6.21.4 matplotlib==3.10.8
export PYTHONPATH=src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
script=scripts/run_scipy_fisher_tea.py
"$py" -B "$script" evaluate --r-help "$r/fisher.test.Rd" --r-code "$r/fisher.test.R" \
  --r-output "$r/r-reference.json" --output "$r/exact-evaluation.json"
"$py" -B "$script" evaluate --r-help "$r/fisher.test.Rd" --r-code "$r/fisher.test.R" \
  --r-output "$r/r-reference.json" --output "$r/exact-replay.json"
cmp "$r/exact-evaluation.json" "$r/exact-replay.json"
"$py" -B "$script" register --r-help "$r/fisher.test.Rd" --evaluation "$r/exact-evaluation.json" \
  --root "$r/workbench" --output "$r/workbench-receipt.json"
"$py" -B "$script" register --r-help "$r/fisher.test.Rd" --evaluation "$r/exact-evaluation.json" \
  --root "$r/workbench" --output "$r/workbench-replay.json"
```

首批实跑原件位于云电脑 `/workspace/scratch/w04-scipy-fisher-run`。R 回执、两次 SciPy 结果、项目登记与回放分别为 `r-reference.json`、`exact-evaluation.json`、`exact-replay.json`、`workbench-receipt.json`、`workbench-replay.json`。 [直接运行和项目接入脚本](../../../scripts/run_scipy_fisher_tea.py)
