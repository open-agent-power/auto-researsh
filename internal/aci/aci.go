package aci

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

var (
	ErrToolNotAllowed    = errors.New("tool disabled by active recipe stage policy")
	ErrPathOutOfBounds   = errors.New("path escapes workspace root")
	ErrPathNotOwned      = errors.New("write blocked: path is outside owned_paths lock")
	ErrCommandNotAllowed = errors.New("command blocked: executable not in allowlist")
	ErrTargetNotFound    = errors.New("edit target text not found")
	ErrTargetAmbiguous   = errors.New("edit target text matches multiple locations")
)

const (
	ToolReadFile   = "read_file"
	ToolSearchCode = "search_code"
	ToolApplyEdit  = "apply_edit"
	ToolRunShell   = "run_shell"
)

// Policy encodes the dynamic stage constraints mapped from a frozen Recipe onto the ACI layer.
type Policy struct {
	WorkspaceRoot   string
	RunID           string
	AllowedTools    map[string]bool
	OwnedPaths      []string
	AllowedCommands []string
	CommandTimeout  time.Duration
	MaxReadLines    int
}

// Gateway enforces path locks, tool allowlists, command allowlists, and event logging.
type Gateway struct {
	policy Policy
	root   string
	store  store.Store
}

// NewGateway constructs a bounded ACI Gateway rooted at policy.WorkspaceRoot.
func NewGateway(policy Policy, st store.Store) (*Gateway, error) {
	if policy.WorkspaceRoot == "" {
		return nil, fmt.Errorf("workspace root is required")
	}
	absRoot, err := filepath.Abs(policy.WorkspaceRoot)
	if err != nil {
		return nil, err
	}
	realRoot, err := filepath.EvalSymlinks(absRoot)
	if err != nil {
		return nil, fmt.Errorf("resolve workspace root: %w", err)
	}
	if policy.CommandTimeout <= 0 {
		policy.CommandTimeout = 30 * time.Second
	}
	if policy.MaxReadLines <= 0 {
		policy.MaxReadLines = 200
	}
	return &Gateway{
		policy: policy,
		root:   realRoot,
		store:  st,
	}, nil
}

func (g *Gateway) requireTool(name string) error {
	if !g.policy.AllowedTools[name] {
		return fmt.Errorf("%w: %s", ErrToolNotAllowed, name)
	}
	return nil
}

// resolveSafePath ensures relPath stays strictly inside g.root (no traversal or escaping symlinks).
func (g *Gateway) resolveSafePath(relPath string) (string, string, error) {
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
	joined := filepath.Join(g.root, cleanRel)

	// Verify either the target or its nearest existing parent does not escape g.root via symlink.
	checkPath := joined
	for {
		real, err := filepath.EvalSymlinks(checkPath)
		if err == nil {
			relCheck, relErr := filepath.Rel(g.root, real)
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

func (g *Gateway) isOwned(slashRel string) bool {
	if len(g.policy.OwnedPaths) == 0 {
		return false
	}
	for _, raw := range g.policy.OwnedPaths {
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

func (g *Gateway) recordEvent(eventType string, payload map[string]any) {
	if g.store == nil {
		return
	}
	_, _ = g.store.AppendEvent(g.policy.RunID, eventType, payload)
}

// ReadResult is a line-numbered window of file content optimized for LLM ergonomics.
type ReadResult struct {
	Path       string `json:"path"`
	StartLine  int    `json:"start_line"`
	EndLine    int    `json:"end_line"`
	TotalLines int    `json:"total_lines"`
	Content    string `json:"content"`
}

// ReadFile reads a bounded, 1-indexed inclusive line window from a workspace file.
func (g *Gateway) ReadFile(relPath string, startLine, endLine int) (ReadResult, error) {
	if err := g.requireTool(ToolReadFile); err != nil {
		return ReadResult{}, err
	}
	absPath, slashRel, err := g.resolveSafePath(relPath)
	if err != nil {
		return ReadResult{}, err
	}
	raw, err := os.ReadFile(absPath)
	if err != nil {
		return ReadResult{}, err
	}
	lines := strings.Split(strings.ReplaceAll(string(raw), "\r\n", "\n"), "\n")
	total := len(lines)
	if startLine <= 0 {
		startLine = 1
	}
	if endLine <= 0 || endLine > total {
		endLine = total
	}
	if endLine-startLine+1 > g.policy.MaxReadLines {
		endLine = startLine + g.policy.MaxReadLines - 1
	}
	if startLine > total {
		startLine = total
		endLine = total
	}
	var b strings.Builder
	for i := startLine; i <= endLine; i++ {
		fmt.Fprintf(&b, "%4d | %s\n", i, lines[i-1])
	}
	g.recordEvent("aci_read_file", map[string]any{
		"path":       slashRel,
		"start_line": startLine,
		"end_line":   endLine,
	})
	return ReadResult{
		Path:       slashRel,
		StartLine:  startLine,
		EndLine:    endLine,
		TotalLines: total,
		Content:    b.String(),
	}, nil
}

// SearchMatch represents a single regex match within the workspace.
type SearchMatch struct {
	Path string `json:"path"`
	Line int    `json:"line"`
	Text string `json:"text"`
}

// SearchCode searches UTF-8 source files inside the workspace using a Go regexp.
func (g *Gateway) SearchCode(pattern, subPath string, maxMatches int) ([]SearchMatch, error) {
	if err := g.requireTool(ToolSearchCode); err != nil {
		return nil, err
	}
	re, err := regexp.Compile(pattern)
	if err != nil {
		return nil, fmt.Errorf("invalid regex: %w", err)
	}
	searchRoot := g.root
	if subPath != "" && subPath != "." {
		absSub, _, err := g.resolveSafePath(subPath)
		if err != nil {
			return nil, err
		}
		searchRoot = absSub
	}
	if maxMatches <= 0 {
		maxMatches = 50
	}

	var matches []SearchMatch
	skipDirs := map[string]bool{".git": true, ".venv": true, "node_modules": true, "runs": true, "bin": true}
	err = filepath.WalkDir(searchRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return nil
		}
		if d.IsDir() {
			if skipDirs[d.Name()] {
				return filepath.SkipDir
			}
			return nil
		}
		if len(matches) >= maxMatches {
			return fs.SkipAll
		}
		f, openErr := os.Open(path)
		if openErr != nil {
			return nil
		}
		defer f.Close()

		rel, _ := filepath.Rel(g.root, path)
		slashRel := filepath.ToSlash(rel)
		scanner := bufio.NewScanner(f)
		scanner.Buffer(make([]byte, 0, 32*1024), 1024*1024)
		lineNo := 0
		for scanner.Scan() {
			lineNo++
			line := scanner.Text()
			if re.MatchString(line) {
				matches = append(matches, SearchMatch{
					Path: slashRel,
					Line: lineNo,
					Text: strings.TrimSpace(line),
				})
				if len(matches) >= maxMatches {
					return fs.SkipAll
				}
			}
		}
		return nil
	})
	if err != nil && !errors.Is(err, fs.SkipAll) {
		return nil, err
	}
	g.recordEvent("aci_search_code", map[string]any{
		"pattern": pattern,
		"matches": len(matches),
	})
	return matches, nil
}

// EditResult records a verified atomic replacement within an owned file.
type EditResult struct {
	Path         string `json:"path"`
	RemovedLines int    `json:"removed_lines"`
	AddedLines   int    `json:"added_lines"`
	SHA256After  string `json:"sha256_after"`
}

// ApplyEdit replaces a unique exact target block inside an owned_paths file.
func (g *Gateway) ApplyEdit(relPath, target, replacement string) (EditResult, error) {
	if err := g.requireTool(ToolApplyEdit); err != nil {
		return EditResult{}, err
	}
	absPath, slashRel, err := g.resolveSafePath(relPath)
	if err != nil {
		return EditResult{}, err
	}
	if !g.isOwned(slashRel) {
		g.recordEvent("aci_edit_blocked", map[string]any{"path": slashRel, "reason": "outside_owned_paths"})
		return EditResult{}, fmt.Errorf("%w: %s", ErrPathNotOwned, slashRel)
	}
	raw, err := os.ReadFile(absPath)
	if err != nil {
		return EditResult{}, err
	}
	content := string(raw)
	count := strings.Count(content, target)
	if count == 0 {
		return EditResult{}, fmt.Errorf("%w in %s", ErrTargetNotFound, slashRel)
	}
	if count > 1 {
		return EditResult{}, fmt.Errorf("%w (%d occurrences) in %s", ErrTargetAmbiguous, count, slashRel)
	}
	updated := strings.Replace(content, target, replacement, 1)
	if err := os.WriteFile(absPath, []byte(updated), 0o644); err != nil {
		return EditResult{}, err
	}
	res := EditResult{
		Path:         slashRel,
		RemovedLines: countLines(target),
		AddedLines:   countLines(replacement),
		SHA256After:  contracts.SHA256Bytes([]byte(updated)),
	}
	g.recordEvent("aci_apply_edit", map[string]any{
		"path":          res.Path,
		"removed_lines": res.RemovedLines,
		"added_lines":   res.AddedLines,
		"sha256_after":  res.SHA256After,
	})
	return res, nil
}

func countLines(s string) int {
	if s == "" {
		return 0
	}
	return strings.Count(strings.ReplaceAll(s, "\r\n", "\n"), "\n") + 1
}

// ShellResult captures structured output from an allowlisted non-shell subprocess execution.
type ShellResult struct {
	Argv       []string `json:"argv"`
	ExitCode   int      `json:"exit_code"`
	Stdout     string   `json:"stdout"`
	Stderr     string   `json:"stderr"`
	TimedOut   bool     `json:"timed_out"`
	DurationMS int64    `json:"duration_ms"`
}

// RunShell executes an explicit argv slice (never via sh -c) against the command allowlist inside WorkspaceRoot.
func (g *Gateway) RunShell(ctx context.Context, argv []string) (ShellResult, error) {
	if err := g.requireTool(ToolRunShell); err != nil {
		return ShellResult{}, err
	}
	if len(argv) == 0 || strings.TrimSpace(argv[0]) == "" {
		return ShellResult{}, fmt.Errorf("%w: empty argv", ErrCommandNotAllowed)
	}
	bin := filepath.Base(argv[0])
	allowed := false
	for _, item := range g.policy.AllowedCommands {
		if bin == item {
			allowed = true
			break
		}
	}
	if !allowed {
		g.recordEvent("aci_shell_blocked", map[string]any{"bin": bin})
		return ShellResult{}, fmt.Errorf("%w: %s", ErrCommandNotAllowed, bin)
	}

	runCtx, cancel := context.WithTimeout(ctx, g.policy.CommandTimeout)
	defer cancel()

	started := time.Now()
	cmd := exec.CommandContext(runCtx, argv[0], argv[1:]...)
	cmd.Dir = g.root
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
	res := ShellResult{
		Argv:       argv,
		ExitCode:   exitCode,
		Stdout:     stdout.String(),
		Stderr:     stderr.String(),
		TimedOut:   timedOut,
		DurationMS: elapsed,
	}
	g.recordEvent("aci_run_shell", map[string]any{
		"bin":         bin,
		"exit_code":   exitCode,
		"timed_out":   timedOut,
		"duration_ms": elapsed,
	})
	return res, nil
}
