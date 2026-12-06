# Auto Research 本地 OKS 资料库与依据管理（`kb/oks/` · 冷热三层分离）

本目录专门解决**“既要每次工程/科研行动有依据、毫秒级本地召回，又绝不把 Git 仓和运行性能拖慢拖爆”**的问题。所有知识与参考资料按冷热分为三层：

| 层级 | 位置 | 放什么（体积控制） | 谁来读 / 是否入 Git |
| :--- | :--- | :--- | :--- |
| **热层（Git 极轻依据卡）** | `kb/oks/wiki/` 与 `kb/oks/drafts/` | 提炼后的 **OKS 依据卡片 & 反模式**（每条 `< 2 KB` JSON，含 `repo:`/`paper:`/`run:` 溯源） | `ar oks recall` / `agentloop` 秒级召回；**入 Git**，总体积永远控制在数 MB 内 |
| **温层（本地仓外冷库）** | `$AR_LIBRARY_DIR`（默认 `~/autoresearch-library/`，下设 `references/` 与 `papers/`） | `git clone --depth 1` 拉取的开源参考仓、论文 PDF、公开数据集镜像、Docker 构建缓存 | A/B 线研读源码或离线分析用；**严禁提交进本 Git 仓** |
| **冷层（30 TB 云端 Drive）** | Google Drive `AutoResearch-OKS/`（`01-Core-Docs`、`02-OKS-Cards` `1rnwONDBJxU114VZvhCjFLBlmjRM49kEK`、`04-References-and-Muse` `1wBU_9Pze8LJumwzjyggY-bAhzkzggDH-`） | 云端定时共学简报、论文原件备份、大模型权重与 Checkpoint | 云端会话与 Colab 挂载读写（**`$AR_EVAL_SECRETS_DIR` 隐藏断言永不上传云盘**） |

---

## 行动有依据 + 定期做减法工作流

1. **草稿绝不进入线上召回**：
   - 拆完开源参考仓、读完论文、或定时共学任务产出新洞察后，先以 `auto-research.oks-candidate/v0.4` 格式写入 `kb/oks/drafts/<candidate_id>.json`；
   - `evidence_run_ids` 必须写明出处，例如 `["repo:github/spec-kit@<sha>"]`、`["paper:shinkaevolve-iclr2026"]` 或 `["run:exp-002"]`；
   - `ar oks recall` **只读 `wiki/`**，绝不让未经审校的草稿污染 Agent 决策。
2. **Mode B 人工把关晋升**：
   - 确认通过过拟合自检（`overfit_check_passed: true`）并由人审阅后，运行 `ar oks promote` 移入 `wiki/`，并在后续新模块/配方变更中引用对应 **`OKS-xxx`** 编号：
   ```bash
   ./bin/ar oks snapshot --kb kb/oks
   ./bin/ar oks recall --kb kb/oks --query "worktree cache" --top-k 3
   ./bin/ar oks promote --kb kb/oks --candidate-id <id> --signoff chenfeng
   ```
3. **定期做减法（防知识腐烂与旧卡打架）**：
   - 为卡片标注适用模型档位（例如 `applicability_scope.model_tier`: `"local-32b"` / `"all"`）；
   - 当模型换代、底层工具重构或周会发现旧卡片已变成约束“牢笼”/互相冲突时，将其标记为 `deprecated` 并从 `kb/oks/wiki/` 移出归档，保证活跃召回池始终精干有效。
