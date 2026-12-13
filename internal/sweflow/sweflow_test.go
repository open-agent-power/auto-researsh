package sweflow

import (
	"context"
	"os"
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
