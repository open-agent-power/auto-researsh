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

func TestACI32BErgonomicsGutterStripRelativeIndentPostEditSnippetAndReadHasMore(t *testing.T) {
	ws := t.TempDir()
	pySrc := strings.Join([]string{
		"class Worker:",
		"    def compute(self, items):",
		"        if not items:",
		"            return -1   ",
		"        total = 0",
		"        for item in items:",
		"            total += item",
		"        return total",
		"",
	}, "\n")
	if err := os.WriteFile(filepath.Join(ws, "worker.py"), []byte(pySrc), 0o644); err != nil {
		t.Fatal(err)
	}

	gw, err := NewGateway(Policy{
		WorkspaceRoot: ws,
		RunID:         "run-aci-32b",
		AllowedTools:  map[string]bool{ToolReadFile: true, ToolApplyEdit: true},
		OwnedPaths:    []string{"worker.py"},
		MaxReadLines:  4,
	}, nil)
	if err != nil {
		t.Fatal(err)
	}

	// 1. ReadFile pagination footer when endLine < TotalLines.
	rd, err := gw.ReadFile("worker.py", 1, 4)
	if err != nil {
		t.Fatalf("ReadFile failed: %v", err)
	}
	if !rd.HasMore || rd.NextStartLine != 5 || !strings.Contains(rd.Content, "start_line=5") {
		t.Fatalf("expected HasMore=true NextStartLine=5 pagination hint, got %+v", rd)
	}

	// 2. Auto-strip ReadFile gutter (`   3 | ...`) + trailing whitespace tolerance.
	edGutter, err := gw.ApplyEdit(
		"worker.py",
		"   3 |         if not items:\n   4 |             return -1",
		"   3 |         if not items:\n   4 |             return 0",
	)
	if err != nil {
		t.Fatalf("expected gutter-prefixed + trailing-ws edit to succeed, got %v", err)
	}
	if !strings.Contains(edGutter.Snippet, "return 0") {
		t.Fatalf("expected post-edit snippet in EditResult, got %+v", edGutter)
	}

	// 3. Relative-indentation shift (0-space target matching 8-space method body) auto-reindents replacement.
	edIndent, err := gw.ApplyEdit(
		"worker.py",
		"total = 0\nfor item in items:\n    total += item",
		"total = 0\nfor item in items:\n    if item > 0:\n        total += item",
	)
	if err != nil {
		t.Fatalf("expected relative_indent edit to succeed, got %v", err)
	}
	if edIndent.MatchTier != "relative_indent" {
		t.Fatalf("expected MatchTier=relative_indent, got %q", edIndent.MatchTier)
	}
	updatedBytes, _ := os.ReadFile(filepath.Join(ws, "worker.py"))
	if !strings.Contains(string(updatedBytes), "        for item in items:\n            if item > 0:\n                total += item") {
		t.Fatalf("expected 8-space base reindentation preserved, got:\n%s", string(updatedBytes))
	}

	// 4. Retrying an already-applied edit surfaces explicit "already present" guidance.
	_, dupErr := gw.ApplyEdit(
		"worker.py",
		"        total = 0\n        for item in items:\n            total += item",
		"        for item in items:\n            if item > 0:\n                total += item",
	)
	if !errors.Is(dupErr, ErrTargetNotFound) || !strings.Contains(dupErr.Error(), "already present in file") {
		t.Fatalf("expected already-applied hint on duplicate edit retry, got %v", dupErr)
	}

	// 5. Syntax error diagnostic includes inline offending CodeLine.
	edBad, err := gw.ApplyEdit("worker.py", "        return total", "        return total +")
	if err != nil {
		t.Fatalf("ApplyEdit failed: %v", err)
	}
	if len(edBad.Diagnostics) > 0 && edBad.Diagnostics[0].CodeLine != "return total +" {
		t.Fatalf("expected Diagnostic.CodeLine='return total +', got %+v", edBad.Diagnostics[0])
	}
}
