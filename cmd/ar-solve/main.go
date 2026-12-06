// Command ar-solve is Track A's pure-Go SWE repair runner ("athlete" entrypoint).
// It supports both fast single-worktree execution (`--branches-k 1`) and parallel
// K-branch `SWE-Search` tree exploration (`--branches-k K`) with per-node isolated
// build caches, Colab vLLM -> Gemini failover, and SQLite WAL conservative accounting.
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
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/scheduler"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

var branchStrategies = []string{
	"Strategy B0 (Minimal Guard): Prefer the smallest localized guard or invariant fix inside owned_paths.",
	"Strategy B1 (State & Concurrency Audit): Audit edge cases, iterator/slice state transitions, and synchronization invariants before editing.",
	"Strategy B2 (Algorithmic Cleanliness): Prefer clean helper decomposition inside owned_paths while keeping public signatures intact.",
}

func main() {
	if len(os.Args) >= 2 && os.Args[1] == "batch" {
		os.Exit(runBatchSubcommand(os.Args[2:]))
	}
	var (
		runDir         = flag.String("run-dir", "", "target runs/<run_id> artifact directory (required)")
		taskID         = flag.String("task-id", "", "task identifier (required)")
		split          = flag.String("split", "smoke", "dataset split (smoke|dev|validation)")
		repoPath       = flag.String("repo", "", "clean baseline git repository path (required)")
		worktreeDir    = flag.String("worktree", "", "isolated detached worktree directory (required when effective branches_k=1)")
		buildCacheDir  = flag.String("build-cache", "", "isolated per-node build/temp cache directory")
		baseCommit     = flag.String("base-commit", "", "40-char base commit SHA (required)")
		problem        = flag.String("problem", "", "problem statement describing the bug to fix (required)")
		ownedCSV       = flag.String("owned", "", "comma-separated owned_paths write scope (required)")
		testCmdStr     = flag.String("test-cmd", "", "whitespace-separated public test argv (e.g. 'go test -race ./...')")
		allowedCSV     = flag.String("allowed-cmds", "", "optional extra comma-separated allowlisted executables")
		recipePath     = flag.String("recipe", filepath.Join("recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"), "source v0.4 recipe JSON")
		kbDir          = flag.String("kb", filepath.Join("kb", "oks"), "local OKS knowledge base directory")
		sqlitePath     = flag.String("sqlite", "", "SQLite WAL ledger path (defaults to /tmp/ar-ledger-<run_id>.sqlite)")
		budgetUSD      = flag.Float64("budget-usd", 1.00, "conservative budget ceiling in USD")
		branchesK      = flag.Int("branches-k", 0, "SWE-Search parallel worktree branches (0 = inherit recommended_branches_k from recipe, 1 = single-path, >=2 = tree search)")
		maxConcurrency = flag.Int("max-concurrency", 3, "maximum concurrent worktree branches when branches_k > 1")
		endpointsFile  = flag.String("endpoints-file", "", "optional JSON file for dynamic Colab vLLM endpoint hot-reloading")
		baseURL        = flag.String("base-url", "", "primary OpenAI-compatible base URL (e.g. Colab vLLM tunnel or Gemini OpenAI URL)")
		apiKeyEnv      = flag.String("api-key-env", "", "env var name holding primary API key")
		model          = flag.String("model", "gemini-3.5-flash-lite", "primary model identifier")
		fallbackURL    = flag.String("fallback-url", "", "optional fallback OpenAI-compatible base URL (auto-wires Gemini when primary is external vLLM)")
		fallbackModel  = flag.String("fallback-model", "gemini-3.5-flash-lite", "fallback model identifier")
		promptRate     = flag.Float64("prompt-usd-per-1k", 0.0001, "prompt token rate in USD per 1K tokens")
		compRate       = flag.Float64("completion-usd-per-1k", 0.0004, "completion token rate in USD per 1K tokens")
		timeoutSec     = flag.Int("timeout-sec", 90, "per-turn HTTP timeout in seconds")
		streamSSE      = flag.Bool("stream", false, "enable OpenAI SSE streaming (keeps Colab vLLM tunnels alive across long generations)")
		clarifyMode    = flag.String("clarify-mode", "", "override recipe experimental_params.intent_clarify_mode (off|auto|enforce)")
		maxCounterEx   = flag.Int("max-counter-examples", 0, "override recipe experimental_params.max_counter_examples (1..3)")
		priorDeltaPath = flag.String("prior-delta-spec", "", "optional path to prior delta_spec.json for incremental DeltaSpec refinement")
		clarifyAnswers = flag.String("clarify-answers", "", "optional JSON file path or inline JSON of ClarificationAnswer(s)")
		simTruthPath   = flag.String("sim-ground-truth", "", "optional JSON file path of HiddenGroundTruthSpec for Mode-1 local UserSimulator responder")
	)
	flag.Parse()

	if *runDir == "" || *taskID == "" || *repoPath == "" || *baseCommit == "" || *problem == "" || *ownedCSV == "" {
		fmt.Fprintln(os.Stderr, "error: --run-dir, --task-id, --repo, --base-commit, --problem, and --owned are required (or use `ar-solve batch --batch-dir ... --manifest ...`)")
		os.Exit(2)
	}

	absRunDir, err := filepath.Abs(*runDir)
	if err != nil {
		fatalf("resolve run-dir: %v", err)
	}
	runID := filepath.Base(absRunDir)
	if *buildCacheDir == "" {
		*buildCacheDir = filepath.Join(os.TempDir(), "ar-node-cache-"+runID)
	}

	dbFile := strings.TrimSpace(*sqlitePath)
	if dbFile == "" {
		dbFile = filepath.Join(os.TempDir(), "ar-ledger-"+runID+".sqlite")
	}
	st, err := store.OpenSQLiteStore(dbFile, *budgetUSD)
	if err != nil {
		fatalf("open sqlite store: %v", err)
	}
	defer st.Close()

	makeCompleter, err := buildBatchCompleterFactory(
		*baseURL, *apiKeyEnv, *model, *fallbackURL, *fallbackModel, *endpointsFile,
		*promptRate, *compRate, time.Duration(*timeoutSec)*time.Second, *streamSSE, st,
	)
	if err != nil {
		fatalf("%v", err)
	}

	srcRecipe, err := recipe.LoadRecipe(*recipePath)
	if err != nil {
		fatalf("load recipe: %v", err)
	}
	expOverrides := buildClarifyOverrides(*clarifyMode, *maxCounterEx)
	resolved, err := recipe.Resolve(srcRecipe, recipe.ResolveOptions{
		DefaultModel:          *model,
		ExperimentalOverrides: expOverrides,
	})
	if err != nil {
		fatalf("resolve recipe: %v", err)
	}

	priorDelta, err := loadOptionalDeltaSpec(*priorDeltaPath)
	if err != nil {
		fatalf("load prior-delta-spec: %v", err)
	}
	parsedAnswers, err := loadOptionalClarificationAnswers(*clarifyAnswers)
	if err != nil {
		fatalf("load clarify-answers: %v", err)
	}
	simResponder, err := loadOptionalSimulatorResponder(*simTruthPath)
	if err != nil {
		fatalf("load sim-ground-truth: %v", err)
	}
	swePack := domain.NewSWEPack()

	effBranchesK := *branchesK
	if effBranchesK <= 0 {
		effBranchesK = resolved.ExpInt("recommended_branches_k", 1)
	}
	if effBranchesK <= 1 && strings.TrimSpace(*worktreeDir) == "" {
		fmt.Fprintln(os.Stderr, "error: --worktree is required when effective branches_k=1")
		os.Exit(2)
	}

	topK := resolved.ResolvedParams.OKSRecallTopK
	var baseGuidance []string
	var oksRef string
	if *kbDir != "" && topK > 0 {
		if recallRes, recErr := oks.Recall(*kbDir, runID, "plan", *problem, topK, false, ""); recErr == nil {
			oksRef = recallRes.OKSSnapshotRef
			for _, item := range recallRes.RecalledItems {
				if strings.TrimSpace(item.ProposedAntiPattern) != "" {
					baseGuidance = append(baseGuidance, fmt.Sprintf("[%s] %s", item.CandidateID, item.ProposedAntiPattern))
				}
			}
		}
	}

	owned := splitCSV(*ownedCSV)
	var testCmd []string
	if strings.TrimSpace(*testCmdStr) != "" {
		testCmd = strings.Fields(*testCmdStr)
	}
	extraAllowed := splitCSV(*allowedCSV)
	repoCommit := detectCurrentRepoCommit()

	if effBranchesK <= 1 {
		res, execErr := agentloop.Execute(context.Background(), agentloop.RunConfig{
			RunDir:        absRunDir,
			WorkspaceDir:  *worktreeDir,
			BuildCacheDir: *buildCacheDir,
			Task: agentloop.TaskInput{
				TaskID:               *taskID,
				DatasetSplit:         *split,
				RepoPath:             *repoPath,
				BaseCommit:           *baseCommit,
				ProblemStatement:     *problem,
				OwnedPaths:           owned,
				PublicTestCmd:        testCmd,
				AllowedCommands:      extraAllowed,
				PriorDeltaSpec:       priorDelta,
				ClarificationAnswers: parsedAnswers,
				OKSGudanceItems:      baseGuidance,
			},
			ResolvedRecipe:         resolved,
			DomainPack:             swePack,
			ClarificationResponder: simResponder,
			Completer:              makeCompleter(),
			Store:                  st,
			RepoCommitSHA:          repoCommit,
			OKSSnapshotRef:         oksRef,
			ModelSnapshotID:        *model,
		})
		if execErr != nil {
			if errors.Is(execErr, agentloop.ErrAwaitingHumanSignal) && res != nil {
				emitJSONAndExit(map[string]any{
					"mode":                   "single",
					"awaiting_clarification": true,
					"questions_file":         filepath.Join(absRunDir, "clarification_questions.json"),
					"delta_spec_file":        filepath.Join(absRunDir, "delta_spec.json"),
					"result":                 res,
					"budget_summary":         st.BudgetSummary(),
					"sqlite_ledger":          dbFile,
				}, false)
				return
			}
			fatalf("agentloop execute: %v", execErr)
		}
		emitJSONAndExit(map[string]any{
			"mode":           "single",
			"result":         res,
			"budget_summary": st.BudgetSummary(),
			"sqlite_ledger":  dbFile,
		}, res.TerminalStatus == agentloop.TerminalCompleted)
		return
	}

	// K-branch SWE-Search mode across isolated Git worktrees + per-node build caches.
	poolDir := filepath.Join(os.TempDir(), "ar-swe-search-pool-"+runID)
	defer os.RemoveAll(poolDir)
	pool, err := scheduler.NewWorktreePool(*repoPath, poolDir)
	if err != nil {
		fatalf("create worktree pool: %v", err)
	}

	branchStageRoot := filepath.Join(os.TempDir(), "ar-swe-search-runs-"+runID)
	defer os.RemoveAll(branchStageRoot)

	branchResults := make([]*agentloop.RunResult, effBranchesK)
	branchDirs := make([]string, effBranchesK)

	forbidWeak := true
	if resolved.Guardrails.ForbidTestWeakening != nil {
		forbidWeak = *resolved.Guardrails.ForbidTestWeakening
	}
	tempStep := resolved.ExpFloat("branch_temperature_step", 0.2)

	searchRes, err := scheduler.RunTreeSearch(context.Background(), scheduler.TreeSearchConfig{
		RunID:          runID,
		BaseCommit:     *baseCommit,
		BranchesK:      effBranchesK,
		MaxConcurrency: *maxConcurrency,
		StopGates: stopgates.Config{
			OwnedPaths:             owned,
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
				TaskID:               *taskID,
				DatasetSplit:         *split,
				RepoPath:             *repoPath,
				BaseCommit:           *baseCommit,
				ProblemStatement:     *problem,
				OwnedPaths:           owned,
				PublicTestCmd:        testCmd,
				AllowedCommands:      extraAllowed,
				PriorDeltaSpec:       priorDelta,
				ClarificationAnswers: parsedAnswers,
				OKSGudanceItems:      guidance,
			},
			ResolvedRecipe:         resolved,
			DomainPack:             swePack,
			ClarificationResponder: simResponder,
			Completer:              makeCompleter(),
			Store:                  st,
			RepoCommitSHA:          repoCommit,
			OKSSnapshotRef:         oksRef,
			ModelSnapshotID:        *model,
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
		fatalf("swe-search failed: %v", err)
	}

	if err := os.MkdirAll(absRunDir, 0o755); err != nil {
		fatalf("mkdir run-dir: %v", err)
	}
	var winningRun *agentloop.RunResult
	if searchRes.Winner != nil {
		winIdx := searchRes.Winner.BranchIndex
		winningRun = branchResults[winIdx]
		bRunID := fmt.Sprintf("%s-b%d", runID, winIdx)
		if err := promoteBranchBundle(branchDirs[winIdx], bRunID, absRunDir, runID); err != nil {
			fatalf("promote winning branch bundle: %v", err)
		}
	}
	summaryBytes, _ := json.MarshalIndent(searchRes, "", "  ")
	_ = os.WriteFile(filepath.Join(absRunDir, "swe_search_summary.json"), append(summaryBytes, '\n'), 0o644)

	emitJSONAndExit(map[string]any{
		"mode":           "swe_search",
		"branches_k":     effBranchesK,
		"tree_search":    searchRes,
		"winning_result": winningRun,
		"budget_summary": st.BudgetSummary(),
		"sqlite_ledger":  dbFile,
	}, searchRes.Winner != nil)
}

func buildCompleterClients(
	baseURL, apiKeyEnv, model, fallbackURL, fallbackModel string,
	promptRate, compRate float64,
	timeout time.Duration,
	streamSSE bool,
) (agentloop.ChatCompleter, agentloop.ChatCompleter, error) {
	effURL := strings.TrimSpace(baseURL)
	if effURL == "" {
		effURL = strings.TrimSpace(os.Getenv("OPENAI_BASE_URL"))
	}
	var apiKey string
	if apiKeyEnv != "" {
		apiKey = strings.TrimSpace(os.Getenv(apiKeyEnv))
	} else if os.Getenv("OPENAI_API_KEY") != "" {
		apiKey = strings.TrimSpace(os.Getenv("OPENAI_API_KEY"))
	} else if os.Getenv("GEMINI_API_KEY") != "" {
		apiKey = strings.TrimSpace(os.Getenv("GEMINI_API_KEY"))
		if effURL == "" {
			effURL = "https://generativelanguage.googleapis.com/v1beta/openai"
		}
	}
	if effURL == "" {
		return nil, nil, fmt.Errorf("no LLM endpoint configured (set --base-url, OPENAI_BASE_URL, or GEMINI_API_KEY)")
	}

	primary := &agentloop.OpenAICompatibleClient{
		Endpoint: agentloop.EndpointConfig{
			ID:                 "primary-openai-http",
			BaseURL:            effURL,
			APIKey:             apiKey,
			ModelOverride:      model,
			PromptUSDPer1K:     promptRate,
			CompletionUSDPer1K: compRate,
			Timeout:            timeout,
			Stream:             streamSSE,
		},
	}

	var fallback agentloop.ChatCompleter
	fbURL := strings.TrimSpace(fallbackURL)
	fbMod := strings.TrimSpace(fallbackModel)
	geminiKey := strings.TrimSpace(os.Getenv("GEMINI_API_KEY"))
	if fbURL == "" && geminiKey != "" {
		if !strings.Contains(effURL, "generativelanguage.googleapis.com") {
			fbURL = "https://generativelanguage.googleapis.com/v1beta/openai"
		} else if model != "gemini-2.5-flash" {
			fbURL = effURL
			fbMod = "gemini-2.5-flash"
		}
	}
	if fbURL != "" {
		fbKey := geminiKey
		if fbKey == "" {
			fbKey = apiKey
		}
		fallback = &agentloop.OpenAICompatibleClient{
			Endpoint: agentloop.EndpointConfig{
				ID:                 "fallback-openai-http",
				BaseURL:            fbURL,
				APIKey:             fbKey,
				ModelOverride:      fbMod,
				PromptUSDPer1K:     promptRate,
				CompletionUSDPer1K: compRate,
				Timeout:            timeout,
			},
		}
	}
	return primary, fallback, nil
}

func promoteBranchBundle(srcDir, srcRunID, dstDir, dstRunID string) error {
	entries, err := os.ReadDir(srcDir)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dstDir, 0o755); err != nil {
		return err
	}
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}
		name := entry.Name()
		raw, err := os.ReadFile(filepath.Join(srcDir, name))
		if err != nil {
			return err
		}
		// Keep resolved_recipe.json and solution.patch byte-for-byte untouched so SHA-256 invariants hold;
		// normalize branch run_id -> target run_id in run metadata & trace files.
		if name != "resolved_recipe.json" && name != "solution.patch" && srcRunID != dstRunID {
			raw = []byte(strings.ReplaceAll(string(raw), srcRunID, dstRunID))
		}
		if err := os.WriteFile(filepath.Join(dstDir, name), raw, 0o644); err != nil {
			return err
		}
	}
	return nil
}

func emitJSONAndExit(payload map[string]any, ok bool) {
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	_ = enc.Encode(payload)
	if !ok {
		os.Exit(1)
	}
}

func splitCSV(s string) []string {
	var out []string
	for _, part := range strings.Split(s, ",") {
		if p := strings.TrimSpace(part); p != "" {
			out = append(out, p)
		}
	}
	return out
}

func detectCurrentRepoCommit() string {
	out, err := exec.Command("git", "rev-parse", "HEAD").Output()
	if err == nil {
		sha := strings.TrimSpace(string(out))
		if len(sha) == 40 {
			return sha
		}
	}
	return strings.Repeat("0", 40)
}

func fatalf(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "error: "+format+"\n", args...)
	os.Exit(1)
}

func buildClarifyOverrides(clarifyMode string, maxCounterExamples int) map[string]any {
	out := map[string]any{}
	if m := strings.ToLower(strings.TrimSpace(clarifyMode)); m != "" {
		out["intent_clarify_mode"] = m
	}
	if maxCounterExamples > 0 {
		out["max_counter_examples"] = maxCounterExamples
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

func loadOptionalDeltaSpec(path string) (*domain.DeltaSpec, error) {
	p := strings.TrimSpace(path)
	if p == "" {
		return nil, nil
	}
	raw, err := os.ReadFile(p)
	if err != nil {
		return nil, err
	}
	var spec domain.DeltaSpec
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &spec); err != nil {
		return nil, err
	}
	cloned := spec.Clone()
	return &cloned, nil
}

func loadOptionalClarificationAnswers(input string) ([]domain.ClarificationAnswer, error) {
	s := strings.TrimSpace(input)
	if s == "" {
		return nil, nil
	}
	var raw []byte
	if !strings.HasPrefix(s, "[") && !strings.HasPrefix(s, "{") {
		fileBytes, err := os.ReadFile(s)
		if err != nil {
			return nil, err
		}
		raw = bytes.TrimSpace(bytes.TrimPrefix(fileBytes, []byte{0xef, 0xbb, 0xbf}))
	} else {
		raw = []byte(s)
	}
	if len(raw) == 0 {
		return nil, nil
	}
	if raw[0] == '[' {
		var list []domain.ClarificationAnswer
		if err := json.Unmarshal(raw, &list); err != nil {
			return nil, err
		}
		return list, nil
	}
	var single domain.ClarificationAnswer
	if err := json.Unmarshal(raw, &single); err != nil {
		return nil, err
	}
	return []domain.ClarificationAnswer{single}, nil
}

func loadOptionalSimulatorResponder(truthPath string) (agentloop.ClarificationResponder, error) {
	p := strings.TrimSpace(truthPath)
	if p == "" {
		return nil, nil
	}
	raw, err := os.ReadFile(p)
	if err != nil {
		return nil, err
	}
	var truth domain.HiddenGroundTruthSpec
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &truth); err != nil {
		return nil, err
	}
	sim := &domain.RuleBasedUserSimulator{}
	return func(ctx context.Context, q domain.ClarificationQuestion) ([]domain.ClarificationAnswer, error) {
		ans, ansErr := sim.Answer(ctx, truth, q)
		if ansErr != nil {
			return nil, ansErr
		}
		return []domain.ClarificationAnswer{ans}, nil
	}, nil
}
