package agentloop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

const (
	TerminalCompleted           = "completed"
	TerminalAwaitingHumanSignal = "awaiting_human_signal"
	TerminalStopGateBlocked     = "stop_gate_blocked"
	TerminalBudgetExceeded      = "budget_exceeded"
	TerminalInfraError          = "infra_error"
	TerminalFailed              = "failed"
)

// TaskInput mirrors `runs/<run_id>/task_input.json` consumed by contracts.VerifyRunDir and judge.JudgeRun.
type TaskInput struct {
	SchemaVersion        string                       `json:"schema_version"`
	RunID                string                       `json:"run_id"`
	TaskID               string                       `json:"task_id"`
	DatasetSplit         string                       `json:"dataset_split"`
	RepoPath             string                       `json:"repo_path"`
	BaseCommit           string                       `json:"base_commit"`
	ProblemStatement     string                       `json:"problem_statement"`
	OwnedPaths           []string                     `json:"owned_paths"`
	PublicTestCmd        []string                     `json:"public_test_cmd,omitempty"`
	AllowedCommands      []string                     `json:"allowed_commands,omitempty"`
	Ambiguities          []AmbiguityItem              `json:"ambiguities,omitempty"`
	HumanResolution      string                       `json:"human_resolution,omitempty"`
	PriorDeltaSpec       *domain.DeltaSpec            `json:"prior_delta_spec,omitempty"`
	ClarificationAnswers []domain.ClarificationAnswer `json:"clarification_answers,omitempty"`
	OKSGudanceItems      []string                     `json:"oks_guidance_items,omitempty"`
}

// RunConfig configures one pure-Go execution run inside an isolated workspace or worktree.
// DomainPack and ClarificationResponder are injected strictly as interfaces from cmd/ entrypoints.
type RunConfig struct {
	RunDir                 string
	WorkspaceDir           string
	BuildCacheDir          string
	Executor               contracts.WorkspaceExecutor
	Task                   TaskInput
	ResolvedRecipe         *recipe.ResolvedRecipe
	DomainPack             domain.DomainPack
	ClarificationResponder ClarificationResponder
	Completer              ChatCompleter
	Store                  store.Store
	RepoCommitSHA          string
	OKSSnapshotRef         string
	ModelSnapshotID        string
	IsolationMode          string
	Temperature            float64
}

// RunResult summarizes execution outcomes, attribution, and handoff hashes written to `runs/<run_id>/`.
type RunResult struct {
	RunID                    string                 `json:"run_id"`
	RunDir                   string                 `json:"run_dir"`
	TerminalStatus           string                 `json:"terminal_status"`
	TerminalReason           string                 `json:"terminal_reason,omitempty"`
	StaticPrefixSHA256       string                 `json:"static_prefix_sha256"`
	ResolvedRecipeSHA256     string                 `json:"resolved_recipe_sha256"`
	PatchSHA256              string                 `json:"patch_sha256,omitempty"`
	StepsExecuted            int                    `json:"steps_executed"`
	RepairRounds             int                    `json:"repair_rounds"`
	HardResets               int                    `json:"hard_resets"`
	ToolErrors               int                    `json:"tool_errors"`
	ClarificationRounds      int                    `json:"clarification_rounds"`
	DeltaSpecVersion         int                    `json:"delta_spec_version,omitempty"`
	FallbackTriggered        bool                   `json:"fallback_triggered"`
	FallbackModel            string                 `json:"fallback_model,omitempty"`
	FailureCategory          domain.FailureCategory `json:"failure_category,omitempty"`
	ValidForFormalComparison bool                   `json:"valid_for_formal_comparison"`
	ObservedPrefixHashes     []string               `json:"observed_prefix_hashes"`
}

// Execute runs the full pure-Go inner loop (`SpecCompile -> plan -> build -> verify_repair -> review`),
// enforces ACI policies and StopGates, and writes a v0.4-compliant `runs/<run_id>/` bundle.
func Execute(ctx context.Context, cfg RunConfig) (*RunResult, error) {
	if cfg.ResolvedRecipe == nil {
		return nil, fmt.Errorf("ResolvedRecipe is required")
	}
	if cfg.Completer == nil {
		return nil, fmt.Errorf("ChatCompleter is required")
	}
	if strings.TrimSpace(cfg.RunDir) == "" {
		return nil, fmt.Errorf("RunDir is required")
	}
	absRunDir, err := filepath.Abs(cfg.RunDir)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(absRunDir, 0o755); err != nil {
		return nil, err
	}

	runID := filepath.Base(absRunDir)
	if cfg.Task.RunID != "" && cfg.Task.RunID != runID {
		return nil, fmt.Errorf("Task.RunID %q must match RunDir basename %q", cfg.Task.RunID, runID)
	}
	cfg.Task.RunID = runID
	if cfg.Task.SchemaVersion == "" {
		cfg.Task.SchemaVersion = "auto-research.task-input/v0.4"
	}
	if cfg.Task.DatasetSplit == "" {
		cfg.Task.DatasetSplit = "dev"
	}

	execBackend := cfg.Executor
	if execBackend == nil {
		if strings.TrimSpace(cfg.WorkspaceDir) == "" {
			return nil, fmt.Errorf("WorkspaceDir or Executor is required")
		}
		localExec, execErr := aci.NewLocalWorkspaceExecutor(cfg.WorkspaceDir, cfg.BuildCacheDir)
		if execErr != nil {
			return nil, execErr
		}
		execBackend = localExec
	}
	wsRoot := execBackend.WorkspaceRoot()

	// 1. Write task_input.json and deterministic resolved_recipe.json.
	if err := writeIndentedJSON(filepath.Join(absRunDir, "task_input.json"), cfg.Task); err != nil {
		return nil, err
	}
	_, resolvedSHA, err := recipe.WriteResolved(absRunDir, cfg.ResolvedRecipe, true)
	if err != nil {
		return nil, err
	}
	if cfg.Store != nil {
		_, _ = cfg.Store.AppendEvent(runID, "recipe_frozen", map[string]any{
			"recipe_id":              cfg.ResolvedRecipe.RecipeID,
			"recipe_content_sha256":  cfg.ResolvedRecipe.RecipeContentSHA256,
			"resolved_recipe_sha256": resolvedSHA,
		})
	}

	res := &RunResult{
		RunID:                runID,
		RunDir:               absRunDir,
		ResolvedRecipeSHA256: resolvedSHA,
	}

	allowedCmds := append([]string(nil), cfg.Task.AllowedCommands...)
	if len(cfg.Task.PublicTestCmd) > 0 {
		allowedCmds = appendUnique(allowedCmds, filepath.Base(cfg.Task.PublicTestCmd[0]))
	}
	allowedCmds = appendUnique(allowedCmds, "git")

	planControls, err := recipe.CompileHarnessControls(cfg.ResolvedRecipe, "plan", wsRoot, runID, cfg.Task.OwnedPaths, allowedCmds)
	if err != nil {
		return nil, err
	}
	planControls.ToolPolicy.BuildCacheDir = cfg.BuildCacheDir

	// 2. S1 Spec Compiler + DomainPack Counter-Example Clarifier gate (governed by Recipe.ExperimentalParams).
	specOut, specErr := CompileSpecWithContext(ctx, SpecInput{
		RunID:                runID,
		TaskID:               cfg.Task.TaskID,
		ProblemStatement:     cfg.Task.ProblemStatement,
		OwnedPaths:           cfg.Task.OwnedPaths,
		PublicTestCmd:        cfg.Task.PublicTestCmd,
		Ambiguities:          cfg.Task.Ambiguities,
		HumanResolution:      cfg.Task.HumanResolution,
		DomainPack:           cfg.DomainPack,
		PriorDeltaSpec:       cfg.Task.PriorDeltaSpec,
		ClarificationAnswers: cfg.Task.ClarificationAnswers,
		Responder:            cfg.ClarificationResponder,
		Controls: ClarifyControls{
			Mode:               planControls.ContextCompiler.IntentClarifyMode,
			MaxCounterExamples: planControls.ContextCompiler.MaxCounterExamples,
			MaxClarifyRounds:   planControls.ContextCompiler.MaxClarifyRounds,
			HaltSeverity:       planControls.ContextCompiler.ClarifyHaltSeverity,
		},
	}, absRunDir, cfg.Store)
	if specOut != nil {
		res.ClarificationRounds = specOut.ClarificationRounds
		if specOut.DeltaSpec != nil {
			res.DeltaSpecVersion = specOut.DeltaSpec.Version
		}
	}
	if specErr != nil {
		if errors.Is(specErr, ErrAwaitingHumanSignal) {
			res.TerminalStatus = TerminalAwaitingHumanSignal
		} else {
			res.TerminalStatus = TerminalFailed
		}
		res.TerminalReason = specErr.Error()
		attr := evaluateRunAttribution(ctx, cfg, res, specOut)
		_ = appendTerminalEvent(cfg.Store, runID, res)
		_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
		return res, specErr
	}

	// 3. Compile Prefix-Cache invariant static messages[0:2] (with deterministic RepoMapSummary and clarified DeltaSpec).
	repoMap := ""
	if planControls.ContextCompiler.EnableStaticRepoMap {
		repoMap = BuildRepoMapSummary(ctx, execBackend, cfg.Task.OwnedPaths)
	}
	var frozenDelta *domain.DeltaSpec
	if specOut != nil {
		frozenDelta = specOut.DeltaSpec
	}
	prefixCompiler, err := NewPrefixCacheCompiler(PrefixConfig{
		TaskID:               cfg.Task.TaskID,
		ProblemStatement:     cfg.Task.ProblemStatement,
		ResolvedRecipeSHA256: resolvedSHA,
		OwnedPaths:           cfg.Task.OwnedPaths,
		PublicTestCmd:        cfg.Task.PublicTestCmd,
		AllowedCommands:      allowedCmds,
		OKSGudanceItems:      cfg.Task.OKSGudanceItems,
		RepoMapSummary:       repoMap,
		DeltaSpec:            frozenDelta,
	})
	if err != nil {
		return nil, err
	}
	res.StaticPrefixSHA256 = prefixCompiler.StaticPrefixSHA256()

	gw, err := aci.NewGatewayWithExecutor(planControls.ToolPolicy, execBackend, cfg.Store)
	if err != nil {
		return nil, err
	}

	maxSteps := planControls.LoopControl.MaxTotalSteps
	if maxSteps <= 0 {
		maxSteps = 12
	}
	resetTracker := stopgates.NewResetTracker(planControls.LoopControl.ResetAfterFailedRepairs)

	activeStage := "plan"
	var turnHistory []ChatMessage
	var lastViolationReason string
	verifiedClean := false

	for step := 1; step <= maxSteps; step++ {
		res.StepsExecuted = step
		controls, ctrlErr := recipe.CompileHarnessControls(cfg.ResolvedRecipe, activeStage, wsRoot, runID, cfg.Task.OwnedPaths, allowedCmds)
		if ctrlErr != nil {
			return nil, ctrlErr
		}
		controls.ToolPolicy.BuildCacheDir = cfg.BuildCacheDir
		if err := gw.UpdatePolicy(controls.ToolPolicy); err != nil {
			return nil, err
		}

		enabledTools := sortedEnabledTools(controls.ToolPolicy.AllowedTools)
		if controls.ToolPolicy.AllowedTools[aci.ToolApplyEdit] {
			enabledTools = appendUnique(enabledTools, ToolFinishTask)
		}
		msgs := prefixCompiler.Compile(DynamicState{
			Stage:               activeStage,
			AllowedTools:        enabledTools,
			ResetCount:          resetTracker.TotalResets,
			DistilledResetNotes: resetTracker.FailureHistory,
			TurnMessages:        turnHistory,
			MaxHistoryMessages:  controls.ContextCompiler.MaxHistoryMessages,
		})
		prefixBytes, _ := contracts.CanonicalJSON(msgs[:2])
		res.ObservedPrefixHashes = append(res.ObservedPrefixHashes, contracts.SHA256Bytes(prefixBytes))

		compResp, compErr := cfg.Completer.Complete(ctx, CompletionRequest{
			RunID:       runID,
			TurnIndex:   step,
			Stage:       activeStage,
			Model:       controls.ModelRouter.Model,
			Temperature: cfg.Temperature,
			MaxTokens:   2048,
			Messages:    msgs,
			Tools:       filterToolSchemas(controls.ToolPolicy.AllowedTools),
		})
		if compResp.UsedFallback {
			res.FallbackTriggered = true
			if m := strings.TrimSpace(compResp.Model); m != "" {
				res.FallbackModel = m
			}
		}
		if compErr != nil {
			var fbErr *FallbackAttemptError
			if errors.As(compErr, &fbErr) {
				res.FallbackTriggered = true
			}
			if errors.Is(compErr, store.ErrBudgetExceeded) {
				res.TerminalStatus = TerminalBudgetExceeded
				res.TerminalReason = compErr.Error()
				attr := evaluateRunAttribution(ctx, cfg, res, specOut)
				_ = appendTerminalEvent(cfg.Store, runID, res)
				_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
				return res, nil
			}
			res.TerminalStatus = TerminalInfraError
			res.TerminalReason = compErr.Error()
			attr := evaluateRunAttribution(ctx, cfg, res, specOut)
			_ = appendTerminalEvent(cfg.Store, runID, res)
			_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
			return res, nil
		}

		assistantMsg := compResp.Message
		if assistantMsg.Role == "" {
			assistantMsg.Role = "assistant"
		}
		toolCalls := extractToolCalls(assistantMsg)
		if len(assistantMsg.ToolCalls) == 0 && len(toolCalls) > 0 {
			assistantMsg.ToolCalls = toolCalls
		}
		turnHistory = append(turnHistory, assistantMsg)

		if len(toolCalls) == 0 {
			if activeStage == "plan" {
				activeStage = "build"
				continue
			}
			// Model signalled completion (or finished reasoning in build/verify_repair): run verification & stop-gates.
			okVerify, verifyMsg, sgBlocked := verifyWorkspaceCandidate(ctx, gw, execBackend, wsRoot, cfg, controls.StopGates, resetTracker, res)
			if okVerify {
				verifiedClean = true
				activeStage = "review"
				break
			}
			if sgBlocked {
				lastViolationReason = verifyMsg
			}
			activeStage = "verify_repair"
			if resetTracker.ConsecutiveFail == 0 && resetTracker.TotalResets > 0 {
				// HARD_RESET just triggered: purge polluted dynamic turns while keeping messages[0:2] intact!
				turnHistory = nil
				res.HardResets = resetTracker.TotalResets
				activeStage = "build"
			} else {
				turnHistory = append(turnHistory, ChatMessage{
					Role:    "user",
					Content: "VERIFICATION_FAILED: " + verifyMsg,
				})
			}
			continue
		}

		calledFinish := false
		for _, tc := range toolCalls {
			if tc.Function.Name == ToolFinishTask {
				calledFinish = true
				turnHistory = append(turnHistory, ChatMessage{
					Role:       "tool",
					ToolCallID: tc.ID,
					Name:       tc.Function.Name,
					Content:    `{"status":"running_final_verification"}`,
				})
				continue
			}
			toolOut, sgReason, didReset, autoFinish, toolErr := executeACIToolCall(
				ctx, gw, wsRoot, cfg, controls.StopGates, resetTracker, tc,
				controls.LoopControl.StopImmediatelyAfterGreenTest,
			)
			if toolErr {
				res.ToolErrors++
			}
			if sgReason != "" {
				lastViolationReason = sgReason
			}
			if didReset {
				turnHistory = nil
				res.HardResets = resetTracker.TotalResets
				activeStage = "build"
				calledFinish = false
				break
			}
			turnHistory = append(turnHistory, ChatMessage{
				Role:       "tool",
				ToolCallID: tc.ID,
				Name:       tc.Function.Name,
				Content:    toolOut,
			})
			if autoFinish {
				calledFinish = true
			}
		}

		if calledFinish {
			okVerify, verifyMsg, sgBlocked := verifyWorkspaceCandidate(ctx, gw, execBackend, wsRoot, cfg, controls.StopGates, resetTracker, res)
			if okVerify {
				verifiedClean = true
				activeStage = "review"
				break
			}
			if sgBlocked {
				lastViolationReason = verifyMsg
			}
			activeStage = "verify_repair"
			if resetTracker.ConsecutiveFail == 0 && resetTracker.TotalResets > 0 {
				turnHistory = nil
				res.HardResets = resetTracker.TotalResets
				activeStage = "build"
			} else {
				turnHistory = append(turnHistory, ChatMessage{
					Role:    "user",
					Content: "VERIFICATION_FAILED: " + verifyMsg,
				})
			}
			continue
		}

		if activeStage == "plan" {
			activeStage = "build"
		}
	}

	res.HardResets = resetTracker.TotalResets
	if !verifiedClean {
		// Final attempt to verify current workspace state if edits were applied right on the last step.
		finalCtrl, _ := recipe.CompileHarnessControls(cfg.ResolvedRecipe, "verify_repair", wsRoot, runID, cfg.Task.OwnedPaths, allowedCmds)
		finalCtrl.ToolPolicy.BuildCacheDir = cfg.BuildCacheDir
		_ = gw.UpdatePolicy(finalCtrl.ToolPolicy)
		okVerify, verifyMsg, sgBlocked := verifyWorkspaceCandidate(ctx, gw, execBackend, wsRoot, cfg, finalCtrl.StopGates, resetTracker, res)
		res.HardResets = resetTracker.TotalResets
		if okVerify {
			verifiedClean = true
		} else {
			if sgBlocked || (strings.HasPrefix(verifyMsg, "no workspace changes") && lastViolationReason != "") {
				res.TerminalStatus = TerminalStopGateBlocked
				if sgBlocked {
					res.TerminalReason = verifyMsg
				} else {
					res.TerminalReason = lastViolationReason
				}
			} else {
				res.TerminalStatus = TerminalFailed
				res.TerminalReason = verifyMsg
			}
			attr := evaluateRunAttribution(ctx, cfg, res, specOut)
			_ = appendTerminalEvent(cfg.Store, runID, res)
			_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
			return res, nil
		}
	}

	patchRes, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{"git", "-c", "core.autocrlf=false", "diff", "--binary", cfg.Task.BaseCommit, "--"},
		BuildCacheDir: cfg.BuildCacheDir,
		Timeout:       15 * time.Second,
	})
	if err != nil || patchRes.ExitCode != 0 {
		res.TerminalStatus = TerminalInfraError
		res.TerminalReason = fmt.Sprintf("export patch failed: %v (%s)", err, patchRes.Stderr)
		attr := evaluateRunAttribution(ctx, cfg, res, specOut)
		_ = appendTerminalEvent(cfg.Store, runID, res)
		_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
		return res, nil
	}
	patchBytes := []byte(patchRes.Stdout)
	if strings.TrimSpace(string(patchBytes)) == "" {
		res.TerminalStatus = TerminalFailed
		res.TerminalReason = "empty candidate patch"
		attr := evaluateRunAttribution(ctx, cfg, res, specOut)
		_ = appendTerminalEvent(cfg.Store, runID, res)
		_ = finalizeBundle(absRunDir, cfg, res, nil, attr)
		return res, nil
	}

	res.PatchSHA256 = contracts.SHA256Bytes(patchBytes)
	res.TerminalStatus = TerminalCompleted
	attr := evaluateRunAttribution(ctx, cfg, res, specOut)
	_ = appendTerminalEvent(cfg.Store, runID, res)
	if err := finalizeBundle(absRunDir, cfg, res, patchBytes, attr); err != nil {
		return res, err
	}
	return res, nil
}
