// Package proxy implements the out-of-sandbox Egress Allowlist & Credential Proxy.
// Containers and sandboxes never hold real LLM/GitHub API keys; the proxy enforces a strict
// host allowlist and injects authentication headers strictly on the outside.
package proxy

import (
	"encoding/json"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// RouteRule defines one allowlisted external upstream host and the credentials to inject outside the sandbox.
type RouteRule struct {
	UpstreamHost  string
	Scheme        string
	InjectHeaders map[string]string
}

// Config configures an allowlisted Egress Proxy handler.
type Config struct {
	Routes    map[string]RouteRule
	Store     store.Store
	RunID     string
	Transport http.RoundTripper
}

type statusCapture struct {
	http.ResponseWriter
	status int
}

func (w *statusCapture) WriteHeader(code int) {
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}

// NewHandler constructs an http.Handler enforcing egress host allowlisting and out-of-sandbox credential injection.
func NewHandler(cfg Config) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		started := time.Now()
		targetHost, rewrittenPath := resolveTarget(r)
		rule, allowed := cfg.Routes[targetHost]
		if !allowed || targetHost == "" {
			if cfg.Store != nil {
				_, _ = cfg.Store.AppendEvent(cfg.RunID, "proxy_egress_blocked", map[string]any{
					"target_host": targetHost,
					"method":      r.Method,
					"path":        r.URL.Path,
				})
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusForbidden)
			_ = json.NewEncoder(w).Encode(map[string]string{
				"error": "egress host blocked by allowlist",
				"host":  targetHost,
			})
			return
		}

		scheme := strings.TrimSpace(rule.Scheme)
		if scheme == "" {
			scheme = "https"
		}
		upstreamHost := strings.TrimSpace(rule.UpstreamHost)
		if upstreamHost == "" {
			upstreamHost = targetHost
		}
		targetURL := &url.URL{Scheme: scheme, Host: upstreamHost}

		rp := httputil.NewSingleHostReverseProxy(targetURL)
		if cfg.Transport != nil {
			rp.Transport = cfg.Transport
		}
		origDirector := rp.Director
		rp.Director = func(outReq *http.Request) {
			origDirector(outReq)
			outReq.URL.Path = rewrittenPath
			outReq.URL.RawPath = ""
			outReq.Host = upstreamHost

			// Strip sandbox-supplied credential headers and routing meta headers.
			outReq.Header.Del("Authorization")
			outReq.Header.Del("X-Api-Key")
			outReq.Header.Del("X-Goog-Api-Key")
			outReq.Header.Del("X-AR-Target-Host")

			for hk, hv := range rule.InjectHeaders {
				outReq.Header.Set(hk, hv)
			}
		}

		capW := &statusCapture{ResponseWriter: w, status: http.StatusOK}
		rp.ServeHTTP(capW, r)

		if cfg.Store != nil {
			// Record only non-secret operational metadata.
			_, _ = cfg.Store.AppendEvent(cfg.RunID, "proxy_egress_forwarded", map[string]any{
				"target_host": targetHost,
				"method":      r.Method,
				"path":        rewrittenPath,
				"status":      capW.status,
				"latency_ms":  time.Since(started).Milliseconds(),
			})
		}
	})
}

func resolveTarget(r *http.Request) (host string, rewrittenPath string) {
	if h := strings.TrimSpace(r.Header.Get("X-AR-Target-Host")); h != "" {
		return h, r.URL.Path
	}
	// Optional path routing: /proxy/<target-host>/<remaining-path>
	if strings.HasPrefix(r.URL.Path, "/proxy/") {
		rest := strings.TrimPrefix(r.URL.Path, "/proxy/")
		parts := strings.SplitN(rest, "/", 2)
		if parts[0] != "" {
			p := "/"
			if len(parts) == 2 {
				p = "/" + parts[1]
			}
			return parts[0], p
		}
	}
	return "", r.URL.Path
}
