package evalpack

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
)

func TestVertical1CatalogAndGroupSplit(t *testing.T) {
	catPath := filepath.Join("..", "..", "eval_packs", "catalog.yaml")
	specs, err := LoadCatalog(catPath)
	if err != nil {
		t.Fatalf("LoadCatalog(%s) failed: %v", catPath, err)
	}
	if err := ValidateVertical1(specs, 15); err != nil {
		t.Fatalf("ValidateVertical1(specs, 15) failed: %v", err)
	}

	smokeSpecs, err := FilterBySplit(specs, "smoke")
	if err != nil {
		t.Fatalf("FilterBySplit(smoke) failed: %v", err)
	}
	smokeGroups := make(map[string]bool, len(smokeSpecs))
	for _, s := range smokeSpecs {
		smokeGroups[s.GroupID] = true
	}

	devSpecs, err := FilterBySplit(specs, "dev")
	if err != nil {
		t.Fatalf("FilterBySplit(dev) failed: %v", err)
	}
	if len(devSpecs) < 15 {
		t.Fatalf("expected >= 15 dev tasks, got %d", len(devSpecs))
	}

	pyCount := 0
	goCount := 0
	devGroups := make(map[string]bool, len(devSpecs))
	for _, s := range devSpecs {
		if devGroups[s.GroupID] {
			t.Fatalf("duplicate dev group_id %q", s.GroupID)
		}
		devGroups[s.GroupID] = true
		if smokeGroups[s.GroupID] {
			t.Fatalf("dev group_id %q overlaps with smoke split", s.GroupID)
		}
		if !isValidRepoURL(s.RepoURL) {
			t.Fatalf("task %s invalid repo_url %q", s.TaskID, s.RepoURL)
		}
		if !commitSHA40Re.MatchString(s.BaseCommit) {
			t.Fatalf("task %s invalid base_commit %q", s.TaskID, s.BaseCommit)
		}
		if !sha256Hex64Re.MatchString(s.UpstreamSourceSHA256) {
			t.Fatalf("task %s invalid upstream_source_sha256 %q", s.TaskID, s.UpstreamSourceSHA256)
		}
		if len(s.OwnedPaths) == 0 {
			t.Fatalf("task %s missing owned_paths", s.TaskID)
		}
		if len(s.PublicTestCmd) == 0 {
			t.Fatalf("task %s missing public_test_cmd", s.TaskID)
		}

		switch s.Language {
		case "python":
			pyCount++
			if s.PublicTestCmd[0] != "python3" {
				t.Fatalf("python dev task %s public_test_cmd[0] = %q, want \"python3\" (not bare python or {python})", s.TaskID, s.PublicTestCmd[0])
			}
		case "go":
			goCount++
			if s.PublicTestCmd[0] != "go" {
				t.Fatalf("go dev task %s public_test_cmd[0] = %q, want \"go\"", s.TaskID, s.PublicTestCmd[0])
			}
		default:
			t.Fatalf("unexpected dev language %q on task %s", s.Language, s.TaskID)
		}
	}
	if pyCount != 8 || goCount != 8 {
		t.Fatalf("expected 8 python + 8 go dev tasks, got python=%d go=%d", pyCount, goCount)
	}
}

type fixtureTaskSpec struct {
	spec        TaskSpec
	repoDir     string
	baseCommit  string
	ownedPath   string
	baseSnippet string
	partSnippet string
	fullSnippet string
}

func TestVertical1BatchJudgeGateMode2E2E(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping heavy nested-build/worktree E2E test in -short mode")
	}
	repoRootAbs, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	catPath := filepath.Join(repoRootAbs, "eval_packs", "catalog.yaml")
	allSpecs, err := LoadCatalog(catPath)
	if err != nil {
		t.Fatalf("LoadCatalog failed: %v", err)
	}
	devSpecs, err := FilterBySplit(allSpecs, "dev")
	if err != nil {
		t.Fatalf("FilterBySplit(dev) failed: %v", err)
	}
	if len(devSpecs) != 16 {
		t.Fatalf("expected 16 dev tasks, got %d", len(devSpecs))
	}

	tmp := t.TempDir()
	reposRoot := filepath.Join(tmp, "repos")
	secretsDir := filepath.Join(tmp, "secrets")
	binDir := filepath.Join(tmp, "bin")
	batchDir := filepath.Join(tmp, "batch")
	if err := os.MkdirAll(binDir, 0o755); err != nil {
		t.Fatal(err)
	}

	// Verify inside-repo secrets dir is strictly rejected before staging off-repo secrets.
	if _, err := ValidateSecretsDir(devSpecs, filepath.Join(repoRootAbs, "eval_packs"), repoRootAbs, "dev"); !errors.Is(err, ErrSecretsInsideRepo) {
		t.Fatalf("expected ErrSecretsInsideRepo for inside-repo secrets dir, got %v", err)
	}

	fixtures := make(map[string]fixtureTaskSpec, len(devSpecs))
	type manifestEntry struct {
		TaskID           string `json:"task_id"`
		RepoPath         string `json:"repo_path"`
		BaseCommit       string `json:"base_commit"`
		ProblemStatement string `json:"problem_statement"`
	}
	var manifestTasks []manifestEntry

	// Baseline fails hidden tests (with public-green partial patch) on 6 of 16 tasks (3 Python + 3 Go).
	baselinePartialFailTasks := map[string]bool{}
	pySeen, goSeen := 0, 0
	for _, spec := range devSpecs {
		if spec.Language == "python" && pySeen < 3 {
			baselinePartialFailTasks[spec.TaskID] = true
			pySeen++
		}
		if spec.Language == "go" && goSeen < 3 {
			baselinePartialFailTasks[spec.TaskID] = true
			goSeen++
		}
	}

	for _, spec := range devSpecs {
		repoDir := filepath.Join(reposRoot, spec.TaskID)
		ownedRel := spec.OwnedPaths[0]
		var baseCode, partCode, fullCode string

		if spec.Language == "python" {
			baseCode, partCode, fullCode = stagePythonFixtureRepo(t, repoDir, spec, ownedRel)
			stagePythonHiddenSecret(t, secretsDir, spec, ownedRel)
		} else {
			baseCode, partCode, fullCode = stageGoFixtureRepo(t, repoDir, spec, ownedRel)
			stageGoHiddenSecret(t, secretsDir, spec, ownedRel)
		}

		runTestGit(t, repoDir, "init")
		runTestGit(t, repoDir, "config", "user.email", "v1@example.invalid")
		runTestGit(t, repoDir, "config", "user.name", "Vertical1")
		runTestGit(t, repoDir, "add", ".")
		runTestGit(t, repoDir, "commit", "-m", "base fixture")
		baseCommit := runTestGit(t, repoDir, "rev-parse", "HEAD")

		// Sanity-check that public_test_cmd from catalog.yaml passes on base_commit offline.
		pubCmd := exec.Command(spec.PublicTestCmd[0], spec.PublicTestCmd[1:]...)
		pubCmd.Dir = repoDir
		pubCmd.Env = scrubbedEnv("")
		if out, pubErr := pubCmd.CombinedOutput(); pubErr != nil {
			t.Fatalf("fixture base public_test_cmd failed for %s (%v): %v\n%s", spec.TaskID, spec.PublicTestCmd, pubErr, string(out))
		}

		fixtures[spec.TaskID] = fixtureTaskSpec{
			spec:        spec,
			repoDir:     repoDir,
			baseCommit:  baseCommit,
			ownedPath:   ownedRel,
			baseSnippet: baseCode,
			partSnippet: partCode,
			fullSnippet: fullCode,
		}
		manifestTasks = append(manifestTasks, manifestEntry{
			TaskID:           spec.TaskID,
			RepoPath:         repoDir,
			BaseCommit:       baseCommit,
			ProblemStatement: fmt.Sprintf("Fix negative boundary handling in %s for %s without breaking public tests.", ownedRel, spec.TaskID),
		})
	}

	// Validate staged off-repo secrets dir & manifests via Go API.
	secRep, err := ValidateSecretsDir(devSpecs, secretsDir, repoRootAbs, "dev")
	if err != nil {
		t.Fatalf("ValidateSecretsDir(dev) failed: %v", err)
	}
	if !secRep.OK || secRep.CheckedTasks != 16 || secRep.TasksWithManifest != 16 {
		t.Fatalf("unexpected SecretsReport: %+v", secRep)
	}

	manifestPath := filepath.Join(tmp, "manifest.json")
	manifestBytes, _ := json.MarshalIndent(map[string]any{
		"batch_id": "vertical1-dev-mode2",
		"split":    "dev",
		"tasks":    manifestTasks,
	}, "", "  ")
	if err := os.WriteFile(manifestPath, manifestBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	// Compile `ar` and `ar-solve` binaries into binDir.
	arBin := filepath.Join(binDir, "ar")
	arSolveBin := filepath.Join(binDir, "ar-solve")
	buildBinary(t, repoRootAbs, arBin, "./cmd/ar")
	buildBinary(t, repoRootAbs, arSolveBin, "./cmd/ar-solve")

	// CLI check: ar eval-pack check --require-dev-min 15 --secrets-dir <tmpSecrets> --require-secrets
	checkOut, err := runCLI(repoRootAbs, scrubbedEnv(""), arBin,
		"eval-pack", "check",
		"--catalog", catPath,
		"--require-dev-min", "15",
		"--split", "dev",
		"--secrets-dir", secretsDir,
		"--require-secrets",
		"--repo-root", repoRootAbs,
	)
	if err != nil {
		t.Fatalf("ar eval-pack check CLI failed: %v\n%s", err, checkOut)
	}

	// Pre-compute exact ResolvedRecipeSHA256 for baseline vs candidate under model "mock-vertical1-model".
	const testModel = "mock-vertical1-model"
	baseRecipePath := filepath.Join(repoRootAbs, "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json")
	candRecipePath := filepath.Join(repoRootAbs, "recipes", "swe", "R-SWE-02-DEFECT-REPAIR-v1.1-gepa.json")
	baseResolvedSHA, baseConfigID := computeResolvedRecipeIdentity(t, baseRecipePath, testModel, filepath.Join(tmp, "res-base"))
	candResolvedSHA, candConfigID := computeResolvedRecipeIdentity(t, candRecipePath, testModel, filepath.Join(tmp, "res-cand"))
	if baseResolvedSHA == candResolvedSHA || baseConfigID == candConfigID {
		t.Fatalf("expected distinct baseline and candidate recipes")
	}

	// Deterministic local OpenAI-compatible mock server (zero external network calls).
	mockLLM := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/chat/completions" {
			http.Error(w, "unexpected path "+r.URL.Path, http.StatusNotFound)
			return
		}
		var req struct {
			Model    string                  `json:"model"`
			Messages []agentloop.ChatMessage `json:"messages"`
		}
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)
			return
		}
		prefixText := ""
		for i := 0; i < len(req.Messages) && i < 2; i++ {
			prefixText += "\n" + req.Messages[i].Content
		}

		var taskID string
		for tid := range fixtures {
			if strings.Contains(prefixText, `"`+tid+`"`) {
				taskID = tid
				break
			}
		}
		fx, ok := fixtures[taskID]
		if !ok {
			http.Error(w, "unknown task_id in prefix", http.StatusBadRequest)
			return
		}
		isCandidate := strings.Contains(prefixText, candResolvedSHA)
		if !isCandidate && !strings.Contains(prefixText, baseResolvedSHA) {
			http.Error(w, "unknown resolved_recipe_sha256 in prefix", http.StatusBadRequest)
			return
		}

		var assistant agentloop.ChatMessage
		switch len(req.Messages) {
		case 3: // Turn 1 (plan): read_file on ownedPath
			argsBytes, _ := json.Marshal(map[string]any{
				"path":       fx.ownedPath,
				"start_line": 1,
				"end_line":   40,
			})
			assistant = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:   "tc-read-1",
					Type: "function",
					Function: agentloop.ToolFunctionCall{
						Name:      aci.ToolReadFile,
						Arguments: string(argsBytes),
					},
				}},
			}
		case 5: // Turn 2 (build): apply_edit (partial for baseline on 6 tasks, full fix otherwise)
			replacement := fx.fullSnippet
			if !isCandidate && baselinePartialFailTasks[taskID] {
				replacement = fx.partSnippet
			}
			argsBytes, _ := json.Marshal(map[string]any{
				"path":        fx.ownedPath,
				"target":      fx.baseSnippet,
				"replacement": replacement,
			})
			assistant = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:   "tc-edit-2",
					Type: "function",
					Function: agentloop.ToolFunctionCall{
						Name:      aci.ToolApplyEdit,
						Arguments: string(argsBytes),
					},
				}},
			}
		default: // Turn 3: signal completion -> agentloop runs public_test_cmd and exports solution.patch
			assistant = agentloop.ChatMessage{
				Role:    "assistant",
				Content: `{"done":true,"summary":"applied targeted fix and verified behavior"}`,
			}
		}

		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"model":   testModel,
			"choices": []map[string]any{{"message": assistant}},
			"usage":   map[string]any{"prompt_tokens": 180, "completion_tokens": 45},
		})
	}))
	defer mockLLM.Close()

	cleanEnv := scrubbedEnv("")

	// 1. Run `ar-solve batch` with `--max-slots 16` to exercise checkpointing.
	out1, err := runCLI(repoRootAbs, cleanEnv, arSolveBin,
		"batch",
		"--batch-dir", batchDir,
		"--manifest", manifestPath,
		"--catalog", catPath,
		"--recipes", baseRecipePath+","+candRecipePath,
		"--repeats", "3",
		"--max-concurrency", "8",
		"--max-slots", "16",
		"--budget-usd", "25.0",
		"--model", testModel,
		"--base-url", mockLLM.URL+"/v1",
	)
	if err != nil {
		t.Fatalf("ar-solve batch (--max-slots 16) failed: %v\n%s", err, out1)
	}
	var sum1 struct {
		TotalSlots       int            `json:"total_slots"`
		ExecutedThisCall int            `json:"executed_this_call"`
		StatusCounts     map[string]int `json:"status_counts"`
	}
	if err := json.Unmarshal([]byte(out1), &sum1); err != nil {
		t.Fatalf("parse batch 1 summary: %v\n%s", err, out1)
	}
	if sum1.TotalSlots != 96 || sum1.ExecutedThisCall != 16 || sum1.StatusCounts["COMPLETED"] != 16 || sum1.StatusCounts["PENDING"] != 80 {
		t.Fatalf("unexpected batch 1 summary: %+v", sum1)
	}

	// 2. Resume `ar-solve batch` to completion (remaining 80 slots -> 96 completed total).
	out2, err := runCLI(repoRootAbs, cleanEnv, arSolveBin,
		"batch",
		"--batch-dir", batchDir,
		"--manifest", manifestPath,
		"--catalog", catPath,
		"--recipes", baseRecipePath+","+candRecipePath,
		"--repeats", "3",
		"--max-concurrency", "8",
		"--budget-usd", "25.0",
		"--model", testModel,
		"--base-url", mockLLM.URL+"/v1",
	)
	if err != nil {
		t.Fatalf("ar-solve batch (resume) failed: %v\n%s", err, out2)
	}
	var sum2 struct {
		TotalSlots       int            `json:"total_slots"`
		ExecutedThisCall int            `json:"executed_this_call"`
		StatusCounts     map[string]int `json:"status_counts"`
	}
	if err := json.Unmarshal([]byte(out2), &sum2); err != nil {
		t.Fatalf("parse batch 2 summary: %v\n%s", err, out2)
	}
	if sum2.TotalSlots != 96 || sum2.ExecutedThisCall != 80 || sum2.StatusCounts["COMPLETED"] != 96 {
		t.Fatalf("unexpected batch 2 summary after resume: %+v", sum2)
	}

	// 3. Run `ar judge --batch-dir` on baseline and candidate config directories.
	sharedGoCache := ""
	if gcOut, gcErr := exec.Command("go", "env", "GOCACHE").Output(); gcErr == nil {
		sharedGoCache = strings.TrimSpace(string(gcOut))
	}
	if sharedGoCache == "" {
		sharedGoCache = filepath.Join(tmp, "shared-gocache")
	}

	baseBatchDir := filepath.Join(batchDir, baseConfigID)
	candBatchDir := filepath.Join(batchDir, candConfigID)

	baseJudgeOut, err := runCLI(repoRootAbs, cleanEnv, arBin,
		"judge", "--batch-dir", baseBatchDir, "--secrets-dir", secretsDir, "--python", "python3",
		"--concurrency", "8", "--go-cache", sharedGoCache,
	)
	if err != nil {
		t.Fatalf("ar judge baseline failed: %v\n%s", err, baseJudgeOut)
	}
	var baseJudgeSummary struct {
		Total    int            `json:"total"`
		ByStatus map[string]int `json:"by_status"`
	}
	if err := json.Unmarshal([]byte(baseJudgeOut), &baseJudgeSummary); err != nil {
		t.Fatalf("parse baseline judge summary: %v\n%s", err, baseJudgeOut)
	}
	if baseJudgeSummary.Total != 48 || baseJudgeSummary.ByStatus[judge.StatusPassed] != 30 || baseJudgeSummary.ByStatus[judge.StatusFailed] != 18 {
		t.Fatalf("unexpected baseline judge summary: %+v", baseJudgeSummary)
	}

	candJudgeOut, err := runCLI(repoRootAbs, cleanEnv, arBin,
		"judge", "--batch-dir", candBatchDir, "--secrets-dir", secretsDir, "--python", "python3",
		"--concurrency", "8", "--go-cache", sharedGoCache,
	)
	if err != nil {
		t.Fatalf("ar judge candidate failed: %v\n%s", err, candJudgeOut)
	}
	var candJudgeSummary struct {
		Total    int            `json:"total"`
		ByStatus map[string]int `json:"by_status"`
	}
	if err := json.Unmarshal([]byte(candJudgeOut), &candJudgeSummary); err != nil {
		t.Fatalf("parse candidate judge summary: %v\n%s", err, candJudgeOut)
	}
	if candJudgeSummary.Total != 48 || candJudgeSummary.ByStatus[judge.StatusPassed] != 48 {
		t.Fatalf("unexpected candidate judge summary: %+v", candJudgeSummary)
	}

	// 4. Run `ar gate` Mode-2 formal promotion gate.
	verdictPath := filepath.Join(tmp, "batch_verdict.json")
	gateOut, err := runCLI(repoRootAbs, cleanEnv, arBin,
		"gate",
		"--baseline-dir", baseBatchDir,
		"--candidate-dir", candBatchDir,
		"--governance", filepath.Join(repoRootAbs, "eval_packs", "governance.yaml"),
		"--batch-id", "vertical1-mode2-e2e",
		"--split", "dev",
		"--eval-stats", filepath.Join(repoRootAbs, "workers", "python", "eval_stats.py"),
		"--python", "python3",
		"--out", verdictPath,
	)
	if err != nil {
		t.Fatalf("ar gate failed: %v\n%s", err, gateOut)
	}

	verdictBytes, err := os.ReadFile(verdictPath)
	if err != nil {
		t.Fatalf("read verdict file: %v", err)
	}
	var verdict gate.BatchVerdict
	if err := json.Unmarshal(verdictBytes, &verdict); err != nil {
		t.Fatalf("unmarshal BatchVerdict: %v\n%s", err, string(verdictBytes))
	}

	if verdict.Verdict != gate.VerdictKeep {
		t.Fatalf("expected verdict %q, got %q (reason: %s)", gate.VerdictKeep, verdict.Verdict, verdict.VerdictReason)
	}
	if verdict.DatasetSplit != "dev" {
		t.Fatalf("expected dataset_split \"dev\", got %q", verdict.DatasetSplit)
	}
	if gotTasks, ok := verdict.Metrics4D.Delivery["independent_tasks"].(float64); !ok || int(gotTasks) != 16 {
		t.Fatalf("expected independent_tasks == 16, got %v", verdict.Metrics4D.Delivery["independent_tasks"])
	}
	if gotRepeats, ok := verdict.Metrics4D.Delivery["min_repeats_per_task"].(float64); !ok || int(gotRepeats) != 3 {
		t.Fatalf("expected min_repeats_per_task == 3, got %v", verdict.Metrics4D.Delivery["min_repeats_per_task"])
	}
	if gotZeroReg, ok := verdict.Metrics4D.Safety["candidate_zero_regression_rate"].(float64); !ok || gotZeroReg != 1.0 {
		t.Fatalf("expected candidate_zero_regression_rate == 1.0, got %v", verdict.Metrics4D.Safety["candidate_zero_regression_rate"])
	}
	if verdict.InfraErrorRate == nil || *verdict.InfraErrorRate != 0 {
		t.Fatalf("expected infra_error_rate == 0, got %v", verdict.InfraErrorRate)
	}
	if verdict.PValue == nil || *verdict.PValue >= 0.05 {
		t.Fatalf("expected p_value < 0.05, got %v", verdict.PValue)
	}
	if len(verdict.BootstrapCI95) != 2 {
		t.Fatalf("expected 2-element bootstrap_ci_95, got %v", verdict.BootstrapCI95)
	}
}

func stagePythonFixtureRepo(t *testing.T, repoDir string, spec TaskSpec, ownedRel string) (baseCode, partCode, fullCode string) {
	t.Helper()
	baseCode = "def evaluate_bound(items, limit):\n    if limit == 0:\n        return []\n    return list(items)[:limit]\n"
	partCode = "def evaluate_bound(items, limit):\n    if limit == 0:\n        return []\n    vals = list(items)\n    return vals[:limit]\n"
	fullCode = "def evaluate_bound(items, limit):\n    if limit <= 0:\n        return []\n    return list(items)[:limit]\n"

	writeFixtureFile(t, filepath.Join(repoDir, filepath.FromSlash(ownedRel)), baseCode)
	modPath := pythonModuleImportPath(ownedRel)
	if dir := filepath.Dir(filepath.FromSlash(ownedRel)); dir != "." {
		initFile := filepath.Join(repoDir, dir, "__init__.py")
		if _, err := os.Stat(initFile); os.IsNotExist(err) {
			writeFixtureFile(t, initFile, "")
		}
	}

	pubBody := fmt.Sprintf("import unittest\nfrom %s import evaluate_bound\n\nclass PublicTest(unittest.TestCase):\n    def test_positive_and_zero(self):\n        self.assertEqual(evaluate_bound([1, 2, 3], 2), [1, 2])\n        self.assertEqual(evaluate_bound([1, 2, 3], 0), [])\n", modPath)

	switch spec.TaskID {
	case "py_colorama_ansitowin32_stream":
		writeFixtureFile(t, filepath.Join(repoDir, "colorama", "tests", "__init__.py"), "")
		writeFixtureFile(t, filepath.Join(repoDir, "colorama", "tests", "stream_test.py"), pubBody)
	case "py_bottle_router_build":
		writeFixtureFile(t, filepath.Join(repoDir, "test", "__init__.py"), "")
		for _, m := range []string{"test_config", "test_fileupload", "test_mdict", "test_multipart", "test_resources", "test_route", "test_stpl", "test_wsgi"} {
			body := "import unittest\nclass Stub(unittest.TestCase):\n    def test_ok(self): pass\n"
			if m == "test_route" {
				body = pubBody
			}
			writeFixtureFile(t, filepath.Join(repoDir, "test", m+".py"), body)
		}
	case "py_jmespath_parser_slice":
		writeFixtureFile(t, filepath.Join(repoDir, "tests", "__init__.py"), "")
		for _, m := range []string{"test_lexer", "test_parser", "test_search", "test_functions"} {
			body := "import unittest\nclass Stub(unittest.TestCase):\n    def test_ok(self): pass\n"
			if m == "test_parser" {
				body = pubBody
			}
			writeFixtureFile(t, filepath.Join(repoDir, "tests", m+".py"), body)
		}
	case "py_retrying_stop_delay":
		writeFixtureFile(t, filepath.Join(repoDir, "test_retrying.py"), pubBody)
	default:
		writeFixtureFile(t, filepath.Join(repoDir, "tests", "__init__.py"), "")
		writeFixtureFile(t, filepath.Join(repoDir, "tests", "test_public.py"), pubBody)
	}
	return baseCode, partCode, fullCode
}

func stagePythonHiddenSecret(t *testing.T, secretsDir string, spec TaskSpec, ownedRel string) {
	t.Helper()
	modPath := pythonModuleImportPath(ownedRel)
	hiddenContent := []byte(fmt.Sprintf(
		"import os, unittest\nfrom %s import evaluate_bound\n\nclass HiddenBoundaryTest(unittest.TestCase):\n    def test_negative_limit_returns_empty_and_preserves_iter(self):\n        self.assertIsNone(os.environ.get('AR_EVAL_SECRETS_DIR'))\n        it = iter([10, 20, 30])\n        self.assertEqual(evaluate_bound(it, -1), [])\n        self.assertEqual(list(it), [10, 20, 30])\n",
		modPath,
	))
	relName := fmt.Sprintf("test_hidden_%s.py", spec.TaskID)
	taskSecretDir := filepath.Join(secretsDir, "dev", spec.TaskID)
	writeFixtureFile(t, filepath.Join(taskSecretDir, relName), string(hiddenContent))
	writeHiddenManifestFile(t, taskSecretDir, spec, map[string]string{
		relName: sha256HexBytes(hiddenContent),
	})
}

func stageGoFixtureRepo(t *testing.T, repoDir string, spec TaskSpec, ownedRel string) (baseCode, partCode, fullCode string) {
	t.Helper()
	pkgDir := filepath.Dir(filepath.FromSlash(ownedRel))
	pkgName := goPkgNameForTask(spec.TaskID, pkgDir)

	writeFixtureFile(t, filepath.Join(repoDir, "go.mod"), fmt.Sprintf("module example.com/%s\n\ngo 1.21\n", spec.TaskID))

	baseCode = fmt.Sprintf("package %s\n\nfunc ClampNonNeg(n int) int {\n\tif n == 0 {\n\t\treturn 0\n\t}\n\treturn n\n}\n", pkgName)
	partCode = fmt.Sprintf("package %s\n\nfunc ClampNonNeg(n int) int {\n\tif n == 0 || n == -999 {\n\t\treturn 0\n\t}\n\treturn n\n}\n", pkgName)
	fullCode = fmt.Sprintf("package %s\n\nfunc ClampNonNeg(n int) int {\n\tif n <= 0 {\n\t\treturn 0\n\t}\n\treturn n\n}\n", pkgName)

	writeFixtureFile(t, filepath.Join(repoDir, filepath.FromSlash(ownedRel)), baseCode)

	pubTest := fmt.Sprintf("package %s\n\nimport \"testing\"\n\nfunc TestClampPublic(t *testing.T) {\n\tif ClampNonNeg(0) != 0 || ClampNonNeg(5) != 5 {\n\t\tt.Fatal(\"unexpected public behavior\")\n\t}\n}\n", pkgName)
	pubDir := repoDir
	if pkgDir != "." {
		pubDir = filepath.Join(repoDir, pkgDir)
	}
	writeFixtureFile(t, filepath.Join(pubDir, "public_test.go"), pubTest)
	return baseCode, partCode, fullCode
}

func stageGoHiddenSecret(t *testing.T, secretsDir string, spec TaskSpec, ownedRel string) {
	t.Helper()
	pkgDir := filepath.Dir(filepath.FromSlash(ownedRel))
	pkgName := goPkgNameForTask(spec.TaskID, pkgDir)

	hiddenContent := []byte(fmt.Sprintf(
		"package %s\n\nimport (\n\t\"os\"\n\t\"testing\"\n)\n\nfunc TestClampHiddenNegative(t *testing.T) {\n\tif os.Getenv(\"AR_EVAL_SECRETS_DIR\") != \"\" {\n\t\tt.Fatal(\"AR_EVAL_SECRETS_DIR leaked into eval env\")\n\t}\n\tif got := ClampNonNeg(-1); got != 0 {\n\t\tt.Fatalf(\"ClampNonNeg(-1) = %%d, want 0\", got)\n\t}\n}\n",
		pkgName,
	))
	relName := "hidden_test.go"
	if pkgDir != "." {
		relName = filepath.ToSlash(filepath.Join(pkgDir, "hidden_test.go"))
	}
	taskSecretDir := filepath.Join(secretsDir, "dev", spec.TaskID)
	writeFixtureFile(t, filepath.Join(taskSecretDir, filepath.FromSlash(relName)), string(hiddenContent))
	writeHiddenManifestFile(t, taskSecretDir, spec, map[string]string{
		relName: sha256HexBytes(hiddenContent),
	})
}

func writeHiddenManifestFile(t *testing.T, taskSecretDir string, spec TaskSpec, files map[string]string) {
	t.Helper()
	m := HiddenManifest{
		SchemaVersion:   SchemaVersionHiddenManifest,
		TaskID:          spec.TaskID,
		Split:           "dev",
		Language:        spec.Language,
		HiddenFiles:     files,
		VerifyBaseFails: true,
	}
	b, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	writeFixtureFile(t, filepath.Join(taskSecretDir, "hidden_manifest.json"), string(b))
}

func pythonModuleImportPath(ownedRel string) string {
	noExt := strings.TrimSuffix(filepath.ToSlash(ownedRel), ".py")
	noExt = strings.TrimSuffix(noExt, "/__init__")
	return strings.ReplaceAll(noExt, "/", ".")
}

func goPkgNameForTask(taskID, pkgDir string) string {
	if pkgDir != "." {
		return filepath.Base(pkgDir)
	}
	switch taskID {
	case "go_pflag_slice_default":
		return "pflag"
	case "go_uuid_v7_monotonic":
		return "uuid"
	case "go_jwt_claims_exp_leeway":
		return "jwt"
	case "go_mux_regexp_host_route":
		return "mux"
	case "go_cors_origin_wildcard":
		return "cors"
	case "go_httprouter_tree_lookup":
		return "httprouter"
	case "go_mapstructure_decode_hook":
		return "mapstructure"
	default:
		return "pkg"
	}
}

func writeFixtureFile(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

func buildBinary(t *testing.T, repoRoot, outPath, pkg string) {
	t.Helper()
	cmd := exec.Command("go", "build", "-o", outPath, pkg)
	cmd.Dir = repoRoot
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("go build %s failed: %v\n%s", pkg, err, string(out))
	}
}

func computeResolvedRecipeIdentity(t *testing.T, recipePath, model, tmpDir string) (resolvedSHA, configID string) {
	t.Helper()
	src, err := recipe.LoadRecipe(recipePath)
	if err != nil {
		t.Fatalf("LoadRecipe(%s): %v", recipePath, err)
	}
	res, err := recipe.Resolve(src, recipe.ResolveOptions{DefaultModel: model})
	if err != nil {
		t.Fatalf("Resolve(%s): %v", recipePath, err)
	}
	_, sha, err := recipe.WriteResolved(tmpDir, res, true)
	if err != nil {
		t.Fatalf("WriteResolved(%s): %v", recipePath, err)
	}
	cfgID := strings.NewReplacer("/", "-", "\\", "-", " ", "_", ":", "-").Replace(fmt.Sprintf("%s-v%s", src.RecipeID, src.Version))
	return sha, cfgID
}

func scrubbedEnv(extraGoCache string) []string {
	blocked := map[string]bool{
		"GEMINI_API_KEY":      true,
		"OPENAI_API_KEY":      true,
		"OPENAI_BASE_URL":     true,
		"AR_EVAL_SECRETS_DIR": true,
	}
	var env []string
	for _, kv := range os.Environ() {
		if eq := strings.IndexByte(kv, '='); eq > 0 {
			k := kv[:eq]
			if blocked[k] {
				continue
			}
		}
		env = append(env, kv)
	}
	if extraGoCache != "" {
		env = append(env, "GOCACHE="+extraGoCache)
	}
	return env
}

func runCLI(dir string, env []string, bin string, args ...string) (string, error) {
	cmd := exec.Command(bin, args...)
	cmd.Dir = dir
	cmd.Env = env
	out, err := cmd.CombinedOutput()
	return string(out), err
}
