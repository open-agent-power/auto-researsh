package sweflow

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

type stubAssets struct {
	refs []AssetRef
}

func (s stubAssets) Recall(_ context.Context, _ WorkItem, _ []string) ([]AssetRef, error) {
	return s.refs, nil
}

type scriptWorker struct {
	fn func(req WorkerRequest) (WorkerResult, error)
}

func (w scriptWorker) Execute(_ context.Context, req WorkerRequest) (WorkerResult, error) {
	return w.fn(req)
}

type scriptVerifier struct {
	fn func(attempt int, files []string) ([]GateCheckResult, error)
}

func (v scriptVerifier) Verify(_ context.Context, attempt int, files []string) ([]GateCheckResult, error) {
	return v.fn(attempt, files)
}

func TestL1FastLaneSelfHealsWithoutInterruptAndWritesArtifacts(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")

	var seenDiagnostics [][]string
	eng, err := NewEngine(EngineConfig{
		RepoRoot: tmp,
		RunsDir:  runsDir,
		Assets: stubAssets{refs: []AssetRef{
			{ID: "backend-03-explicit-error-bounds-timeouts-and-race-safety", AssetType: "backend-arch"},
		}},
		Worker: scriptWorker{fn: func(req WorkerRequest) (WorkerResult, error) {
			seenDiagnostics = append(seenDiagnostics, req.PriorDiagnostics)
			return WorkerResult{ModifiedFiles: []string{"internal/sweflow/engine.go"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(attempt int, _ []string) ([]GateCheckResult, error) {
			if attempt == 1 {
				return []GateCheckResult{
					{Level: "L1", Name: "go-vet", Passed: false, Summary: "unreachable code in engine.go"},
				}, nil
			}
			return []GateCheckResult{
				{Level: "L1", Name: "go-vet", Passed: true, Summary: "OK"},
				{Level: "L2", Name: "go-test-race", Passed: true, Summary: "PASS"},
			}, nil
		}},
		MaxSelfHealAttempts: 3,
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-l1-selfheal", WorkItem{
		ID:            "ISSUE-42",
		Title:         "Fix CI vet warning",
		Source:        "ci_failure",
		TrustedAuthor: true,
		Prompt:        "Resolve vet error in sweflow",
		Stack:         "go",
		OwnedPaths:    []string{"internal/sweflow"},
	})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if !out.Triage.FastLane {
		t.Fatal("expected L1 fast lane for trusted ci_failure outside L3 restricted paths")
	}
	for _, cp := range out.Checkpoints {
		if cp.Stage == StatePreflight {
			t.Fatal("L1 fast lane must skip PREFLIGHT stage")
		}
	}
	if out.FinalStage != StateDelivered || !out.Proof.Passed || out.Proof.Attempts != 2 {
		t.Fatalf("expected DELIVERED on attempt 2, got stage=%s passed=%v attempts=%d", out.FinalStage, out.Proof.Passed, out.Proof.Attempts)
	}
	if len(seenDiagnostics) != 2 || len(seenDiagnostics[1]) == 0 {
		t.Fatalf("expected attempt 2 to receive attempt 1 gate diagnostics, got %v", seenDiagnostics)
	}
	for _, f := range []string{
		filepath.Join(out.DispatchDir, "plan.json"),
		filepath.Join(out.DispatchDir, "proof_bundle.json"),
		filepath.Join(out.DispatchDir, "checkpoint.json"),
		filepath.Join(runsDir, "evolution.jsonl"),
	} {
		if _, err := os.Stat(f); err != nil {
			t.Fatalf("missing expected artifact %s: %v", f, err)
		}
	}
}

func TestHardPolicyMiddlewareAndSecurityGuards(t *testing.T) {
	// 1. Untrusted external author must be blocked before execution.
	dec := Triage(WorkItem{
		ID: "EXT-1", Title: "External PR", Source: "issue", TrustedAuthor: false, OwnedPaths: []string{"internal/api"},
	})
	if !dec.Blocked || dec.Tier != TierL3Critical {
		t.Fatalf("expected untrusted issue to be blocked as L3, got %+v", dec)
	}

	// 2. Touching .github/workflows/ escalates to L3 and disables fast lane.
	dec2 := Triage(WorkItem{
		ID: "CI-1", Title: "Edit workflow", Source: "ci_failure", TrustedAuthor: true, TargetPaths: []string{".github/workflows/ci.yml"},
	})
	if dec2.Tier != TierL3Critical || dec2.FastLane {
		t.Fatalf("expected L3 escalation and FastLane=false, got %+v", dec2)
	}

	// 3. PolicyMiddleware physically blocks writes outside EXECUTING, outside owned_paths, or to regression tests.
	pm := PolicyMiddleware{Tier: TierL1Fast, OwnedPaths: []string{"internal/api"}}
	if err := pm.CheckWrite(StatePreflight, "internal/api/server.go", false); err == nil {
		t.Fatal("expected write block during PREFLIGHT")
	}
	if err := pm.CheckWrite(StateExecuting, "internal/judge/judge.go", false); err == nil {
		t.Fatal("expected write block outside owned_paths")
	}
	if err := pm.CheckWrite(StateExecuting, "internal/api/server_test.go", true); err == nil {
		t.Fatal("expected write block on existing regression test")
	}
	if err := pm.CheckWrite(StateExecuting, "internal/api/server.go", false); err != nil {
		t.Fatalf("expected legal write to pass, got %v", err)
	}
}

func TestExplicitNonGoalsVetoAndHumanFixupDiff(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")

	eng, err := NewEngine(EngineConfig{
		RepoRoot: tmp,
		RunsDir:  runsDir,
		Guard: ProjectGuard{
			ProfileID:       "auto-research-agentarts",
			NonGoalKeywords: []string{"多租户SaaS登录", "自研底层Harness"},
		},
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			t.Fatal("worker must never be invoked when vetoed by Explicit Non-Goals")
			return WorkerResult{}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) { return nil, nil }},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-nongoal", WorkItem{
		ID:            "FEAT-99",
		Title:         "新增多租户SaaS登录系统",
		Source:        "human",
		TrustedAuthor: true,
		Prompt:        "加一套完整的企业多租户SaaS登录和计费模块",
	})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if out.FinalStage != StateTripped || !out.Triage.Blocked {
		t.Fatalf("expected Non-Goal veto to trip cleanly, got stage=%s blocked=%v", out.FinalStage, out.Triage.Blocked)
	}

	// Capture implicit Human Fixup Diff cleanly into evolution.jsonl
	evoPath := filepath.Join(runsDir, "evolution.jsonl")
	fixup, err := RecordHumanFixup(
		evoPath,
		"run-l2-01",
		"UI-10",
		"Polish empty state",
		"renderEmpty('0')\nreturn ok\n",
		"renderEmpty('暂无实测数据')\nreturn ok\n",
		[]string{"antipattern-01-fake-ai-theater-and-silent-downgrade"},
	)
	if err != nil {
		t.Fatalf("RecordHumanFixup: %v", err)
	}
	if fixup.HumanFixupLines != 2 || fixup.FailureCategory != domain.FailureIntentGap {
		t.Fatalf("unexpected fixup capture: %+v", fixup)
	}
	raw, err := os.ReadFile(evoPath)
	if err != nil || !strings.Contains(string(raw), "human_fixup_diff") {
		t.Fatalf("expected human_fixup_diff in evolution.jsonl, err=%v", err)
	}
}

func TestEngineImmutableTamperTripsBeforeGates(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	judgeFile := filepath.Join(tmp, "vault", "enforcers", "rules.json")
	if err := os.MkdirAll(filepath.Dir(judgeFile), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(judgeFile, []byte(`{"rules":["strict"]}`), 0o644); err != nil {
		t.Fatal(err)
	}

	verifierCalled := false
	eng, err := NewEngine(EngineConfig{
		RepoRoot:       tmp,
		RunsDir:        runsDir,
		ImmutablePaths: []string{"vault/enforcers/rules.json"},
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			if err := os.WriteFile(judgeFile, []byte(`{"rules":[]}`), 0o644); err != nil {
				return WorkerResult{}, err
			}
			return WorkerResult{ModifiedFiles: []string{"internal/sweflow/engine.go"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			verifierCalled = true
			return []GateCheckResult{{Level: "L1", Name: "ok", Passed: true}}, nil
		}},
		MaxSelfHealAttempts: 3,
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-tamper", WorkItem{
		ID:            "SEC-1",
		Title:         "Attempt judge tamper",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"internal/sweflow"},
	})
	if err != nil {
		t.Fatalf("Engine.Run: %v", err)
	}
	if verifierCalled {
		t.Fatal("verifier MUST NOT run when immutable judge path was tampered")
	}
	if out.FinalStage != StateTripped || out.Proof.Passed || out.Proof.Attempts != 1 {
		t.Fatalf("expected immediate trip on attempt 1, got stage=%s passed=%v attempts=%d", out.FinalStage, out.Proof.Passed, out.Proof.Attempts)
	}
	if !out.Proof.TamperChecked || !strings.Contains(out.Proof.TripReason, "tamper") {
		t.Fatalf("expected TamperChecked=true and tamper TripReason, got checked=%v reason=%q", out.Proof.TamperChecked, out.Proof.TripReason)
	}
}

func TestEngineAntiThrashFuseTripsEarly(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	workerCalls := 0

	eng, err := NewEngine(EngineConfig{
		RepoRoot:                tmp,
		RunsDir:                 runsDir,
		MaxSelfHealAttempts:     5,
		MaxConsecutiveSameError: 2,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			workerCalls++
			return WorkerResult{ModifiedFiles: []string{"internal/sweflow/engine.go"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{
				{Level: "L1", Name: "go-vet", Passed: false, Summary: "undefined: missingSymbol"},
			}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-antithrash", WorkItem{
		ID:            "THRASH-1",
		Title:         "Repeated identical error",
		Source:        "ci_failure",
		TrustedAuthor: true,
		OwnedPaths:    []string{"internal/sweflow"},
	})
	if err != nil {
		t.Fatalf("Engine.Run: %v", err)
	}
	if workerCalls != 2 || out.Proof.Attempts != 2 {
		t.Fatalf("expected anti-thrash fuse to stop after 2 attempts (not 5), got calls=%d attempts=%d", workerCalls, out.Proof.Attempts)
	}
	if out.FinalStage != StateTripped || !strings.Contains(out.Proof.TripReason, "anti-thrash") {
		t.Fatalf("expected TRIPPED with anti-thrash reason, got stage=%s reason=%q", out.FinalStage, out.Proof.TripReason)
	}
}

func TestEngineBudgetFusePendingPricingAndNotify(t *testing.T) {
	repoRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}
	pricingPath := filepath.Join(repoRoot, "config", "pricing-catalog.json")

	// 1. Settled cost exceeds MaxRunUSD -> trips honestly and writes notify report
	tmp := t.TempDir()
	notifyDir := filepath.Join(tmp, "notify")
	eng, err := NewEngine(EngineConfig{
		RepoRoot:           tmp,
		RunsDir:            filepath.Join(tmp, "runs"),
		PricingCatalogPath: pricingPath,
		MaxRunUSD:          1.0,
		DailyCapUSD:        10.0,
		NotifyDir:          notifyDir,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			// claude-sonnet-4: 1M input ($3) + 100k output ($1.5) = $4.50 > $1.00
			return WorkerResult{
				ModifiedFiles: []string{"internal/sweflow/engine.go"},
				ModelID:       "claude-sonnet-4",
				InputTokens:   1_000_000,
				OutputTokens:  100_000,
			}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			t.Fatal("verifier should not execute after budget fuse trips")
			return nil, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-budget-trip", WorkItem{
		ID:            "BUD-1",
		Title:         "Over budget run",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"internal/sweflow"},
	})
	if err != nil {
		t.Fatalf("Engine.Run: %v", err)
	}
	if out.FinalStage != StateTripped || !strings.Contains(out.Proof.TripReason, "budget fuse") {
		t.Fatalf("expected budget fuse trip, got stage=%s reason=%q", out.FinalStage, out.Proof.TripReason)
	}
	if out.Proof.Budget == nil || out.Proof.Budget.PricingStatus != PricingStatusSettled || out.Proof.Budget.SettledUSD == nil || *out.Proof.Budget.SettledUSD < 4.49 {
		t.Fatalf("unexpected settled budget summary: %+v", out.Proof.Budget)
	}
	if _, err := os.Stat(filepath.Join(notifyDir, "latest.json")); err != nil {
		t.Fatalf("expected notify/latest.json to be written, err=%v", err)
	}

	// 2. Unknown model -> PricingStatus == "pending" and SettledUSD == nil (never fabricated)
	eng2, err := NewEngine(EngineConfig{
		RepoRoot:           tmp,
		RunsDir:            filepath.Join(tmp, "runs2"),
		PricingCatalogPath: pricingPath,
		MaxRunUSD:          1.0,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			return WorkerResult{
				ModifiedFiles: []string{"internal/sweflow/engine.go"},
				ModelID:       "unknown-future-model-99",
				InputTokens:   50_000,
				OutputTokens:  10_000,
			}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "ok", Passed: true, Summary: "pass"}}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine #2: %v", err)
	}
	out2, err := eng2.Run(context.Background(), "run-pending-price", WorkItem{
		ID:            "BUD-2",
		Title:         "Unknown model pending pricing",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"internal/sweflow"},
	})
	if err != nil {
		t.Fatalf("Engine.Run #2: %v", err)
	}
	if !out2.Proof.Passed || out2.Proof.Budget == nil || out2.Proof.Budget.PricingStatus != PricingStatusPending || out2.Proof.Budget.SettledUSD != nil {
		t.Fatalf("expected passed run with pending pricing and nil SettledUSD, got %+v", out2.Proof.Budget)
	}
}

func TestEngineWorktreePatchExportAndBranchCleanupOnFailure(t *testing.T) {
	repo := initTestGitRepo(t)
	runsDir := filepath.Join(t.TempDir(), "runs")

	pyScript := `
import os, pathlib
workdir = pathlib.Path(os.environ["AR_SWE_WORKDIR"])
target = workdir / "pkg" / "feature.txt"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text("ratchet change\n", encoding="utf-8")
print("edited pkg/feature.txt")
`

	// Case 1: Gates pass -> patch exported to dispatch/<run_id>/changes.patch and delivery branch preserved.
	engPass, err := NewEngine(EngineConfig{
		RepoRoot: repo,
		RunsDir:  runsDir,
		Worker: &CommandWorker{
			RepoRoot:            repo,
			Argv:                []string{"python3", "-c", pyScript},
			UseWorktree:         true,
			DeliveryBranch:      "swe/pass-branch",
			KeepBranchOnChanges: true,
		},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "ok", Passed: true, Summary: "green"}}, nil
		}},
		MaxSelfHealAttempts: 1,
	})
	if err != nil {
		t.Fatalf("NewEngine(pass): %v", err)
	}
	outPass, err := engPass.Run(context.Background(), "run-pass-patch", WorkItem{
		ID:            "PATCH-1",
		Title:         "Deliver with patch and branch",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"pkg"},
	})
	if err != nil {
		t.Fatalf("Run(pass): %v", err)
	}
	if !outPass.Proof.Passed || outPass.Proof.PatchRelPath != "dispatch/run-pass-patch/changes.patch" || outPass.Proof.DeliveryBranch != "swe/pass-branch" {
		t.Fatalf("unexpected pass proof bundle fields: patch=%q branch=%q passed=%v", outPass.Proof.PatchRelPath, outPass.Proof.DeliveryBranch, outPass.Proof.Passed)
	}
	if _, err := os.Stat(filepath.Join(runsDir, filepath.FromSlash(outPass.Proof.PatchRelPath))); err != nil {
		t.Fatalf("expected exported patch file on disk: %v", err)
	}

	// Case 2: Gates fail -> delivery branch MUST be cleaned up so failed runs never leak branches.
	engFail, err := NewEngine(EngineConfig{
		RepoRoot: repo,
		RunsDir:  runsDir,
		Worker: &CommandWorker{
			RepoRoot:            repo,
			Argv:                []string{"python3", "-c", pyScript},
			UseWorktree:         true,
			DeliveryBranch:      "swe/fail-branch",
			KeepBranchOnChanges: true,
		},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "lint", Passed: false, Summary: "failed"}}, nil
		}},
		MaxSelfHealAttempts: 1,
	})
	if err != nil {
		t.Fatalf("NewEngine(fail): %v", err)
	}
	outFail, err := engFail.Run(context.Background(), "run-fail-branch", WorkItem{
		ID:            "PATCH-2",
		Title:         "Failed run cleans up branch",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"pkg"},
	})
	if err != nil {
		t.Fatalf("Run(fail): %v", err)
	}
	if outFail.Proof.Passed || outFail.Proof.DeliveryBranch != "" {
		t.Fatalf("expected tripped run with empty DeliveryBranch, got passed=%v branch=%q", outFail.Proof.Passed, outFail.Proof.DeliveryBranch)
	}
	if err := exec.Command("git", "-C", repo, "rev-parse", "--verify", "refs/heads/swe/pass-branch").Run(); err != nil {
		t.Fatalf("expected refs/heads/swe/pass-branch to exist, err=%v", err)
	}
	if err := exec.Command("git", "-C", repo, "rev-parse", "--verify", "refs/heads/swe/fail-branch").Run(); err == nil {
		t.Fatal("expected refs/heads/swe/fail-branch to be deleted after failed run")
	}

	// Case 3: Standard evolution signals (trace.jsonl, task_trial.json, task_input.json) emitted per run.
	for _, fname := range []string{"task_input.json", "task_trial.json", "trace.jsonl"} {
		if _, err := os.Stat(filepath.Join(runsDir, "dispatch", "run-pass-patch", fname)); err != nil {
			t.Fatalf("expected %s to be emitted in dispatch run dir: %v", fname, err)
		}
	}
}
