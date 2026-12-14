---
id: backend-15-content-addressed-storage-and-orphan-gc
title: SHA-256 内容寻址存储、Magic-Byte 校验与孤儿文件 GC 账本
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, typescript, sqlite, security]
when_not_to_use: 仅处理纯结构化短 JSON 记录且无任何二进制或附件上传的服务
tags: [storage, sha256, magic-bytes, gc, media, security]
code_anchors: [assets/business-modules/06-file-media-storage-and-upload/schema.sql, assets/business-modules/06-file-media-storage-and-upload/scaffolds/media_upload.go, vault/backend-arch/09-file-upload-streaming-and-content-safety.md]
last_verified_commit: 45a479a
provenance: tusd / PocketBase 内容寻址对象存储与安全上传实证
references: [https://github.com/tus/tusd, https://owasp.org/www-community/vulnerabilities/Unrestricted_File_Upload]
verified_runs: 1
updated: 2026-12-14
---

# SHA-256 内容寻址存储、Magic-Byte 校验与孤儿文件 GC 账本

用户上传的图片、截图与构件不得按原始文件名直接落盘，必须以流式 SHA-256 摘要作为内容寻址主键并配合引用计数安全回收。

## 核心规则
1. **流式限流 + Magic-Byte 嗅探**：通过 `io.LimitReader` / `http.MaxBytesReader` 限制体积，读取前 512 字节执行 `http.DetectContentType` 白名单校验，绝不轻信客户端声明的 `Content-Type`。
2. **内容寻址去重**：物理存储键仅由 `blob_sha256` 派生，严禁将客户端 `filename` 拼入 `filepath.Join`。
3. **两阶段孤儿 GC**：对象删除仅在 `BEGIN IMMEDIATE` 中递减 `ref_count`；仅当 `ref_count == 0` 且经过宽限期后，方可经 `media_gc_ledger` 记录标记并物理清理。
