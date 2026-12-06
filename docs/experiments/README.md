# 当前有效试验台账（`docs/experiments/`）

> **纪律**：只放**当前仍作为基线或正在进行的试验**，每条不超过 10 行；一旦被新基线替代、合入主配方或证明无效，**当天移入 `../archive/experiments/`**，保持本目录绝对清爽。
>
> 严禁将任何真实 API Key、私有隧道 URL 或仓外隐藏断言内容写入本目录。

## 试验卡片标准模板（复制新建 `<YYYYMMDD>-<slug>.md`）

```markdown
# <实验编号与一句话标题>（YYYY-MM-DD）
- **模式**：日常快跑（1–3 题） / 正式定版（15+ 题）
- **基线与对照**：Commit `<sha>` + Model `<name>` + Recipe `<id + sha256[:8]>`
- **实测结果**：通过 `X/Y` | 回归 `Z/Z` | 单题平均耗时 `XXs` | 成本 `$X.XX`
- **真实使用感与卡点**（最重要）：模型具体卡在工具/编译/理解哪一步？
- **结论与动作**：保留 / 丢弃 / 待扩量（下一步最小改动是什么）
```

## 当前活跃试验

- **[EXP-002 · 真实 LLM 三语言黄金烟测端到端实跑与工具手感纠偏](20261205-live-3lang-golden-canary.md)**（2026-12-05 · `gemini-3.5-flash-lite` 实跑 Python/Go/JS 3/3 盲审 `passed`，累计 `$0.0136`）
- **[EXP-003 · 开源真复用落地：SSE 流式容错 + ACI 32B 多级回显 + GEPA/AWM/ExpeL 反思](20261205-oss-reuse-sse-aci-gepa.md)**（2026-12-05 · `--stream` 实跑 Go 并发题 10 步→7 步 `passed` `$0.0016`，5 张合规草稿落入 `kb/oks/drafts/`）
- **[EXP-004 · `ar-solve batch` 断连续跑与 `v1.0 vs v1.1-gepa` 实跑配对对照](20261205-resumable-batch-gepa-v1.1-ab.md)**（2026-12-05 · 两阶段零重扣续跑 4/4 `passed`，`v1.1-gepa` 单题均费实降 `-34.9%`）
- **[EXP-006 · Gate R1 全链路收口（UserSimulator + Rootless Docker 盲审）与 R2 `evolve_recipe.py` 首轮闭环](20261206-r1-gate-usersim-docker-closure.md)**（2026-12-06 · Python/Node22 强化 Docker 盲审 `0/2 → 2/2 passed`，`UserSimulator` 人工校准 `1.0`，`fallback_triggered` 自动剥离，`evolve_recipe.py` 自主演化出 `auto` 澄清配方并回灌 Docker 盲审 `2/2 passed`）

> 已完成历史使命并被新闭环替代的早期试验（`EXP-001`、`EXP-005`）已归档至 [`../archive/experiments/`](../archive/experiments/)。
