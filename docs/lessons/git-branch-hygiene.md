# Git 主线升级、历史分支降级与清理守则

## 背景与纠偏来源
- 仓库早期积累了约 50 个历史实验分支，在把 Go+Python 新主线提升为 `main` 时，若直接删除旧 `main` 与旧 Sprint 主分支，虽然能靠 Git tag 找回，但协作者在 GitHub 分支列表里无法直观区分“新主线 vs 历史参考代码”。

## 最小有效规范
1. **提升新主线时的主次保留**：
   - 新开发主线提升至 `main` 后，把被取代的原 `main` 和仍有吸收价值的活跃参考分支**降级保留为 `legacy/<name>`**（例如 `legacy/pre-go-main`、`legacy/swe-sprint1-python`），而不是直接删除。
   - 同时在删除任何老分支前，给关键节点补齐 `archive/<name>-<YYYYMMDD>` 只读标签，确保零 commit 丢失。
2. **分支清理前先核对清单**：
   - 先列明「保留（`main`）/ 降级保留（`legacy/*`）/ 删除（已合并或过期分支）」三栏清单并确认，再执行远端批量删分支。
   - 使用本地 `git branch -d` 遇到“分支仅超前一个已合入 `main` 的等价 commit”报错时，先用 `git log` / `git cherry` 确认目标内容已在 `main` 上，再安全删除本地临时分支。
