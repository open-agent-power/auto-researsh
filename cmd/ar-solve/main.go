// Command ar-solve is Track A's pure-Go SWE repair runner ("athlete" entrypoint).
// It executes `recipe -> oks.Recall -> agentloop -> stopgates -> aci -> SQLiteStore`
// against an OpenAI-compatible LLM endpoint (vLLM or Gemini OpenAI API) and writes
// a standard `runs/<run_id>/` bundle without importing `internal/judge` or `internal/gate`.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func main() {
	var (
		runDir        = flag.String("run-dir", "", "target runs/<run_id> artifact directory (required)")
		taskID        = flag.String("task-id", "", "task identifier (required)")
		split         = flag.String("split", "smoke", "dataset split (smoke|dev|validation)")
		repoPath      = flag.String("repo", "", "clean baseline git repository path (required)")
		worktreeDir   = flag.String("worktree", "", "isolated detached worktree directory for execution (required)")
		buildCacheDir = flag.String("build-cache", "", "isolated per-node build/temp cache directory")
		baseCommit    = flag.String("base-commit", "", "40-char base commit SHA (required)")
		problem       = flag.String("problem", "", "problem statement describing the bug to fix (required)")
		ownedCSV      = flag.String("owned", "", "comma-separated owned_paths write scope (required)")
		testCmdStr    = flag.String("test-cmd", "", "whitespace-separated public test argv (e.g. 'go test -race ./...')")
		allowedCSV    = flag.String("allowed-cmds", "", "optional extra comma-separated allowlisted executables")
		recipePath    = flag.String("recipe", filepath.Join("recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"), "source v0.4 recipe JSON")
		kbDir         = flag.String("kb", filepath.Join("kb", "oks"), "local OKS knowledge base directory")
		sqlitePath    = flag.String("sqlite", "", "SQLite WAL ledger path (defaults to <run-dir>/ledger.sqlite)")
		budgetUSD     = flag.Float64("budget-usd", 1.00, "conservative budget ceiling in USD")
		baseURL       = flag.String("base-url", "", "primary OpenAI-compatible base URL (defaults to OPENAI_BASE_URL or Gemini OpenAI URL)")
		apiKeyEnv     = flag.String("api-key-env", "", "env var name holding API key (auto-detects OPENAI_API_KEY / GEMINI_API_KEY)")
		model         = flag.String("model", "gemini-3.5-flash-lite", "model identifier")
		promptRate    = flag.Float64("prompt-usd-per-1k", 0.0001, "prompt token rate in USD per 1K tokens")
		compRate      = flag.Float64("completion-usd-per-1k", 0.0004, "completion token rate in USD per 1K tokens")
		timeoutSec    = flag.Int("timeout-sec", 90, "per-turn HTTP timeout in seconds")
	)
	flag.Parse()

	if *runDir == "" || *taskID == "" || *repoPath == "" || *worktreeDir == "" || *baseCommit == "" || *problem == "" || *ownedCSV == "" {
		fmt.Fprintln(os.Stderr, "error: --run-dir, --task-id, --repo, --worktree, --base-commit, --problem, and --owned are required")
		os.Exit(2)
	}

	effURL := strings.TrimSpace(*baseURL)
	if effURL == "" {
		effURL = strings.TrimSpace(os.Getenv("OPENAI_BASE_URL"))
	}
	var apiKey string
	if *apiKeyEnv != "" {
		apiKey = strings.TrimSpace(os.Getenv(*apiKeyEnv))
	} else if os.Getenv("OPENAI_API_KEY") != "" {
		apiKey = strings.TrimSpace(os.Getenv("OPENAI_API_KEY"))
	} else if os.Getenv("GEMINI_API_KEY") != "" {
		apiKey = strings.TrimSpace(os.Getenv("GEMINI_API_KEY"))
		if effURL == "" {
			effURL = "https://generativelanguage.googleapis.com/v1beta/openai"
		}
	}
	if effURL == "" {
		fmt.Fprintln(os.Stderr, "error: no LLM endpoint configured (set --base-url, OPENAI_BASE_URL, or GEMINI_API_KEY)")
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

	srcRecipe, err := recipe.LoadRecipe(*recipePath)
	if err != nil {
		fatalf("load recipe: %v", err)
	}
	resolved, err := recipe.Resolve(srcRecipe, recipe.ResolveOptions{
		DefaultModel: *model,
	})
	if err != nil {
		fatalf("resolve recipe: %v", err)
	}

	var guidance []string
	var oksRef string
	if *kbDir != "" {
		if recallRes, recErr := oks.Recall(*kbDir, runID, "plan", *problem, 3, false, ""); recErr == nil {
			oksRef = recallRes.OKSSnapshotRef
			for _, item := range recallRes.RecalledItems {
				if strings.TrimSpace(item.ProposedAntiPattern) != "" {
					guidance = append(guidance, fmt.Sprintf("[%s] %s", item.CandidateID, item.ProposedAntiPattern))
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

	completer := &agentloop.FailoverCompleter{
		Primary: &agentloop.OpenAICompatibleClient{
			Endpoint: agentloop.EndpointConfig{
				ID:                 "primary-openai-http",
				BaseURL:            effURL,
				APIKey:             apiKey,
				ModelOverride:      *model,
				PromptUSDPer1K:     *promptRate,
				CompletionUSDPer1K: *compRate,
				Timeout:            time.Duration(*timeoutSec) * time.Second,
			},
		},
		Store:              st,
		DefaultEstimateUSD: 0.02,
	}

	repoCommit := detectCurrentRepoCommit()
	res, err := agentloop.Execute(context.Background(), agentloop.RunConfig{
		RunDir:        absRunDir,
		WorkspaceDir:  *worktreeDir,
		BuildCacheDir: *buildCacheDir,
		Task: agentloop.TaskInput{
			TaskID:           *taskID,
			DatasetSplit:     *split,
			RepoPath:         *repoPath,
			BaseCommit:       *baseCommit,
			ProblemStatement: *problem,
			OwnedPaths:       owned,
			PublicTestCmd:    testCmd,
			AllowedCommands:  extraAllowed,
			OKSGudanceItems:  guidance,
		},
		ResolvedRecipe:  resolved,
		Completer:       completer,
		Store:           st,
		RepoCommitSHA:   repoCommit,
		OKSSnapshotRef:  oksRef,
		ModelSnapshotID: *model,
	})
	if err != nil {
		fatalf("agentloop execute: %v", err)
	}

	out := map[string]any{
		"result":         res,
		"budget_summary": st.BudgetSummary(),
		"sqlite_ledger":  dbFile,
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	_ = enc.Encode(out)
	if res.TerminalStatus != agentloop.TerminalCompleted {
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
