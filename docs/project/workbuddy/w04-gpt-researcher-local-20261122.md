# W04 · GPT Researcher 本地资料工作流

## 固定入口

上游 GPT Researcher `0.15.1`，仓库 `master` 的提交 `5cdad9cb434754188b78bd998df18dd8d502cf7e`，MIT。归档 SHA-256 为 `d021916942e6d8c7adae4f547655ef61463deaa7524ce6d292e8fa34195594f0`。该提交采用 `GPTResearcher(report_source="local")`、`conduct_research()` 和 `write_report()`。原候选卡的 `deep_agents/README.md` 在固定提交和归档中均无对应路径。 [上游固定示例](https://github.com/assafelovic/gpt-researcher/blob/5cdad9cb434754188b78bd998df18dd8d502cf7e/docs/docs/gpt-researcher/context/tailored-research.md) · [许可](https://github.com/assafelovic/gpt-researcher/blob/5cdad9cb434754188b78bd998df18dd8d502cf7e/LICENSE)

`local` 模式加载目录后仍在规划阶段触发配置的第一个检索器。小文档快路径还会把加载器的 `url` 原样传入上下文，但默认格式化读取 `source`，使文件名变成 `None`。现有脚本保留上游文档加载、查询规划、上下文收集和报告生成，给规划器注入固定资料的本地 BM25，将已登记文件名映射到引用字段，并以 JSON 约束控制本机模型的输出形状。 [上游规划](https://github.com/assafelovic/gpt-researcher/blob/5cdad9cb434754188b78bd998df18dd8d502cf7e/gpt_researcher/skills/researcher.py#L48) · [上游快路径](https://github.com/assafelovic/gpt-researcher/blob/5cdad9cb434754188b78bd998df18dd8d502cf7e/gpt_researcher/context/compression.py#L153)

## 验证与复跑

使用已固定的 GovInfo 2025 年 Title 23 第一卷。测试问题沿用已知的更新周期题，同一问句下只切换资料是否含 §450.324。两臂都提供相邻的 §450.326。若包含目标原文，应答出达标地区至少每 5 年更新，并链接到 §450.324 第 3 段对应的文件。若抽掉该条，须明确缺件，引用应为空。脚本只读取每条前四个段落，原段落的定位标签随正文进入模型上下文。样例用于工程复核。 [固定原卷](https://www.govinfo.gov/app/details/CFR-2025-title23-vol1) · [已知题](govinfo-field-routing-title23-20261122.md)

本机模型为 Ollama `qwen3:4b`，已登记模型摘要 `359d7dd4bcda…`。配置 `qwen3-embedding:0.6b`，摘要 `ac6da0dfba84…`。嵌入接口预检返回 1,024 维，本次两份短文件沿用上游快路径。隔离 Python 环境使用 3.12.13，安装清单和所有输出在 `runs/gpt-researcher-local-20261122`。运行前缓存上游 `tiktoken` 分词定义，Python 运行时限制联网目标为本机 Ollama 端口。

| 资料条件 | 原模型结果 | 本机适配复核 |
| --- | --- | --- |
| 含目标条文与相邻条文 | 至少每 5 年。引用 `450.324.txt` 的 `p3` | 保留答案，附同次提供的原段落 |
| 只含相邻条文 | 至少每 4 年。引用 `450.326.txt` 的 `p1` | 引用真实存在，但对象是 Transportation Improvement Program。记录 `source_subject_mismatch`，留下待补的原问题 |

两臂原报告、实际规划检索命中、读入文件摘要、上下文和适配后的决定分别存于 `grounded-v3/`、`withheld-v3/`。适配复核从原文选区核文件摘要、段落标签、研究对象与答案原文。它拦住了本例的对象混淆。句内例外、适用条件及同一段落内多个值还需要独立核对。首次试跑记录了分词文件缓存缺失，第二次记录了快路径丢失来源名及模型输出无效查询列表。正式两臂中 Python 审计各拦下了一次非 Ollama 端口解析请求，均为本机代理地址。模型只用本机 Ollama，本轮无云调用。

从缺件回执取出原问题，将 Part 450 显式交给现有按范围读取命令，在完整年度卷中实际读到 §450.324，只开一次原文。第 3 段明确写着 “at least every 5 years in attainment areas”。该后续证据保存在 `scoped-follow-up.json`。

## 同一个工作台项目接续

项目 `project-0cbc7e7e3fb6496db34aecfdce27d391` 通过工作台现有入口登记初始文件清单和证据。首段读取原报告、实际给模型的相邻原文和适配的缺件决定，保留原问题。随后同一取证配方实际返回等待，未创建读取子行动。第二个进程登记补充原文和范围查询回执，由同一配方实际读取 §450.324 第 3 段，该案待补问题清空。工作台的通用研究状态仍保留后续复核任务。

最终项目有 1 次文件清单核对、2 次已登记来源读取。原计划、两次来源登记、两次读取、等待和报告导出共 7 个请求全部按原 ID 重放，项目状态保持一致。报告形式为 Markdown、PDF 和原始 JSON，位于 `runs/gpt-researcher-local-20261122/workbench/reports/b14dfb36800aec7a90c78df1a57fa73d1d4adee28b1865390c4c71deab8dc2e9/`。通用报告的节选长度有限，准确的五年句和相邻条文的四年句可在 `report.json` 的来源观察展开核对。该工作台接续复用已发生的模型报告，未重新调用模型。

~~~powershell
$r = 'runs/gpt-researcher-local-20261122'
$xml = 'runs/govinfo-field-routing-title23-20261122/CFR-2025-title23-vol1.xml'
.venv/Scripts/python.exe -B scripts/register_gpt_researcher_workbench.py --run $r --xml $xml --root "$r/workbench" --phase wait
.venv/Scripts/python.exe -B scripts/register_gpt_researcher_workbench.py --run $r --xml $xml --root "$r/workbench" --phase resume
~~~

接续过程使用 [原生取证配方](../../../examples/research-recipes/cited-document-source-review.json)。以下命令重跑上游本机规划和报告。

~~~powershell
$r = 'runs/gpt-researcher-local-20261122'
$source = "$r/gpt-researcher-5cdad9cb434754188b78bd998df18dd8d502cf7e"
uv venv "$r/.venv" --python 3.12 --no-project
$py = (Resolve-Path "$r/.venv/Scripts/python.exe").Path
uv pip install --python $py $source
$env:TIKTOKEN_CACHE_DIR = Join-Path (Resolve-Path $r).Path 'tokenizer-cache'
$env:PYTHONUTF8 = '1'
& $py -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')"
$xml = (Resolve-Path 'runs/govinfo-field-routing-title23-20261122/CFR-2025-title23-vol1.xml').Path
$runner = (Resolve-Path 'scripts/run_gpt_researcher_local.py').Path
Push-Location $r
try {
    & $py $runner 'grounded-replay' --xml $xml
    & $py $runner 'withheld-replay' --xml $xml --withheld
} finally {
    Pop-Location
}
~~~

省略 `--xml` 并传入已有结果目录可以复核原报告，不重复调用模型。

## Linux 云电脑复核

通过 GovInfo 的 package XML 地址重新取得 SHA-256 为 `19dc90f8…be5f` 的原件。GitHub 的固定 ZIP SHA-256 为 `d0219169…94f0`，固定 Git checkout 也解析到 `5cdad9cb434754188b78bd998df18dd8d502cf7e`。Linux 本机 Ollama 以 `0.40.17` 运行，`qwen3:4b` 和 `qwen3-embedding:0.6b` 的完整清单摘要分别为 `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` 和 `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。嵌入预检返回 1,024 维。 [固定 ZIP](https://codeload.github.com/assafelovic/gpt-researcher/zip/5cdad9cb434754188b78bd998df18dd8d502cf7e) · [GovInfo package XML](https://www.govinfo.gov/content/pkg/CFR-2025-title23-vol1/xml/CFR-2025-title23-vol1.xml) · [Ollama 固定版本](https://github.com/ollama/ollama/releases/tag/v0.40.17)

若 tiktoken 原资源主机不可达，可从两个固定的公开 tokenizer JSON 恢复原合并秩文件。准备脚本要求完整秩序列，并核对 tiktoken 的预期 SHA-256 后写入本地缓存。模型端仍使用原 Qwen3 词表。 [cl100k 词表](https://huggingface.co/Xenova/gpt-4/blob/1d9f1f1b1fae88c0e4df1dab0a397f8de6229075/tokenizer.json) · [o200k 词表](https://huggingface.co/Xenova/gpt-4o/blob/7956d98f2a83b2751a98ea7136fdf7fe6cf54e69/tokenizer.json)

```bash
pinned=5cdad9cb434754188b78bd998df18dd8d502cf7e
r="$(pwd)/runs/gpt-researcher-cloud-20261123"
mkdir -p "$r"
curl -fSL "https://codeload.github.com/assafelovic/gpt-researcher/zip/$pinned" -o "$r/upstream.zip"
curl -fSL 'https://www.govinfo.gov/content/pkg/CFR-2025-title23-vol1/xml/CFR-2025-title23-vol1.xml' -o "$r/title23.xml"
sha256sum "$r/upstream.zip" "$r/title23.xml"
unzip -q "$r/upstream.zip" -d "$r"
uv venv --no-project --python 3.12 "$r/.venv"
uv pip install --python "$r/.venv/bin/python" "$r/gpt-researcher-$pinned"
curl -fSL 'https://huggingface.co/Xenova/gpt-4/resolve/1d9f1f1b1fae88c0e4df1dab0a397f8de6229075/tokenizer.json' -o "$r/cl100k.json"
curl -fSL 'https://huggingface.co/Xenova/gpt-4o/resolve/7956d98f2a83b2751a98ea7136fdf7fe6cf54e69/tokenizer.json' -o "$r/o200k.json"
"$r/.venv/bin/python" -B scripts/cache_gpt_researcher_tokenizers.py \
  --cl100k "$r/cl100k.json" --o200k "$r/o200k.json" --output "$r/tokenizer-cache"
```

在 `127.0.0.1:11434` 启动本机 Ollama 并拉取上述模型后核对 `/api/tags`。以新目录分别运行有原件和缺原件两臂。云电脑首次按默认 90 秒实跑，有原件臂在规划的本机模型流中超时，缺原件臂已完成规划并保存原上下文，报告阶段超时。放宽 CPU 等待时间时保留原问句、资料、模型和生成设置。

```bash
TIKTOKEN_CACHE_DIR="$r/tokenizer-cache" "$r/.venv/bin/python" -B scripts/run_gpt_researcher_local.py \
  "$r/grounded-v3" --xml "$r/title23.xml" --phase-timeout 420
TIKTOKEN_CACHE_DIR="$r/tokenizer-cache" "$r/.venv/bin/python" -B scripts/run_gpt_researcher_local.py \
  "$r/withheld-v3" --xml "$r/title23.xml" --withheld --phase-timeout 420
"$r/.venv/bin/python" -B scripts/run_gpt_researcher_local.py "$r/grounded-v3"
"$r/.venv/bin/python" -B scripts/run_gpt_researcher_local.py "$r/withheld-v3"
```

末两条命令核对已保存报告和引用，运行该部分时可以关闭 Ollama。新目录和原 Windows 项目的账本分别保存。

### 同段适用条件的实际错例

延长 CPU 等待后，有原件臂完成了上游规划与报告。Linux 原报告引了正确的 §450.324 第 3 段，却回答至少每四年。原有引用检查接受了这个回答，因为同段确实出现四年。原段把四年对应到不达标与维持区，把五年对应到达标区。原始 `report.json` 和旧 `checked-report.json` 都留在该次运行。

独立适用条件检查按原卷摘要、条文和段落复核，拒绝该次回答并记录 `interval_scope_mismatch`。它以本题明确的达标区为条件，原报告和旧检查均可直接回查。检查范围限此固定条文和题型。另在禁止所有网络连接的进程调用官方 `DocumentLoader` 和 `ContextCompressor`，发现原默认格式下两臂分别有 2 和 1 个 `Source: None`，用既有 URL 到来源名映射全部恢复。本机 GovInfo 范围读取也从 Part 450 打开一次原文，在第 3 段核到至少每五年。 [原段来源](https://www.govinfo.gov/content/pkg/CFR-2025-title23-vol1/xml/CFR-2025-title23-vol1.xml)

```bash
"$r/.venv/bin/python" -B scripts/audit_gpt_researcher_applicability.py \
  --run "$r/grounded-v3" --xml "$r/title23.xml" --output "$r/grounded-applicability.json"
```

### 缺原件、回放及同项目接续

两条 Linux 模型报告均已实际生成。缺原件臂只加载 §450.326，原报告再次以该条第 1 段回答至少每四年，原有检查返回 `source_subject_mismatch`。有源臂的原报告同样给出四年，适用条件检查拦下该答。成功复跑完成 4 次 Ollama 本机聊天，另有 1 次独立嵌入预检。初次默认超时的规划和报告尝试一并保留。两份保存报告随后在禁止网络的不同进程各回放一次，原报告、运行回执与引用检查文件字节不变。

工作台从本次缺件回执实际取得原问题，进入 `waiting`。在原卷按 Part 450 范围读取一次得到 §450.324 第 3 段，再沿同一取证配方恢复项目 `project-91dd9ff0b8d9400d9ab812c200c84659`。该项目有 1 次文件清单核对和 2 次来源读取，七个原请求异进程回放一致。最终个案待补列表为空，保留项目通用复核状态和四件报告。两次模型运行及新适用条件审计各自有独立回执。

```bash
workbench_py=.venv/bin/python
question=$("$workbench_py" -c 'import json,sys;print(json.load(open(sys.argv[1]))["requested_evidence"])' "$r/withheld-v3/checked-report.json")
PYTHONPATH=src "$workbench_py" -B scripts/register_gpt_researcher_workbench.py \
  --run "$r" --xml "$r/title23.xml" --root "$r/workbench" --phase wait
"$workbench_py" -B scripts/read_govinfo_scoped.py --xml "$r/title23.xml" \
  --part 'Part 450' --query "$question" > "$r/scoped-follow-up.json"
PYTHONPATH=src "$workbench_py" -B scripts/register_gpt_researcher_workbench.py \
  --run "$r" --xml "$r/title23.xml" --root "$r/workbench" --phase resume
```

工作台命令采用已安装项目源码、`sources` 与 `reports` 可选依赖的 Python。以同一命令在新进程复查 `resume` 时复用原目录和原请求 ID。
