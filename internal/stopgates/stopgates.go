package stopgates

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// GateID identifies one of the three mandatory code-level hard stop gates.
type GateID string

const (
	GateNoTestWeakening   GateID = "SG1_NO_TEST_WEAKENING"
	GateOwnedPathsOnly    GateID = "SG2_OWNED_PATHS_ONLY"
	GateMaxUnverifiedDiff GateID = "SG3_MAX_UNVERIFIED_DIFF"
)

// Violation describes a blocked edit or workspace mutation.
type Violation struct {
	Gate   GateID `json:"gate"`
	Path   string `json:"path"`
	Detail string `json:"detail"`
}

// Config configures thresholds and owned paths for the 3 hard stop gates.
type Config struct {
	OwnedPaths             []string `json:"owned_paths"`
	MaxUnverifiedLines     int      `json:"max_unverified_lines"`
	AllowTestModifications bool     `json:"allow_test_modifications"`
}

// FileChange captures a proposed or observed diff on a single relative path.
type FileChange struct {
	Path        string `json:"path"`
	AddedText   string `json:"added_text"`
	RemovedText string `json:"removed_text"`
}

var (
	skipRe   = regexp.MustCompile(`(?i)(@pytest\.mark\.skip|@unittest\.skip|unittest\.SkipTest|\bt\.Skip\b|\bt\.Skipf\b|\.skip\s*\(|xit\s*\(|xdescribe\s*\()`)
	assertRe = regexp.MustCompile(`(?i)(\bassert\b|self\.assert|\bt\.Fatal|\bt\.Error|\brequire\.|\bexpect\s*\()`)
)

func isTestFile(relPath string) bool {
	p := strings.ToLower(filepath.ToSlash(relPath))
	base := filepath.Base(p)
	return strings.HasPrefix(base, "test_") ||
		strings.HasSuffix(base, "_test.go") ||
		strings.HasSuffix(base, ".test.ts") ||
		strings.HasSuffix(base, ".spec.ts") ||
		strings.Contains(p, "/tests/") ||
		strings.HasPrefix(p, "tests/")
}

func pathOwned(relPath string, owned []string) bool {
	slashRel := filepath.ToSlash(filepath.Clean(relPath))
	for _, raw := range owned {
		p := strings.TrimSuffix(filepath.ToSlash(filepath.Clean(raw)), "/")
		if p == "." || p == "" {
			return true
		}
		if slashRel == p || strings.HasPrefix(slashRel, p+"/") {
			return true
		}
	}
	return false
}

func nonEmptyLines(s string) int {
	n := 0
	for _, line := range strings.Split(strings.ReplaceAll(s, "\r\n", "\n"), "\n") {
		if strings.TrimSpace(line) != "" {
			n++
		}
	}
	return n
}

// Evaluate checks all three hard stop gates against a batch of changes.
// Any returned violation MUST block progression and be logged to the event store.
func Evaluate(cfg Config, changes []FileChange, st store.Store, runID string) []Violation {
	var violations []Violation
	totalChanged := 0

	for _, ch := range changes {
		slashPath := filepath.ToSlash(filepath.Clean(ch.Path))
		totalChanged += nonEmptyLines(ch.AddedText) + nonEmptyLines(ch.RemovedText)

		// SG2: owned_paths enforcement
		if !pathOwned(slashPath, cfg.OwnedPaths) {
			violations = append(violations, Violation{
				Gate:   GateOwnedPathsOnly,
				Path:   slashPath,
				Detail: fmt.Sprintf("path %q is outside owned_paths %v", slashPath, cfg.OwnedPaths),
			})
		}

		// SG1: no test weakening (deleting assertions or injecting skips in test files)
		if isTestFile(slashPath) && !cfg.AllowTestModifications {
			if skipRe.MatchString(ch.AddedText) {
				violations = append(violations, Violation{
					Gate:   GateNoTestWeakening,
					Path:   slashPath,
					Detail: "skip marker injected into test file",
				})
			}
			removedAsserts := len(assertRe.FindAllString(ch.RemovedText, -1))
			addedAsserts := len(assertRe.FindAllString(ch.AddedText, -1))
			if removedAsserts > addedAsserts {
				violations = append(violations, Violation{
					Gate:   GateNoTestWeakening,
					Path:   slashPath,
					Detail: fmt.Sprintf("test assertions reduced (removed=%d, added=%d)", removedAsserts, addedAsserts),
				})
			}
		}
	}

	// SG3: oversized unverified diff cap
	if cfg.MaxUnverifiedLines > 0 && totalChanged > cfg.MaxUnverifiedLines {
		violations = append(violations, Violation{
			Gate:   GateMaxUnverifiedDiff,
			Path:   "<batch>",
			Detail: fmt.Sprintf("unverified diff size %d lines exceeds max %d", totalChanged, cfg.MaxUnverifiedLines),
		})
	}

	if st != nil && len(violations) > 0 {
		_, _ = st.AppendEvent(runID, "stop_gate_blocked", map[string]any{
			"violation_count": len(violations),
			"violations":      violations,
		})
	}
	return violations
}

// ResetTracker enforces bounded repair rounds and triggers HARD_RESET without resetting cumulative budget.
type ResetTracker struct {
	Threshold       int
	ConsecutiveFail int
	TotalResets     int
	FailureHistory  []string
}

// NewResetTracker creates a tracker with threshold >= 1.
func NewResetTracker(threshold int) *ResetTracker {
	if threshold < 1 {
		threshold = 1
	}
	return &ResetTracker{Threshold: threshold}
}

// RecordFailure records a failed repair attempt and returns true when HARD_RESET must trigger.
func (r *ResetTracker) RecordFailure(summary string) bool {
	r.ConsecutiveFail++
	if s := strings.TrimSpace(summary); s != "" {
		r.FailureHistory = append(r.FailureHistory, s)
	}
	return r.ConsecutiveFail >= r.Threshold
}

// RecordSuccess resets only the consecutive failure counter.
func (r *ResetTracker) RecordSuccess() {
	r.ConsecutiveFail = 0
}

// ResetReceipt records a clean workspace reset and the distilled failure summary for the next PLAN stage.
type ResetReceipt struct {
	BaseRef          string   `json:"base_ref"`
	ResetCount       int      `json:"reset_count"`
	DistilledSummary []string `json:"distilled_summary"`
}

// ExecuteHardReset runs `git reset --hard <baseRef>` and `git clean -fdx` (preserving read-only dependency
// cache directories), logs the reset event, clears consecutive failure count, and preserves cumulative budget untouched.
func (r *ResetTracker) ExecuteHardReset(ctx context.Context, repoDir, baseRef, runID string, st store.Store) (ResetReceipt, error) {
	if baseRef == "" {
		baseRef = "HEAD"
	}
	cleanArgs := []string{
		"-c", "core.autocrlf=false",
		"clean", "-fdx",
		"-e", ".venv",
		"-e", "node_modules",
		"-e", "vendor",
		"-e", ".cache",
		"-e", ".ar-cache",
	}
	for _, args := range [][]string{
		{"-c", "core.autocrlf=false", "reset", "--hard", baseRef},
		cleanArgs,
	} {
		cmd := exec.CommandContext(ctx, "git", args...)
		cmd.Dir = repoDir
		if out, err := cmd.CombinedOutput(); err != nil {
			return ResetReceipt{}, fmt.Errorf("git %s failed: %w (%s)", strings.Join(args, " "), err, string(out))
		}
	}
	r.TotalResets++
	r.ConsecutiveFail = 0
	summary := append([]string(nil), r.FailureHistory...)
	receipt := ResetReceipt{
		BaseRef:          baseRef,
		ResetCount:       r.TotalResets,
		DistilledSummary: summary,
	}
	if st != nil {
		_, _ = st.AppendEvent(runID, "hard_reset", map[string]any{
			"base_ref":          baseRef,
			"reset_count":       r.TotalResets,
			"distilled_summary": summary,
		})
	}
	return receipt, nil
}

// InspectWorkspaceChanges collects staged, unstaged, and untracked file mutations against baseRef
// so Evaluate can audit a live Git worktree before patch export.
func InspectWorkspaceChanges(ctx context.Context, repoDir, baseRef string) ([]FileChange, error) {
	if baseRef == "" {
		baseRef = "HEAD"
	}
	diffCmd := exec.CommandContext(ctx, "git", "-c", "core.autocrlf=false", "diff", "--no-color", "-U0", baseRef, "--")
	diffCmd.Dir = repoDir
	diffOut, err := diffCmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("git diff %s failed: %w (%s)", baseRef, err, string(diffOut))
	}

	byPath := make(map[string]*FileChange)
	var order []string
	ensure := func(p string) *FileChange {
		slash := filepath.ToSlash(filepath.Clean(p))
		if existing, ok := byPath[slash]; ok {
			return existing
		}
		ch := &FileChange{Path: slash}
		byPath[slash] = ch
		order = append(order, slash)
		return ch
	}

	var cur *FileChange
	for _, line := range strings.Split(strings.ReplaceAll(string(diffOut), "\r\n", "\n"), "\n") {
		switch {
		case strings.HasPrefix(line, "+++ b/"):
			cur = ensure(strings.TrimPrefix(line, "+++ b/"))
		case strings.HasPrefix(line, "--- a/"):
			p := strings.TrimPrefix(line, "--- a/")
			if p != "/dev/null" {
				cur = ensure(p)
			}
		case strings.HasPrefix(line, "+") && !strings.HasPrefix(line, "+++"):
			if cur != nil {
				cur.AddedText += line[1:] + "\n"
			}
		case strings.HasPrefix(line, "-") && !strings.HasPrefix(line, "---"):
			if cur != nil {
				cur.RemovedText += line[1:] + "\n"
			}
		}
	}

	untrackedCmd := exec.CommandContext(ctx, "git", "-c", "core.autocrlf=false", "ls-files", "--others", "--exclude-standard")
	untrackedCmd.Dir = repoDir
	untrackedOut, err := untrackedCmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("git ls-files failed: %w (%s)", err, string(untrackedOut))
	}
	for _, rel := range strings.Split(strings.ReplaceAll(string(untrackedOut), "\r\n", "\n"), "\n") {
		rel = strings.TrimSpace(rel)
		if rel == "" {
			continue
		}
		slashRel := filepath.ToSlash(rel)
		if isIgnoredCacheArtifact(slashRel) {
			continue
		}
		ch := ensure(rel)
		if raw, readErr := os.ReadFile(filepath.Join(repoDir, filepath.FromSlash(rel))); readErr == nil {
			ch.AddedText += string(raw)
		}
	}

	out := make([]FileChange, 0, len(order))
	for _, k := range order {
		out = append(out, *byPath[k])
	}
	return out, nil
}

func isIgnoredCacheArtifact(slashRel string) bool {
	if strings.Contains(slashRel, "__pycache__/") || strings.HasSuffix(slashRel, ".pyc") {
		return true
	}
	for _, prefix := range []string{
		".pytest_cache/",
		".venv/",
		"node_modules/",
		"vendor/",
		".cache/",
		".ar-cache/",
	} {
		if strings.HasPrefix(slashRel, prefix) {
			return true
		}
	}
	return false
}
