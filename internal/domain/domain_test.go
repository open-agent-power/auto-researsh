package domain

import (
	"context"
	"testing"
)

type mockSciPack struct{}

func (m *mockSciPack) Meta() PackMeta {
	return PackMeta{
		ID:                 "materials-demo",
		Name:               "Materials Simulation Pack",
		Version:            "0.1.0",
		SupportedLanguages: []string{"python"},
	}
}
func (m *mockSciPack) Clarifier() IntentClarifier { return nil }
func (m *mockSciPack) Toolkit() DomainToolkit     { return nil }
func (m *mockSciPack) Evaluator() DomainEvaluator { return nil }

func TestRegistryAndPluggableSecondDomain(t *testing.T) {
	reg := NewRegistry()

	if err := reg.Register(nil); err == nil {
		t.Fatal("expected error registering nil pack")
	}

	swe := NewSWEPack()
	if err := reg.Register(swe); err != nil {
		t.Fatalf("register swe: %v", err)
	}
	if err := reg.Register(swe); err == nil {
		t.Fatal("expected duplicate registration error")
	}

	if err := reg.Register(&mockSciPack{}); err != nil {
		t.Fatalf("register materials-demo: %v", err)
	}

	got, ok := reg.Get(SWEPackID)
	if !ok || got.Meta().ID != SWEPackID {
		t.Fatalf("expected swe pack lookup to succeed, got ok=%v", ok)
	}

	list := reg.List()
	if len(list) != 2 {
		t.Fatalf("expected 2 packs, got %d", len(list))
	}
	if list[0].ID != "materials-demo" || list[1].ID != "swe" {
		t.Fatalf("expected sorted pack IDs [materials-demo swe], got [%s %s]", list[0].ID, list[1].ID)
	}
}

func TestSWEPackMetaAndSharedImages(t *testing.T) {
	swe := NewSWEPack()
	meta := swe.Meta()
	if meta.ID != SWEPackID {
		t.Fatalf("unexpected ID: %s", meta.ID)
	}

	imgs := swe.Toolkit().SharedImages()
	if len(imgs) != 3 {
		t.Fatalf("expected exactly 3 shared docker base images, got %d", len(imgs))
	}
	stacks := make(map[string]bool, 3)
	for _, img := range imgs {
		stacks[img.Stack] = true
		if !img.NetworkDisabled {
			t.Fatalf("expected NetworkDisabled=true for shared image %s", img.Stack)
		}
		cmds := swe.Toolkit().VerifyCommands(img.Stack)
		if len(cmds) == 0 {
			t.Fatalf("expected non-empty verify commands for stack %s", img.Stack)
		}
	}
	for _, want := range []string{"python", "go", "node-playwright"} {
		if !stacks[want] {
			t.Fatalf("missing shared base image stack %q", want)
		}
	}
}

func TestSWECounterExampleClarificationAndUserSimulator(t *testing.T) {
	ctx := context.Background()
	swe := NewSWEPack()
	clarifier := swe.Clarifier()

	proposal, err := clarifier.Propose(ctx, ClarificationRequest{
		TaskID:             "SWE-INTENT-01",
		RawPrompt:          "Add batch config parser for CLI flags",
		MaxCounterExamples: 10, // should cap strictly at 3
	})
	if err != nil {
		t.Fatalf("propose failed: %v", err)
	}
	if proposal.DraftSpec.Version != 1 {
		t.Fatalf("expected initial DeltaSpec version 1, got %d", proposal.DraftSpec.Version)
	}
	if len(proposal.Questions) != 1 {
		t.Fatalf("expected 1 focused clarification question, got %d", len(proposal.Questions))
	}
	ceCount := len(proposal.Questions[0].CounterExamples)
	if ceCount < 1 || ceCount > 3 {
		t.Fatalf("expected 1..3 counter examples, got %d", ceCount)
	}
	if len(proposal.DraftSpec.OpenAmbiguities) == 0 {
		t.Fatal("expected open ambiguities to be captured in draft DeltaSpec")
	}

	sim := &RuleBasedUserSimulator{}
	truth := HiddenGroundTruthSpec{
		TaskID: "SWE-INTENT-01",
		HiddenRules: map[string]string{
			"boundary":        "Reject empty config files with exit code 2",
			"error-handling":  "Return structured error on invalid flag combinations",
			"backward-compat": "Keep legacy --config path alias working",
		},
		AcceptanceNotes: []string{"CLI exits 2 on invalid config and passes existing flag tests"},
	}

	ans, err := sim.Answer(ctx, truth, proposal.Questions[0])
	if err != nil {
		t.Fatalf("user simulator failed: %v", err)
	}
	if ans.Source != "user_simulator" {
		t.Fatalf("expected user_simulator source, got %q", ans.Source)
	}

	nextSpec, err := clarifier.ApplyAnswers(ctx, proposal.DraftSpec, []ClarificationAnswer{ans})
	if err != nil {
		t.Fatalf("apply answers failed: %v", err)
	}
	if nextSpec.Version != 2 {
		t.Fatalf("expected DeltaSpec version 2, got %d", nextSpec.Version)
	}
	if len(nextSpec.OpenAmbiguities) != 0 {
		t.Fatalf("expected all open ambiguities resolved, remaining: %d", len(nextSpec.OpenAmbiguities))
	}
	if len(nextSpec.History) != 1 {
		t.Fatalf("expected 1 delta history entry, got %d", len(nextSpec.History))
	}
	// Verify original draft remained immutable.
	if len(proposal.DraftSpec.OpenAmbiguities) == 0 || proposal.DraftSpec.Version != 1 {
		t.Fatal("expected original draft spec to remain immutable")
	}
}

func TestSWEFailureTaxonomyAndFormalComparisonFilter(t *testing.T) {
	ctx := context.Background()
	eval := NewSWEPack().Evaluator()

	cases := []struct {
		name           string
		req            EvalRequest
		wantCat        FailureCategory
		wantFormalIncl bool
	}{
		{
			name: "clean_pass",
			req: EvalRequest{
				RunID: "r1", TaskID: "t1", RecipeID: "R-SWE-01",
				Passed: true, ClarificationRounds: 1, ReworkRounds: 0, IntentHitRate: 1.0, HumanCalibrated: true,
			},
			wantCat:        FailureNone,
			wantFormalIncl: true,
		},
		{
			name: "fallback_pass_excluded",
			req: EvalRequest{
				RunID: "r2", TaskID: "t2", RecipeID: "R-SWE-01",
				Passed: true, FallbackTriggered: true, FallbackModel: "gemini-2.5-pro", IntentHitRate: 1.0,
			},
			wantCat:        FailureNone,
			wantFormalIncl: false,
		},
		{
			name: "infra_noise_excluded",
			req: EvalRequest{
				RunID: "r3", TaskID: "t3", RecipeID: "R-SWE-01",
				Passed: false, InfraError: true, IntentMismatch: true, ToolErrorCount: 3, IntentHitRate: 0.5,
			},
			wantCat:        FailureInfraNoise,
			wantFormalIncl: false,
		},
		{
			name: "intent_gap",
			req: EvalRequest{
				RunID: "r4", TaskID: "t4", RecipeID: "R-SWE-01",
				Passed: false, IntentMismatch: true, ReworkRounds: 2, IntentHitRate: 0.4,
			},
			wantCat:        FailureIntentGap,
			wantFormalIncl: true,
		},
		{
			name: "tool_friction",
			req: EvalRequest{
				RunID: "r5", TaskID: "t5", RecipeID: "R-SWE-01",
				Passed: false, ToolErrorCount: 2, IntentHitRate: 0.8,
			},
			wantCat:        FailureToolFriction,
			wantFormalIncl: true,
		},
		{
			name: "model_reasoning",
			req: EvalRequest{
				RunID: "r6", TaskID: "t6", RecipeID: "R-SWE-01",
				Passed: false, IntentHitRate: 0.9,
			},
			wantCat:        FailureModelReasoning,
			wantFormalIncl: true,
		},
	}

	var all []TrialAttribution
	for _, tc := range cases {
		out, err := eval.Evaluate(ctx, tc.req)
		if err != nil {
			t.Fatalf("%s: evaluate failed: %v", tc.name, err)
		}
		if out.Attribution.FailureCategory != tc.wantCat {
			t.Fatalf("%s: want category %q, got %q", tc.name, tc.wantCat, out.Attribution.FailureCategory)
		}
		if !out.Attribution.FailureCategory.IsValid() {
			t.Fatalf("%s: invalid failure category %q", tc.name, out.Attribution.FailureCategory)
		}
		if out.Attribution.ValidForFormalComparison() != tc.wantFormalIncl {
			t.Fatalf("%s: want ValidForFormalComparison=%v, got %v", tc.name, tc.wantFormalIncl, out.Attribution.ValidForFormalComparison())
		}
		all = append(all, out.Attribution)
	}

	included, excluded := FilterFormalTrials(all)
	if len(included) != 4 || len(excluded) != 2 {
		t.Fatalf("expected 4 included and 2 excluded formal trials, got %d included / %d excluded", len(included), len(excluded))
	}

	// Verify invalid friction bounds fail cleanly.
	if _, err := eval.Evaluate(ctx, EvalRequest{RunID: "bad", TaskID: "t", IntentHitRate: 1.5}); err == nil {
		t.Fatal("expected error for intent_hit_rate > 1")
	}
	if _, err := eval.Evaluate(ctx, EvalRequest{RunID: "bad2", TaskID: "t", ReworkRounds: -1}); err == nil {
		t.Fatal("expected error for negative rework_rounds")
	}
}
