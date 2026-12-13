package sweflow

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

const (
	envWorkerRequestFile = "AR_SWE_REQUEST_FILE"
	envWorkerWorkdir     = "AR_SWE_WORKDIR"
)

// CommandWorker executes an external host coding CLI (e.g. codex, claude, ar-solve, or a custom script)
// via explicit argv without shell interpolation. It serializes WorkerRequest JSON to a temporary file
// exposed via AR_SWE_REQUEST_FILE, sets AR_SWE_WORKDIR, optionally isolates execution inside a
// temporary detached git worktree, and detects modified files via `git status --porcelain`.
type CommandWorker struct {
	RepoRoot    string
	Argv        []string
	UseWorktree bool
	Timeout     time.Duration
}

// Execute runs the configured external worker CLI and returns authoritatively detected git modifications.
func (w *CommandWorker) Execute(ctx context.Context, req WorkerRequest) (WorkerResult, error) {
	if err := ctx.Err(); err != nil {
		return WorkerResult{}, err
	}
	if strings.TrimSpace(w.RepoRoot) == "" {
		return WorkerResult{}, errors.New("CommandWorker RepoRoot is required")
	}
	if len(w.Argv) == 0 || strings.TrimSpace(w.Argv[0]) == "" {
		return WorkerResult{}, errors.New("CommandWorker Argv must contain an executable command")
	}

	absRepo, err := filepath.Abs(strings.TrimSpace(w.RepoRoot))
	if err != nil {
		return WorkerResult{}, fmt.Errorf("resolve RepoRoot: %w", err)
	}

	timeout := w.Timeout
	if timeout <= 0 {
		timeout = 5 * time.Minute
	}
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	execDir := absRepo
	if w.UseWorktree {
		wtDir, cleanupWT, err := createDetachedWorktree(runCtx, absRepo)
		if err != nil {
			return WorkerResult{}, err
		}
		defer cleanupWT()
		execDir = wtDir
	}

	reqPath, cleanupReq, err := writeTempRequestFile(req)
	if err != nil {
		return WorkerResult{}, err
	}
	defer cleanupReq()

	cmd := exec.CommandContext(runCtx, w.Argv[0], w.Argv[1:]...)
	cmd.Dir = execDir
	cmd.Env = buildWorkerEnv(os.Environ(), reqPath, execDir)

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	runErr := cmd.Run()
	if ctxErr := runCtx.Err(); ctxErr != nil {
		detail := firstNonEmptyLines(stderr.String()+"\n"+stdout.String(), 3, 280)
		if detail != "" {
			return WorkerResult{}, fmt.Errorf("worker command %q cancelled or timed out: %w (%s)", w.Argv[0], ctxErr, detail)
		}
		return WorkerResult{}, fmt.Errorf("worker command %q cancelled or timed out: %w", w.Argv[0], ctxErr)
	}
	if runErr != nil {
		detail := firstNonEmptyLines(stderr.String()+"\n"+stdout.String(), 3, 280)
		if detail != "" {
			return WorkerResult{}, fmt.Errorf("worker command %q failed: %w (%s)", w.Argv[0], runErr, detail)
		}
		return WorkerResult{}, fmt.Errorf("worker command %q failed: %w", w.Argv[0], runErr)
	}

	modified, err := gitStatusModifiedFiles(runCtx, execDir)
	if err != nil {
		return WorkerResult{}, fmt.Errorf("inspect git modified files: %w", err)
	}

	result := WorkerResult{
		ModifiedFiles: modified,
	}
	parseWorkerStdoutMetadata(stdout.String(), &result)
	if strings.TrimSpace(result.PatchSummary) == "" {
		result.PatchSummary = firstNonEmptyLines(stdout.String(), 3, 280)
	}
	if strings.TrimSpace(result.PatchSummary) == "" {
		result.PatchSummary = fmt.Sprintf("command worker %s completed (%d modified file(s))", filepath.Base(w.Argv[0]), len(modified))
	}
	return result, nil
}

// LoadCheckpoints loads durable FSM checkpoints from <dispatchDir>/checkpoint.json for replay or resume.
func LoadCheckpoints(dispatchDir string) ([]Checkpoint, error) {
	if strings.TrimSpace(dispatchDir) == "" {
		return nil, errors.New("dispatchDir is required")
	}
	raw, err := os.ReadFile(filepath.Join(dispatchDir, "checkpoint.json"))
	if err != nil {
		return nil, fmt.Errorf("read checkpoint.json: %w", err)
	}
	var checkpoints []Checkpoint
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &checkpoints); err != nil {
		return nil, fmt.Errorf("parse checkpoint.json: %w", err)
	}
	if checkpoints == nil {
		checkpoints = []Checkpoint{}
	}
	return checkpoints, nil
}

// LastStage returns the most recent stage recorded in checkpoints, or "" when empty.
func LastStage(checkpoints []Checkpoint) Stage {
	if len(checkpoints) == 0 {
		return ""
	}
	return checkpoints[len(checkpoints)-1].Stage
}

func createDetachedWorktree(ctx context.Context, absRepo string) (string, func(), error) {
	wtParent, err := os.MkdirTemp("", "ar-swe-wt-*")
	if err != nil {
		return "", nil, fmt.Errorf("create worktree temp dir: %w", err)
	}
	wtDir := filepath.Join(wtParent, "worktree")
	cmd := exec.CommandContext(ctx, "git", "-C", absRepo, "worktree", "add", "--detach", wtDir, "HEAD")
	out, err := cmd.CombinedOutput()
	if err != nil {
		_ = os.RemoveAll(wtParent)
		return "", nil, fmt.Errorf("git worktree add failed: %w (%s)", err, firstNonEmptyLines(string(out), 3, 280))
	}

	cleanup := func() {
		cleanCtx, cleanCancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cleanCancel()
		rmCmd := exec.CommandContext(cleanCtx, "git", "-C", absRepo, "worktree", "remove", "--force", wtDir)
		_ = rmCmd.Run()
		pruneCmd := exec.CommandContext(cleanCtx, "git", "-C", absRepo, "worktree", "prune")
		_ = pruneCmd.Run()
		_ = os.RemoveAll(wtParent)
	}
	return wtDir, cleanup, nil
}

func writeTempRequestFile(req WorkerRequest) (string, func(), error) {
	raw, err := json.MarshalIndent(req, "", "  ")
	if err != nil {
		return "", nil, fmt.Errorf("marshal WorkerRequest: %w", err)
	}
	f, err := os.CreateTemp("", "ar-swe-request-*.json")
	if err != nil {
		return "", nil, fmt.Errorf("create WorkerRequest temp file: %w", err)
	}
	path := f.Name()
	if _, err := f.Write(append(raw, '\n')); err != nil {
		_ = f.Close()
		_ = os.Remove(path)
		return "", nil, fmt.Errorf("write WorkerRequest temp file: %w", err)
	}
	if err := f.Close(); err != nil {
		_ = os.Remove(path)
		return "", nil, fmt.Errorf("close WorkerRequest temp file: %w", err)
	}
	return path, func() { _ = os.Remove(path) }, nil
}

func buildWorkerEnv(baseEnv []string, reqPath, workDir string) []string {
	reqPrefix := envWorkerRequestFile + "="
	dirPrefix := envWorkerWorkdir + "="
	out := make([]string, 0, len(baseEnv)+2)
	for _, entry := range baseEnv {
		if strings.HasPrefix(entry, reqPrefix) || strings.HasPrefix(entry, dirPrefix) {
			continue
		}
		out = append(out, entry)
	}
	out = append(out, reqPrefix+reqPath, dirPrefix+workDir)
	return out
}

func gitStatusModifiedFiles(ctx context.Context, dir string) ([]string, error) {
	cmd := exec.CommandContext(ctx, "git", "-C", dir, "status", "--porcelain", "-uall", "-z")
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("git status --porcelain failed: %w (%s)", err, firstNonEmptyLines(stderr.String(), 3, 280))
	}

	entries := bytes.Split(stdout.Bytes(), []byte{0})
	seen := make(map[string]bool)
	var files []string
	for i := 0; i < len(entries); i++ {
		entry := string(entries[i])
		if len(entry) < 4 {
			continue
		}
		xy := entry[:2]
		rel := strings.TrimPrefix(filepath.ToSlash(entry[3:]), "./")
		if xy[0] == 'R' || xy[0] == 'C' || xy[1] == 'R' || xy[1] == 'C' {
			// In `git status --porcelain -z`, rename/copy emits destination path followed by original path.
			i++
		}
		if rel == "" || seen[rel] {
			continue
		}
		seen[rel] = true
		files = append(files, rel)
	}
	sort.Strings(files)
	return files, nil
}

func parseWorkerStdoutMetadata(raw string, dst *WorkerResult) {
	trimmed := strings.TrimSpace(raw)
	if !strings.HasPrefix(trimmed, "{") || !strings.HasSuffix(trimmed, "}") {
		return
	}
	var meta struct {
		PatchSummary      string `json:"patch_summary"`
		FallbackTriggered bool   `json:"fallback_triggered"`
		FallbackModel     string `json:"fallback_model"`
	}
	if err := json.Unmarshal([]byte(trimmed), &meta); err != nil {
		return
	}
	if strings.TrimSpace(meta.PatchSummary) != "" {
		dst.PatchSummary = strings.TrimSpace(meta.PatchSummary)
	}
	dst.FallbackTriggered = meta.FallbackTriggered
	dst.FallbackModel = strings.TrimSpace(meta.FallbackModel)
}
