package sweflow

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

func initTestGitRepo(t *testing.T) string {
	t.Helper()
	repo := t.TempDir()
	runGit := func(args ...string) {
		t.Helper()
		cmd := exec.Command("git", append([]string{"-C", repo}, args...)...)
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("git %v failed: %v (%s)", args, err, string(out))
		}
	}
	runGit("init")
	runGit("config", "user.email", "sweflow-test@example.com")
	runGit("config", "user.name", "SWEFlow Test")
	if err := os.WriteFile(filepath.Join(repo, "README.md"), []byte("# test repo\n"), 0o644); err != nil {
		t.Fatalf("write README.md: %v", err)
	}
	runGit("add", "README.md")
	runGit("commit", "-m", "initial commit")
	return repo
}

func TestCommandWorkerExecutesSubprocessAndDetectsModifiedFiles(t *testing.T) {
	repo := initTestGitRepo(t)
	reqPathMarker := filepath.Join(t.TempDir(), "seen_req_path.txt")

	pyScript := `
import json, os, pathlib, sys
req_file = os.environ["AR_SWE_REQUEST_FILE"]
workdir = os.environ["AR_SWE_WORKDIR"]
assert os.path.isfile(req_file), f"missing request file: {req_file}"
assert os.path.isdir(workdir), f"missing workdir: {workdir}"
req = json.loads(pathlib.Path(req_file).read_text(encoding="utf-8"))
assert req["run_id"] == "run-cmd-01", req
assert req["work_item"]["id"] == "TASK-101", req
assert req["attempt"] == 1, req
assert len(req["injected_assets"]) == 1, req
pathlib.Path(sys.argv[1]).write_text(req_file, encoding="utf-8")
target = pathlib.Path(workdir) / "pkg" / "feature" / "added.go"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text("package feature\n", encoding="utf-8")
readme = pathlib.Path(workdir) / "README.md"
readme.write_text("# test repo\npatched\n", encoding="utf-8")
print(json.dumps({"patch_summary": "created pkg/feature/added.go and updated README.md"}))
`

	worker := &CommandWorker{
		RepoRoot:    repo,
		Argv:        []string{"python3", "-c", pyScript, reqPathMarker},
		UseWorktree: false,
		Timeout:     15 * time.Second,
	}

	res, err := worker.Execute(context.Background(), WorkerRequest{
		RunID: "run-cmd-01",
		WorkItem: WorkItem{
			ID:            "TASK-101",
			Title:         "Add feature file",
			Source:        "human",
			TrustedAuthor: true,
			Prompt:        "Create pkg/feature/added.go",
		},
		Attempt: 1,
		InjectedAssets: []AssetRef{
			{ID: "backend-03-explicit-error-bounds-timeouts-and-race-safety", AssetType: "backend-arch"},
		},
	})
	if err != nil {
		t.Fatalf("CommandWorker.Execute failed: %v", err)
	}

	wantFiles := []string{"README.md", "pkg/feature/added.go"}
	if !slices.Equal(res.ModifiedFiles, wantFiles) {
		t.Fatalf("unexpected ModifiedFiles: got %v, want %v", res.ModifiedFiles, wantFiles)
	}
	if !strings.Contains(res.PatchSummary, "created pkg/feature/added.go") {
		t.Fatalf("unexpected PatchSummary: %q", res.PatchSummary)
	}

	// Ensure temporary WorkerRequest file was cleaned up after Execute returned.
	seenReqBytes, err := os.ReadFile(reqPathMarker)
	if err != nil {
		t.Fatalf("read seen request path marker: %v", err)
	}
	seenReqPath := strings.TrimSpace(string(seenReqBytes))
	if _, statErr := os.Stat(seenReqPath); !errors.Is(statErr, os.ErrNotExist) {
		t.Fatalf("expected temp request file %q to be removed, stat err=%v", seenReqPath, statErr)
	}
}

func TestCommandWorkerUseWorktreeIsolatesAndCleansUp(t *testing.T) {
	repo := initTestGitRepo(t)
	wtMarker := filepath.Join(t.TempDir(), "seen_workdir.txt")

	pyScript := `
import json, os, pathlib, sys
req_file = os.environ["AR_SWE_REQUEST_FILE"]
workdir = os.environ["AR_SWE_WORKDIR"]
req = json.loads(pathlib.Path(req_file).read_text(encoding="utf-8"))
assert req["work_item"]["id"] == "WT-01"
pathlib.Path(sys.argv[1]).write_text(workdir, encoding="utf-8")
out = pathlib.Path(workdir) / "isolated" / "change.txt"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("isolated change\n", encoding="utf-8")
print("isolated worktree edit ok")
`

	worker := &CommandWorker{
		RepoRoot:    repo,
		Argv:        []string{"python3", "-c", pyScript, wtMarker},
		UseWorktree: true,
		Timeout:     15 * time.Second,
	}

	res, err := worker.Execute(context.Background(), WorkerRequest{
		RunID: "run-wt-01",
		WorkItem: WorkItem{
			ID:            "WT-01",
			Title:         "Isolated edit",
			Source:        "ci_failure",
			TrustedAuthor: true,
		},
		Attempt: 1,
	})
	if err != nil {
		t.Fatalf("CommandWorker.Execute with UseWorktree failed: %v", err)
	}

	wantFiles := []string{"isolated/change.txt"}
	if !slices.Equal(res.ModifiedFiles, wantFiles) {
		t.Fatalf("unexpected ModifiedFiles: got %v, want %v", res.ModifiedFiles, wantFiles)
	}

	// Main repository must remain untouched.
	if _, err := os.Stat(filepath.Join(repo, "isolated", "change.txt")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected main repo to remain untouched, stat err=%v", err)
	}

	// Isolated worktree directory must be removed and unregistered from git worktree list.
	seenWorkdirBytes, err := os.ReadFile(wtMarker)
	if err != nil {
		t.Fatalf("read seen workdir marker: %v", err)
	}
	seenWorkdir := strings.TrimSpace(string(seenWorkdirBytes))
	if seenWorkdir == "" || seenWorkdir == repo {
		t.Fatalf("expected isolated workdir distinct from repo %q, got %q", repo, seenWorkdir)
	}
	if _, err := os.Stat(seenWorkdir); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected worktree dir %q to be cleaned up, stat err=%v", seenWorkdir, err)
	}

	wtListCmd := exec.Command("git", "-C", repo, "worktree", "list", "--porcelain")
	wtListOut, err := wtListCmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git worktree list failed: %v (%s)", err, string(wtListOut))
	}
	if strings.Contains(string(wtListOut), seenWorkdir) {
		t.Fatalf("stale worktree still registered in git worktree list:\n%s", string(wtListOut))
	}
}

func TestCommandWorkerTimeoutCancellation(t *testing.T) {
	repo := initTestGitRepo(t)
	worker := &CommandWorker{
		RepoRoot:    repo,
		Argv:        []string{"python3", "-c", "import time; time.sleep(10)"},
		UseWorktree: true,
		Timeout:     150 * time.Millisecond,
	}

	start := time.Now()
	_, err := worker.Execute(context.Background(), WorkerRequest{
		RunID:    "run-timeout-01",
		WorkItem: WorkItem{ID: "TMO-1", Title: "Sleep past timeout", Source: "human", TrustedAuthor: true},
		Attempt:  1,
	})
	elapsed := time.Since(start)
	if err == nil {
		t.Fatal("expected timeout error from slow CommandWorker")
	}
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("expected context.DeadlineExceeded, got: %v", err)
	}
	if elapsed > 5*time.Second {
		t.Fatalf("CommandWorker timeout took too long to abort: %v", elapsed)
	}
}

func TestCommandWorkerConcurrencyAndEngineIntegration(t *testing.T) {
	// Validate concurrency safety under -race across independent repos and Engine integration.
	var wg sync.WaitGroup
	errs := make(chan error, 2)

	for i := 0; i < 2; i++ {
		repo := initTestGitRepo(t)
		runsDir := filepath.Join(t.TempDir(), "runs")
		wg.Add(1)
		go func(idx int, repoDir, outRuns string) {
			defer wg.Done()
			pyScript := `
import os, pathlib
workdir = pathlib.Path(os.environ["AR_SWE_WORKDIR"])
target = workdir / "internal" / "allowed" / "ok.txt"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text("ok\n", encoding="utf-8")
print("worker ok")
`
			eng, err := NewEngine(EngineConfig{
				RepoRoot: repoDir,
				RunsDir:  outRuns,
				Worker: &CommandWorker{
					RepoRoot:    repoDir,
					Argv:        []string{"python3", "-c", pyScript},
					UseWorktree: true,
					Timeout:     15 * time.Second,
				},
				Verifier: scriptVerifier{fn: func(_ int, files []string) ([]GateCheckResult, error) {
					if !slices.Equal(files, []string{"internal/allowed/ok.txt"}) {
						return []GateCheckResult{{Level: "L1", Name: "files", Passed: false, Summary: "unexpected files"}}, nil
					}
					return []GateCheckResult{{Level: "L1", Name: "files", Passed: true, Summary: "ok"}}, nil
				}},
				MaxSelfHealAttempts: 1,
			})
			if err != nil {
				errs <- err
				return
			}
			runID := "run-race-" + string(rune('a'+idx))
			out, err := eng.Run(context.Background(), runID, WorkItem{
				ID:            "RACE-1",
				Title:         "Concurrent worktree worker check",
				Source:        "ci_failure",
				TrustedAuthor: true,
				OwnedPaths:    []string{"internal/allowed"},
			})
			if err != nil {
				errs <- err
				return
			}
			if out.FinalStage != StateDelivered || !out.Proof.Passed {
				errs <- errors.New("expected DELIVERED outcome")
				return
			}
			cps, err := LoadCheckpoints(out.DispatchDir)
			if err != nil {
				errs <- err
				return
			}
			if LastStage(cps) != StateDelivered {
				errs <- errors.New("expected LastStage DELIVERED")
				return
			}
		}(i, repo, runsDir)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Fatalf("concurrent CommandWorker failed: %v", err)
	}
}

func TestLoadCheckpointsAndLastStage(t *testing.T) {
	if got := LastStage(nil); got != "" {
		t.Fatalf("expected empty LastStage for nil slice, got %q", got)
	}
	if got := LastStage([]Checkpoint{}); got != "" {
		t.Fatalf("expected empty LastStage for empty slice, got %q", got)
	}

	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	eng, err := NewEngine(EngineConfig{
		RepoRoot: tmp,
		RunsDir:  runsDir,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			return WorkerResult{ModifiedFiles: []string{"pkg/a.go"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "ok", Passed: true, Summary: "pass"}}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-cp-01", WorkItem{
		ID:            "CP-1",
		Title:         "Checkpoint replay test",
		Source:        "human",
		TrustedAuthor: true,
		OwnedPaths:    []string{"pkg"},
	})
	if err != nil {
		t.Fatalf("Engine.Run: %v", err)
	}

	cps, err := LoadCheckpoints(out.DispatchDir)
	if err != nil {
		t.Fatalf("LoadCheckpoints: %v", err)
	}
	if len(cps) != len(out.Checkpoints) {
		t.Fatalf("checkpoint length mismatch: got %d, want %d", len(cps), len(out.Checkpoints))
	}
	if cps[0].Stage != StateIntake {
		t.Fatalf("expected first stage INTAKE, got %s", cps[0].Stage)
	}
	if got := LastStage(cps); got != StateDelivered {
		t.Fatalf("expected LastStage DELIVERED, got %s", got)
	}

	// Missing checkpoint.json returns os.ErrNotExist.
	if _, err := LoadCheckpoints(filepath.Join(tmp, "missing-dir")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected os.ErrNotExist for missing dispatch dir, got %v", err)
	}

	// Invalid JSON fails cleanly.
	badDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(badDir, "checkpoint.json"), []byte("{not-json"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadCheckpoints(badDir); err == nil {
		t.Fatal("expected parse error for malformed checkpoint.json")
	}

	// Invalid CommandWorker configs fail cleanly.
	if _, err := (&CommandWorker{}).Execute(context.Background(), WorkerRequest{}); err == nil {
		t.Fatal("expected error when RepoRoot is empty")
	}
	if _, err := (&CommandWorker{RepoRoot: tmp}).Execute(context.Background(), WorkerRequest{}); err == nil {
		t.Fatal("expected error when Argv is empty")
	}
}
