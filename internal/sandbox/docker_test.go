package sandbox

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

type spyRunner struct {
	lastBin  string
	lastArgs []string
}

func (s *spyRunner) Run(_ context.Context, bin string, args []string, _ time.Duration) (int, string, string, bool, int64, error) {
	s.lastBin = bin
	s.lastArgs = append([]string(nil), args...)
	return 0, "ok\n", "", false, 12, nil
}

func TestDockerArgsHardenedFlagsSecretStrippingAndMounts(t *testing.T) {
	ws := t.TempDir()
	cacheDir := filepath.Join(t.TempDir(), "node-cache")
	secretsHost := t.TempDir()
	runner := &spyRunner{}

	exec, err := NewDockerWorkspaceExecutor(DockerConfig{
		WorkspaceRoot: ws,
		BuildCacheDir: cacheDir,
		ImageDigest:   "ghcr.io/open-agent-power/ar-py312@sha256:abcdef0123456789",
		ExtraMounts: []MountSpec{
			{HostPath: secretsHost, ContainerPath: "/eval_ro", ReadOnly: true},
		},
		Runner: runner,
	})
	if err != nil {
		t.Fatalf("NewDockerWorkspaceExecutor failed: %v", err)
	}

	res, err := exec.Exec(context.Background(), contracts.ExecRequest{
		Argv: []string{"pytest", "-q"},
		Env: map[string]string{
			"SAFE_FLAG":           "1",
			"AR_EVAL_SECRETS_DIR": "/should/be/stripped",
			"OPENAI_API_KEY":      "sk-must-not-enter",
			"GEMINI_API_KEY":      "gm-must-not-enter",
			"GITHUB_TOKEN":        "ghp-must-not-enter",
		},
	})
	if err != nil {
		t.Fatalf("Exec with spyRunner failed: %v", err)
	}
	if res.ExitCode != 0 || res.Stdout != "ok\n" {
		t.Fatalf("unexpected ExecResult: %+v", res)
	}

	args := runner.lastArgs
	joined := strings.Join(args, " ")
	for _, wantFlag := range []string{
		"--network=none",
		"--read-only",
		"--cap-drop=ALL",
		"--security-opt=no-new-privileges",
		"--user 65532:65532",
		secretsHost + ":/eval_ro:ro",
		"GOCACHE=/cache/go-build",
		"TMPDIR=/cache/tmp",
		"SAFE_FLAG=1",
		"ghcr.io/open-agent-power/ar-py312@sha256:abcdef0123456789 pytest -q",
	} {
		if !strings.Contains(joined, wantFlag) {
			t.Fatalf("docker args missing %q:\n%s", wantFlag, joined)
		}
	}
	for _, secretVal := range []string{"AR_EVAL_SECRETS_DIR", "OPENAI_API_KEY", "GEMINI_API_KEY", "GITHUB_TOKEN", "sk-must-not-enter"} {
		if slices.Contains(args, secretVal) || strings.Contains(joined, secretVal) {
			t.Fatalf("forbidden secret leaked into docker args (%s): %s", secretVal, joined)
		}
	}
}

func TestDockerPathJailingAndNoSilentDowngrade(t *testing.T) {
	ws := t.TempDir()
	exec, err := NewDockerWorkspaceExecutor(DockerConfig{
		WorkspaceRoot: ws,
		ImageDigest:   "alpine@sha256:1234",
		DockerBin:     "definitely-nonexistent-docker-bin-xyz",
	})
	if err != nil {
		t.Fatal(err)
	}

	// Missing docker binary MUST return ErrDockerUnavailable (no silent downgrade).
	_, err = exec.Exec(context.Background(), contracts.ExecRequest{Argv: []string{"echo", "hi"}})
	if !errors.Is(err, ErrDockerUnavailable) {
		t.Fatalf("expected ErrDockerUnavailable, got %v", err)
	}

	// Safe WriteFile / ReadFile / ListFiles inside workspace.
	if err := exec.WriteFile(context.Background(), "pkg/main.py", []byte("x = 1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	got, err := exec.ReadFile(context.Background(), "pkg/main.py")
	if err != nil || string(got) != "x = 1\n" {
		t.Fatalf("ReadFile got %q err=%v", string(got), err)
	}
	files, err := exec.ListFiles(context.Background(), ".")
	if err != nil || !slices.Contains(files, "pkg/main.py") {
		t.Fatalf("ListFiles unexpected: %v (err=%v)", files, err)
	}

	// Traversal escape must fail.
	if _, err := exec.ReadFile(context.Background(), "../../etc/passwd"); !errors.Is(err, ErrPathOutOfBounds) {
		t.Fatalf("expected ErrPathOutOfBounds on traversal, got %v", err)
	}
	// Symlink escape must fail.
	outside := filepath.Join(t.TempDir(), "secret.txt")
	if err := os.WriteFile(outside, []byte("secret"), 0o644); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(ws, "escape.txt")
	if err := os.Symlink(outside, link); err == nil {
		if _, err := exec.ReadFile(context.Background(), "escape.txt"); !errors.Is(err, ErrPathOutOfBounds) {
			t.Fatalf("expected ErrPathOutOfBounds on escaping symlink, got %v", err)
		}
	}
}
