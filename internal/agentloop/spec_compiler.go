package agentloop

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// ErrAwaitingHumanSignal indicates that S1 SpecCompiler detected an unresolved ambiguity
// meeting the recipe's halt threshold, requiring Mode B human or UserSimulator clarification
// before any code edit may proceed.
var ErrAwaitingHumanSignal = errors.New("awaiting Mode B human signal for high-severity specification ambiguity")

// ClarificationResponder answers 1-3 counter-example clarification probes during S1 spec compilation.
// Concrete wiring (interactive human prompt or exam-side UserSimulator) lives strictly in cmd/ or tests.
type ClarificationResponder func(ctx context.Context, q domain.ClarificationQuestion) ([]domain.ClarificationAnswer, error)

// ClarifyControls governs S1 counter-example probing and ambiguity halt tightness via Recipe.ExperimentalParams.
type ClarifyControls struct {
	Mode               string // "off" | "auto" (default) | "enforce"
	MaxCounterExamples int    // 1..3 (default 3)
	MaxClarifyRounds   int    // 0..5 (default 1 when unset)
	HaltSeverity       string // "high" (default) | "medium" | "low" | "none"
}

// AmbiguityItem describes an underspecified or conflicting requirement discovered during S1 spec compilation.
type AmbiguityItem struct {
	ID       string `json:"id"`
	Severity string `json:"severity"` // "low" | "medium" | "high"
	Question string `json:"question"`
}

// ProblemSpec represents the structured S1 specification artifact (`runs/<run_id>/spec.json`).
type ProblemSpec struct {
	SchemaVersion      string          `json:"schema_version"`
	TaskID             string          `json:"task_id"`
	RunID              string          `json:"run_id"`
	DeltaSpecVersion   int             `json:"delta_spec_version,omitempty"`
	Invariants         []string        `json:"invariants"`
	NonGoals           []string        `json:"non_goals"`
	AcceptanceCriteria []string        `json:"acceptance_criteria"`
	Ambiguities        []AmbiguityItem `json:"ambiguities"`
	HumanResolution    string          `json:"human_resolution,omitempty"`
}

// ClarificationArtifact records counter-example probes emitted into `runs/<run_id>/clarification_questions.json`.
type ClarificationArtifact struct {
	SchemaVersion       string                         `json:"schema_version"`
	RunID               string                         `json:"run_id"`
	TaskID              string                         `json:"task_id"`
	Mode                string                         `json:"mode"`
	HaltSeverity        string                         `json:"halt_severity"`
	ClarificationRounds int                            `json:"clarification_rounds"`
	Resolved            bool                           `json:"resolved"`
	Questions           []domain.ClarificationQuestion `json:"questions"`
}

// SpecCompilationResult bundles the compiled ProblemSpec, optional living DeltaSpec, and friction metadata.
type SpecCompilationResult struct {
	ProblemSpec         *ProblemSpec
	DeltaSpec           *domain.DeltaSpec
	Questions           []domain.ClarificationQuestion
	ClarificationRounds int
	HumanCalibrated     bool
}

// SpecInput supplies task problem context, DomainPack plugin hooks, and optional clarification answers to S1 SpecCompiler.
type SpecInput struct {
	RunID                string
	TaskID               string
	ProblemStatement     string
	OwnedPaths           []string
	PublicTestCmd        []string
	Ambiguities          []AmbiguityItem
	HumanResolution      string
	DomainPack           domain.DomainPack
	PriorDeltaSpec       *domain.DeltaSpec
	ClarificationAnswers []domain.ClarificationAnswer
	Responder            ClarificationResponder
	Controls             ClarifyControls
}

// CompileSpec writes `spec.json` (and optional `delta_spec.json` / `clarification_questions.json`) into runDir
// and enforces the S1 anti-sycophancy gate.
func CompileSpec(in SpecInput, runDir string, st store.Store) (*ProblemSpec, error) {
	out, err := CompileSpecWithContext(context.Background(), in, runDir, st)
	if out == nil {
		return nil, err
	}
	return out.ProblemSpec, err
}

// CompileSpecWithContext executes S1 specification compilation, runs DomainPack counter-example clarification
// when enabled by Recipe.ExperimentalParams, applies incremental DeltaSpec updates, and enforces halt gates.
func CompileSpecWithContext(ctx context.Context, in SpecInput, runDir string, st store.Store) (*SpecCompilationResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	ctrl := normalizeClarifyControls(in.Controls)

	invariants := []string{
		"Modify only files within owned_paths.",
		"Preserve all existing public and regression test assertions.",
	}
	if len(in.OwnedPaths) > 0 {
		invariants = append(invariants, "Owned write scope: "+strings.Join(in.OwnedPaths, ", "))
	}
	nonGoals := []string{
		"Unrelated refactoring outside owned_paths",
		"Modifying test harness or hidden evaluation scripts",
	}
	criteria := []string{"Target fix resolves reported defect without regressions."}
	if len(in.PublicTestCmd) > 0 {
		criteria = append(criteria, "Public verification command exits 0: "+strings.Join(in.PublicTestCmd, " "))
	}

	ambiguities := append([]AmbiguityItem(nil), in.Ambiguities...)
	if len(ambiguities) == 0 && strings.Contains(strings.ToUpper(in.ProblemStatement), "[AMBIGUOUS_HIGH:") {
		ambiguities = append(ambiguities, AmbiguityItem{
			ID:       "AMB-AUTO-1",
			Severity: "high",
			Question: strings.TrimSpace(in.ProblemStatement),
		})
	}

	var (
		activeDelta     *domain.DeltaSpec
		questions       []domain.ClarificationQuestion
		clarifyRounds   int
		humanCalibrated = strings.TrimSpace(in.HumanResolution) != ""
	)

	var clarifier domain.IntentClarifier
	if in.DomainPack != nil {
		clarifier = in.DomainPack.Clarifier()
	}

	shouldProbe := false
	if ctrl.Mode != "off" && clarifier != nil && strings.TrimSpace(in.ProblemStatement) != "" {
		switch ctrl.Mode {
		case "enforce":
			shouldProbe = true
		case "auto":
			shouldProbe = in.PriorDeltaSpec != nil ||
				len(in.ClarificationAnswers) > 0 ||
				in.Responder != nil ||
				strings.Contains(strings.ToUpper(in.ProblemStatement), "[AMBIGUOUS") ||
				strings.Contains(strings.ToUpper(in.ProblemStatement), "[CLARIFY")
		}
	}

	if shouldProbe {
		var (
			dSpec domain.DeltaSpec
			err   error
		)
		alreadyResolvedSpec := in.PriorDeltaSpec != nil &&
			len(in.PriorDeltaSpec.OpenAmbiguities) == 0 &&
			len(in.PriorDeltaSpec.History) > 0 &&
			(strings.TrimSpace(in.PriorDeltaSpec.Goal) == "" || strings.TrimSpace(in.PriorDeltaSpec.Goal) == strings.TrimSpace(in.ProblemStatement))

		if alreadyResolvedSpec && len(in.ClarificationAnswers) == 0 {
			// Prior DeltaSpec was already clarified for the same goal; preserve it idempotently without re-opening resolved probes.
			dSpec = in.PriorDeltaSpec.Clone()
		} else {
			proposal, propErr := clarifier.Propose(ctx, domain.ClarificationRequest{
				TaskID:             in.TaskID,
				RawPrompt:          in.ProblemStatement,
				CurrentSpec:        in.PriorDeltaSpec,
				MaxCounterExamples: ctrl.MaxCounterExamples,
			})
			if propErr != nil {
				return nil, fmt.Errorf("domain clarifier propose: %w", propErr)
			}
			dSpec = filterPreviouslyResolvedAmbiguities(proposal.DraftSpec, in.PriorDeltaSpec, in.ProblemStatement)
			questions = proposal.Questions

			initialAnswers := append([]domain.ClarificationAnswer(nil), in.ClarificationAnswers...)
			if len(initialAnswers) == 0 && strings.TrimSpace(in.HumanResolution) != "" && len(questions) > 0 {
				initialAnswers = append(initialAnswers, domain.ClarificationAnswer{
					QuestionID:     questions[0].ID,
					ChosenBehavior: strings.TrimSpace(in.HumanResolution),
					Source:         "human",
				})
			}
			if len(initialAnswers) > 0 {
				dSpec, err = clarifier.ApplyAnswers(ctx, dSpec, initialAnswers)
				if err != nil {
					return nil, fmt.Errorf("domain clarifier apply answers: %w", err)
				}
				clarifyRounds++
				if anyHumanAnswer(initialAnswers) {
					humanCalibrated = true
				}
				appendClarifyRoundEvent(st, in.RunID, clarifyRounds, initialAnswers, dSpec)
			}

			for clarifyRounds < ctrl.MaxClarifyRounds &&
				in.Responder != nil &&
				len(questions) > 0 &&
				hasBlockingDomainAmbiguity(dSpec.OpenAmbiguities, ctrl.HaltSeverity) {
				var roundAnswers []domain.ClarificationAnswer
				for _, q := range questions {
					ansList, rErr := in.Responder(ctx, q)
					if rErr != nil {
						return nil, fmt.Errorf("clarification responder error on %s: %w", q.ID, rErr)
					}
					roundAnswers = append(roundAnswers, ansList...)
				}
				if len(roundAnswers) == 0 {
					break
				}
				dSpec, err = clarifier.ApplyAnswers(ctx, dSpec, roundAnswers)
				if err != nil {
					return nil, fmt.Errorf("domain clarifier apply responder answers: %w", err)
				}
				clarifyRounds++
				if anyHumanAnswer(roundAnswers) {
					humanCalibrated = true
				}
				appendClarifyRoundEvent(st, in.RunID, clarifyRounds, roundAnswers, dSpec)
			}
		}
		activeDelta = &dSpec
	} else if in.PriorDeltaSpec != nil {
		cloned := in.PriorDeltaSpec.Clone()
		activeDelta = &cloned
	}

	if activeDelta != nil {
		for _, inv := range activeDelta.Invariants {
			invariants = appendUniqueCaseSensitive(invariants, inv)
		}
		for _, ng := range activeDelta.NonGoals {
			nonGoals = appendUniqueCaseSensitive(nonGoals, ng)
		}
		for _, ac := range activeDelta.AcceptanceCriteria {
			criteria = appendUniqueCaseSensitive(criteria, ac)
		}
		// Synchronize open domain ambiguities into ProblemSpec.Ambiguities.
		existingAmbIDs := make(map[string]bool, len(ambiguities))
		for _, a := range ambiguities {
			existingAmbIDs[a.ID] = true
		}
		for _, da := range activeDelta.OpenAmbiguities {
			if !existingAmbIDs[da.ID] {
				qText := strings.TrimSpace(da.Question)
				if qText == "" {
					qText = strings.TrimSpace(da.Summary)
				}
				ambiguities = append(ambiguities, AmbiguityItem{
					ID:       da.ID,
					Severity: da.Severity,
					Question: qText,
				})
				existingAmbIDs[da.ID] = true
			}
		}
	}

	spec := &ProblemSpec{
		SchemaVersion:      "auto-research.problem-spec/v0.4",
		TaskID:             in.TaskID,
		RunID:              in.RunID,
		Invariants:         invariants,
		NonGoals:           nonGoals,
		AcceptanceCriteria: criteria,
		Ambiguities:        ambiguities,
		HumanResolution:    strings.TrimSpace(in.HumanResolution),
	}
	if activeDelta != nil {
		spec.DeltaSpecVersion = activeDelta.Version
	}

	blockingAmb, isBlocked := findBlockingAmbiguity(spec, activeDelta, ctrl.HaltSeverity, shouldProbe)

	if runDir != "" {
		if err := os.MkdirAll(runDir, 0o755); err != nil {
			return nil, err
		}
		if activeDelta != nil {
			if err := writeSpecJSON(filepath.Join(runDir, "delta_spec.json"), activeDelta); err != nil {
				return nil, err
			}
		}
		if len(questions) > 0 {
			qArtifact := ClarificationArtifact{
				SchemaVersion:       "auto-research.clarification-questions/v0.1",
				RunID:               in.RunID,
				TaskID:              in.TaskID,
				Mode:                ctrl.Mode,
				HaltSeverity:        ctrl.HaltSeverity,
				ClarificationRounds: clarifyRounds,
				Resolved:            !isBlocked,
				Questions:           questions,
			}
			if err := writeSpecJSON(filepath.Join(runDir, "clarification_questions.json"), qArtifact); err != nil {
				return nil, err
			}
		}
		if err := writeSpecJSON(filepath.Join(runDir, "spec.json"), spec); err != nil {
			return nil, err
		}
	}

	out := &SpecCompilationResult{
		ProblemSpec:         spec,
		DeltaSpec:           activeDelta,
		Questions:           questions,
		ClarificationRounds: clarifyRounds,
		HumanCalibrated:     humanCalibrated,
	}

	if isBlocked {
		if st != nil {
			evPayload := map[string]any{
				"ambiguity_id": blockingAmb.ID,
				"severity":     strings.ToLower(strings.TrimSpace(blockingAmb.Severity)),
				"question":     blockingAmb.Question,
			}
			if activeDelta != nil {
				evPayload["delta_spec_version"] = activeDelta.Version
			}
			if len(questions) > 0 {
				evPayload["counter_example_count"] = countCounterExamples(questions)
			}
			_, _ = st.AppendEvent(in.RunID, "awaiting_human_signal", evPayload)
		}
		return out, fmt.Errorf("%w: [%s] %s", ErrAwaitingHumanSignal, blockingAmb.ID, blockingAmb.Question)
	}

	if st != nil {
		evPayload := map[string]any{
			"task_id":              in.TaskID,
			"ambiguity_count":      len(spec.Ambiguities),
			"human_resolution":     humanCalibrated,
			"clarification_rounds": clarifyRounds,
		}
		if activeDelta != nil {
			evPayload["delta_spec_version"] = activeDelta.Version
		}
		_, _ = st.AppendEvent(in.RunID, "spec_compiled", evPayload)
	}
	return out, nil
}

func normalizeClarifyControls(c ClarifyControls) ClarifyControls {
	out := c
	switch strings.ToLower(strings.TrimSpace(out.Mode)) {
	case "off", "auto", "enforce":
		out.Mode = strings.ToLower(strings.TrimSpace(out.Mode))
	default:
		out.Mode = "auto"
	}
	if out.MaxCounterExamples <= 0 || out.MaxCounterExamples > 3 {
		out.MaxCounterExamples = 3
	}
	if out.MaxClarifyRounds < 0 {
		out.MaxClarifyRounds = 0
	} else if out.MaxClarifyRounds == 0 && strings.TrimSpace(c.Mode) == "" {
		out.MaxClarifyRounds = 1
	} else if out.MaxClarifyRounds > 5 {
		out.MaxClarifyRounds = 5
	}
	switch strings.ToLower(strings.TrimSpace(out.HaltSeverity)) {
	case "high", "medium", "low", "none":
		out.HaltSeverity = strings.ToLower(strings.TrimSpace(out.HaltSeverity))
	default:
		out.HaltSeverity = "high"
	}
	return out
}

func severityRank(s string) int {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "high":
		return 3
	case "medium":
		return 2
	case "low":
		return 1
	case "none":
		return 99
	default:
		return 0
	}
}

func hasBlockingDomainAmbiguity(ambs []domain.Ambiguity, haltSeverity string) bool {
	threshold := severityRank(haltSeverity)
	for _, a := range ambs {
		if severityRank(a.Severity) >= threshold {
			return true
		}
	}
	return false
}

func findBlockingAmbiguity(spec *ProblemSpec, dSpec *domain.DeltaSpec, haltSeverity string, usedDomainClarifier bool) (AmbiguityItem, bool) {
	threshold := severityRank(haltSeverity)
	if threshold >= 99 {
		return AmbiguityItem{}, false
	}

	// Legacy SpecInput callers resolve explicit Ambiguities via HumanResolution string.
	if spec.HumanResolution != "" {
		if !usedDomainClarifier || dSpec == nil {
			return AmbiguityItem{}, false
		}
	}

	if usedDomainClarifier && dSpec != nil {
		for _, da := range dSpec.OpenAmbiguities {
			if severityRank(da.Severity) >= threshold {
				q := strings.TrimSpace(da.Question)
				if q == "" {
					q = strings.TrimSpace(da.Summary)
				}
				return AmbiguityItem{ID: da.ID, Severity: da.Severity, Question: q}, true
			}
		}
		// Check any caller-supplied explicit ambiguities not derived from DeltaSpec.
		if spec.HumanResolution == "" {
			domainIDs := make(map[string]bool, len(dSpec.OpenAmbiguities))
			for _, h := range dSpec.History {
				for _, rid := range h.ResolvedAmbiguityIDs {
					domainIDs[rid] = true
				}
			}
			for _, amb := range spec.Ambiguities {
				if !domainIDs[amb.ID] && strings.HasPrefix(amb.ID, "AMB-") && severityRank(amb.Severity) >= threshold {
					return amb, true
				}
			}
		}
		return AmbiguityItem{}, false
	}

	for _, amb := range spec.Ambiguities {
		if severityRank(amb.Severity) >= threshold {
			return amb, true
		}
	}
	return AmbiguityItem{}, false
}

func filterPreviouslyResolvedAmbiguities(draft domain.DeltaSpec, prior *domain.DeltaSpec, currentPrompt string) domain.DeltaSpec {
	if prior == nil || len(prior.History) == 0 {
		return draft
	}
	// If the prompt stayed the same as prior.Goal, do not re-open ambiguities already resolved in prior.History.
	if strings.TrimSpace(prior.Goal) != "" && strings.TrimSpace(prior.Goal) != strings.TrimSpace(currentPrompt) {
		return draft
	}
	resolved := make(map[string]bool)
	for _, h := range prior.History {
		for _, id := range h.ResolvedAmbiguityIDs {
			resolved[strings.TrimSpace(id)] = true
		}
	}
	if len(resolved) == 0 {
		return draft
	}
	var kept []domain.Ambiguity
	for _, amb := range draft.OpenAmbiguities {
		if !resolved[strings.TrimSpace(amb.ID)] {
			kept = append(kept, amb)
		}
	}
	draft.OpenAmbiguities = kept
	return draft
}

func anyHumanAnswer(answers []domain.ClarificationAnswer) bool {
	for _, a := range answers {
		if strings.EqualFold(strings.TrimSpace(a.Source), "human") {
			return true
		}
	}
	return false
}

func countCounterExamples(questions []domain.ClarificationQuestion) int {
	n := 0
	for _, q := range questions {
		n += len(q.CounterExamples)
	}
	return n
}

func appendClarifyRoundEvent(st store.Store, runID string, round int, answers []domain.ClarificationAnswer, spec domain.DeltaSpec) {
	if st == nil {
		return
	}
	sources := make([]string, 0, len(answers))
	qids := make([]string, 0, len(answers))
	for _, a := range answers {
		if s := strings.TrimSpace(a.Source); s != "" {
			sources = appendUniqueCaseSensitive(sources, s)
		}
		if q := strings.TrimSpace(a.QuestionID); q != "" {
			qids = appendUniqueCaseSensitive(qids, q)
		}
	}
	_, _ = st.AppendEvent(runID, "clarification_round", map[string]any{
		"round":                 round,
		"question_ids":          qids,
		"sources":               sources,
		"delta_spec_version":    spec.Version,
		"remaining_ambiguities": len(spec.OpenAmbiguities),
	})
}

func appendUniqueCaseSensitive(items []string, val string) []string {
	val = strings.TrimSpace(val)
	if val == "" {
		return items
	}
	for _, existing := range items {
		if existing == val {
			return items
		}
	}
	return append(items, val)
}

func writeSpecJSON(path string, v any) error {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(raw, '\n'), 0o644)
}
