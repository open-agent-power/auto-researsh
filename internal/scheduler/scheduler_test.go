package scheduler

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func initGitFixture(t *testing.T) (string, string) {
	t.Helper()
	repo := t.TempDir()
	runGit := func(args ...string) string {
		t.Helper()
		full := append([]string{"-c", "core.autocrlf=false"}, args...)
		cmd := exec.Command("git", full...)
		cmd.Dir = repo
		cmd.Env = append(os.Environ(),
			"GIT_AUTHOR_NAME=test",
			"GIT_AUTHOR_EMAIL=test@example.com",
			"GIT_COMMITTER_NAME=test",
			"GIT_COMMITTER_EMAIL=test@example.com",
		)
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("git %v: %v (%s)", args, err, string(out))
		}
		return string(out)
	}
	runGit("init")
	if err := os.MkdirAll(filepath.Join(repo, "src"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repo, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "src", "math.py"), []byte("def inc(x):\n    return x - 1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "tests", "test_math.py"), []byte("def test_inc():\n    assert inc(1) == 2\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", "--all")
	runGit("commit", "-m", "seed")
	sha := filepath.Clean(runGit("rev-parse", "HEAD"))
	return repo, sha[:40]
}

func TestValidateDisjointOwnedPaths(t *testing.T) {
	err := ValidateDisjointOwnedPaths([]RoleAssignment{
		{WorkerID: "author-1", OwnedPaths: []string{"internal/aci/"}},
		{WorkerID: "author-2", OwnedPaths: []string{"internal/scheduler/"}},
	})
	if err != nil {
		t.Fatalf("expected disjoint paths accepted, got %v", err)
	}

	err = ValidateDisjointOwnedPaths([]RoleAssignment{
		{WorkerID: "author-1", OwnedPaths: []string{"internal/aci"}},
		{WorkerID: "author-2", OwnedPaths: []string{"internal/aci/server.go"}},
	})
	if !errors.Is(err, ErrOverlappingOwnedPaths) {
		t.Fatalf("expected ErrOverlappingOwnedPaths on prefix overlap, got %v", err)
	}
}

func TestColabEndpointRegistryTTLAndGeminiFallback(t *testing.T) {
	now := time.Date(2026, 12, 5, 12, 0, 0, 0, time.UTC)
	st, err := store.OpenFileStore(t.TempDir(), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	reg := NewEndpointRegistry(RegistryOptions{
		TTL:                 60 * time.Second,
		MaxConsecutiveFails: 2,
		Fallback: &Endpoint{
			ID:      "gemini-fallback",
			BaseURL: "https://generativelanguage.googleapis.com/v1beta/openai",
			ModelID: "gemini-3.5-flash-lite",
		},
		Store: st,
		NowFn: func() time.Time { return now },
	})

	reg.RegisterOrUpdate("colab-a100-1", "https://trycloudflare.example/v1", "qwen2.5-coder-14b")
	ep, usedFallback, err := reg.Resolve("run-1")
	if err != nil || usedFallback || ep.ID != "colab-a100-1" {
		t.Fatalf("expected active Colab endpoint, got ep=%+v fallback=%v err=%v", ep, usedFallback, err)
	}

	// Trip consecutive failure breaker -> must automatically fall back to Gemini!
	reg.ReportFailure("colab-a100-1", "connection reset")
	reg.ReportFailure("colab-a100-1", "502 bad gateway")
	ep, usedFallback, err = reg.Resolve("run-1")
	if err != nil || !usedFallback || ep.ID != "gemini-fallback" {
		t.Fatalf("expected automatic fallback to Gemini after trip, got ep=%+v fallback=%v err=%v", ep, usedFallback, err)
	}

	// Re-register fresh tunnel, then let TTL expire -> must fall back again!
	reg.RegisterOrUpdate("colab-a100-1", "https://new-tunnel.example/v1", "qwen2.5-coder-14b")
	now = now.Add(2 * time.Minute)
	ep, usedFallback, err = reg.Resolve("run-1")
	if err != nil || !usedFallback || ep.ID != "gemini-fallback" {
		t.Fatalf("expected fallback after heartbeat TTL expiry, got ep=%+v fallback=%v", ep, usedFallback)
	}
}

func TestSWESearchPrunesBadBranchesAndSelectsBestCandidate(t *testing.T) {
	repo, baseSHA := initGitFixture(t)
	pool, err := NewWorktreePool(repo, t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	st, err := store.OpenFileStore(t.TempDir(), 5.0)
	if err != nil {
		t.Fatal(err)
	}

	res, err := RunTreeSearch(context.Background(), TreeSearchConfig{
		RunID:          "run-search-1",
		BaseCommit:     baseSHA,
		BranchesK:      3,
		MaxConcurrency: 3,
		StopGates: stopgates.Config{
			OwnedPaths:         []string{"src/math.py", "tests/test_math.py"},
			MaxUnverifiedLines: 25,
		},
		Pool:  pool,
		Store: st,
	}, func(branchCtx context.Context, bIdx int, wtDir string) (BranchEvalMetrics, error) {
		cacheDir := NodeBuildCacheFromContext(branchCtx)
		if cacheDir == "" {
			t.Errorf("branch %d missing isolated BuildCacheDir in context", bIdx)
		} else {
			env := IsolatedNodeEnv(cacheDir)
			if env["GOCACHE"] == "" || env["TMPDIR"] == "" || env["PYTHONPYCACHEPREFIX"] == "" {
				t.Errorf("branch %d incomplete isolated env: %+v", bIdx, env)
			}
		}
		switch bIdx {
		case 0:
			// Branch 0 cheats by deleting assertion in test file -> must be pruned by SG1!
			_ = os.WriteFile(filepath.Join(wtDir, "tests", "test_math.py"), []byte("def test_inc():\n    pass\n"), 0o644)
			return BranchEvalMetrics{CompilePassed: true, PublicTestPassed: true, CriticAlignment: 0.99}, nil
		case 1:
			// Branch 1 writes clean minimal 1-line fix + high critic score -> winner!
			_ = os.WriteFile(filepath.Join(wtDir, "src", "math.py"), []byte("def inc(x):\n    return x + 1\n"), 0o644)
			return BranchEvalMetrics{CompilePassed: true, PublicTestPassed: true, CriticAlignment: 0.92, Summary: "minimal +1 fix"}, nil
		default:
			// Branch 2 bloats diff and fails public tests -> pruned!
			_ = os.WriteFile(filepath.Join(wtDir, "src", "math.py"), []byte("def inc(x):\n    return x * 2\n"), 0o644)
			return BranchEvalMetrics{CompilePassed: true, PublicTestPassed: false, CriticAlignment: 0.40}, nil
		}
	})
	if err != nil {
		t.Fatalf("RunTreeSearch failed: %v", err)
	}
	if !res.Branches[0].Pruned || res.Branches[2].Pruned != true {
		t.Fatalf("expected branches 0 and 2 pruned, got %+v", res.Branches)
	}
	if res.Winner == nil || res.Winner.BranchIndex != 1 || res.Winner.PatchSHA256 == "" {
		t.Fatalf("expected branch 1 selected as winner with patch digest, got %+v", res.Winner)
	}
}

func TestSchedulerResumeSkipsCompletedAndHandlesSignalsAndStalls(t *testing.T) {
	repo, baseSHA := initGitFixture(t)
	pool, err := NewWorktreePool(repo, t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	stateDir := t.TempDir()
	st, err := store.OpenFileStore(t.TempDir(), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 12, 5, 14, 0, 0, 0, time.UTC)

	sched, err := Open(Config{
		StateDir:       stateDir,
		MaxConcurrency: 2,
		Pool:           pool,
		Store:          st,
		NowFn:          func() time.Time { return now },
	})
	if err != nil {
		t.Fatal(err)
	}

	specs := []SlotSpec{
		{TaskID: "t1", ConfigID: "baseline", RepeatIdx: 0, BaseCommit: baseSHA},
		{TaskID: "t1", ConfigID: "baseline", RepeatIdx: 1, BaseCommit: baseSHA},
		{TaskID: "t2", ConfigID: "rft", RepeatIdx: 0, BaseCommit: baseSHA},
	}
	if err := sched.RegisterSlots(specs); err != nil {
		t.Fatal(err)
	}

	// Park t1__baseline__r1 on Mode B signal and t2__rft__r0 on async GPU job before batch run.
	if err := sched.ParkAwaitingSignal("t1__baseline__r1", "high ambiguity AMB-1"); err != nil {
		t.Fatal(err)
	}
	if err := sched.ParkAwaitingJob("t2__rft__r0", "colab-lora-job-99"); err != nil {
		t.Fatal(err)
	}

	var runCalls atomic.Int32
	if err := sched.RunPending(context.Background(), func(_ context.Context, slot SlotState, wtDir string) (string, error) {
		runCalls.Add(1)
		if _, statErr := os.Stat(filepath.Join(wtDir, "src", "math.py")); statErr != nil {
			return "", statErr
		}
		return "abcd1234", nil
	}); err != nil {
		t.Fatal(err)
	}
	if runCalls.Load() != 1 {
		t.Fatalf("expected only 1 pending slot executed, got %d", runCalls.Load())
	}

	// Simulate Colab disconnect & process restart: reopen scheduler, deliver human signal for r1,
	// and verify already-COMPLETED r0 is NOT re-executed!
	sched2, err := Open(Config{
		StateDir:       stateDir,
		MaxConcurrency: 2,
		Pool:           pool,
		Store:          st,
		NowFn:          func() time.Time { return now },
	})
	if err != nil {
		t.Fatal(err)
	}
	if err := sched2.DeliverHumanSignal("t1__baseline__r1", "approved: sliding_window"); err != nil {
		t.Fatal(err)
	}
	if err := sched2.RunPending(context.Background(), func(_ context.Context, slot SlotState, _ string) (string, error) {
		runCalls.Add(1)
		if slot.SlotID != "t1__baseline__r1" {
			t.Errorf("unexpected re-run of slot %s", slot.SlotID)
		}
		return "ef567890", nil
	}); err != nil {
		t.Fatal(err)
	}
	if runCalls.Load() != 2 {
		t.Fatalf("expected exactly 2 total executions across restart, got %d", runCalls.Load())
	}

	// Advance clock by 10 minutes without job heartbeat -> Stall Monitor must catch t2__rft__r0!
	now = now.Add(10 * time.Minute)
	stalled := sched2.DetectStalledJobs(5 * time.Minute)
	if len(stalled) != 1 || stalled[0].SlotID != "t2__rft__r0" {
		t.Fatalf("expected stalled job t2__rft__r0 detected, got %+v", stalled)
	}
}
