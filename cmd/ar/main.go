package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/evalpack"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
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
  ar judge --run-dir <dir> [--secrets-dir <dir>] [--isolation-mode <mode>] [--docker-image-digest <d>] [--overwrite]
                                      Run isolated blind judge and emit task_trial.json
  ar gate --baseline-dir <dir> --candidate-dir <dir> [--governance eval_packs/governance.yaml] [--batch-id <id>] [--split <split>] [--eval-stats workers/python/eval_stats.py] [--out <path>] [--overwrite]
                                      Evaluate 4D Pareto batch verdict across baseline vs candidate TaskTrials
  ar oks <snapshot|recall|promote> ...
                                      Manage local OKS knowledge cards (kb/oks) without repo bloat
  ar eval-pack <check|list> ...       Validate catalog.yaml Group Splits or list benchmark tasks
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
	secretsDir := fsFlags.String("secrets-dir", "", "off-repo hidden evaluation directory (defaults to AR_EVAL_SECRETS_DIR)")
	isoMode := fsFlags.String("isolation-mode", judge.IsolationSubprocessWorktree, "isolation tier (subprocess_worktree|rootless_docker)")
	digest := fsFlags.String("docker-image-digest", "", "pinned container image digest for rootless_docker")
	pythonBin := fsFlags.String("python", "python3", "python executable path")
	overwrite := fsFlags.Bool("overwrite", false, "overwrite existing task_trial.json")
	if err := fsFlags.Parse(args); err != nil {
		return 2
	}
	if *runDir == "" {
		fmt.Fprintln(os.Stderr, "error: --run-dir is required")
		return 2
	}
	trial, err := judge.JudgeRun(context.Background(), *runDir, judge.Options{
		SecretsDir:        *secretsDir,
		IsolationMode:     *isoMode,
		DockerImageDigest: *digest,
		PythonBin:         *pythonBin,
		Overwrite:         *overwrite,
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 2
	}
	b, _ := json.MarshalIndent(trial, "", "  ")
	fmt.Println(string(b))
	return 0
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
		fmt.Fprintln(os.Stderr, "usage: ar oks <snapshot|recall|promote> [flags]")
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
		allowPrivate := fsFlags.Bool("allow-private", false, "include private KB cards")
		privateKB := fsFlags.String("private-kb", "", "path to optional private OKS root")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		if strings.TrimSpace(*query) == "" {
			fmt.Fprintln(os.Stderr, "error: --query is required")
			return 2
		}
		res, err := oks.Recall(*kbDir, *runID, *stage, *query, *topK, *allowPrivate, *privateKB)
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
	default:
		fmt.Fprintf(os.Stderr, "unknown oks subcommand %q (expected snapshot|recall|promote)\n", args[0])
		return 2
	}
}

func runEvalPack(args []string) int {
	if len(args) < 1 {
		fmt.Fprintln(os.Stderr, "usage: ar eval-pack <check|list> [flags]")
		return 2
	}
	switch args[0] {
	case "check":
		fsFlags := flag.NewFlagSet("eval-pack check", flag.ContinueOnError)
		catPath := fsFlags.String("catalog", filepath.Join("eval_packs", "catalog.yaml"), "path to catalog.yaml")
		if err := fsFlags.Parse(args[1:]); err != nil {
			return 2
		}
		specs, err := evalpack.LoadCatalog(*catPath)
		if err != nil {
			fmt.Fprintf(os.Stderr, "error: %v\n", err)
			return 1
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
	default:
		fmt.Fprintf(os.Stderr, "unknown eval-pack subcommand %q (expected check|list)\n", args[0])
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
