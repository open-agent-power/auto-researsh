# W04 · data-to-paper B1 分阶段回放

## 原版入口和记录边界

仍以 data-to-paper 1.1.22 提交 `81df14c4b9600466e645c3b2b336cc54daa3df3a` 为配方入口。该版本的官方完整回放测试使用 `prime_numbers` 项目和固定 `response_recordings.json`。在隔离 Python 3.11 环境运行这项测试及两项官方动作回放测试，3 项均通过。测试进程拒绝 socket 连接。生成的 `paper.tex` 与官方预期逐字节一致，SHA-256 为 `1922ac5c98a35b4a28df7c0c3754b16cda8a1fe477f5cd53be1dea081b9bc683`，另生成 3 页带水印 PDF。 [官方完整回放](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/tests/integration/full_run/test_full_run.py) · [原始响应文件](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/tests/integration/full_run/correct_files/response_recordings.json)

同一 1.1.22 的 `HypothesisTestingStepsRunner` 在 `social_network/open_goal` 和固定两份数据上实际启动。使用空响应文件及禁止网络的进程，取得 Data Exploration 阶段的 `LLM Server` 缺少 API key 终止回执，工作流没有产出论文。B1 补充仓的渲染日志包含模型文字、书目展示、原采用代码和运行迭代。固定程序仓与补充仓公开树均未发现 B1 的 `response_recordings.json`、`conversation_actions.pkl`、文献与向量响应缓存或代码运行缓存。二阶段文献记录显示查询结果数量和部分书目，完整检索响应与向量仍需取得原件。 [原 runner 的记录格式](https://github.com/Technion-Kishony-lab/data-to-paper/blob/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/base_steps/base_steps_runner.py) · [B1 公开运行日志](https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/Supplementary%20Runs/runB1.html)

## B1 公开产物实际回放

B1 HTML 的 Git blob 为 `11c73772bae44cfc72bcfa62412e687f048b390f`。从日志里实际采用的 `SURROGATE` 记录恢复三段代码，固定每段 SHA-256。历史源码 `b8a4e7075774920341fa501fe56dbb2c0df3b783` 含 B1 使用的 `my_utils.to_latex_with_note` 及 `format_p_value`，并允许原统计代码的 SciPy 返回值解包。另一候选历史提交 `8111c09dbc218216af77d63b17c0b8a16987a3bf` 的原默认运行实际拦下解包，保留失败日志。本次采用公开早版源码以匹配所需接口和运行行为，B1 原作者历史环境的精确源码身份仍待证。 [采用的历史源码](https://github.com/Technion-Kishony-lab/data-to-paper/tree/b8a4e7075774920341fa501fe56dbb2c0df3b783) · [避免解包的后续实现](https://github.com/Technion-Kishony-lab/data-to-paper/commit/47d340da)

| 环节 | 实际产物和核验 |
| --- | --- |
| 数据装载 | 成员表使用固定程序仓 475 行，13,289 条边与补充仓相同。补充仓成员表的 543 行版本继续保留，以解释先前的数值差异。 |
| 探索 | 原 `CodeRunner` 执行 29 行未改写的已采用代码，数据探索文本与 B1 首次展示的完整输出一致。 |
| 分析 | 原 `CodeRunner` 执行 53 行原代码。交叉表 10,115 / 472 / 1,139 / 1,563，χ² 为 4726.986474943595，浮点 p 下溢为 0。逐项核对已发布 PDF 第 3 页表格及第 15 页附录日志。 |
| 制表 | 原 `UtilsCodeRunner` 执行 50 行原代码，使用该提交的上游工具生成两个 LaTeX 表，调用原 LaTeX 编译器生成两个单页 PDF。读取的中间对象均由同一运行当场生成。 |
| 其余阶段 | 目标、相似文献、分析计划、摘要、结果、方法、引言和讨论可回查 B1 日志。完整响应缓存、当时配置与文献回放原件仍待取得，保留已发布 B1 PDF 作为文稿证据。 |

两次独立进程的探索文本、两份 LaTeX 表以及结果回执逐字节一致。脚本核验原日志、原稿、数据及历史版本身份后执行，并在运行三段代码时阻止 Python socket 连接。本轮用量为本机 CPU 回放和 LaTeX 编译，新增模型及平台调用为零。 [B1 原稿](https://github.com/rkishony/data-to-paper-supplementary/blob/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d/Supplementary%20Manuscripts/manuscriptB1.pdf) · [两套数据版本差异](w04-data-to-paper-social-network-20261122.md#已发布手稿源链)

## Linux 复跑

需要 Git、`uv`、上游 LaTeX 依赖，以及三个固定补充原件。输出保留在忽略目录。使用同一份上游 checkout 依次执行两次，历史运行器会写本地临时代码。

```sh
r="$(pwd)/runs/data-to-paper-b1-20261123"
mkdir -p "$r"
git clone https://github.com/Technion-Kishony-lab/data-to-paper.git "$r/upstream"
git -C "$r/upstream" checkout --detach 81df14c4b9600466e645c3b2b336cc54daa3df3a
git -C "$r/upstream" worktree add --detach "$r/historical" b8a4e7075774920341fa501fe56dbb2c0df3b783
base='https://raw.githubusercontent.com/rkishony/data-to-paper-supplementary/dcd6ff7b6217faec6e3ade4c87000eb4a523ca5d'
curl -fSL "$base/Supplementary%20Runs/runB1.html" -o "$r/runB1.html"
curl -fSL "$base/Supplementary%20Manuscripts/manuscriptB1.pdf" -o "$r/manuscriptB1.pdf"
curl -fSL "$base/Supplementary%20Datasets/Supplementary%20Dataset%20B.zip" -o "$r/datasetB.zip"
uv venv --no-project --python 3.11 "$r/.venv"
uv pip install --python "$r/.venv/bin/python" -e "$r/upstream" PyPDF2==3.0.1 gipc==1.5.0 gevent==22.10.2

for out in b1-first b1-replay; do
  OPENBLAS_NUM_THREADS=1 MPLBACKEND=Agg "$r/.venv/bin/python" -B scripts/run_data_to_paper_b1_stages.py \
    --archive "$r" --inputs "$r/upstream/src/data_to_paper/projects/social_network/data" \
    --historical "$r/historical" --output "$r/$out"
done
for file in stage-receipt.json data_exploration.txt table_1.tex table_2.tex; do
  cmp "$r/b1-first/$file" "$r/b1-replay/$file"
done
```

官方测试在 1.1.22 checkout 中运行 `pytest -q tests/integration/full_run/test_full_run.py tests/functional/conversation/test_replay.py`。本机先准备 `cl100k_base` 与 `p50k_base` 两个 tokenizer 固定文件，并在测试入口阻止套接字连接。上游默认文件端点返回 403 后，使用公开同内容镜像，下载内容与 OpenAI 公布的两个 SHA-256 一致。 [校验值](https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py) · [下载镜像](https://github.com/zurawiki/tiktoken-rs/tree/main/tiktoken-rs/assets)
