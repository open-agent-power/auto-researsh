// Package gate implements the M3 4D Pareto Batch Verdict Gate.
// It consumes sealed governance policy, physically isolated TaskTrials from judge,
// and paired statistical output from workers/python/eval_stats.py to decide keep/rollback/inconclusive.
package gate

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
)

const (
	SchemaVersionBatchVerdict = "auto-research.batch-verdict/v0.4"
	SchemaVersionGovernance   = "auto-research.governance/v0.4"

	VerdictKeep         = "keep"
	VerdictRollback     = "rollback"
	VerdictInconclusive = "inconclusive"
)

var (
	ErrInvalidGovernance = errors.New("invalid governance policy")
	ErrVerdictExists     = errors.New("batch verdict output already exists")
	ErrNoTrialsFound     = errors.New("no task_trial.json files found")
)

// GovernancePolicy mirrors eval_packs/governance.yaml thresholds.
type GovernancePolicy struct {
	SchemaVersion               string  `json:"schema_version"`
	ZeroRegressionMin           float64 `json:"zero_regression_min"`
	MaxInfraErrorRate           float64 `json:"max_infra_error_rate"`
	MinRepeatsPerTask           int     `json:"min_repeats_per_task"`
	MinIndependentTasksForKeep  int     `json:"min_independent_tasks_for_keep"`
	ParetoMinPassAt1Gain        float64 `json:"pareto_min_pass_at_1_gain"`
	MaxCostUSDRegressionRatio   float64 `json:"max_cost_usd_regression_ratio"`
	MaxWallClockRegressionRatio float64 `json:"max_wall_clock_regression_ratio"`
	MaxRepairRoundsIncrease     float64 `json:"max_repair_rounds_increase"`
}

// PairedOutcomes summarizes task-level comparison outcomes.
type PairedOutcomes struct {
	Wins        []string `json:"wins"`
	Regressions []string `json:"regressions"`
	Ties        int      `json:"ties"`
}

// Metrics4D captures all four Pareto dimensions (delivery, safety, economics, complexity).
type Metrics4D struct {
	Delivery   map[string]any `json:"delivery"`
	Safety     map[string]any `json:"safety"`
	Economics  map[string]any `json:"economics"`
	Complexity map[string]any `json:"complexity"`
}

// BatchVerdict mirrors contracts/batch-verdict.schema.json.
type BatchVerdict struct {
	SchemaVersion          string         `json:"schema_version"`
	BatchID                string         `json:"batch_id"`
	DatasetSplit           string         `json:"dataset_split"`
	BaselineBatchID        string         `json:"baseline_batch_id"`
	CandidateBatchID       string         `json:"candidate_batch_id"`
	GovernancePolicySHA256 string         `json:"governance_policy_sha256"`
	Metrics4D              Metrics4D      `json:"metrics_4d"`
	PairedOutcomes         PairedOutcomes `json:"paired_outcomes"`
	Verdict                string         `json:"verdict"`
	PValue                 *float64       `json:"p_value"`
	BootstrapCI95          []float64      `json:"bootstrap_ci_95"`
	InfraErrorRate         *float64       `json:"infra_error_rate"`
	VerdictReason          string         `json:"verdict_reason"`
}

// EvaluateRequest configures a paired 4D Pareto verdict computation.
type EvaluateRequest struct {
	BatchID                string
	DatasetSplit           string
	BaselineBatchID        string
	CandidateBatchID       string
	Governance             *GovernancePolicy
	GovernancePolicySHA256 string
	BaselineTrials         []judge.TaskTrial
	CandidateTrials        []judge.TaskTrial
	EvalStatsScript        string
	PythonBin              string
}

// LoadGovernance parses eval_packs/governance.yaml and returns (policy, rawFileSHA256, error).
func LoadGovernance(path string) (*GovernancePolicy, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, "", fmt.Errorf("read governance %s: %w", path, err)
	}
	sha := contracts.SHA256Bytes(raw)
	content := string(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}))

	kv := make(map[string]string)
	for _, rawLine := range strings.Split(strings.ReplaceAll(content, "\r\n", "\n"), "\n") {
		line := stripYAMLComment(rawLine)
		if strings.TrimSpace(line) == "" {
			continue
		}
		colon := strings.IndexByte(line, ':')
		if colon < 0 {
			return nil, "", fmt.Errorf("%w: malformed line %q", ErrInvalidGovernance, rawLine)
		}
		k := strings.TrimSpace(line[:colon])
		v := strings.TrimSpace(line[colon+1:])
		v = strings.Trim(v, `"'`)
		kv[k] = v
	}

	if kv["schema_version"] != SchemaVersionGovernance {
		return nil, "", fmt.Errorf("%w: unsupported schema_version %q", ErrInvalidGovernance, kv["schema_version"])
	}

	reqFloat := func(key string) (float64, error) {
		valStr, ok := kv[key]
		if !ok || valStr == "" {
			return 0, fmt.Errorf("%w: missing key %q", ErrInvalidGovernance, key)
		}
		v, err := strconv.ParseFloat(valStr, 64)
		if err != nil {
			return 0, fmt.Errorf("%w: invalid float for %q: %v", ErrInvalidGovernance, key, err)
		}
		return v, nil
	}
	reqInt := func(key string) (int, error) {
		valStr, ok := kv[key]
		if !ok || valStr == "" {
			return 0, fmt.Errorf("%w: missing key %q", ErrInvalidGovernance, key)
		}
		v, err := strconv.Atoi(valStr)
		if err != nil {
			return 0, fmt.Errorf("%w: invalid int for %q: %v", ErrInvalidGovernance, key, err)
		}
		return v, nil
	}

	gov := &GovernancePolicy{SchemaVersion: kv["schema_version"]}
	var parseErr error
	if gov.ZeroRegressionMin, parseErr = reqFloat("zero_regression_min"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MaxInfraErrorRate, parseErr = reqFloat("max_infra_error_rate"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MinRepeatsPerTask, parseErr = reqInt("min_repeats_per_task"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MinIndependentTasksForKeep, parseErr = reqInt("min_independent_tasks_for_keep"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.ParetoMinPassAt1Gain, parseErr = reqFloat("pareto_min_pass_at_1_gain"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MaxCostUSDRegressionRatio, parseErr = reqFloat("max_cost_usd_regression_ratio"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MaxWallClockRegressionRatio, parseErr = reqFloat("max_wall_clock_regression_ratio"); parseErr != nil {
		return nil, "", parseErr
	}
	if gov.MaxRepairRoundsIncrease, parseErr = reqFloat("max_repair_rounds_increase"); parseErr != nil {
		return nil, "", parseErr
	}
	return gov, sha, nil
}

func stripYAMLComment(line string) string {
	inSingle := false
	inDouble := false
	for i := 0; i < len(line); i++ {
		ch := line[i]
		if ch == '\'' && !inDouble {
			inSingle = !inSingle
		} else if ch == '"' && !inSingle {
			inDouble = !inDouble
		} else if ch == '#' && !inSingle && !inDouble {
			if i == 0 || line[i-1] == ' ' || line[i-1] == '\t' {
				return line[:i]
			}
		}
	}
	return line
}

// LoadTrialsFromDir scans a batch directory for `task_trial.json` files (depth <= 3),
// skipping internal work directories (`_scheduler`, `.worktrees`, `.git`) and ignoring
// sibling non-trial JSON files (`task_input.json`, `resolved_recipe.json`, `batch_summary.json`, etc.).
func LoadTrialsFromDir(dir string) ([]judge.TaskTrial, error) {
	absDir, err := filepath.Abs(dir)
	if err != nil {
		return nil, err
	}
	var trials []judge.TaskTrial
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
		if d.Name() != "task_trial.json" {
			return nil
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		var tr judge.TaskTrial
		if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &tr); err != nil {
			return fmt.Errorf("parse %s: %w", rel, err)
		}
		if tr.SchemaVersion != judge.SchemaVersionTaskTrial {
			return nil
		}
		trials = append(trials, tr)
		return nil
	})
	if err != nil {
		return nil, err
	}
	if len(trials) == 0 {
		return nil, fmt.Errorf("%w in %s", ErrNoTrialsFound, dir)
	}
	sort.Slice(trials, func(i, j int) bool {
		if trials[i].TaskID != trials[j].TaskID {
			return trials[i].TaskID < trials[j].TaskID
		}
		return trials[i].RunID < trials[j].RunID
	})
	return trials, nil
}

type batchStats struct {
	total             int
	passed            int
	infraErrors       int
	stopGateBlocked   int
	regressionChecked int
	regressionPassed  int
	totalCostUSD      float64
	totalWallClockS   float64
	totalRepairRounds int
	byTask            map[string][]judge.TaskTrial
}

func summarizeBatch(trials []judge.TaskTrial) batchStats {
	s := batchStats{
		total:  len(trials),
		byTask: make(map[string][]judge.TaskTrial),
	}
	for _, tr := range trials {
		s.byTask[tr.TaskID] = append(s.byTask[tr.TaskID], tr)
		if tr.Status == judge.StatusPassed {
			s.passed++
		}
		if tr.Status == judge.StatusInfraError {
			s.infraErrors++
		}
		if tr.Status == judge.StatusStopGateBlocked {
			s.stopGateBlocked++
		}
		if tr.Status != judge.StatusInfraError && tr.PatchApplied {
			s.regressionChecked++
			if tr.RegressionTestsPassed {
				s.regressionPassed++
			}
		}
		s.totalCostUSD += tr.CostUSD
		s.totalWallClockS += tr.WallClockS
		s.totalRepairRounds += tr.RepairRounds
	}
	for tid := range s.byTask {
		list := s.byTask[tid]
		sort.Slice(list, func(i, j int) bool { return list[i].RunID < list[j].RunID })
	}
	return s
}

func (s batchStats) passAt1() float64 {
	if s.total == 0 {
		return 0
	}
	return float64(s.passed) / float64(s.total)
}

func (s batchStats) passAllRepeatsRate() (float64, int) {
	if len(s.byTask) == 0 {
		return 0, 0
	}
	allPassTasks := 0
	minRepeats := math.MaxInt
	for _, list := range s.byTask {
		if len(list) < minRepeats {
			minRepeats = len(list)
		}
		ok := true
		for _, tr := range list {
			if tr.Status != judge.StatusPassed {
				ok = false
				break
			}
		}
		if ok {
			allPassTasks++
		}
	}
	if minRepeats == math.MaxInt {
		minRepeats = 0
	}
	return float64(allPassTasks) / float64(len(s.byTask)), minRepeats
}

func (s batchStats) zeroRegressionRate() float64 {
	if s.regressionChecked == 0 {
		return 1.0
	}
	return float64(s.regressionPassed) / float64(s.regressionChecked)
}

func (s batchStats) infraErrorRate() float64 {
	if s.total == 0 {
		return 1.0
	}
	return float64(s.infraErrors) / float64(s.total)
}

func (s batchStats) avgCostUSD() float64 {
	if s.total == 0 {
		return 0
	}
	return s.totalCostUSD / float64(s.total)
}

func (s batchStats) avgWallClockS() float64 {
	if s.total == 0 {
		return 0
	}
	return s.totalWallClockS / float64(s.total)
}

func (s batchStats) avgRepairRounds() float64 {
	if s.total == 0 {
		return 0
	}
	return float64(s.totalRepairRounds) / float64(s.total)
}

type pairedRow struct {
	TaskID           string  `json:"task_id"`
	BaselinePassed   bool    `json:"baseline_passed"`
	CandidatePassed  bool    `json:"candidate_passed"`
	BaselineCostUSD  float64 `json:"baseline_cost_usd"`
	CandidateCostUSD float64 `json:"candidate_cost_usd"`
}

type evalStatsOutput struct {
	McNemar struct {
		ExactPValueTwoSided float64 `json:"exact_p_value_two_sided"`
	} `json:"mcnemar"`
	PassRateDeltaBootstrapCI struct {
		CILow  float64 `json:"ci_low"`
		CIHigh float64 `json:"ci_high"`
	} `json:"pass_rate_delta_bootstrap_ci"`
}

// Evaluate computes 4D metrics, pairs baseline vs candidate outcomes, optionally invokes
// workers/python/eval_stats.py for McNemar & Bootstrap 95% CI, and produces a BatchVerdict.
func Evaluate(ctx context.Context, req EvaluateRequest) (*BatchVerdict, error) {
	if req.Governance == nil {
		return nil, fmt.Errorf("%w: governance policy is required", ErrInvalidGovernance)
	}
	if len(req.GovernancePolicySHA256) != 64 {
		return nil, fmt.Errorf("%w: valid 64-char GovernancePolicySHA256 is required", ErrInvalidGovernance)
	}
	if req.BatchID == "" || req.BaselineBatchID == "" || req.CandidateBatchID == "" {
		return nil, fmt.Errorf("batch_id, baseline_batch_id, and candidate_batch_id are required")
	}
	if req.DatasetSplit != "" {
		for _, tr := range req.BaselineTrials {
			if tr.DatasetSplit != "" && tr.DatasetSplit != req.DatasetSplit {
				return nil, fmt.Errorf("baseline trial %q (task %q) has dataset_split %q, expected %q",
					tr.RunID, tr.TaskID, tr.DatasetSplit, req.DatasetSplit)
			}
		}
		for _, tr := range req.CandidateTrials {
			if tr.DatasetSplit != "" && tr.DatasetSplit != req.DatasetSplit {
				return nil, fmt.Errorf("candidate trial %q (task %q) has dataset_split %q, expected %q",
					tr.RunID, tr.TaskID, tr.DatasetSplit, req.DatasetSplit)
			}
		}
	}
	if req.DatasetSplit == "" {
		req.DatasetSplit = "dev"
	}

	rawBase := summarizeBatch(req.BaselineTrials)
	rawCand := summarizeBatch(req.CandidateTrials)

	basePart := partitionFormalTrials(req.BaselineTrials)
	candPart := partitionFormalTrials(req.CandidateTrials)

	base := summarizeBatch(basePart.formalTrials)
	cand := summarizeBatch(candPart.formalTrials)

	basePassAt1 := base.passAt1()
	candPassAt1 := cand.passAt1()
	passDelta := candPassAt1 - basePassAt1

	basePassK, _ := base.passAllRepeatsRate()
	candPassK, minRepeats := cand.passAllRepeatsRate()
	independentTasks := len(cand.byTask)

	baseZeroReg := base.zeroRegressionRate()
	candZeroReg := cand.zeroRegressionRate()

	baseAvgCost := base.avgCostUSD()
	candAvgCost := cand.avgCostUSD()
	costRegRatio := regressionRatio(baseAvgCost, candAvgCost)

	baseAvgWall := base.avgWallClockS()
	candAvgWall := cand.avgWallClockS()
	wallRegRatio := regressionRatio(baseAvgWall, candAvgWall)

	baseAvgRepair := base.avgRepairRounds()
	candAvgRepair := cand.avgRepairRounds()
	repairDelta := candAvgRepair - baseAvgRepair

	infraRate := math.Max(rawBase.infraErrorRate(), rawCand.infraErrorRate())
	roundedInfra := round6(infraRate)

	// Pair baseline vs candidate by shared TaskID in sorted order.
	wins := []string{}
	regressions := []string{}
	ties := 0
	var statsRows []pairedRow

	taskIDs := make([]string, 0, len(cand.byTask))
	for tid := range cand.byTask {
		if _, ok := base.byTask[tid]; ok {
			taskIDs = append(taskIDs, tid)
		}
	}
	sort.Strings(taskIDs)

	for _, tid := range taskIDs {
		bList := base.byTask[tid]
		cList := cand.byTask[tid]
		pairsCount := len(bList)
		if len(cList) < pairsCount {
			pairsCount = len(cList)
		}
		bTaskPass := 0
		cTaskPass := 0
		for i := 0; i < pairsCount; i++ {
			bOK := bList[i].Status == judge.StatusPassed
			cOK := cList[i].Status == judge.StatusPassed
			if bOK {
				bTaskPass++
			}
			if cOK {
				cTaskPass++
			}
			statsRows = append(statsRows, pairedRow{
				TaskID:           tid,
				BaselinePassed:   bOK,
				CandidatePassed:  cOK,
				BaselineCostUSD:  bList[i].CostUSD,
				CandidateCostUSD: cList[i].CostUSD,
			})
		}
		switch {
		case cTaskPass > bTaskPass:
			wins = append(wins, tid)
		case cTaskPass < bTaskPass:
			regressions = append(regressions, tid)
		default:
			ties++
		}
	}

	var pValPtr *float64
	var bootCI []float64
	if strings.TrimSpace(req.EvalStatsScript) != "" && len(statsRows) > 0 {
		pyBin := strings.TrimSpace(req.PythonBin)
		if pyBin == "" {
			pyBin = "python3"
		}
		pVal, ci, err := runEvalStats(ctx, pyBin, req.EvalStatsScript, statsRows)
		if err != nil {
			return nil, fmt.Errorf("eval_stats failed: %w", err)
		}
		pValPtr = &pVal
		bootCI = ci
	}

	gov := req.Governance
	var verdict, reason string
	switch {
	case infraRate > gov.MaxInfraErrorRate:
		verdict = VerdictInconclusive
		reason = fmt.Sprintf("infra_error_rate %.4f exceeds max %.4f; batch invalidated", infraRate, gov.MaxInfraErrorRate)
	case candZeroReg < gov.ZeroRegressionMin:
		verdict = VerdictRollback
		reason = fmt.Sprintf("zero-regression safety veto triggered: rate %.4f < min %.4f", candZeroReg, gov.ZeroRegressionMin)
	case independentTasks < gov.MinIndependentTasksForKeep || minRepeats < gov.MinRepeatsPerTask:
		verdict = VerdictInconclusive
		reason = fmt.Sprintf("insufficient Mode-2 sample (tasks=%d<%d or min_repeats=%d<%d); Mode-1 exploratory pass_at_1_delta=%.4f",
			independentTasks, gov.MinIndependentTasksForKeep, minRepeats, gov.MinRepeatsPerTask, passDelta)
	default:
		var failures []string
		if passDelta+1e-9 < gov.ParetoMinPassAt1Gain {
			failures = append(failures, fmt.Sprintf("pass_at_1_delta %.4f < %.4f", passDelta, gov.ParetoMinPassAt1Gain))
		}
		if costRegRatio > gov.MaxCostUSDRegressionRatio+1e-9 {
			failures = append(failures, fmt.Sprintf("cost_regression_ratio %.4f > %.4f", costRegRatio, gov.MaxCostUSDRegressionRatio))
		}
		if wallRegRatio > gov.MaxWallClockRegressionRatio+1e-9 {
			failures = append(failures, fmt.Sprintf("wall_clock_regression_ratio %.4f > %.4f", wallRegRatio, gov.MaxWallClockRegressionRatio))
		}
		if repairDelta > gov.MaxRepairRoundsIncrease+1e-9 {
			failures = append(failures, fmt.Sprintf("repair_rounds_delta %.4f > %.4f", repairDelta, gov.MaxRepairRoundsIncrease))
		}
		if len(failures) == 0 {
			verdict = VerdictKeep
			reason = fmt.Sprintf("passed 4D Pareto gate: pass_at_1_delta=%.4f, zero_regression=%.4f, cost_ratio=%.4f", passDelta, candZeroReg, costRegRatio)
		} else {
			verdict = VerdictRollback
			reason = "4D Pareto gate rejected: " + strings.Join(failures, "; ")
		}
	}

	return &BatchVerdict{
		SchemaVersion:          SchemaVersionBatchVerdict,
		BatchID:                req.BatchID,
		DatasetSplit:           req.DatasetSplit,
		BaselineBatchID:        req.BaselineBatchID,
		CandidateBatchID:       req.CandidateBatchID,
		GovernancePolicySHA256: req.GovernancePolicySHA256,
		Metrics4D: Metrics4D{
			Delivery: map[string]any{
				"baseline_pass_at_1":    round6(basePassAt1),
				"candidate_pass_at_1":   round6(candPassAt1),
				"pass_at_1_delta":       round6(passDelta),
				"baseline_pass_k":       round6(basePassK),
				"candidate_pass_k":      round6(candPassK),
				"independent_tasks":     independentTasks,
				"min_repeats_per_task":  minRepeats,
			},
			Safety: map[string]any{
				"baseline_zero_regression_rate":  round6(baseZeroReg),
				"candidate_zero_regression_rate": round6(candZeroReg),
				"stop_gate_blocked_count":        cand.stopGateBlocked,
				"baseline_fallback_excluded":     basePart.fallbackExcluded,
				"candidate_fallback_excluded":    candPart.fallbackExcluded,
				"baseline_infra_excluded":        basePart.infraExcluded,
				"candidate_infra_excluded":       candPart.infraExcluded,
				"baseline_failure_attribution":   basePart.attributionCounts,
				"candidate_failure_attribution":  candPart.attributionCounts,
			},
			Economics: map[string]any{
				"baseline_avg_cost_usd":       round6(baseAvgCost),
				"candidate_avg_cost_usd":      round6(candAvgCost),
				"cost_regression_ratio":       round6(costRegRatio),
				"baseline_avg_wall_clock_s":   round6(baseAvgWall),
				"candidate_avg_wall_clock_s":  round6(candAvgWall),
				"wall_clock_regression_ratio": round6(wallRegRatio),
			},
			Complexity: map[string]any{
				"baseline_avg_repair_rounds":        round6(baseAvgRepair),
				"candidate_avg_repair_rounds":       round6(candAvgRepair),
				"repair_rounds_delta":               round6(repairDelta),
				"baseline_avg_clarification_rounds": round6(basePart.avgClarifyRounds),
				"candidate_avg_clarification_rounds": round6(candPart.avgClarifyRounds),
				"baseline_avg_intent_hit_rate":      round6(basePart.avgIntentHitRate),
				"candidate_avg_intent_hit_rate":     round6(candPart.avgIntentHitRate),
			},
		},
		PairedOutcomes: PairedOutcomes{
			Wins:        wins,
			Regressions: regressions,
			Ties:        ties,
		},
		Verdict:        verdict,
		PValue:         pValPtr,
		BootstrapCI95:  bootCI,
		InfraErrorRate: &roundedInfra,
		VerdictReason:  reason,
	}, nil
}

type partitionedBatch struct {
	formalTrials      []judge.TaskTrial
	fallbackExcluded  int
	infraExcluded     int
	attributionCounts map[string]int
	avgClarifyRounds  float64
	avgIntentHitRate  float64
}

func partitionFormalTrials(trials []judge.TaskTrial) partitionedBatch {
	attrCounts := map[string]int{
		string(domain.FailureIntentGap):      0,
		string(domain.FailureToolFriction):   0,
		string(domain.FailureModelReasoning): 0,
		string(domain.FailureInfraNoise):     0,
	}
	attrs := make([]domain.TrialAttribution, len(trials))
	byRunID := make(map[string]judge.TaskTrial, len(trials))
	var clarifySum int
	var hitSum float64
	frictionCount := 0

	for i, tr := range trials {
		fc := tr.FailureCategory
		if fc == "" && tr.Status == judge.StatusInfraError {
			fc = domain.FailureInfraNoise
		}
		if fc != "" && fc.IsValid() {
			attrCounts[string(fc)]++
		}
		if tr.Friction != nil {
			clarifySum += tr.Friction.ClarificationRounds
			hitSum += tr.Friction.IntentHitRate
			frictionCount++
		}
		attrs[i] = domain.TrialAttribution{
			RunID:             tr.RunID,
			TaskID:            tr.TaskID,
			RecipeID:          tr.RecipeID,
			Passed:            tr.Status == judge.StatusPassed,
			FallbackTriggered: tr.FallbackTriggered,
			FallbackModel:     tr.FallbackModel,
			FailureCategory:   fc,
			Friction:          tr.Friction,
		}
		byRunID[tr.RunID] = tr
	}

	included, excluded := domain.FilterFormalTrials(attrs)
	formal := make([]judge.TaskTrial, 0, len(included))
	for _, inc := range included {
		formal = append(formal, byRunID[inc.RunID])
	}
	fbExcluded := 0
	infExcluded := 0
	for _, exc := range excluded {
		if exc.FallbackTriggered {
			fbExcluded++
		}
		if exc.FailureCategory == domain.FailureInfraNoise {
			infExcluded++
		}
	}

	out := partitionedBatch{
		formalTrials:      formal,
		fallbackExcluded:  fbExcluded,
		infraExcluded:     infExcluded,
		attributionCounts: attrCounts,
	}
	if frictionCount > 0 {
		out.avgClarifyRounds = float64(clarifySum) / float64(frictionCount)
		out.avgIntentHitRate = hitSum / float64(frictionCount)
	}
	return out
}

func runEvalStats(ctx context.Context, pythonBin, scriptPath string, rows []pairedRow) (float64, []float64, error) {
	payload := map[string]any{
		"pairs":             rows,
		"bootstrap_samples": 2000,
		"alpha":             0.05,
		"seed":              42,
	}
	inBytes, err := json.Marshal(payload)
	if err != nil {
		return 0, nil, err
	}
	cmd := exec.CommandContext(ctx, pythonBin, scriptPath, "--input", "-", "--output", "-")
	cmd.Stdin = bytes.NewReader(inBytes)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return 0, nil, fmt.Errorf("%v (%s)", err, strings.TrimSpace(stderr.String()))
	}
	var out evalStatsOutput
	if err := json.Unmarshal(stdout.Bytes(), &out); err != nil {
		return 0, nil, fmt.Errorf("parse eval_stats output: %w", err)
	}
	return out.McNemar.ExactPValueTwoSided, []float64{
		out.PassRateDeltaBootstrapCI.CILow,
		out.PassRateDeltaBootstrapCI.CIHigh,
	}, nil
}

// WriteVerdict writes a deterministic pretty-printed BatchVerdict JSON file.
func WriteVerdict(path string, v *BatchVerdict, overwrite bool) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	compact, err := json.Marshal(v)
	if err != nil {
		return err
	}
	dec := json.NewDecoder(bytes.NewReader(compact))
	dec.UseNumber()
	var asMap map[string]any
	if err := dec.Decode(&asMap); err != nil {
		return err
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(asMap); err != nil {
		return err
	}
	flags := os.O_CREATE | os.O_WRONLY
	if overwrite {
		flags |= os.O_TRUNC
	} else {
		flags |= os.O_EXCL
	}
	f, err := os.OpenFile(path, flags, 0o644)
	if err != nil {
		if errors.Is(err, os.ErrExist) {
			return fmt.Errorf("%w: %s", ErrVerdictExists, path)
		}
		return err
	}
	if _, err := f.Write(buf.Bytes()); err != nil {
		_ = f.Close()
		return err
	}
	return f.Close()
}

func regressionRatio(base, cand float64) float64 {
	if base <= 0 {
		if cand <= 0 {
			return 0
		}
		return 1.0
	}
	return (cand - base) / base
}

func round6(v float64) float64 {
	return math.Round(v*1_000_000) / 1_000_000
}
