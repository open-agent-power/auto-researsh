package gate

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
)

func syntheticBatch(nTasks, repeats, passCount int, regFailAt, infraAt int, costUSD float64) []judge.TaskTrial {
	var out []judge.TaskTrial
	idx := 0
	for t := 1; t <= nTasks; t++ {
		taskID := fmt.Sprintf("task-%02d", t)
		for r := 1; r <= repeats; r++ {
			idx++
			status := judge.StatusFailed
			targetOK := false
			regOK := true
			patchApplied := true
			if t <= passCount {
				status = judge.StatusPassed
				targetOK = true
			}
			if regFailAt > 0 && idx == regFailAt {
				status = judge.StatusFailed
				regOK = false
			}
			if infraAt > 0 && idx == infraAt {
				status = judge.StatusInfraError
				patchApplied = false
				regOK = false
			}
			out = append(out, judge.TaskTrial{
				SchemaVersion:         judge.SchemaVersionTaskTrial,
				TrialID:               fmt.Sprintf("trial-%03d", idx),
				RunID:                 fmt.Sprintf("run-%02d-r%d", t, r),
				TaskID:                taskID,
				DatasetSplit:          "dev",
				RecipeID:              "R-SWE-02-DEFECT-REPAIR",
				RecipeContentSHA256:   strings.Repeat("a", 64),
				Status:                status,
				IsolationMode:         judge.IsolationRootlessDocker,
				PatchApplied:          patchApplied,
				TargetTestsPassed:     targetOK,
				RegressionTestsPassed: regOK,
				CostUSD:               costUSD,
				WallClockS:            10.0,
				RepairRounds:          1,
			})
		}
	}
	return out
}

func TestLoadRealGovernanceAndKeepVerdictWithEvalStats(t *testing.T) {
	govPath := filepath.Join("..", "..", "eval_packs", "governance.yaml")
	gov, sha, err := LoadGovernance(govPath)
	if err != nil {
		t.Fatalf("LoadGovernance failed: %v", err)
	}
	if len(sha) != 64 || gov.MinIndependentTasksForKeep != 15 || gov.MinRepeatsPerTask != 3 {
		t.Fatalf("unexpected governance: sha=%s gov=%+v", sha, gov)
	}

	evalStats := filepath.Join("..", "..", "workers", "python", "eval_stats.py")
	base := syntheticBatch(15, 3, 6, 0, 0, 0.10)  // 6/15 = 0.40
	cand := syntheticBatch(15, 3, 12, 0, 0, 0.11) // 12/15 = 0.80 (+0.40, +10% cost <= 25%)

	v, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "batch-keep-01",
		DatasetSplit:           "dev",
		BaselineBatchID:        "base-01",
		CandidateBatchID:       "cand-01",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        cand,
		EvalStatsScript:        evalStats,
		PythonBin:              "python3",
	})
	if err != nil {
		t.Fatalf("Evaluate failed: %v", err)
	}
	if v.Verdict != VerdictKeep {
		t.Fatalf("expected keep, got %s (%s)", v.Verdict, v.VerdictReason)
	}
	if v.PValue == nil || *v.PValue >= 0.05 || len(v.BootstrapCI95) != 2 {
		t.Fatalf("expected significant p_value and bootstrap_ci_95 from eval_stats.py, got p=%v ci=%v", v.PValue, v.BootstrapCI95)
	}
	if len(v.PairedOutcomes.Wins) != 6 || len(v.PairedOutcomes.Regressions) != 0 {
		t.Fatalf("unexpected paired outcomes: %+v", v.PairedOutcomes)
	}
}

func TestVerdictRollbackVetosAndInconclusiveGuards(t *testing.T) {
	govPath := filepath.Join("..", "..", "eval_packs", "governance.yaml")
	gov, sha, err := LoadGovernance(govPath)
	if err != nil {
		t.Fatal(err)
	}

	// 1. Single regression failure must trigger zero-regression rollback veto.
	base := syntheticBatch(15, 3, 5, 0, 0, 0.10)
	candReg := syntheticBatch(15, 3, 12, 1, 0, 0.10)
	vReg, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-reg",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand-reg",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        candReg,
	})
	if err != nil {
		t.Fatal(err)
	}
	if vReg.Verdict != VerdictRollback || !strings.Contains(vReg.VerdictReason, "zero-regression") {
		t.Fatalf("expected zero-regression rollback veto, got %s (%s)", vReg.Verdict, vReg.VerdictReason)
	}

	// 2. Cost blowout (>25% regression) must trigger rollback.
	candCostly := syntheticBatch(15, 3, 10, 0, 0, 0.20) // +100% cost
	vCost, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-cost",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand-cost",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        candCostly,
	})
	if err != nil {
		t.Fatal(err)
	}
	if vCost.Verdict != VerdictRollback || !strings.Contains(vCost.VerdictReason, "cost_regression_ratio") {
		t.Fatalf("expected cost rollback, got %s (%s)", vCost.Verdict, vCost.VerdictReason)
	}

	// 3. Small sample (<15 tasks) must return inconclusive.
	vSmall, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-small",
		BaselineBatchID:        "base-s",
		CandidateBatchID:       "cand-s",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         syntheticBatch(3, 3, 1, 0, 0, 0.10),
		CandidateTrials:        syntheticBatch(3, 3, 3, 0, 0, 0.10),
	})
	if err != nil {
		t.Fatal(err)
	}
	if vSmall.Verdict != VerdictInconclusive {
		t.Fatalf("expected inconclusive for 3 tasks, got %s (%s)", vSmall.Verdict, vSmall.VerdictReason)
	}

	// 4. Infra error rate >5% invalidates batch (inconclusive).
	candInfra := syntheticBatch(15, 3, 12, 0, 1, 0.10) // 1/45 = 2.2% ok; add 3 infra errors -> 4/45 > 5%
	candInfra[4].Status = judge.StatusInfraError
	candInfra[8].Status = judge.StatusInfraError
	candInfra[12].Status = judge.StatusInfraError
	vInfra, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-infra",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand-infra",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        candInfra,
	})
	if err != nil {
		t.Fatal(err)
	}
	if vInfra.Verdict != VerdictInconclusive || !strings.Contains(vInfra.VerdictReason, "infra_error_rate") {
		t.Fatalf("expected infra invalidation inconclusive, got %s (%s)", vInfra.Verdict, vInfra.VerdictReason)
	}
}

func TestLoadTrialsFromDirNestedAndIgnoresSiblings(t *testing.T) {
	batchDir := t.TempDir()
	slotDir := filepath.Join(batchDir, "R-SWE-02-v1.0.0", "task_01__R-SWE-02-v1.0.0__r0")
	if err := os.MkdirAll(slotDir, 0o755); err != nil {
		t.Fatal(err)
	}

	// Write valid task_trial.json at depth 3.
	trial := judge.TaskTrial{
		SchemaVersion:         judge.SchemaVersionTaskTrial,
		TrialID:               "trial-task_01__R-SWE-02-v1.0.0__r0",
		RunID:                 "task_01__R-SWE-02-v1.0.0__r0",
		TaskID:                "task_01",
		DatasetSplit:          "dev",
		RecipeID:              "R-SWE-02",
		RecipeContentSHA256:   strings.Repeat("a", 64),
		Status:                judge.StatusPassed,
		IsolationMode:         judge.IsolationSubprocessWorktree,
		PatchApplied:          true,
		TargetTestsPassed:     true,
		RegressionTestsPassed: true,
	}
	tb, _ := json.Marshal(trial)
	if err := os.WriteFile(filepath.Join(slotDir, "task_trial.json"), tb, 0o644); err != nil {
		t.Fatal(err)
	}

	// Write sibling JSON files that must be ignored even if incompatible or malformed for TaskTrial.
	for _, sibling := range []string{"task_input.json", "resolved_recipe.json", "swe_search_summary.json"} {
		if err := os.WriteFile(filepath.Join(slotDir, sibling), []byte(`{"status":12345,"schema_version":"other"}`), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(batchDir, "batch_summary.json"), []byte(`{"not":"a trial"}`), 0o644); err != nil {
		t.Fatal(err)
	}

	// Write decoy task_trial.json inside _scheduler, .worktrees, and .git (all must be skipped).
	for _, skipDir := range []string{"_scheduler", ".worktrees", ".git"} {
		d := filepath.Join(batchDir, skipDir, "nested")
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "task_trial.json"), tb, 0o644); err != nil {
			t.Fatal(err)
		}
	}

	// Scan from batchDir (depth 3 to task_trial.json).
	trials, err := LoadTrialsFromDir(batchDir)
	if err != nil {
		t.Fatalf("LoadTrialsFromDir(batchDir) failed: %v", err)
	}
	if len(trials) != 1 || trials[0].RunID != trial.RunID {
		t.Fatalf("expected exactly 1 trial, got %+v", trials)
	}

	// Scan from config dir (depth 2 to task_trial.json).
	cfgTrials, err := LoadTrialsFromDir(filepath.Join(batchDir, "R-SWE-02-v1.0.0"))
	if err != nil {
		t.Fatalf("LoadTrialsFromDir(configDir) failed: %v", err)
	}
	if len(cfgTrials) != 1 {
		t.Fatalf("expected 1 trial from config dir, got %d", len(cfgTrials))
	}
}

func TestEvaluateRejectsSplitMismatch(t *testing.T) {
	govPath := filepath.Join("..", "..", "eval_packs", "governance.yaml")
	gov, sha, err := LoadGovernance(govPath)
	if err != nil {
		t.Fatal(err)
	}

	base := syntheticBatch(2, 1, 1, 0, 0, 0.10)
	cand := syntheticBatch(2, 1, 2, 0, 0, 0.10)
	cand[0].DatasetSplit = "smoke"

	_, err = Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-split-mismatch",
		DatasetSplit:           "dev",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        cand,
	})
	if err == nil || !strings.Contains(err.Error(), "dataset_split") {
		t.Fatalf("expected dataset_split mismatch error, got %v", err)
	}

	baseMismatch := syntheticBatch(2, 1, 1, 0, 0, 0.10)
	baseMismatch[1].DatasetSplit = "validation"
	candDev := syntheticBatch(2, 1, 2, 0, 0, 0.10)
	_, err = Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-base-split-mismatch",
		DatasetSplit:           "dev",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         baseMismatch,
		CandidateTrials:        candDev,
	})
	if err == nil || !strings.Contains(err.Error(), "dataset_split") {
		t.Fatalf("expected baseline dataset_split mismatch error, got %v", err)
	}
}

func TestEvaluateStripsFallbackAndAggregatesAttribution(t *testing.T) {
	govPath := filepath.Join("..", "..", "eval_packs", "governance.yaml")
	gov, sha, err := LoadGovernance(govPath)
	if err != nil {
		t.Fatal(err)
	}

	base := syntheticBatch(15, 3, 5, 0, 0, 0.10)
	// Inject intent_gap attribution on a baseline failure.
	base[len(base)-1].FailureCategory = domain.FailureIntentGap
	base[len(base)-1].Friction = &domain.FrictionRecord{
		RunID:               base[len(base)-1].RunID,
		TaskID:              base[len(base)-1].TaskID,
		ClarificationRounds: 0,
		IntentHitRate:       0.4,
	}

	cand := syntheticBatch(15, 3, 12, 0, 0, 0.10)
	// Add an extra pass on task-15 that triggered fallback: must be excluded from formal stats!
	cand = append(cand, judge.TaskTrial{
		SchemaVersion:         judge.SchemaVersionTaskTrial,
		TrialID:               "trial-fb-extra",
		RunID:                 "run-15-r-fb",
		TaskID:                "task-15",
		DatasetSplit:          "dev",
		RecipeID:              "R-SWE-03-INTENT-DELTA-SPEC",
		RecipeContentSHA256:   strings.Repeat("a", 64),
		Status:                judge.StatusPassed,
		IsolationMode:         judge.IsolationRootlessDocker,
		PatchApplied:          true,
		TargetTestsPassed:     true,
		RegressionTestsPassed: true,
		FallbackTriggered:     true,
		FallbackModel:         "gemini-3.5-flash-lite",
		CostUSD:               0.10,
		WallClockS:            8.0,
		Friction: &domain.FrictionRecord{
			RunID:               "run-15-r-fb",
			TaskID:              "task-15",
			ClarificationRounds: 1,
			IntentHitRate:       1.0,
		},
	})

	v, err := Evaluate(context.Background(), EvaluateRequest{
		BatchID:                "b-r1-strip",
		DatasetSplit:           "dev",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand",
		Governance:             gov,
		GovernancePolicySHA256: sha,
		BaselineTrials:         base,
		CandidateTrials:        cand,
	})
	if err != nil {
		t.Fatalf("Evaluate failed: %v", err)
	}
	if v.Verdict != VerdictKeep {
		t.Fatalf("expected VerdictKeep after stripping fallback pass, got %s (%s)", v.Verdict, v.VerdictReason)
	}
	// Candidate pass@1 must remain 36/45 = 0.8 (not 37/46) after excluding the fallback run.
	if got := v.Metrics4D.Delivery["candidate_pass_at_1"]; got != 0.8 {
		t.Fatalf("expected candidate_pass_at_1 == 0.8 after fallback exclusion, got %v", got)
	}
	if got := v.Metrics4D.Safety["candidate_fallback_excluded"]; got != 1 {
		t.Fatalf("expected candidate_fallback_excluded == 1, got %v", got)
	}
	baseAttrs, ok := v.Metrics4D.Safety["baseline_failure_attribution"].(map[string]int)
	if !ok || baseAttrs[string(domain.FailureIntentGap)] != 1 {
		t.Fatalf("expected baseline intent_gap count == 1, got %#v", v.Metrics4D.Safety["baseline_failure_attribution"])
	}
	if got := v.Metrics4D.Complexity["candidate_avg_clarification_rounds"]; got != 1.0 {
		t.Fatalf("expected candidate_avg_clarification_rounds == 1, got %v", got)
	}
}
