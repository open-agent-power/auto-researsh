package evalpack

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

const HiddenRequirementsFilename = "hidden_requirements.json"

var ErrHiddenGroundTruthMissing = errors.New("hidden ground-truth requirements not found")

// OffRepoUserSimulator wraps domain.RuleBasedUserSimulator with off-repo
// $AR_EVAL_SECRETS_DIR ground-truth loading and human spot-check calibration.
type OffRepoUserSimulator struct {
	Delegate domain.RuleBasedUserSimulator
}

var _ domain.UserSimulator = (*OffRepoUserSimulator)(nil)

// Answer delegates clarification answering to domain.RuleBasedUserSimulator while
// sorting multi-rule outputs for deterministic test reproducibility.
func (s *OffRepoUserSimulator) Answer(ctx context.Context, truth domain.HiddenGroundTruthSpec, q domain.ClarificationQuestion) (domain.ClarificationAnswer, error) {
	ans, err := s.Delegate.Answer(ctx, truth, q)
	if err != nil {
		return domain.ClarificationAnswer{}, err
	}
	if _, exact := truth.HiddenRules[q.ID]; !exact && strings.Contains(ans.ChosenBehavior, "; ") {
		parts := strings.Split(ans.ChosenBehavior, "; ")
		sort.Strings(parts)
		ans.ChosenBehavior = strings.Join(parts, "; ")
	}
	return ans, nil
}

// LoadHiddenGroundTruth loads `$AR_EVAL_SECRETS_DIR/<split>/<task_id>/hidden_requirements.json`
// strictly outside repoRoot so execution loops never read hidden truth from inside Git.
func LoadHiddenGroundTruth(secretsDir, repoRoot, split, taskID string) (domain.HiddenGroundTruthSpec, error) {
	if strings.TrimSpace(secretsDir) == "" {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: secretsDir is empty", ErrInvalidSecrets)
	}
	if strings.TrimSpace(repoRoot) == "" {
		repoRoot = "."
	}
	canonSecrets, err := resolveCanonicalPath(secretsDir)
	if err != nil {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: resolve secrets dir %s: %v", ErrInvalidSecrets, secretsDir, err)
	}
	canonRepo, err := resolveCanonicalPath(repoRoot)
	if err != nil {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: resolve repo root %s: %v", ErrInvalidSecrets, repoRoot, err)
	}
	if isSameOrSubpath(canonRepo, canonSecrets) {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: %s resolves inside repository root %s", ErrSecretsInsideRepo, canonSecrets, canonRepo)
	}

	reqPath := filepath.Join(canonSecrets, strings.TrimSpace(split), strings.TrimSpace(taskID), HiddenRequirementsFilename)
	raw, err := os.ReadFile(reqPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: %s", ErrHiddenGroundTruthMissing, reqPath)
		}
		return domain.HiddenGroundTruthSpec{}, err
	}

	var truth domain.HiddenGroundTruthSpec
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &truth); err != nil {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("parse %s: %w", reqPath, err)
	}
	if strings.TrimSpace(truth.TaskID) == "" {
		truth.TaskID = strings.TrimSpace(taskID)
	} else if strings.TrimSpace(truth.TaskID) != strings.TrimSpace(taskID) {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("hidden_requirements task_id %q does not match expected %q", truth.TaskID, taskID)
	}
	if len(truth.HiddenRules) == 0 && len(truth.AcceptanceNotes) == 0 {
		return domain.HiddenGroundTruthSpec{}, fmt.Errorf("%w: %s must define hidden_rules or acceptance_notes", ErrInvalidSecrets, reqPath)
	}
	return truth, nil
}

// NewClarificationResponder binds an off-repo hidden ground-truth spec into a responder callback
// compatible with agentloop.RunConfig.ClarificationResponder.
func (s *OffRepoUserSimulator) NewClarificationResponder(secretsDir, repoRoot, split, taskID string) (func(context.Context, domain.ClarificationQuestion) ([]domain.ClarificationAnswer, error), error) {
	truth, err := LoadHiddenGroundTruth(secretsDir, repoRoot, split, taskID)
	if err != nil {
		return nil, err
	}
	return func(ctx context.Context, q domain.ClarificationQuestion) ([]domain.ClarificationAnswer, error) {
		ans, aErr := s.Answer(ctx, truth, q)
		if aErr != nil {
			return nil, aErr
		}
		return []domain.ClarificationAnswer{ans}, nil
	}, nil
}

// CalibrationReport summarizes agreement between automated UserSimulator answers
// and human spot-check labels per R1 gate requirements.
type CalibrationReport struct {
	TotalQuestions  int      `json:"total_questions"`
	Matched         int      `json:"matched"`
	AgreementRate   float64  `json:"agreement_rate"`
	HumanCalibrated bool     `json:"human_calibrated"`
	Mismatches      []string `json:"mismatches,omitempty"`
}

// CalibrateWithHuman compares UserSimulator answers against human spot-check answers by QuestionID.
func CalibrateWithHuman(simAnswers, humanAnswers []domain.ClarificationAnswer) CalibrationReport {
	humanByID := make(map[string]string, len(humanAnswers))
	for _, h := range humanAnswers {
		qid := strings.TrimSpace(h.QuestionID)
		if qid != "" {
			humanByID[qid] = strings.ToLower(strings.TrimSpace(h.ChosenBehavior))
		}
	}
	rep := CalibrationReport{}
	for _, simAns := range simAnswers {
		qid := strings.TrimSpace(simAns.QuestionID)
		humanChoice, ok := humanByID[qid]
		if !ok {
			continue
		}
		rep.TotalQuestions++
		simChoice := strings.ToLower(strings.TrimSpace(simAns.ChosenBehavior))
		if simChoice == humanChoice || strings.Contains(simChoice, humanChoice) || strings.Contains(humanChoice, simChoice) {
			rep.Matched++
		} else {
			rep.Mismatches = append(rep.Mismatches, fmt.Sprintf("%s: simulator=%q human=%q", qid, simAns.ChosenBehavior, humanChoice))
		}
	}
	if rep.TotalQuestions > 0 {
		rep.AgreementRate = float64(rep.Matched) / float64(rep.TotalQuestions)
		rep.HumanCalibrated = rep.Matched > 0
	}
	return rep
}
