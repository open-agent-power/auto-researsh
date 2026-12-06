package domain

import (
	"context"
	"errors"
	"fmt"
	"strings"
)

const SciPackID = "scientific-computing"

// SharedSciImages reuses the hardened Python base image for network-disabled numerical experiments.
func SharedSciImages() []SharedImageSpec {
	return []SharedImageSpec{
		{
			Stack:           "python",
			ImageRef:        "ar-base-python:3.12-slim",
			Purpose:         "Deterministic Python scientific computing & materials verification in isolated sandbox",
			NetworkDisabled: true,
		},
	}
}

// SciPack is DomainPack Plugin #2 for materials, biomedical, and numerical scientific computing experiments.
type SciPack struct {
	meta      PackMeta
	clarifier *SciCounterExampleClarifier
	toolkit   *SciToolkit
	evaluator *SciEvaluator
}

var _ DomainPack = (*SciPack)(nil)

// NewSciPack constructs the DomainPack #2 scientific-computing plugin.
func NewSciPack() *SciPack {
	return &SciPack{
		meta: PackMeta{
			ID:                 SciPackID,
			Name:               "Scientific Computing & Materials Experiment Pack",
			Version:            "0.1.0",
			SupportedLanguages: []string{"python"},
			SharedDockerImages: SharedSciImages(),
		},
		clarifier: &SciCounterExampleClarifier{},
		toolkit:   &SciToolkit{},
		evaluator: &SciEvaluator{},
	}
}

func (p *SciPack) Meta() PackMeta {
	out := p.meta
	out.SupportedLanguages = append([]string(nil), p.meta.SupportedLanguages...)
	out.SharedDockerImages = append([]SharedImageSpec(nil), p.meta.SharedDockerImages...)
	return out
}

func (p *SciPack) Clarifier() IntentClarifier { return p.clarifier }
func (p *SciPack) Toolkit() DomainToolkit     { return p.toolkit }
func (p *SciPack) Evaluator() DomainEvaluator { return p.evaluator }

// SciCounterExampleClarifier probes numerical units/tolerance, reproducibility seed, and physical bounds.
type SciCounterExampleClarifier struct{}

var _ IntentClarifier = (*SciCounterExampleClarifier)(nil)

func (c *SciCounterExampleClarifier) Propose(ctx context.Context, req ClarificationRequest) (ClarificationProposal, error) {
	if err := ctx.Err(); err != nil {
		return ClarificationProposal{}, err
	}
	rawPrompt := strings.TrimSpace(req.RawPrompt)
	if rawPrompt == "" {
		return ClarificationProposal{}, errors.New("raw prompt is required")
	}

	maxCE := req.MaxCounterExamples
	if maxCE <= 0 || maxCE > 3 {
		maxCE = 3
	}

	var spec DeltaSpec
	if req.CurrentSpec != nil {
		spec = req.CurrentSpec.Clone()
		if spec.TaskID == "" {
			spec.TaskID = req.TaskID
		}
		if spec.Goal == "" {
			spec.Goal = rawPrompt
		}
	} else {
		spec = DeltaSpec{
			SchemaVersion:      DefaultDeltaSpecSchema,
			TaskID:             req.TaskID,
			Version:            1,
			Goal:               rawPrompt,
			Invariants:         []string{"Preserve physical units, numerical determinism, and passing reference baselines"},
			NonGoals:           []string{"Do not alter hidden experimental fixtures or relax numerical tolerances"},
			AcceptanceCriteria: []string{"Target scientific unit tests and numerical assertions exit 0"},
		}
	}

	type sciProbe struct {
		id         string
		severity   string
		summary    string
		question   string
		example    CounterExample
		skipPhrase []string
	}
	templates := []sciProbe{
		{
			id:       "amb-sci-units-tolerance",
			severity: "high",
			summary:  "Physical unit regime and floating-point tolerance are unspecified",
			question: "What absolute/relative numerical tolerance and invalid-unit behavior apply (e.g. non-positive Kelvin)?",
			example: CounterExample{
				ID:                  "ce-sci-units-tolerance",
				InputCase:           "Non-positive temperature T <= 0 K or extreme exponent input",
				ExpectedBehavior:    "Raise explicit ValueError for non-physical inputs and preserve float64 rtol/atol precision",
				AlternativeBehavior: "Clamp silently or return NaN/inf",
			},
			skipPhrase: []string{"kelvin", "rtol", "atol", "tolerance", "physical bounds"},
		},
		{
			id:       "amb-sci-reproducibility-seed",
			severity: "medium",
			summary:  "Stochastic RNG seed or solver determinism unspecified",
			question: "Must iterative or stochastic solvers stay bit-reproducible under fixed seed?",
			example: CounterExample{
				ID:                  "ce-sci-reproducibility-seed",
				InputCase:           "Repeated evaluation with identical parameters and seed",
				ExpectedBehavior:    "Produce deterministic identical floating-point results without hidden global state mutation",
				AlternativeBehavior: "Sample fresh non-deterministic entropy per call",
			},
			skipPhrase: []string{"seed", "deterministic", "reproducible"},
		},
		{
			id:       "amb-sci-conservation-bounds",
			severity: "low",
			summary:  "Physical conservation and monotonicity bounds",
			question: "Must rate/energy outputs preserve positivity and monotonic scaling over valid domain?",
			example: CounterExample{
				ID:                  "ce-sci-conservation-bounds",
				InputCase:           "Positive activation energy Ea >= 0 across increasing temperature T1 < T2",
				ExpectedBehavior:    "Output remains non-negative and monotonically non-decreasing with T",
				AlternativeBehavior: "Allow approximate polynomial surrogates breaking monotonicity",
			},
			skipPhrase: []string{"conservation", "monotonic"},
		},
	}

	lower := strings.ToLower(rawPrompt)
	var probes []CounterExample
	var newAmbs []Ambiguity
	existing := make(map[string]bool, len(spec.OpenAmbiguities))
	for _, a := range spec.OpenAmbiguities {
		existing[a.ID] = true
	}

	for _, tpl := range templates {
		if len(probes) >= maxCE {
			break
		}
		covered := false
		for _, kw := range tpl.skipPhrase {
			if strings.Contains(lower, kw) {
				covered = true
				break
			}
		}
		if covered {
			continue
		}
		probes = append(probes, tpl.example)
		if !existing[tpl.id] {
			newAmbs = append(newAmbs, Ambiguity{
				ID:       tpl.id,
				Severity: tpl.severity,
				Summary:  tpl.summary,
				Question: tpl.question,
			})
			existing[tpl.id] = true
		}
	}
	if len(probes) == 0 {
		probes = append(probes, templates[0].example)
		if !existing[templates[0].id] {
			newAmbs = append(newAmbs, Ambiguity{
				ID:       templates[0].id,
				Severity: templates[0].severity,
				Summary:  templates[0].summary,
				Question: templates[0].question,
			})
		}
	}

	spec.OpenAmbiguities = append(spec.OpenAmbiguities, newAmbs...)
	return ClarificationProposal{
		DraftSpec: spec,
		Questions: []ClarificationQuestion{{
			ID:              "sci-clarify-boundary-v1",
			Prompt:          "Confirm physical units, numerical tolerance, and conservation invariants before editing model code:",
			CounterExamples: probes,
		}},
	}, nil
}

func (c *SciCounterExampleClarifier) ApplyAnswers(ctx context.Context, spec DeltaSpec, answers []ClarificationAnswer) (DeltaSpec, error) {
	if err := ctx.Err(); err != nil {
		return DeltaSpec{}, err
	}
	if len(answers) == 0 {
		return DeltaSpec{}, errors.New("at least one clarification answer is required")
	}

	delta := SpecDelta{Reason: "Apply scientific-computing clarification answers"}
	for _, ans := range answers {
		choice := strings.TrimSpace(ans.ChosenBehavior)
		if choice == "" {
			continue
		}
		qid := strings.TrimSpace(ans.QuestionID)
		entry := choice
		if qid != "" {
			entry = fmt.Sprintf("[%s] %s", qid, choice)
		}
		delta.AddInvariants = append(delta.AddInvariants, entry)
		if notes := strings.TrimSpace(ans.Notes); notes != "" {
			delta.AddAcceptance = append(delta.AddAcceptance, notes)
		}
		if qid != "" {
			delta.ResolvedAmbiguityIDs = append(delta.ResolvedAmbiguityIDs, qid)
		}
		for _, amb := range spec.OpenAmbiguities {
			if qid == "sci-clarify-boundary-v1" || strings.Contains(strings.ToLower(choice), strings.TrimPrefix(amb.ID, "amb-sci-")) {
				delta.ResolvedAmbiguityIDs = append(delta.ResolvedAmbiguityIDs, amb.ID)
			}
		}
	}
	if len(delta.AddInvariants) == 0 {
		return DeltaSpec{}, errors.New("answers contained no non-empty ChosenBehavior")
	}
	return spec.ApplyDelta(delta)
}

// SciToolkit declares sandboxed tools and Python verification commands for numerical experiments.
type SciToolkit struct{}

var _ DomainToolkit = (*SciToolkit)(nil)

func (t *SciToolkit) AllowedTools() []string {
	return []string{"read_file", "search_text", "edit_file", "run_tests"}
}

func (t *SciToolkit) VerifyCommands(stack string) [][]string {
	switch strings.ToLower(strings.TrimSpace(stack)) {
	case "python", "py", "":
		return [][]string{{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"}}
	default:
		return nil
	}
}

func (t *SciToolkit) SharedImages() []SharedImageSpec {
	return SharedSciImages()
}

// SciEvaluator assigns canonical 4-class attribution and validates friction records for scientific runs.
type SciEvaluator struct{}

var _ DomainEvaluator = (*SciEvaluator)(nil)

func (e *SciEvaluator) Evaluate(ctx context.Context, req EvalRequest) (EvalOutcome, error) {
	if err := ctx.Err(); err != nil {
		return EvalOutcome{}, err
	}
	friction := &FrictionRecord{
		RunID:               req.RunID,
		TaskID:              req.TaskID,
		ClarificationRounds: req.ClarificationRounds,
		ReworkRounds:        req.ReworkRounds,
		IntentHitRate:       req.IntentHitRate,
		HumanCalibrated:     req.HumanCalibrated,
		ReviewerNotes:       append([]string(nil), req.ReviewerNotes...),
	}
	if err := friction.Validate(); err != nil {
		return EvalOutcome{}, fmt.Errorf("invalid friction record: %w", err)
	}
	cat := ClassifySWEFailure(req)
	attr := TrialAttribution{
		RunID:             req.RunID,
		TaskID:            req.TaskID,
		RecipeID:          req.RecipeID,
		Passed:            req.Passed,
		FallbackTriggered: req.FallbackTriggered,
		FallbackModel:     strings.TrimSpace(req.FallbackModel),
		FailureCategory:   cat,
		Friction:          friction,
	}
	status := "passed"
	if !attr.Passed {
		status = fmt.Sprintf("failed (%s)", cat)
	}
	return EvalOutcome{
		Attribution: attr,
		Summary:     fmt.Sprintf("sci task=%s recipe=%s %s", req.TaskID, req.RecipeID, status),
	}, nil
}
