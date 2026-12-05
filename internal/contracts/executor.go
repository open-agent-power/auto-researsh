package contracts

import (
	"context"
	"io/fs"
	"time"
)

// ExecRequest describes a bounded, argv-based subprocess invocation inside an execution workspace.
// Callers must pass isolated per-node BuildCacheDir values (e.g. GOCACHE / TMPDIR) during concurrent tree search.
type ExecRequest struct {
	Argv          []string          `json:"argv"`
	WorkDir       string            `json:"work_dir,omitempty"`
	Env           map[string]string `json:"env,omitempty"`
	BuildCacheDir string            `json:"build_cache_dir,omitempty"`
	Timeout       time.Duration     `json:"timeout,omitempty"`
}

// ExecResult captures structured stdout/stderr and exit metadata from WorkspaceExecutor.Exec.
type ExecResult struct {
	Argv       []string `json:"argv"`
	ExitCode   int      `json:"exit_code"`
	Stdout     string   `json:"stdout"`
	Stderr     string   `json:"stderr"`
	TimedOut   bool     `json:"timed_out"`
	DurationMS int64    `json:"duration_ms"`
}

// WorkspaceExecutor decouples Track A's ACI tool layer from the underlying execution backend
// (Tier-1 local git worktree in M1/M2 vs Tier-2 Docker sandbox in M3) so `internal/aci` needs zero rewrite.
type WorkspaceExecutor interface {
	WorkspaceRoot() string
	ReadFile(ctx context.Context, relPath string) ([]byte, error)
	WriteFile(ctx context.Context, relPath string, data []byte, perm fs.FileMode) error
	ListFiles(ctx context.Context, subPath string) ([]string, error)
	Exec(ctx context.Context, req ExecRequest) (ExecResult, error)
}
