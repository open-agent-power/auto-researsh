---
id: backend-09-file-upload-streaming-and-content-safety
title: 流式文件上传、大小硬顶、魔数嗅探与内容安全
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, security]
when_not_to_use: 纯结构化小体积 JSON/Protobuf RPC 且不接收任意文件或压缩包的服务
tags: [upload, streaming, security, mime, zip-slip, max-bytes]
code_anchors: [internal/api/server.go, internal/sandbox/docker.go]
last_verified_commit: 55eabf8
provenance: OWASP File Upload 安全规范 + Go http.MaxBytesReader 流式防护实践
references: [https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html, https://pkg.go.dev/net/http#MaxBytesReader, https://pkg.go.dev/net/http#DetectContentType]
verified_runs: 1
updated: 2026-12-13
---

# 流式文件上传、大小硬顶、魔数嗅探与内容安全

## 1. 四道文件摄取硬防线
1. **流式限额先行，禁止全量读内存**：入口第一时间用 `http.MaxBytesReader(w, r.Body, maxBytes)` 锁死硬顶，通过 `io.Copy` 分块流式落盘并同步算 SHA-256；严禁 `io.ReadAll(r.Body)` 引发大包 OOM。
2. **零信任客户端文件名与 MIME**：禁止用上传原名拼接磁盘路径，落地文件名一律由服务端生成 UUID/内容哈希；真实类型基于前 512 字节魔数嗅探（`http.DetectContentType`）过白名单，拒绝伪造后缀。
3. **防同域 XSS 渲染**：用户上传文件下载必须带 `Content-Disposition: attachment` 与 `X-Content-Type-Options: nosniff`，严禁在主站同源内联渲染 `.html` / `.svg`。
4. **归档防 Zip-Slip 与解压炸弹**：解压 `zip/tar` 时逐条校验清理后路径严格落在目标目录内，同时限制最大条目数与解压后总字节数上限。

## 正反对照
```go
// BAD: 全量读内存 + 信任客户端文件名（路径穿越 + OOM + 伪造 MIME）
data, _ := io.ReadAll(r.Body)
_ = os.WriteFile(filepath.Join(uploadDir, hdr.Filename), data, 0o644)

// GOOD: 入口硬限额 + 魔数嗅探 + 服务端哈希命名 + 流式写盘
r.Body = http.MaxBytesReader(w, r.Body, 10<<20) // 10 MiB 硬顶
head := make([]byte, 512)
n, _ := io.ReadFull(file, head)
if !allowedMIME[http.DetectContentType(head[:n])] { return ErrUnsupportedMedia }
dst := filepath.Join(uploadDir, newContentID()+".bin")
_, err = io.Copy(outFile, io.MultiReader(bytes.NewReader(head[:n]), file))
```

## 验收检查
- 单测显式验证：超限上传返回 `413`、伪装 `.png` 的 HTML 载荷被拒、含 `../../evil` 条目或超膨胀比的归档被硬拦截。
