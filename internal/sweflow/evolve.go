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
	"strings"
	"time"
)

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

// EvolutionCycleResult records real outputs from reflect_gepa_sim.py, evolve_recipe.py, and swe_vault.py.
type EvolutionCycleResult struct {
	SchemaVersion      string          `json:"schema_version"`
	CycleID            string          `json:"cycle_id"`
	RecordedAt         string          `json:"recorded_at"`
	RunsAnalyzed       int             `json:"runs_analyzed"`
	DraftsEmitted      int             `json:"drafts_emitted"`
	EvolvedCandidates  int             `json:"evolved_candidates"`
	BaseFitness        float64         `json:"base_fitness"`
	BestFitness        float64         `json:"best_fitness"`
	BestCandidateID    string          `json:"best_candidate_id,omitempty"`
	AcceptedNovel      int             `json:"accepted_novel_candidates"`
	FastLoop           FastLoopResult  `json:"fast_loop"`
	CycleRelPath       string          `json:"cycle_rel_path"`
	ReflectionRelPath  string          `json:"reflection_rel_path"`
	EvolveSummaryRel   string          `json:"evolve_summary_rel_path"`
	VaultRefreshRel    string          `json:"vault_refresh_rel_path"`
	CandidateRelPaths  []string        `json:"candidate_rel_paths,omitempty"`
	DraftIDs           []string        `json:"draft_ids,omitempty"`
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

	// Parse reflection & evolve summaries for dashboard rendering.
	refRaw, _ := os.ReadFile(reflectOutPath)
	var refSummary struct {
		AnalyzedRuns  int `json:"analyzed_runs"`
		RunsAnalyzed  int `json:"runs_analyzed"`
		DraftsWritten []struct {
			CandidateID string `json:"candidate_id"`
		} `json:"drafts_written"`
		OKSDraftCandidates []struct {
			CandidateID string `json:"candidate_id"`
		} `json:"oks_draft_candidates"`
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
				RecipeID string `json:"recipe_id"`
			} `json:"recipe"`
			Fitness struct {
				RawFitness float64 `json:"raw_fitness"`
			} `json:"fitness"`
		} `json:"archive"`
		ChampionRecipeID string `json:"champion_recipe_id"`
		ChampionFitness  struct {
			RawFitness float64 `json:"raw_fitness"`
		} `json:"champion_fitness"`
		CandidatesGenerated int `json:"candidates_generated"`
		EvolutionLedger     struct {
			AcceptedNovel int `json:"accepted_novel_candidates"`
		} `json:"evolution_ledger"`
	}
	_ = json.Unmarshal(evoRaw, &evoSummary)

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
		CycleRelPath:      relCycle,
		ReflectionRelPath: relReflect,
		EvolveSummaryRel:  relEvolve,
		VaultRefreshRel:   relRefresh,
		CandidateRelPaths: candRel,
		DraftIDs:          draftIDs,
	}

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
		out = append(out, item)
	}
	if err := scanner.Err(); err != nil {
		return nil, fmt.Errorf("scan evolution_cycles.jsonl: %w", err)
	}
	return out, nil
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
