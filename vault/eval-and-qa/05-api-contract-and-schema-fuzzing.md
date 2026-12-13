---
id: eval-05-api-contract-and-schema-fuzzing
title: API 契约 Schema 校验、向后兼容断言与边界模糊测试
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [go, python, typescript, api, json-schema, testing]
when_not_to_use: 纯内部不跨进程、不落盘的私有辅助函数
tags: [api-contract, json-schema, fuzzing, boundary-testing, backward-compatibility, testing]
code_anchors: [contracts/task-trial.schema.json, contracts/batch-verdict.schema.json, internal/api/server_test.go]
last_verified_commit: 55eabf8
provenance: JSON Schema Draft 2020-12 + Go Native Fuzzing + contracts/ 与 internal/api/server_test.go 契约验证
references: [https://json-schema.org/draft/2020-12/json-schema-core, https://go.dev/security/fuzz/, https://swagger.io/specification/]
verified_runs: 1
updated: 2026-12-13
---

# API 契约 Schema 校验、向后兼容断言与边界模糊测试

只写“正常参数返回 HTTP 200”的接口测试，挡不住字段改名破坏旧前端、畸形 JSON 触发 500 泄漏堆栈，或非法枚举静默污染下游落盘工件。

## 核心规则
1. **Schema 驱动契约断言**：HTTP 响应、CLI JSON 与持久化工件（如 `contracts/task-trial.schema.json`）在测试中必须校验 `schema_version`、必填键、类型与枚举白名单，禁止只断言 `status == 200`。
2. **向后兼容 Golden 防破坏（Additive-Only）**：保留上一发布版的合法请求/响应 golden fixture 纳入回归套件；禁止删除必填字段、修改已有字段类型或收窄枚举值，新字段必须可选并带安全默认值。
3. **写接口确定性异常矩阵 + 原生 Fuzzing**：
   - 统一覆盖：空 body、截断/畸形 JSON、超限 payload、未知字段（`DisallowUnknownFields`）、空/超长/路径穿越（`../`）ID、非法状态迁移；上述输入必须稳定返回结构化 `400/409/413/422` 错误码，**绝不允许 `500` 或暴露内部路径**；
   - 解析器与编解码器附带 Go `FuzzXxx(f *testing.F)`，断言任意字节输入零 panic 且满足序列化往返不变式。

## 正反对照
```go
// BAD: 仅测正常路径，未验 Schema 与畸形输入防护
if rec.Code != http.StatusOK { t.Fatalf("want 200, got %d", rec.Code) }

// GOOD: 异常边界表驱动（零 500 泄漏）+ 原生 Fuzz 防 panic
for _, bad := range []string{"", "{", `{"unknown_field":1}`, `{"run_id":"../../etc/passwd"}`} {
    rec := postJSON(t, srv, "/api/v1/oks/approve", bad)
    if rec.Code < 400 || rec.Code >= 500 { t.Fatalf("input %q leaked status %d", bad, rec.Code) }
}
func FuzzDecodeTrial(f *testing.F) {
    f.Add([]byte(`{"schema_version":"auto-research.task-trial/v0.4","trial_id":"t1"}`))
    f.Fuzz(func(t *testing.T, raw []byte) { _ = decodeStrictTrial(raw) }) // 任何字节零 panic
}
```

## 验收检查
- `go test -count=1 ./internal/api/...` 全绿且覆盖全部 4xx 边界与上一版 golden 兼容用例；`go test -fuzz=Fuzz -fuzztime=10s` 零崩溃，所有样例工件通过 `contracts/*.schema.json` 校验。
