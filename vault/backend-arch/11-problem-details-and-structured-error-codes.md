---
id: backend-11-problem-details-and-structured-error-codes
title: RFC 9457 Problem Details 与机器可读结构化错误码
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, api, backend]
when_not_to_use: 仅向 stderr 输出单行人类提示的极简本地一次性脚本
tags: [error-codes, rfc9457, problem-details, api-contract, http]
code_anchors: [internal/api/server.go, internal/contracts/contracts.go]
last_verified_commit: 55eabf8
provenance: RFC 9457 HTTP Problem Details + Google AIP-193 + internal/api 错误契约规范
references: [https://www.rfc-editor.org/rfc/rfc9457.html, https://google.aip.dev/193, https://developer.mozilla.org/en-US/docs/Web/HTTP/Status]
verified_runs: 1
updated: 2026-12-13
---

# RFC 9457 Problem Details 与机器可读结构化错误码

## 1. API 错误信封与内外隔离铁律
1. **标准 `application/problem+json` 结构**：所有非 2xx 响应统一携带 `type`、`title`、`status`、`detail`、稳定机器码 `code`（如 `ERR_QUOTA_EXCEEDED`）、`request_id` 与字段级 `errors[]`；严禁 `200 OK` 包裹 `{"ok": false}` 或直接吐裸字符串。
2. **内部细节零泄漏**：SQL 原文、堆栈跟踪、宿主机绝对路径与上游密钥只写入关联 `request_id` 的服务端结构化日志，客户端仅收到脱敏后的可操作提示。
3. **稳定错误码契约**：前端与自动化 Agent 只按 HTTP 状态码 + `code` 做分支处理（`4xx` 不自动重试或提示修正输入，`429/503` 按退避重试），禁止对易变的自然语言 `detail` 做正则匹配。

## 正反对照
```go
// BAD: 200 吞错或直接回显数据库/堆栈内部细节
w.WriteHeader(http.StatusOK)
_, _ = fmt.Fprintf(w, `{"ok":false,"msg":"%v"}`, sqlErr) // 泄漏表结构且破坏 HTTP 语义

// GOOD: RFC 9457 Problem Details + 稳定机器码 + 关联追踪 ID
type ProblemDetail struct {
    Type      string `json:"type"`
    Title     string `json:"title"`
    Status    int    `json:"status"`
    Code      string `json:"code"`
    Detail    string `json:"detail"`
    RequestID string `json:"request_id"`
}
// Content-Type: application/problem+json; status=409; code="ERR_STATE_CONFLICT"
```

## 验收检查
- API 合约测试覆盖所有 4xx/5xx 路径：断言 `Content-Type`、`status` 与 HTTP 状态一致、`code`/`request_id` 非空，且响应体不含堆栈或 SQL 关键字。
