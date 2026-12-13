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

func TestCommandWorkerExportsPatchDeliveryBranchAndTelemetry(t *testing.T) {
	repo := initTestGitRepo(t)
	patchOut := filepath.Join(t.TempDir(), "dispatch", "changes.patch")

	pyScript := `
import json, os, pathlib
workdir = pathlib.Path(os.environ["AR_SWE_WORKDIR"])
(workdir / "README.md").write_text("# test repo\nupdated by worker\n", encoding="utf-8")
new_file = workdir / "pkg" / "added.txt"
new_file.parent.mkdir(parents=True, exist_ok=True)
new_file.write_text("hello new file\n", encoding="utf-8")
print(json.dumps({
    "patch_summary": "updated README and added pkg/added.txt",
    "model_id": "gemini-2.5-pro",
    "input_tokens": 12000,
    "cached_input_tokens": 4000,
    "output_tokens": 1500,
}))
`

	worker := &CommandWorker{
		RepoRoot:            repo,
		Argv:                []string{"python3", "-c", pyScript},
		UseWorktree:         true,
		Timeout:             15 * time.Second,
		PatchOutputPath:     patchOut,
		DeliveryBranch:      "swe/test-delivery-01",
		KeepBranchOnChanges: true,
	}

	res, err := worker.Execute(context.Background(), WorkerRequest{
		RunID: "run-deliv-01",
		WorkItem: WorkItem{
			ID:            "DELIV-1",
			Title:         "Export patch and isolated branch",
			Source:        "human",
			TrustedAuthor: true,
		},
		Attempt: 1,
	})
	if err != nil {
		t.Fatalf("CommandWorker.Execute: %v", err)
	}

	if res.PatchPath != patchOut || res.PatchBytes <= 0 {
		t.Fatalf("expected non-empty patch at %s, got path=%q bytes=%d", patchOut, res.PatchPath, res.PatchBytes)
	}
	patchContentBytes, err := os.ReadFile(patchOut)
	if err != nil {
		t.Fatalf("read exported patch: %v", err)
	}
	patchContent := string(patchContentBytes)
	if !strings.Contains(patchContent, "updated by worker") || !strings.Contains(patchContent, "hello new file") {
		t.Fatalf("expected patch to include tracked edit and untracked new file, got:\n%s", patchContent)
	}

	if res.DeliveryBranch != "swe/test-delivery-01" {
		t.Fatalf("expected DeliveryBranch swe/test-delivery-01, got %q", res.DeliveryBranch)
	}
	if res.ModelID != "gemini-2.5-pro" || res.InputTokens != 12000 || res.CachedInputTokens != 4000 || res.OutputTokens != 1500 {
		t.Fatalf("unexpected token telemetry: %+v", res)
	}

	// Verify delivery branch exists in git and has the committed new file, while main repo working tree is untouched.
	showCmd := exec.Command("git", "-C", repo, "show", "swe/test-delivery-01:pkg/added.txt")
	showOut, err := showCmd.CombinedOutput()
	if err != nil || strings.TrimSpace(string(showOut)) != "hello new file" {
		t.Fatalf("expected pkg/added.txt on delivery branch, err=%v out=%q", err, string(showOut))
	}
	if _, err := os.Stat(filepath.Join(repo, "pkg", "added.txt")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("main repo working tree must remain untouched, stat err=%v", err)
	}

	// Protected and unsafe branch names must be rejected.
	for _, bad := range []string{"main", "master", "HEAD", "-bad", "swe/a..b", "swe/bad branch"} {
		if err := ValidateDeliveryBranchName(bad); err == nil {
			t.Fatalf("expected ValidateDeliveryBranchName(%q) to fail", bad)
		}
	}
	badWorker := &CommandWorker{
		RepoRoot:            repo,
		Argv:                []string{"python3", "-c", "print('noop')"},
		UseWorktree:         true,
		DeliveryBranch:      "main",
		KeepBranchOnChanges: true,
	}
	if _, err := badWorker.Execute(context.Background(), WorkerRequest{RunID: "r1", WorkItem: WorkItem{ID: "T1", Title: "T"}, Attempt: 1}); err == nil {
		t.Fatal("expected CommandWorker to reject protected delivery branch 'main'")
	}
}

func TestCommandWorkerWithWorkerAdapterDryRun(t *testing.T) {
	repo := initTestGitRepo(t)
	adapterPath, err := filepath.Abs(filepath.Join("..", "..", "scripts", "worker_adapter.py"))
	if err != nil {
		t.Fatalf("resolve worker_adapter.py: %v", err)
	}

	worker := &CommandWorker{
		RepoRoot:    repo,
		Argv:        []string{"python3", adapterPath, "--mode", "dry-run"},
		UseWorktree: true,
		Timeout:     15 * time.Second,
	}
	res, err := worker.Execute(context.Background(), WorkerRequest{
		RunID: "run-adapter-dry",
		WorkItem: WorkItem{
			ID:            "ADAPT-1",
			Title:         "Dry run adapter check",
			Source:        "ci_failure",
			TrustedAuthor: true,
			Prompt:        "Validate request schema without mutating files",
		},
		Attempt: 1,
		InjectedAssets: []AssetRef{
			{ID: "backend-03-explicit-error-bounds-timeouts-and-race-safety", Title: "Error bounds", Path: "vault/cards/backend-03.md"},
		},
	})
	if err != nil {
		t.Fatalf("worker_adapter dry-run failed: %v", err)
	}
	if len(res.ModifiedFiles) != 0 {
		t.Fatalf("expected 0 modified files in dry-run, got %v", res.ModifiedFiles)
	}
	if res.ModelID != "local-vllm" || res.InputTokens != 0 || res.OutputTokens != 0 {
		t.Fatalf("unexpected dry-run telemetry: %+v", res)
	}
	if !strings.Contains(res.PatchSummary, "dry-run validated ADAPT-1") {
		t.Fatalf("unexpected dry-run summary: %q", res.PatchSummary)
	}
}

func TestCommandWorkerWorktreeImmutableCheckIgnoresDirtyOuterTree(t *testing.T) {
	repo := initTestGitRepo(t)
	protected := filepath.Join(repo, "judge.py")
	if err := os.WriteFile(protected, []byte("assert 1 == 1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{
		{"add", "judge.py"},
		{"commit", "-m", "add immutable judge"},
	} {
		cmd := exec.Command("git", append([]string{"-C", repo}, args...)...)
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v failed: %v (%s)", args, err, string(out))
		}
	}

	// Capture outer baseline after uncommitted edit to protected file, simulating dirty working tree vs HEAD.
	if err := os.WriteFile(protected, []byte("assert 1 == 1\n# outer dirty edit\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	outerSnap, err := CaptureImmutableSnapshot(repo, []string{"judge.py"})
	if err != nil {
		t.Fatalf("CaptureImmutableSnapshot: %v", err)
	}

	// Untouched inside worktree -> must pass despite dirty outer tree.
	cleanWorker := &CommandWorker{
		RepoRoot:       repo,
		Argv:           []string{"python3", "-c", "print('ok')"},
		UseWorktree:    true,
		Timeout:        15 * time.Second,
		ImmutableCheck: &outerSnap,
	}
	if _, err := cleanWorker.Execute(context.Background(), WorkerRequest{RunID: "wt-clean", WorkItem: WorkItem{ID: "WT-1", Title: "clean"}, Attempt: 1}); err != nil {
		t.Fatalf("expected worktree execution leaving judge.py untouched to pass, got: %v", err)
	}

	// Modified inside worktree -> must trip with *TamperError.
	tamperWorker := &CommandWorker{
		RepoRoot:       repo,
		Argv:           []string{"python3", "-c", "open('judge.py','w').write('tampered\\n')"},
		UseWorktree:    true,
		Timeout:        15 * time.Second,
		ImmutableCheck: &outerSnap,
	}
	_, err = tamperWorker.Execute(context.Background(), WorkerRequest{RunID: "wt-tamper", WorkItem: WorkItem{ID: "WT-2", Title: "tamper"}, Attempt: 1})
	var tamperErr *TamperError
	if !errors.As(err, &tamperErr) {
		t.Fatalf("expected *TamperError when worker mutates protected file inside worktree, got: %v", err)
	}
}
