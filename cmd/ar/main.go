package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"go/parser"
	"go/token"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/api"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/evalpack"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/sweflow"
)

const version = "0.4.0-main"

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	switch os.Args[1] {
	case "version":
		out := map[string]string{
			"binary":  "ar",
			"version": version,
			"go":      runtime.Version(),
			"os_arch": runtime.GOOS + "/" + runtime.GOARCH,
		}
		b, _ := json.MarshalIndent(out, "", "  ")
		fmt.Println(string(b))
	case "validate":
		os.Exit(runValidate(os.Args[2:]))
	case "freeze":
		os.Exit(runFreeze(os.Args[2:]))
	case "judge":
		os.Exit(runJudge(os.Args[2:]))
	case "gate":
		os.Exit(runGate(os.Args[2:]))
	case "oks":
		os.Exit(runOKS(os.Args[2:]))
	case "eval-pack":
		os.Exit(runEvalPack(os.Args[2:]))
	case "serve":
		os.Exit(runServe(os.Args[2:]))
	case "fixup":
		os.Exit(runFixup(os.Args[2:]))
	case "visual-proof":
		os.Exit(runVisualProof(os.Args[2:]))
	case "scaffold":
		os.Exit(runScaffold(os.Args[2:]))
	case "check-boundaries":
		os.Exit(runCheckBoundaries(os.Args[2:]))
	case "-h", "--help", "help":
		usage()
	default:
		fmt.Fprintf(os.Stderr, "unknown subcommand %q\n", os.Args[1])
		usage()
		os.Exit(2)
	}
}

func usage() {
	fmt.Println(`ar — Auto Research Go Control Plane CLI (M3 Track B)

Usage:
  ar version                          Print binary and runtime metadata
  ar validate --run-dir <path>        Verify the 5 cross-file SHA-256 contract invariants
  ar freeze --recipe <path> --run-dir <dir> [--model <m>] [--router-mode <mode>] [--overwrite]
                                      Deterministically freeze a v0.4 Recipe into resolved_recipe.json
  ar judge (--run-dir <dir> | --batch-dir <dir>) [--secrets-dir <dir>] [--isolation-mode <mode>] [--docker-image-digest <d>] [--overwrite]
                                      Run isolated blind judge and emit task_trial.json (or batch summary)
  ar gate --baseline-dir <dir> --candidate-dir <dir> [--governance eval_packs/governance.yaml] [--batch-id <id>] [--split <split>] [--eval-stats workers/python/eval_stats.py] [--out <path>] [--overwrite]
                                      Evaluate 4D Pareto batch verdict across baseline vs candidate TaskTrials
  ar oks <snapshot|recall|promote|deprecate|audit-drafts> ...
                                      Manage local OKS knowledge cards (kb/oks) without repo bloat
  ar eval-pack <check|list|calibrate> ...
                                      Validate catalog.yaml Group Splits, list tasks, or calibrate UserSimulator
  ar serve [--addr 127.0.0.1:8090] [--runs-dir runs] [--kb kb/oks]
                                      Start HTTP/SSE decision-console backend for trace replay, 4D Pareto & OKS Mode-B
  ar fixup --run-id <id> [--base <ref> --head <ref>] [--notes <text>] [--blamed <ids>]
                                      Capture Human Fixup Diff into Mode-B OKS draft, evolution/telemetry ledgers & refresh FastLoop
  ar visual-proof [--url <url>] [--out-dir <dir>] [--name <png>] [--web-dir <dir>] [--browser <path>]
                                      Capture real headless Chromium/Edge screenshot + DOM health report
  ar scaffold --out <dir> [--project-id <id>] [--ui-preset <id>] [--modules <01,06,07>] [--overwrite]
                                      Instantiate UI preset, SQLite WAL migrations, Go/TS scaffolds & project-harness.json
  ar check-boundaries [--root <dir>]  Verify one-way Go module import firewall`)
}

func runValidate(args []string) int {
	fs := flag.NewFlagSet("validate", flag.ContinueOnError)
	runDir := fs.String("run-dir", "", "path to runs/<run_id> artifact directory")
	if err := fs.Parse(args); err != nil {
		return 2
	}
	if *runDir == "" {
		fmt.Fprintln(os.Stderr, "error: --run-dir is required")
		return 2
	}
	report, err := contracts.VerifyRunDir(*runDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	b, _ := json.MarshalIndent(report, "", "  ")
	fmt.Println(string(b))
	if !report.OK {
		return 1
	}
	return 0
}

func runFreeze(args []string) int {
	fsFlags := flag.NewFlagSet("freeze", flag.ContinueOnError)
	recipePath := fsFlags.String("recipe", "", "path to source v0.4 recipe JSON")
	runDir := fsFlags.String("run-dir", "", "target run artifact directory")
	model := fsFlags.String("model", "", "default model applied to all recipe stages")
	routerMode := fsFlags.String("router-mode", "passthrough", "model router mode")
	overwrite := fsFlags.Bool("overwrite", false, "overwrite existing resolved_recipe.json")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if *recipePath == "" || *runDir == "" || *model == "" {
		fmt.Fprintln(os.Stderr, "error: --recipe, --run-dir, and --model are required")
		return 2
	}

	src, err := recipe.LoadRecipe(*recipePath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	resolved, err := recipe.Resolve(src, recipe.ResolveOptions{
		DefaultModel: *model,
		RouterMode:   *routerMode,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	outPath, fileSHA, err := recipe.WriteResolved(*runDir, resolved, *overwrite)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	out := map[string]string{
		"resolved_recipe_path":   outPath,
		"resolved_recipe_sha256": fileSHA,
		"recipe_content_sha256":  resolved.RecipeContentSHA256,
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	return 0
}

func runJudge(args []string) int {
	fsFlags := flag.NewFlagSet("judge", flag.ContinueOnError)
	runDir := fsFlags.String("run-dir", "", "path to runs/<run_id> artifact directory")
	batchDir := fsFlags.String("batch-dir", "", "path to batch directory containing slot bundles with task_input.json")
	secretsDir := fsFlags.String("secrets-dir", "", "off-repo hidden evaluation directory (defaults to AR_EVAL_SECRETS_DIR)")
	isoMode := fsFlags.String("isolation-mode", judge.IsolationSubprocessWorktree, "isolation tier (subprocess_worktree|rootless_docker)")
	digest := fsFlags.String("docker-image-digest", "", "pinned container image digest for rootless_docker")
	pythonBin := fsFlags.String("python", "python3", "python executable path")
	goCache := fsFlags.String("go-cache", "", "optional shared GOCACHE directory for Go test runs")
	concurrency := fsFlags.Int("concurrency", defaultJudgeConcurrency(), "worker concurrency for --batch-dir")
	overwrite := fsFlags.Bool("overwrite", false, "overwrite existing task_trial.json")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if (*runDir == "" && *batchDir == "") || (*runDir != "" && *batchDir != "") {
		fmt.Fprintln(os.Stderr, "error: exactly one of --run-dir or --batch-dir is required")
		return 2
	}
	opts := judge.Options{
		SecretsDir:        *secretsDir,
		IsolationMode:     *isoMode,
		DockerImageDigest: *digest,
		PythonBin:         *pythonBin,
		GoCacheDir:        strings.TrimSpace(*goCache),
		Overwrite:         *overwrite,
	}
	if *runDir != "" {
		trial, err := judge.JudgeRun(context.Background(), *runDir, opts)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 2
		}
		b, _ := json.MarshalIndent(trial, "", "  ")
		fmt.Println(string(b))
		return 0
	}

	runDirs, err := findJudgeRunDirs(*batchDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error scanning batch-dir %s: %v\n", *batchDir, err)
		return 2
	}
	if len(runDirs) == 0 {
		fmt.Fprintf(os.Stderr, "error: no slot bundles containing task_input.json found under %s\n", *batchDir)
		return 2
	}
	trials := make([]*judge.TaskTrial, len(runDirs))
	errs := make([]error, len(runDirs))
	workers := *concurrency
	if workers < 1 {
		workers = 1
	}
	if workers > len(runDirs) {
		workers = len(runDirs)
	}
	if workers == 1 {
		for i, dir := range runDirs {
			trials[i], errs[i] = judge.JudgeRun(context.Background(), dir, opts)
		}
	} else {
		jobs := make(chan int, len(runDirs))
		for i := range runDirs {
			jobs <- i
		}
		close(jobs)
		var wg sync.WaitGroup
		for w := 0; w < workers; w++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for idx := range jobs {
					trials[idx], errs[idx] = judge.JudgeRun(context.Background(), runDirs[idx], opts)
				}
			}()
		}
		wg.Wait()
	}
	byStatus := make(map[string]int)
	for i, trial := range trials {
		if errs[i] != nil {
			fmt.Fprintf(os.Stderr, "error judging %s: %v\n", runDirs[i], errs[i])
			return 2
		}
		byStatus[trial.Status]++
	}
	out := map[string]any{
		"batch_dir": *batchDir,
		"total":     len(trials),
		"by_status": byStatus,
		"trials":    trials,
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	return 0
}

func defaultJudgeConcurrency() int {
	n := runtime.NumCPU()
	if n > 8 {
		return 8
	}
	if n < 1 {
		return 1
	}
	return n
}

func findJudgeRunDirs(batchDir string) ([]string, error) {
	absDir, err := filepath.Abs(batchDir)
	if err != nil {
		return nil, err
	}
	var dirs []string
	err = filepath.WalkDir(absDir, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		rel, _ := filepath.Rel(absDir, path)
		depth := 0
		if rel != "." {
			depth = strings.Count(filepath.ToSlash(rel), "/") + 1
		}
		if d.IsDir() {
			switch d.Name() {
			case "_scheduler", ".worktrees", ".git":
				return filepath.SkipDir
			}
			if depth >= 3 {
				return filepath.SkipDir
			}
			return nil
		}
		if d.Name() == "task_input.json" {
			dirs = append(dirs, filepath.Dir(path))
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Strings(dirs)
	return dirs, nil
}

func runGate(args []string) int {
	fsFlags := flag.NewFlagSet("gate", flag.ContinueOnError)
	baseDir := fsFlags.String("baseline-dir", "", "directory containing baseline task_trial.json artifacts")
	candDir := fsFlags.String("candidate-dir", "", "directory containing candidate task_trial.json artifacts")
	govPath := fsFlags.String("governance", filepath.Join("eval_packs", "governance.yaml"), "path to governance.yaml")
	batchID := fsFlags.String("batch-id", "batch-eval-01", "batch identifier")
	split := fsFlags.String("split", "dev", "dataset split (smoke|dev|validation|sealed_holdout)")
	evalStats := fsFlags.String("eval-stats", filepath.Join("workers", "python", "eval_stats.py"), "path to eval_stats.py (empty to skip)")
	pythonBin := fsFlags.String("python", "python3", "python executable path")
	outPath := fsFlags.String("out", "", "optional output path for batch_verdict.json")
	overwrite := fsFlags.Bool("overwrite", false, "overwrite existing --out file")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if *baseDir == "" || *candDir == "" {
		fmt.Fprintln(os.Stderr, "error: --baseline-dir and --candidate-dir are required")
		return 2
	}
	gov, govSHA, err := gate.LoadGovernance(*govPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 2
	}
	baseTrials, err := gate.LoadTrialsFromDir(*baseDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error loading baseline trials: %v\n", err)
		return 2
	}
	candTrials, err := gate.LoadTrialsFromDir(*candDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error loading candidate trials: %v\n", err)
		return 2
	}

	statsScript := *evalStats
	if statsScript != "" {
		if _, err := os.Stat(statsScript); os.IsNotExist(err) {
			statsScript = ""
		}
	}

	verdict, err := gate.Evaluate(context.Background(), gate.EvaluateRequest{
		BatchID:                *batchID,
		DatasetSplit:           *split,
		BaselineBatchID:        filepath.Base(filepath.Clean(*baseDir)),
		CandidateBatchID:       filepath.Base(filepath.Clean(*candDir)),
		Governance:             gov,
		GovernancePolicySHA256: govSHA,
		BaselineTrials:         baseTrials,
		CandidateTrials:        candTrials,
		EvalStatsScript:        statsScript,
		PythonBin:              *pythonBin,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 2
	}
	if *outPath != "" {
		if err := gate.WriteVerdict(*outPath, verdict, *overwrite); err != nil {
			fmt.Fprintf(os.Stderr, "error writing verdict: %v\n", err)
			return 2
		}
	}
	b, _ := json.MarshalIndent(verdict, "", "  ")
	fmt.Println(string(b))
	if verdict.Verdict == gate.VerdictRollback {
		return 1
	}
	return 0
}

func runOKS(args []string) int {
	if len(args) < 1 {
		fmt.Fprintln(os.Stderr, "usage: ar oks <snapshot|recall|promote|deprecate|audit-drafts> [flags]")
		return 2
	}
	switch args[0] {
	case "snapshot":
		fsFlags := flag.NewFlagSet("oks snapshot", flag.ContinueOnError)
		kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		ref, err := oks.SnapshotDir(filepath.Join(*kbDir, "wiki"))
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		b, _ := json.MarshalIndent(map[string]string{
			"kb":               *kbDir,
			"oks_snapshot_ref": ref,
		}, "", "  ")
		fmt.Println(string(b))
		return 0
	case "recall":
		fsFlags := flag.NewFlagSet("oks recall", flag.ContinueOnError)
		kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
		query := fsFlags.String("query", "", "search query")
		topK := fsFlags.Int("top-k", 3, "maximum items to return")
		runID := fsFlags.String("run-id", "cli-recall", "run identifier")
		stage := fsFlags.String("stage", "plan", "recipe stage")
		modelTier := fsFlags.String("model-tier", "", "optional model tier filter (e.g. local-32b|frontier)")
		allowPrivate := fsFlags.Bool("allow-private", false, "include private KB cards")
		privateKB := fsFlags.String("private-kb", "", "path to optional private OKS root")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		if strings.TrimSpace(*query) == "" {
			fmt.Fprintln(os.Stderr, "error: --query is required")
			return 2
		}
		res, err := oks.RecallWithOptions(*kbDir, oks.RecallOptions{
			RunID:        *runID,
			Stage:        *stage,
			Query:        *query,
			TopK:         *topK,
			ModelTier:    *modelTier,
			AllowPrivate: *allowPrivate,
			PrivateRoot:  *privateKB,
		})
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		b, _ := json.MarshalIndent(res, "", "  ")
		fmt.Println(string(b))
		return 0
	case "promote":
		fsFlags := flag.NewFlagSet("oks promote", flag.ContinueOnError)
		kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
		candID := fsFlags.String("candidate-id", "", "candidate draft ID")
		signoff := fsFlags.String("signoff", "", "human reviewer signoff")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		if strings.TrimSpace(*candID) == "" || strings.TrimSpace(*signoff) == "" {
			fmt.Fprintln(os.Stderr, "error: --candidate-id and --signoff are required")
			return 2
		}
		wikiPath, err := oks.PromoteDraft(*kbDir, *candID, *signoff)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		b, _ := json.MarshalIndent(map[string]string{
			"candidate_id": *candID,
			"wiki_path":    wikiPath,
			"signoff":      *signoff,
		}, "", "  ")
		fmt.Println(string(b))
		return 0
	case "deprecate":
		fsFlags := flag.NewFlagSet("oks deprecate", flag.ContinueOnError)
		kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
		candID := fsFlags.String("candidate-id", "", "wiki card candidate ID to deprecate")
		reason := fsFlags.String("reason", "", "deprecation reason")
		signoff := fsFlags.String("signoff", "", "human reviewer signoff")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		if strings.TrimSpace(*candID) == "" || strings.TrimSpace(*reason) == "" || strings.TrimSpace(*signoff) == "" {
			fmt.Fprintln(os.Stderr, "error: --candidate-id, --reason, and --signoff are required")
			return 2
		}
		depPath, err := oks.DeprecateCard(*kbDir, *candID, *reason, *signoff)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		b, _ := json.MarshalIndent(map[string]string{
			"candidate_id":    *candID,
			"deprecated_path": depPath,
			"reason":          *reason,
			"signoff":         *signoff,
		}, "", "  ")
		fmt.Println(string(b))
		return 0
	case "audit-drafts":
		fsFlags := flag.NewFlagSet("oks audit-drafts", flag.ContinueOnError)
		kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		items, err := oks.AuditDrafts(*kbDir)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		promotableCount := 0
		for _, item := range items {
			if item.Promotable {
				promotableCount++
			}
		}
		b, _ := json.MarshalIndent(map[string]any{
			"kb":               *kbDir,
			"total_drafts":     len(items),
			"promotable_count": promotableCount,
			"drafts":           items,
		}, "", "  ")
		fmt.Println(string(b))
		return 0
	default:
		fmt.Fprintf(os.Stderr, "unknown oks subcommand %q (expected snapshot|recall|promote|deprecate|audit-drafts)\n", args[0])
		return 2
	}
}

func runEvalPack(args []string) int {
	if len(args) < 1 {
		fmt.Fprintln(os.Stderr, "usage: ar eval-pack <check|list|calibrate> [flags]")
		return 2
	}
	switch args[0] {
	case "check":
		fsFlags := flag.NewFlagSet("eval-pack check", flag.ContinueOnError)
		catPath := fsFlags.String("catalog", filepath.Join("eval_packs", "catalog.yaml"), "path to catalog.yaml")
		requireDevMin := fsFlags.Int("require-dev-min", 0, "require Vertical 1 dev split completeness with at least N tasks (0 skips minimum check)")
		secretsDir := fsFlags.String("secrets-dir", os.Getenv("AR_EVAL_SECRETS_DIR"), "off-repo hidden evaluation directory (defaults to AR_EVAL_SECRETS_DIR)")
		requireSecrets := fsFlags.Bool("require-secrets", false, "fail if secrets-dir / AR_EVAL_SECRETS_DIR is unset")
		splitFilter := fsFlags.String("split", "", "optional split filter for --secrets-dir and --repos-dir checks")
		repoRoot := fsFlags.String("repo-root", ".", "repository root used to reject inside-repo secrets directories")
		reposDir := fsFlags.String("repos-dir", "", "optional directory containing local task clones (<task_id> or <group_id>) for upstream_source_sha256 verification")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		visited := make(map[string]bool)
		fsFlags.Visit(func(f *flag.Flag) {
			visited[f.Name] = true
		})
		if !visited["require-dev-min"] && filepath.Clean(*catPath) == filepath.Join("eval_packs", "catalog.yaml") {
			*requireDevMin = 15
		}
		specs, err := evalpack.LoadCatalog(*catPath)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		if *requireDevMin > 0 {
			if err := evalpack.ValidateVertical1(specs, *requireDevMin); err != nil {
				fmt.Fprintf(os.Stderr, "error: %v\n", err)
				return 1
			}
		}

		var secReport *evalpack.SecretsReport
		trimmedSecrets := strings.TrimSpace(*secretsDir)
		if *requireSecrets && trimmedSecrets == "" {
			fmt.Fprintln(os.Stderr, "error: --require-secrets set but --secrets-dir / AR_EVAL_SECRETS_DIR is empty")
			return 1
		}
		if trimmedSecrets != "" {
			secReport, err = evalpack.ValidateSecretsDir(specs, trimmedSecrets, *repoRoot, *splitFilter)
			if err != nil {
				fmt.Fprintf(os.Stderr, "error: %v\n", err)
				return 1
			}
		}

		reposVerified := 0
		if trimmedRepos := strings.TrimSpace(*reposDir); trimmedRepos != "" {
			targetSpecs := specs
			if *splitFilter != "" {
				targetSpecs, err = evalpack.FilterBySplit(specs, *splitFilter)
				if err != nil {
					fmt.Fprintf(os.Stderr, "error: %v\n", err)
					return 2
				}
			}
			for _, s := range targetSpecs {
				if s.UpstreamSourceSHA256 == "" {
					continue
				}
				candidateRepo := filepath.Join(trimmedRepos, s.TaskID)
				if st, statErr := os.Stat(candidateRepo); statErr != nil || !st.IsDir() {
					candidateRepo = filepath.Join(trimmedRepos, s.GroupID)
				}
				if err := evalpack.VerifyTaskSource(s, candidateRepo); err != nil {
					fmt.Fprintf(os.Stderr, "error: %v\n", err)
					return 1
				}
				reposVerified++
			}
		}

		bySplit := make(map[string]int)
		groups := make(map[string]bool)
		for _, s := range specs {
			bySplit[s.Split]++
			groups[s.GroupID] = true
		}
		out := map[string]any{
			"ok":          true,
			"catalog":     *catPath,
			"total_tasks": len(specs),
			"group_count": len(groups),
			"by_split":    bySplit,
		}
		if secReport != nil {
			out["secrets_report"] = secReport
		}
		if strings.TrimSpace(*reposDir) != "" {
			out["repos_verified"] = reposVerified
		}
		b, _ := json.MarshalIndent(out, "", "  ")
		fmt.Println(string(b))
		return 0
	case "list":
		fsFlags := flag.NewFlagSet("eval-pack list", flag.ContinueOnError)
		catPath := fsFlags.String("catalog", filepath.Join("eval_packs", "catalog.yaml"), "path to catalog.yaml")
		split := fsFlags.String("split", "", "optional split filter (smoke|dev|validation|sealed_holdout)")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		specs, err := evalpack.LoadCatalog(*catPath)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
		}
		if *split != "" {
			specs, err = evalpack.FilterBySplit(specs, *split)
			if err != nil {
				fmt.Fprintf(os.Stderr, "error: %v\n", err)
				return 2
			}
		}
		b, _ := json.MarshalIndent(specs, "", "  ")
		fmt.Println(string(b))
		return 0
	case "calibrate":
		fsFlags := flag.NewFlagSet("eval-pack calibrate", flag.ContinueOnError)
		simPath := fsFlags.String("sim-answers", "", "path to JSON array of UserSimulator ClarificationAnswer objects")
		humanPath := fsFlags.String("human-answers", "", "path to JSON array of human spot-check ClarificationAnswer objects")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		if strings.TrimSpace(*simPath) == "" || strings.TrimSpace(*humanPath) == "" {
			fmt.Fprintln(os.Stderr, "error: --sim-answers and --human-answers are required")
			return 2
		}
		var simAns, humanAns []domain.ClarificationAnswer
		rawSim, err := os.ReadFile(*simPath)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error reading sim-answers: %v\n", err)
			return 1
		}
		if err := json.Unmarshal(rawSim, &simAns); err != nil {
			fmt.Fprintf(os.Stderr, "error parsing sim-answers: %v\n", err)
			return 1
		}
		rawHuman, err := os.ReadFile(*humanPath)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error reading human-answers: %v\n", err)
			return 1
		}
		if err := json.Unmarshal(rawHuman, &humanAns); err != nil {
			fmt.Fprintf(os.Stderr, "error parsing human-answers: %v\n", err)
			return 1
		}
		rep := evalpack.CalibrateWithHuman(simAns, humanAns)
		b, _ := json.MarshalIndent(rep, "", "  ")
		fmt.Println(string(b))
		return 0
	default:
		fmt.Fprintf(os.Stderr, "unknown eval-pack subcommand %q (expected check|list|calibrate)\n", args[0])
		return 2
	}
}

// runCheckBoundaries enforces the one-way dependency firewall:
// execution packages (agentloop, aci, stopgates, scheduler, harness) must NEVER import evaluation packages (judge, gate).
func runCheckBoundaries(args []string) int {
	flags := flag.NewFlagSet("check-boundaries", flag.ContinueOnError)
	root := flags.String("root", ".", "repository root")
	if err := flags.Parse(args); err != nil {
		return 2
	}
	internalDir := filepath.Join(*root, "internal")
	fset := token.NewFileSet()
	var violations []string

	err := filepath.WalkDir(internalDir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			if os.IsNotExist(err) {
				return nil
			}
			return err
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") {
			return nil
		}
		rel, _ := filepath.Rel(internalDir, path)
		pkg := strings.Split(filepath.ToSlash(rel), "/")[0]
		if pkg != "agentloop" && pkg != "aci" && pkg != "stopgates" && pkg != "scheduler" && pkg != "harness" {
			return nil
		}
		fileAST, parseErr := parser.ParseFile(fset, path, nil, parser.ImportsOnly)
		if parseErr != nil {
			return parseErr
		}
		for _, imp := range fileAST.Imports {
			importPath := strings.Trim(imp.Path.Value, `"`)
			if strings.Contains(importPath, "/internal/judge") || strings.Contains(importPath, "/internal/gate") {
				violations = append(violations, fmt.Sprintf("%s imports forbidden %s", filepath.ToSlash(rel), importPath))
			}
		}
		return nil
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	out := map[string]any{
		"ok":         len(violations) == 0,
		"violations": violations,
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	if len(violations) > 0 {
		return 1
	}
	return 0
}

func runServe(args []string) int {
	fsFlags := flag.NewFlagSet("serve", flag.ContinueOnError)
	addr := fsFlags.String("addr", "127.0.0.1:8090", "listen address")
	runsDir := fsFlags.String("runs-dir", "runs", "path to runs artifact directory")
	kbDir := fsFlags.String("kb", filepath.Join("kb", "oks"), "path to OKS knowledge base root")
	webDir := fsFlags.String("web-dir", filepath.Join("src", "autoresearch", "web"), "path to packaged web assets directory")
	enableDispatch := fsFlags.Bool("enable-dispatch", false, "enable POST /api/v1/dispatch write queue endpoint (read-only by default)")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	srv := &http.Server{
		Addr:              *addr,
		Handler:           api.NewHandler(api.Config{RunsDir: *runsDir, KBDir: *kbDir, WebDir: *webDir, AllowDispatch: *enableDispatch}),
		ReadHeaderTimeout: 10 * time.Second,
	}
	fmt.Fprintf(os.Stderr, "ar serve listening on http://%s (runs=%s kb=%s web=%s)\n", *addr, *runsDir, *kbDir, *webDir)
	if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		fmt.Fprintf(os.Stderr, "serve error: %v\n", err)
		return 1
	}
	return 0
}

func runFixup(args []string) int {
	fsFlags := flag.NewFlagSet("fixup", flag.ContinueOnError)
	repoRoot := fsFlags.String("repo", ".", "repository root")
	runsDir := fsFlags.String("runs-dir", "", "runs directory (defaults to <repo>/runs)")
	kbDir := fsFlags.String("kb", "", "OKS knowledge base directory (defaults to <repo>/kb/oks)")
	runID := fsFlags.String("run-id", "", "associated SWE run ID")
	taskID := fsFlags.String("task-id", "", "optional task ID override")
	title := fsFlags.String("title", "", "optional fixup title")
	baseRef := fsFlags.String("base", "", "agent delivery commit/ref")
	headRef := fsFlags.String("head", "", "human fixup commit/ref")
	agentPatch := fsFlags.String("agent-patch", "", "optional path to agent patch file")
	humanPatch := fsFlags.String("human-patch", "", "optional path to human patch file")
	notes := fsFlags.String("notes", "", "human review or rejection notes")
	blamed := fsFlags.String("blamed", "", "comma-separated blamed asset IDs")
	skipFastLoop := fsFlags.Bool("skip-fast-loop", false, "skip swe_vault refresh/catalog after capture")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if strings.TrimSpace(*runID) == "" {
		fmt.Fprintln(os.Stderr, "error: --run-id is required")
		return 2
	}
	var blamedList []string
	for _, raw := range strings.Split(*blamed, ",") {
		if t := strings.TrimSpace(raw); t != "" {
			blamedList = append(blamedList, t)
		}
	}
	res, err := sweflow.CaptureFixupDiff(context.Background(), sweflow.FixupDiffConfig{
		RepoRoot:       *repoRoot,
		RunsDir:        *runsDir,
		KBDir:          *kbDir,
		RunID:          *runID,
		TaskID:         *taskID,
		Title:          *title,
		BaseRef:        *baseRef,
		HeadRef:        *headRef,
		AgentPatchPath: *agentPatch,
		HumanPatchPath: *humanPatch,
		ReviewNotes:    *notes,
		BlamedAssetIDs: blamedList,
		SkipFastLoop:   *skipFastLoop,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	fmt.Println(string(b))
	return 0
}

func runVisualProof(args []string) int {
	fsFlags := flag.NewFlagSet("visual-proof", flag.ContinueOnError)
	repoRoot := fsFlags.String("repo", ".", "repository root")
	outDir := fsFlags.String("out-dir", ".", "output directory for visual_health.json and screenshot")
	url := fsFlags.String("url", "", "optional target preview URL (defaults to ephemeral web server if omitted)")
	name := fsFlags.String("name", "after_proof.png", "screenshot filename inside --out-dir")
	webDir := fsFlags.String("web-dir", "", "optional web bundle directory")
	browserBin := fsFlags.String("browser", "", "optional explicit headless chromium/playwright binary path")
	runID := fsFlags.String("run-id", "manual-visual-proof", "run identifier recorded in visual_health.json")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	absOut, err := filepath.Abs(strings.TrimSpace(*outDir))
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: resolve --out-dir: %v\n", err)
		return 1
	}
	if err := os.MkdirAll(absOut, 0o755); err != nil {
		fmt.Fprintf(os.Stderr, "error: mkdir --out-dir: %v\n", err)
		return 1
	}
	capturer := &sweflow.DefaultVisualProofCapturer{}
	report, err := capturer.Capture(context.Background(), sweflow.VisualProofRequest{
		RepoRoot:       *repoRoot,
		DispatchDir:    absOut,
		RunID:          *runID,
		ModifiedFiles:  []string{"frontend/index.html"},
		HealthURL:      *url,
		WebDir:         *webDir,
		OutputFilename: *name,
		BrowserBinary:  *browserBin,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	raw, _ := json.MarshalIndent(report, "", "  ")
	_ = os.WriteFile(filepath.Join(absOut, "visual_health.json"), append(raw, '\n'), 0o644)
	fmt.Println(string(raw))
	if !report.Passed {
		return 1
	}
	return 0
}

func runScaffold(args []string) int {
	fsFlags := flag.NewFlagSet("scaffold", flag.ContinueOnError)
	repoRoot := fsFlags.String("repo", ".", "repository root containing scripts/swe_vault.py and assets/")
	outDir := fsFlags.String("out", "", "target directory for scaffolded project")
	projectID := fsFlags.String("project-id", "", "optional project identifier")
	uiPreset := fsFlags.String("ui-preset", "05-obsidian-pro-dark-studio", "UI preset ID or prefix")
	modules := fsFlags.String("modules", "01-iam-workspace", "comma-separated business module IDs or prefixes")
	overwrite := fsFlags.Bool("overwrite", false, "allow writing into existing non-empty target directory")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if strings.TrimSpace(*outDir) == "" {
		fmt.Fprintln(os.Stderr, "error: --out is required")
		return 2
	}
	absRepo, err := filepath.Abs(strings.TrimSpace(*repoRoot))
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: resolve --repo: %v\n", err)
		return 1
	}
	absOut, err := filepath.Abs(strings.TrimSpace(*outDir))
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: resolve --out: %v\n", err)
		return 1
	}
	vaultScript := filepath.Join(absRepo, "scripts", "swe_vault.py")
	cmdArgs := []string{
		vaultScript,
		"--root", absRepo,
		"scaffold",
		"--out", absOut,
		"--ui-preset", strings.TrimSpace(*uiPreset),
		"--modules", strings.TrimSpace(*modules),
		"--json",
	}
	if strings.TrimSpace(*projectID) != "" {
		cmdArgs = append(cmdArgs, "--project-id", strings.TrimSpace(*projectID))
	}
	if *overwrite {
		cmdArgs = append(cmdArgs, "--overwrite")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = absRepo
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	outBytes, err := cmd.Output()
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: swe_vault scaffold failed: %v (%s)\n", err, strings.TrimSpace(stderr.String()))
		return 1
	}

	harness, err := sweflow.LoadProjectHarness(filepath.Join(absOut, "project-harness.json"))
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: scaffolded project-harness.json invalid: %v\n", err)
		return 1
	}

	var parsed map[string]any
	if err := json.Unmarshal(outBytes, &parsed); err != nil {
		fmt.Println(string(outBytes))
		return 0
	}
	parsed["harness_validated"] = true
	parsed["harness_schema_version"] = harness.SchemaVersion
	b, _ := json.MarshalIndent(parsed, "", "  ")
	fmt.Println(string(b))
	return 0
}
