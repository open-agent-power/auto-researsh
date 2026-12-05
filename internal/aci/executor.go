package aci

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

// LocalWorkspaceExecutor implements contracts.WorkspaceExecutor against a local directory or Git worktree
// while isolating build/temp caches (GOCACHE, TMPDIR, PYTHONPYCACHEPREFIX) per execution node.
type LocalWorkspaceExecutor struct {
	root          string
	buildCacheDir string
}

var _ contracts.WorkspaceExecutor = (*LocalWorkspaceExecutor)(nil)

// NewLocalWorkspaceExecutor creates a path-jailed local WorkspaceExecutor rooted at workspaceRoot.
func NewLocalWorkspaceExecutor(workspaceRoot, buildCacheDir string) (*LocalWorkspaceExecutor, error) {
	if strings.TrimSpace(workspaceRoot) == "" {
		return nil, fmt.Errorf("workspace root is required")
	}
	absRoot, err := filepath.Abs(workspaceRoot)
	if err != nil {
		return nil, err
	}
	realRoot, err := filepath.EvalSymlinks(absRoot)
	if err != nil {
		return nil, fmt.Errorf("resolve workspace root: %w", err)
	}
	var absCache string
	if strings.TrimSpace(buildCacheDir) != "" {
		absCache, err = filepath.Abs(buildCacheDir)
		if err != nil {
			return nil, fmt.Errorf("resolve build cache dir: %w", err)
		}
	}
	return &LocalWorkspaceExecutor{
		root:          realRoot,
		buildCacheDir: absCache,
	}, nil
}

// WorkspaceRoot returns the canonical resolved workspace directory.
func (e *LocalWorkspaceExecutor) WorkspaceRoot() string {
	return e.root
}

// BuildCacheDir returns the default isolated build cache directory bound to this executor, if any.
func (e *LocalWorkspaceExecutor) BuildCacheDir() string {
	return e.buildCacheDir
}

func (e *LocalWorkspaceExecutor) resolveSafePath(relPath string) (string, string, error) {
	if relPath == "" {
		return "", "", fmt.Errorf("%w: empty path", ErrPathOutOfBounds)
	}
	if filepath.IsAbs(relPath) {
		return "", "", fmt.Errorf("%w: absolute path %q forbidden", ErrPathOutOfBounds, relPath)
	}
	cleanRel := filepath.Clean(relPath)
	if cleanRel == ".." || strings.HasPrefix(cleanRel, ".."+string(filepath.Separator)) {
		return "", "", fmt.Errorf("%w: %q", ErrPathOutOfBounds, relPath)
	}
	joined := filepath.Join(e.root, cleanRel)

	checkPath := joined
	for {
		real, err := filepath.EvalSymlinks(checkPath)
		if err == nil {
			relCheck, relErr := filepath.Rel(e.root, real)
			if relErr != nil || relCheck == ".." || strings.HasPrefix(relCheck, ".."+string(filepath.Separator)) {
				return "", "", fmt.Errorf("%w: symlink escapes root (%q)", ErrPathOutOfBounds, relPath)
			}
			break
		}
		parent := filepath.Dir(checkPath)
		if parent == checkPath {
			return "", "", fmt.Errorf("%w: %q", ErrPathOutOfBounds, relPath)
		}
		checkPath = parent
	}
	return joined, filepath.ToSlash(cleanRel), nil
}

// ReadFile reads a workspace-relative file strictly inside WorkspaceRoot.
func (e *LocalWorkspaceExecutor) ReadFile(_ context.Context, relPath string) ([]byte, error) {
	absPath, _, err := e.resolveSafePath(relPath)
	if err != nil {
		return nil, err
	}
	return os.ReadFile(absPath)
}

// WriteFile writes a workspace-relative file strictly inside WorkspaceRoot, creating parent directories if needed.
func (e *LocalWorkspaceExecutor) WriteFile(_ context.Context, relPath string, data []byte, perm fs.FileMode) error {
	absPath, _, err := e.resolveSafePath(relPath)
	if err != nil {
		return err
	}
	if perm == 0 {
		perm = 0o644
	}
	if err := os.MkdirAll(filepath.Dir(absPath), 0o755); err != nil {
		return err
	}
	return os.WriteFile(absPath, data, perm)
}

// ListFiles returns sorted slash-normalized relative file paths under subPath, skipping VCS and cache directories.
func (e *LocalWorkspaceExecutor) ListFiles(_ context.Context, subPath string) ([]string, error) {
	searchRoot := e.root
	if subPath != "" && subPath != "." {
		absSub, _, err := e.resolveSafePath(subPath)
		if err != nil {
			return nil, err
		}
		searchRoot = absSub
	}
	skipDirs := map[string]bool{
		".git":          true,
		".venv":         true,
		"node_modules":  true,
		"vendor":        true,
		"runs":          true,
		"bin":           true,
		"__pycache__":   true,
		".pytest_cache": true,
		".cache":        true,
		".ar-cache":     true,
	}
	var files []string
	err := filepath.WalkDir(searchRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return nil
		}
		if d.IsDir() {
			if skipDirs[d.Name()] {
				return filepath.SkipDir
			}
			return nil
		}
		rel, relErr := filepath.Rel(e.root, path)
		if relErr != nil {
			return nil
		}
		files = append(files, filepath.ToSlash(rel))
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Strings(files)
	return files, nil
}

// Exec runs an explicit argv slice (never via shell) with optional isolated build/temp cache directories.
func (e *LocalWorkspaceExecutor) Exec(ctx context.Context, req contracts.ExecRequest) (contracts.ExecResult, error) {
	if len(req.Argv) == 0 || strings.TrimSpace(req.Argv[0]) == "" {
		return contracts.ExecResult{}, fmt.Errorf("empty argv")
	}
	workDir := e.root
	if req.WorkDir != "" && req.WorkDir != "." {
		absSub, _, err := e.resolveSafePath(req.WorkDir)
		if err != nil {
			return contracts.ExecResult{}, err
		}
		workDir = absSub
	}

	runCtx := ctx
	var cancel context.CancelFunc
	if req.Timeout > 0 {
		runCtx, cancel = context.WithTimeout(ctx, req.Timeout)
		defer cancel()
	}

	cacheBase := strings.TrimSpace(req.BuildCacheDir)
	if cacheBase == "" {
		cacheBase = e.buildCacheDir
	}
	envMap := make(map[string]string)
	envMap["PYTHONDONTWRITEBYTECODE"] = "1"
	if cacheBase != "" {
		goCache := filepath.Join(cacheBase, "gocache")
		tmpDir := filepath.Join(cacheBase, "tmp")
		pyCache := filepath.Join(cacheBase, "pycache")
		_ = os.MkdirAll(goCache, 0o755)
		_ = os.MkdirAll(tmpDir, 0o755)
		_ = os.MkdirAll(pyCache, 0o755)
		envMap["GOCACHE"] = goCache
		envMap["TMPDIR"] = tmpDir
		envMap["TEMP"] = tmpDir
		envMap["TMP"] = tmpDir
		envMap["PYTHONPYCACHEPREFIX"] = pyCache
	}
	for k, v := range req.Env {
		envMap[k] = v
	}

	started := time.Now()
	cmd := exec.CommandContext(runCtx, req.Argv[0], req.Argv[1:]...)
	cmd.Dir = workDir
	cmd.Env = mergeEnv(os.Environ(), envMap)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	err := cmd.Run()
	elapsed := time.Since(started).Milliseconds()
	exitCode := 0
	timedOut := errors.Is(runCtx.Err(), context.DeadlineExceeded)
	if err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			exitCode = exitErr.ExitCode()
		} else {
			exitCode = -1
		}
	}
	return contracts.ExecResult{
		Argv:       append([]string(nil), req.Argv...),
		ExitCode:   exitCode,
		Stdout:     stdout.String(),
		Stderr:     stderr.String(),
		TimedOut:   timedOut,
		DurationMS: elapsed,
	}, nil
}

func mergeEnv(base []string, overrides map[string]string) []string {
	if len(overrides) == 0 {
		return base
	}
	upperOverrides := make(map[string]string, len(overrides))
	for k, v := range overrides {
		upperOverrides[strings.ToUpper(k)] = k + "=" + v
	}
	out := make([]string, 0, len(base)+len(overrides))
	seen := make(map[string]bool, len(overrides))
	for _, entry := range base {
		eq := strings.IndexByte(entry, '=')
		if eq <= 0 {
			out = append(out, entry)
			continue
		}
		uk := strings.ToUpper(entry[:eq])
		if repl, ok := upperOverrides[uk]; ok {
			if !seen[uk] {
				out = append(out, repl)
				seen[uk] = true
			}
			continue
		}
		out = append(out, entry)
	}
	keys := make([]string, 0, len(upperOverrides))
	for uk := range upperOverrides {
		if !seen[uk] {
			keys = append(keys, uk)
		}
	}
	sort.Strings(keys)
	for _, uk := range keys {
		out = append(out, upperOverrides[uk])
	}
	return out
}
