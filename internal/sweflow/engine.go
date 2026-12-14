package sweflow

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

var attemptNumRe = regexp.MustCompile(`\battempt\s+\d+\b`)

// EngineConfig wires the 6 abstracted SWE lifecycle modules with explicit dependency injection.
type EngineConfig struct {
	RepoRoot                string
	RunsDir                 string
	Guard                   ProjectGuard
	Assets                  AssetContextProvider
	Worker                  Worker
	Verifier                GateVerifier
	VisualProof             VisualProofCapturer
	VisualWebDir            string
	VisualHealthURL         string
	MaxSelfHealAttempts     int
	RecipeID                string
	ImmutablePaths          []string
	MaxRunUSD               float64
	DailyCapUSD             float64
	MaxConsecutiveSameError int
	PricingCatalogPath      string
	NotifyDir               string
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
	Proof        ProofBundle         `json:"proof"`
	Evolution    EvolutionEntry      `json:"evolution"`
	VisualHealth *VisualHealthReport `json:"visual_health,omitempty"`
	DispatchDir  string              `json:"dispatch_dir"`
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
	if cfg.MaxConsecutiveSameError == 0 {
		cfg.MaxConsecutiveSameError = 2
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

	// Module 2b: Scoped SWE Craft Asset recall (with online telemetry weighting from RunsDir)
	var assets []AssetRef
	if e.cfg.Assets != nil {
		provider := e.cfg.Assets
		if vp, ok := provider.(*VaultCLIAssetProvider); ok && strings.TrimSpace(vp.RunsDir) == "" {
			cp := *vp
			cp.RunsDir = e.cfg.RunsDir
			provider = &cp
		}
		recalled, err := provider.Recall(ctx, item, e.cfg.Guard.MountedVerticals)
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
	_ = writeJSONFile(filepath.Join(dispatchDir, "task_input.json"), map[string]any{
		"run_id":      runID,
		"task_id":     item.ID,
		"title":       item.Title,
		"stack":       item.Stack,
		"tier":        triage.Tier,
		"owned_paths": triage.NormalizedOwnedPaths,
	})

	traceEvents := make([]map[string]any, 0, 12)
	appendTrace := func(evType string, payload map[string]any) {
		traceEvents = append(traceEvents, map[string]any{
			"seq":       len(traceEvents) + 1,
			"run_id":    runID,
			"type":      evType,
			"timestamp": time.Now().UTC().Format(time.RFC3339),
			"payload":   payload,
		})
	}
	appendTrace("triage", map[string]any{
		"tier":        triage.Tier,
		"fast_lane":   triage.FastLane,
		"owned_paths": triage.NormalizedOwnedPaths,
	})
	appendTrace("asset_recall", map[string]any{
		"hit_ids": assetIDs,
	})

	// Load optional pricing catalog before execution so invalid config fails fast.
	var pricingCatalog PricingCatalog
	if strings.TrimSpace(e.cfg.PricingCatalogPath) != "" {
		cat, err := LoadPricingCatalog(e.cfg.PricingCatalogPath)
		if err != nil {
			return nil, fmt.Errorf("load pricing catalog: %w", err)
		}
		pricingCatalog = cat
	}

	// Capture SHA-256 baseline of immutable judge/enforcer paths before any worker attempt.
	var (
		immutableSnap ImmutableSnapshot
		hasSnap       bool
	)
	if len(e.cfg.ImmutablePaths) > 0 {
		snap, err := CaptureImmutableSnapshot(e.cfg.RepoRoot, e.cfg.ImmutablePaths)
		if err != nil {
			return nil, fmt.Errorf("capture immutable snapshot: %w", err)
		}
		immutableSnap = snap
		hasSnap = true
	}

	// Module 4 & 5: Autonomous Background Execution + Internal Self-Heal Loop (zero human interruption)
	var (
		lastResult         WorkerResult
		lastGates          []GateCheckResult
		lastVisualHealth   *VisualHealthReport
		priorDiagnostics   []string
		allPassed          bool
		attemptsUsed       int
		tripReason         string
		infraErr           bool
		toolErrCount       int
		tamperChecked      bool
		lastErrSig         string
		consecutiveSameErr int
		createdBranches    []string

		anyTelemetry      bool
		anyPendingPricing bool
		lastModelID       string
		totalInputTok     int
		totalCachedTok    int
		totalOutputTok    int
		settledTotalUSD   float64
		cacheSavedTotal   float64
	)

	recordAttemptUsage := func(res WorkerResult) {
		if strings.TrimSpace(res.ModelID) == "" && res.InputTokens == 0 && res.CachedInputTokens == 0 && res.OutputTokens == 0 {
			return
		}
		anyTelemetry = true
		if strings.TrimSpace(res.ModelID) != "" {
			lastModelID = strings.TrimSpace(res.ModelID)
		}
		totalInputTok += res.InputTokens
		totalCachedTok += res.CachedInputTokens
		totalOutputTok += res.OutputTokens
		est := pricingCatalog.Estimate(res.ModelID, res.InputTokens, res.CachedInputTokens, res.OutputTokens)
		if est.PricingStatus == PricingStatusSettled && est.SettledUSD != nil {
			settledTotalUSD = roundUSD(settledTotalUSD + *est.SettledUSD)
			cacheSavedTotal = roundUSD(cacheSavedTotal + est.CacheSavedUSD)
		} else {
			anyPendingPricing = true
		}
	}

	recordFailureSignature := func(sig string) bool {
		if e.cfg.MaxConsecutiveSameError <= 0 {
			return false
		}
		norm := normalizeFailureSignature(sig)
		if norm != "" && norm == lastErrSig {
			consecutiveSameErr++
		} else {
			lastErrSig = norm
			consecutiveSameErr = 1
		}
		return consecutiveSameErr >= e.cfg.MaxConsecutiveSameError
	}

	for attempt := 1; attempt <= e.cfg.MaxSelfHealAttempts; attempt++ {
		attemptsUsed = attempt
		if err := recordStage(StateExecuting, attempt, fmt.Sprintf("autopilot execution attempt %d", attempt)); err != nil {
			return nil, err
		}

		activeWorker := e.cfg.Worker
		if cw, ok := activeWorker.(*CommandWorker); ok {
			cp := *cw
			if strings.TrimSpace(cp.PatchOutputPath) == "" {
				cp.PatchOutputPath = filepath.Join(dispatchDir, "changes.patch")
			}
			if hasSnap && cp.ImmutableCheck == nil {
				snapCopy := immutableSnap
				cp.ImmutableCheck = &snapCopy
			}
			activeWorker = &cp
		}

		res, execErr := activeWorker.Execute(ctx, WorkerRequest{
			RunID:            runID,
			WorkItem:         item,
			Attempt:          attempt,
			InjectedAssets:   assets,
			PriorDiagnostics: append([]string(nil), priorDiagnostics...),
		})
		if execErr != nil {
			var tamperErr *TamperError
			if errors.As(execErr, &tamperErr) {
				tamperChecked = true
				toolErrCount++
				tripReason = fmt.Sprintf("immutable judge path tampered on attempt %d: %s", attempt, tamperErr.Error())
				break
			}
			infraErr = true
			priorDiagnostics = append(priorDiagnostics, fmt.Sprintf("attempt %d worker error: %v", attempt, execErr))
			tripReason = fmt.Sprintf("worker failed on attempt %d: %v", attempt, execErr)
			if recordFailureSignature("worker:" + execErr.Error()) {
				tripReason = fmt.Sprintf("anti-thrash fuse tripped after %d consecutive identical failures: %s", consecutiveSameErr, tripReason)
				break
			}
			continue
		}
		lastResult = res
		for _, mf := range res.ModifiedFiles {
			appendTrace("aci_apply_edit", map[string]any{
				"path":             mf,
				"diagnostic_count": 0,
				"attempt":          attempt,
			})
		}
		if res.DeliveryBranch != "" {
			createdBranches = append(createdBranches, res.DeliveryBranch)
		}
		recordAttemptUsage(res)

		// Immutable judge/enforcer path verification BEFORE running any gates.
		if hasSnap {
			tamperChecked = true
			if err := VerifyImmutableSnapshot(e.cfg.RepoRoot, immutableSnap); err != nil {
				toolErrCount++
				tripReason = fmt.Sprintf("immutable judge path tampered on attempt %d: %v", attempt, err)
				break
			}
			if err := VerifyModifiedFilesAgainstImmutable(res.ModifiedFiles, immutableSnap.Paths); err != nil {
				toolErrCount++
				tripReason = fmt.Sprintf("immutable judge path tampered on attempt %d: %v", attempt, err)
				break
			}
		}

		// Budget fuse check when settled cost exceeds configured MaxRunUSD.
		if e.cfg.MaxRunUSD > 0 && !anyPendingPricing && settledTotalUSD > e.cfg.MaxRunUSD {
			tripReason = fmt.Sprintf("budget fuse tripped on attempt %d: settled cost $%.4f exceeds max_run_usd $%.4f", attempt, settledTotalUSD, e.cfg.MaxRunUSD)
			break
		}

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
			if recordFailureSignature("policy:" + tripReason) {
				tripReason = fmt.Sprintf("anti-thrash fuse tripped after %d consecutive identical failures: %s", consecutiveSameErr, tripReason)
				break
			}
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
			if recordFailureSignature("verifier:" + verErr.Error()) {
				tripReason = fmt.Sprintf("anti-thrash fuse tripped after %d consecutive identical failures: %s", consecutiveSameErr, tripReason)
				break
			}
			continue
		}
		if HasFrontendChanges(res.ModifiedFiles) {
			capturer := e.cfg.VisualProof
			if capturer == nil {
				capturer = &DefaultVisualProofCapturer{}
			}
			vh, vhErr := capturer.Capture(ctx, VisualProofRequest{
				RepoRoot:      e.cfg.RepoRoot,
				DispatchDir:   dispatchDir,
				RunID:         runID,
				ModifiedFiles: res.ModifiedFiles,
				HealthURL:     e.cfg.VisualHealthURL,
				WebDir:        e.cfg.VisualWebDir,
			})
			if vhErr != nil {
				gates = append(gates, GateCheckResult{
					Level:   "L2",
					Name:    "visual-dom-health",
					Passed:  false,
					Command: "visual_proof:error",
					Summary: vhErr.Error(),
				})
			} else {
				vhCopy := vh
				lastVisualHealth = &vhCopy
				_ = writeJSONFile(filepath.Join(dispatchDir, "visual_health.json"), vhCopy)
				appendTrace("visual_proof", map[string]any{
					"status":          vh.Status,
					"capture_mode":    vh.CaptureMode,
					"passed":          vh.Passed,
					"after_proof_rel": vh.AfterProofRel,
					"attempt":         attempt,
				})
				summary := fmt.Sprintf("status=%s mode=%s html=%v refs_valid=%v", vh.Status, vh.CaptureMode, vh.DOMMetrics.HTMLExists, vh.DOMMetrics.AssetRefsValid)
				if !vh.Passed && len(vh.Errors) > 0 {
					summary += " errors=" + strings.Join(vh.Errors, "; ")
				}
				gates = append(gates, GateCheckResult{
					Level:   "L2",
					Name:    "visual-dom-health",
					Passed:  vh.Passed,
					Command: "visual_proof:" + vh.CaptureMode,
					Summary: summary,
				})
			}
		}
		lastGates = gates

		var failedGateMsgs []string
		for _, g := range gates {
			exitCode := 0
			if !g.Passed {
				exitCode = 1
			}
			appendTrace("aci_run_shell", map[string]any{
				"level":     g.Level,
				"gate":      g.Name,
				"exit_code": exitCode,
				"attempt":   attempt,
			})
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
		joinedFail := strings.Join(failedGateMsgs, "; ")
		tripReason = fmt.Sprintf("gates failed after %d attempt(s): %s", attempt, joinedFail)
		if recordFailureSignature("gates:" + joinedFail) {
			tripReason = fmt.Sprintf("anti-thrash fuse tripped after %d consecutive identical failures: %s", consecutiveSameErr, joinedFail)
			break
		}
	}

	finalDeliveryBranch := ""
	if allPassed {
		finalDeliveryBranch = lastResult.DeliveryBranch
	}
	for _, br := range createdBranches {
		if br != "" && br != finalDeliveryBranch {
			deleteLocalBranch(e.cfg.RepoRoot, br)
		}
	}

	var patchRelPath string
	if lastResult.PatchPath != "" && lastResult.PatchBytes > 0 {
		if rel, err := filepath.Rel(e.cfg.RunsDir, lastResult.PatchPath); err == nil && !strings.HasPrefix(rel, "..") {
			patchRelPath = filepath.ToSlash(rel)
		} else {
			patchRelPath = filepath.ToSlash(lastResult.PatchPath)
		}
	}

	var budgetSummary *BudgetSummary
	if anyTelemetry || e.cfg.MaxRunUSD > 0 || e.cfg.DailyCapUSD > 0 || strings.TrimSpace(e.cfg.PricingCatalogPath) != "" {
		bs := &BudgetSummary{
			ModelID:           lastModelID,
			InputTokens:       totalInputTok,
			CachedInputTokens: totalCachedTok,
			OutputTokens:      totalOutputTok,
			CacheSavedUSD:     cacheSavedTotal,
			DailyCapUSD:       e.cfg.DailyCapUSD,
			MaxRunUSD:         e.cfg.MaxRunUSD,
		}
		if anyTelemetry && anyPendingPricing {
			bs.PricingStatus = PricingStatusPending
			bs.SettledUSD = nil
		} else {
			settledCopy := settledTotalUSD
			bs.SettledUSD = &settledCopy
			bs.PricingStatus = PricingStatusSettled
		}
		budgetSummary = bs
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
		PatchRelPath:   patchRelPath,
		DeliveryBranch: finalDeliveryBranch,
		TamperChecked:  tamperChecked,
		Budget:         budgetSummary,
		VisualHealth:   lastVisualHealth,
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
		PatchRelPath:             patchRelPath,
		DeliveryBranch:           finalDeliveryBranch,
		TamperChecked:            tamperChecked,
		Budget:                   budgetSummary,
		RecordedAt:               nowISO,
	}
	if err := AppendEvolutionEntry(evolutionPath, evo); err != nil {
		return nil, err
	}

	trialStatus := "failed"
	if allPassed {
		trialStatus = "passed"
	}
	trialCost := 0.0
	if budgetSummary != nil && budgetSummary.SettledUSD != nil {
		trialCost = *budgetSummary.SettledUSD
	}
	appendTrace("terminal", map[string]any{
		"status":           trialStatus,
		"failure_category": failCat,
		"fallback":         lastResult.FallbackTriggered,
	})
	_ = writeJSONLinesFile(filepath.Join(dispatchDir, "trace.jsonl"), traceEvents)
	_ = writeJSONFile(filepath.Join(dispatchDir, "task_trial.json"), map[string]any{
		"run_id":                  runID,
		"task_id":                 item.ID,
		"recipe_id":               e.cfg.RecipeID,
		"status":                  trialStatus,
		"target_tests_passed":     allPassed,
		"regression_tests_passed": allPassed,
		"repair_rounds":           maxInt(0, attemptsUsed-1),
		"cost_usd":                trialCost,
		"failure_category":        failCat,
		"fallback_triggered":      lastResult.FallbackTriggered,
		"attempts":                attemptsUsed,
		"gates_passed":            gatesPassed,
		"gates_total":             len(lastGates),
		"injected_asset_ids":      assetIDs,
		"recorded_at":             nowISO,
	})
	if len(assetIDs) > 0 {
		_ = appendJSONLineFile(filepath.Join(e.cfg.RunsDir, "asset-telemetry.jsonl"), map[string]any{
			"event":       "asset_recalled",
			"run_id":      runID,
			"hit_ids":     assetIDs,
			"passed":      allPassed,
			"recorded_at": nowISO,
		})
	}

	if strings.TrimSpace(e.cfg.NotifyDir) != "" {
		notifyTitle := fmt.Sprintf("[%s] %s (%s)", strings.ToUpper(statusLabel), item.ID, runID)
		var bodyParts []string
		bodyParts = append(bodyParts, fmt.Sprintf("- Title: %s", item.Title))
		bodyParts = append(bodyParts, fmt.Sprintf("- Status: %s (attempts=%d, gates=%d/%d)", statusLabel, attemptsUsed, gatesPassed, len(lastGates)))
		if finalDeliveryBranch != "" {
			bodyParts = append(bodyParts, fmt.Sprintf("- Delivery Branch: `%s`", finalDeliveryBranch))
		}
		if patchRelPath != "" {
			bodyParts = append(bodyParts, fmt.Sprintf("- Patch: `%s`", patchRelPath))
		}
		if budgetSummary != nil {
			if budgetSummary.SettledUSD != nil {
				bodyParts = append(bodyParts, fmt.Sprintf("- Cost: $%.4f (%s)", *budgetSummary.SettledUSD, budgetSummary.PricingStatus))
			} else {
				bodyParts = append(bodyParts, fmt.Sprintf("- Cost: pending (%s)", budgetSummary.ModelID))
			}
		}
		if tripReason != "" {
			bodyParts = append(bodyParts, fmt.Sprintf("- Trip Reason: %s", tripReason))
		}
		if _, err := WriteNotifyReport(e.cfg.NotifyDir, notifyTitle, 1, strings.Join(bodyParts, "\n"), time.Now()); err != nil {
			return nil, fmt.Errorf("write notify report: %w", err)
		}
	}

	return &RunOutcome{
		RunID:        runID,
		Triage:       triage,
		FinalStage:   finalStage,
		Checkpoints:  checkpoints,
		Plan:         plan,
		Proof:        proof,
		Evolution:    evo,
		VisualHealth: lastVisualHealth,
		DispatchDir:  dispatchDir,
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
	_ = writeJSONFile(filepath.Join(dispatchDir, "task_input.json"), map[string]any{
		"run_id":      runID,
		"task_id":     item.ID,
		"title":       item.Title,
		"stack":       item.Stack,
		"tier":        triage.Tier,
		"owned_paths": triage.NormalizedOwnedPaths,
	})
	_ = writeJSONLinesFile(filepath.Join(dispatchDir, "trace.jsonl"), []map[string]any{
		{
			"seq":       1,
			"run_id":    runID,
			"type":      "stop_gate_blocked",
			"timestamp": nowISO,
			"payload":   map[string]any{"gate": "INTAKE_OR_NONGOAL", "reason": reason},
		},
		{
			"seq":       2,
			"run_id":    runID,
			"type":      "terminal",
			"timestamp": nowISO,
			"payload":   map[string]any{"status": "failed", "failure_category": domain.FailureIntentGap, "fallback": false},
		},
	})
	_ = writeJSONFile(filepath.Join(dispatchDir, "task_trial.json"), map[string]any{
		"run_id":                  runID,
		"task_id":                 item.ID,
		"recipe_id":               e.cfg.RecipeID,
		"status":                  "failed",
		"target_tests_passed":     false,
		"regression_tests_passed": false,
		"repair_rounds":           0,
		"cost_usd":                0.0,
		"failure_category":        domain.FailureIntentGap,
		"fallback_triggered":      false,
		"attempts":                0,
		"gates_passed":            0,
		"gates_total":             0,
		"recorded_at":             nowISO,
	})
	if strings.TrimSpace(e.cfg.NotifyDir) != "" {
		notifyTitle := fmt.Sprintf("[BLOCKED] %s (%s)", item.ID, runID)
		notifyBody := fmt.Sprintf("- Title: %s\n- Status: blocked\n- Reason: %s", item.Title, reason)
		if _, err := WriteNotifyReport(e.cfg.NotifyDir, notifyTitle, 1, notifyBody, time.Now()); err != nil {
			return nil, fmt.Errorf("write notify report: %w", err)
		}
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

func writeJSONLinesFile(path string, items []map[string]any) error {
	var buf []byte
	for _, it := range items {
		line, err := json.Marshal(it)
		if err != nil {
			return err
		}
		buf = append(buf, line...)
		buf = append(buf, '\n')
	}
	return os.WriteFile(path, buf, 0o644)
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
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

func deleteLocalBranch(repoRoot, branch string) {
	if err := ValidateDeliveryBranchName(branch); err != nil {
		return
	}
	cmd := exec.Command("git", "-C", repoRoot, "branch", "-D", branch)
	_ = cmd.Run()
}

func normalizeFailureSignature(raw string) string {
	lower := strings.ToLower(strings.TrimSpace(raw))
	lower = attemptNumRe.ReplaceAllString(lower, "attempt #")
	return strings.Join(strings.Fields(lower), " ")
}
