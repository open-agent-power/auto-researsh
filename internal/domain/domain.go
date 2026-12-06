// Package domain defines the thin, domain-agnostic DomainPack plugin contract
// that keeps the Go execution and blind-judge chassis decoupled from SWE-specific assumptions.
package domain

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
)

const DefaultDeltaSpecSchema = "auto-research.delta-spec/v0.1"

// SharedImageSpec describes one pre-built Docker base image shared across tasks in a stack.
type SharedImageSpec struct {
	Stack           string `json:"stack"`
	ImageRef        string `json:"image_ref"`
	Purpose         string `json:"purpose"`
	NetworkDisabled bool   `json:"network_disabled"`
}

// PackMeta describes a registered DomainPack plugin.
type PackMeta struct {
	ID                 string            `json:"id"`
	Name               string            `json:"name"`
	Version            string            `json:"version"`
	SupportedLanguages []string          `json:"supported_languages"`
	SharedDockerImages []SharedImageSpec `json:"shared_docker_images"`
}

// Ambiguity marks an underspecified or risky assumption detected before execution.
type Ambiguity struct {
	ID       string `json:"id"`
	Severity string `json:"severity"` // "low" | "medium" | "high"
	Summary  string `json:"summary"`
	Question string `json:"question"`
}

// CounterExample contrasts two plausible interpretations on a concrete edge case.
type CounterExample struct {
	ID                  string `json:"id"`
	InputCase           string `json:"input_case"`
	ExpectedBehavior    string `json:"expected_behavior"`
	AlternativeBehavior string `json:"alternative_behavior"`
}

// ClarificationQuestion probes user intent with 1-3 concrete counter-examples.
type ClarificationQuestion struct {
	ID              string           `json:"id"`
	Prompt          string           `json:"prompt"`
	CounterExamples []CounterExample `json:"counter_examples,omitempty"`
}

// ClarificationAnswer records a human or UserSimulator decision on a probe.
type ClarificationAnswer struct {
	QuestionID     string `json:"question_id"`
	ChosenBehavior string `json:"chosen_behavior"`
	Notes          string `json:"notes,omitempty"`
	Source         string `json:"source"` // "human" | "user_simulator"
}

// SpecDelta captures one incremental change applied to a DeltaSpec.
type SpecDelta struct {
	Reason               string   `json:"reason"`
	AddInvariants        []string `json:"add_invariants,omitempty"`
	AddNonGoals          []string `json:"add_non_goals,omitempty"`
	AddAcceptance        []string `json:"add_acceptance,omitempty"`
	ResolvedAmbiguityIDs []string `json:"resolved_ambiguity_ids,omitempty"`
}

// DeltaSpec models an incrementally refined living specification.
type DeltaSpec struct {
	SchemaVersion      string      `json:"schema_version"`
	TaskID             string      `json:"task_id"`
	Version            int         `json:"version"`
	Goal               string      `json:"goal"`
	Invariants         []string    `json:"invariants,omitempty"`
	NonGoals           []string    `json:"non_goals,omitempty"`
	AcceptanceCriteria []string    `json:"acceptance_criteria,omitempty"`
	OpenAmbiguities    []Ambiguity `json:"open_ambiguities,omitempty"`
	History            []SpecDelta `json:"history,omitempty"`
}

// Clone returns a deep copy of DeltaSpec so callers cannot mutate prior versions.
func (s DeltaSpec) Clone() DeltaSpec {
	out := s
	if strings.TrimSpace(out.SchemaVersion) == "" {
		out.SchemaVersion = DefaultDeltaSpecSchema
	}
	out.Invariants = append([]string(nil), s.Invariants...)
	out.NonGoals = append([]string(nil), s.NonGoals...)
	out.AcceptanceCriteria = append([]string(nil), s.AcceptanceCriteria...)
	out.OpenAmbiguities = append([]Ambiguity(nil), s.OpenAmbiguities...)
	if len(s.History) > 0 {
		out.History = make([]SpecDelta, len(s.History))
		for i, h := range s.History {
			out.History[i] = SpecDelta{
				Reason:               h.Reason,
				AddInvariants:        append([]string(nil), h.AddInvariants...),
				AddNonGoals:          append([]string(nil), h.AddNonGoals...),
				AddAcceptance:        append([]string(nil), h.AddAcceptance...),
				ResolvedAmbiguityIDs: append([]string(nil), h.ResolvedAmbiguityIDs...),
			}
		}
	}
	return out
}

// ApplyDelta returns a new DeltaSpec with Version incremented and changes appended immutably.
func (s DeltaSpec) ApplyDelta(delta SpecDelta) (DeltaSpec, error) {
	reason := strings.TrimSpace(delta.Reason)
	if reason == "" {
		return DeltaSpec{}, errors.New("delta reason is required")
	}

	next := s.Clone()
	if next.Version < 0 {
		next.Version = 0
	}
	next.Version++
	next.Invariants = appendUniqueTrimmed(next.Invariants, delta.AddInvariants)
	next.NonGoals = appendUniqueTrimmed(next.NonGoals, delta.AddNonGoals)
	next.AcceptanceCriteria = appendUniqueTrimmed(next.AcceptanceCriteria, delta.AddAcceptance)

	if len(delta.ResolvedAmbiguityIDs) > 0 && len(next.OpenAmbiguities) > 0 {
		resolved := make(map[string]bool, len(delta.ResolvedAmbiguityIDs))
		for _, id := range delta.ResolvedAmbiguityIDs {
			trimmed := strings.TrimSpace(id)
			if trimmed != "" {
				resolved[trimmed] = true
			}
		}
		remaining := make([]Ambiguity, 0, len(next.OpenAmbiguities))
		for _, amb := range next.OpenAmbiguities {
			if !resolved[strings.TrimSpace(amb.ID)] {
				remaining = append(remaining, amb)
			}
		}
		next.OpenAmbiguities = remaining
	}

	recorded := SpecDelta{
		Reason:               reason,
		AddInvariants:        appendUniqueTrimmed(nil, delta.AddInvariants),
		AddNonGoals:          appendUniqueTrimmed(nil, delta.AddNonGoals),
		AddAcceptance:        appendUniqueTrimmed(nil, delta.AddAcceptance),
		ResolvedAmbiguityIDs: appendUniqueTrimmed(nil, delta.ResolvedAmbiguityIDs),
	}
	next.History = append(next.History, recorded)
	return next, nil
}

func appendUniqueTrimmed(existing, additions []string) []string {
	if len(existing) == 0 && len(additions) == 0 {
		return nil
	}
	seen := make(map[string]bool, len(existing)+len(additions))
	out := make([]string, 0, len(existing)+len(additions))
	for _, item := range existing {
		trimmed := strings.TrimSpace(item)
		if trimmed != "" && !seen[trimmed] {
			seen[trimmed] = true
			out = append(out, trimmed)
		}
	}
	for _, item := range additions {
		trimmed := strings.TrimSpace(item)
		if trimmed != "" && !seen[trimmed] {
			seen[trimmed] = true
			out = append(out, trimmed)
		}
	}
	return out
}

// ClarificationRequest supplies an initial or ongoing prompt for counter-example probing.
type ClarificationRequest struct {
	TaskID             string     `json:"task_id"`
	RawPrompt          string     `json:"raw_prompt"`
	CurrentSpec        *DeltaSpec `json:"current_spec,omitempty"`
	MaxCounterExamples int        `json:"max_counter_examples,omitempty"`
}

// ClarificationProposal contains the updated draft DeltaSpec and focused probe questions.
type ClarificationProposal struct {
	DraftSpec DeltaSpec               `json:"draft_spec"`
	Questions []ClarificationQuestion `json:"questions"`
}

// IntentClarifier turns vague domain goals into a testable DeltaSpec via focused counter-examples.
type IntentClarifier interface {
	Propose(ctx context.Context, req ClarificationRequest) (ClarificationProposal, error)
	ApplyAnswers(ctx context.Context, spec DeltaSpec, answers []ClarificationAnswer) (DeltaSpec, error)
}

// HiddenGroundTruthSpec lives on the evaluation side only and backs automated UserSimulator answers.
type HiddenGroundTruthSpec struct {
	TaskID          string            `json:"task_id"`
	HiddenRules     map[string]string `json:"hidden_rules"`
	AcceptanceNotes []string          `json:"acceptance_notes,omitempty"`
}

// UserSimulator models an automated exam-side stakeholder holding hidden ground-truth requirements.
type UserSimulator interface {
	Answer(ctx context.Context, truth HiddenGroundTruthSpec, q ClarificationQuestion) (ClarificationAnswer, error)
}

// FrictionRecord quantifies alignment overhead and human-experience friction for a run.
type FrictionRecord struct {
	RunID               string   `json:"run_id"`
	TaskID              string   `json:"task_id"`
	ClarificationRounds int      `json:"clarification_rounds"`
	ReworkRounds        int      `json:"rework_rounds"`
	IntentHitRate       float64  `json:"intent_hit_rate"`
	HumanCalibrated     bool     `json:"human_calibrated"`
	ReviewerNotes       []string `json:"reviewer_notes,omitempty"`
}

// Validate checks bounds on FrictionRecord fields.
func (f FrictionRecord) Validate() error {
	if f.ClarificationRounds < 0 {
		return fmt.Errorf("clarification_rounds must be >= 0, got %d", f.ClarificationRounds)
	}
	if f.ReworkRounds < 0 {
		return fmt.Errorf("rework_rounds must be >= 0, got %d", f.ReworkRounds)
	}
	if f.IntentHitRate < 0 || f.IntentHitRate > 1 {
		return fmt.Errorf("intent_hit_rate must be within [0, 1], got %v", f.IntentHitRate)
	}
	return nil
}

// FailureCategory classifies failed trials into 4 primary root-cause buckets for directed evolution.
type FailureCategory string

const (
	FailureNone           FailureCategory = ""
	FailureIntentGap      FailureCategory = "intent_gap"
	FailureToolFriction   FailureCategory = "tool_friction"
	FailureModelReasoning FailureCategory = "model_reasoning"
	FailureInfraNoise     FailureCategory = "infra_noise"
)

// IsValid reports whether c is empty (passed) or one of the 4 canonical failure categories.
func (c FailureCategory) IsValid() bool {
	switch c {
	case FailureNone, FailureIntentGap, FailureToolFriction, FailureModelReasoning, FailureInfraNoise:
		return true
	default:
		return false
	}
}

// TrialAttribution records outcome attribution and whether a run is eligible for formal A/B comparison.
type TrialAttribution struct {
	RunID             string          `json:"run_id"`
	TaskID            string          `json:"task_id"`
	RecipeID          string          `json:"recipe_id"`
	Passed            bool            `json:"passed"`
	FallbackTriggered bool            `json:"fallback_triggered"`
	FallbackModel     string          `json:"fallback_model,omitempty"`
	FailureCategory   FailureCategory `json:"failure_category,omitempty"`
	Friction          *FrictionRecord `json:"friction,omitempty"`
}

// ValidForFormalComparison excludes fallback-switched and infra-noise trials from formal A/B stats.
func (t TrialAttribution) ValidForFormalComparison() bool {
	return !t.FallbackTriggered && t.FailureCategory != FailureInfraNoise
}

// FilterFormalTrials partitions trials into formal comparison vs excluded contaminated samples.
func FilterFormalTrials(trials []TrialAttribution) (included []TrialAttribution, excluded []TrialAttribution) {
	for _, t := range trials {
		if t.ValidForFormalComparison() {
			included = append(included, t)
		} else {
			excluded = append(excluded, t)
		}
	}
	return included, excluded
}

// DomainToolkit declares sandboxed tools, stateless verification commands, and shared Docker images.
type DomainToolkit interface {
	AllowedTools() []string
	VerifyCommands(stack string) [][]string
	SharedImages() []SharedImageSpec
}

// EvalRequest passes post-execution trial signals to a DomainEvaluator.
type EvalRequest struct {
	RunID               string   `json:"run_id"`
	TaskID              string   `json:"task_id"`
	RecipeID            string   `json:"recipe_id"`
	Passed              bool     `json:"passed"`
	FallbackTriggered   bool     `json:"fallback_triggered"`
	FallbackModel       string   `json:"fallback_model,omitempty"`
	InfraError          bool     `json:"infra_error"`
	ToolErrorCount      int      `json:"tool_error_count"`
	IntentMismatch      bool     `json:"intent_mismatch"`
	ClarificationRounds int      `json:"clarification_rounds"`
	ReworkRounds        int      `json:"rework_rounds"`
	IntentHitRate       float64  `json:"intent_hit_rate"`
	HumanCalibrated     bool     `json:"human_calibrated"`
	ReviewerNotes       []string `json:"reviewer_notes,omitempty"`
}

// EvalOutcome returns domain attribution and a concise human-readable summary.
type EvalOutcome struct {
	Attribution TrialAttribution `json:"attribution"`
	Summary     string           `json:"summary"`
}

// DomainEvaluator scores and attributes run outcomes for evolution feedback.
type DomainEvaluator interface {
	Evaluate(ctx context.Context, req EvalRequest) (EvalOutcome, error)
}

// DomainPack is the 3-slot plugin interface implemented per domain (SWE first, Materials/Bio next).
type DomainPack interface {
	Meta() PackMeta
	Clarifier() IntentClarifier
	Toolkit() DomainToolkit
	Evaluator() DomainEvaluator
}

// Registry stores registered DomainPacks in a concurrency-safe lookup table.
type Registry struct {
	mu    sync.RWMutex
	packs map[string]DomainPack
}

// NewRegistry initializes an empty DomainPack registry.
func NewRegistry() *Registry {
	return &Registry{packs: make(map[string]DomainPack)}
}

// Register validates and registers a DomainPack under its Meta().ID.
func (r *Registry) Register(pack DomainPack) error {
	if pack == nil {
		return errors.New("domain pack cannot be nil")
	}
	id := strings.TrimSpace(pack.Meta().ID)
	if id == "" {
		return errors.New("domain pack meta ID is required")
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if _, exists := r.packs[id]; exists {
		return fmt.Errorf("domain pack %q already registered", id)
	}
	r.packs[id] = pack
	return nil
}

// Get retrieves a registered DomainPack by ID.
func (r *Registry) Get(id string) (DomainPack, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	p, ok := r.packs[strings.TrimSpace(id)]
	return p, ok
}

// List returns sorted metadata for all registered DomainPacks.
func (r *Registry) List() []PackMeta {
	r.mu.RLock()
	defer r.mu.RUnlock()
	metas := make([]PackMeta, 0, len(r.packs))
	for _, p := range r.packs {
		metas = append(metas, p.Meta())
	}
	sort.Slice(metas, func(i, j int) bool {
		return metas[i].ID < metas[j].ID
	})
	return metas
}
