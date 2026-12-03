# Matbench AMMExpress 原包单折有界验证

Matbench 提交 `2d69448adcdad77c074ffb87619e17ac14366f39` 的原 notebook blob 为 `166f1fb0e646fa5a9cc9d863a0a1b4a9dd70e238`。notebook 代码调用 `MatPipe.from_preset("express", n_jobs=10)`。固定发布的 Automatminer wheel 的 `express` 是 60 分钟、种群 20，TPOT 0.11.0 的默认单候选上限为 5 分钟。另一个 `production` 预置是 1440／20 分钟，使用 TPOT 默认种群 100。发布预测归档另载 1440／20 分钟、种群 200 和 `n_jobs=10`，notebook 的说明建议约 26 小时。现有原件未确认当时采用哪一条启动路径。 [原 notebook](https://github.com/materialsproject/matbench/blob/2d69448adcdad77c074ffb87619e17ac14366f39/benchmarks/matbench_v0.1_automatminer_expressv2020/notebook.ipynb) · [原预置](https://github.com/hackingmaterials/automatminer/blob/c5a66e30b18897652856cc3f7e1b8e2f93b32508/automatminer/presets.py)

Automatminer `1.0.3.20200727` 的 PyPI wheel 发布于 2020-07-28，SHA-256 为 `2014f6c8fd07438df914f71a7da466d948730b4643a68f7730626e1c9e07830b`。它固定依赖 matminer 0.6.2、pymatgen 2020.1.28、TPOT 0.11.0、skrebate 0.6、PyYAML 5.1.2、scikit-learn 0.22.2。Matbench 0.1.0 的 PyPI 版本接口返回 404，官方 Git 标签为 `2059438737e838a2d3942f4d5c4df5d5250398fc`。Git 标签组合安装在 wheel 元数据的带引号版本值处失败。其声明的 matminer 0.6.5、pymatgen 2021.2.16、scikit-learn 0.24.1 也与上述精确版本不一致。Python 3.12 的二进制包探针因旧 matminer 缺 wheel 退出。 [Automatminer PyPI](https://pypi.org/project/automatminer/1.0.3.20200727/) · [Matbench 标签依赖](https://github.com/materialsproject/matbench/blob/2059438737e838a2d3942f4d5c4df5d5250398fc/requirements.txt)

独立 CPython 3.8.20 环境实际构建并安装旧包，依赖检查和原 `MatPipe` 导入通过。历史 v0.1.0 官方折文件与本云电脑固定折文件逐字节一致。沿 notebook 的列与行序，从官方文件构造 `fold_0` 的 **249 条训练、63 条留出**，留出目标在预测完成后才参与 MAE。只跑原包的 `express` 管线一次，保留五折内部选择与原负 MAE 准则。资源变更为单核、30 秒搜索、单候选 6 秒、总进程 210 秒、固定 seed；关闭更新查询。

| 阶段 | 实测 |
| --- | --- |
| 特征生成、清洗、降维 | 145 → 137 → 25 个特征，25 个都在发布的 26 个特征中 |
| 原 TPOT 实际拟合 | 拟合含特征步骤 103.20 秒，104 个候选记录 |
| 原 `MatPipe.predict` | 63 个留出预测，MAE 111.9277703 MPa |
| 预算 | 一次新拟合，零 Python socket 外连尝试和模型 API 调用 |

发布归档 fold 0 MAE 为 109.3058237 MPa，本次采用有界搜索。发布归档注明的 24 小时搜索尚待复跑。事前方案于北京时间 19:22:43 保存，运行在 19:24:46 写出预测与结果，进程使用 `timeout --kill-after=5s 210s`。63 个新预测逐行核对官方测试身份和 MAE。事前方案 SHA-256 为 `f6f44e2531fde97a58a6c4204542052a710d79ca26c08b0947bbd2f3ccd05ced`，预测 SHA-256 为 `c38145cc121ced96fe88d7d0180f3915c716aaa4826cab5c38c53dbf2ceaeeb4`。

## Linux 复跑

从当前产品仓库根执行。拟合使用本机包与文件，首次准备会下载旧包和官方折。编译旧版 pymatgen 与 PyYAML 需要本机 C 编译器。

```bash
trial=$(mktemp -d /workspace/scratch/ammexpress-fold.XXXXXX)
export UV_CACHE_DIR="$trial/cache"
mkdir "$trial/tmp"
uv python install --install-dir "$trial/pythons" 3.8.20 --no-bin
uv venv --python "$trial/pythons/cpython-3.8.20-linux-x86_64-gnu/bin/python3.8" "$trial/venv"
py="$trial/venv/bin/python"
uv pip install --python "$py" setuptools==57.5.0 wheel==0.37.1 Cython==0.29.36 \
  numpy==1.18.5 scipy==1.4.1 pandas==1.0.5 scikit-learn==0.22.2 joblib==0.14.1
uv pip install --python "$py" --no-build-isolation pymatgen==2020.1.28 matminer==0.6.2 \
  TPOT==0.11.0 skrebate==0.6 PyYAML==5.1.2 monty==3.0.4 ruamel.yaml==0.16.13 deap==1.3.3
wheel="$trial/automatminer-1.0.3.20200727-py3-none-any.whl"
curl -fsSL 'https://files.pythonhosted.org/packages/9c/89/2d1f474af72b4bde7f3fc0c1d299123c5f3af6e6047682765a47387f7ace/automatminer-1.0.3.20200727-py3-none-any.whl' -o "$wheel"
printf '%s  %s\n' 2014f6c8fd07438df914f71a7da466d948730b4643a68f7730626e1c9e07830b "$wheel" | sha256sum --check
uv pip install --python "$py" --no-deps "$wheel"
uv pip check --python "$py"
git clone --depth 1 --single-branch --branch v0.1.0 --filter=blob:none --no-checkout \
  https://github.com/materialsproject/matbench.git "$trial/matbench"
git -C "$trial/matbench" show 2059438737e838a2d3942f4d5c4df5d5250398fc:matbench/matbench_v0.1_validation.json > "$trial/folds.json"
data=src/autoresearch/data/matbench_steels.json.gz
"$py" -B scripts/run_ammexpress_legacy_fold.py freeze --data "$data" \
  --folds "$trial/folds.json" --freeze "$trial/design.json"
TMPDIR="$trial/tmp" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  timeout --kill-after=5s 210s "$py" -u -B scripts/run_ammexpress_legacy_fold.py run \
  --data "$data" --folds "$trial/folds.json" --freeze "$trial/design.json" --output "$trial/fit"
```

本次实际证据位于 `/workspace/scratch/ammexpress-legacy-20261123`。其中 `attempt-1/result.json` 和 `attempt-1/predictions.json` 保存实际模型选择和 63 个预测，三个阶段 JSON 保存特征。实际依赖见 `legacy-environment.txt`，构建日志为 `legacy-numerical.log` 与 `legacy-deps.log`。旧版本安装失败与成功运行分别见 `combined-resolution.log`、`modern-dependency.log` 和 `fit-attempt-1.log`。限时搜索的重跑会生成自己的候选和预测记录。
