# EXP-003：开源真复用落地（SSE 流式工具合并 + ACI 32B 多级容错回显 + GEPA/AWM/ExpeL 反思）（2026-12-05）
- **模式**：日常快跑（Mode 1 · 真实 LLM `--stream` SSE 烟测 `go_bounded_queue_race_edge` + 7 条真实轨迹反思）
- **基线与对照**：`main` (`348394c`) + `gemini-3.5-flash-lite` SSE + `R-SWE-02-DEFECT-REPAIR` (`40a5f8d0`)；仓外参考库 `~/autoresearch-library/references/`
- **复用与痛点闭环 ①（`eino` `4a4b718` + `adk-go` `ba8e3db`，Apache-2.0）**：`internal/agentloop` 落地 SSE `delta.tool_calls` 按 index 拼接与 `thought_signature` 透传、502/503/504 抖动退避重试、悬空 `tool_call_id` 自动补齐及 `<think>` 剥离，解决 Colab 隧道长推理闲置断连与历史 400 崩溃
- **复用与痛点闭环 ②（`opencode` `7afed493` + `OpenHands/software-agent-sdk`，MIT）**：`internal/aci` 落地行号前缀自动剥离、尾空白/相对缩进偏移容错匹配、偏移投票近邻提示、编辑后代码窗口回显与内联诊断源码行，省去编辑后二次 `read_file`
- **复用与痛点闭环 ③（`dspy` GEPA `e014d67` + `AWM` `8c0ff8c` + `ExpeL` `e41ec9a`，MIT/Apache-2.0）**：`reflect_gepa_sim.py` 落地 4D 帕累托前沿、合法动作抽象与同题成败对比去重，实跑 7 条轨迹产出 5 张合规草稿入 `kb/oks/drafts/`（反思成本 `$0.00017`）
- **实测结果**：`ar-solve --stream` 实跑 Go 并发题从 10 步降至 **7 步**一次过盲审（`status=passed`，`8.43s`，`$0.001623`，5 条 SHA-256 全绿）
- **结论与动作**：**保留**三项代码改进与 5 张 `kb/oks/drafts/*.json` 草稿（待 Mode B 人工签字晋升）；严守红线未触碰 `crush`（FSL）与 Unsloth AGPL 组件
