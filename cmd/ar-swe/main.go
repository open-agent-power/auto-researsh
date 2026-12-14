// Command ar-swe is the thin entrypoint wiring internal/sweflow's 6-module SWE automation engine
// (IntakeTriage -> Vault Asset Recall -> FSM & PolicyMiddleware -> Pluggable Worker -> L1/L2/L3 Gates -> EvolutionLedger).
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/sweflow"
)

type auditWorker struct{}

func (auditWorker) Execute(_ context.Context, req sweflow.WorkerRequest) (sweflow.WorkerResult, error) {
	return sweflow.WorkerResult{
		ModifiedFiles: nil,
		PatchSummary:  fmt.Sprintf("audit-pass attempt %d with %d recalled SWE asset(s)", req.Attempt, len(req.InjectedAssets)),
	}, nil
}

type stringSliceFlag []string

func (s *stringSliceFlag) String() string {
	return strings.Join(*s, ",")
}

func (s *stringSliceFlag) Set(val string) error {
	*s = append(*s, val)
	return nil
}

func parseWorkerArgv(rawCmd string, extraArgs []string) ([]string, error) {
	trimmed := strings.TrimSpace(rawCmd)
	if trimmed == "" {
		if len(extraArgs) > 0 {
			return nil, fmt.Errorf("--worker-arg requires --worker-cmd")
		}
		return nil, nil
	}
	if strings.HasPrefix(trimmed, "[") {
		var argv []string
		if err := json.Unmarshal([]byte(trimmed), &argv); err != nil {
			return nil, fmt.Errorf("invalid --worker-cmd JSON argv array: %w", err)
		}
		if len(argv) == 0 || strings.TrimSpace(argv[0]) == "" {
			return nil, fmt.Errorf("--worker-cmd JSON argv array must contain a non-empty executable")
		}
		argv = append(argv, extraArgs...)
		return argv, nil
	}
	argv := make([]string, 0, 1+len(extraArgs))
	argv = append(argv, trimmed)
	argv = append(argv, extraArgs...)
	return argv, nil
}

func main() {
	os.Exit(run(os.Args[1:]))
}

func run(args []string) int {
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: ar-swe <run|evolve> [flags...]")
		return 2
	}
	switch args[0] {
	case "run":
		// handled below
	case "evolve":
		return runEvolve(args[1:])
	default:
		fmt.Fprintf(os.Stderr, "unknown subcommand %q (expected: run, evolve)\n", args[0])
		return 2
	}

	fs := flag.NewFlagSet("run", flag.ContinueOnError)
	repoRoot := fs.String("repo", ".", "repository root")
	runsDir := fs.String("runs-dir", "", "runs artifact directory (default <repo>/runs)")
	runID := fs.String("run-id", "", "run identifier (auto-generated if omitted)")
	taskID := fs.String("task-id", "SWE-AUTO-01", "work item ID")
	title := fs.String("title", "Automated SWE closed-loop gate & vault verification", "work item title")
	prompt := fs.String("prompt", "Verify SWE craft vault anchors, architecture boundaries, and core Go/Python regression gates", "task prompt")
	stack := fs.String("stack", "go", "target stack filter (go|typescript|python)")
	source := fs.String("source", "ci_failure", "trigger source (ci_failure|human|issue|runtime_error|ux_feedback)")
	targetPath := fs.String("target-path", "internal/api/server.go", "primary target path for code_anchors recall")
	tier := fs.String("tier", "", "optional explicit tier override (L1|L2|L3)")
	maxRetries := fs.Int("max-retries", 2, "maximum internal self-heal attempts")
	workerCmd := fs.String("worker-cmd", "", "optional external coding CLI binary or JSON argv array (e.g. codex or '[\"codex\",\"exec\"]'); defaults to built-in auditWorker")
	var workerArgs stringSliceFlag
	fs.Var(&workerArgs, "worker-arg", "repeatable argument appended to --worker-cmd (parsed without shell)")
	var useWorktree bool
	fs.BoolVar(&useWorktree, "use-worktree", false, "run external worker inside an isolated detached git worktree")
	fs.BoolVar(&useWorktree, "worktree", false, "alias for --use-worktree")
	exportBranch := fs.Bool("export-branch", false, "create isolated swe/<run_id> branch when changes exist and gates pass (implies --use-worktree)")
	harnessPath := fs.String("harness", "", "path to project-harness.json (auto-loaded from <repo>/project-harness.json if present)")
	notifyDir := fs.String("notify-dir", "", "optional directory to write append-only notify/inbox/YYYY-MM-DD.md and atomic latest.json")
	maxCostUSD := fs.Float64("max-cost-usd", 0, "optional per-run USD cost cap overriding harness budget.max_run_usd")
	pricingCatalogPath := fs.String("pricing-catalog", "", "path to pricing-catalog.json (defaults to <repo>/config/pricing-catalog.json if present)")
	workerTimeout := fs.Duration("worker-timeout", 5*time.Minute, "timeout for each external worker attempt")
	if err := fs.Parse(args[1:]); err != nil {
		return 2
	}

	maxCostExplicit := false
	fs.Visit(func(f *flag.Flag) {
		if f.Name == "max-cost-usd" {
			maxCostExplicit = true
		}
	})

	workerArgv, err := parseWorkerArgv(*workerCmd, workerArgs)
	if err != nil {
		fmt.Fprintf(os.Stderr, "invalid worker flags: %v\n", err)
		return 2
	}
	if len(workerArgv) == 0 && (useWorktree || *exportBranch) {
		fmt.Fprintln(os.Stderr, "invalid worker flags: --use-worktree / --worktree / --export-branch require --worker-cmd")
		return 2
	}
	if *exportBranch {
		useWorktree = true
	}

	absRepo, err := filepath.Abs(*repoRoot)
	if err != nil {
		fmt.Fprintf(os.Stderr, "resolve repo root: %v\n", err)
		return 1
	}
	outRuns := strings.TrimSpace(*runsDir)
	if outRuns == "" {
		outRuns = filepath.Join(absRepo, "runs")
	}
	rid := strings.TrimSpace(*runID)
	if rid == "" {
		rid = "swe-" + time.Now().UTC().Format("20060102-150405")
	}

	var targetPaths []string
	if tp := strings.TrimSpace(*targetPath); tp != "" {
		targetPaths = append(targetPaths, tp)
	}

	guard := sweflow.ProjectGuard{
		ProfileID:        "auto-research-agentarts",
		MountedVerticals: []string{"swe-core", "swe-backend", "swe-web"},
		NonGoalKeywords:  []string{"多租户SaaS登录", "自研底层Harness"},
	}
	gateCommands := defaultGateCommands()
	var (
		immutablePaths []string
		maxRunUSD      float64
		dailyCapUSD    float64
		maxSameErr     = 2
	)

	resolvedHarness := strings.TrimSpace(*harnessPath)
	if resolvedHarness == "" {
		candidate := filepath.Join(absRepo, "project-harness.json")
		if info, statErr := os.Stat(candidate); statErr == nil && !info.IsDir() {
			resolvedHarness = candidate
		}
	}
	if resolvedHarness != "" {
		h, loadErr := sweflow.LoadProjectHarness(resolvedHarness)
		if loadErr != nil {
			fmt.Fprintf(os.Stderr, "load project harness %q: %v\n", resolvedHarness, loadErr)
			return 1
		}
		guard = sweflow.ProjectGuard{
			ProfileID:        h.ProjectID,
			MountedVerticals: h.MountedVerticals,
			NonGoalKeywords:  h.NonGoalKeywords,
		}
		immutablePaths = h.ImmutableJudgePaths
		if cmds := h.GateCommands(); len(cmds) > 0 {
			gateCommands = cmds
		}
		maxRunUSD = h.Budget.MaxRunUSD
		dailyCapUSD = h.Budget.DailyCapUSD
		if h.Budget.MaxConsecutiveSameError > 0 {
			maxSameErr = h.Budget.MaxConsecutiveSameError
		}
	}
	if maxCostExplicit {
		maxRunUSD = *maxCostUSD
	}

	resolvedPricing := strings.TrimSpace(*pricingCatalogPath)
	if resolvedPricing == "" {
		candidate := filepath.Join(absRepo, "config", "pricing-catalog.json")
		if info, statErr := os.Stat(candidate); statErr == nil && !info.IsDir() {
			resolvedPricing = candidate
		}
	}

	var worker sweflow.Worker = auditWorker{}
	if len(workerArgv) > 0 {
		cw := &sweflow.CommandWorker{
			RepoRoot:    absRepo,
			Argv:        workerArgv,
			UseWorktree: useWorktree,
			Timeout:     *workerTimeout,
		}
		if *exportBranch {
			cw.KeepBranchOnChanges = true
			cw.DeliveryBranch = "swe/" + rid
		}
		worker = cw
	}

	eng, err := sweflow.NewEngine(sweflow.EngineConfig{
		RepoRoot: absRepo,
		RunsDir:  outRuns,
		Guard:    guard,
		Assets: &sweflow.VaultCLIAssetProvider{
			RepoRoot: absRepo,
			RunsDir:  outRuns,
			TopK:     5,
		},
		Worker: worker,
		Verifier: &sweflow.CommandGateVerifier{
			RepoRoot: absRepo,
			Commands: gateCommands,
		},
		MaxSelfHealAttempts:     *maxRetries,
		ImmutablePaths:          immutablePaths,
		MaxRunUSD:               maxRunUSD,
		DailyCapUSD:             dailyCapUSD,
		MaxConsecutiveSameError: maxSameErr,
		PricingCatalogPath:      resolvedPricing,
		NotifyDir:               strings.TrimSpace(*notifyDir),
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "init sweflow engine: %v\n", err)
		return 1
	}

	totalTimeout := 3 * time.Minute
	if len(workerArgv) > 0 && *workerTimeout > 0 {
		attempts := *maxRetries
		if attempts <= 0 {
			attempts = 3
		}
		candidate := time.Duration(attempts)*(*workerTimeout) + 2*time.Minute
		if candidate > totalTimeout {
			totalTimeout = candidate
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), totalTimeout)
	defer cancel()

	outcome, err := eng.Run(ctx, rid, sweflow.WorkItem{
		ID:            *taskID,
		Title:         *title,
		Source:        *source,
		TrustedAuthor: true,
		Prompt:        *prompt,
		Stack:         *stack,
		TargetPaths:   targetPaths,
		RequestedTier: sweflow.RiskTier(strings.ToUpper(strings.TrimSpace(*tier))),
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "ar-swe run error: %v\n", err)
		return 1
	}

	b, _ := json.MarshalIndent(outcome, "", "  ")
	fmt.Println(string(b))
	if !outcome.Proof.Passed {
		return 1
	}
	return 0
}

func runEvolve(args []string) int {
	fs := flag.NewFlagSet("evolve", flag.ContinueOnError)
	repoRoot := fs.String("repo", ".", "repository root")
	runsDir := fs.String("runs-dir", "", "runs artifact directory (default <repo>/runs)")
	kbDir := fs.String("kb", "", "OKS knowledge base directory (default <repo>/kb/oks)")
	generations := fs.Int("generations", 2, "evolution generations")
	offspring := fs.Int("offspring", 2, "offspring candidates per generation")
	if err := fs.Parse(args); err != nil {
		return 2
	}
	absRepo, err := filepath.Abs(strings.TrimSpace(*repoRoot))
	if err != nil {
		fmt.Fprintf(os.Stderr, "resolve repo: %v\n", err)
		return 1
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	res, err := sweflow.RunEvolutionCycle(ctx, sweflow.EvolutionCycleConfig{
		RepoRoot:        absRepo,
		RunsDir:         strings.TrimSpace(*runsDir),
		KBDir:           strings.TrimSpace(*kbDir),
		Generations:     *generations,
		OffspringPerGen: *offspring,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "ar-swe evolve error: %v\n", err)
		return 1
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	fmt.Println(string(b))
	return 0
}

func defaultGateCommands() []sweflow.GateCommand {
	return []sweflow.GateCommand{
		{
			Level:   "L1",
			Name:    "swe-vault-lint",
			Argv:    []string{"python3", "scripts/swe_vault.py", "lint", "--check-git-drift"},
			Timeout: 30 * time.Second,
		},
		{
			Level:   "L1",
			Name:    "swe-vault-enforce",
			Argv:    []string{"python3", "scripts/swe_vault.py", "enforce"},
			Timeout: 30 * time.Second,
		},
		{
			Level:   "L1",
			Name:    "architecture-boundaries",
			Argv:    []string{"go", "run", "./cmd/ar", "check-boundaries"},
			Timeout: 45 * time.Second,
		},
		{
			Level:   "L2",
			Name:    "swe-vault-unit-tests",
			Argv:    []string{"python3", "-m", "unittest", "tests/test_swe_vault.py"},
			Timeout: 30 * time.Second,
		},
		{
			Level:   "L2",
			Name:    "go-core-race-tests",
			Argv:    []string{"go", "test", "-count=1", "-race", "./internal/contracts/...", "./internal/domain/...", "./internal/sweflow/...", "./internal/api/...", "./internal/oks/..."},
			Timeout: 90 * time.Second,
		},
	}
}
