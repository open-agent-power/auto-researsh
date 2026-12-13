---
id: backend-06-auth-jwt-rbac-and-session-hardening
title: 认证鉴权、JWT 强算法校验、RBAC 与会话加固
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, security]
when_not_to_use: 仅监听 127.0.0.1 且明确限定单人本地只读预览的开发辅助 CLI
tags: [auth, jwt, rbac, session, cookie, security, owasp]
code_anchors: [internal/api/server.go, internal/proxy/egress.go]
last_verified_commit: 55eabf8
provenance: RFC 8725 JWT BCP + OWASP AuthZ/Session 基线 + internal/api 控制面鉴权实践
references: [https://datatracker.ietf.org/doc/html/rfc8725, https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html, https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html]
verified_runs: 1
updated: 2026-12-13
---

# 认证鉴权、JWT 强算法校验、RBAC 与会话加固

## 1. 四条鉴权与会话铁律
1. **JWT 强算法白名单与全声明校验**：验签必须硬编码允许算法（如仅 `EdDSA` / `RS256`），物理拒绝 `alg: none` 与非对称转对称混淆；强制校验 `iss`、`aud`、`exp`、`nbf`，Access Token 短寿命（≤15m），Refresh Token 服务端落库轮换并支持即时吊销。
2. **默认拒绝（Default-Deny）与对象级授权（BOLA/IDOR 防护）**：除显式白名单公开路由外全部要求认证；所有单资源读写在校验角色（RBAC）后还必须校验 `resource.OwnerID == caller.Subject`（或租户归属），杜绝“登录即可横查他人数据”。
3. **浏览器会话与密钥比对加固**：会话 Cookie 必设 `HttpOnly; Secure; SameSite=Lax`，密码仅用 `Argon2id` / `bcrypt` 哈希，API Key 或签名比对统一用 `subtle.ConstantTimeCompare` 防止时序侧信道攻击。
4. **敏感凭据零透传**：认证头、Session ID 与下游代理密钥严禁写入日志、URL Query 或响应回显。

## 正反对照
```go
// BAD: 不校验算法且只验登录态，存在 alg:none 绕过与越权读取（IDOR）
tok, _, _ := jwt.NewParser().ParseUnverified(raw, claims)
if rawKey == expectedKey { return store.GetRun(r.URL.Query().Get("id")) }

// GOOD: 锁定算法白名单 + 恒定时间比对 + 对象租户归属校验
tok, err := jwt.ParseWithClaims(raw, claims, keyFunc,
    jwt.WithValidMethods([]string{"EdDSA"}), jwt.WithAudience("ar-api"))
if err != nil || subtle.ConstantTimeCompare(gotSig, wantSig) != 1 {
    return ErrUnauthorized
}
if run.TenantID != claims.TenantID && !claims.HasRole("admin") {
    return ErrForbidden
}
```

## 验收检查
- 单元测试覆盖：`alg: none` / 篡改签名返回 `401`、过期 Token 返回 `401`、跨租户读取他人 `run_id` 返回 `403`、登录响应 `Set-Cookie` 包含 `HttpOnly` 与 `SameSite`。
