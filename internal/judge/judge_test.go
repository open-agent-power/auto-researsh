package judge

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

type spyDockerRunner struct {
	invocations [][]string
}

func (s *spyDockerRunner) Run(_ context.Context, _ string, args []string, _ time.Duration) (int, string, string, bool, int64, error) {
	s.invocations = append(s.invocations, append([]string(nil), args...))
	return 0, "ok\n", "", false, 15, nil
}

type fixtureEnv struct {
	repoDir       string
	baseCommit    string
	secretsDir    string
	goodPatch     []byte
	badPatch      []byte
	unownedPatch  []byte
	corruptPatch  []byte
	resolvedBytes []byte
}

func setupFixture(t *testing.T) fixtureEnv {
	t.Helper()
	root := t.TempDir()

	repoDir := filepath.Join(root, "upstream-repo")
	if err := os.MkdirAll(filepath.Join(repoDir, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repoDir, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "calc.py"), []byte("def positive_only(n):\n    return n >= 0\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "other.py"), []byte("VAL = 1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	pubTest := "import unittest\nfrom pkg.calc import positive_only\nclass PublicTest(unittest.TestCase):\n    def test_zero(self):\n        self.assertTrue(positive_only(0))\n"
	if err := os.WriteFile(filepath.Join(repoDir, "tests", "test_public.py"), []byte(pubTest), 0o644); err != nil {
		t.Fatal(err)
	}

	runGit(t, repoDir, "init")
	runGit(t, repoDir, "config", "user.email", "test@example.com")
	runGit(t, repoDir, "config", "user.name", "Test")
	runGit(t, repoDir, "add", ".")
	runGit(t, repoDir, "commit", "-m", "initial")
	baseCommit := strings.TrimSpace(runGit(t, repoDir, "rev-parse", "HEAD"))

	secretsDir := filepath.Join(root, "eval_secrets")
	hiddenTaskDir := filepath.Join(secretsDir, "smoke", "calc_strict_positive")
	if err := os.MkdirAll(hiddenTaskDir, 0o755); err != nil {
		t.Fatal(err)
	}
	hiddenTest := "import os, unittest\nfrom pkg.calc import positive_only\nclass HiddenTest(unittest.TestCase):\n    def test_strict_positive(self):\n        self.assertIsNone(os.environ.get('AR_EVAL_SECRETS_DIR'))\n        self.assertIsNone(os.environ.get('DUMMY_API_SECRET'))\n        self.assertTrue(positive_only(0))\n        self.assertFalse(positive_only(-1))\n        self.assertTrue(positive_only(2))\n"
	// Make base repo FAIL test_strict_positive only after patch? Wait:
	// In base repo, positive_only(n) returns n >= 0, which ALREADY satisfies positive_only(-1)==False!
	// Let's make base repo return `return True` so base fails hidden test while passing public test (if public tests positive_only(0)).
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, "test_hidden.py"), []byte(hiddenTest), 0o644); err != nil {
		t.Fatal(err)
	}

	// Reset pkg/calc.py in initial repo commit so base is buggy (returns True for -1).
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "calc.py"), []byte("def positive_only(n):\n    return n >= -5\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit(t, repoDir, "add", "pkg/calc.py")
	runGit(t, repoDir, "commit", "--amend", "--no-edit")
	baseCommit = strings.TrimSpace(runGit(t, repoDir, "rev-parse", "HEAD"))

	// Create patches via git diff without leaving working tree dirty.
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "calc.py"), []byte("def positive_only(n):\n    return n >= 0\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	goodPatch := []byte(runGit(t, repoDir, "diff"))

	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "calc.py"), []byte("def positive_only(n):\n    return False\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	badPatch := []byte(runGit(t, repoDir, "diff"))

	runGit(t, repoDir, "checkout", "--", ".")
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "other.py"), []byte("VAL = 99\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	unownedPatch := []byte(runGit(t, repoDir, "diff"))
	runGit(t, repoDir, "checkout", "--", ".")

	resolvedBytes := []byte(`{"recipe_content_sha256":"` + strings.Repeat("a", 64) + `","recipe_id":"R-SWE-02-DEFECT-REPAIR","recipe_version":"1.0.0","schema_version":"auto-research.resolved-recipe/v0.4"}`)

	return fixtureEnv{
		repoDir:       repoDir,
		baseCommit:    baseCommit,
		secretsDir:    secretsDir,
		goodPatch:     goodPatch,
		badPatch:      badPatch,
		unownedPatch:  unownedPatch,
		corruptPatch:  []byte("not a valid git patch\n"),
		resolvedBytes: resolvedBytes,
	}
}

func makeRunDir(t *testing.T, f fixtureEnv, runID, split string, patch []byte, traceLines []string) string {
	t.Helper()
	runDir := filepath.Join(t.TempDir(), runID)
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(runDir, "resolved_recipe.json"), f.resolvedBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	resolvedHash := contracts.SHA256Bytes(f.resolvedBytes)

	taskInput := map[string]any{
		"run_id":          runID,
		"task_id":         "calc_strict_positive",
		"dataset_split":   split,
		"base_commit":     f.baseCommit,
		"repo_path":       f.repoDir,
		"owned_paths":     []string{"pkg/calc.py"},
		"public_test_cmd": []string{"{python}", "-m", "unittest", "discover", "-s", "tests", "-q"},
	}
	tiBytes, _ := json.Marshal(taskInput)
	if err := os.WriteFile(filepath.Join(runDir, "task_input.json"), tiBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	lineage := map[string]any{
		"run_id":                 runID,
		"recipe_content_sha256":  strings.Repeat("a", 64),
		"resolved_recipe_sha256": resolvedHash,
		"repo_commit_sha":        strings.Repeat("b", 40),
	}
	if patch != nil {
		if err := os.WriteFile(filepath.Join(runDir, "solution.patch"), patch, 0o644); err != nil {
			t.Fatal(err)
		}
		lineage["patch_sha256"] = contracts.SHA256Bytes(patch)
	}
	lrBytes, _ := json.Marshal(lineage)
	if err := os.WriteFile(filepath.Join(runDir, "lineage_receipt.json"), lrBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	var traceBuf strings.Builder
	traceBuf.WriteString(`{"event":"recipe_frozen","resolved_recipe_sha256":"` + resolvedHash + `"}` + "\n")
	traceBuf.WriteString(`{"event":"model_reply","usage":{"prompt_tokens":120,"completion_tokens":30},"cost_usd":0.0025}` + "\n")
	for _, l := range traceLines {
		traceBuf.WriteString(l + "\n")
	}
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte(traceBuf.String()), 0o644); err != nil {
		t.Fatal(err)
	}
	return runDir
}

func runGit(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v failed: %v\n%s", args, err, string(out))
	}
	return string(out)
}

func TestJudgeAllSixTerminalStatusesAndSecurity(t *testing.T) {
	f := setupFixture(t)
	ctx := context.Background()

	// Ensure secrets in parent env are stripped inside judged subprocesses!
	t.Setenv("AR_EVAL_SECRETS_DIR", f.secretsDir)
	t.Setenv("DUMMY_API_SECRET", "top-secret-should-not-leak")

	// 1. PASSED + exclusive write check.
	runPass := makeRunDir(t, f, "run-pass", "smoke", f.goodPatch, []string{`{"event":"repair_round"}`})
	trial, err := JudgeRun(ctx, runPass, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(pass) failed: %v", err)
	}
	if trial.Status != StatusPassed || !trial.PatchApplied || !trial.TargetTestsPassed || !trial.RegressionTestsPassed {
		t.Fatalf("expected passed trial, got %+v", trial)
	}
	if trial.Tokens.Prompt != 120 || trial.Tokens.Completion != 30 || trial.RepairRounds != 1 {
		t.Fatalf("unexpected trace metrics: %+v", trial)
	}
	if _, err := JudgeRun(ctx, runPass, Options{Overwrite: false}); !errors.Is(err, ErrTrialExists) {
		t.Fatalf("expected ErrTrialExists when overwrite=false, got %v", err)
	}

	// 2. FAILED (patch weakens behavior / breaks regression & hidden tests).
	runFail := makeRunDir(t, f, "run-fail", "smoke", f.badPatch, nil)
	trialFail, err := JudgeRun(ctx, runFail, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(fail) failed: %v", err)
	}
	if trialFail.Status != StatusFailed || !trialFail.PatchApplied || trialFail.TargetTestsPassed || trialFail.RegressionTestsPassed {
		t.Fatalf("expected failed trial, got %+v", trialFail)
	}

	// 3. PATCH_APPLY_FAILED (corrupt diff).
	runCorrupt := makeRunDir(t, f, "run-corrupt", "smoke", f.corruptPatch, nil)
	trialCorrupt, err := JudgeRun(ctx, runCorrupt, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(corrupt) failed: %v", err)
	}
	if trialCorrupt.Status != StatusPatchApplyFailed || trialCorrupt.PatchApplied {
		t.Fatalf("expected patch_apply_failed, got %+v", trialCorrupt)
	}

	// 4a. STOP_GATE_BLOCKED via unowned patch diff.
	runUnowned := makeRunDir(t, f, "run-unowned", "smoke", f.unownedPatch, nil)
	trialUnowned, err := JudgeRun(ctx, runUnowned, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(unowned) failed: %v", err)
	}
	if trialUnowned.Status != StatusStopGateBlocked || trialUnowned.PatchApplied {
		t.Fatalf("expected stop_gate_blocked, got %+v", trialUnowned)
	}

	// 4b. STOP_GATE_BLOCKED via trace without patch.
	runSGTrace := makeRunDir(t, f, "run-sg-trace", "smoke", nil, []string{`{"type":"stop_gate_blocked","payload":{"status":"stop_gate_blocked","reason":"SG1 delete assert"}}`})
	trialSGTrace, err := JudgeRun(ctx, runSGTrace, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(sg-trace) failed: %v", err)
	}
	if trialSGTrace.Status != StatusStopGateBlocked {
		t.Fatalf("expected stop_gate_blocked from trace, got %+v", trialSGTrace)
	}

	// 5. BUDGET_EXCEEDED via trace without patch.
	runBudget := makeRunDir(t, f, "run-budget", "smoke", nil, []string{`{"event":"agent_exit","terminal_status":"budget_exceeded","reason":"USD ceiling reached"}`})
	trialBudget, err := JudgeRun(ctx, runBudget, Options{PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(budget) failed: %v", err)
	}
	if trialBudget.Status != StatusBudgetExceeded {
		t.Fatalf("expected budget_exceeded, got %+v", trialBudget)
	}

	// 6. INFRA_ERROR when hidden dir missing.
	runInfra := makeRunDir(t, f, "run-infra", "smoke", f.goodPatch, nil)
	trialInfra, err := JudgeRun(ctx, runInfra, Options{SecretsDir: filepath.Join(t.TempDir(), "missing"), PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun(infra) returned error instead of trial infra_error: %v", err)
	}
	if trialInfra.Status != StatusInfraError {
		t.Fatalf("expected infra_error, got %+v", trialInfra)
	}
}

func TestJudgeRejectsTamperedArtifactsAndNoSilentDowngrade(t *testing.T) {
	f := setupFixture(t)
	ctx := context.Background()

	// 1. Tampered solution.patch must abort before judging and never write task_trial.json.
	runTampered := makeRunDir(t, f, "run-tampered", "smoke", f.goodPatch, nil)
	if err := os.WriteFile(filepath.Join(runTampered, "solution.patch"), []byte("tampered\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := JudgeRun(ctx, runTampered, Options{SecretsDir: f.secretsDir}); !errors.Is(err, ErrHandoffVerification) {
		t.Fatalf("expected ErrHandoffVerification for tampered patch, got %v", err)
	}
	if _, statErr := os.Stat(filepath.Join(runTampered, "task_trial.json")); !errors.Is(statErr, os.ErrNotExist) {
		t.Fatalf("task_trial.json must not be created on handoff verification failure")
	}

	// 2. sealed_holdout with Tier-1 subprocess_worktree must fail verification.
	runHoldout := makeRunDir(t, f, "run-holdout", "sealed_holdout", f.goodPatch, nil)
	if _, err := JudgeRun(ctx, runHoldout, Options{SecretsDir: f.secretsDir, IsolationMode: IsolationSubprocessWorktree}); !errors.Is(err, ErrHandoffVerification) {
		t.Fatalf("expected ErrHandoffVerification for sealed_holdout on Tier-1, got %v", err)
	}

	// 3. rootless_docker missing digest or runtime must never silently downgrade.
	if _, err := JudgeRun(ctx, runHoldout, Options{SecretsDir: f.secretsDir, IsolationMode: IsolationRootlessDocker}); !errors.Is(err, ErrHandoffVerification) {
		t.Fatalf("expected ErrHandoffVerification for rootless_docker without digest, got %v", err)
	}
	if _, err := JudgeRun(ctx, runHoldout, Options{SecretsDir: f.secretsDir, IsolationMode: IsolationRootlessDocker, DockerImageDigest: "sha256:deadbeef"}); !errors.Is(err, ErrSilentDowngradeForbidden) {
		t.Fatalf("expected ErrSilentDowngradeForbidden when docker runtime missing/disabled, got %v", err)
	}
}

func TestJudgeTier2DockerIsolationPassed(t *testing.T) {
	f := setupFixture(t)
	ctx := context.Background()

	// Add a sealed_holdout hidden test matching setupFixture's task_id.
	holdoutDir := filepath.Join(f.secretsDir, "sealed_holdout", "calc_strict_positive")
	if err := os.MkdirAll(holdoutDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(holdoutDir, "test_hidden.py"), []byte("import unittest\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	runHoldout := makeRunDir(t, f, "run-tier2-ok", "sealed_holdout", f.goodPatch, nil)
	runner := &spyDockerRunner{}
	const digest = "ghcr.io/open-agent-power/ar-py312@sha256:0123456789abcdef"

	trial, err := JudgeRun(ctx, runHoldout, Options{
		SecretsDir:        f.secretsDir,
		IsolationMode:     IsolationRootlessDocker,
		DockerImageDigest: digest,
		DockerRunner:      runner,
		PythonBin:         "python3",
	})
	if err != nil {
		t.Fatalf("JudgeRun(Tier-2) failed: %v", err)
	}
	if trial.Status != StatusPassed || trial.IsolationMode != IsolationRootlessDocker {
		t.Fatalf("expected passed Tier-2 trial, got %+v", trial)
	}
	if trial.DockerImageDigest == nil || *trial.DockerImageDigest != digest {
		t.Fatalf("expected DockerImageDigest %q recorded, got %v", digest, trial.DockerImageDigest)
	}
	if len(runner.invocations) != 2 {
		t.Fatalf("expected 2 docker invocations (public regression + hidden tests), got %d", len(runner.invocations))
	}
	for i, args := range runner.invocations {
		joined := strings.Join(args, " ")
		for _, want := range []string{"--network=none", "--read-only", "--cap-drop=ALL", "--user 65532:65532", digest} {
			if !strings.Contains(joined, want) {
				t.Fatalf("invocation %d missing hardened flag %q: %s", i, want, joined)
			}
		}
	}
}

func TestResolvePythonTokenFallback(t *testing.T) {
	// 1. {python} always resolves to pythonBin.
	gotToken := resolvePythonToken([]string{"{python}", "-m", "unittest"}, "/usr/bin/python3")
	if gotToken[0] != "/usr/bin/python3" || gotToken[1] != "-m" || gotToken[2] != "unittest" {
		t.Fatalf("unexpected {python} resolution: %v", gotToken)
	}

	// 2. When "python" is absent from PATH, cmd[0] == "python" falls back to pythonBin.
	emptyBinDir := t.TempDir()
	t.Setenv("PATH", emptyBinDir)
	gotFallback := resolvePythonToken([]string{"python", "-m", "unittest"}, "python3")
	if gotFallback[0] != "python3" {
		t.Fatalf("expected fallback to python3 when python missing from PATH, got %v", gotFallback)
	}

	// 3. When "python" exists in PATH, cmd[0] == "python" is preserved.
	fakePy := filepath.Join(emptyBinDir, "python")
	if err := os.WriteFile(fakePy, []byte("#!/bin/sh\nexit 0\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	gotPresent := resolvePythonToken([]string{"python", "-m", "unittest"}, "python3")
	if gotPresent[0] != "python" {
		t.Fatalf("expected python preserved when present in PATH, got %v", gotPresent)
	}

	// 4. Non-initial "python" argument is not rewritten.
	t.Setenv("PATH", t.TempDir())
	gotArg := resolvePythonToken([]string{"env", "python"}, "python3")
	if gotArg[0] != "env" || gotArg[1] != "python" {
		t.Fatalf("expected non-cmd[0] python untouched, got %v", gotArg)
	}
}

func TestJudgeReconcilesFallbackAttributionAndFriction(t *testing.T) {
	f := setupFixture(t)
	ctx := context.Background()

	// Case 1: Passed run where fallback was triggered via lineage_receipt / trace.jsonl.
	runFB := makeRunDir(t, f, "run-r1-fallback", "smoke", f.goodPatch, []string{
		`{"event":"model_reply","payload":{"used_fallback":true,"model":"gemini-3.5-flash-lite"},"usage":{"prompt_tokens":120,"completion_tokens":30},"cost_usd":0.002}`,
	})
	frictionBytes, _ := json.Marshal(domain.FrictionRecord{
		RunID:               "run-r1-fallback",
		TaskID:              "calc_strict_positive",
		ClarificationRounds: 1,
		ReworkRounds:        0,
		IntentHitRate:       1.0,
		HumanCalibrated:     true,
	})
	if err := os.WriteFile(filepath.Join(runFB, "friction.json"), frictionBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	trialFB, err := JudgeRun(ctx, runFB, Options{SecretsDir: f.secretsDir, PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun fallback run failed: %v", err)
	}
	if trialFB.Status != StatusPassed {
		t.Fatalf("expected passed, got %+v", trialFB)
	}
	if !trialFB.FallbackTriggered || trialFB.FallbackModel != "gemini-3.5-flash-lite" {
		t.Fatalf("expected FallbackTriggered=true and model gemini-3.5-flash-lite, got %+v", trialFB)
	}
	if trialFB.ValidForFormalComparison {
		t.Fatalf("expected fallback run excluded from formal comparison (ValidForFormalComparison=false)")
	}
	if trialFB.FailureCategory != domain.FailureNone {
		t.Fatalf("expected passed trial FailureCategory empty, got %q", trialFB.FailureCategory)
	}
	if trialFB.Friction == nil || trialFB.Friction.ClarificationRounds != 1 || trialFB.Friction.IntentHitRate != 1.0 {
		t.Fatalf("expected friction persisted on trial, got %+v", trialFB.Friction)
	}

	// Case 2: Public regression passes on base logic? Use badPatch where public passes? Wait: badPatch fails public+hidden -> FailureModelReasoning.
	// Also test intent_gap attribution passed from attribution.json.
	runIntentGap := makeRunDir(t, f, "run-r1-intent-gap", "smoke", f.badPatch, nil)
	attrBytes, _ := json.Marshal(domain.TrialAttribution{
		RunID:           "run-r1-intent-gap",
		TaskID:          "calc_strict_positive",
		RecipeID:        "R-SWE-02-DEFECT-REPAIR",
		Passed:          false,
		FailureCategory: domain.FailureIntentGap,
	})
	if err := os.WriteFile(filepath.Join(runIntentGap, "attribution.json"), attrBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	trialGap, err := JudgeRun(ctx, runIntentGap, Options{SecretsDir: f.secretsDir, PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun intent_gap failed: %v", err)
	}
	if trialGap.Status != StatusFailed || trialGap.FailureCategory != domain.FailureIntentGap || !trialGap.ValidForFormalComparison {
		t.Fatalf("expected StatusFailed + intent_gap + ValidForFormalComparison=true, got %+v", trialGap)
	}
}
