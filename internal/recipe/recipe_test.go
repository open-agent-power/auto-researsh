package recipe

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
)

func sampleRecipePath(t *testing.T) string {
	t.Helper()
	p := filepath.Join("..", "..", "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json")
	if _, err := os.Stat(p); err != nil {
		t.Fatalf("sample recipe missing at %s: %v", p, err)
	}
	return p
}

func TestResolveRecipeDeterministicAndExclusiveWrite(t *testing.T) {
	srcPath := sampleRecipePath(t)
	src, err := LoadRecipe(srcPath)
	if err != nil {
		t.Fatalf("LoadRecipe failed: %v", err)
	}

	first, err := Resolve(src, ResolveOptions{DefaultModel: "qwen-plus-2025-07-14"})
	if err != nil {
		t.Fatalf("Resolve(first) failed: %v", err)
	}
	second, err := Resolve(src, ResolveOptions{DefaultModel: "qwen-plus-2025-07-14"})
	if err != nil {
		t.Fatalf("Resolve(second) failed: %v", err)
	}
	if first.RecipeContentSHA256 != second.RecipeContentSHA256 || len(first.RecipeContentSHA256) != 64 {
		t.Fatalf("unexpected recipe_content_sha256: %q vs %q", first.RecipeContentSHA256, second.RecipeContentSHA256)
	}

	tmp := t.TempDir()
	runA := filepath.Join(tmp, "run-01")
	runB := filepath.Join(tmp, "run-02")

	pathA, shaA, err := WriteResolved(runA, first, false)
	if err != nil {
		t.Fatalf("WriteResolved(run-01) failed: %v", err)
	}
	if len(shaA) != 64 {
		t.Fatalf("expected 64-char sha256, got %q", shaA)
	}

	// Refuse overwriting existing resolved_recipe.json when overwrite=false.
	if _, _, err := WriteResolved(runA, first, false); !errors.Is(err, os.ErrExist) {
		t.Fatalf("expected os.ErrExist on overwrite=false, got %v (path=%s)", err, pathA)
	}

	_, shaB, err := WriteResolved(runB, second, false)
	if err != nil {
		t.Fatalf("WriteResolved(run-02) failed: %v", err)
	}
	if shaA != shaB {
		t.Fatalf("expected byte-identical resolved_recipe.json hashes, got %s vs %s", shaA, shaB)
	}
}

func TestRejectsPromotionThresholdsAndInvalidInputs(t *testing.T) {
	raw, err := os.ReadFile(sampleRecipePath(t))
	if err != nil {
		t.Fatal(err)
	}
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}

	// 1. Embedded promotion_thresholds must fail.
	doc["promotion_thresholds"] = map[string]any{"min_gain": 0.1}
	badBytes, _ := json.Marshal(doc)
	if _, err := ParseRecipe(badBytes); !errors.Is(err, ErrForbiddenPromotionThresholds) {
		t.Fatalf("expected ErrForbiddenPromotionThresholds, got %v", err)
	}
	delete(doc, "promotion_thresholds")

	// 2. stage_skills > 2 must fail.
	skills := doc["stage_skills"].(map[string]any)
	skills["plan"] = []string{"s1", "s2", "s3"}
	badSkillsBytes, _ := json.Marshal(doc)
	if _, err := ParseRecipe(badSkillsBytes); !errors.Is(err, ErrInvalidRecipe) {
		t.Fatalf("expected ErrInvalidRecipe for >2 stage skills, got %v", err)
	}

	// 3. Valid recipe checks Resolve error cases.
	src, err := LoadRecipe(sampleRecipePath(t))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := Resolve(src, ResolveOptions{StageModelMap: map[string]string{"plan": "m1"}}); !errors.Is(err, ErrMissingStageModel) {
		t.Fatalf("expected ErrMissingStageModel, got %v", err)
	}
	if _, err := Resolve(src, ResolveOptions{
		DefaultModel:   "m1",
		ParamOverrides: map[string]any{"nonexistent_param": 42},
	}); !errors.Is(err, ErrUnknownParamOverride) {
		t.Fatalf("expected ErrUnknownParamOverride, got %v", err)
	}
	if _, err := Resolve(src, ResolveOptions{
		DefaultModel:   "m1",
		ParamOverrides: map[string]any{"task_granularity": "ultra"},
	}); !errors.Is(err, ErrInvalidRecipe) {
		t.Fatalf("expected ErrInvalidRecipe for invalid granularity, got %v", err)
	}
}

func TestCompileHarnessControlsStagePolicies(t *testing.T) {
	src, err := LoadRecipe(sampleRecipePath(t))
	if err != nil {
		t.Fatal(err)
	}
	resolved, err := Resolve(src, ResolveOptions{
		StageModelMap: map[string]string{
			"plan":          "gemini-3.5-flash",
			"build":         "qwen2.5-coder",
			"verify_repair": "qwen2.5-coder",
			"review":        "gemini-3.5-flash",
		},
		ParamOverrides: map[string]any{"task_granularity": "fine"},
	})
	if err != nil {
		t.Fatal(err)
	}

	planCtrl, err := CompileHarnessControls(resolved, "plan", t.TempDir(), "run-1", []string{"src/"}, []string{"pytest"})
	if err != nil {
		t.Fatalf("CompileHarnessControls(plan) failed: %v", err)
	}
	if planCtrl.ToolPolicy.AllowedTools[aci.ToolApplyEdit] || planCtrl.ToolPolicy.AllowedTools[aci.ToolRunShell] {
		t.Fatalf("plan stage must be read-only, got allowed=%+v", planCtrl.ToolPolicy.AllowedTools)
	}
	if planCtrl.ContextCompiler.MaxReadLines != 120 {
		t.Fatalf("expected fine granularity max_read_lines=120, got %d", planCtrl.ContextCompiler.MaxReadLines)
	}
	if planCtrl.ModelRouter.Model != "gemini-3.5-flash" {
		t.Fatalf("unexpected plan model: %q", planCtrl.ModelRouter.Model)
	}
	if planCtrl.StopGates.AllowTestModifications {
		t.Fatalf("expected AllowTestModifications=false when forbid_test_weakening=true")
	}

	vrCtrl, err := CompileHarnessControls(resolved, "verify_repair", t.TempDir(), "run-1", []string{"src/"}, []string{"pytest"})
	if err != nil {
		t.Fatalf("CompileHarnessControls(verify_repair) failed: %v", err)
	}
	if !vrCtrl.ToolPolicy.AllowedTools[aci.ToolApplyEdit] || !vrCtrl.ToolPolicy.AllowedTools[aci.ToolRunShell] {
		t.Fatalf("verify_repair stage must allow edit and shell, got %+v", vrCtrl.ToolPolicy.AllowedTools)
	}
	if vrCtrl.StopGates.MaxUnverifiedLines != 150 {
		t.Fatalf("expected max unverified lines 150, got %d", vrCtrl.StopGates.MaxUnverifiedLines)
	}
}

func TestExperimentalParamsHashedAndPropagated(t *testing.T) {
	baseSrc, err := LoadRecipe(sampleRecipePath(t))
	if err != nil {
		t.Fatal(err)
	}
	baseSHA, err := RecipeContentSHA256(baseSrc)
	if err != nil {
		t.Fatal(err)
	}
	const expectedBaseSHA = "40a5f8d02541e1fe4a0f9f2064ebe051f2d978cca1b4357d94a0fcd03956ef3c"
	if baseSHA != expectedBaseSHA {
		t.Fatalf("existing recipe SHA-256 changed: got %s want %s", baseSHA, expectedBaseSHA)
	}

	raw, err := os.ReadFile(sampleRecipePath(t))
	if err != nil {
		t.Fatal(err)
	}
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	doc["experimental_params"] = map[string]any{
		"tree_branch_factor": 3,
		"critic_weight":      0.35,
	}
	withExpBytes, _ := json.Marshal(doc)
	expSrc, err := ParseRecipe(withExpBytes)
	if err != nil {
		t.Fatalf("ParseRecipe with experimental_params failed: %v", err)
	}
	expSHA, err := RecipeContentSHA256(expSrc)
	if err != nil {
		t.Fatal(err)
	}
	if expSHA == baseSHA {
		t.Fatalf("expected experimental_params to alter RecipeContentSHA256")
	}

	resolved, err := Resolve(expSrc, ResolveOptions{
		DefaultModel:          "qwen2.5-coder",
		ExperimentalOverrides: map[string]any{"custom_prompt_mode": "concise"},
	})
	if err != nil {
		t.Fatalf("Resolve with ExperimentalOverrides failed: %v", err)
	}
	ctrl, err := CompileHarnessControls(resolved, "build", t.TempDir(), "run-exp", []string{"src/"}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if ctrl.ExperimentalParams["custom_prompt_mode"] != "concise" || ctrl.ExperimentalParams["critic_weight"] != 0.35 {
		t.Fatalf("expected experimental_params propagated to HarnessControls, got %+v", ctrl.ExperimentalParams)
	}
}
