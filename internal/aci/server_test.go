package aci

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func postJSON(t *testing.T, url string, payload any) (int, map[string]any) {
	t.Helper()
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := http.Post(url, "application/json", bytes.NewReader(raw))
	if err != nil {
		t.Fatalf("POST %s failed: %v", url, err)
	}
	defer resp.Body.Close()
	var out map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		t.Fatalf("decode response from %s: %v", url, err)
	}
	return resp.StatusCode, out
}

func getJSON(t *testing.T, url string) (int, map[string]any) {
	t.Helper()
	resp, err := http.Get(url)
	if err != nil {
		t.Fatalf("GET %s failed: %v", url, err)
	}
	defer resp.Body.Close()
	var out map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		t.Fatalf("decode response from %s: %v", url, err)
	}
	return resp.StatusCode, out
}

func TestServerHTTPAndMCPWithStoreAndHardReset(t *testing.T) {
	ws := t.TempDir()
	runGit := func(args ...string) {
		t.Helper()
		full := append([]string{"-c", "core.autocrlf=false"}, args...)
		cmd := exec.Command("git", full...)
		cmd.Dir = ws
		cmd.Env = append(os.Environ(),
			"GIT_AUTHOR_NAME=test",
			"GIT_AUTHOR_EMAIL=test@example.com",
			"GIT_COMMITTER_NAME=test",
			"GIT_COMMITTER_EMAIL=test@example.com",
		)
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v (%s)", args, err, string(out))
		}
	}
	runGit("init")
	if err := os.MkdirAll(filepath.Join(ws, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "pkg", "calc.go"), []byte("package pkg\n\nfunc Add(a, b int) int {\n\treturn a - b\n}\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "pkg", "calc_test.go"), []byte("package pkg\n\nimport \"testing\"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(2, 3) != 5 {\n\t\tt.Fatal(\"bad\")\n\t}\n}\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", "--all")
	runGit("commit", "-m", "seed")

	st, err := store.OpenFileStore(t.TempDir(), 0.50)
	if err != nil {
		t.Fatal(err)
	}
	gw, err := NewGateway(Policy{
		WorkspaceRoot:   ws,
		RunID:           "run-srv-1",
		AllowedTools:    map[string]bool{ToolReadFile: true, ToolSearchCode: true},
		OwnedPaths:      []string{"pkg/calc.go"},
		AllowedCommands: []string{"go"},
		CommandTimeout:  15 * time.Second,
		MaxReadLines:    100,
	}, st)
	if err != nil {
		t.Fatal(err)
	}
	srv, err := NewServer(ServerConfig{
		Gateway: gw,
		Store:   st,
		StopGates: stopgates.Config{
			OwnedPaths:         []string{"pkg/calc.go"},
			MaxUnverifiedLines: 20,
		},
		ResetTracker: stopgates.NewResetTracker(2),
		BaseRef:      "HEAD",
	})
	if err != nil {
		t.Fatal(err)
	}

	baseURL, shutdown, err := srv.StartLoopback("127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = shutdown(context.Background()) }()

	// 1. In read-only PLAN stage, MCP tools/list exposes only read_file + search_code; apply_edit is blocked.
	code, listResp := postJSON(t, baseURL+"/mcp", map[string]any{
		"jsonrpc": "2.0",
		"id":      1,
		"method":  "tools/list",
	})
	if code != 200 {
		t.Fatalf("expected 200 on mcp tools/list, got %d", code)
	}
	tools := listResp["result"].(map[string]any)["tools"].([]any)
	if len(tools) != 2 {
		t.Fatalf("expected 2 read-only tools in PLAN, got %d", len(tools))
	}
	code, _ = postJSON(t, baseURL+"/v1/tools/apply_edit", map[string]any{
		"path": "pkg/calc.go", "target": "return a - b", "replacement": "return a + b",
	})
	if code != http.StatusForbidden {
		t.Fatalf("expected 403 when apply_edit disabled in PLAN, got %d", code)
	}

	// 2. Budget reserve -> duplicate rejected -> settle -> unknown_pending freeze via injected store.Store.
	code, _ = postJSON(t, baseURL+"/v1/budget/reserve", map[string]any{
		"request_id": "req-1", "estimated_usd": 0.20,
	})
	if code != 200 {
		t.Fatalf("reserve req-1 failed: %d", code)
	}
	code, _ = postJSON(t, baseURL+"/v1/budget/reserve", map[string]any{
		"request_id": "req-1", "estimated_usd": 0.20,
	})
	if code != http.StatusConflict {
		t.Fatalf("expected 409 on duplicate request_id, got %d", code)
	}
	code, _ = postJSON(t, baseURL+"/v1/budget/settle", map[string]any{
		"request_id": "req-1", "actual_usd": 0.05,
	})
	if code != 200 {
		t.Fatalf("settle req-1 failed: %d", code)
	}
	code, _ = postJSON(t, baseURL+"/v1/budget/reserve", map[string]any{
		"request_id": "req-timeout", "estimated_usd": 0.30,
	})
	if code != 200 {
		t.Fatalf("reserve req-timeout failed: %d", code)
	}
	code, _ = postJSON(t, baseURL+"/v1/budget/unknown_pending", map[string]any{
		"request_id": "req-timeout", "reason": "upstream_timeout",
	})
	if code != 200 {
		t.Fatalf("mark unknown_pending failed: %d", code)
	}
	// Remaining is now 0.50 - 0.05 - 0.30 (frozen!) = 0.15; asking for 0.20 must return 402!
	code, _ = postJSON(t, baseURL+"/v1/budget/reserve", map[string]any{
		"request_id": "req-over", "estimated_usd": 0.20,
	})
	if code != http.StatusPaymentRequired {
		t.Fatalf("expected 402 when frozen UNKNOWN_PENDING leaves insufficient budget, got %d", code)
	}

	// 3. Transition policy to BUILD and test Go syntax diagnostics + stopgates + HARD_RESET.
	code, _ = postJSON(t, baseURL+"/v1/policy", map[string]any{
		"stage": "build",
		"allowed_tools": map[string]bool{
			ToolReadFile: true, ToolSearchCode: true, ToolApplyEdit: true, ToolRunShell: true,
		},
		"owned_paths": []string{"pkg/calc.go"},
	})
	if code != 200 {
		t.Fatalf("policy update failed: %d", code)
	}

	// Introduce a Go syntax error and verify sub-millisecond go/parser diagnostic is returned!
	code, editBad := postJSON(t, baseURL+"/v1/tools/apply_edit", map[string]any{
		"path":        "pkg/calc.go",
		"target":      "return a - b",
		"replacement": "return a +",
	})
	if code != 200 {
		t.Fatalf("apply_edit failed: %d", code)
	}
	diags, _ := editBad["result"].(map[string]any)["diagnostics"].([]any)
	if len(diags) == 0 {
		t.Fatalf("expected go/parser syntax diagnostic on broken edit, got %+v", editBad)
	}

	// Trigger 2 consecutive repair failures with auto_reset=true -> workspace restored, budget kept!
	_, fail1 := postJSON(t, baseURL+"/v1/stopgates/record_failure", map[string]any{
		"summary": "compile error on broken return", "auto_reset": true,
	})
	if fail1["reset_triggered"] != false {
		t.Fatalf("should not reset on first failure: %+v", fail1)
	}
	_, fail2 := postJSON(t, baseURL+"/v1/stopgates/record_failure", map[string]any{
		"summary": "still failing", "auto_reset": true,
	})
	if fail2["reset_triggered"] != true || fail2["receipt"] == nil {
		t.Fatalf("expected auto HARD_RESET on second failure: %+v", fail2)
	}

	// Fix cleanly via MCP tools/call and verify stopgates pass on live git diff!
	_, mcpCall := postJSON(t, baseURL+"/mcp", map[string]any{
		"jsonrpc": "2.0",
		"id":      2,
		"method":  "tools/call",
		"params": map[string]any{
			"name": ToolApplyEdit,
			"arguments": map[string]any{
				"path":        "pkg/calc.go",
				"target":      "return a - b",
				"replacement": "return a + b",
			},
		},
	})
	if mcpCall["result"].(map[string]any)["isError"] != false {
		t.Fatalf("MCP apply_edit failed: %+v", mcpCall)
	}

	code, sgOut := postJSON(t, baseURL+"/v1/stopgates/evaluate", map[string]any{})
	if code != 200 || sgOut["ok"] != true {
		t.Fatalf("expected live workspace stopgates pass, got %d %+v", code, sgOut)
	}

	// Confirm budget remained intact across HARD_RESET!
	_, sumOut := getJSON(t, baseURL+"/v1/budget/summary")
	summary := sumOut["summary"].(map[string]any)
	if summary["confirmed_spent_usd"].(float64) != 0.05 || summary["frozen_unknown_usd"].(float64) != 0.30 {
		t.Fatalf("unexpected budget summary: %+v", summary)
	}
}
