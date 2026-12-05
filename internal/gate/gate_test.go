package gate

import (
	"context"
	"fmt"
	"path/filepath"
	"strings"
	"testing"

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
