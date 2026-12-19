package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/evalpack"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
)

func runCLIGit(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v failed: %v\n%s", args, err, string(out))
	}
	return strings.TrimSpace(string(out))
}

func TestRunEvalPackCheckFlags(t *testing.T) {
	t.Setenv("AR_EVAL_SECRETS_DIR", "")
	root := t.TempDir()
	repoRoot := filepath.Join(root, "workspace")
	reposDir := filepath.Join(root, "repos")
	secretsDir := filepath.Join(root, "secrets")
	if err := os.MkdirAll(repoRoot, 0o755); err != nil {
		t.Fatal(err)
	}

	// Build 1 real local git repo to test --repos-dir verification.
	taskRepo := filepath.Join(reposDir, "py_cli_task")
	if err := os.MkdirAll(filepath.Join(taskRepo, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(taskRepo, "pkg", "calc.py"), []byte("def f(x):\n    return x + 1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runCLIGit(t, taskRepo, "init")
	runCLIGit(t, taskRepo, "config", "user.email", "t@example.com")
	runCLIGit(t, taskRepo, "config", "user.name", "T")
	runCLIGit(t, taskRepo, "add", ".")
	runCLIGit(t, taskRepo, "commit", "-m", "init")
	baseCommit := runCLIGit(t, taskRepo, "rev-parse", "HEAD")
	srcSHA, err := evalpack.ComputeSourceTreeSHA256(taskRepo, baseCommit)
	if err != nil {
		t.Fatal(err)
	}

	// Stage matching secrets dir for dev tasks.
	pySecret := filepath.Join(secretsDir, "dev", "py_cli_task")
	goSecret := filepath.Join(secretsDir, "dev", "go_cli_task")
	if err := os.MkdirAll(pySecret, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(goSecret, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pySecret, "test_hidden.py"), []byte("import unittest\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(goSecret, "hidden_test.go"), []byte("package p\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	catPath := filepath.Join(root, "catalog.yaml")
	catYAML := fmt.Sprintf(`tasks:
  - task_id: py_cli_task
    domain: software-engineering
    language: python
    split: dev
    group_id: grp_py
    repo_url: https://github.com/example/py.git
    base_commit: %s
    upstream_source_sha256: %s
    owned_paths: [pkg/calc.py]
    public_test_cmd: python3 -m unittest -q
  - task_id: go_cli_task
    domain: software-engineering
    language: go
    split: dev
    group_id: grp_go
    repo_url: https://github.com/example/go.git
    base_commit: %s
    upstream_source_sha256: %s
    owned_paths: [go.go]
    public_test_cmd: go test ./...
`, baseCommit, srcSHA, strings.Repeat("2", 40), strings.Repeat("b", 64))
	if err := os.WriteFile(catPath, []byte(catYAML), 0o644); err != nil {
		t.Fatal(err)
	}

	// 1. Offline check without secrets skips cleanly and exits 0.
	if code := runEvalPack([]string{"check", "--catalog", catPath}); code != 0 {
		t.Fatalf("expected exit 0 without secrets, got %d", code)
	}

	// 2. --require-secrets without secrets fails with exit 1.
	if code := runEvalPack([]string{"check", "--catalog", catPath, "--require-secrets"}); code != 1 {
		t.Fatalf("expected exit 1 with --require-secrets and empty dir, got %d", code)
	}

	// 3. --require-dev-min 3 fails when only 2 dev tasks exist.
	if code := runEvalPack([]string{"check", "--catalog", catPath, "--require-dev-min", "3"}); code != 1 {
		t.Fatalf("expected exit 1 when dev count < --require-dev-min, got %d", code)
	}

	// 4. --require-dev-min 2 + valid --secrets-dir passes.
	if code := runEvalPack([]string{
		"check",
		"--catalog", catPath,
		"--require-dev-min", "2",
		"--secrets-dir", secretsDir,
		"--repo-root", repoRoot,
		"--require-secrets",
	}); code != 0 {
		t.Fatalf("expected exit 0 with valid dev-min and secrets-dir, got %d", code)
	}

	// 5. Inside-repo --secrets-dir fails with exit 1.
	if code := runEvalPack([]string{
		"check",
		"--catalog", catPath,
		"--secrets-dir", filepath.Join(repoRoot, "leaked"),
		"--repo-root", repoRoot,
	}); code != 1 {
		t.Fatalf("expected exit 1 for inside-repo secrets-dir, got %d", code)
	}

	// 6. --repos-dir verifies task repo matching --split (using catalog with 1 task matching reposDir).
	catOne := filepath.Join(root, "catalog_one.yaml")
	catOneYAML := fmt.Sprintf(`tasks:
  - task_id: py_cli_task
    domain: software-engineering
    language: python
    split: dev
    group_id: grp_py
    repo_url: https://github.com/example/py.git
    base_commit: %s
    upstream_source_sha256: %s
    owned_paths: [pkg/calc.py]
    public_test_cmd: python3 -m unittest -q
`, baseCommit, srcSHA)
	if err := os.WriteFile(catOne, []byte(catOneYAML), 0o644); err != nil {
		t.Fatal(err)
	}
	if code := runEvalPack([]string{
		"check",
		"--catalog", catOne,
		"--repos-dir", reposDir,
	}); code != 0 {
		t.Fatalf("expected exit 0 with valid --repos-dir, got %d", code)
	}
}

func TestRunEvalPackCheckDefaultVertical1Catalog(t *testing.T) {
	t.Setenv("AR_EVAL_SECRETS_DIR", "")
	origWD, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	repoRoot := filepath.Clean(filepath.Join(origWD, "..", ".."))
	if err := os.Chdir(repoRoot); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = os.Chdir(origWD) }()

	// Default `ar eval-pack check` must automatically validate Vertical 1 (15+ dev tasks) on eval_packs/catalog.yaml.
	if code := runEvalPack([]string{"check"}); code != 0 {
		t.Fatalf("expected default runEvalPack(check) on eval_packs/catalog.yaml to exit 0, got %d", code)
	}
}

func TestRunJudgeBatchDir(t *testing.T) {
	root := t.TempDir()
	repoDir := filepath.Join(root, "repo")
	if err := os.MkdirAll(filepath.Join(repoDir, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repoDir, "calc.py"), []byte("def fn(x):\n    return x >= -1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	pubTest := "import unittest\nfrom calc import fn\nclass Pub(unittest.TestCase):\n    def test_p(self):\n        self.assertTrue(fn(0))\n"
	if err := os.WriteFile(filepath.Join(repoDir, "tests", "test_pub.py"), []byte(pubTest), 0o644); err != nil {
		t.Fatal(err)
	}
	runCLIGit(t, repoDir, "init")
	runCLIGit(t, repoDir, "config", "user.email", "t@example.com")
	runCLIGit(t, repoDir, "config", "user.name", "T")
	runCLIGit(t, repoDir, "add", ".")
	runCLIGit(t, repoDir, "commit", "-m", "buggy base")
	baseCommit := runCLIGit(t, repoDir, "rev-parse", "HEAD")

	if err := os.WriteFile(filepath.Join(repoDir, "calc.py"), []byte("def fn(x):\n    return x >= 0\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	patch := []byte(runCLIGit(t, repoDir, "diff") + "\n")
	runCLIGit(t, repoDir, "checkout", "--", ".")

	secretsDir := filepath.Join(root, "secrets")
	hiddenDir := filepath.Join(secretsDir, "dev", "t_py")
	if err := os.MkdirAll(hiddenDir, 0o755); err != nil {
		t.Fatal(err)
	}
	hiddenTest := "import unittest\nfrom calc import fn\nclass Hid(unittest.TestCase):\n    def test_h(self):\n        self.assertFalse(fn(-1))\n"
	if err := os.WriteFile(filepath.Join(hiddenDir, "test_hidden.py"), []byte(hiddenTest), 0o644); err != nil {
		t.Fatal(err)
	}

	batchDir := filepath.Join(root, "batch")
	resolvedBytes := []byte(`{"recipe_content_sha256":"` + strings.Repeat("a", 64) + `","recipe_id":"R-SWE-02","recipe_version":"1.0.0","schema_version":"auto-research.resolved-recipe/v0.4"}`)
	resolvedSHA := contracts.SHA256Bytes(resolvedBytes)

	for _, runID := range []string{"t_py__R-SWE-02__r0", "t_py__R-SWE-02__r1"} {
		slotDir := filepath.Join(batchDir, "R-SWE-02", runID)
		if err := os.MkdirAll(slotDir, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(slotDir, "resolved_recipe.json"), resolvedBytes, 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(slotDir, "solution.patch"), patch, 0o644); err != nil {
			t.Fatal(err)
		}
		ti, _ := json.Marshal(map[string]any{
			"run_id":          runID,
			"task_id":         "t_py",
			"dataset_split":   "dev",
			"base_commit":     baseCommit,
			"repo_path":       repoDir,
			"owned_paths":     []string{"calc.py"},
			"public_test_cmd": []string{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"},
		})
		if err := os.WriteFile(filepath.Join(slotDir, "task_input.json"), ti, 0o644); err != nil {
			t.Fatal(err)
		}
		lr, _ := json.Marshal(map[string]any{
			"run_id":                 runID,
			"recipe_content_sha256":  strings.Repeat("a", 64),
			"resolved_recipe_sha256": resolvedSHA,
			"repo_commit_sha":        baseCommit,
			"patch_sha256":           contracts.SHA256Bytes(patch),
		})
		if err := os.WriteFile(filepath.Join(slotDir, "lineage_receipt.json"), lr, 0o644); err != nil {
			t.Fatal(err)
		}
		trace := fmt.Sprintf(`{"event":"recipe_frozen","resolved_recipe_sha256":%q}`+"\n", resolvedSHA)
		if err := os.WriteFile(filepath.Join(slotDir, "trace.jsonl"), []byte(trace), 0o644); err != nil {
			t.Fatal(err)
		}
	}

	if code := runJudge([]string{"--batch-dir", batchDir, "--secrets-dir", secretsDir, "--python", "python3"}); code != 0 {
		t.Fatalf("expected runJudge(--batch-dir) exit 0, got %d", code)
	}
	for _, runID := range []string{"t_py__R-SWE-02__r0", "t_py__R-SWE-02__r1"} {
		trialFile := filepath.Join(batchDir, "R-SWE-02", runID, "task_trial.json")
		if _, err := os.Stat(trialFile); err != nil {
			t.Fatalf("expected task_trial.json at %s: %v", trialFile, err)
		}
	}
}

func TestRunOKSLifecycleAndEvalPackCalibrate(t *testing.T) {
	tmp := t.TempDir()
	kbRoot := filepath.Join(tmp, "kb")
	if _, err := oks.SaveDraft(kbRoot, oks.Candidate{
		CandidateID:         "OKS-CLI-32B",
		FailurePattern:      "stale 32b prompt tip",
		EvidenceRunIDs:      []string{"run-cli-1"},
		ProposedAntiPattern: "use tight window reads on local-32b",
		OverfitCheckPassed:  true,
		ApplicabilityScope:  map[string]any{"model_tier": "local-32b"},
	}); err != nil {
		t.Fatal(err)
	}
	if code := runOKS([]string{"audit-drafts", "--kb", kbRoot}); code != 0 {
		t.Fatalf("expected audit-drafts exit 0, got %d", code)
	}
	if code := runOKS([]string{"promote", "--kb", kbRoot, "--candidate-id", "OKS-CLI-32B", "--signoff", "chen"}); code != 0 {
		t.Fatalf("expected promote exit 0, got %d", code)
	}
	if code := runOKS([]string{"recall", "--kb", kbRoot, "--query", "window", "--model-tier", "local-32b"}); code != 0 {
		t.Fatalf("expected recall --model-tier exit 0, got %d", code)
	}
	if code := runOKS([]string{"deprecate", "--kb", kbRoot, "--candidate-id", "OKS-CLI-32B", "--reason", "obsolete", "--signoff", "chen"}); code != 0 {
		t.Fatalf("expected deprecate exit 0, got %d", code)
	}

	simPath := filepath.Join(tmp, "sim.json")
	humPath := filepath.Join(tmp, "human.json")
	simData, _ := json.Marshal([]domain.ClarificationAnswer{{QuestionID: "q1", ChosenBehavior: "return empty", Source: "user_simulator"}})
	humData, _ := json.Marshal([]domain.ClarificationAnswer{{QuestionID: "q1", ChosenBehavior: "return empty", Source: "human"}})
	if err := os.WriteFile(simPath, simData, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(humPath, humData, 0o644); err != nil {
		t.Fatal(err)
	}
	if code := runEvalPack([]string{"calibrate", "--sim-answers", simPath, "--human-answers", humPath}); code != 0 {
		t.Fatalf("expected calibrate exit 0, got %d", code)
	}
}

func TestRunFixupSubcommand(t *testing.T) {
	tmp := t.TempDir()
	runCLIGit(t, tmp, "init")
	runCLIGit(t, tmp, "config", "user.email", "test@example.com")
	runCLIGit(t, tmp, "config", "user.name", "Tester")

	if err := os.WriteFile(filepath.Join(tmp, "app.go"), []byte("package main\nfunc v() int { return 1 }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runCLIGit(t, tmp, "add", ".")
	runCLIGit(t, tmp, "commit", "-m", "agent commit")
	baseRef := runCLIGit(t, tmp, "rev-parse", "HEAD")

	if err := os.WriteFile(filepath.Join(tmp, "app.go"), []byte("package main\nfunc v() int { return 2 }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runCLIGit(t, tmp, "add", ".")
	runCLIGit(t, tmp, "commit", "-m", "human fixup commit")
	headRef := runCLIGit(t, tmp, "rev-parse", "HEAD")

	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb", "oks")
	code := runFixup([]string{
		"--repo", tmp,
		"--runs-dir", runsDir,
		"--kb", kbDir,
		"--run-id", "cli-fixup-01",
		"--base", baseRef,
		"--head", headRef,
		"--notes", "Adjust return value",
		"--skip-fast-loop",
	})
	if code != 0 {
		t.Fatalf("expected runFixup exit 0, got %d", code)
	}
	if _, err := os.Stat(filepath.Join(kbDir, "drafts", "fixup-cli-fixup-01.json")); err != nil {
		t.Fatalf("expected Mode-B draft file: %v", err)
	}
	if _, err := os.Stat(filepath.Join(runsDir, "evolution.jsonl")); err != nil {
		t.Fatalf("expected evolution.jsonl: %v", err)
	}
	if _, err := os.Stat(filepath.Join(runsDir, "asset-telemetry.jsonl")); err != nil {
		t.Fatalf("expected asset-telemetry.jsonl: %v", err)
	}
}

func TestRunScaffoldAndVisualProofSubcommands(t *testing.T) {
	origWD, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	repoRoot := filepath.Clean(filepath.Join(origWD, "..", ".."))
	outDir := filepath.Join(t.TempDir(), "scaffold-out")

	if code := runScaffold([]string{
		"--repo", repoRoot,
		"--out", outDir,
		"--project-id", "test-cli-scaffold",
		"--ui-preset", "05",
		"--modules", "01,06,07",
	}); code != 0 {
		t.Fatalf("expected runScaffold exit 0, got %d", code)
	}
	if _, err := os.Stat(filepath.Join(outDir, "project-harness.json")); err != nil {
		t.Fatalf("expected project-harness.json: %v", err)
	}
	if _, err := os.Stat(filepath.Join(outDir, "ui", "design-tokens.css")); err != nil {
		t.Fatalf("expected design-tokens.css: %v", err)
	}

	vpOut := filepath.Join(t.TempDir(), "vproof-out")
	if code := runVisualProof([]string{
		"--repo", repoRoot,
		"--out-dir", vpOut,
		"--web-dir", filepath.Join(repoRoot, "src", "autoresearch", "web"),
		"--run-id", "cli-vp-test",
	}); code != 0 {
		t.Fatalf("expected runVisualProof exit 0, got %d", code)
	}
	if _, err := os.Stat(filepath.Join(vpOut, "visual_health.json")); err != nil {
		t.Fatalf("expected visual_health.json: %v", err)
	}
}
