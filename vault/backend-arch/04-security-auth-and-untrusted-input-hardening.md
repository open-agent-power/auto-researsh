---
id: backend-04-security-auth-and-untrusted-input-hardening
title: 不可信输入隔离、路径穿越防护与敏感区域硬锁
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, security]
when_not_to_use: 纯内存数学算法函数（无外部用户输入、文件路径或子进程执行）
tags: [security, input-validation, path-traversal, prompt-injection, l3-guard]
code_anchors: [internal/sandbox/docker.go, internal/api/server.go, internal/oks/oks.go]
last_verified_commit: e332ce1
provenance: OWASP 工程基线 + internal/sandbox 路径校验 + GitHub Safe Outputs 隔离模式
references: [https://owasp.org/www-community/attacks/Path_Traversal, https://owasp.org/www-community/attacks/Command_Injection, https://github.github.io/gh-aw/]
verified_runs: 1
updated: 2026-12-13
---

# 不可信输入隔离、路径穿越防护与敏感区域硬锁

自动化运维与 Agent 执行系统天然暴露在**不可信外部输入**（GitHub Issue、外部网页、报错日志、用户上传路径）之下，安全防线必须写在后端代码里，绝不能指望提示词拦截。

## 1. 四道不可破安全硬锁
1. **所有标识符与路径必过边界校验**：
   - `id` 参数严禁包含 `/`, `\`, `..` 或空串（参考 `isSafeID` 与 `validateCandidateID`）；
   - 任何文件读写先 `filepath.Abs` + `filepath.EvalSymlinks` 再校验严格落在允许的 `root` 目录内，根绝符号链接与 `../` 路径穿越。
2. **绝不拼接 Shell 字符串**：所有子进程调用一律传显式 `argv []string` 数组（如 `exec.CommandContext(ctx, bin, args...)`），杜绝命令注入。
3. **外部内容与执行权限物理隔离**：
   - 外部 Issue、日志与实时检索到的文档一律标记为 `untrusted_input`；仅仓库白名单维护者触发或显式签字才允许进入写代码沙盒；
   - `.github/workflows/`、`contracts/`、`eval_packs/` 与鉴权/计费逻辑硬编码为 **L3 敏感禁区**，L1 低风险快车道物理禁止触碰。
4. **密钥永不落盘入仓、永不回显日志**：所有 API Key 与 Token 只读环境变量，禁止写入 `runs/` 轨迹、报错返回体或 Git 仓库。

## 验收检查
- 单元测试显式验证 `../etc/passwd`、带分号命令参数、越权修改 `.github/workflows/` 全部被硬拒并返回明确错误。
