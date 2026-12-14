package notify

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"time"
)

var (
	ErrSignatureMismatch = errors.New("webhook: signature verification failed")
	ErrTimestampSkew     = errors.New("webhook: timestamp outside replay tolerance")
)

// SignPayload produces an HMAC-SHA256 signature header bound to timestamp + raw body.
func SignPayload(secret []byte, timestampUnix int64, payload []byte) string {
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(strconv.FormatInt(timestampUnix, 10)))
	mac.Write([]byte("."))
	mac.Write(payload)
	return "v1=" + hex.EncodeToString(mac.Sum(nil))
}

// VerifyPayload checks replay window (maxSkew) and constant-time HMAC equality.
func VerifyPayload(secret []byte, timestampUnix int64, payload []byte, headerSig string, now time.Time, maxSkew time.Duration) error {
	ts := time.Unix(timestampUnix, 0)
	delta := now.Sub(ts)
	if delta < 0 {
		delta = -delta
	}
	if delta > maxSkew {
		return ErrTimestampSkew
	}
	want := SignPayload(secret, timestampUnix, payload)
	if !hmac.Equal([]byte(want), []byte(headerSig)) {
		return ErrSignatureMismatch
	}
	return nil
}

// NewBoundedWebhookClient builds an outbound HTTP client with explicit timeout and redirect suppression.
func NewBoundedWebhookClient(timeout time.Duration) *http.Client {
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	return &http.Client{
		Timeout: timeout,
		CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
			return fmt.Errorf("webhook: redirects disallowed to prevent SSRF bypass")
		},
	}
}
