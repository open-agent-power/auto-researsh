# 单一工作台环境复算 Matbench、M4、HMDA 与 OKS

从固定提交 `cc75ce1a29fe39eecdd7c0cfd0b6a26ae7aacbd0` 构建产品 wheel，并复制安装到 Linux x86_64 的干净 Python 3.12.14 虚拟环境。同一进程从安装包的 `site-packages` 加载产品、Matbench 和 OKS。官方 Matbench 评分器文件 SHA-256 与固定提交一致，M4 直接导入 `datasetsforecast 1.1.0` 的评分入口。84 个已装包通过依赖检查。 [固定依赖](p4-unified-runtime-constraints-20261123.txt)

| 项目 | 实跑与原件 | 本地工具 / 证据读取 |
| --- | --- | --- |
| Matbench steels | 312 条材料五折留出，20 项官方评分通过，平均 MAE 97.492873 MPa，绝对误差最大样本为 mb-steels-101 | 1 / 0 |
| M4 Hourly ESRNN 118 | 414 条序列，SMAPE 9.328443，MASE 0.893046，OWA 0.440163，完整评分结果与既有产物一致 | 1 / 0 |
| Delaware HMDA | 13,481 条预测及 24 个混淆计数，读取同一划分归档的 `validation.json` | 1 / 1 |
| OKS GovInfo | 本机目录查 § 19.01，回读原文标题 `# § 19.01 [Reserved]` | 1 / 1 |

工作台首页与四个启动端点都通过回环 HTTP。另一个独立进程用四个原请求 ID 恢复，没有配置 OKS 目录。四个项目的回执、项目快照和原行动产物一致，恢复新增工具调用、拟合及模型请求均为零。四个项目保留各自的固定来源和预算。

共享运行时使用 NumPy 2.2.6、SciPy 1.18.1、scikit-learn 1.8.0、pandas 2.3.3、Matbench 0.6、matminer 0.9.3、datasetsforecast 1.1.0 和 OKS 0.6.23。M4 从旧 Python 3.11 环境转入 3.12，保存评分仍完全一致。首次离线安装缺少 matminer 的索引缓存，按同一版本从包索引取回依赖。Python 3.12 导入 utilsforecast 时提示一处上游文档字符串转义警告，四个验证项目均正常执行。

## 构建与复制安装

在包含本说明的产品仓库根目录运行。两个上游路径指向已取得的固定 Git 仓库。命令构建三份独立 wheel，并以完整依赖版本表安装。原始研究输入沿各自已封存的目录提供。

```bash
repo="$(pwd)"
release=runs/p4-unified-cc75ce1
mkdir -p "$release"/{project-src,matbench-src,oks-src,wheels}
git archive cc75ce1a29fe39eecdd7c0cfd0b6a26ae7aacbd0 | tar -x -C "$release/project-src"
git -C "$MATBENCH_REPO" archive 2d69448adcdad77c074ffb87619e17ac14366f39 \
  pyproject.toml setup.py setup.cfg README.md LICENSE matbench | tar -x -C "$release/matbench-src"
git -C "$OKS_REPO" archive 300f507b6e5594f1a2d30d1307f23a249dca0d35 \
  assets cli | tar -x -C "$release/oks-src"
uv build --offline --wheel --out-dir "$release/wheels" "$release/project-src"
uv build --offline --wheel --out-dir "$release/wheels" "$release/matbench-src"
uv build --offline --wheel --out-dir "$release/wheels" "$release/oks-src/cli"
uv venv --python 3.12.14 --no-project "$release/venv"
uv pip install --link-mode copy --python "$release/venv/bin/python" \
  -c "$repo/docs/project/workbuddy/p4-unified-runtime-constraints-20261123.txt" \
  "$release/wheels/agentarts_autoresearch-0.1.0-py3-none-any.whl[sources,reports]" \
  "$release/wheels/matbench-0.6-py3-none-any.whl" \
  "$release/wheels/open_knowledge_studio-0.6.23-py3-none-any.whl" \
  datasetsforecast==1.1.0
uv pip check --python "$release/venv/bin/python"
uv pip freeze --python "$release/venv/bin/python" > "$release/runtime-freeze.txt"
sha256sum "$release"/wheels/*.whl
```

云端实测的产品 wheel SHA-256 为 `dd979ecfce9e561c117b9342f2e323637092b54bd7607e9e6072f0cdd297921f`，Matbench wheel 为 `efaf4d7b5234d60690536ea4b6bdc02dd09efef8e4e7f9b51ec24e4f2966c5cc`，OKS wheel 为 `5d78605fc26d19dc9fab044c1afd9592965bdcf20b9b3a434286fd1d90488822`。wheel 哈希标识此次构建产物，构建时戳随构建环境变化。

## 运行与重放

`MATBENCH_PACKET`、`HMDA_PACKET` 分别指两份原封装，`M4_PROJECT` 指有 `source.json` 和历史行动产物的 ESRNN 118 项目。`CFR_XML` 指已核准的 GovInfo 卷。库目录由新环境的 OKS 可执行文件重新核准，回放时沿用原项目。

```bash
"$release/venv/bin/python" -B "$release/project-src/scripts/run_oks_source_entry.py" \
  --prepare-catalog --xml "$CFR_XML" --oks "$release/venv/bin/oks" --output "$release/catalog"
common=(--root "$release/workbench-check" --matbench-source "$MATBENCH_PACKET" \
  --m4-project "$M4_PROJECT" --hmda-source "$HMDA_PACKET")
env -u PYTHONPATH "$release/venv/bin/python" -I -B scripts/verify_p4_unified_runtime.py \
  "${common[@]}" --catalog "$release/catalog/catalog.json"
env -u PYTHONPATH "$release/venv/bin/python" -I -B scripts/verify_p4_unified_runtime.py "${common[@]}" --replay
```

云端环境、wheel 和完整回执保存在本机 `/workspace/scratch/p4-unified-cc75ce1/`。实际运行回执 `verification/run.json` 的 SHA-256 为 `c097b5ca3b1888a948df2d475fe3ead9e1afa74c731c33aaabd26cc8d69a9ac5`，另进程重放 `verification/replay.json` 为 `8d4b52649512f3ad8649ae0886fdf345bd26249c21e3e5eaad6a4900b6c02f1b`。 [验证入口](../../../scripts/verify_p4_unified_runtime.py)
