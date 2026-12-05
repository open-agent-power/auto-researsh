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
