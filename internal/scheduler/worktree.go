// Package scheduler implements multi-worktree concurrent slot execution, SWE-Search K-branch
// tree search with per-node isolated build caches, volatile Colab vLLM endpoint failover, and durable
// AwaitingSignal / AwaitingJob lifecycle management.
package scheduler

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
)

var (
	ErrOverlappingOwnedPaths = errors.New("concurrent role owned_paths overlap forbidden")
)

type nodeCacheCtxKey struct{}

// WithNodeBuildCache attaches a per-node isolated build/temp cache directory to ctx.
func WithNodeBuildCache(ctx context.Context, buildCacheDir string) context.Context {
	return context.WithValue(ctx, nodeCacheCtxKey{}, buildCacheDir)
}

// NodeBuildCacheFromContext extracts the isolated per-node BuildCacheDir bound by RunTreeSearch or RunPending.
func NodeBuildCacheFromContext(ctx context.Context) string {
	v, _ := ctx.Value(nodeCacheCtxKey{}).(string)
	return v
}

// IsolatedNodeEnv constructs the isolated build/temp cache environment variables (`GOCACHE`, `TMPDIR`,
// `TEMP`, `TMP`, `PYTHONPYCACHEPREFIX`, `PYTHONDONTWRITEBYTECODE`) for a parallel worktree node.
func IsolatedNodeEnv(buildCacheDir string) map[string]string {
	env := map[string]string{
		"PYTHONDONTWRITEBYTECODE": "1",
	}
	if strings.TrimSpace(buildCacheDir) == "" {
		return env
	}
	goCache := filepath.Join(buildCacheDir, "gocache")
	tmpDir := filepath.Join(buildCacheDir, "tmp")
	pyCache := filepath.Join(buildCacheDir, "pycache")
	_ = os.MkdirAll(goCache, 0o755)
	_ = os.MkdirAll(tmpDir, 0o755)
	_ = os.MkdirAll(pyCache, 0o755)
	env["GOCACHE"] = goCache
	env["TMPDIR"] = tmpDir
	env["TEMP"] = tmpDir
	env["TMP"] = tmpDir
	env["PYTHONPYCACHEPREFIX"] = pyCache
	return env
}

// NodeWorkspace pairs a detached Git worktree with its private, per-node build and temp cache directory.
type NodeWorkspace struct {
	ID            string            `json:"id"`
	WorktreeDir   string            `json:"worktree_dir"`
	BuildCacheDir string            `json:"build_cache_dir"`
	Env           map[string]string `json:"env"`
}

// RoleAssignment describes a parallel Author worker's write scope for overlap validation.
type RoleAssignment struct {
	WorkerID   string   `json:"worker_id"`
	OwnedPaths []string `json:"owned_paths"`
}

func normalizeOwnedPrefix(p string) string {
	s := strings.TrimSuffix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(p))), "/")
	if s == "." {
		return ""
	}
	return s
}

func pathsOverlap(a, b string) bool {
	na := normalizeOwnedPrefix(a)
	nb := normalizeOwnedPrefix(b)
	// Empty normalized prefix means repository root ".", which overlaps with everything.
	if na == "" || nb == "" {
		return true
	}
	if na == nb {
		return true
	}
	return strings.HasPrefix(na, nb+"/") || strings.HasPrefix(nb, na+"/")
}

// ValidateDisjointOwnedPaths rejects concurrent worker assignments whose owned_paths overlap
// either by exact file or directory containment (e.g. "internal/aci" vs "internal/aci/server.go").
func ValidateDisjointOwnedPaths(assignments []RoleAssignment) error {
	for i := 0; i < len(assignments); i++ {
		for j := i + 1; j < len(assignments); j++ {
			for _, pa := range assignments[i].OwnedPaths {
				for _, pb := range assignments[j].OwnedPaths {
					if pathsOverlap(pa, pb) {
						return fmt.Errorf(
							"%w: worker %q (%q) conflicts with worker %q (%q)",
							ErrOverlappingOwnedPaths,
							assignments[i].WorkerID, pa,
							assignments[j].WorkerID, pb,
						)
					}
				}
			}
		}
	}
	return nil
}

// WorktreePool manages isolated detached Git worktrees and per-node build caches rooted under poolDir.
// mu serializes git worktree metadata mutations (.git/worktrees/*) on baseRepo while slot execution runs concurrently.
type WorktreePool struct {
	mu       sync.Mutex
	baseRepo string
	poolDir  string
}

// NewWorktreePool creates a worktree manager for baseRepo storing checkouts and node caches under poolDir.
func NewWorktreePool(baseRepo, poolDir string) (*WorktreePool, error) {
	if strings.TrimSpace(baseRepo) == "" || strings.TrimSpace(poolDir) == "" {
		return nil, fmt.Errorf("baseRepo and poolDir are required")
	}
	absRepo, err := filepath.Abs(baseRepo)
	if err != nil {
		return nil, err
	}
	absPool, err := filepath.Abs(poolDir)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(absPool, 0o755); err != nil {
		return nil, err
	}
	return &WorktreePool{baseRepo: absRepo, poolDir: absPool}, nil
}

func sanitizeNodeID(id string) string {
	return strings.NewReplacer("/", "_", "\\", "_", ":", "_", " ", "_").Replace(id)
}

// AcquireNode creates a clean detached Git worktree at baseCommit PLUS a dedicated per-node
// BuildCacheDir (`GOCACHE`, `TMPDIR`, `PYTHONPYCACHEPREFIX`) so concurrent branches never pollute each other.
func (wp *WorktreePool) AcquireNode(ctx context.Context, id, baseCommit string) (NodeWorkspace, error) {
	wp.mu.Lock()
	defer wp.mu.Unlock()

	if baseCommit == "" {
		baseCommit = "HEAD"
	}
	safeID := sanitizeNodeID(id)
	target := filepath.Join(wp.poolDir, safeID)
	cacheDir := filepath.Join(wp.poolDir, ".buildcache", safeID)
	_ = os.RemoveAll(target)
	_ = os.RemoveAll(cacheDir)

	if err := os.MkdirAll(cacheDir, 0o755); err != nil {
		return NodeWorkspace{}, err
	}
	cmd := exec.CommandContext(ctx, "git", "-c", "core.autocrlf=false", "worktree", "add", "--force", "--detach", target, baseCommit)
	cmd.Dir = wp.baseRepo
	if out, err := cmd.CombinedOutput(); err != nil {
		_ = os.RemoveAll(cacheDir)
		return NodeWorkspace{}, fmt.Errorf("git worktree add %s failed: %w (%s)", safeID, err, string(out))
	}
	return NodeWorkspace{
		ID:            safeID,
		WorktreeDir:   target,
		BuildCacheDir: cacheDir,
		Env:           IsolatedNodeEnv(cacheDir),
	}, nil
}

// Acquire creates a clean detached Git worktree (and companion isolated build cache) at baseCommit.
func (wp *WorktreePool) Acquire(ctx context.Context, id, baseCommit string) (string, error) {
	node, err := wp.AcquireNode(ctx, id, baseCommit)
	if err != nil {
		return "", err
	}
	return node.WorktreeDir, nil
}

// BuildCacheDirFor returns the companion per-node build cache directory corresponding to worktreePath.
func (wp *WorktreePool) BuildCacheDirFor(worktreePath string) string {
	base := filepath.Base(filepath.Clean(worktreePath))
	return filepath.Join(wp.poolDir, ".buildcache", base)
}

// Release removes a detached Git worktree, deletes its per-node build cache, and prunes stale git metadata.
func (wp *WorktreePool) Release(ctx context.Context, worktreePath string) error {
	if strings.TrimSpace(worktreePath) == "" {
		return nil
	}
	wp.mu.Lock()
	defer wp.mu.Unlock()

	rmCmd := exec.CommandContext(ctx, "git", "worktree", "remove", "--force", worktreePath)
	rmCmd.Dir = wp.baseRepo
	_ = rmCmd.Run()
	_ = os.RemoveAll(worktreePath)
	_ = os.RemoveAll(wp.BuildCacheDirFor(worktreePath))

	pruneCmd := exec.CommandContext(ctx, "git", "worktree", "prune")
	pruneCmd.Dir = wp.baseRepo
	_ = pruneCmd.Run()
	return nil
}
