# W04 · Agent Laboratory 的 MATH-500 输入与评分预检

在当前云电脑读取 Agent Laboratory 固定提交 `d9017d90e329112d2a80b7712f37ee9094d2cd27` 和 MATH-500 的固定测试档。校验 YAML、解析器与评分器所在源码的 Git blob，及测试档的 SHA-256。500 道题 ID 各不相同，500 个参考解均能取出末尾盒装答案。 [原 YAML](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/experiment_configs/MATH_agentlab.yaml) · [MATH-500 固定测试档](https://huggingface.co/datasets/HuggingFaceH4/MATH-500/blob/6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be/test.jsonl)

| 评分器探针 | 匹配数 |
| --- | ---: |
| 从每题参考解提取并按原方法规范化的盒装答案 | 500 / 500 |
| 固定错误字符串 `__AUTO_RESEARCH_INVALID_ANSWER__` | 0 / 500 |
| 直接使用结构化 `answer` 字段 | 499 / 500 |
| 先用原 `clean_answer` 规范化结构化 `answer` 字段 | 500 / 500 |

唯一字段差异出现在 `test/algebra/101.json`。结构化答案是 `x \in [-2,7]`。原解的盒装内容经原清理函数移除变量和集合符号后保留区间 `[-2,7]`。直接以结构化答案作评分输入时，二者未判等。给两边使用相同的答案清理后判等。此处 500 个正例使用参考解自身，负例用于核对固定错误字符串的拒绝。结果只衡量解析和评分接口的行为，模型准确率留待实际预测。 [原解析和规范化函数](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/utils.py#L252)

原 YAML 写 `copilot-mode: True`，解析器读取 `copilot_mode`，实得关闭。原配置的 `load-existing` 也与解析器支持的 `load-previous` 拼法不同。固定工作树包含 35 个跟踪文件，未找到原模型逐次回复、阶段 checkpoint 或可离线重放的完整运行记录。原计划及文献阶段使用 `o3-mini`，实验说明要求用 `gpt-4o-mini` 实际处理 500 道题。原运行工具还会执行生成的 Python。本次仅加载已验哈希的解析和评分函数定义，未调用上游实验执行器、模型服务或付费资源。完整 YAML 研究运行维持部分验收。 [配置解析](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/ai_lab_repo.py#L667) · [原实验执行器](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/tools.py#L292) · [前轮实际规划与出处接续](w04-agent-laboratory-reference-plan-20261122.md)

两个独立 Python 3.12.14 进程使用 PyYAML 6.0.3 得到逐字节一致的回执，SHA-256 为 `2e8471123249c77e752fa1128e5c194cf3ff73d12f07c83574cca5083a0aae18`。本机原件位于 `/workspace/scratch/agent-lab-review-20261123`。

```bash
trial=$(mktemp -d /workspace/scratch/agent-lab-math500.XXXXXX)
git clone https://github.com/SamuelSchmidgall/AgentLaboratory.git "$trial/upstream"
git -C "$trial/upstream" checkout --detach d9017d90e329112d2a80b7712f37ee9094d2cd27
curl -fsSL 'https://huggingface.co/datasets/HuggingFaceH4/MATH-500/resolve/6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be/test.jsonl' -o "$trial/test.jsonl"
uv venv --python 3.12 "$trial/.venv"
uv pip install --python "$trial/.venv/bin/python" 'PyYAML==6.0.3'
"$trial/.venv/bin/python" -B scripts/check_agent_laboratory_math500.py \
  --upstream "$trial/upstream" --dataset "$trial/test.jsonl" --output "$trial/evaluator.json"
"$trial/.venv/bin/python" -B scripts/check_agent_laboratory_math500.py \
  --upstream "$trial/upstream" --dataset "$trial/test.jsonl" --output "$trial/evaluator-replay.json"
cmp "$trial/evaluator.json" "$trial/evaluator-replay.json"
```
