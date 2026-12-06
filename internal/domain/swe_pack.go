package domain

import (
	"context"
	"errors"
	"fmt"
	"strings"
)

const SWEPackID = "swe"

// SharedSWEImages returns the 3 shared Docker base image specs mandated by R1 guardrails.
func SharedSWEImages() []SharedImageSpec {
	return []SharedImageSpec{
		{
			Stack:           "python",
			ImageRef:        "ar-base-python:3.12-slim",
			Purpose:         "Python unit tests and CLI tasks in isolated sandbox",
			NetworkDisabled: true,
		},
		{
			Stack:           "go",
			ImageRef:        "ar-base-go:1.26-alpine",
			Purpose:         "Go packages and race-checked backend tasks",
			NetworkDisabled: true,
		},
		{
			Stack:           "node-playwright",
			ImageRef:        "ar-base-node-playwright:22-bookworm",
			Purpose:         "TypeScript web micro-apps and Playwright E2E verification",
			NetworkDisabled: true,
		},
	}
}

// SWEPack is DomainPack Plugin #1 for closed-loop software engineering tasks.
type SWEPack struct {
	meta      PackMeta
	clarifier *SWECounterExampleClarifier
	toolkit   *SWEToolkit
	evaluator *SWEFrictionEvaluator
}

var _ DomainPack = (*SWEPack)(nil)

// NewSWEPack constructs the default Software Engineering DomainPack.
func NewSWEPack() *SWEPack {
	return &SWEPack{
		meta: PackMeta{
			ID:                 SWEPackID,
			Name:               "Software Engineering Closed-Loop Pack",
			Version:            "0.1.0",
			SupportedLanguages: []string{"python", "go", "typescript"},
			SharedDockerImages: SharedSWEImages(),
		},
		clarifier: &SWECounterExampleClarifier{},
		toolkit:   &SWEToolkit{},
		evaluator: &SWEFrictionEvaluator{},
	}
}

func (p *SWEPack) Meta() PackMeta {
	out := p.meta
	out.SupportedLanguages = append([]string(nil), p.meta.SupportedLanguages...)
	out.SharedDockerImages = append([]SharedImageSpec(nil), p.meta.SharedDockerImages...)
	return out
}

func (p *SWEPack) Clarifier() IntentClarifier { return p.clarifier }
func (p *SWEPack) Toolkit() DomainToolkit     { return p.toolkit }
func (p *SWEPack) Evaluator() DomainEvaluator { return p.evaluator }

// SWECounterExampleClarifier extracts minimal contracts and 1-3 concrete boundary probes.
type SWECounterExampleClarifier struct{}

var _ IntentClarifier = (*SWECounterExampleClarifier)(nil)

func (c *SWECounterExampleClarifier) Propose(ctx context.Context, req ClarificationRequest) (ClarificationProposal, error) {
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
			Invariants:         []string{"Preserve existing public API and passing regression tests"},
			NonGoals:           []string{"Do not modify evaluation harnesses or unrelated modules"},
			AcceptanceCriteria: []string{"Target verification commands pass inside isolated sandbox"},
		}
	}

	lower := strings.ToLower(rawPrompt)
	type probeTemplate struct {
		id         string
		severity   string
		summary    string
		question   string
		example    CounterExample
		skipPhrase []string
	}

	templates := []probeTemplate{
		{
			id:       "amb-boundary-empty",
			severity: "medium",
			summary:  "Empty, nil, or boundary inputs are unspecified",
			question: "How should the target function or endpoint behave on empty/zero/boundary inputs?",
			example: CounterExample{
				ID:                  "ce-boundary-empty",
				InputCase:           "Empty collection, zero value, or missing optional field",
				ExpectedBehavior:    "Return explicit typed error or zero-safe no-op without panicking",
				AlternativeBehavior: "Coerce silently to default value and continue",
			},
			skipPhrase: []string{"empty input", "nil input", "zero value", "boundary"},
		},
		{
			id:       "amb-error-handling",
			severity: "high",
			summary:  "Invalid input or failure mode contract is unspecified",
			question: "When an external precondition or input validation fails, should callers receive a hard error or degraded fallback?",
			example: CounterExample{
				ID:                  "ce-error-handling",
				InputCase:           "Malformed payload or missing required configuration",
				ExpectedBehavior:    "Fail explicitly with actionable error and non-zero exit/status",
				AlternativeBehavior: "Log warning and silently fall back to best-effort behavior",
			},
			skipPhrase: []string{"error handling", "fail closed", "status code", "return error"},
		},
		{
			id:       "amb-backward-compat",
			severity: "low",
			summary:  "Existing caller and schema compatibility boundary",
			question: "Must existing public CLI flags, JSON field names, or exports remain strictly backward-compatible?",
			example: CounterExample{
				ID:                  "ce-backward-compat",
				InputCase:           "Existing caller omits new optional parameters",
				ExpectedBehavior:    "Preserve legacy defaults and wire schema compatibility",
				AlternativeBehavior: "Require all callers to migrate to new parameter signature",
			},
			skipPhrase: []string{"backward compatible", "backward-compatible", "breaking change"},
		},
	}

	var probes []CounterExample
	var newAmbs []Ambiguity
	existingAmbIDs := make(map[string]bool, len(spec.OpenAmbiguities))
	for _, amb := range spec.OpenAmbiguities {
		existingAmbIDs[amb.ID] = true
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
		if !existingAmbIDs[tpl.id] {
			newAmbs = append(newAmbs, Ambiguity{
				ID:       tpl.id,
				Severity: tpl.severity,
				Summary:  tpl.summary,
				Question: tpl.question,
			})
			existingAmbIDs[tpl.id] = true
		}
	}

	// Always offer at least 1 concrete counter-example probe so human/simulator alignment stays concrete.
	if len(probes) == 0 {
		probes = append(probes, templates[0].example)
		if !existingAmbIDs[templates[0].id] {
			newAmbs = append(newAmbs, Ambiguity{
				ID:       templates[0].id,
				Severity: templates[0].severity,
				Summary:  templates[0].summary,
				Question: templates[0].question,
			})
		}
	}

	spec.OpenAmbiguities = append(spec.OpenAmbiguities, newAmbs...)
	question := ClarificationQuestion{
		ID:              "swe-clarify-boundary-v1",
		Prompt:          "Confirm intended behavior on these edge-case counter-examples before modifying code:",
		CounterExamples: probes,
	}

	return ClarificationProposal{
		DraftSpec: spec,
		Questions: []ClarificationQuestion{question},
	}, nil
}

func (c *SWECounterExampleClarifier) ApplyAnswers(ctx context.Context, spec DeltaSpec, answers []ClarificationAnswer) (DeltaSpec, error) {
	if err := ctx.Err(); err != nil {
		return DeltaSpec{}, err
	}
	if len(answers) == 0 {
		return DeltaSpec{}, errors.New("at least one clarification answer is required")
	}

	delta := SpecDelta{
		Reason: "Apply counter-example clarification answers",
	}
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
		// Resolve open ambiguities whose prefix/topic was addressed by the question ID or aggregate probe.
		for _, amb := range spec.OpenAmbiguities {
			if qid == "swe-clarify-boundary-v1" || strings.Contains(strings.ToLower(choice), strings.TrimPrefix(amb.ID, "amb-")) {
				delta.ResolvedAmbiguityIDs = append(delta.ResolvedAmbiguityIDs, amb.ID)
			}
		}
	}
	if len(delta.AddInvariants) == 0 {
		return DeltaSpec{}, errors.New("answers contained no non-empty ChosenBehavior")
	}
	return spec.ApplyDelta(delta)
}

// SWEToolkit declares standard SWE tools and stateless CLI verifiers across the 3 stacks.
type SWEToolkit struct{}

var _ DomainToolkit = (*SWEToolkit)(nil)

func (t *SWEToolkit) AllowedTools() []string {
	return []string{"read_file", "search_text", "edit_file", "run_tests", "git_diff"}
}

func (t *SWEToolkit) VerifyCommands(stack string) [][]string {
	switch strings.ToLower(strings.TrimSpace(stack)) {
	case "python", "py":
		return [][]string{{"pytest", "-q"}}
	case "go", "golang":
		return [][]string{{"go", "test", "-count=1", "./..."}}
	case "node-playwright", "node", "typescript", "ts":
		return [][]string{
			{"npm", "test"},
			{"npx", "playwright", "test"},
		}
	default:
		return nil
	}
}

func (t *SWEToolkit) SharedImages() []SharedImageSpec {
	return SharedSWEImages()
}

// ClassifySWEFailure assigns a canonical 4-class failure tag using priority ordering.
func ClassifySWEFailure(req EvalRequest) FailureCategory {
	if req.Passed {
		return FailureNone
	}
	if req.InfraError {
		return FailureInfraNoise
	}
	if req.IntentMismatch {
		return FailureIntentGap
	}
	if req.ToolErrorCount > 0 {
		return FailureToolFriction
	}
	return FailureModelReasoning
}

// SWEFrictionEvaluator records friction metrics and attributes SWE trial outcomes.
type SWEFrictionEvaluator struct{}

var _ DomainEvaluator = (*SWEFrictionEvaluator)(nil)

func (e *SWEFrictionEvaluator) Evaluate(ctx context.Context, req EvalRequest) (EvalOutcome, error) {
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
	if !attr.ValidForFormalComparison() {
		status += " [excluded from formal A/B]"
	}

	return EvalOutcome{
		Attribution: attr,
		Summary:     fmt.Sprintf("task=%s recipe=%s %s", req.TaskID, req.RecipeID, status),
	}, nil
}

// RuleBasedUserSimulator answers clarification questions deterministically from HiddenGroundTruthSpec.
type RuleBasedUserSimulator struct{}

var _ UserSimulator = (*RuleBasedUserSimulator)(nil)

func (s *RuleBasedUserSimulator) Answer(ctx context.Context, truth HiddenGroundTruthSpec, q ClarificationQuestion) (ClarificationAnswer, error) {
	if err := ctx.Err(); err != nil {
		return ClarificationAnswer{}, err
	}

	if exact, ok := truth.HiddenRules[q.ID]; ok && strings.TrimSpace(exact) != "" {
		return ClarificationAnswer{
			QuestionID:     q.ID,
			ChosenBehavior: strings.TrimSpace(exact),
			Notes:          strings.Join(truth.AcceptanceNotes, "; "),
			Source:         "user_simulator",
		}, nil
	}

	haystack := strings.ToLower(q.Prompt)
	for _, ce := range q.CounterExamples {
		haystack += " " + strings.ToLower(ce.ID+" "+ce.InputCase+" "+ce.ExpectedBehavior+" "+ce.AlternativeBehavior)
	}

	var matched []string
	for key, rule := range truth.HiddenRules {
		cleanKey := strings.ToLower(strings.TrimSpace(strings.TrimPrefix(strings.TrimPrefix(key, "amb-"), "ce-")))
		if cleanKey != "" && strings.Contains(haystack, cleanKey) {
			trimmedRule := strings.TrimSpace(rule)
			if trimmedRule != "" {
				matched = append(matched, trimmedRule)
			}
		}
	}

	if len(matched) == 0 {
		if len(truth.AcceptanceNotes) > 0 {
			matched = append(matched, truth.AcceptanceNotes...)
		} else {
			matched = append(matched, "Prefer strict explicit validation and backward-compatible defaults")
		}
	}

	return ClarificationAnswer{
		QuestionID:     q.ID,
		ChosenBehavior: strings.Join(matched, "; "),
		Notes:          strings.Join(truth.AcceptanceNotes, "; "),
		Source:         "user_simulator",
	}, nil
}
