package agentloop

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// ErrAwaitingHumanSignal indicates that S1 SpecCompiler detected an unresolved high-severity ambiguity
// requiring Mode B human sign-off before any code edit may proceed.
var ErrAwaitingHumanSignal = errors.New("awaiting Mode B human signal for high-severity specification ambiguity")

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
	Invariants         []string        `json:"invariants"`
	NonGoals           []string        `json:"non_goals"`
	AcceptanceCriteria []string        `json:"acceptance_criteria"`
	Ambiguities        []AmbiguityItem `json:"ambiguities"`
	HumanResolution    string          `json:"human_resolution,omitempty"`
}

// SpecInput supplies task problem context and optional Mode B human resolution to S1 SpecCompiler.
type SpecInput struct {
	RunID            string
	TaskID           string
	ProblemStatement string
	OwnedPaths       []string
	PublicTestCmd    []string
	Ambiguities      []AmbiguityItem
	HumanResolution  string
}

// CompileSpec writes `spec.json` into runDir and enforces the S1 anti-sycophancy gate:
// any unresolved `severity == "high"` ambiguity suspends execution with ErrAwaitingHumanSignal.
func CompileSpec(in SpecInput, runDir string, st store.Store) (*ProblemSpec, error) {
	invariants := []string{
		"Modify only files within owned_paths.",
		"Preserve all existing public and regression test assertions.",
	}
	if len(in.OwnedPaths) > 0 {
		invariants = append(invariants, "Owned write scope: "+strings.Join(in.OwnedPaths, ", "))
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

	spec := &ProblemSpec{
		SchemaVersion:      "auto-research.problem-spec/v0.4",
		TaskID:             in.TaskID,
		RunID:              in.RunID,
		Invariants:         invariants,
		NonGoals:           []string{"Unrelated refactoring outside owned_paths", "Modifying test harness or hidden evaluation scripts"},
		AcceptanceCriteria: criteria,
		Ambiguities:        ambiguities,
		HumanResolution:    strings.TrimSpace(in.HumanResolution),
	}

	if runDir != "" {
		if err := os.MkdirAll(runDir, 0o755); err != nil {
			return nil, err
		}
		raw, err := json.MarshalIndent(spec, "", "  ")
		if err != nil {
			return nil, err
		}
		if err := os.WriteFile(filepath.Join(runDir, "spec.json"), append(raw, '\n'), 0o644); err != nil {
			return nil, err
		}
	}

	if spec.HumanResolution == "" {
		for _, amb := range spec.Ambiguities {
			if strings.EqualFold(strings.TrimSpace(amb.Severity), "high") {
				if st != nil {
					_, _ = st.AppendEvent(in.RunID, "awaiting_human_signal", map[string]any{
						"ambiguity_id": amb.ID,
						"severity":     "high",
						"question":     amb.Question,
					})
				}
				return spec, fmt.Errorf("%w: [%s] %s", ErrAwaitingHumanSignal, amb.ID, amb.Question)
			}
		}
	}

	if st != nil {
		_, _ = st.AppendEvent(in.RunID, "spec_compiled", map[string]any{
			"task_id":          in.TaskID,
			"ambiguity_count":  len(spec.Ambiguities),
			"human_resolution": spec.HumanResolution != "",
		})
	}
	return spec, nil
}
