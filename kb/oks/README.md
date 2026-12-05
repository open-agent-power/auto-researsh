# Auto Research 轻量本地资料库（`kb/oks/` · 冷热三层分离）

本目录专门解决**“既要本地毫秒级知识检索，又绝不把 Git 仓和运行内存拖慢拖爆”**的问题。所有资料按冷热分为三层：

| 层级 | 位置 | 放什么（体积） | 谁来读 / 是否入 Git |
| :--- | :--- | :--- | :--- |
| **热层（Git 极轻卡片）** | `kb/oks/wiki/` 与 `kb/oks/drafts/` | 提炼后的 **OKS 经验卡片 & 反模式**（单条 `< 2 KB` JSON） | `ar oks recall` / Go `agentloop` 按 `top_k` 秒级召回；**入 Git**，总体积永远控制在几 MB 内 |
| **温层（本地仓外冷库）** | 环境变量 `$AR_LIBRARY_DIR`（如 `~/autoresearch-library/`） | 大体积参考仓（`--depth 1`）、论文 PDF、公开数据集镜像、预建依赖缓存 | 人类或离线爬虫按需读取；**严禁提交进本 Git 仓** |
| **冷层（云端云盘/网盘）** | Google Drive `AutoResearch-OKS/` | 跨设备备份、周报、大数据集与 Colab 持久化模型权重（`Qwen` 权重 / LoRA） | Colab 与本机联网同步（注：**`$AR_EVAL_SECRETS_DIR` 隐藏断言永不上传共享云盘**） |

---

## 晋升与防过拟合规则

1. **草稿绝不进入召回**：新总结的经验统一写入 `kb/oks/drafts/<candidate_id>.json`；`ar oks recall` **只读 `wiki/`**，绝不污染线上决策。
2. **Mode B 晋升卡口**：只有通过过拟合自检（`overfit_check_passed: true`）且有人类签字（`--signoff`）的卡片，才能通过 `ar oks promote` 移入 `wiki/`：
   ```bash
   ./bin/ar oks snapshot --kb kb/oks
   ./bin/ar oks recall --kb kb/oks --query "worktree cache" --top-k 3
   ./bin/ar oks promote --kb kb/oks --candidate-id <id> --signoff chenfeng
   ```
