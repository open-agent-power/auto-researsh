package sweflow

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

var (
	fixupSafeIDRe    = regexp.MustCompile(`[^A-Za-z0-9._-]+`)
	fixupHostPathRe  = regexp.MustCompile(`(?:/mnt/[A-Za-z]|/home/[A-Za-z0-9_.-]+|[A-Za-z]:\\)[^\s"'` + "`" + `]+`)
)

// EvalStatsCI captures paired bootstrap confidence interval metrics from eval_stats.py.
type EvalStatsCI struct {
	MeanDelta float64 `json:"mean_delta"`
	CILow     float64 `json:"ci_low"`
	CIHigh    float64 `json:"ci_high"`
}

// EvalStatsReport mirrors the JSON output of workers/python/eval_stats.py.
type EvalStatsReport struct {
	SchemaVersion          string             `json:"schema_version"`
	NPairs                 int                `json:"n_pairs"`
	NUniqueTasks           int                `json:"n_unique_tasks"`
	InconclusiveSampleSize bool               `json:"inconclusive_sample_size"`
	Contingency            map[string]int     `json:"contingency"`
	Rates                  map[string]float64 `json:"rates"`
	McNemar                map[string]any     `json:"mcnemar"`
	PassRateDeltaCI        EvalStatsCI        `json:"pass_rate_delta_bootstrap_ci"`
	CostUSDDeltaCI         EvalStatsCI        `json:"cost_usd_delta_bootstrap_ci"`
}

// EvolutionHumanSummary translates slow/fast loop metrics into plain-Chinese human takeaways.
type EvolutionHumanSummary struct {
	Headline          string   `json:"headline"`
	LearnedSummary    string   `json:"learned_summary"`
	EliminatedSummary string   `json:"eliminated_summary"`
	MetricsSummary    string   `json:"metrics_summary"`
	LearnedItems      []string `json:"learned_items"`
	EliminatedItems   []string `json:"eliminated_items"`
	MetricHighlights  []string `json:"metric_highlights"`
	FullText          string   `json:"full_text"`
}

// FixupDiffConfig configures zero-friction Human Fixup Diff capture into Mode-B OKS & FastLoop.
type FixupDiffConfig struct {
	RepoRoot         string
	RunsDir          string
	KBDir            string
	RunID            string
	TaskID           string
	Title            string
	BaseRef          string
	HeadRef          string
	AgentPatchPath   string
	HumanPatchPath   string
	ReviewNotes      string
	BlamedAssetIDs   []string
	InjectedAssetIDs []string
	SkipTelemetry    bool
	SkipFastLoop     bool
}

// FixupDiffResult captures all artifacts produced by CaptureFixupDiff.
type FixupDiffResult struct {
	OK            bool            `json:"ok"`
	CandidateID   string          `json:"candidate_id"`
	RunID         string          `json:"run_id"`
	DraftPath     string          `json:"draft_path"`
	DraftRelPath  string          `json:"draft_rel_path"`
	EvolutionPath string          `json:"evolution_path"`
	TelemetryPath string          `json:"telemetry_path,omitempty"`
	ChangedLines  int             `json:"changed_lines"`
	ModifiedFiles []string        `json:"modified_files"`
	DiffSummary   string          `json:"diff_summary"`
	FastLoop      *FastLoopResult `json:"fast_loop,omitempty"`
	RecordedAt    string          `json:"recorded_at"`
}

// FastLoopResult captures one immediate online refresh of vault health and live catalog weights.
type FastLoopResult struct {
	RecordedAt       string         `json:"recorded_at"`
	RunsDir          string         `json:"runs_dir"`
	TotalCards       int            `json:"total_cards"`
	Counts           map[string]int `json:"counts"`
	BlamedCardIDs    []string       `json:"blamed_card_ids"`
	MissingAnchorIDs []string       `json:"missing_anchor_ids"`
	NeedsReviewCount int            `json:"needs_review_count"`
	CatalogOutRel    string         `json:"catalog_out_rel"`
}

// EvolutionCycleConfig configures one real slow-loop + fast-loop evolution execution.
type EvolutionCycleConfig struct {
	RepoRoot        string
	RunsDir         string
	KBDir           string
	PythonBin       string
	BaseRecipePath  string
	Generations     int
	OffspringPerGen int
}

// EvolutionCycleResult records real outputs from reflect_gepa_sim.py, evolve_recipe.py, eval_stats.py, and swe_vault.py.
type EvolutionCycleResult struct {
	SchemaVersion     string                 `json:"schema_version"`
	CycleID           string                 `json:"cycle_id"`
	RecordedAt        string                 `json:"recorded_at"`
	RunsAnalyzed      int                    `json:"runs_analyzed"`
	DraftsEmitted     int                    `json:"drafts_emitted"`
	EvolvedCandidates int                    `json:"evolved_candidates"`
	BaseFitness       float64                `json:"base_fitness"`
	BestFitness       float64                `json:"best_fitness"`
	BestCandidateID   string                 `json:"best_candidate_id,omitempty"`
	AcceptedNovel     int                    `json:"accepted_novel_candidates"`
	FastLoop          FastLoopResult         `json:"fast_loop"`
	EvalStats         *EvalStatsReport       `json:"eval_stats,omitempty"`
	HumanSummary      *EvolutionHumanSummary `json:"human_summary,omitempty"`
	CycleRelPath      string                 `json:"cycle_rel_path"`
	ReflectionRelPath string                 `json:"reflection_rel_path"`
	EvolveSummaryRel  string                 `json:"evolve_summary_rel_path"`
	EvalStatsRelPath  string                 `json:"eval_stats_rel_path,omitempty"`
	VaultRefreshRel   string                 `json:"vault_refresh_rel_path"`
	CandidateRelPaths []string               `json:"candidate_rel_paths,omitempty"`
	DraftIDs          []string               `json:"draft_ids,omitempty"`
}

// RunFastLoopRefresh executes `swe_vault.py refresh` and `swe_vault.py catalog` against live telemetry in runsDir.
func RunFastLoopRefresh(ctx context.Context, repoRoot, runsDir string) (FastLoopResult, error) {
	if strings.TrimSpace(repoRoot) == "" {
		return FastLoopResult{}, errors.New("repoRoot is required")
	}
	absRepo, err := filepath.Abs(strings.TrimSpace(repoRoot))
	if err != nil {
		return FastLoopResult{}, fmt.Errorf("resolve repoRoot: %w", err)
	}
	if strings.TrimSpace(runsDir) == "" {
		runsDir = filepath.Join(absRepo, "runs")
	}
	absRuns, err := filepath.Abs(strings.TrimSpace(runsDir))
	if err != nil {
		return FastLoopResult{}, fmt.Errorf("resolve runsDir: %w", err)
	}
	if err := os.MkdirAll(absRuns, 0o755); err != nil {
		return FastLoopResult{}, fmt.Errorf("mkdir runsDir: %w", err)
	}

	vaultScript := filepath.Join(absRepo, "scripts", "swe_vault.py")
	if _, err := os.Stat(vaultScript); err != nil {
		return FastLoopResult{}, fmt.Errorf("missing scripts/swe_vault.py: %w", err)
	}

	runCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()

	var refreshOut, refreshErr bytes.Buffer
	refreshCmd := exec.CommandContext(
		runCtx,
		"python3",
		vaultScript,
		"--root", absRepo,
		"refresh",
		"--runs-dir", absRuns,
		"--json",
	)
	refreshCmd.Dir = absRepo
	refreshCmd.Stdout = &refreshOut
	refreshCmd.Stderr = &refreshErr
	if err := refreshCmd.Run(); err != nil {
		return FastLoopResult{}, fmt.Errorf("swe_vault refresh failed: %w (%s)", err, strings.TrimSpace(refreshErr.String()))
	}

	var parsed struct {
		TotalCards int            `json:"total_cards"`
		Counts     map[string]int `json:"counts"`
		Demote     []struct {
			ID      string   `json:"id"`
			Reasons []string `json:"reasons"`
		} `json:"demote_stale"`
		Missing []struct {
			ID string `json:"id"`
		} `json:"missing_anchor"`
		NeedsReview []struct {
			ID string `json:"id"`
		} `json:"needs_review"`
	}
	if err := json.Unmarshal(refreshOut.Bytes(), &parsed); err != nil {
		return FastLoopResult{}, fmt.Errorf("parse swe_vault refresh json: %w", err)
	}

	blamedIDs := make([]string, 0)
	for _, item := range parsed.Demote {
		for _, r := range item.Reasons {
			if strings.HasPrefix(r, "human_blamed:") {
				blamedIDs = append(blamedIDs, item.ID)
				break
			}
		}
	}
	missingIDs := make([]string, 0, len(parsed.Missing))
	for _, m := range parsed.Missing {
		missingIDs = append(missingIDs, m.ID)
	}

	liveCatalogAbs := filepath.Join(absRuns, "catalog_live.json")
	telemAbs := filepath.Join(absRuns, "asset-telemetry.jsonl")
	var catOut, catErr bytes.Buffer
	catCmd := exec.CommandContext(
		runCtx,
		"python3",
		vaultScript,
		"--root", absRepo,
		"catalog",
		"--telemetry", telemAbs,
		"--out", liveCatalogAbs,
		"--json",
	)
	catCmd.Dir = absRepo
	catCmd.Stdout = &catOut
	catCmd.Stderr = &catErr
	if err := catCmd.Run(); err != nil {
		return FastLoopResult{}, fmt.Errorf("swe_vault catalog failed: %w (%s)", err, strings.TrimSpace(catErr.String()))
	}

	res := FastLoopResult{
		RecordedAt:       time.Now().UTC().Format(time.RFC3339),
		RunsDir:          absRuns,
		TotalCards:       parsed.TotalCards,
		Counts:           parsed.Counts,
		BlamedCardIDs:    blamedIDs,
		MissingAnchorIDs: missingIDs,
		NeedsReviewCount: len(parsed.NeedsReview),
		CatalogOutRel:    "catalog_live.json",
	}
	_ = writeJSONFile(filepath.Join(absRuns, "fast_loop_latest.json"), res)
	return res, nil
}

// RunEvolutionCycle runs real trajectory reflection, recipe evolution, and vault fast-loop refresh end-to-end.
func RunEvolutionCycle(ctx context.Context, cfg EvolutionCycleConfig) (*EvolutionCycleResult, error) {
	if strings.TrimSpace(cfg.RepoRoot) == "" {
		return nil, errors.New("RepoRoot is required")
	}
	absRepo, err := filepath.Abs(strings.TrimSpace(cfg.RepoRoot))
	if err != nil {
		return nil, fmt.Errorf("resolve RepoRoot: %w", err)
	}
	runsDir := strings.TrimSpace(cfg.RunsDir)
	if runsDir == "" {
		runsDir = filepath.Join(absRepo, "runs")
	}
	absRuns, err := filepath.Abs(runsDir)
	if err != nil {
		return nil, fmt.Errorf("resolve RunsDir: %w", err)
	}
	kbDir := strings.TrimSpace(cfg.KBDir)
	if kbDir == "" {
		kbDir = filepath.Join(absRepo, "kb", "oks")
	}
	absKB, err := filepath.Abs(kbDir)
	if err != nil {
		return nil, fmt.Errorf("resolve KBDir: %w", err)
	}
	py := strings.TrimSpace(cfg.PythonBin)
	if py == "" {
		py = "python3"
	}
	baseRecipe := strings.TrimSpace(cfg.BaseRecipePath)
	if baseRecipe == "" {
		baseRecipe = filepath.Join(absRepo, "recipes", "swe", "R-SWE-02-DEFECT-REPAIR-v1.1-gepa.json")
	}
	if cfg.Generations <= 0 {
		cfg.Generations = 2
	}
	if cfg.OffspringPerGen <= 0 {
		cfg.OffspringPerGen = 2
	}

	dispatchRoot := filepath.Join(absRuns, "dispatch")
	if _, err := os.Stat(dispatchRoot); err != nil {
		return nil, fmt.Errorf("dispatch runs directory missing: %w", err)
	}

	now := time.Now().UTC()
	cycleID := fmt.Sprintf("evo-%s", now.Format("20060102-150405"))
	cycleDir := filepath.Join(absRuns, "evolution_cycles", cycleID)
	if err := os.MkdirAll(cycleDir, 0o755); err != nil {
		return nil, fmt.Errorf("mkdir cycleDir: %w", err)
	}

	runCtx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()

	reflectScript := filepath.Join(absRepo, "workers", "python", "reflect_gepa_sim.py")
	evolveScript := filepath.Join(absRepo, "workers", "python", "evolve_recipe.py")
	reflectOutPath := filepath.Join(cycleDir, "reflection.json")
	evolveOutPath := filepath.Join(cycleDir, "evolve_summary.json")
	evolveOutDir := filepath.Join(cycleDir, "recipe_evolution")

	draftsDir := filepath.Join(absKB, "drafts")
	wikiDir := filepath.Join(absKB, "wiki")
	_ = os.MkdirAll(draftsDir, 0o755)
	_ = os.MkdirAll(wikiDir, 0o755)

	// 1. Reflect & distill OKS candidates from real dispatch traces.
	var refErr bytes.Buffer
	refArgs := []string{
		reflectScript,
		"--runs-dir", dispatchRoot,
		"--drafts-dir", draftsDir,
		"--wiki-dir", wikiDir,
		"--output", reflectOutPath,
	}
	refCmd := exec.CommandContext(runCtx, py, refArgs...)
	refCmd.Dir = absRepo
	refCmd.Stderr = &refErr
	if err := refCmd.Run(); err != nil {
		return nil, fmt.Errorf("reflect_gepa_sim.py failed: %w (%s)", err, strings.TrimSpace(refErr.String()))
	}

	// 2. Evolve recipe candidates across formal dispatch trials.
	var evoErr bytes.Buffer
	evoArgs := []string{
		evolveScript,
		"--base-recipe", baseRecipe,
		"--runs-dir", dispatchRoot,
		"--out-dir", evolveOutDir,
		"--wiki-dir", wikiDir,
		"--generations", fmt.Sprintf("%d", cfg.Generations),
		"--offspring-per-gen", fmt.Sprintf("%d", cfg.OffspringPerGen),
		"--seed", fmt.Sprintf("%d", now.Unix()%10000+1),
		"--output", evolveOutPath,
	}
	banditPath := filepath.Join(absRuns, "bandit_state.json")
	if _, err := os.Stat(banditPath); err == nil {
		evoArgs = append(evoArgs, "--bandit-state", banditPath)
	}
	evoCmd := exec.CommandContext(runCtx, py, evoArgs...)
	evoCmd.Dir = absRepo
	evoCmd.Stderr = &evoErr
	if err := evoCmd.Run(); err != nil {
		return nil, fmt.Errorf("evolve_recipe.py failed: %w (%s)", err, strings.TrimSpace(evoErr.String()))
	}

	// Carry forward persisted bandit state if written inside recipe_evolution.
	newBandit := filepath.Join(evolveOutDir, "bandit_state.json")
	if rawBandit, err := os.ReadFile(newBandit); err == nil {
		_ = os.WriteFile(banditPath, rawBandit, 0o644)
	}

	// 3. Run fast-loop vault refresh & live catalog rebuild.
	fastLoop, err := RunFastLoopRefresh(runCtx, absRepo, absRuns)
	if err != nil {
		return nil, err
	}
	vaultRefreshPath := filepath.Join(cycleDir, "vault_refresh.json")
	_ = writeJSONFile(vaultRefreshPath, fastLoop)

	// Parse reflection & evolve summaries for eval_stats + dashboard rendering.
	refRaw, _ := os.ReadFile(reflectOutPath)
	var refSummary struct {
		AnalyzedRuns int `json:"analyzed_runs"`
		RunsAnalyzed int `json:"runs_analyzed"`
		RunSummaries []struct {
			RunID   string  `json:"run_id"`
			TaskID  string  `json:"task_id"`
			Status  string  `json:"status"`
			CostUSD float64 `json:"cost_usd"`
		} `json:"run_summaries"`
		DraftsWritten []struct {
			CandidateID string `json:"candidate_id"`
		} `json:"drafts_written"`
		OKSDraftCandidates []struct {
			CandidateID string `json:"candidate_id"`
		} `json:"oks_draft_candidates"`
		WikiReconciliation []struct {
			CandidateID string `json:"candidate_id"`
			Op          string `json:"op"`
		} `json:"expel_wiki_reconciliation"`
	}
	_ = json.Unmarshal(refRaw, &refSummary)
	analyzedCount := refSummary.AnalyzedRuns
	if analyzedCount == 0 {
		analyzedCount = refSummary.RunsAnalyzed
	}
	draftIDs := make([]string, 0)
	for _, d := range refSummary.DraftsWritten {
		if d.CandidateID != "" {
			draftIDs = append(draftIDs, d.CandidateID)
		}
	}
	if len(draftIDs) == 0 {
		for _, d := range refSummary.OKSDraftCandidates {
			if d.CandidateID != "" {
				draftIDs = append(draftIDs, d.CandidateID)
			}
		}
	}

	evoRaw, _ := os.ReadFile(evolveOutPath)
	var evoSummary struct {
		Archive []struct {
			Operator string `json:"operator"`
			Recipe   struct {
				RecipeID        string `json:"recipe_id"`
				RevisionHistory []struct {
					Operator  string `json:"operator"`
					Rationale string `json:"rationale"`
				} `json:"revision_history"`
			} `json:"recipe"`
			Fitness struct {
				RawFitness float64 `json:"raw_fitness"`
			} `json:"fitness"`
		} `json:"archive"`
		ChampionRecipeID string `json:"champion_recipe_id"`
		ChampionFitness  struct {
			RawFitness float64 `json:"raw_fitness"`
		} `json:"champion_fitness"`
		ParetoFrontierIDs   []string `json:"pareto_frontier_ids"`
		CandidatesGenerated int      `json:"candidates_generated"`
		FormalTrialFilter   struct {
			TotalRuns         int `json:"total_runs"`
			FormalRuns        int `json:"formal_runs"`
			ExcludedFallback  int `json:"excluded_fallback_count"`
			ExcludedInfra     int `json:"excluded_infra_noise_count"`
		} `json:"formal_trial_filter"`
		EvolutionLedger struct {
			TotalProposed      int `json:"total_proposed"`
			DuplicatesRejected int `json:"duplicates_rejected"`
			AcceptedNovel      int `json:"accepted_novel_candidates"`
		} `json:"evolution_ledger"`
	}
	_ = json.Unmarshal(evoRaw, &evoSummary)

	// 4. Run eval_stats.py on paired dispatch outcomes for McNemar p-value & Bootstrap 95% CI.
	evalStatsScript := filepath.Join(absRepo, "workers", "python", "eval_stats.py")
	evalStatsInPath := filepath.Join(cycleDir, "eval_stats_input.json")
	evalStatsOutPath := filepath.Join(cycleDir, "eval_stats.json")
	var evalStatsReport *EvalStatsReport
	var relEvalStats string
	if _, statErr := os.Stat(evalStatsScript); statErr == nil {
		pairs := buildEvalPairsFromSummaries(refSummary.RunSummaries)
		evalInput := map[string]any{
			"pairs":             pairs,
			"bootstrap_samples": 1000,
			"alpha":             0.05,
			"seed":              42,
		}
		if err := writeJSONFile(evalStatsInPath, evalInput); err == nil {
			var esErr bytes.Buffer
			esCmd := exec.CommandContext(runCtx, py, evalStatsScript, "--input", evalStatsInPath, "--output", evalStatsOutPath)
			esCmd.Dir = absRepo
			esCmd.Stderr = &esErr
			if runErr := esCmd.Run(); runErr != nil {
				return nil, fmt.Errorf("eval_stats.py failed: %w (%s)", runErr, strings.TrimSpace(esErr.String()))
			}
			if rawES, rErr := os.ReadFile(evalStatsOutPath); rErr == nil {
				var parsedES EvalStatsReport
				if json.Unmarshal(rawES, &parsedES) == nil {
					evalStatsReport = &parsedES
					relEvalStats = filepath.ToSlash(filepath.Join("evolution_cycles", cycleID, "eval_stats.json"))
				}
			}
		}
	}

	candFiles, _ := filepath.Glob(filepath.Join(evolveOutDir, "candidates", "*.json"))
	candRel := make([]string, 0, len(candFiles))
	for _, cf := range candFiles {
		if rel, err := filepath.Rel(absRuns, cf); err == nil {
			candRel = append(candRel, filepath.ToSlash(rel))
		}
	}
	if evoSummary.CandidatesGenerated == 0 {
		evoSummary.CandidatesGenerated = len(candRel)
	}
	baseFit := 0.0
	for _, a := range evoSummary.Archive {
		if a.Operator == "seed" || baseFit == 0 {
			baseFit = a.Fitness.RawFitness
			if a.Operator == "seed" {
				break
			}
		}
	}
	bestID := evoSummary.ChampionRecipeID
	bestFit := evoSummary.ChampionFitness.RawFitness
	champRationale := ""
	for _, a := range evoSummary.Archive {
		if a.Recipe.RecipeID == bestID && len(a.Recipe.RevisionHistory) > 0 {
			champRationale = a.Recipe.RevisionHistory[len(a.Recipe.RevisionHistory)-1].Rationale
			break
		}
	}
	agreedCount := 0
	for _, w := range refSummary.WikiReconciliation {
		if strings.EqualFold(w.Op, "AGREE") {
			agreedCount++
		}
	}
	dominatedCount := maxInt(0, len(evoSummary.Archive)-len(evoSummary.ParetoFrontierIDs))

	relCycle := filepath.ToSlash(filepath.Join("evolution_cycles", cycleID, "cycle.json"))
	relReflect := filepath.ToSlash(filepath.Join("evolution_cycles", cycleID, "reflection.json"))
	relEvolve := filepath.ToSlash(filepath.Join("evolution_cycles", cycleID, "evolve_summary.json"))
	relRefresh := filepath.ToSlash(filepath.Join("evolution_cycles", cycleID, "vault_refresh.json"))

	res := &EvolutionCycleResult{
		SchemaVersion:     "auto-research.evolution-cycle/v0.1",
		CycleID:           cycleID,
		RecordedAt:        now.Format(time.RFC3339),
		RunsAnalyzed:      analyzedCount,
		DraftsEmitted:     len(draftIDs),
		EvolvedCandidates: evoSummary.CandidatesGenerated,
		BaseFitness:       baseFit,
		BestFitness:       bestFit,
		BestCandidateID:   bestID,
		AcceptedNovel:     evoSummary.EvolutionLedger.AcceptedNovel,
		FastLoop:          fastLoop,
		EvalStats:         evalStatsReport,
		CycleRelPath:      relCycle,
		ReflectionRelPath: relReflect,
		EvolveSummaryRel:  relEvolve,
		EvalStatsRelPath:  relEvalStats,
		VaultRefreshRel:   relRefresh,
		CandidateRelPaths: candRel,
		DraftIDs:          draftIDs,
	}
	res.HumanSummary = buildEvolutionHumanSummary(
		res,
		agreedCount,
		evoSummary.EvolutionLedger.DuplicatesRejected,
		dominatedCount,
		evoSummary.FormalTrialFilter.ExcludedFallback,
		evoSummary.FormalTrialFilter.ExcludedInfra,
		champRationale,
	)

	if err := writeJSONFile(filepath.Join(cycleDir, "cycle.json"), res); err != nil {
		return nil, err
	}
	if err := appendJSONLineFile(filepath.Join(absRuns, "evolution_cycles.jsonl"), res); err != nil {
		return nil, err
	}
	return res, nil
}

// ReadEvolutionCycles loads recorded slow-loop evolution cycles from runs/evolution_cycles.jsonl.
func ReadEvolutionCycles(runsDir string) ([]EvolutionCycleResult, error) {
	path := filepath.Join(runsDir, "evolution_cycles.jsonl")
	f, err := os.Open(path)
	if err != nil {
		if os.IsNotExist(err) {
			return []EvolutionCycleResult{}, nil
		}
		return nil, fmt.Errorf("open evolution_cycles.jsonl: %w", err)
	}
	defer func() { _ = f.Close() }()

	out := make([]EvolutionCycleResult, 0)
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var item EvolutionCycleResult
		if err := json.Unmarshal([]byte(line), &item); err != nil {
			continue
		}
		if item.HumanSummary == nil {
			item.HumanSummary = buildEvolutionHumanSummary(&item, 0, 0, 0, 0, 0, "")
		}
		out = append(out, item)
	}
	if err := scanner.Err(); err != nil {
		return nil, fmt.Errorf("scan evolution_cycles.jsonl: %w", err)
	}
	return out, nil
}

// CaptureFixupDiff captures Agent vs Human commit/patch diff or human review feedback into a Mode-B OKS draft,
// appends to runs/evolution.jsonl and runs/asset-telemetry.jsonl, and immediately runs RunFastLoopRefresh.
func CaptureFixupDiff(ctx context.Context, cfg FixupDiffConfig) (*FixupDiffResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	runID := strings.TrimSpace(cfg.RunID)
	if runID == "" || strings.ContainsAny(runID, `/\`) || strings.Contains(runID, "..") {
		return nil, fmt.Errorf("invalid run_id %q", cfg.RunID)
	}
	repoRoot := strings.TrimSpace(cfg.RepoRoot)
	if repoRoot == "" {
		repoRoot = "."
	}
	absRepo, err := filepath.Abs(repoRoot)
	if err != nil {
		return nil, fmt.Errorf("resolve repoRoot: %w", err)
	}
	runsDir := strings.TrimSpace(cfg.RunsDir)
	if runsDir == "" {
		runsDir = filepath.Join(absRepo, "runs")
	}
	absRuns, err := filepath.Abs(runsDir)
	if err != nil {
		return nil, fmt.Errorf("resolve runsDir: %w", err)
	}
	kbDir := strings.TrimSpace(cfg.KBDir)
	if kbDir == "" {
		kbDir = filepath.Join(absRepo, "kb", "oks")
	}
	absKB, err := filepath.Abs(kbDir)
	if err != nil {
		return nil, fmt.Errorf("resolve kbDir: %w", err)
	}

	taskID := strings.TrimSpace(cfg.TaskID)
	title := strings.TrimSpace(cfg.Title)
	injectedIDs := append([]string(nil), cfg.InjectedAssetIDs...)
	if rawPlan, readErr := os.ReadFile(filepath.Join(absRuns, "dispatch", runID, "plan.json")); readErr == nil {
		var dp DispatchPlan
		if json.Unmarshal(bytes.TrimPrefix(rawPlan, []byte{0xef, 0xbb, 0xbf}), &dp) == nil {
			if taskID == "" {
				taskID = dp.TaskID
			}
			if title == "" {
				title = dp.Title
			}
			if len(injectedIDs) == 0 && len(dp.InjectedAssetIDs) > 0 {
				injectedIDs = append(injectedIDs, dp.InjectedAssetIDs...)
			}
		}
	}

	baseRef := strings.TrimSpace(cfg.BaseRef)
	headRef := strings.TrimSpace(cfg.HeadRef)
	reviewNotes := strings.TrimSpace(cfg.ReviewNotes)

	var (
		statText      string
		patchText     string
		modifiedFiles []string
		changedLines  int
		diffSource    string
	)

	if baseRef != "" && headRef != "" {
		if strings.HasPrefix(baseRef, "-") || strings.HasPrefix(headRef, "-") {
			return nil, errors.New("unsafe git ref")
		}
		diffRange := baseRef + ".." + headRef
		diffSource = diffRange
		statOut, statErr := runGitCommand(ctx, absRepo, "diff", "--stat", diffRange)
		if statErr != nil {
			return nil, fmt.Errorf("git diff --stat %s: %w", diffRange, statErr)
		}
		patchOut, patchErr := runGitCommand(ctx, absRepo, "diff", "--unified=2", diffRange)
		if patchErr != nil {
			return nil, fmt.Errorf("git diff --unified=2 %s: %w", diffRange, patchErr)
		}
		statText = strings.TrimSpace(statOut)
		patchText = strings.TrimSpace(patchOut)
		modifiedFiles, changedLines = parseUnifiedDiffStats(patchText)
	} else {
		agentPatchPath := strings.TrimSpace(cfg.AgentPatchPath)
		if agentPatchPath == "" {
			candPatch := filepath.Join(absRuns, "dispatch", runID, "changes.patch")
			if info, statErr := os.Stat(candPatch); statErr == nil && info.Mode().IsRegular() {
				agentPatchPath = candPatch
			}
		}
		var agentPatch, humanPatch string
		if agentPatchPath != "" {
			if raw, rErr := os.ReadFile(agentPatchPath); rErr == nil {
				agentPatch = string(raw)
			}
		}
		if humanPath := strings.TrimSpace(cfg.HumanPatchPath); humanPath != "" {
			raw, rErr := os.ReadFile(humanPath)
			if rErr != nil {
				return nil, fmt.Errorf("read human patch %q: %w", humanPath, rErr)
			}
			humanPatch = string(raw)
		} else if headRef != "" {
			if strings.HasPrefix(headRef, "-") {
				return nil, errors.New("unsafe git head ref")
			}
			out, gErr := runGitCommand(ctx, absRepo, "show", "--format=", "--unified=2", headRef)
			if gErr != nil {
				return nil, fmt.Errorf("git show %s: %w", headRef, gErr)
			}
			humanPatch = out
		}

		if strings.TrimSpace(humanPatch) != "" {
			diffSource = "patch_comparison"
			patchText = strings.TrimSpace(humanPatch)
			modifiedFiles, changedLines = comparePatchLines(agentPatch, humanPatch)
			if len(modifiedFiles) > 0 {
				statText = fmt.Sprintf("%d file(s) changed: %s", len(modifiedFiles), strings.Join(modifiedFiles, ", "))
			}
		} else if reviewNotes != "" {
			diffSource = "human_review_notes"
			changedLines = len(splitNonEmptyLines(reviewNotes))
			if strings.TrimSpace(agentPatch) != "" {
				modifiedFiles, _ = parseUnifiedDiffStats(agentPatch)
			}
			statText = "human review rejection/fixup note"
		} else {
			return nil, errors.New("either base/head refs, patch files, or review notes are required for fixup capture")
		}
	}

	safeRunID := strings.Trim(fixupSafeIDRe.ReplaceAllString(runID, "-"), "-")
	if safeRunID == "" {
		safeRunID = "unnamed"
	}
	candidateID := "fixup-" + safeRunID
	draftsDir := filepath.Join(absKB, "drafts")
	if err := os.MkdirAll(draftsDir, 0o755); err != nil {
		return nil, fmt.Errorf("mkdir drafts dir: %w", err)
	}
	draftAbs := filepath.Join(draftsDir, candidateID+".json")
	draftRel, relErr := filepath.Rel(absRepo, draftAbs)
	if relErr != nil || strings.HasPrefix(draftRel, "..") {
		draftRel = filepath.ToSlash(filepath.Join("drafts", candidateID+".json"))
	} else {
		draftRel = filepath.ToSlash(draftRel)
	}

	scrubbedNotes := scrubHostPaths(reviewNotes)
	excerpt := scrubHostPaths(patchText)
	if len(excerpt) > 1800 {
		excerpt = strings.TrimSpace(excerpt[:1800]) + "\n... [truncated]"
	}

	var antiParts []string
	antiParts = append(antiParts, fmt.Sprintf("Human manual fixup/feedback captured after run `%s` (%s).", runID, diffSource))
	if scrubbedNotes != "" {
		antiParts = append(antiParts, "Human review notes: "+scrubbedNotes)
	}
	if statText != "" {
		antiParts = append(antiParts, "Stat:\n"+statText)
	}
	if excerpt != "" {
		antiParts = append(antiParts, "Unified diff excerpt:\n"+excerpt)
	}

	if modifiedFiles == nil {
		modifiedFiles = []string{}
	}
	scope := map[string]any{
		"domains":        []string{"software-engineering"},
		"source":         "human_fixup_diff",
		"modified_files": modifiedFiles,
		"code_anchors":   modifiedFiles,
		"model_tier":     "all",
	}
	if baseRef != "" {
		scope["base_ref"] = baseRef
	}
	if headRef != "" {
		scope["head_ref"] = headRef
	}

	draftPayload := map[string]any{
		"schema_version":        "auto-research.oks-candidate/v0.4",
		"candidate_id":          candidateID,
		"draft_path":            fmt.Sprintf("drafts/%s.json", candidateID),
		"failure_pattern":       fmt.Sprintf("Human Fixup Diff captured for run `%s` (%s; %d changed line(s))", runID, diffSource, changedLines),
		"evidence_run_ids":      []string{runID},
		"proposed_anti_pattern": strings.Join(antiParts, "\n\n"),
		"overfit_check_passed":  false,
		"applicability_scope":   scope,
		"reviewer_signoff":      nil,
		"tags":                  []string{"human-fixup", "mode-b-draft", "oks-candidate"},
	}
	if err := writeJSONFile(draftAbs, draftPayload); err != nil {
		return nil, fmt.Errorf("write mode-b draft: %w", err)
	}

	nowISO := time.Now().UTC().Format(time.RFC3339)
	diffSummary := fmt.Sprintf("%s: %d changed line(s) across %d file(s)", diffSource, changedLines, len(modifiedFiles))
	if statText != "" {
		lines := strings.Split(statText, "\n")
		diffSummary = strings.TrimSpace(lines[len(lines)-1])
	}
	if scrubbedNotes != "" && patchText == "" {
		diffSummary = scrubbedNotes
	}

	if taskID == "" {
		taskID = candidateID
	}
	if title == "" {
		title = fmt.Sprintf("Human Fixup Diff (%s)", diffSource)
	}
	cat := "none"
	if changedLines > 0 || scrubbedNotes != "" {
		cat = "intent_gap"
	}

	evolutionPath := filepath.Join(absRuns, "evolution.jsonl")
	evoEntry := EvolutionEntry{
		SchemaVersion:            EvolutionSchemaVersion,
		RunID:                    runID,
		TaskID:                   taskID,
		Title:                    title,
		TriggerSource:            "human_fixup_diff",
		Tier:                     TierL2Standard,
		Status:                   "human_fixup",
		Attempts:                 1,
		ValidForFormalComparison: true,
		InjectedAssetIDs:         injectedIDs,
		HumanFixupLines:          changedLines,
		FixupSummary:             diffSummary,
		DraftRelPath:             draftRel,
		RecordedAt:               nowISO,
	}
	_ = cat
	if err := AppendEvolutionEntry(evolutionPath, evoEntry); err != nil {
		return nil, fmt.Errorf("append evolution.jsonl: %w", err)
	}

	var telemetryPath string
	if !cfg.SkipTelemetry {
		telemetryPath = filepath.Join(absRuns, "asset-telemetry.jsonl")
		blamedOut := append([]string(nil), cfg.BlamedAssetIDs...)
		if blamedOut == nil {
			blamedOut = []string{}
		}
		telemPayload := map[string]any{
			"event":              "human_fixup_diff",
			"run_id":             runID,
			"candidate_id":       candidateID,
			"blamed_asset_ids":   blamedOut,
			"injected_asset_ids": injectedIDs,
			"changed_lines":      changedLines,
			"modified_files":     modifiedFiles,
			"notes":              scrubbedNotes,
			"recorded_at":        nowISO,
		}
		if err := appendJSONLineFile(telemetryPath, telemPayload); err != nil {
			return nil, fmt.Errorf("append asset-telemetry.jsonl: %w", err)
		}
	}

	var fastLoopPtr *FastLoopResult
	if !cfg.SkipFastLoop {
		vaultScript := filepath.Join(absRepo, "scripts", "swe_vault.py")
		vaultDir := filepath.Join(absRepo, "vault")
		if _, err1 := os.Stat(vaultScript); err1 == nil {
			if _, err2 := os.Stat(vaultDir); err2 == nil {
				fl, flErr := RunFastLoopRefresh(ctx, absRepo, absRuns)
				if flErr != nil {
					return nil, fmt.Errorf("run fast loop refresh after fixup: %w", flErr)
				}
				fastLoopPtr = &fl
			}
		}
	}

	return &FixupDiffResult{
		OK:            true,
		CandidateID:   candidateID,
		RunID:         runID,
		DraftPath:     draftAbs,
		DraftRelPath:  draftRel,
		EvolutionPath: evolutionPath,
		TelemetryPath: telemetryPath,
		ChangedLines:  changedLines,
		ModifiedFiles: modifiedFiles,
		DiffSummary:   diffSummary,
		FastLoop:      fastLoopPtr,
		RecordedAt:    nowISO,
	}, nil
}

func runGitCommand(ctx context.Context, repoRoot string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Dir = repoRoot
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return "", fmt.Errorf("%w (%s)", err, strings.TrimSpace(stderr.String()))
	}
	return stdout.String(), nil
}

func parseUnifiedDiffStats(patchText string) ([]string, int) {
	seen := make(map[string]bool)
	var files []string
	changedLines := 0
	for _, ln := range strings.Split(strings.ReplaceAll(patchText, "\r\n", "\n"), "\n") {
		if strings.HasPrefix(ln, "+++ b/") {
			f := strings.TrimSpace(strings.TrimPrefix(ln, "+++ b/"))
			if f != "" && !seen[f] {
				seen[f] = true
				files = append(files, f)
			}
		} else if (strings.HasPrefix(ln, "+") && !strings.HasPrefix(ln, "+++")) ||
			(strings.HasPrefix(ln, "-") && !strings.HasPrefix(ln, "---")) {
			changedLines++
		}
	}
	sort.Strings(files)
	return files, changedLines
}

func comparePatchLines(agentPatch, humanPatch string) ([]string, int) {
	agentLines := splitNonEmptyLines(agentPatch)
	humanLines := splitNonEmptyLines(humanPatch)
	agentSet := make(map[string]int, len(agentLines))
	for _, ln := range agentLines {
		agentSet[ln]++
	}
	changed := 0
	for _, ln := range humanLines {
		if agentSet[ln] > 0 {
			agentSet[ln]--
		} else {
			changed++
		}
	}
	for _, rem := range agentSet {
		changed += rem
	}
	files, _ := parseUnifiedDiffStats(humanPatch)
	return files, changed
}

func scrubHostPaths(raw string) string {
	return strings.TrimSpace(fixupHostPathRe.ReplaceAllString(raw, "<workspace_path>"))
}

func buildEvalPairsFromSummaries(summaries []struct {
	RunID   string  `json:"run_id"`
	TaskID  string  `json:"task_id"`
	Status  string  `json:"status"`
	CostUSD float64 `json:"cost_usd"`
}) []map[string]any {
	type taskRun struct {
		passed  bool
		costUSD float64
	}
	byTask := make(map[string][]taskRun)
	var taskOrder []string
	for _, s := range summaries {
		tid := strings.TrimSpace(s.TaskID)
		if tid == "" {
			tid = s.RunID
		}
		if _, exists := byTask[tid]; !exists {
			taskOrder = append(taskOrder, tid)
		}
		byTask[tid] = append(byTask[tid], taskRun{
			passed:  strings.EqualFold(strings.TrimSpace(s.Status), "passed"),
			costUSD: s.CostUSD,
		})
	}
	sort.Strings(taskOrder)
	pairs := make([]map[string]any, 0, len(taskOrder))
	for _, tid := range taskOrder {
		runs := byTask[tid]
		base := runs[0]
		cand := runs[len(runs)-1]
		pairs = append(pairs, map[string]any{
			"task_id":            tid,
			"baseline_passed":    base.passed,
			"candidate_passed":   cand.passed,
			"baseline_cost_usd":  base.costUSD,
			"candidate_cost_usd": cand.costUSD,
		})
	}
	return pairs
}

func buildEvolutionHumanSummary(
	res *EvolutionCycleResult,
	agreedWikiCount int,
	duplicatesRejected int,
	dominatedCount int,
	excludedFallback int,
	excludedInfra int,
	champRationale string,
) *EvolutionHumanSummary {
	var learnedItems []string
	if res.DraftsEmitted > 0 {
		learnedItems = append(learnedItems, fmt.Sprintf("新增 %d 份 Mode-B OKS 经验草稿：%s", res.DraftsEmitted, strings.Join(res.DraftIDs, "、")))
	}
	if agreedWikiCount > 0 {
		learnedItems = append(learnedItems, fmt.Sprintf("与既有知识库达成 %d 条规则印证（AGREE），未重复造卡", agreedWikiCount))
	}
	if res.BestCandidateID != "" {
		msg := fmt.Sprintf("产出最优配方候选 `%s`（适应度 %.3f）", res.BestCandidateID, res.BestFitness)
		if strings.TrimSpace(champRationale) != "" {
			msg += "：" + strings.TrimSpace(champRationale)
		}
		learnedItems = append(learnedItems, msg)
	}
	if len(learnedItems) == 0 {
		learnedItems = append(learnedItems, fmt.Sprintf("本轮共分析 %d 条轨迹，未发现新的重复失败模式，既有经验库保持稳定。", res.RunsAnalyzed))
	}

	var eliminatedItems []string
	if duplicatesRejected > 0 {
		eliminatedItems = append(eliminatedItems, fmt.Sprintf("结构指纹去重拦截 %d 个零增益/重复配方候选", duplicatesRejected))
	}
	if dominatedCount > 0 {
		eliminatedItems = append(eliminatedItems, fmt.Sprintf("4D Pareto 支配淘汰 %d 个非最优候选方案", dominatedCount))
	}
	if len(res.FastLoop.BlamedCardIDs) > 0 {
		eliminatedItems = append(eliminatedItems, fmt.Sprintf("因人工打回降权 %d 张卡片：%s", len(res.FastLoop.BlamedCardIDs), strings.Join(res.FastLoop.BlamedCardIDs, "、")))
	}
	if len(res.FastLoop.MissingAnchorIDs) > 0 {
		eliminatedItems = append(eliminatedItems, fmt.Sprintf("检测到 %d 张断锚失效卡片：%s", len(res.FastLoop.MissingAnchorIDs), strings.Join(res.FastLoop.MissingAnchorIDs, "、")))
	}
	if excludedFallback > 0 || excludedInfra > 0 {
		eliminatedItems = append(eliminatedItems, fmt.Sprintf("已剥离 %d 条回退运行与 %d 条基础设施噪声，避免污染正式评测", excludedFallback, excludedInfra))
	}
	if len(eliminatedItems) == 0 {
		eliminatedItems = append(eliminatedItems, "本轮无被淘汰配方或遭打回降权的失效卡片。")
	}

	delta := res.BestFitness - res.BaseFitness
	var metricHighlights []string
	metricHighlights = append(metricHighlights, fmt.Sprintf("配方适应度：基线 %.3f → 最优 %.3f（变化 %+.3f，新颖有效候选 %d 个）", res.BaseFitness, res.BestFitness, delta, res.AcceptedNovel))
	if res.EvalStats != nil {
		pVal := 1.0
		if v, ok := res.EvalStats.McNemar["exact_p_value_two_sided"].(float64); ok {
			pVal = v
		}
		sampleNote := "样本充分"
		if res.EvalStats.InconclusiveSampleSize {
			sampleNote = fmt.Sprintf("当前仅 %d 个独立任务（<15，统计结论暂标注为 inconclusive）", res.EvalStats.NUniqueTasks)
		}
		metricHighlights = append(metricHighlights, fmt.Sprintf("配对统计（eval_stats.py）：McNemar p=%.4f，通过率差值 95%% CI [%.3f, %.3f]（%s）",
			pVal, res.EvalStats.PassRateDeltaCI.CILow, res.EvalStats.PassRateDeltaCI.CIHigh, sampleNote))
	}
	if res.FastLoop.TotalCards > 0 {
		keepCount := res.FastLoop.Counts["keep"]
		metricHighlights = append(metricHighlights, fmt.Sprintf("在线知识库健康度：%d/%d 张卡片保持有效（待复核 %d 张）", keepCount, res.FastLoop.TotalCards, res.FastLoop.NeedsReviewCount))
	}

	learnedStr := strings.Join(learnedItems, "；")
	elimStr := strings.Join(eliminatedItems, "；")
	metricsStr := strings.Join(metricHighlights, "；")
	headline := fmt.Sprintf("进化周期 %s：分析 %d 条运行，适应度 %+.3f，新增 %d 份草稿", res.CycleID, res.RunsAnalyzed, delta, res.DraftsEmitted)
	fullText := fmt.Sprintf("本轮学会了什么：%s\n淘汰了什么：%s\n提升指标：%s", learnedStr, elimStr, metricsStr)

	return &EvolutionHumanSummary{
		Headline:          headline,
		LearnedSummary:    learnedStr,
		EliminatedSummary: elimStr,
		MetricsSummary:    metricsStr,
		LearnedItems:      learnedItems,
		EliminatedItems:   eliminatedItems,
		MetricHighlights:  metricHighlights,
		FullText:          fullText,
	}
}

func appendJSONLineFile(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return err
	}
	defer func() { _ = f.Close() }()
	_, err = f.Write(append(b, '\n'))
	return err
}
