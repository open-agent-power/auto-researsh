# 04 · 事务发件箱通知、Webhook 验签与不可篡改审计模块

## 架构目标
解决后台长耗时任务（如自动代码修复、审批拍板、配额告警）中的两大工程故障：
1. **业务状态已提交但通知丢失 / 重复轰炸**：业务事务必须与 `webhook_outbox` / `notif_deliveries` 同库事务落盘，依靠 `(tenant_id, idempotency_key)` 唯一约束防止重试重发。
2. **Webhook 伪造与 SSRF 风险**：出站地址强制 `https://` 与内网 IP 段（`127.0.0.0/8`、`169.254.0.0/16`、`10.0.0.0/8`）阻断，每条请求附带 `X-Signature-256` 与 `X-Timestamp` 防重放（容忍窗口 `<= 300s`）。

## 状态流转与退避策略
- **发件箱队列 (`webhook_outbox`)**：`pending -> delivering -> delivered`；超过 `max_attempts` 后转入 `dead_letter` 并保留最终 HTTP 状态码与报错，支持人工一键重放。
- **审计链 (`sys_audit_trail`)**：严格只追加（Append-Only），每条记录携带上一条 `prev_hash` 与当前 `entry_hash`，供验收回溯与合规审查。
