// Package sandbox provides Tier-2 physical isolation via standard hardened Docker containers
// implementing contracts.WorkspaceExecutor so internal/aci swaps cleanly without host rewrites.
package sandbox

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

var (
	ErrDockerUnavailable  = errors.New("docker runtime unavailable; refusing silent downgrade to host")
	ErrInvalidDockerImage = errors.New("explicit ImageDigest or container image reference is required")
	ErrPathOutOfBounds    = errors.New("path escapes sandbox workspace root")
)

var forbiddenSecretEnvKeys = map[string]bool{
	"AR_EVAL_SECRETS_DIR":  true,
	"AR_LLM_API_KEY":       true,
	"OPENAI_API_KEY":       true,
	"GEMINI_API_KEY":       true,
	"ANTHROPIC_API_KEY":    true,
	"GITHUB_TOKEN":         true,
	"GH_TOKEN":             true,
	"AWS_SECRET_ACCESS_KEY": true,
}

// MountSpec configures an additional bind mount into the container.
type MountSpec struct {
	HostPath      string
	ContainerPath string
	ReadOnly      bool
}

// CommandRunner executes a container CLI command and enables deterministic unit tests.
type CommandRunner interface {
	Run(ctx context.Context, bin string, args []string, timeout time.Duration) (exitCode int, stdout, stderr string, timedOut bool, durationMS int64, err error)
}

// DockerConfig configures a hardened Docker container WorkspaceExecutor.
type DockerConfig struct {
	WorkspaceRoot string
	BuildCacheDir string
	ImageDigest   string
	User          string
	CPUs          string
	Memory        string
	PIDsLimit     int
	ExtraMounts   []MountSpec
	DockerBin     string
	Runner        CommandRunner
}

// DockerWorkspaceExecutor implements contracts.WorkspaceExecutor against a hardened
// non-root, --network=none, --read-only Docker runtime.
type DockerWorkspaceExecutor struct {
	cfg      DockerConfig
	wsRoot   string
	cacheDir string
	runner   CommandRunner
}

var _ contracts.WorkspaceExecutor = (*DockerWorkspaceExecutor)(nil)

// NewDockerWorkspaceExecutor validates DockerConfig and constructs a hardened executor.
func NewDockerWorkspaceExecutor(cfg DockerConfig) (*DockerWorkspaceExecutor, error) {
	if strings.TrimSpace(cfg.WorkspaceRoot) == "" {
		return nil, fmt.Errorf("workspace root is required")
	}
	if strings.TrimSpace(cfg.ImageDigest) == "" {
		return nil, ErrInvalidDockerImage
	}
	absWS, err := filepath.Abs(cfg.WorkspaceRoot)
	if err != nil {
		return nil, err
	}
	realWS, err := filepath.EvalSymlinks(absWS)
	if err != nil {
		return nil, fmt.Errorf("resolve workspace root: %w", err)
	}
	var absCache string
	if strings.TrimSpace(cfg.BuildCacheDir) != "" {
		absCache, err = filepath.Abs(cfg.BuildCacheDir)
		if err != nil {
			return nil, fmt.Errorf("resolve build cache dir: %w", err)
		}
	}
	if strings.TrimSpace(cfg.User) == "" {
		cfg.User = "65532:65532"
	}
	if strings.TrimSpace(cfg.CPUs) == "" {
		cfg.CPUs = "2"
	}
	if strings.TrimSpace(cfg.Memory) == "" {
		cfg.Memory = "2g"
	}
	if cfg.PIDsLimit <= 0 {
		cfg.PIDsLimit = 256
	}
	if strings.TrimSpace(cfg.DockerBin) == "" {
		cfg.DockerBin = "docker"
	}
	return &DockerWorkspaceExecutor{
		cfg:      cfg,
		wsRoot:   realWS,
		cacheDir: absCache,
		runner:   cfg.Runner,
	}, nil
}

// WorkspaceRoot returns the canonical resolved workspace root.
func (e *DockerWorkspaceExecutor) WorkspaceRoot() string {
	return e.wsRoot
}

// BuildDockerArgs builds the hardened `docker run` argument vector for req without spawning anything.
func (e *DockerWorkspaceExecutor) BuildDockerArgs(req contracts.ExecRequest) ([]string, error) {
	if len(req.Argv) == 0 || strings.TrimSpace(req.Argv[0]) == "" {
		return nil, fmt.Errorf("empty command argv")
	}

	containerWorkDir := "/workspace"
	if wd := strings.TrimSpace(req.WorkDir); wd != "" && wd != "." {
		_, slashRel, err := e.resolveSafePath(wd)
		if err != nil {
			return nil, err
		}
		containerWorkDir = "/workspace/" + slashRel
	}

	cacheHost := e.cacheDir
	if strings.TrimSpace(req.BuildCacheDir) != "" {
		absCache, err := filepath.Abs(req.BuildCacheDir)
		if err != nil {
			return nil, fmt.Errorf("resolve req.BuildCacheDir: %w", err)
		}
		cacheHost = absCache
	}

	args := []string{
		"run", "--rm",
		"--network=none",
		"--read-only",
		"--cap-drop=ALL",
		"--security-opt=no-new-privileges",
		"--user", e.cfg.User,
		"--cpus", e.cfg.CPUs,
		"--memory", e.cfg.Memory,
		"--pids-limit", fmt.Sprintf("%d", e.cfg.PIDsLimit),
		"--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
		"-v", e.wsRoot + ":/workspace:rw",
	}

	if cacheHost != "" {
		if err := os.MkdirAll(cacheHost, 0o755); err != nil {
			return nil, fmt.Errorf("create build cache dir: %w", err)
		}
		args = append(args, "-v", cacheHost+":/cache:rw")
	} else {
		args = append(args, "--tmpfs", "/cache:rw,nosuid,size=256m")
	}

	for _, m := range e.cfg.ExtraMounts {
		if strings.TrimSpace(m.HostPath) == "" || strings.TrimSpace(m.ContainerPath) == "" {
			continue
		}
		mode := "rw"
		if m.ReadOnly {
			mode = "ro"
		}
		args = append(args, "-v", fmt.Sprintf("%s:%s:%s", m.HostPath, m.ContainerPath, mode))
	}

	args = append(args,
		"-w", containerWorkDir,
		"-e", "HOME=/cache/home",
		"-e", "TMPDIR=/cache/tmp",
		"-e", "GOCACHE=/cache/go-build",
		"-e", "PYTHONPYCACHEPREFIX=/cache/pycache",
		"-e", "PYTHONDONTWRITEBYTECODE=1",
	)

	if len(req.Env) > 0 {
		keys := make([]string, 0, len(req.Env))
		for k := range req.Env {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			if isForbiddenSecretEnv(k) {
				continue
			}
			args = append(args, "-e", k+"="+req.Env[k])
		}
	}

	args = append(args, e.cfg.ImageDigest)
	args = append(args, req.Argv...)
	return args, nil
}

func isForbiddenSecretEnv(key string) bool {
	up := strings.ToUpper(strings.TrimSpace(key))
	return forbiddenSecretEnvKeys[up]
}

// Exec runs req inside the hardened Docker container; refuses silent downgrade if docker is absent.
func (e *DockerWorkspaceExecutor) Exec(ctx context.Context, req contracts.ExecRequest) (contracts.ExecResult, error) {
	args, err := e.BuildDockerArgs(req)
	if err != nil {
		return contracts.ExecResult{}, err
	}
	timeout := req.Timeout
	if timeout <= 0 {
		timeout = 60 * time.Second
	}

	if e.runner != nil {
		code, out, errOut, timedOut, dur, runErr := e.runner.Run(ctx, e.cfg.DockerBin, args, timeout)
		return contracts.ExecResult{
			Argv:       append([]string(nil), req.Argv...),
			ExitCode:   code,
			Stdout:     out,
			Stderr:     errOut,
			TimedOut:   timedOut,
			DurationMS: dur,
		}, runErr
	}

	if _, lookErr := exec.LookPath(e.cfg.DockerBin); lookErr != nil {
		return contracts.ExecResult{}, fmt.Errorf("%w: %s not found in PATH", ErrDockerUnavailable, e.cfg.DockerBin)
	}

	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	started := time.Now()
	cmd := exec.CommandContext(runCtx, e.cfg.DockerBin, args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	runErr := cmd.Run()
	elapsed := time.Since(started).Milliseconds()
	exitCode := 0
	timedOut := errors.Is(runCtx.Err(), context.DeadlineExceeded)
	if runErr != nil {
		var exitErr *exec.ExitError
		if errors.As(runErr, &exitErr) {
			exitCode = exitErr.ExitCode()
		} else {
			return contracts.ExecResult{}, fmt.Errorf("docker run failed: %w (%s)", runErr, strings.TrimSpace(stderr.String()))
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

func (e *DockerWorkspaceExecutor) resolveSafePath(relPath string) (string, string, error) {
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
	joined := filepath.Join(e.wsRoot, cleanRel)

	checkPath := joined
	for {
		real, err := filepath.EvalSymlinks(checkPath)
		if err == nil {
			relCheck, relErr := filepath.Rel(e.wsRoot, real)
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
func (e *DockerWorkspaceExecutor) ReadFile(_ context.Context, relPath string) ([]byte, error) {
	absPath, _, err := e.resolveSafePath(relPath)
	if err != nil {
		return nil, err
	}
	return os.ReadFile(absPath)
}

// WriteFile writes a workspace-relative file strictly inside WorkspaceRoot.
func (e *DockerWorkspaceExecutor) WriteFile(_ context.Context, relPath string, data []byte, perm fs.FileMode) error {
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

// ListFiles returns sorted workspace-relative paths under subPath.
func (e *DockerWorkspaceExecutor) ListFiles(_ context.Context, subPath string) ([]string, error) {
	searchRoot := e.wsRoot
	if subPath != "" && subPath != "." {
		absSub, _, err := e.resolveSafePath(subPath)
		if err != nil {
			return nil, err
		}
		searchRoot = absSub
	}
	skipDirs := map[string]bool{".git": true, ".venv": true, "node_modules": true, "runs": true, "bin": true}
	var out []string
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
		rel, _ := filepath.Rel(e.wsRoot, path)
		out = append(out, filepath.ToSlash(rel))
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Strings(out)
	return out, nil
}
