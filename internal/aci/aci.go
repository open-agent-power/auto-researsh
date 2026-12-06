package aci

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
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
	WorkspaceRoot   string          `json:"workspace_root"`
	BuildCacheDir   string          `json:"build_cache_dir,omitempty"`
	RunID           string          `json:"run_id"`
	AllowedTools    map[string]bool `json:"allowed_tools"`
	OwnedPaths      []string        `json:"owned_paths"`
	AllowedCommands []string        `json:"allowed_commands"`
	CommandTimeout  time.Duration   `json:"command_timeout"`
	MaxReadLines        int             `json:"max_read_lines"`
	MaxShellOutputBytes int             `json:"max_shell_output_bytes,omitempty"`
}

// Gateway enforces path locks, tool allowlists, command allowlists, stateless CLI diagnostics,
// and event logging strictly on top of contracts.WorkspaceExecutor.
type Gateway struct {
	mu     sync.RWMutex
	policy Policy
	exec   contracts.WorkspaceExecutor
	store  store.Store
}

// NewGateway constructs a bounded ACI Gateway backed by a LocalWorkspaceExecutor rooted at policy.WorkspaceRoot.
func NewGateway(policy Policy, st store.Store) (*Gateway, error) {
	execBackend, err := NewLocalWorkspaceExecutor(policy.WorkspaceRoot, policy.BuildCacheDir)
	if err != nil {
		return nil, err
	}
	return NewGatewayWithExecutor(policy, execBackend, st)
}

// NewGatewayWithExecutor constructs a bounded ACI Gateway backed by any contracts.WorkspaceExecutor
// (Tier-1 local worktree in M1/M2 or Tier-2 hardened Docker sandbox in M3 with zero ACI changes).
func NewGatewayWithExecutor(policy Policy, execBackend contracts.WorkspaceExecutor, st store.Store) (*Gateway, error) {
	if execBackend == nil {
		return nil, fmt.Errorf("workspace executor is required")
	}
	if policy.WorkspaceRoot == "" {
		policy.WorkspaceRoot = execBackend.WorkspaceRoot()
	}
	if policy.CommandTimeout <= 0 {
		policy.CommandTimeout = 30 * time.Second
	}
	if policy.MaxReadLines <= 0 {
		policy.MaxReadLines = 200
	}
	return &Gateway{
		policy: policy,
		exec:   execBackend,
		store:  st,
	}, nil
}

// Executor returns the underlying WorkspaceExecutor bound to this Gateway.
func (g *Gateway) Executor() contracts.WorkspaceExecutor {
	g.mu.RLock()
	defer g.mu.RUnlock()
	return g.exec
}

func (g *Gateway) currentPolicy() Policy {
	g.mu.RLock()
	defer g.mu.RUnlock()
	return g.policy
}

// PolicySnapshot returns a deep copy of the active stage policy.
func (g *Gateway) PolicySnapshot() Policy {
	g.mu.RLock()
	defer g.mu.RUnlock()
	allowed := make(map[string]bool, len(g.policy.AllowedTools))
	for k, v := range g.policy.AllowedTools {
		allowed[k] = v
	}
	out := g.policy
	out.AllowedTools = allowed
	out.OwnedPaths = append([]string(nil), g.policy.OwnedPaths...)
	out.AllowedCommands = append([]string(nil), g.policy.AllowedCommands...)
	return out
}

// UpdatePolicy atomically transitions the active stage policy (e.g. plan -> build -> verify_repair -> review).
func (g *Gateway) UpdatePolicy(next Policy) error {
	g.mu.Lock()
	defer g.mu.Unlock()
	if next.WorkspaceRoot != "" && next.WorkspaceRoot != g.policy.WorkspaceRoot {
		if _, isLocal := g.exec.(*LocalWorkspaceExecutor); isLocal {
			cacheDir := next.BuildCacheDir
			if cacheDir == "" {
				cacheDir = g.policy.BuildCacheDir
			}
			execBackend, err := NewLocalWorkspaceExecutor(next.WorkspaceRoot, cacheDir)
			if err != nil {
				return err
			}
			g.exec = execBackend
		}
	} else {
		next.WorkspaceRoot = g.policy.WorkspaceRoot
	}
	if next.BuildCacheDir == "" {
		next.BuildCacheDir = g.policy.BuildCacheDir
	}
	if next.RunID == "" {
		next.RunID = g.policy.RunID
	}
	if next.CommandTimeout <= 0 {
		next.CommandTimeout = g.policy.CommandTimeout
	}
	if next.MaxReadLines <= 0 {
		next.MaxReadLines = g.policy.MaxReadLines
	}
	g.policy = next
	if g.store != nil {
		var tools []string
		for k, enabled := range next.AllowedTools {
			if enabled {
				tools = append(tools, k)
			}
		}
		_, _ = g.store.AppendEvent(next.RunID, "aci_policy_updated", map[string]any{
			"allowed_tools":  tools,
			"owned_paths":    next.OwnedPaths,
			"max_read_lines": next.MaxReadLines,
		})
	}
	return nil
}

func (g *Gateway) requireTool(name string) error {
	p := g.currentPolicy()
	if !p.AllowedTools[name] {
		return fmt.Errorf("%w: %s", ErrToolNotAllowed, name)
	}
	return nil
}

func sanitizeRelPath(relPath string) (string, error) {
	if relPath == "" {
		return "", fmt.Errorf("%w: empty path", ErrPathOutOfBounds)
	}
	if filepath.IsAbs(relPath) || strings.HasPrefix(relPath, "/") || strings.HasPrefix(relPath, `\`) {
		return "", fmt.Errorf("%w: absolute path %q forbidden", ErrPathOutOfBounds, relPath)
	}
	cleanRel := filepath.Clean(relPath)
	if cleanRel == ".." || strings.HasPrefix(cleanRel, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("%w: %q", ErrPathOutOfBounds, relPath)
	}
	return filepath.ToSlash(cleanRel), nil
}

func (g *Gateway) isOwned(slashRel string) bool {
	p := g.currentPolicy()
	if len(p.OwnedPaths) == 0 {
		return false
	}
	for _, raw := range p.OwnedPaths {
		owned := strings.TrimSuffix(filepath.ToSlash(filepath.Clean(raw)), "/")
		if owned == "." || owned == "" {
			return true
		}
		if slashRel == owned || strings.HasPrefix(slashRel, owned+"/") {
			return true
		}
	}
	return false
}

func (g *Gateway) recordEvent(eventType string, payload map[string]any) {
	if g.store == nil {
		return
	}
	p := g.currentPolicy()
	_, _ = g.store.AppendEvent(p.RunID, eventType, payload)
}

// ReadResult is a line-numbered window of file content optimized for LLM ergonomics.
type ReadResult struct {
	Path          string `json:"path"`
	StartLine     int    `json:"start_line"`
	EndLine       int    `json:"end_line"`
	TotalLines    int    `json:"total_lines"`
	HasMore       bool   `json:"has_more,omitempty"`
	NextStartLine int    `json:"next_start_line,omitempty"`
	Content       string `json:"content"`
}

// ReadFile reads a bounded, 1-indexed inclusive line window from a workspace file via WorkspaceExecutor.
func (g *Gateway) ReadFile(relPath string, startLine, endLine int) (ReadResult, error) {
	if err := g.requireTool(ToolReadFile); err != nil {
		return ReadResult{}, err
	}
	slashRel, err := sanitizeRelPath(relPath)
	if err != nil {
		return ReadResult{}, err
	}
	raw, err := g.Executor().ReadFile(context.Background(), slashRel)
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
	maxLines := g.currentPolicy().MaxReadLines
	if endLine-startLine+1 > maxLines {
		endLine = startLine + maxLines - 1
	}
	if startLine > total {
		startLine = total
		endLine = total
	}
	var b strings.Builder
	for i := startLine; i <= endLine; i++ {
		fmt.Fprintf(&b, "%4d | %s\n", i, lines[i-1])
	}
	hasMore := endLine < total
	nextStart := 0
	if hasMore {
		nextStart = endLine + 1
		fmt.Fprintf(&b, "[Showing lines %d-%d of %d. Call read_file with start_line=%d to continue.]\n", startLine, endLine, total, nextStart)
	}
	g.recordEvent("aci_read_file", map[string]any{
		"path":       slashRel,
		"start_line": startLine,
		"end_line":   endLine,
		"has_more":   hasMore,
	})
	return ReadResult{
		Path:          slashRel,
		StartLine:     startLine,
		EndLine:       endLine,
		TotalLines:    total,
		HasMore:       hasMore,
		NextStartLine: nextStart,
		Content:       b.String(),
	}, nil
}

// SearchMatch represents a single regex match within the workspace.
type SearchMatch struct {
	Path string `json:"path"`
	Line int    `json:"line"`
	Text string `json:"text"`
}

// SearchCode searches UTF-8 source files inside the workspace via WorkspaceExecutor using a Go regexp.
func (g *Gateway) SearchCode(pattern, subPath string, maxMatches int) ([]SearchMatch, error) {
	if err := g.requireTool(ToolSearchCode); err != nil {
		return nil, err
	}
	re, err := regexp.Compile(pattern)
	if err != nil {
		return nil, fmt.Errorf("invalid regex: %w", err)
	}
	cleanSub := "."
	if subPath != "" && subPath != "." {
		slashSub, pathErr := sanitizeRelPath(subPath)
		if pathErr != nil {
			return nil, pathErr
		}
		cleanSub = slashSub
	}
	if maxMatches <= 0 {
		maxMatches = 50
	}

	ctx := context.Background()
	execBackend := g.Executor()
	files, err := execBackend.ListFiles(ctx, cleanSub)
	if err != nil {
		return nil, err
	}

	var matches []SearchMatch
	for _, slashRel := range files {
		if len(matches) >= maxMatches {
			break
		}
		raw, readErr := execBackend.ReadFile(ctx, slashRel)
		if readErr != nil || bytes.IndexByte(raw, 0) >= 0 {
			continue
		}
		scanner := bufio.NewScanner(bytes.NewReader(raw))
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
					break
				}
			}
		}
	}
	g.recordEvent("aci_search_code", map[string]any{
		"pattern": pattern,
		"matches": len(matches),
	})
	return matches, nil
}

// EditResult records a verified atomic replacement within an owned file, including a post-edit
// context window (`OpenHands` editor.py) and stateless CLI diagnostics with offending line text.
type EditResult struct {
	Path         string       `json:"path"`
	MatchTier    string       `json:"match_tier,omitempty"`
	StartLine    int          `json:"start_line,omitempty"`
	EndLine      int          `json:"end_line,omitempty"`
	RemovedLines int          `json:"removed_lines"`
	AddedLines   int          `json:"added_lines"`
	SHA256After  string       `json:"sha256_after"`
	Snippet      string       `json:"snippet,omitempty"`
	Diagnostics  []Diagnostic `json:"diagnostics,omitempty"`
}

// ApplyEdit replaces a unique target block inside an owned_paths file via WorkspaceExecutor,
// returns a numbered post-edit snippet, and triggers stateless CLI/AST diagnostics.
func (g *Gateway) ApplyEdit(relPath, target, replacement string) (EditResult, error) {
	if err := g.requireTool(ToolApplyEdit); err != nil {
		return EditResult{}, err
	}
	slashRel, err := sanitizeRelPath(relPath)
	if err != nil {
		return EditResult{}, err
	}
	if !g.isOwned(slashRel) {
		g.recordEvent("aci_edit_blocked", map[string]any{"path": slashRel, "reason": "outside_owned_paths"})
		return EditResult{}, fmt.Errorf("%w: %s", ErrPathNotOwned, slashRel)
	}
	ctx := context.Background()
	execBackend := g.Executor()
	raw, err := execBackend.ReadFile(ctx, slashRel)
	if err != nil {
		return EditResult{}, err
	}
	updated, startLn, endLn, tier, err := matchAndReplaceEdit(slashRel, string(raw), target, replacement)
	if err != nil {
		reason := "edit_error"
		if errors.Is(err, ErrTargetNotFound) {
			reason = "target_not_found"
		} else if errors.Is(err, ErrTargetAmbiguous) {
			reason = "target_ambiguous"
		} else if errors.Is(err, ErrNoOpEdit) {
			reason = "noop_identical"
		}
		g.recordEvent("aci_edit_failed", map[string]any{"path": slashRel, "reason": reason})
		return EditResult{}, err
	}
	if err := execBackend.WriteFile(ctx, slashRel, []byte(updated), 0o644); err != nil {
		return EditResult{}, err
	}
	diags := runStatelessDiagnostics(ctx, execBackend, g.currentPolicy().BuildCacheDir, slashRel, []byte(updated))
	res := EditResult{
		Path:         slashRel,
		MatchTier:    tier,
		StartLine:    startLn,
		EndLine:      endLn,
		RemovedLines: countLines(target),
		AddedLines:   countLines(replacement),
		SHA256After:  contracts.SHA256Bytes([]byte(updated)),
		Snippet:      buildPostEditSnippet(updated, startLn, endLn),
		Diagnostics:  diags,
	}
	g.recordEvent("aci_apply_edit", map[string]any{
		"path":             res.Path,
		"match_tier":       res.MatchTier,
		"removed_lines":    res.RemovedLines,
		"added_lines":      res.AddedLines,
		"sha256_after":     res.SHA256After,
		"diagnostic_count": len(diags),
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
	Truncated  bool     `json:"truncated,omitempty"`
	TimedOut   bool     `json:"timed_out"`
	DurationMS int64    `json:"duration_ms"`
}

// RunShell executes an explicit argv slice (never via sh -c) against the command allowlist via WorkspaceExecutor.
func (g *Gateway) RunShell(ctx context.Context, argv []string) (ShellResult, error) {
	if err := g.requireTool(ToolRunShell); err != nil {
		return ShellResult{}, err
	}
	if len(argv) == 0 || strings.TrimSpace(argv[0]) == "" {
		return ShellResult{}, fmt.Errorf("%w: empty argv", ErrCommandNotAllowed)
	}
	p := g.currentPolicy()
	bin := filepath.Base(argv[0])
	normBin := strings.TrimSuffix(strings.ToLower(bin), ".exe")
	allowed := false
	for _, item := range p.AllowedCommands {
		normItem := strings.TrimSuffix(strings.ToLower(filepath.Base(item)), ".exe")
		if bin == item || (normBin != "" && normBin == normItem) {
			allowed = true
			break
		}
	}
	if !allowed {
		g.recordEvent("aci_shell_blocked", map[string]any{"bin": bin})
		return ShellResult{}, fmt.Errorf("%w: %s", ErrCommandNotAllowed, bin)
	}

	execRes, err := g.Executor().Exec(ctx, contracts.ExecRequest{
		Argv:          argv,
		BuildCacheDir: p.BuildCacheDir,
		Timeout:       p.CommandTimeout,
	})
	if err != nil {
		return ShellResult{}, err
	}
	outStr, outTrunc := boundShellStream(execRes.Stdout, p.MaxShellOutputBytes)
	errStr, errTrunc := boundShellStream(execRes.Stderr, p.MaxShellOutputBytes)
	res := ShellResult{
		Argv:       execRes.Argv,
		ExitCode:   execRes.ExitCode,
		Stdout:     outStr,
		Stderr:     errStr,
		Truncated:  outTrunc || errTrunc,
		TimedOut:   execRes.TimedOut,
		DurationMS: execRes.DurationMS,
	}
	g.recordEvent("aci_run_shell", map[string]any{
		"bin":         bin,
		"exit_code":   res.ExitCode,
		"timed_out":   res.TimedOut,
		"duration_ms": res.DurationMS,
	})
	return res, nil
}
