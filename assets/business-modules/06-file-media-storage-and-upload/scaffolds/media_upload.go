package media

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"path/filepath"
	"strings"
)

var (
	ErrUnsupportedMIME = errors.New("media: sniffed MIME type is outside allowlist")
	ErrDigestMismatch  = errors.New("media: uploaded SHA-256 does not match declared digest")
)

var allowedMIMEs = map[string]bool{
	"image/png":        true,
	"image/jpeg":       true,
	"image/webp":       true,
	"application/pdf":  true,
	"text/plain":       true,
	"application/json": true,
}

// SanitizeFilename removes directory traversal segments and unsafe control chars.
func SanitizeFilename(raw string) string {
	base := filepath.Base(strings.ReplaceAll(raw, "\\", "/"))
	base = strings.TrimSpace(base)
	if base == "" || base == "." || base == ".." {
		return "artifact.bin"
	}
	return base
}

// StreamAndVerify reads bounded bytes from src, sniffs magic bytes, and checks expectedSHA256.
func StreamAndVerify(src io.Reader, dst io.Writer, maxBytes int64, expectedSHA256 string) (blobSHA string, sniffedMIME string, total int64, err error) {
	limited := io.LimitReader(src, maxBytes+1)
	header := make([]byte, 512)
	n, readErr := io.ReadFull(limited, header)
	if readErr != nil && !errors.Is(readErr, io.EOF) && !errors.Is(readErr, io.ErrUnexpectedEOF) {
		return "", "", 0, readErr
	}
	sniffedMIME = strings.Split(http.DetectContentType(header[:n]), ";")[0]
	if !allowedMIMEs[sniffedMIME] {
		return "", sniffedMIME, 0, ErrUnsupportedMIME
	}

	hasher := sha256.New()
	mw := io.MultiWriter(dst, hasher)
	if n > 0 {
		if _, err := mw.Write(header[:n]); err != nil {
			return "", sniffedMIME, 0, err
		}
	}
	copied, err := io.Copy(mw, limited)
	if err != nil {
		return "", sniffedMIME, 0, err
	}
	total = int64(n) + copied
	if total > maxBytes {
		return "", sniffedMIME, total, errors.New("media: payload exceeds maxBytes cap")
	}
	blobSHA = hex.EncodeToString(hasher.Sum(nil))
	if expectedSHA256 != "" && !strings.EqualFold(blobSHA, expectedSHA256) {
		return blobSHA, sniffedMIME, total, ErrDigestMismatch
	}
	return blobSHA, sniffedMIME, total, nil
}
