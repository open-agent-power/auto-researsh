package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/evalpack"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/scheduler"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// BatchTaskEntry describes one task inside a batch manifest JSON file.
type BatchTaskEntry struct {
	TaskID               string                       `json:"task_id"`
	Split                string                       `json:"split,omitempty"`
	RepoPath             string                       `json:"repo_path"`
	BaseCommit           string                       `json:"base_commit,omitempty"`
	ProblemStatement     string                       `json:"problem_statement"`
	OwnedPaths           []string                     `json:"owned_paths,omitempty"`
	PublicTestCmd        []string                     `json:"public_test_cmd,omitempty"`
	AllowedCommands      []string                     `json:"allowed_commands,omitempty"`
	PriorDeltaSpecPath   string                       `json:"prior_delta_spec_path,omitempty"`
	ClarificationAnswers []domain.ClarificationAnswer `json:"clarification_answers,omitempty"`
	SimGroundTruthPath   string                       `json:"sim_ground_truth_path,omitempty"`
}

type batchManifestEnvelope struct {
	BatchID string           `json:"batch_id,omitempty"`
	Split   string           `json:"split,omitempty"`
	Tasks   []BatchTaskEntry `json:"tasks"`
}

type loadedConfigSpec struct {
	ConfigID   string
	RecipePath string
	Source     *recipe.SourceRecipe
	Resolved   *recipe.ResolvedRecipe
}

// RegistryBackedCompleter dynamically resolves volatile Colab vLLM endpoints from an EndpointRegistry
// (optionally hot-reloaded from --endpoints-file before each turn) and falls back to Gemini cloud on failure.
type RegistryBackedCompleter struct {
	Registry           *scheduler.EndpointRegistry
	EndpointsFile      string
	PrimaryAPIKey      string
	FallbackClient     agentloop.ChatCompleter
	Store              store.Store
	PromptUSDPer1K     float64
	CompletionUSDPer1K float64
	Timeout            time.Duration
	Stream             bool
	DefaultEstimateUSD float64
}

func (rc *RegistryBackedCompleter) Complete(ctx context.Context, req agentloop.CompletionRequest) (agentloop.CompletionResponse, error) {
	if rc.Registry != nil && rc.EndpointsFile != "" {
		_, _ = rc.Registry.SyncFromFile(rc.EndpointsFile)
	}
	var primary agentloop.ChatCompleter
	var activeColabID string
	registryUsedFallback := false
	if rc.Registry != nil {
		ep, usedFallback, err := rc.Registry.Resolve(req.RunID)
		if err != nil || usedFallback {
			registryUsedFallback = true
		} else {
			activeColabID = ep.ID
			primary = &reportingCompleter{
				inner: &agentloop.OpenAICompatibleClient{
					Endpoint: agentloop.EndpointConfig{
						ID:                 ep.ID,
						BaseURL:            ep.BaseURL,
						APIKey:             rc.PrimaryAPIKey,
						ModelOverride:      ep.ModelID,
						PromptUSDPer1K:     rc.PromptUSDPer1K,
						CompletionUSDPer1K: rc.CompletionUSDPer1K,
						Timeout:            rc.Timeout,
						Stream:             rc.Stream,
					},
				},
				onErr: func(callErr error) {
					rc.Registry.ReportFailure(activeColabID, callErr.Error())
				},
			}
		}
	}

	fc := &agentloop.FailoverCompleter{
		Primary:            primary,
		Fallback:           rc.FallbackClient,
		Store:              rc.Store,
		DefaultEstimateUSD: rc.DefaultEstimateUSD,
		ForceFallbackTag:   registryUsedFallback,
	}
	return fc.Complete(ctx, req)
}

type reportingCompleter struct {
	inner agentloop.ChatCompleter
	onErr func(error)
}

func (r *reportingCompleter) Complete(ctx context.Context, req agentloop.CompletionRequest) (agentloop.CompletionResponse, error) {
	resp, err := r.inner.Complete(ctx, req)
	if err != nil && r.onErr != nil {
		r.onErr(err)
	}
	return resp, err
}

func runBatchSubcommand(args []string) int {
	fs := flag.NewFlagSet("batch", flag.ContinueOnError)
	var (
		batchDir       = fs.String("batch-dir", "", "target runs/<batch_id> root directory (required)")
		manifestPath   = fs.String("manifest", "", "JSON batch task manifest path (required)")
		catalogPath    = fs.String("catalog", filepath.Join("eval_packs", "catalog.yaml"), "optional eval_packs/catalog.yaml for metadata enrichment")
		recipesCSV     = fs.String("recipes", filepath.Join("recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"), "comma-separated v0.4 recipe JSON paths (supports Baseline vs Candidate A/B)")
		kbDir          = fs.String("kb", filepath.Join("kb", "oks"), "local OKS knowledge base directory")
		sqlitePath     = fs.String("sqlite", "", "shared SQLite WAL ledger path (defaults to <batch-dir>/ledger.sqlite)")
		budgetUSD      = fs.Float64("budget-usd", 5.00, "shared conservative batch budget ceiling in USD")
		repeats        = fs.Int("repeats", 1, "repeats per (task x recipe) slot (1 = Mode 1 fast run, 3 = Mode 2 formal gate)")
		maxConcurrency = fs.Int("max-concurrency", 2, "maximum concurrent task slots")
		maxSlots       = fs.Int("max-slots", 0, "optional cap on PENDING slots executed in this invocation (0 = all)")
		retryFailed    = fs.Bool("retry-failed", false, "re-queue FAILED slots back to PENDING while keeping COMPLETED slots untouched")
		branchesK      = fs.Int("branches-k", 0, "override SWE-Search branches per slot (0 = inherit recommended_branches_k from recipe)")
		endpointsFile  = fs.String("endpoints-file", "", "optional JSON file for dynamic Colab vLLM endpoint hot-reloading")
		baseURL        = fs.String("base-url", "", "primary OpenAI-compatible base URL")
		apiKeyEnv      = fs.String("api-key-env", "", "env var name holding primary API key")
		model          = fs.String("model", "gemini-3.5-flash-lite", "default model identifier")
		fallbackURL    = fs.String("fallback-url", "", "optional fallback OpenAI-compatible base URL")
		fallbackModel  = fs.String("fallback-model", "gemini-3.5-flash-lite", "fallback model identifier")
		promptRate     = fs.Float64("prompt-usd-per-1k", 0.0001, "prompt token rate in USD per 1K tokens")
		compRate       = fs.Float64("completion-usd-per-1k", 0.0004, "completion token rate in USD per 1K tokens")
		timeoutSec     = fs.Int("timeout-sec", 90, "per-turn HTTP timeout in seconds")
		streamSSE      = fs.Bool("stream", false, "enable OpenAI SSE streaming")
		clarifyMode    = fs.String("clarify-mode", "", "override recipe experimental_params.intent_clarify_mode (off|auto|enforce)")
		maxCounterEx   = fs.Int("max-counter-examples", 0, "override recipe experimental_params.max_counter_examples (1..3)")
	)
	if err := fs.Parse(args); err != nil {
		return 2
	}
	if strings.TrimSpace(*batchDir) == "" || strings.TrimSpace(*manifestPath) == "" {
		fmt.Fprintln(os.Stderr, "error: --batch-dir and --manifest are required for `ar-solve batch`")
		return 2
	}
	if *repeats < 1 {
		*repeats = 1
	}

	absBatchDir, err := filepath.Abs(*batchDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: resolve batch-dir: %v\n", err)
		return 1
	}
	if err := os.MkdirAll(absBatchDir, 0o755); err != nil {
		fmt.Fprintf(os.Stderr, "error: mkdir batch-dir: %v\n", err)
		return 1
	}

	tasks, err := loadBatchTasks(*manifestPath, *catalogPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: load batch tasks: %v\n", err)
		return 1
	}
	taskMap := make(map[string]BatchTaskEntry, len(tasks))
	for _, t := range tasks {
		taskMap[t.TaskID] = t
	}

	expOverrides := buildClarifyOverrides(*clarifyMode, *maxCounterEx)
	configs, err := loadBatchConfigs(splitCSV(*recipesCSV), *model, expOverrides)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: load recipes: %v\n", err)
		return 1
	}
	cfgMap := make(map[string]loadedConfigSpec, len(configs))
	for _, c := range configs {
		cfgMap[c.ConfigID] = c
	}

	dbFile := strings.TrimSpace(*sqlitePath)
	if dbFile == "" {
		dbFile = filepath.Join(absBatchDir, "ledger.sqlite")
	}
	st, err := store.OpenSQLiteStore(dbFile, *budgetUSD)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: open sqlite ledger: %v\n", err)
		return 1
	}
	defer st.Close()

	makeCompleter, err := buildBatchCompleterFactory(
		*baseURL, *apiKeyEnv, *model, *fallbackURL, *fallbackModel, *endpointsFile,
		*promptRate, *compRate, time.Duration(*timeoutSec)*time.Second, *streamSSE, st,
	)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}

	schedStateDir := filepath.Join(absBatchDir, "_scheduler")
	sched, err := scheduler.Open(scheduler.Config{
		StateDir:       schedStateDir,
		MaxConcurrency: *maxConcurrency,
		Store:          st,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: open scheduler: %v\n", err)
		return 1
	}

	var specs []scheduler.SlotSpec
	for _, cfg := range configs {
		for _, t := range tasks {
			for r := 0; r < *repeats; r++ {
				specs = append(specs, scheduler.SlotSpec{
					TaskID:     t.TaskID,
					ConfigID:   cfg.ConfigID,
					RepeatIdx:  r,
					BaseCommit: t.BaseCommit,
					RepoPath:   t.RepoPath,
				})
			}
		}
	}
	if err := sched.RegisterSlots(specs); err != nil {
		fmt.Fprintf(os.Stderr, "error: register slots: %v\n", err)
		return 1
	}
	requeuedCount := 0
	if *retryFailed {
		requeuedCount, _ = sched.ResetFailedSlots()
	}

	repoCommit := detectCurrentRepoCommit()
	swePack := domain.NewSWEPack()
	var executedThisCall atomic.Int32

	runErr := sched.RunPendingLimit(context.Background(), *maxSlots, func(slotCtx context.Context, slot scheduler.SlotState, wtDir string) (string, error) {
		tEntry, ok := taskMap[slot.Spec.TaskID]
		if !ok {
			return "", fmt.Errorf("unknown task_id %q", slot.Spec.TaskID)
		}
		cEntry, ok := cfgMap[slot.Spec.ConfigID]
		if !ok {
			return "", fmt.Errorf("unknown config_id %q", slot.Spec.ConfigID)
		}

		slotRunDir := filepath.Join(absBatchDir, cEntry.ConfigID, slot.SlotID)
		// Clean partial slot directory if retrying an interrupted/failed slot; COMPLETED slots never reach runner.
		_ = os.RemoveAll(slotRunDir)

		priorDelta, dErr := loadOptionalDeltaSpec(tEntry.PriorDeltaSpecPath)
		if dErr != nil {
			return "", fmt.Errorf("load prior_delta_spec_path: %w", dErr)
		}
		simResponder, sErr := loadOptionalSimulatorResponder(tEntry.SimGroundTruthPath)
		if sErr != nil {
			return "", fmt.Errorf("load sim_ground_truth_path: %w", sErr)
		}

		topK := cEntry.Resolved.ResolvedParams.OKSRecallTopK
		var guidance []string
		var oksRef string
		if *kbDir != "" && topK > 0 {
			if recallRes, recErr := oks.Recall(*kbDir, slot.SlotID, "plan", tEntry.ProblemStatement, topK, false, ""); recErr == nil {
				oksRef = recallRes.OKSSnapshotRef
				for _, item := range recallRes.RecalledItems {
					if strings.TrimSpace(item.ProposedAntiPattern) != "" {
						guidance = append(guidance, fmt.Sprintf("[%s] %s", item.CandidateID, item.ProposedAntiPattern))
					}
				}
			}
		}

		effK := *branchesK
		if effK <= 0 {
			effK = cEntry.Resolved.ExpInt("recommended_branches_k", 1)
		}
		nodeCache := scheduler.NodeBuildCacheFromContext(slotCtx)

		if effK <= 1 {
			res, execErr := agentloop.Execute(slotCtx, agentloop.RunConfig{
				RunDir:        slotRunDir,
				WorkspaceDir:  wtDir,
				BuildCacheDir: nodeCache,
				Task: agentloop.TaskInput{
					RunID:                slot.SlotID,
					TaskID:               tEntry.TaskID,
					DatasetSplit:         tEntry.Split,
					RepoPath:             tEntry.RepoPath,
					BaseCommit:           tEntry.BaseCommit,
					ProblemStatement:     tEntry.ProblemStatement,
					OwnedPaths:           tEntry.OwnedPaths,
					PublicTestCmd:        tEntry.PublicTestCmd,
					AllowedCommands:      tEntry.AllowedCommands,
					PriorDeltaSpec:       priorDelta,
					ClarificationAnswers: tEntry.ClarificationAnswers,
					OKSGudanceItems:      guidance,
				},
				ResolvedRecipe:         cEntry.Resolved,
				DomainPack:             swePack,
				ClarificationResponder: simResponder,
				Completer:              makeCompleter(),
				Store:                  st,
				RepoCommitSHA:          repoCommit,
				OKSSnapshotRef:         oksRef,
				ModelSnapshotID:        *model,
			})
			executedThisCall.Add(1)
			if execErr != nil {
				if errors.Is(execErr, agentloop.ErrAwaitingHumanSignal) {
					_ = sched.ParkAwaitingSignal(slot.SlotID, execErr.Error())
				}
				return "", execErr
			}
			if res.TerminalStatus != agentloop.TerminalCompleted {
				return "", fmt.Errorf("slot %s ended with status=%s (%s)", slot.SlotID, res.TerminalStatus, res.TerminalReason)
			}
			return res.PatchSHA256, nil
		}

		// K-branch SWE-Search inside this slot!
		tempStep := cEntry.Resolved.ExpFloat("branch_temperature_step", 0.2)
		winRes, searchErr := executeSWESearchBranches(
			slotCtx, slot.SlotID, slotRunDir, tEntry, cEntry.Resolved, swePack, priorDelta, simResponder,
			guidance, oksRef, repoCommit, *model, effK, *maxConcurrency, tempStep, makeCompleter, st,
		)
		executedThisCall.Add(1)
		if searchErr != nil {
			if errors.Is(searchErr, agentloop.ErrAwaitingHumanSignal) {
				_ = sched.ParkAwaitingSignal(slot.SlotID, searchErr.Error())
			}
			return "", searchErr
		}
		return winRes.PatchSHA256, nil
	})

	snap := sched.Snapshot()
	counts := map[string]int{}
	for _, s := range snap {
		counts[string(s.Status)]++
	}
	formalSummary := summarizeBatchFormalTrials(absBatchDir, snap)
	summary := map[string]any{
		"mode":               "batch",
		"batch_dir":          absBatchDir,
		"total_slots":        len(snap),
		"requeued_failed":    requeuedCount,
		"executed_this_call": int(executedThisCall.Load()),
		"status_counts":      counts,
		"formal_comparison":  formalSummary,
		"slots":              snap,
		"budget_summary":     st.BudgetSummary(),
		"sqlite_ledger":      dbFile,
	}
	sumBytes, _ := json.MarshalIndent(summary, "", "  ")
	_ = os.WriteFile(filepath.Join(absBatchDir, "batch_summary.json"), append(sumBytes, '\n'), 0o644)
	fmt.Println(string(sumBytes))

	if runErr != nil && counts[string(scheduler.SlotFailed)] > 0 {
		return 1
	}
	return 0
}

func loadBatchTasks(manifestPath, catalogPath string) ([]BatchTaskEntry, error) {
	raw, err := os.ReadFile(manifestPath)
	if err != nil {
		return nil, err
	}
	trimmed := bytes.TrimSpace(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}))
	var tasks []BatchTaskEntry
	var defaultSplit string
	if len(trimmed) > 0 && trimmed[0] == '[' {
		if err := json.Unmarshal(trimmed, &tasks); err != nil {
			return nil, fmt.Errorf("parse task array manifest: %w", err)
		}
	} else {
		var env batchManifestEnvelope
		if err := json.Unmarshal(trimmed, &env); err != nil {
			return nil, fmt.Errorf("parse manifest object: %w", err)
		}
		tasks = env.Tasks
		defaultSplit = env.Split
	}
	if len(tasks) == 0 {
		return nil, fmt.Errorf("manifest %s contains zero tasks", manifestPath)
	}

	catByID := map[string]evalpack.TaskSpec{}
	if strings.TrimSpace(catalogPath) != "" {
		if catSpecs, catErr := evalpack.LoadCatalog(catalogPath); catErr == nil {
			for _, cs := range catSpecs {
				catByID[cs.TaskID] = cs
			}
		}
	}

	for i := range tasks {
		t := &tasks[i]
		t.TaskID = strings.TrimSpace(t.TaskID)
		if cs, ok := catByID[t.TaskID]; ok {
			if t.Split == "" {
				t.Split = cs.Split
			}
			if t.BaseCommit == "" {
				t.BaseCommit = cs.BaseCommit
			}
			if len(t.OwnedPaths) == 0 {
				t.OwnedPaths = append([]string(nil), cs.OwnedPaths...)
			}
			if len(t.PublicTestCmd) == 0 {
				t.PublicTestCmd = append([]string(nil), cs.PublicTestCmd...)
			}
		}
		if t.Split == "" {
			if defaultSplit != "" {
				t.Split = defaultSplit
			} else {
				t.Split = "dev"
			}
		}
		if t.TaskID == "" || strings.TrimSpace(t.RepoPath) == "" || strings.TrimSpace(t.BaseCommit) == "" ||
			strings.TrimSpace(t.ProblemStatement) == "" || len(t.OwnedPaths) == 0 {
			return nil, fmt.Errorf("task #%d (%q) requires task_id, repo_path, base_commit, problem_statement, and owned_paths", i, t.TaskID)
		}
	}
	return tasks, nil
}

func loadBatchConfigs(recipePaths []string, defaultModel string, expOverrides map[string]any) ([]loadedConfigSpec, error) {
	if len(recipePaths) == 0 {
		return nil, fmt.Errorf("at least one recipe path is required")
	}
	seenCfg := map[string]bool{}
	out := make([]loadedConfigSpec, 0, len(recipePaths))
	for idx, rp := range recipePaths {
		src, err := recipe.LoadRecipe(rp)
		if err != nil {
			return nil, err
		}
		res, err := recipe.Resolve(src, recipe.ResolveOptions{
			DefaultModel:          defaultModel,
			ExperimentalOverrides: expOverrides,
		})
		if err != nil {
			return nil, err
		}
		cfgID := fmt.Sprintf("%s-v%s", src.RecipeID, src.Version)
		if seenCfg[cfgID] {
			baseStem := strings.TrimSuffix(filepath.Base(rp), filepath.Ext(rp))
			cfgID = fmt.Sprintf("%s-%d", baseStem, idx+1)
		}
		seenCfg[cfgID] = true
		out = append(out, loadedConfigSpec{
			ConfigID:   sanitizeConfigID(cfgID),
			RecipePath: rp,
			Source:     src,
			Resolved:   res,
		})
	}
	return out, nil
}

func sanitizeConfigID(s string) string {
	return strings.NewReplacer("/", "-", "\\", "-", " ", "_", ":", "-").Replace(s)
}

func buildBatchCompleterFactory(
	baseURL, apiKeyEnv, model, fallbackURL, fallbackModel, endpointsFile string,
	promptRate, compRate float64,
	timeout time.Duration,
	streamSSE bool,
	st store.Store,
) (func() agentloop.ChatCompleter, error) {
	if strings.TrimSpace(endpointsFile) != "" {
		var apiKey string
		if apiKeyEnv != "" {
			apiKey = strings.TrimSpace(os.Getenv(apiKeyEnv))
		} else {
			apiKey = strings.TrimSpace(os.Getenv("OPENAI_API_KEY"))
		}
		geminiKey := strings.TrimSpace(os.Getenv("GEMINI_API_KEY"))
		fbURL := strings.TrimSpace(fallbackURL)
		if fbURL == "" && geminiKey != "" {
			fbURL = "https://generativelanguage.googleapis.com/v1beta/openai"
		}
		var fbEndpoint *scheduler.Endpoint
		var fbClient agentloop.ChatCompleter
		if fbURL != "" {
			fbEndpoint = &scheduler.Endpoint{
				ID:      "gemini-cloud-fallback",
				BaseURL: fbURL,
				ModelID: fallbackModel,
				Kind:    "cloud_fallback",
			}
			fbKey := geminiKey
			if fbKey == "" {
				fbKey = apiKey
			}
			fbClient = &agentloop.OpenAICompatibleClient{
				Endpoint: agentloop.EndpointConfig{
					ID:                 "gemini-cloud-fallback",
					BaseURL:            fbURL,
					APIKey:             fbKey,
					ModelOverride:      fallbackModel,
					PromptUSDPer1K:     promptRate,
					CompletionUSDPer1K: compRate,
					Timeout:            timeout,
				},
			}
		}
		reg := scheduler.NewEndpointRegistry(scheduler.RegistryOptions{
			TTL:                 5 * time.Minute,
			MaxConsecutiveFails: 2,
			Fallback:            fbEndpoint,
			Store:               st,
		})
		if _, err := reg.SyncFromFile(endpointsFile); err != nil {
			return nil, err
		}
		return func() agentloop.ChatCompleter {
			return &RegistryBackedCompleter{
				Registry:           reg,
				EndpointsFile:      endpointsFile,
				PrimaryAPIKey:      apiKey,
				FallbackClient:     fbClient,
				Store:              st,
				PromptUSDPer1K:     promptRate,
				CompletionUSDPer1K: compRate,
				Timeout:            timeout,
				Stream:             streamSSE,
				DefaultEstimateUSD: 0.02,
			}
		}, nil
	}

	primaryClient, fallbackClient, err := buildCompleterClients(
		baseURL, apiKeyEnv, model, fallbackURL, fallbackModel, promptRate, compRate, timeout, streamSSE,
	)
	if err != nil {
		return nil, err
	}
	return func() agentloop.ChatCompleter {
		return &agentloop.FailoverCompleter{
			Primary:            primaryClient,
			Fallback:           fallbackClient,
			Store:              st,
			DefaultEstimateUSD: 0.02,
		}
	}, nil
}

func executeSWESearchBranches(
	ctx context.Context,
	runID, absRunDir string,
	tEntry BatchTaskEntry,
	resolved *recipe.ResolvedRecipe,
	swePack domain.DomainPack,
	priorDelta *domain.DeltaSpec,
	simResponder agentloop.ClarificationResponder,
	baseGuidance []string,
	oksRef, repoCommit, model string,
	branchesK, maxConcurrency int,
	tempStep float64,
	makeCompleter func() agentloop.ChatCompleter,
	st store.Store,
) (*agentloop.RunResult, error) {
	poolDir := filepath.Join(os.TempDir(), "ar-swe-search-pool-"+runID)
	defer os.RemoveAll(poolDir)
	pool, err := scheduler.NewWorktreePool(tEntry.RepoPath, poolDir)
	if err != nil {
		return nil, err
	}
	branchStageRoot := filepath.Join(os.TempDir(), "ar-swe-search-runs-"+runID)
	defer os.RemoveAll(branchStageRoot)

	branchResults := make([]*agentloop.RunResult, branchesK)
	branchDirs := make([]string, branchesK)

	forbidWeak := true
	if resolved.Guardrails.ForbidTestWeakening != nil {
		forbidWeak = *resolved.Guardrails.ForbidTestWeakening
	}

	searchRes, err := scheduler.RunTreeSearch(ctx, scheduler.TreeSearchConfig{
		RunID:          runID,
		BaseCommit:     tEntry.BaseCommit,
		BranchesK:      branchesK,
		MaxConcurrency: maxConcurrency,
		StopGates: stopgates.Config{
			OwnedPaths:             tEntry.OwnedPaths,
			MaxUnverifiedLines:     resolved.Guardrails.MaxUnverifiedDiffLines,
			AllowTestModifications: !forbidWeak,
		},
		Pool:  pool,
		Store: st,
	}, func(branchCtx context.Context, bIdx int, wtDir string) (scheduler.BranchEvalMetrics, error) {
		nodeCache := scheduler.NodeBuildCacheFromContext(branchCtx)
		bRunID := fmt.Sprintf("%s-b%d", runID, bIdx)
		bRunDir := filepath.Join(branchStageRoot, bRunID)
		branchDirs[bIdx] = bRunDir

		strat := branchStrategies[bIdx%len(branchStrategies)]
		guidance := append(append([]string(nil), baseGuidance...), strat)
		temp := 0.0
		if bIdx > 0 {
			temp = math.Min(0.6, tempStep*float64(bIdx))
		}

		res, runErr := agentloop.Execute(branchCtx, agentloop.RunConfig{
			RunDir:        bRunDir,
			WorkspaceDir:  wtDir,
			BuildCacheDir: nodeCache,
			Task: agentloop.TaskInput{
				RunID:                bRunID,
				TaskID:               tEntry.TaskID,
				DatasetSplit:         tEntry.Split,
				RepoPath:             tEntry.RepoPath,
				BaseCommit:           tEntry.BaseCommit,
				ProblemStatement:     tEntry.ProblemStatement,
				OwnedPaths:           tEntry.OwnedPaths,
				PublicTestCmd:        tEntry.PublicTestCmd,
				AllowedCommands:      tEntry.AllowedCommands,
				PriorDeltaSpec:       priorDelta,
				ClarificationAnswers: tEntry.ClarificationAnswers,
				OKSGudanceItems:      guidance,
			},
			ResolvedRecipe:         resolved,
			DomainPack:             swePack,
			ClarificationResponder: simResponder,
			Completer:              makeCompleter(),
			Store:                  st,
			RepoCommitSHA:          repoCommit,
			OKSSnapshotRef:         oksRef,
			ModelSnapshotID:        model,
			Temperature:            temp,
		})
		branchResults[bIdx] = res
		if runErr != nil {
			return scheduler.BranchEvalMetrics{Summary: runErr.Error()}, runErr
		}
		passed := res.TerminalStatus == agentloop.TerminalCompleted
		critic := math.Max(0.2, 1.0-float64(res.RepairRounds)*0.15-float64(res.HardResets)*0.25-float64(res.StepsExecuted)*0.01)
		return scheduler.BranchEvalMetrics{
			CompilePassed:    res.TerminalStatus != agentloop.TerminalInfraError,
			PublicTestPassed: passed,
			CriticAlignment:  critic,
			Summary:          fmt.Sprintf("status=%s steps=%d repairs=%d", res.TerminalStatus, res.StepsExecuted, res.RepairRounds),
		}, nil
	})
	if err != nil {
		return nil, err
	}
	if searchRes.Winner == nil {
		return nil, fmt.Errorf("all %d SWE-Search branches failed or were pruned", branchesK)
	}
	winIdx := searchRes.Winner.BranchIndex
	winningRun := branchResults[winIdx]
	bRunID := fmt.Sprintf("%s-b%d", runID, winIdx)
	if err := promoteBranchBundle(branchDirs[winIdx], bRunID, absRunDir, runID); err != nil {
		return nil, err
	}
	summaryBytes, _ := json.MarshalIndent(searchRes, "", "  ")
	_ = os.WriteFile(filepath.Join(absRunDir, "swe_search_summary.json"), append(summaryBytes, '\n'), 0o644)
	return winningRun, nil
}

func summarizeBatchFormalTrials(absBatchDir string, slots []scheduler.SlotState) map[string]any {
	var all []domain.TrialAttribution
	failureCounts := map[string]int{}
	for _, s := range slots {
		attrPath := filepath.Join(absBatchDir, s.Spec.ConfigID, s.SlotID, "attribution.json")
		raw, err := os.ReadFile(attrPath)
		if err != nil {
			continue
		}
		var attr domain.TrialAttribution
		if err := json.Unmarshal(raw, &attr); err != nil {
			continue
		}
		all = append(all, attr)
		if attr.FailureCategory != "" {
			failureCounts[string(attr.FailureCategory)]++
		}
	}
	included, excluded := domain.FilterFormalTrials(all)
	return map[string]any{
		"total_attributed":   len(all),
		"included_formal":    len(included),
		"excluded_fallback":  len(excluded),
		"failure_categories": failureCounts,
	}
}
