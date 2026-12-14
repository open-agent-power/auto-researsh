// Package sweflow abstracts the full Software Engineering automation lifecycle into
// 6 deterministic, low-coupling modules:
//  1. IntakeTriage (risk tiering, untrusted-input gate, L3 restricted-zone escalation)
//  2. AssetContextProvider (scoped SWE vault recall + Explicit Non-Goals veto)
//  3. FSMController & PolicyMiddleware (durable checkpoints + hard state-bound tool guards)
//  4. Worker & SelfHealLoop (pluggable host coding worker + zero-interruption internal retries)
//  5. GateVerifier & ProofBundle (L1/L2/L3 real verification + human-focused evidence card)
//  6. EvolutionLedger (dispatch plan.json + append-only evolution.jsonl + Human Fixup Diff)
package sweflow

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

const EvolutionSchemaVersion = "auto-research.evolution-entry/v0.1"

// RiskTier classifies incoming work items for L1 Fast Lane vs L2/L3 Full Producer Loop.
type RiskTier string

const (
	TierL1Fast     RiskTier = "L1"
	TierL2Standard RiskTier = "L2"
	TierL3Critical RiskTier = "L3"
)

// Stage enumerates deterministic Finite State Machine stages.
type Stage string

const (
	StateIntake    Stage = "INTAKE"
	StatePreflight Stage = "PREFLIGHT"
	StateExecuting Stage = "EXECUTING"
	StateVerifying Stage = "VERIFYING"
	StateDelivered Stage = "DELIVERED"
	StateTripped   Stage = "TRIPPED"
)

// WorkItem normalizes any incoming SWE trigger (issue, CI failure, runtime log, UX note, human task).
type WorkItem struct {
	ID            string   `json:"id"`
	Title         string   `json:"title"`
	Source        string   `json:"source"` // "human" | "issue" | "ci_failure" | "runtime_error" | "ux_feedback"
	TrustedAuthor bool     `json:"trusted_author"`
	Prompt        string   `json:"prompt"`
	Stack         string   `json:"stack"`
	TargetPaths   []string `json:"target_paths,omitempty"`
	OwnedPaths    []string `json:"owned_paths,omitempty"`
	RequestedTier RiskTier `json:"requested_tier,omitempty"`
}

// TriageDecision is the deterministic output of Module 1 (IntakeTriage).
type TriageDecision struct {
	Tier                 RiskTier `json:"tier"`
	FastLane             bool     `json:"fast_lane"`
	Blocked              bool     `json:"blocked"`
	BlockReason          string   `json:"block_reason,omitempty"`
	EscalationReasons    []string `json:"escalation_reasons,omitempty"`
	NormalizedOwnedPaths []string `json:"normalized_owned_paths,omitempty"`
}

var defaultL3RestrictedPrefixes = []string{
	".github/workflows/",
	"contracts/",
	"eval_packs/",
	"auth/",
	"billing/",
}

// IsRestrictedL3Path reports whether relPath touches a sensitive zone forbidden on L1 Fast Lane.
func IsRestrictedL3Path(relPath string) bool {
	norm := strings.TrimPrefix(filepath.ToSlash(strings.TrimSpace(relPath)), "./")
	lower := strings.ToLower(norm)
	for _, prefix := range defaultL3RestrictedPrefixes {
		if strings.HasPrefix(lower, prefix) || lower == strings.TrimSuffix(prefix, "/") {
			return true
		}
	}
	return false
}

// Triage deterministically screens untrusted sources, restricted L3 paths, and fast-lane eligibility.
func Triage(item WorkItem) TriageDecision {
	dec := TriageDecision{
		Tier: item.RequestedTier,
	}
	if !item.TrustedAuthor {
		dec.Tier = TierL3Critical
		dec.Blocked = true
		dec.BlockReason = "untrusted external source requires maintainer authorization before execution"
		return dec
	}

	if dec.Tier == "" {
		switch strings.ToLower(strings.TrimSpace(item.Source)) {
		case "ci_failure", "runtime_error":
			dec.Tier = TierL1Fast
		default:
			dec.Tier = TierL2Standard
		}
	}

	seen := make(map[string]bool)
	var normalized []string
	checkPaths := append(append([]string(nil), item.OwnedPaths...), item.TargetPaths...)
	for _, raw := range checkPaths {
		clean := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(raw))), "./")
		if clean == "" || clean == "." {
			continue
		}
		if strings.HasPrefix(clean, "..") || filepath.IsAbs(raw) {
			dec.Tier = TierL3Critical
			dec.Blocked = true
			dec.BlockReason = fmt.Sprintf("unsafe path escapes repository root: %q", raw)
			return dec
		}
		if IsRestrictedL3Path(clean) {
			dec.Tier = TierL3Critical
			dec.EscalationReasons = append(dec.EscalationReasons, fmt.Sprintf("path %q touches L3 restricted zone", clean))
		}
		if !seen[clean] {
			seen[clean] = true
			normalized = append(normalized, clean)
		}
	}

	if len(item.OwnedPaths) > 0 {
		dec.NormalizedOwnedPaths = normalizePaths(item.OwnedPaths)
	} else {
		dec.NormalizedOwnedPaths = normalized
	}
	dec.FastLane = dec.Tier == TierL1Fast && !dec.Blocked
	return dec
}

func normalizePaths(paths []string) []string {
	seen := make(map[string]bool, len(paths))
	var out []string
	for _, raw := range paths {
		clean := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(raw))), "./")
		if clean == "" || clean == "." || seen[clean] {
			continue
		}
		seen[clean] = true
		out = append(out, clean)
	}
	return out
}

// AssetRef represents one recalled SWE craft card attached to a run.
type AssetRef struct {
	ID               string   `json:"id"`
	Title            string   `json:"title"`
	AssetType        string   `json:"asset_type"`
	Vertical         string   `json:"vertical"`
	Path             string   `json:"path"`
	Score            float64  `json:"score"`
	AnchorHits       []string `json:"anchor_hits,omitempty"`
	AntiPatternBoost bool     `json:"anti_pattern_boost,omitempty"`
}

// ProjectGuard holds Explicit Non-Goals and mounted verticals from Project Profile.
type ProjectGuard struct {
	ProfileID        string   `json:"profile_id"`
	MountedVerticals []string `json:"mounted_verticals,omitempty"`
	NonGoalKeywords  []string `json:"non_goal_keywords,omitempty"`
}

// CheckNonGoals vetoes work items that explicitly collide with Project Profile Non-Goals.
func CheckNonGoals(item WorkItem, guard ProjectGuard) error {
	haystack := strings.ToLower(item.Title + " " + item.Prompt)
	for _, kw := range guard.NonGoalKeywords {
		trimmed := strings.ToLower(strings.TrimSpace(kw))
		if trimmed != "" && strings.Contains(haystack, trimmed) {
			return fmt.Errorf("vetoed by project Explicit Non-Goal %q (profile=%s)", kw, guard.ProfileID)
		}
	}
	return nil
}

// AssetContextProvider retrieves scoped SWE craft cards for a work item (Module 2).
type AssetContextProvider interface {
	Recall(ctx context.Context, item WorkItem, verticals []string) ([]AssetRef, error)
}

// VaultCLIAssetProvider invokes `scripts/swe_vault.py recall --json` deterministically.
type VaultCLIAssetProvider struct {
	RepoRoot   string
	RunsDir    string
	PythonBin  string
	ScriptPath string
	TopK       int
}

func (p *VaultCLIAssetProvider) Recall(ctx context.Context, item WorkItem, verticals []string) ([]AssetRef, error) {
	py := strings.TrimSpace(p.PythonBin)
	if py == "" {
		py = "python3"
	}
	script := strings.TrimSpace(p.ScriptPath)
	if script == "" {
		script = filepath.Join(p.RepoRoot, "scripts", "swe_vault.py")
	}
	topK := p.TopK
	if topK <= 0 {
		topK = 5
	}

	args := []string{
		script,
		"--root", p.RepoRoot,
		"recall",
		"--query", strings.TrimSpace(item.Title + " " + item.Prompt),
		"--top-k", fmt.Sprintf("%d", topK),
		"--json",
	}
	if strings.TrimSpace(item.Stack) != "" {
		args = append(args, "--stack", strings.TrimSpace(item.Stack))
	}
	if len(verticals) > 0 {
		args = append(args, "--vertical", strings.Join(verticals, ","))
	}
	if len(item.TargetPaths) > 0 {
		args = append(args, "--path", item.TargetPaths[0])
	}
	if strings.TrimSpace(p.RunsDir) != "" {
		args = append(args, "--runs-dir", strings.TrimSpace(p.RunsDir))
	}

	cmd := exec.CommandContext(ctx, py, args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("swe_vault recall failed: %w (%s)", err, strings.TrimSpace(stderr.String()))
	}

	var parsed struct {
		Hits []struct {
			ID        string  `json:"id"`
			Title     string  `json:"title"`
			AssetType string  `json:"asset_type"`
			Vertical  string  `json:"vertical"`
			Path      string  `json:"path"`
			Score     float64 `json:"score"`
			Explain   struct {
				AnchorHits       []string `json:"anchor_hits"`
				AntiPatternBoost bool     `json:"anti_pattern_boost"`
			} `json:"explain"`
		} `json:"hits"`
	}
	if err := json.Unmarshal(stdout.Bytes(), &parsed); err != nil {
		return nil, fmt.Errorf("parse swe_vault recall json: %w", err)
	}
	out := make([]AssetRef, 0, len(parsed.Hits))
	for _, h := range parsed.Hits {
		out = append(out, AssetRef{
			ID:               h.ID,
			Title:            h.Title,
			AssetType:        h.AssetType,
			Vertical:         h.Vertical,
			Path:             h.Path,
			Score:            h.Score,
			AnchorHits:       h.Explain.AnchorHits,
			AntiPatternBoost: h.Explain.AntiPatternBoost,
		})
	}
	return out, nil
}

// AllowedToolsForState enforces structural tool availability per FSM stage (Module 3).
func AllowedToolsForState(stage Stage) []string {
	switch stage {
	case StateIntake, StatePreflight:
		return []string{"read_file", "search_text", "vault_recall"}
	case StateExecuting:
		return []string{"read_file", "search_text", "edit_file", "run_tests", "git_diff"}
	case StateVerifying:
		return []string{"read_file", "run_tests", "run_gate"}
	default:
		return []string{"read_file"}
	}
}

// PolicyMiddleware deterministically blocks unauthorized mutations regardless of prompt wording.
type PolicyMiddleware struct {
	Tier                       RiskTier
	OwnedPaths                 []string
	AllowExistingRegressionMod bool
}

// CheckWrite validates a proposed file write against state, owned_paths, L3禁区, and regression locks.
func (m PolicyMiddleware) CheckWrite(stage Stage, targetPath string, isExistingRegressionTest bool) error {
	if stage != StateExecuting {
		return fmt.Errorf("hard policy block: write to %q forbidden during stage %s", targetPath, stage)
	}
	clean := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(targetPath))), "./")
	if clean == "" || strings.HasPrefix(clean, "..") || filepath.IsAbs(targetPath) {
		return fmt.Errorf("hard policy block: unsafe target path %q", targetPath)
	}
	if m.Tier == TierL1Fast && IsRestrictedL3Path(clean) {
		return fmt.Errorf("hard policy block: L1 fast lane cannot modify L3 restricted path %q", clean)
	}
	if isExistingRegressionTest && !m.AllowExistingRegressionMod {
		return fmt.Errorf("hard policy block: modifying existing regression test %q is prohibited", clean)
	}
	if len(m.OwnedPaths) > 0 {
		allowed := false
		for _, own := range m.OwnedPaths {
			normOwn := strings.TrimSuffix(strings.TrimPrefix(filepath.ToSlash(filepath.Clean(own)), "./"), "/")
			if clean == normOwn || strings.HasPrefix(clean, normOwn+"/") {
				allowed = true
				break
			}
		}
		if !allowed {
			return fmt.Errorf("hard policy block: target path %q outside owned_paths %v", clean, m.OwnedPaths)
		}
	}
	return nil
}

// Checkpoint records one durable FSM transition for crash recovery and audit replay.
type Checkpoint struct {
	RunID         string   `json:"run_id"`
	TaskID        string   `json:"task_id"`
	Stage         Stage    `json:"stage"`
	Attempt       int      `json:"attempt"`
	AllowedTools  []string `json:"allowed_tools"`
	Reason        string   `json:"reason,omitempty"`
	Timestamp     string   `json:"timestamp"`
}

// WorkerRequest supplies scoped context and prior failure diagnostics to a coding Worker (Module 4).
type WorkerRequest struct {
	RunID            string     `json:"run_id"`
	WorkItem         WorkItem   `json:"work_item"`
	Attempt          int        `json:"attempt"`
	InjectedAssets   []AssetRef `json:"injected_assets,omitempty"`
	PriorDiagnostics []string   `json:"prior_diagnostics,omitempty"`
}

// WorkerResult captures structured output from one pluggable coding execution attempt.
type WorkerResult struct {
	ModifiedFiles     []string `json:"modified_files,omitempty"`
	PatchSummary      string   `json:"patch_summary,omitempty"`
	FallbackTriggered bool     `json:"fallback_triggered,omitempty"`
	FallbackModel     string   `json:"fallback_model,omitempty"`
	PatchPath         string   `json:"patch_path,omitempty"`
	PatchBytes        int      `json:"patch_bytes,omitempty"`
	DeliveryBranch    string   `json:"delivery_branch,omitempty"`
	ModelID           string   `json:"model_id,omitempty"`
	InputTokens       int      `json:"input_tokens,omitempty"`
	CachedInputTokens int      `json:"cached_input_tokens,omitempty"`
	OutputTokens      int      `json:"output_tokens,omitempty"`
}

// Worker abstracts any coding backend (Codex, Claude Code, Antigravity, vLLM, or deterministic test worker).
type Worker interface {
	Execute(ctx context.Context, req WorkerRequest) (WorkerResult, error)
}

// GateCommand defines one deterministic L1/L2/L3 verification check (Module 5).
type GateCommand struct {
	Level   string        `json:"level"` // "L1" | "L2" | "L3"
	Name    string        `json:"name"`
	Argv    []string      `json:"argv"`
	Timeout time.Duration `json:"timeout,omitempty"`
}

// GateCheckResult records one executed gate outcome.
type GateCheckResult struct {
	Level      string `json:"level"`
	Name       string `json:"name"`
	Passed     bool   `json:"passed"`
	Command    string `json:"command"`
	Summary    string `json:"summary"`
	DurationMS int64  `json:"duration_ms"`
}

// GateVerifier executes L1/L2/L3 verification checks deterministically.
type GateVerifier interface {
	Verify(ctx context.Context, attempt int, modifiedFiles []string) ([]GateCheckResult, error)
}

// CommandGateVerifier runs real argv commands (no shell interpolation) inside RepoRoot.
type CommandGateVerifier struct {
	RepoRoot string
	Commands []GateCommand
}

func (v *CommandGateVerifier) Verify(ctx context.Context, _ int, _ []string) ([]GateCheckResult, error) {
	results := make([]GateCheckResult, 0, len(v.Commands))
	for _, g := range v.Commands {
		if len(g.Argv) == 0 {
			return nil, fmt.Errorf("gate %q has empty argv", g.Name)
		}
		timeout := g.Timeout
		if timeout <= 0 {
			timeout = 60 * time.Second
		}
		gCtx, cancel := context.WithTimeout(ctx, timeout)
		start := time.Now()
		cmd := exec.CommandContext(gCtx, g.Argv[0], g.Argv[1:]...)
		cmd.Dir = v.RepoRoot
		var out bytes.Buffer
		cmd.Stdout = &out
		cmd.Stderr = &out
		err := cmd.Run()
		durMS := time.Since(start).Milliseconds()
		cancel()

		summary := firstNonEmptyLines(out.String(), 3, 280)
		if err != nil && summary == "" {
			summary = err.Error()
		}
		results = append(results, GateCheckResult{
			Level:      g.Level,
			Name:       g.Name,
			Passed:     err == nil,
			Command:    strings.Join(g.Argv, " "),
			Summary:    summary,
			DurationMS: durMS,
		})
	}
	return results, nil
}

func firstNonEmptyLines(raw string, maxLines, maxChars int) string {
	var lines []string
	sc := bufio.NewScanner(strings.NewReader(raw))
	for sc.Scan() {
		ln := strings.TrimSpace(sc.Text())
		if ln != "" {
			lines = append(lines, ln)
			if len(lines) >= maxLines {
				break
			}
		}
	}
	joined := strings.Join(lines, " | ")
	if len(joined) > maxChars {
		return joined[:maxChars] + "..."
	}
	return joined
}

// ProofBundle is the human-facing Proof-of-Work delivery artifact (UI, problem, real evals, rollback).
type ProofBundle struct {
	RunID          string                  `json:"run_id"`
	TaskID         string                  `json:"task_id"`
	Title          string                  `json:"title"`
	Tier           RiskTier                `json:"tier"`
	FastLane       bool                    `json:"fast_lane"`
	Passed         bool                    `json:"passed"`
	Attempts       int                     `json:"attempts"`
	ProblemSolved  string                  `json:"problem_solved"`
	ModifiedFiles  []string                `json:"modified_files,omitempty"`
	Gates          []GateCheckResult       `json:"gates"`
	InjectedAssets []AssetRef              `json:"injected_assets,omitempty"`
	Attribution    domain.TrialAttribution `json:"attribution"`
	TripReason     string                  `json:"trip_reason,omitempty"`
	BaseCommit     string                  `json:"base_commit,omitempty"`
	PatchRelPath   string                  `json:"patch_rel_path,omitempty"`
	DeliveryBranch string                  `json:"delivery_branch,omitempty"`
	TamperChecked  bool                    `json:"tamper_checked,omitempty"`
	Budget         *BudgetSummary          `json:"budget,omitempty"`
	VisualHealth   *VisualHealthReport     `json:"visual_health,omitempty"`
	CreatedAt      string                  `json:"created_at"`
}

// TicketNode models one vertical slice in runs/dispatch/<run_id>/plan.json.
type TicketNode struct {
	ID         string   `json:"id"`
	Title      string   `json:"title"`
	Stage      Stage    `json:"stage"`
	OwnedPaths []string `json:"owned_paths,omitempty"`
	DependsOn  []string `json:"depends_on,omitempty"`
}

// DispatchPlan is the Web-ready artifact stored at runs/dispatch/<run_id>/plan.json.
type DispatchPlan struct {
	RunID            string            `json:"run_id"`
	TaskID           string            `json:"task_id"`
	Title            string            `json:"title"`
	Source           string            `json:"source"`
	Tier             RiskTier          `json:"tier"`
	FastLane         bool              `json:"fast_lane"`
	CurrentStage     Stage             `json:"current_stage"`
	OwnedPaths       []string          `json:"owned_paths,omitempty"`
	InjectedAssetIDs []string          `json:"injected_asset_ids,omitempty"`
	Tickets          []TicketNode      `json:"tickets"`
	Gates            []GateCheckResult `json:"gates,omitempty"`
	UpdatedAt        string            `json:"updated_at"`
}

// EvolutionEntry is one append-only causal line in runs/evolution.jsonl (Module 6).
type EvolutionEntry struct {
	SchemaVersion            string                 `json:"schema_version"`
	RunID                    string                 `json:"run_id"`
	TaskID                   string                 `json:"task_id"`
	Title                    string                 `json:"title"`
	TriggerSource            string                 `json:"trigger_source"`
	Tier                     RiskTier               `json:"tier"`
	FastLane                 bool                   `json:"fast_lane"`
	Status                   string                 `json:"status"` // "delivered" | "tripped" | "blocked" | "human_fixup"
	Attempts                 int                    `json:"attempts"`
	GatesPassed              int                    `json:"gates_passed"`
	GatesTotal               int                    `json:"gates_total"`
	FailureCategory          domain.FailureCategory `json:"failure_category,omitempty"`
	FallbackTriggered        bool                   `json:"fallback_triggered,omitempty"`
	ValidForFormalComparison bool                   `json:"valid_for_formal_comparison"`
	InjectedAssetIDs         []string               `json:"injected_asset_ids,omitempty"`
	ProofBundleRelPath       string                 `json:"proof_bundle_rel_path,omitempty"`
	PatchRelPath             string                 `json:"patch_rel_path,omitempty"`
	DeliveryBranch           string                 `json:"delivery_branch,omitempty"`
	TamperChecked            bool                   `json:"tamper_checked,omitempty"`
	Budget                   *BudgetSummary         `json:"budget,omitempty"`
	HumanFixupLines          int                    `json:"human_fixup_lines,omitempty"`
	FixupSummary             string                 `json:"fixup_summary,omitempty"`
	DraftRelPath             string                 `json:"draft_rel_path,omitempty"`
	RecordedAt               string                 `json:"recorded_at"`
}

// AppendEvolutionEntry atomically appends one JSONL record to runs/evolution.jsonl.
func AppendEvolutionEntry(evolutionPath string, entry EvolutionEntry) error {
	if strings.TrimSpace(evolutionPath) == "" {
		return errors.New("evolution path is required")
	}
	if entry.SchemaVersion == "" {
		entry.SchemaVersion = EvolutionSchemaVersion
	}
	if entry.RecordedAt == "" {
		entry.RecordedAt = time.Now().UTC().Format(time.RFC3339)
	}
	if err := os.MkdirAll(filepath.Dir(evolutionPath), 0o755); err != nil {
		return err
	}
	raw, err := json.Marshal(entry)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(evolutionPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(append(raw, '\n'))
	return err
}

// RecordHumanFixup computes implicit human overrides between an agent patch and final merged patch.
func RecordHumanFixup(evolutionPath, runID, taskID, title, agentPatch, mergedPatch string, injectedAssetIDs []string) (EvolutionEntry, error) {
	agentLines := splitNonEmptyLines(agentPatch)
	mergedLines := splitNonEmptyLines(mergedPatch)
	agentSet := make(map[string]int, len(agentLines))
	for _, ln := range agentLines {
		agentSet[ln]++
	}
	changedCount := 0
	var sample []string
	for _, ln := range mergedLines {
		if agentSet[ln] > 0 {
			agentSet[ln]--
		} else {
			changedCount++
			if len(sample) < 3 {
				sample = append(sample, ln)
			}
		}
	}
	for _, rem := range agentSet {
		changedCount += rem
	}

	summary := "merged without manual fixup"
	cat := domain.FailureNone
	if changedCount > 0 {
		summary = fmt.Sprintf("human modified %d line(s) before merge: %s", changedCount, strings.Join(sample, " ; "))
		cat = domain.FailureIntentGap
	}

	entry := EvolutionEntry{
		SchemaVersion:            EvolutionSchemaVersion,
		RunID:                    runID,
		TaskID:                   taskID,
		Title:                    title,
		TriggerSource:            "human_fixup_diff",
		Tier:                     TierL2Standard,
		Status:                   "human_fixup",
		FailureCategory:          cat,
		ValidForFormalComparison: true,
		InjectedAssetIDs:         append([]string(nil), injectedAssetIDs...),
		HumanFixupLines:          changedCount,
		FixupSummary:             summary,
		RecordedAt:               time.Now().UTC().Format(time.RFC3339),
	}
	if err := AppendEvolutionEntry(evolutionPath, entry); err != nil {
		return EvolutionEntry{}, err
	}
	return entry, nil
}

func splitNonEmptyLines(s string) []string {
	var out []string
	for _, ln := range strings.Split(strings.ReplaceAll(s, "\r\n", "\n"), "\n") {
		trimmed := strings.TrimSpace(ln)
		if trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}
