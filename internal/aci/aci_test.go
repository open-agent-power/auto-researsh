package aci

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func TestACIPolicyPathLockAndAllowlist(t *testing.T) {
	ws := t.TempDir()
	storeDir := t.TempDir()
	st, err := store.OpenFileStore(storeDir, 5.0)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(ws, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "pkg/app.go"), []byte("package pkg\nfunc Add(a, b int) int { return a - b }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "secret.txt"), []byte("do not edit\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	gw, err := NewGateway(Policy{
		WorkspaceRoot:   ws,
		RunID:           "run-aci-1",
		AllowedTools:    map[string]bool{ToolReadFile: true, ToolSearchCode: true, ToolApplyEdit: true, ToolRunShell: true},
		OwnedPaths:      []string{"pkg/"},
		AllowedCommands: []string{"go"},
		CommandTimeout:  5 * time.Second,
	}, st)
	if err != nil {
		t.Fatal(err)
	}

	// 1. ReadFile & path traversal block
	rd, err := gw.ReadFile("pkg/app.go", 1, 10)
	if err != nil || !strings.Contains(rd.Content, "return a - b") {
		t.Fatalf("ReadFile unexpected: err=%v content=%q", err, rd.Content)
	}
	if _, err := gw.ReadFile("../etc/passwd", 1, 5); !errors.Is(err, ErrPathOutOfBounds) {
		t.Fatalf("expected ErrPathOutOfBounds, got %v", err)
	}

	// 2. OwnedPaths write lock blocks editing secret.txt, allows pkg/app.go
	if _, err := gw.ApplyEdit("secret.txt", "do not edit", "hacked"); !errors.Is(err, ErrPathNotOwned) {
		t.Fatalf("expected ErrPathNotOwned on secret.txt, got %v", err)
	}
	ed, err := gw.ApplyEdit("pkg/app.go", "return a - b", "return a + b")
	if err != nil || ed.AddedLines != 1 || ed.SHA256After == "" {
		t.Fatalf("ApplyEdit on owned path failed: err=%v res=%+v", err, ed)
	}

	// 3. SearchCode finds updated expression
	matches, err := gw.SearchCode(`a \+ b`, ".", 10)
	if err != nil || len(matches) != 1 || matches[0].Path != "pkg/app.go" {
		t.Fatalf("SearchCode unexpected: err=%v matches=%+v", err, matches)
	}

	// 4. RunShell allowlist blocks rm, allows go version
	if _, err := gw.RunShell(context.Background(), []string{"rm", "-rf", "/"}); !errors.Is(err, ErrCommandNotAllowed) {
		t.Fatalf("expected ErrCommandNotAllowed for rm, got %v", err)
	}
	sh, err := gw.RunShell(context.Background(), []string{"go", "version"})
	if err != nil || sh.ExitCode != 0 || !strings.Contains(sh.Stdout, "go version") {
		t.Fatalf("RunShell go version failed: err=%v res=%+v", err, sh)
	}

	// Verify events were durably recorded.
	evs, err := st.ListEvents("run-aci-1")
	if err != nil || len(evs) < 5 {
		t.Fatalf("expected >=5 ACI events in store, got %d (err=%v)", len(evs), err)
	}
}

func TestACIDisabledToolInReadOnlyStage(t *testing.T) {
	ws := t.TempDir()
	if err := os.WriteFile(filepath.Join(ws, "a.txt"), []byte("hello\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	gw, err := NewGateway(Policy{
		WorkspaceRoot: ws,
		AllowedTools:  map[string]bool{ToolReadFile: true},
		OwnedPaths:    []string{"a.txt"},
	}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := gw.ApplyEdit("a.txt", "hello", "world"); !errors.Is(err, ErrToolNotAllowed) {
		t.Fatalf("expected ErrToolNotAllowed in read-only stage, got %v", err)
	}
}

func TestACIStatelessGoVetDiagnosticAndIsolatedBuildCache(t *testing.T) {
	ws := t.TempDir()
	cacheDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(ws, "go.mod"), []byte("module example.com/vetfixture\n\ngo 1.22\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "main.go"), []byte("package main\n\nimport \"fmt\"\n\nfunc main() {\n\tfmt.Printf(\"%d\\n\", 42)\n}\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	execBackend, err := NewLocalWorkspaceExecutor(ws, cacheDir)
	if err != nil {
		t.Fatal(err)
	}
	gw, err := NewGatewayWithExecutor(Policy{
		WorkspaceRoot:   ws,
		BuildCacheDir:   cacheDir,
		RunID:           "run-aci-vet",
		AllowedTools:    map[string]bool{ToolApplyEdit: true, ToolRunShell: true},
		OwnedPaths:      []string{"main.go"},
		AllowedCommands: []string{"go"},
		CommandTimeout:  10 * time.Second,
	}, execBackend, nil)
	if err != nil {
		t.Fatal(err)
	}

	// Inject a printf format mismatch that parses syntactically (`go/parser` OK) but fails stateless `go vet`.
	ed, err := gw.ApplyEdit("main.go", `fmt.Printf("%d\n", 42)`, `fmt.Printf("%d\n", "not-an-int")`)
	if err != nil {
		t.Fatalf("ApplyEdit failed: %v", err)
	}
	if len(ed.Diagnostics) == 0 || ed.Diagnostics[0].Source != "go-vet" {
		t.Fatalf("expected stateless go-vet diagnostic, got %+v", ed.Diagnostics)
	}
	if _, statErr := os.Stat(filepath.Join(cacheDir, "gocache")); statErr != nil {
		t.Fatalf("expected isolated gocache directory populated, got %v", statErr)
	}
}

func TestACICRLFMatchNearMissHintsAndShellTruncation(t *testing.T) {
	ws := t.TempDir()
	// Write a CRLF file with duplicate helper calls to test CRLF normalization, ambiguous lines, and near-miss hints.
	crlfSrc := "def alpha(x):\r\n    return x + 1\r\n\r\ndef beta(y):\r\n    return y + 1\r\n"
	if err := os.WriteFile(filepath.Join(ws, "mod.py"), []byte(crlfSrc), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(ws, "bad.mjs"), []byte("export function ok() { return 1; }\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	gw, err := NewGateway(Policy{
		WorkspaceRoot:       ws,
		RunID:               "run-aci-ergo",
		AllowedTools:        map[string]bool{ToolApplyEdit: true, ToolRunShell: true},
		OwnedPaths:          []string{"mod.py", "bad.mjs"},
		AllowedCommands:     []string{"python3", "python"},
		MaxShellOutputBytes: 120,
	}, nil)
	if err != nil {
		t.Fatal(err)
	}

	// 1. LF target against CRLF file succeeds and preserves CRLF line endings.
	if _, err := gw.ApplyEdit("mod.py", "def alpha(x):\n    return x + 1", "def alpha(x):\n    return max(0, x) + 1"); err != nil {
		t.Fatalf("expected LF target to match CRLF file, got %v", err)
	}
	rawAfter, _ := os.ReadFile(filepath.Join(ws, "mod.py"))
	if !strings.Contains(string(rawAfter), "\r\n") {
		t.Fatalf("expected CRLF preserved after edit, got %q", string(rawAfter))
	}

	// 2. Near-miss target includes line-numbered snippet hint.
	_, missErr := gw.ApplyEdit("mod.py", "def beta(y):\n    return y + 999", "def beta(y):\n    return y")
	if !errors.Is(missErr, ErrTargetNotFound) || !strings.Contains(missErr.Error(), "4 | def beta(y):") {
		t.Fatalf("expected near-miss line hint in error, got %v", missErr)
	}

	// 3. Ambiguous target reports occurrence line numbers.
	_, ambErr := gw.ApplyEdit("mod.py", "+ 1", "+ 2")
	if !errors.Is(ambErr, ErrTargetAmbiguous) || !strings.Contains(ambErr.Error(), "lines [2 5]") {
		t.Fatalf("expected ambiguous line numbers [2 5], got %v", ambErr)
	}

	// 4. Oversized shell stdout is head+tail truncated cleanly.
	shRes, shErr := gw.RunShell(context.Background(), []string{"python3", "-c", "print('A'*80 + '\\n' + 'B'*80 + '\\nTAIL_MARKER')"})
	if shErr == nil && (!shRes.Truncated || !strings.Contains(shRes.Stdout, "TAIL_MARKER") || !strings.Contains(shRes.Stdout, "aci truncated")) {
		t.Fatalf("expected head+tail truncation preserving TAIL_MARKER, got %+v", shRes)
	}
}
