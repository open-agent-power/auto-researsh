package sweflow

import (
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

// EngineConfig wires the 6 abstracted SWE lifecycle modules with explicit dependency injection.
type EngineConfig struct {
	RepoRoot            string
	RunsDir             string
	Guard               ProjectGuard
	Assets              AssetContextProvider
	Worker              Worker
	Verifier            GateVerifier
	MaxSelfHealAttempts int
	RecipeID            string
}

// Engine orchestrates the full closed-loop SWE automation flow without mid-flight human interruption.
type Engine struct {
	cfg EngineConfig
}

// RunOutcome aggregates all durable artifacts produced by one Engine.Run invocation.
type RunOutcome struct {
	RunID        string         `json:"run_id"`
	Triage       TriageDecision `json:"triage"`
	FinalStage   Stage          `json:"final_stage"`
	Checkpoints  []Checkpoint   `json:"checkpoints"`
	Plan         DispatchPlan   `json:"plan"`
	Proof        ProofBundle    `json:"proof"`
	Evolution    EvolutionEntry `json:"evolution"`
	DispatchDir  string         `json:"dispatch_dir"`
}

// NewEngine validates config and constructs a concurrency-safe SWE automation engine.
func NewEngine(cfg EngineConfig) (*Engine, error) {
	if strings.TrimSpace(cfg.RepoRoot) == "" {
		return nil, errors.New("RepoRoot is required")
	}
	if strings.TrimSpace(cfg.RunsDir) == "" {
		cfg.RunsDir = filepath.Join(cfg.RepoRoot, "runs")
	}
	if cfg.MaxSelfHealAttempts <= 0 {
		cfg.MaxSelfHealAttempts = 3
	}
	if strings.TrimSpace(cfg.RecipeID) == "" {
		cfg.RecipeID = "R-SWE-FLOW-v2.1"
	}
	if cfg.Worker == nil {
		return nil, errors.New("Worker implementation is required")
	}
	if cfg.Verifier == nil {
		return nil, errors.New("GateVerifier implementation is required")
	}
	return &Engine{cfg: cfg}, nil
}

// Run executes the deterministic 6-module SWE automation pipeline end-to-end.
func (e *Engine) Run(ctx context.Context, runID string, item WorkItem) (*RunOutcome, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(runID) == "" || strings.ContainsAny(runID, `/\`) || strings.Contains(runID, "..") {
		return nil, fmt.Errorf("invalid run_id %q", runID)
	}
	if strings.TrimSpace(item.ID) == "" || strings.TrimSpace(item.Title) == "" {
		return nil, errors.New("work item ID and Title are required")
	}

	dispatchDir := filepath.Join(e.cfg.RunsDir, "dispatch", runID)
	if err := os.MkdirAll(dispatchDir, 0o755); err != nil {
		return nil, err
	}
	evolutionPath := filepath.Join(e.cfg.RunsDir, "evolution.jsonl")

	var checkpoints []Checkpoint
	recordStage := func(stage Stage, attempt int, reason string) error {
		cp := Checkpoint{
			RunID:        runID,
			TaskID:       item.ID,
			Stage:        stage,
			Attempt:      attempt,
			AllowedTools: AllowedToolsForState(stage),
			Reason:       reason,
			Timestamp:    time.Now().UTC().Format(time.RFC3339),
		}
		checkpoints = append(checkpoints, cp)
		return writeJSONFile(filepath.Join(dispatchDir, "checkpoint.json"), checkpoints)
	}

	if err := recordStage(StateIntake, 0, "work item admitted"); err != nil {
		return nil, err
	}

	// Module 1: Deterministic Intake & Risk Triage
	triage := Triage(item)
	if triage.Blocked {
		return e.finalizeBlocked(runID, item, triage, checkpoints, dispatchDir, evolutionPath, triage.BlockReason)
	}

	// Module 2a: Explicit Non-Goals veto
	if err := CheckNonGoals(item, e.cfg.Guard); err != nil {
		triage.Blocked = true
		triage.BlockReason = err.Error()
		return e.finalizeBlocked(runID, item, triage, checkpoints, dispatchDir, evolutionPath, err.Error())
	}

	// Module 2b: Scoped SWE Craft Asset recall
	var assets []AssetRef
	if e.cfg.Assets != nil {
		recalled, err := e.cfg.Assets.Recall(ctx, item, e.cfg.Guard.MountedVerticals)
		if err != nil {
			return nil, fmt.Errorf("recall SWE assets: %w", err)
		}
		assets = recalled
	}
	assetIDs := make([]string, 0, len(assets))
	for _, a := range assets {
		assetIDs = append(assetIDs, a.ID)
	}

	// Module 3: L1 Fast Lane skips PREFLIGHT; L2/L3 enters PREFLIGHT once before autopilot.
	if !triage.FastLane {
		if err := recordStage(StatePreflight, 0, "L2/L3 preflight context & asset lock"); err != nil {
			return nil, err
		}
	}

	policy := PolicyMiddleware{
		Tier:       triage.Tier,
		OwnedPaths: triage.NormalizedOwnedPaths,
	}

	plan := DispatchPlan{
		RunID:            runID,
		TaskID:           item.ID,
		Title:            item.Title,
		Source:           item.Source,
		Tier:             triage.Tier,
		FastLane:         triage.FastLane,
		CurrentStage:     StateExecuting,
		OwnedPaths:       triage.NormalizedOwnedPaths,
		InjectedAssetIDs: assetIDs,
		Tickets: []TicketNode{
			{
				ID:         item.ID + "-T1",
				Title:      item.Title,
				Stage:      StateExecuting,
				OwnedPaths: triage.NormalizedOwnedPaths,
			},
		},
		UpdatedAt: time.Now().UTC().Format(time.RFC3339),
	}
	if err := writeJSONFile(filepath.Join(dispatchDir, "plan.json"), plan); err != nil {
		return nil, err
	}

	// Module 4 & 5: Autonomous Background Execution + Internal Self-Heal Loop (zero human interruption)
	var (
		lastResult       WorkerResult
		lastGates        []GateCheckResult
		priorDiagnostics []string
		allPassed        bool
		attemptsUsed     int
		tripReason       string
		infraErr         bool
		toolErrCount     int
	)

	for attempt := 1; attempt <= e.cfg.MaxSelfHealAttempts; attempt++ {
		attemptsUsed = attempt
		if err := recordStage(StateExecuting, attempt, fmt.Sprintf("autopilot execution attempt %d", attempt)); err != nil {
			return nil, err
		}

		res, execErr := e.cfg.Worker.Execute(ctx, WorkerRequest{
			RunID:            runID,
			WorkItem:         item,
			Attempt:          attempt,
			InjectedAssets:   assets,
			PriorDiagnostics: append([]string(nil), priorDiagnostics...),
		})
		if execErr != nil {
			infraErr = true
			priorDiagnostics = append(priorDiagnostics, fmt.Sprintf("attempt %d worker error: %v", attempt, execErr))
			tripReason = fmt.Sprintf("worker failed on attempt %d: %v", attempt, execErr)
			continue
		}
		lastResult = res

		// Hard PolicyMiddleware enforcement on all modified files before verification
		var policyErrs []string
		for _, mf := range res.ModifiedFiles {
			if err := policy.CheckWrite(StateExecuting, mf, false); err != nil {
				policyErrs = append(policyErrs, err.Error())
			}
		}
		if len(policyErrs) > 0 {
			toolErrCount += len(policyErrs)
			priorDiagnostics = append(priorDiagnostics, policyErrs...)
			tripReason = strings.Join(policyErrs, "; ")
			continue
		}

		if err := recordStage(StateVerifying, attempt, fmt.Sprintf("running L1/L2/L3 gates attempt %d", attempt)); err != nil {
			return nil, err
		}
		gates, verErr := e.cfg.Verifier.Verify(ctx, attempt, res.ModifiedFiles)
		if verErr != nil {
			infraErr = true
			priorDiagnostics = append(priorDiagnostics, fmt.Sprintf("attempt %d verifier error: %v", attempt, verErr))
			tripReason = fmt.Sprintf("verifier error: %v", verErr)
			continue
		}
		lastGates = gates

		var failedGateMsgs []string
		for _, g := range gates {
			if !g.Passed {
				failedGateMsgs = append(failedGateMsgs, fmt.Sprintf("[%s/%s] %s", g.Level, g.Name, g.Summary))
			}
		}
		if len(failedGateMsgs) == 0 {
			allPassed = true
			tripReason = ""
			break
		}
		priorDiagnostics = append(priorDiagnostics, failedGateMsgs...)
		tripReason = fmt.Sprintf("gates failed after %d attempt(s): %s", attempt, strings.Join(failedGateMsgs, "; "))
	}

	finalStage := StateDelivered
	statusLabel := "delivered"
	if !allPassed {
		finalStage = StateTripped
		statusLabel = "tripped"
	}
	if err := recordStage(finalStage, attemptsUsed, statusLabel); err != nil {
		return nil, err
	}

	gatesPassed := 0
	for _, g := range lastGates {
		if g.Passed {
			gatesPassed++
		}
	}

	failCat := domain.ClassifySWEFailure(domain.EvalRequest{
		Passed:         allPassed,
		InfraError:     infraErr,
		ToolErrorCount: toolErrCount,
	})
	attr := domain.TrialAttribution{
		RunID:             runID,
		TaskID:            item.ID,
		RecipeID:          e.cfg.RecipeID,
		Passed:            allPassed,
		FallbackTriggered: lastResult.FallbackTriggered,
		FallbackModel:     lastResult.FallbackModel,
		FailureCategory:   failCat,
	}

	nowISO := time.Now().UTC().Format(time.RFC3339)
	plan.CurrentStage = finalStage
	plan.Gates = lastGates
	plan.UpdatedAt = nowISO
	if len(plan.Tickets) > 0 {
		plan.Tickets[0].Stage = finalStage
	}
	if err := writeJSONFile(filepath.Join(dispatchDir, "plan.json"), plan); err != nil {
		return nil, err
	}

	proof := ProofBundle{
		RunID:          runID,
		TaskID:         item.ID,
		Title:          item.Title,
		Tier:           triage.Tier,
		FastLane:       triage.FastLane,
		Passed:         allPassed,
		Attempts:       attemptsUsed,
		ProblemSolved:  item.Title,
		ModifiedFiles:  lastResult.ModifiedFiles,
		Gates:          lastGates,
		InjectedAssets: assets,
		Attribution:    attr,
		TripReason:     tripReason,
		BaseCommit:     gitShortHead(e.cfg.RepoRoot),
		CreatedAt:      nowISO,
	}
	proofFile := filepath.Join(dispatchDir, "proof_bundle.json")
	if err := writeJSONFile(proofFile, proof); err != nil {
		return nil, err
	}

	proofRel := filepath.ToSlash(filepath.Join("dispatch", runID, "proof_bundle.json"))
	evo := EvolutionEntry{
		SchemaVersion:            EvolutionSchemaVersion,
		RunID:                    runID,
		TaskID:                   item.ID,
		Title:                    item.Title,
		TriggerSource:            item.Source,
		Tier:                     triage.Tier,
		FastLane:                 triage.FastLane,
		Status:                   statusLabel,
		Attempts:                 attemptsUsed,
		GatesPassed:              gatesPassed,
		GatesTotal:               len(lastGates),
		FailureCategory:          failCat,
		FallbackTriggered:        lastResult.FallbackTriggered,
		ValidForFormalComparison: attr.ValidForFormalComparison(),
		InjectedAssetIDs:         assetIDs,
		ProofBundleRelPath:       proofRel,
		RecordedAt:               nowISO,
	}
	if err := AppendEvolutionEntry(evolutionPath, evo); err != nil {
		return nil, err
	}

	return &RunOutcome{
		RunID:       runID,
		Triage:      triage,
		FinalStage:  finalStage,
		Checkpoints: checkpoints,
		Plan:        plan,
		Proof:       proof,
		Evolution:   evo,
		DispatchDir: dispatchDir,
	}, nil
}

func (e *Engine) finalizeBlocked(
	runID string,
	item WorkItem,
	triage TriageDecision,
	checkpoints []Checkpoint,
	dispatchDir string,
	evolutionPath string,
	reason string,
) (*RunOutcome, error) {
	nowISO := time.Now().UTC().Format(time.RFC3339)
	cp := Checkpoint{
		RunID:        runID,
		TaskID:       item.ID,
		Stage:        StateTripped,
		Attempt:      0,
		AllowedTools: AllowedToolsForState(StateTripped),
		Reason:       reason,
		Timestamp:    nowISO,
	}
	checkpoints = append(checkpoints, cp)
	if err := writeJSONFile(filepath.Join(dispatchDir, "checkpoint.json"), checkpoints); err != nil {
		return nil, err
	}
	plan := DispatchPlan{
		RunID:        runID,
		TaskID:       item.ID,
		Title:        item.Title,
		Source:       item.Source,
		Tier:         triage.Tier,
		FastLane:     false,
		CurrentStage: StateTripped,
		OwnedPaths:   triage.NormalizedOwnedPaths,
		Tickets: []TicketNode{
			{ID: item.ID + "-T1", Title: item.Title, Stage: StateTripped, OwnedPaths: triage.NormalizedOwnedPaths},
		},
		UpdatedAt: nowISO,
	}
	if err := writeJSONFile(filepath.Join(dispatchDir, "plan.json"), plan); err != nil {
		return nil, err
	}
	proof := ProofBundle{
		RunID:         runID,
		TaskID:        item.ID,
		Title:         item.Title,
		Tier:          triage.Tier,
		FastLane:      false,
		Passed:        false,
		Attempts:      0,
		ProblemSolved: item.Title,
		TripReason:    reason,
		BaseCommit:    gitShortHead(e.cfg.RepoRoot),
		CreatedAt:     nowISO,
		Attribution: domain.TrialAttribution{
			RunID:           runID,
			TaskID:          item.ID,
			RecipeID:        e.cfg.RecipeID,
			Passed:          false,
			FailureCategory: domain.FailureIntentGap,
		},
	}
	if err := writeJSONFile(filepath.Join(dispatchDir, "proof_bundle.json"), proof); err != nil {
		return nil, err
	}
	evo := EvolutionEntry{
		SchemaVersion:            EvolutionSchemaVersion,
		RunID:                    runID,
		TaskID:                   item.ID,
		Title:                    item.Title,
		TriggerSource:            item.Source,
		Tier:                     triage.Tier,
		Status:                   "blocked",
		FailureCategory:          domain.FailureIntentGap,
		ValidForFormalComparison: true,
		ProofBundleRelPath:       filepath.ToSlash(filepath.Join("dispatch", runID, "proof_bundle.json")),
		RecordedAt:               nowISO,
	}
	if err := AppendEvolutionEntry(evolutionPath, evo); err != nil {
		return nil, err
	}
	return &RunOutcome{
		RunID:       runID,
		Triage:      triage,
		FinalStage:  StateTripped,
		Checkpoints: checkpoints,
		Plan:        plan,
		Proof:       proof,
		Evolution:   evo,
		DispatchDir: dispatchDir,
	}, nil
}

func writeJSONFile(path string, v any) error {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(raw, '\n'), 0o644)
}

func gitShortHead(repoRoot string) string {
	cmd := exec.Command("git", "rev-parse", "--short", "HEAD")
	cmd.Dir = repoRoot
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}
