# BEIR SciFact 本机检索与上游评估

2026-11-22 · W04 · 可重放的本地适配

BEIR 的源代码冻结在 `ef83d29307061c65d04b035b4f4e7c18bd8374af`，原示例 blob 为 `f452ee37a2876bcc8e91bc1a7344565e62072222`。原入口默认用 Elasticsearch BM25，初始化会作删除。TU Darmstadt 压缩包下载连接超时，改取 BEIR 发布的 Parquet 语料和 TSV 评判固定镜像。SciFact 资料卡标注 CC BY-NC 2.0，本轮仅本地研究使用。启动隔离 Elasticsearch 的命令被执行环境拒绝，返回 `blocked by policy`，没有得到上游后端实跑回执。 [固定脚本](https://github.com/beir-cellar/beir/blob/ef83d29307061c65d04b035b4f4e7c18bd8374af/examples/retrieval/evaluation/lexical/evaluate_bm25.py) · [BEIR 语料镜像](https://huggingface.co/datasets/BeIR/scifact/tree/b3b5335604bf5ee3c4447671af975ea25143d4f5) · [固定评判](https://huggingface.co/datasets/BeIR/scifact-qrels/tree/2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029) · [SciFact 资料卡](https://huggingface.co/datasets/allenai/scifact)

## 实跑路径

1. 将固定镜像的语料与查询字段转换为现有项目支持的 JSONL，原评判 TSV 原字节保留。5,183 篇文档，300 道官方测试题。原训练集合的 809 题事先按查询 ID 哈希排序分为 404 道开发题与 405 道验证题，官方测试集合不参与划分。
2. 项目控制器先运行 `research.relevance-fixed-pair` 保存 BM25 与 TF-IDF 的前 20 条排名，再运行 `research.relevance-saved-error-audit` 复核已保存的错例。第二次行动复用排名。两个原请求在另一个进程重放，快照与两条行动均一致。
3. 从第一条行动的原工件读取冻结测试排名。使用固定 BEIR 的 `GenericDataLoader` 和 `EvaluateRetrieval.evaluate` 复算。按保存名次给出严格降序分值以保留原排名。评估输出双跑字节一致，项目报告各文件通过长度和哈希核对。

| 本机排序 | BEIR nDCG@10 | BEIR Recall@20 |
| --- | ---: | ---: |
| BM25 | 0.66046 | 0.82922 |
| TF-IDF | 0.63291 | 0.84028 |

测试集逐题 nDCG@10 中，BM25 较高 58 题，TF-IDF 较高 40 题，202 题相同。BEIR 论文表 2 报告的 SciFact BM25 nDCG@10 为 0.665。本机分词、排名和论文后端采用各自实际实现，两个数值分别登记。优先按排序质量保留 BM25，以更深召回为目标时需要另定改动和验收。 [BEIR 论文表 2](https://arxiv.org/pdf/2104.08663)

本轮工作区保留了项目 `project-aee93bffc0d04f1ea18106a0f8df0b56` 的原排序、保存错例审计、上游评分及报告。路径为 `runs/beir-scifact-upstream-20261122`。本项计作有实跑的部分适配，原版 Elasticsearch 检索仍待可用执行环境。

## 本地复跑

```powershell
$r = 'runs/beir-scifact-upstream-20261122'
$code = "$r/source/beir-ef83d29307061c65d04b035b4f4e7c18bd8374af"
.venv/Scripts/python.exe -B scripts/run_beir_scifact_mirror.py prepare --root $r
.venv/Scripts/python.exe -B scripts/run_beir_scifact_mirror.py run --root $r
uv run --no-project --isolated --python .venv/Scripts/python.exe --with 'pytrec-eval-terrier==0.5.11' --with 'tqdm==4.70.1' python -B scripts/run_beir_scifact_mirror.py evaluate --root $r --code $code
```
