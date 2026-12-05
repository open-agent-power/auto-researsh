package proxy

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func TestEgressProxyAllowlistInjectionAndNoSecretLeakInLogs(t *testing.T) {
	const realSecret = "Bearer ultra-secret-api-key-9988"

	var receivedAuth, receivedSpoof, receivedPath string
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		receivedAuth = r.Header.Get("Authorization")
		receivedSpoof = r.Header.Get("X-Api-Key")
		receivedPath = r.URL.Path
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer upstream.Close()
	upstreamHost := strings.TrimPrefix(upstream.URL, "http://")

	st, err := store.OpenFileStore(t.TempDir(), 5.0)
	if err != nil {
		t.Fatal(err)
	}

	proxySrv := httptest.NewServer(NewHandler(Config{
		RunID: "proxy-test-01",
		Store: st,
		Routes: map[string]RouteRule{
			"api.llm.local": {
				Scheme:       "http",
				UpstreamHost: upstreamHost,
				InjectHeaders: map[string]string{
					"Authorization": realSecret,
				},
			},
		},
	}))
	defer proxySrv.Close()

	// 1. Allowlisted host via header: spoofed keys stripped, real secret injected outside sandbox.
	req, _ := http.NewRequest(http.MethodPost, proxySrv.URL+"/v1/chat/completions", strings.NewReader(`{}`))
	req.Header.Set("X-AR-Target-Host", "api.llm.local")
	req.Header.Set("Authorization", "Bearer fake-sandbox-token")
	req.Header.Set("X-Api-Key", "spoofed-key")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = io.ReadAll(resp.Body)
	resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 OK for allowlisted host, got %d", resp.StatusCode)
	}
	if receivedAuth != realSecret || receivedSpoof != "" || receivedPath != "/v1/chat/completions" {
		t.Fatalf("unexpected upstream request: auth=%q spoof=%q path=%q", receivedAuth, receivedSpoof, receivedPath)
	}

	// 2. Non-allowlisted host MUST receive 403 Forbidden.
	reqBlocked, _ := http.NewRequest(http.MethodGet, proxySrv.URL+"/proxy/evil.attacker.invalid/steal", nil)
	respBlocked, err := http.DefaultClient.Do(reqBlocked)
	if err != nil {
		t.Fatal(err)
	}
	respBlocked.Body.Close()
	if respBlocked.StatusCode != http.StatusForbidden {
		t.Fatalf("expected 403 Forbidden for non-allowlisted host, got %d", respBlocked.StatusCode)
	}

	// 3. Audit events must log both calls and NEVER leak secrets.
	events, err := st.ListEvents("proxy-test-01")
	if err != nil {
		t.Fatal(err)
	}
	if len(events) != 2 || events[0].Type != "proxy_egress_forwarded" || events[1].Type != "proxy_egress_blocked" {
		t.Fatalf("unexpected proxy audit events: %+v", events)
	}
	for _, ev := range events {
		for _, v := range ev.Payload {
			if s, ok := v.(string); ok && strings.Contains(s, "ultra-secret") {
				t.Fatalf("secret leaked into audit log: %+v", ev)
			}
		}
	}
}
