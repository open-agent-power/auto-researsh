---
id: backend-05-schema-migrations-and-query-safety
title: 数据库 Schema 安全迁移、参数化查询与索引防退化
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, sqlite, postgres, sql, backend]
when_not_to_use: 无数据库或纯内存无状态服务
tags: [database, migrations, sql-safety, sqlite, schema, performance]
code_anchors: [internal/store/sqlite.go, internal/store/sqlite_test.go]
last_verified_commit: e332ce1
provenance: 数据库工程安全迁移规范 + internal/store/sqlite.go 实践
references: [https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html, https://www.sqlite.org/lang_altertable.html, https://martinfowler.com/bliki/ParallelChange.html]
verified_runs: 1
updated: 2026-12-13
---

# 数据库 Schema 安全迁移、参数化查询与索引防退化

## 1. 零数据丢失迁移铁律
1. **幂等可重入初始化**：建表与建索引一律带 `IF NOT EXISTS`，并维护显式 `schema_version` 版本号表；迁移步骤按版本单向递增，禁止直接 `DROP TABLE` 删线上历史数据；
2. **先加后切（Expand-and-Contract）**：改字段结构时先追加新列（带默认值），双写或兼容读取稳定后再在下个大版本清理旧列，确保回滚代码时数据库依然可读；
3. **100% 参数化查询**：所有 SQL 条件值必须走 `?` / `$1` 占位符绑定，严禁字符串拼接构造 SQL；
4. **避免循环内查库（N+1）**：列表聚合优先单条 `JOIN` 或批量 `IN` 查询后在内存按 ID 组装（参考 `store.py` 批量加载 `compile_runs` / `experiment_metrics`）。

## 验收检查
- 在空库和旧版本存量库上重复执行初始化与读写迁移单测全部通过，无数据丢失或语法错误。
