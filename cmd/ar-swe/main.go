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

func main() {
	os.Exit(run(os.Args[1:]))
}

func run(args []string) int {
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: ar-swe run [--repo .] [--runs-dir runs] [--run-id <id>] [--task-id <id>] [--title <str>] [--stack go|typescript|python] [--source ci_failure|human] [--target-path <rel>]")
		return 2
	}
	if args[0] != "run" {
		fmt.Fprintf(os.Stderr, "unknown subcommand %q (expected: run)\n", args[0])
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
	if err := fs.Parse(args[1:]); err != nil {
		return 2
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

	eng, err := sweflow.NewEngine(sweflow.EngineConfig{
		RepoRoot: absRepo,
		RunsDir:  outRuns,
		Guard: sweflow.ProjectGuard{
			ProfileID:        "auto-research-agentarts",
			MountedVerticals: []string{"swe-core", "swe-backend", "swe-web"},
			NonGoalKeywords:  []string{"多租户SaaS登录", "自研底层Harness"},
		},
		Assets: &sweflow.VaultCLIAssetProvider{
			RepoRoot: absRepo,
			TopK:     5,
		},
		Worker: auditWorker{},
		Verifier: &sweflow.CommandGateVerifier{
			RepoRoot: absRepo,
			Commands: []sweflow.GateCommand{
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
			},
		},
		MaxSelfHealAttempts: *maxRetries,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "init sweflow engine: %v\n", err)
		return 1
	}

	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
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
