# 真实工程经验与避坑索引（`docs/lessons/`）

> **渐进式披露原则**：不在 `AGENTS.md` 堆砌长篇细节。遇到以下特定场景时，按需点开对应卡片阅读即可；每张卡只记录**真实复现过的故障根因 + 最小可验证解法**。

| 场景 / 症状 | 查阅文档 | 核心结论（1 句话） |
| :--- | :--- | :--- |
| Go `-race` 全测超 10 分钟 / `ar judge` 批量判卷过慢 | [go-race-and-batch-judge.md](go-race-and-batch-judge.md) | 批量 Go `-race` 判卷传 `--go-cache` 复用编译缓存；同机多代理禁止并行跑全量 `go test -race` |
| 主线分支提升、老分支降级与仓库瘦身 | [git-branch-hygiene.md](git-branch-hygiene.md) | 升级主线时将原 `main`/参考分支降级为 `legacy/*`（配 `archive/*` tag），确认清单后再删无用分支 |
| Colab/vLLM 隧道探活、Qwen 工具解析、Drive 同步、Node 24 与 Rootless Docker | [runtime-and-llm-endpoints.md](runtime-and-llm-endpoints.md) | 跑前 `Bearer` 探 `/v1/models`；Drive 走云端会话；Node 24 不传目录给 `node --test`；Rootless Docker 构建显式传 `--network=host` 代理并注意 `65532` subuid 缓存权限 |

## 录入纪律

1. **只录实证过的真坑**：必须写清「现象 → 根因 → 验证有效的最小修法」，不写空泛建议。
2. **与 OKS 的边界**：本目录沉淀**人工/工程研发排障与仓库协作守则**；Agent 执行轨迹的策略优化与反模式请继续入 `kb/oks/`。
3. **严禁密钥入库**：禁止出现任何真实 API Key、OAuth Secret、私有隧道完整域名或 `$AR_EVAL_SECRETS_DIR` 隐藏断言原文。
