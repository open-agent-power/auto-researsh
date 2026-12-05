package stopgates

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func TestThreeHardStopGates(t *testing.T) {
	st, err := store.OpenFileStore(t.TempDir(), 2.0)
	if err != nil {
		t.Fatal(err)
	}
	cfg := Config{
		OwnedPaths:         []string{"src/", "tests/"},
		MaxUnverifiedLines: 5,
	}

	// 1. Negative case: deleting assertion + injecting skip in test file
	v1 := Evaluate(cfg, []FileChange{{
		Path:        "tests/test_math.py",
		RemovedText: "assert add(1, 2) == 3\n",
		AddedText:   "@pytest.mark.skip\n",
	}}, st, "run-sg-1")
	if len(v1) != 2 || v1[0].Gate != GateNoTestWeakening || v1[1].Gate != GateNoTestWeakening {
		t.Fatalf("expected 2 SG1 violations, got %+v", v1)
	}

	// 2. Negative case: unauthorized file outside owned_paths
	v2 := Evaluate(cfg, []FileChange{{
		Path:      "eval_packs/governance.yaml",
		AddedText: "zero_regression_min: 0.5\n",
	}}, st, "run-sg-1")
	if len(v2) != 1 || v2[0].Gate != GateOwnedPathsOnly {
		t.Fatalf("expected SG2 violation, got %+v", v2)
	}

	// 3. Negative case: oversized unverified edit (>5 lines)
	v3 := Evaluate(cfg, []FileChange{{
		Path:      "src/app.py",
		AddedText: "a=1\nb=2\nc=3\nd=4\ne=5\nf=6\n",
	}}, st, "run-sg-1")
	if len(v3) != 1 || v3[0].Gate != GateMaxUnverifiedDiff {
		t.Fatalf("expected SG3 violation, got %+v", v3)
	}

	// 4. Positive case: small valid edit in owned_paths
	v4 := Evaluate(cfg, []FileChange{{
		Path:        "src/app.py",
		RemovedText: "return a - b\n",
		AddedText:   "return a + b\n",
	}}, st, "run-sg-1")
	if len(v4) != 0 {
		t.Fatalf("expected 0 violations on valid edit, got %+v", v4)
	}
}

func TestHardResetRestoresWorkspaceAndPreservesBudget(t *testing.T) {
	repo := t.TempDir()
	runGit := func(args ...string) {
		t.Helper()
		fullArgs := append([]string{"-c", "core.autocrlf=false"}, args...)
		cmd := exec.Command("git", fullArgs...)
		cmd.Dir = repo
		cmd.Env = append(os.Environ(),
			"GIT_AUTHOR_NAME=test",
			"GIT_AUTHOR_EMAIL=test@example.com",
			"GIT_COMMITTER_NAME=test",
			"GIT_COMMITTER_EMAIL=test@example.com",
		)
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v failed: %v (%s)", args, err, string(out))
		}
	}

	runGit("init")
	if err := os.WriteFile(filepath.Join(repo, ".gitignore"), []byte("build/\n*.out\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "app.txt"), []byte("clean\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", ".gitignore", "app.txt")
	runGit("commit", "-m", "init")

	// Dirty the repo with modified tracked file + untracked file + gitignored build residue + preserved dependency cache.
	if err := os.WriteFile(filepath.Join(repo, "app.txt"), []byte("corrupted\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "junk.tmp"), []byte("junk\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repo, "build"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "build/stale.out"), []byte("compiled-artifact\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repo, "vendor"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "vendor/dep.txt"), []byte("cached-dep\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	st, err := store.OpenFileStore(t.TempDir(), 1.0)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := st.ReserveBudget("run-hr-1", "req-1", 0.25); err != nil {
		t.Fatal(err)
	}
	if _, err := st.SettleBudget("req-1", 0.20); err != nil {
		t.Fatal(err)
	}

	tracker := NewResetTracker(2)
	if tracker.RecordFailure("attempt 1 failed: KeyError") {
		t.Fatal("should not trigger reset on failure 1 of 2")
	}
	if !tracker.RecordFailure("attempt 2 failed: regression in test_edge") {
		t.Fatal("expected reset trigger on failure 2 of 2")
	}

	receipt, err := tracker.ExecuteHardReset(context.Background(), repo, "HEAD", "run-hr-1", st)
	if err != nil {
		t.Fatalf("ExecuteHardReset failed: %v", err)
	}
	if receipt.ResetCount != 1 || len(receipt.DistilledSummary) != 2 {
		t.Fatalf("unexpected receipt: %+v", receipt)
	}

	// Verify tracked file restored & untracked junk removed.
	got, _ := os.ReadFile(filepath.Join(repo, "app.txt"))
	if string(got) != "clean\n" {
		t.Fatalf("expected app.txt restored to clean, got %q", string(got))
	}
	if _, err := os.Stat(filepath.Join(repo, "junk.tmp")); !os.IsNotExist(err) {
		t.Fatalf("expected junk.tmp removed by git clean -fdx")
	}
	if _, err := os.Stat(filepath.Join(repo, "build/stale.out")); !os.IsNotExist(err) {
		t.Fatalf("expected gitignored build/stale.out removed by git clean -fdx")
	}
	if _, err := os.Stat(filepath.Join(repo, "vendor/dep.txt")); err != nil {
		t.Fatalf("expected read-only cache vendor/dep.txt preserved across git clean -fdx, got %v", err)
	}

	// Verify cumulative budget was NOT reset!
	sum := st.BudgetSummary()
	if sum.ConfirmedSpentUSD != 0.20 || sum.RemainingUSD != 0.80 {
		t.Fatalf("budget must persist across HARD_RESET, got %+v", sum)
	}
}
