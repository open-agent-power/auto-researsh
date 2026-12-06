package domain

import (
	"context"
	"testing"
)

func TestSciPackRegistryClarifierToolkitAndEvaluator(t *testing.T) {
	ctx := context.Background()
	reg := NewRegistry()
	if err := reg.Register(NewSWEPack()); err != nil {
		t.Fatalf("register swe: %v", err)
	}
	sci := NewSciPack()
	if err := reg.Register(sci); err != nil {
		t.Fatalf("register sci: %v", err)
	}
	list := reg.List()
	if len(list) != 2 || list[0].ID != SciPackID || list[1].ID != SWEPackID {
		t.Fatalf("unexpected registered packs: %+v", list)
	}

	if imgs := sci.Toolkit().SharedImages(); len(imgs) != 1 || imgs[0].Stack != "python" || !imgs[0].NetworkDisabled {
		t.Fatalf("unexpected SciToolkit shared images: %+v", imgs)
	}
	if cmds := sci.Toolkit().VerifyCommands("python"); len(cmds) == 0 {
		t.Fatalf("expected non-empty verify commands for python")
	}

	prop, err := sci.Clarifier().Propose(ctx, ClarificationRequest{
		TaskID:             "SCI-ARRHENIUS-01",
		RawPrompt:          "Implement Arrhenius reaction rate calculation.",
		MaxCounterExamples: 3,
	})
	if err != nil {
		t.Fatalf("SciClarifier.Propose failed: %v", err)
	}
	if len(prop.Questions) != 1 || prop.Questions[0].ID != "sci-clarify-boundary-v1" || len(prop.Questions[0].CounterExamples) == 0 {
		t.Fatalf("unexpected sci clarification question: %+v", prop.Questions)
	}

	sim := &RuleBasedUserSimulator{}
	truth := HiddenGroundTruthSpec{
		TaskID: "SCI-ARRHENIUS-01",
		HiddenRules: map[string]string{
			"sci-units-tolerance":    "Raise ValueError for temperature_k <= 0; use exact gas constant R=8.314462618",
			"sci-conservation-bounds": "Rate is strictly positive for physical parameters",
		},
		AcceptanceNotes: []string{"Preserve float64 accuracy within rtol=1e-9"},
	}
	ans, err := sim.Answer(ctx, truth, prop.Questions[0])
	if err != nil {
		t.Fatalf("RuleBasedUserSimulator.Answer failed: %v", err)
	}
	nextSpec, err := sci.Clarifier().ApplyAnswers(ctx, prop.DraftSpec, []ClarificationAnswer{ans})
	if err != nil {
		t.Fatalf("ApplyAnswers failed: %v", err)
	}
	if nextSpec.Version != 2 || len(nextSpec.OpenAmbiguities) != 0 {
		t.Fatalf("expected DeltaSpec v2 with 0 open ambiguities, got v%d open=%+v", nextSpec.Version, nextSpec.OpenAmbiguities)
	}

	out, err := sci.Evaluator().Evaluate(ctx, EvalRequest{
		RunID:               "sci-run-1",
		TaskID:              "SCI-ARRHENIUS-01",
		RecipeID:            "R-SCI-01-NUMERICAL-EXPERIMENT",
		Passed:              false,
		IntentMismatch:      true,
		ClarificationRounds: 0,
		IntentHitRate:       0.5,
	})
	if err != nil {
		t.Fatalf("SciEvaluator.Evaluate failed: %v", err)
	}
	if out.Attribution.FailureCategory != FailureIntentGap || !out.Attribution.ValidForFormalComparison() {
		t.Fatalf("unexpected SciEvaluator outcome: %+v", out)
	}
}
