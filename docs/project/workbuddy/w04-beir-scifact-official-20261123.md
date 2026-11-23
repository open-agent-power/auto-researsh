# W04 · BEIR SciFact 原 Elasticsearch 后端复跑

2026 年 11 月 23 日，在当前云电脑的独立单节点 Elasticsearch 7.17.29 中运行 BEIR 原词法示例。配置了本机地址、唯一测试索引和事先校验过的 SciFact 镜像路径。5,183 篇文档已索引，300 道官方测试题均有结果。原 BEIR 评分器得到 **nDCG@10 0.69064、Recall@20 0.85494**。论文表 2 的 nDCG@10 为 0.665，本次差 0.02564。 [原示例](https://github.com/beir-cellar/beir/blob/7e8fac12847fe93b5ad289840d4d60906727c380/examples/retrieval/evaluation/lexical/evaluate_bm25.py) · [论文](https://arxiv.org/pdf/2104.08663)

## 版本与失败记录

原定 BEIR 提交 `ef83d29307061c65d04b035b4f4e7c18bd8374af` 的原例首次在导入时失败。原版规定的 `elasticsearch==7.9.1` 引用 NumPy 2.0 删除的 `np.float_`。锁定 NumPy 1.26.4 后，原例加载题目成功，但在创建 `BM25Search` 时报告缺少 `encode` 和 `search_from_files` 两个抽象方法。此时尚未建索引。 [BEIR 依赖](https://github.com/beir-cellar/beir/blob/ef83d29307061c65d04b035b4f4e7c18bd8374af/pyproject.toml) · [引入抽象方法的提交](https://github.com/beir-cellar/beir/commit/8f8ab89cb0e14782cdbf528abb8e737d5eca97ca)

在引入两个抽象方法之前的 `7e8fac12847fe93b5ad289840d4d60906727c380` 直接运行原词法示例。两个提交的示例、BM25、Elasticsearch 调用和数据加载文件逐字节一致，官方 `EvaluateRetrieval.evaluate` 函数定义一致。随后在原定提交用词法兼容选项复跑。这一选项实现两个未用的嵌入方法，两个方法一旦调用就报错。原 BM25 建索引、检索和评分照常执行。 [旧版入口](https://github.com/beir-cellar/beir/blob/7e8fac12847fe93b5ad289840d4d60906727c380/examples/retrieval/evaluation/lexical/evaluate_bm25.py) · [现行入口](https://github.com/beir-cellar/beir/blob/ef83d29307061c65d04b035b4f4e7c18bd8374af/examples/retrieval/evaluation/lexical/evaluate_bm25.py)

原 TU Darmstadt ZIP 请求返回 HTTP 503。本次继续使用前轮冻结的 BEIR 镜像。确认两份 Parquet 与两份官方 qrels 的 SHA-256 后，按原加载器格式把语料和问句转成 JSONL，原测试 qrels TSV 保留原字节。数据许可按 SciFact 数据卡为 CC BY-NC 2.0，原件和全文日志留在本机。 [语料与问句](https://huggingface.co/datasets/BeIR/scifact/tree/b3b5335604bf5ee3c4447671af975ea25143d4f5) · [评判](https://huggingface.co/datasets/BeIR/scifact-qrels/tree/2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029) · [许可](https://huggingface.co/datasets/allenai/scifact)

## 同输入结果

| 路线 | nDCG@10 | Recall@20 | 执行结果 |
| --- | ---: | ---: | --- |
| BEIR 原 Elasticsearch 示例，`7e8fac1` | 0.69064 | 0.85494 | 新索引，12.181 秒 |
| BEIR Elasticsearch 示例加词法兼容，`ef83d29` | 0.69064 | 0.85494 | 另一新索引，11.645 秒 |
| `ef83d29` 同索引重放 | 0.69064 | 0.85494 | 新进程，关闭索引初始化，4.652 秒 |
| Auto Research 原生 BM25 | 0.66046 | 0.82922 | 项目控制器实跑，BEIR 原评分器 |
| Auto Research 原生 TF-IDF | 0.63291 | 0.84028 | 同一项目、同一官方测试题和评分器 |

三次 Elasticsearch 运行的 **300 条逐题排名及分数全部逐字节一致**，SHA-256 为 `90e201e0f5a578e27b33ba5bed4e6516fb595afefe6bd81b97c2c19dada0a7da`。上游默认的 nDCG、MAP、Recall 和 Precision 四组指标全部一致。表中 Recall@20 用同一排名再调用原评分器取得。原生项目 `project-f0973512c10a46fb9aaee43c9349d466` 保留一次双方法排名和一次原排名的错例核对。两个控制器原请求在新进程重放，项目快照及工件摘要不变，项目报告已导出。Elasticsearch 实跑与项目内两种词法方法各按实际排序登记。 [前轮的项目适配](w04-beir-scifact-20261122.md)

本轮用量为一台本机 Docker 单节点、两个临时索引、两个本机项目工具行动、零模型调用、零付费服务调用。节点只监听 IPv4 loopback 映射，无挂载，验收后已清理。新提交流程拒绝用旧提交原索引重放。证据目录为云电脑 `/workspace/scratch/beir-official-run`，含 `original.log`、`original-v2.log`、`direct/summary.json`、`compatible-v2/summary.json`、`compatible-replay/summary.json`、`native-run.json`、`official-evaluation.json` 及 `report/manifest.json`。

## Linux 复跑

从仓库根目录执行。以下 Docker 命令仅适用于自己新建的临时容器，已存在同名容器时换唯一名称。各运行输出使用新的子目录。

```bash
repo=$(pwd)
trial=$(mktemp -d /workspace/scratch/beir-scifact.XXXXXX)
mkdir "$trial/mirror"
git clone https://github.com/beir-cellar/beir.git "$trial/beir"
git -C "$trial/beir" checkout --detach ef83d29307061c65d04b035b4f4e7c18bd8374af
git -C "$trial/beir" worktree add --detach "$trial/beir-before" 7e8fac12847fe93b5ad289840d4d60906727c380
mirror='https://huggingface.co/datasets/BeIR/scifact/resolve/b3b5335604bf5ee3c4447671af975ea25143d4f5'
qrels='https://huggingface.co/datasets/BeIR/scifact-qrels/resolve/2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029'
curl -fsSL "$mirror/corpus/corpus-00000-of-00001.parquet" -o "$trial/mirror/corpus.parquet"
curl -fsSL "$mirror/queries/queries-00000-of-00001.parquet" -o "$trial/mirror/queries.parquet"
curl -fsSL "$qrels/train.tsv" -o "$trial/mirror/train.tsv"
curl -fsSL "$qrels/test.tsv" -o "$trial/mirror/test.tsv"
uv venv --python 3.12 "$trial/.venv"
py="$trial/.venv/bin/python"
uv pip install --python "$py" 'elasticsearch==7.9.1' 'numpy==1.26.4' 'scipy==1.15.3' \
  'urllib3==1.26.20' 'pytrec-eval-terrier==0.5.11' 'pyarrow==20.0.0' 'tqdm==4.67.1' 'requests==2.32.5'
uv pip install --python "$py" --index https://download.pytorch.org/whl/cpu 'torch==2.7.1+cpu'
container="auto-research-beir-$(basename "$trial" | tr '[:upper:].' '[:lower:]-')"
image='docker.elastic.co/elasticsearch/elasticsearch@sha256:01126a41bb0faf36039fc92d628dc3c3c7a6c487811049d9509545d34be04b92'
docker run --detach --name "$container" --memory 2g --cpus 2 --publish 127.0.0.1::9200 \
  --env discovery.type=single-node --env xpack.security.enabled=false \
  --env "node.name=$container" --env "cluster.name=$container" \
  --env 'ES_JAVA_OPTS=-Xms512m -Xmx512m' "$image"
address=$(docker port "$container" 9200/tcp)
curl --noproxy 127.0.0.1 --fail --retry 8 --retry-all-errors --retry-delay 2 --max-time 5 "http://$address/"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
script="$repo/scripts/run_beir_scifact_official.py"
"$py" -B "$script" --source "$trial/beir-before" --mirror "$trial/mirror" \
  --output "$trial/direct" --container "$container" > "$trial/direct.log" 2>&1
"$py" -B "$script" --source "$trial/beir" --mirror "$trial/mirror" \
  --output "$trial/compatible" --container "$container" --lexical-compatibility > "$trial/compatible.log" 2>&1
"$py" -B "$script" --source "$trial/beir" --mirror "$trial/mirror" --output "$trial/replay" \
  --container "$container" --lexical-compatibility --replay "$trial/compatible/summary.json" > "$trial/replay.log" 2>&1
cmp "$trial/direct/rankings.json" "$trial/compatible/rankings.json"
cmp "$trial/compatible/rankings.json" "$trial/replay/rankings.json"
docker rm -f "$container"
```

用同批镜像复核本机项目时，先在同一虚拟环境安装 `scikit-learn==1.7.2`、`h5py==3.16.0`、`reportlab==4.4.9`，为固定源码建名为 `beir-ef83d29307061c65d04b035b4f4e7c18bd8374af` 的链接，再依次执行现有脚本的 `prepare`、`run`、`evaluate`。用同一目录再次执行 `run` 会核对项目原请求。 [本机复跑命令](w04-beir-scifact-20261122.md#本地复跑)
