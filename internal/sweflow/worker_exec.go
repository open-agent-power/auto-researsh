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
	RepoRoot            string
	Argv                []string
	UseWorktree         bool
	Timeout             time.Duration
	PatchOutputPath     string
	DeliveryBranch      string
	KeepBranchOnChanges bool
	ImmutableCheck      *ImmutableSnapshot
}

// ValidateDeliveryBranchName ensures a delivery branch is safe and never targets main/master/HEAD.
func ValidateDeliveryBranchName(branch string) error {
	b := strings.TrimSpace(branch)
	if b == "" {
		return errors.New("delivery branch name is empty")
	}
	lower := strings.ToLower(b)
	if lower == "main" || lower == "master" || lower == "head" {
		return fmt.Errorf("delivery branch %q is protected and forbidden", b)
	}
	if strings.HasPrefix(b, "-") || strings.HasPrefix(b, "/") || strings.HasSuffix(b, "/") || strings.HasSuffix(b, ".") || strings.HasSuffix(b, ".lock") {
		return fmt.Errorf("unsafe delivery branch name %q", b)
	}
	if strings.Contains(b, "..") || strings.Contains(b, "@{") || strings.Contains(b, "//") {
		return fmt.Errorf("unsafe delivery branch name %q", b)
	}
	if strings.ContainsAny(b, " \t\r\n~^:?*[\\") {
		return fmt.Errorf("unsafe characters in delivery branch name %q", b)
	}
	return nil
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

	deliveryBranch := strings.TrimSpace(w.DeliveryBranch)
	if w.KeepBranchOnChanges && deliveryBranch != "" {
		if err := ValidateDeliveryBranchName(deliveryBranch); err != nil {
			return WorkerResult{}, err
		}
		if !w.UseWorktree {
			return WorkerResult{}, errors.New("KeepBranchOnChanges requires UseWorktree to avoid mutating the active branch")
		}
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

	if w.KeepBranchOnChanges && deliveryBranch != "" {
		if curBranch := gitCurrentBranch(runCtx, absRepo); curBranch != "" && curBranch == deliveryBranch {
			return WorkerResult{}, fmt.Errorf("delivery branch %q matches currently checked-out branch", deliveryBranch)
		}
	}

	execDir := absRepo
	if w.UseWorktree {
		wtDir, cleanupWT, err := createDetachedWorktree(runCtx, absRepo)
		if err != nil {
			return WorkerResult{}, err
		}
		defer cleanupWT()
		execDir = wtDir
	}

	execImmutableSnap := w.ImmutableCheck
	if w.UseWorktree && w.ImmutableCheck != nil && len(w.ImmutableCheck.Paths) > 0 {
		wtSnap, err := CaptureImmutableSnapshot(execDir, w.ImmutableCheck.Paths)
		if err != nil {
			return WorkerResult{}, fmt.Errorf("capture worktree immutable snapshot: %w", err)
		}
		execImmutableSnap = &wtSnap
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

	if execImmutableSnap != nil {
		if err := VerifyImmutableSnapshot(execDir, *execImmutableSnap); err != nil {
			return WorkerResult{}, err
		}
	}

	modified, untracked, err := gitStatusDetails(runCtx, execDir)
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

	if len(modified) > 0 {
		if patchOut := strings.TrimSpace(w.PatchOutputPath); patchOut != "" {
			nBytes, err := exportUnifiedPatch(runCtx, execDir, untracked, w.UseWorktree, patchOut)
			if err != nil {
				return WorkerResult{}, fmt.Errorf("export unified patch: %w", err)
			}
			result.PatchPath = patchOut
			result.PatchBytes = nBytes
		}
		if w.KeepBranchOnChanges && deliveryBranch != "" {
			commitMsg := fmt.Sprintf("sweflow(%s): %s [attempt %d]", req.WorkItem.ID, req.WorkItem.Title, req.Attempt)
			if err := commitWorktreeToDeliveryBranch(runCtx, execDir, deliveryBranch, commitMsg); err != nil {
				return WorkerResult{}, fmt.Errorf("commit delivery branch %q: %w", deliveryBranch, err)
			}
			result.DeliveryBranch = deliveryBranch
		}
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

func gitStatusDetails(ctx context.Context, dir string) ([]string, []string, error) {
	cmd := exec.CommandContext(ctx, "git", "-C", dir, "status", "--porcelain", "-uall", "-z")
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return nil, nil, fmt.Errorf("git status --porcelain failed: %w (%s)", err, firstNonEmptyLines(stderr.String(), 3, 280))
	}

	entries := bytes.Split(stdout.Bytes(), []byte{0})
	seen := make(map[string]bool)
	seenUntracked := make(map[string]bool)
	var files []string
	var untracked []string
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
		if rel == "" {
			continue
		}
		if !seen[rel] {
			seen[rel] = true
			files = append(files, rel)
		}
		if xy == "??" && !seenUntracked[rel] {
			seenUntracked[rel] = true
			untracked = append(untracked, rel)
		}
	}
	sort.Strings(files)
	sort.Strings(untracked)
	return files, untracked, nil
}

func gitCurrentBranch(ctx context.Context, repoDir string) string {
	cmd := exec.CommandContext(ctx, "git", "-C", repoDir, "branch", "--show-current")
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func exportUnifiedPatch(ctx context.Context, execDir string, untracked []string, isolatedWorktree bool, outputPath string) (int, error) {
	if len(untracked) > 0 {
		addArgs := append([]string{"-C", execDir, "add", "-N", "--"}, untracked...)
		addCmd := exec.CommandContext(ctx, "git", addArgs...)
		if out, err := addCmd.CombinedOutput(); err != nil {
			return 0, fmt.Errorf("git add -N failed: %w (%s)", err, firstNonEmptyLines(string(out), 3, 280))
		}
		if !isolatedWorktree {
			defer func() {
				resetArgs := append([]string{"-C", execDir, "reset", "-q", "--"}, untracked...)
				_ = exec.CommandContext(ctx, "git", resetArgs...).Run()
			}()
		}
	}

	diffCmd := exec.CommandContext(ctx, "git", "-C", execDir, "diff", "--binary", "HEAD")
	var stdout, stderr bytes.Buffer
	diffCmd.Stdout = &stdout
	diffCmd.Stderr = &stderr
	if err := diffCmd.Run(); err != nil {
		return 0, fmt.Errorf("git diff --binary HEAD failed: %w (%s)", err, firstNonEmptyLines(stderr.String(), 3, 280))
	}

	patchBytes := stdout.Bytes()
	if err := os.MkdirAll(filepath.Dir(outputPath), 0o755); err != nil {
		return 0, fmt.Errorf("create patch output directory: %w", err)
	}
	if err := os.WriteFile(outputPath, patchBytes, 0o644); err != nil {
		return 0, fmt.Errorf("write patch file: %w", err)
	}
	return len(patchBytes), nil
}

func commitWorktreeToDeliveryBranch(ctx context.Context, worktreeDir, branch, commitMsg string) error {
	checkoutCmd := exec.CommandContext(ctx, "git", "-C", worktreeDir, "checkout", "-B", branch)
	if out, err := checkoutCmd.CombinedOutput(); err != nil {
		return fmt.Errorf("git checkout -B %s failed: %w (%s)", branch, err, firstNonEmptyLines(string(out), 3, 280))
	}
	addCmd := exec.CommandContext(ctx, "git", "-C", worktreeDir, "add", "-A")
	if out, err := addCmd.CombinedOutput(); err != nil {
		return fmt.Errorf("git add -A failed: %w (%s)", err, firstNonEmptyLines(string(out), 3, 280))
	}
	commitCmd := exec.CommandContext(
		ctx,
		"git", "-C", worktreeDir,
		"-c", "user.name=ar-swe",
		"-c", "user.email=ar-swe@local",
		"commit", "-m", commitMsg,
	)
	if out, err := commitCmd.CombinedOutput(); err != nil {
		return fmt.Errorf("git commit failed: %w (%s)", err, firstNonEmptyLines(string(out), 3, 280))
	}
	return nil
}

func parseWorkerStdoutMetadata(raw string, dst *WorkerResult) {
	candidates := []string{strings.TrimSpace(raw)}
	lines := strings.Split(strings.ReplaceAll(raw, "\r\n", "\n"), "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		ln := strings.TrimSpace(lines[i])
		if ln != "" {
			if ln != candidates[0] {
				candidates = append(candidates, ln)
			}
			break
		}
	}

	var meta struct {
		PatchSummary      string `json:"patch_summary"`
		FallbackTriggered bool   `json:"fallback_triggered"`
		FallbackModel     string `json:"fallback_model"`
		ModelID           string `json:"model_id"`
		InputTokens       int    `json:"input_tokens"`
		CachedInputTokens int    `json:"cached_input_tokens"`
		OutputTokens      int    `json:"output_tokens"`
	}
	for _, candidate := range candidates {
		if !strings.HasPrefix(candidate, "{") || !strings.HasSuffix(candidate, "}") {
			continue
		}
		if err := json.Unmarshal([]byte(candidate), &meta); err != nil {
			continue
		}
		if strings.TrimSpace(meta.PatchSummary) != "" {
			dst.PatchSummary = strings.TrimSpace(meta.PatchSummary)
		}
		dst.FallbackTriggered = meta.FallbackTriggered
		dst.FallbackModel = strings.TrimSpace(meta.FallbackModel)
		dst.ModelID = strings.TrimSpace(meta.ModelID)
		if meta.InputTokens > 0 {
			dst.InputTokens = meta.InputTokens
		}
		if meta.CachedInputTokens > 0 {
			dst.CachedInputTokens = meta.CachedInputTokens
		}
		if meta.OutputTokens > 0 {
			dst.OutputTokens = meta.OutputTokens
		}
		return
	}
}
