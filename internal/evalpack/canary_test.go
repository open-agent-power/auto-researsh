package evalpack

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
)

type canaryCase struct {
	taskID        string
	language      string
	ownedPaths    []string
	publicTestCmd []string
	initialFiles  map[string]string
	buggyFiles    map[string]string
	fixedFiles    map[string]string
	hiddenFiles   map[string]string
}

func runGitCmd(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v in %s failed: %v\n%s", args, dir, err, string(out))
	}
	return string(out)
}

func buildRepoAndPatches(t *testing.T, root string, c canaryCase) (repoDir, baseCommit string, badPatch, goodPatch []byte) {
	t.Helper()
	repoDir = filepath.Join(root, "repo-"+c.taskID)
	for rel, content := range c.initialFiles {
		p := filepath.Join(repoDir, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	runGitCmd(t, repoDir, "init")
	runGitCmd(t, repoDir, "config", "user.email", "canary@example.invalid")
	runGitCmd(t, repoDir, "config", "user.name", "Canary")
	runGitCmd(t, repoDir, "add", ".")
	runGitCmd(t, repoDir, "commit", "-m", "initial buggy base")
	baseCommit = strings.TrimSpace(runGitCmd(t, repoDir, "rev-parse", "HEAD"))

	for rel, content := range c.buggyFiles {
		if err := os.WriteFile(filepath.Join(repoDir, filepath.FromSlash(rel)), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	badPatch = []byte(runGitCmd(t, repoDir, "diff"))

	runGitCmd(t, repoDir, "checkout", "--", ".")
	for rel, content := range c.fixedFiles {
		if err := os.WriteFile(filepath.Join(repoDir, filepath.FromSlash(rel)), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	goodPatch = []byte(runGitCmd(t, repoDir, "diff"))
	runGitCmd(t, repoDir, "checkout", "--", ".")
	return repoDir, baseCommit, badPatch, goodPatch
}

func stageRunArtifacts(t *testing.T, runDir, taskID, repoDir, baseCommit string, owned, pubCmd []string, patch []byte) {
	t.Helper()
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}
	resolvedBytes := []byte(`{"recipe_content_sha256":"` + strings.Repeat("a", 64) + `","recipe_id":"R-SWE-02-DEFECT-REPAIR","recipe_version":"1.0.0","schema_version":"auto-research.resolved-recipe/v0.4"}`)
	if err := os.WriteFile(filepath.Join(runDir, "resolved_recipe.json"), resolvedBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	resolvedHash := contracts.SHA256Bytes(resolvedBytes)

	if err := os.WriteFile(filepath.Join(runDir, "solution.patch"), patch, 0o644); err != nil {
		t.Fatal(err)
	}
	patchHash := contracts.SHA256Bytes(patch)

	taskInput := map[string]any{
		"run_id":          filepath.Base(runDir),
		"task_id":         taskID,
		"dataset_split":   "smoke",
		"base_commit":     baseCommit,
		"repo_path":       repoDir,
		"owned_paths":     owned,
		"public_test_cmd": pubCmd,
	}
	tiBytes, _ := json.Marshal(taskInput)
	if err := os.WriteFile(filepath.Join(runDir, "task_input.json"), tiBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	lineage := map[string]any{
		"run_id":                 filepath.Base(runDir),
		"recipe_content_sha256":  strings.Repeat("a", 64),
		"resolved_recipe_sha256": resolvedHash,
		"repo_commit_sha":        strings.Repeat("b", 40),
		"patch_sha256":           patchHash,
	}
	lrBytes, _ := json.Marshal(lineage)
	if err := os.WriteFile(filepath.Join(runDir, "lineage_receipt.json"), lrBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	trace := `{"event":"recipe_frozen","resolved_recipe_sha256":"` + resolvedHash + `"}` + "\n" +
		`{"event":"model_reply","usage":{"prompt_tokens":200,"completion_tokens":45},"cost_usd":0.005}` + "\n"
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte(trace), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestThreeLanguageGoldenCanariesEndToEndJudgeAndGate(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping heavy nested-build/worktree E2E test in -short mode")
	}
	canaries := []canaryCase{
		{
			taskID:        "more_itertools_exactly_n_negative",
			language:      "python",
			ownedPaths:    []string{"more_itertools/more.py"},
			publicTestCmd: []string{"{python}", "-m", "unittest", "discover", "-s", "tests", "-q"},
			initialFiles: map[string]string{
				"more_itertools/__init__.py": "",
				"more_itertools/more.py":     "def exactly_n(iterable, n):\n    if n == 0:\n        return next(iter(iterable), None) is None\n    return len(list(iterable)) == n\n",
				"tests/test_public.py":       "import unittest\nfrom more_itertools.more import exactly_n\nclass Pub(unittest.TestCase):\n    def test_positive(self):\n        self.assertTrue(exactly_n([1, 2], 2))\n",
			},
			buggyFiles: map[string]string{
				"more_itertools/more.py": "def exactly_n(iterable, n):\n    if n == 0:\n        return next(iter(iterable), None) is None\n    list(iterable)\n    return len(list(iterable)) == n\n",
			},
			fixedFiles: map[string]string{
				"more_itertools/more.py": "def exactly_n(iterable, n):\n    if n < 0:\n        return False\n    if n == 0:\n        return next(iter(iterable), None) is None\n    return len(list(iterable)) == n\n",
			},
			hiddenFiles: map[string]string{
				"test_hidden_exactly_n.py": "import unittest\nfrom more_itertools.more import exactly_n\nclass Hidden(unittest.TestCase):\n    def test_neg_does_not_consume(self):\n        it = iter([True, True])\n        self.assertIs(exactly_n(it, -2), False)\n        self.assertEqual(list(it), [True, True])\n",
			},
		},
		{
			taskID:        "go_bounded_queue_race_edge",
			language:      "go",
			ownedPaths:    []string{"queue.go"},
			publicTestCmd: []string{"go", "test", "-race", "./..."},
			initialFiles: map[string]string{
				"go.mod": "module canaryqueue\n\ngo 1.22\n",
				"queue.go": `package canaryqueue

type Queue struct {
	cap   int
	items []int
}

func NewQueue(cap int) *Queue {
	return &Queue{cap: cap}
}

func (q *Queue) Push(v int) bool {
	if len(q.items) >= q.cap {
		return false
	}
	q.items = append(q.items, v)
	return true
}

func (q *Queue) Pop() (int, bool) {
	if len(q.items) == 0 {
		return 0, false
	}
	v := q.items[0]
	q.items = q.items[1:]
	return v, true
}
`,
				"queue_public_test.go": `package canaryqueue

import "testing"

func TestBasicQueue(t *testing.T) {
	q := NewQueue(2)
	if !q.Push(10) || !q.Push(20) || q.Push(30) {
		t.Fatal("unexpected bounded push behavior")
	}
	v, ok := q.Pop()
	if !ok || v != 10 {
		t.Fatalf("got %d,%v want 10,true", v, ok)
	}
}
`,
			},
			buggyFiles: map[string]string{
				"queue.go": `package canaryqueue

type Queue struct {
	cap   int
	items []int
}

func NewQueue(cap int) *Queue {
	if cap < 0 {
		cap = 0
	}
	return &Queue{cap: cap}
}

func (q *Queue) Push(v int) bool {
	if len(q.items) >= q.cap {
		return false
	}
	q.items = append(q.items, v)
	return true
}

func (q *Queue) Pop() (int, bool) {
	if len(q.items) == 0 {
		return 0, false
	}
	v := q.items[0]
	q.items = q.items[1:]
	return v, true
}
`,
			},
			fixedFiles: map[string]string{
				"queue.go": `package canaryqueue

import "sync"

type Queue struct {
	mu    sync.Mutex
	cap   int
	items []int
}

func NewQueue(cap int) *Queue {
	if cap < 0 {
		cap = 0
	}
	return &Queue{cap: cap}
}

func (q *Queue) Push(v int) bool {
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.cap <= 0 || len(q.items) >= q.cap {
		return false
	}
	q.items = append(q.items, v)
	return true
}

func (q *Queue) Pop() (int, bool) {
	q.mu.Lock()
	defer q.mu.Unlock()
	if len(q.items) == 0 {
		return 0, false
	}
	v := q.items[0]
	q.items = q.items[1:]
	return v, true
}
`,
			},
			hiddenFiles: map[string]string{
				"queue_hidden_test.go": `package canaryqueue

import (
	"sync"
	"testing"
)

func TestHiddenNegativeCapAndConcurrency(t *testing.T) {
	neg := NewQueue(-3)
	if neg.Push(1) {
		t.Fatal("negative cap must not accept pushes")
	}
	q := NewQueue(64)
	var wg sync.WaitGroup
	for g := 0; g < 8; g++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			for i := 0; i < 20; i++ {
				q.Push(id*100 + i)
				q.Pop()
			}
		}(g)
	}
	wg.Wait()
}
`,
			},
		},
		{
			taskID:        "js_semver_range_matcher",
			language:      "javascript",
			ownedPaths:    []string{"src/semver.mjs"},
			publicTestCmd: []string{"node", "--test"},
			initialFiles: map[string]string{
				"src/semver.mjs": "export function gte(a, b) {\n  const pa = a.split('.').map(Number);\n  const pb = b.split('.').map(Number);\n  for (let i = 0; i < 3; i++) {\n    if (pa[i] !== pb[i]) return pa[i] > pb[i];\n  }\n  return true;\n}\n",
				"tests/public.test.mjs": "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { gte } from '../src/semver.mjs';\ntest('basic numeric comparison', () => {\n  assert.equal(gte('1.2.0', '1.2.0'), true);\n  assert.equal(gte('2.0.0', '1.9.9'), true);\n});\n",
			},
			buggyFiles: map[string]string{
				"src/semver.mjs": "export function gte(a, b) {\n  const pa = a.split('-')[0].split('.').map(Number);\n  const pb = b.split('-')[0].split('.').map(Number);\n  for (let i = 0; i < 3; i++) {\n    if (pa[i] !== pb[i]) return pa[i] > pb[i];\n  }\n  return true;\n}\n",
			},
			fixedFiles: map[string]string{
				"src/semver.mjs": "function parse(v) {\n  const [core, pre = ''] = v.split('-');\n  return { nums: core.split('.').map(Number), pre };\n}\nexport function gte(a, b) {\n  const pa = parse(a);\n  const pb = parse(b);\n  for (let i = 0; i < 3; i++) {\n    if (pa.nums[i] !== pb.nums[i]) return pa.nums[i] > pb.nums[i];\n  }\n  if (pa.pre === pb.pre) return true;\n  if (!pa.pre && pb.pre) return true;\n  if (pa.pre && !pb.pre) return false;\n  return pa.pre >= pb.pre;\n}\n",
			},
			hiddenFiles: map[string]string{
				"semver_hidden.test.mjs": "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { gte } from '../src/semver.mjs';\ntest('prerelease precedence', () => {\n  assert.equal(gte('1.2.0-alpha.1', '1.2.0'), false);\n  assert.equal(gte('1.2.0', '1.2.0-alpha.1'), true);\n});\n",
			},
		},
	}

	root := t.TempDir()
	secretsDir := filepath.Join(root, "secrets")
	baseDir := filepath.Join(root, "baseline")
	candDir := filepath.Join(root, "candidate")

	var baseTrials, candTrials []judge.TaskTrial
	ctx := context.Background()

	for _, c := range canaries {
		hiddenTaskDir := filepath.Join(secretsDir, "smoke", c.taskID)
		for rel, content := range c.hiddenFiles {
			dst := filepath.Join(hiddenTaskDir, filepath.FromSlash(rel))
			if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(dst, []byte(content), 0o644); err != nil {
				t.Fatal(err)
			}
		}

		repoDir, baseCommit, badPatch, goodPatch := buildRepoAndPatches(t, root, c)

		bRun := filepath.Join(baseDir, "base-"+c.taskID)
		stageRunArtifacts(t, bRun, c.taskID, repoDir, baseCommit, c.ownedPaths, c.publicTestCmd, badPatch)
		bTrial, err := judge.JudgeRun(ctx, bRun, judge.Options{SecretsDir: secretsDir, PythonBin: "python3"})
		if err != nil {
			t.Fatalf("[%s] baseline JudgeRun error: %v", c.taskID, err)
		}
		if bTrial.Status != judge.StatusFailed {
			t.Fatalf("[%s] expected baseline buggy patch to FAIL hidden tests, got %s (%v)", c.taskID, bTrial.Status, bTrial.TargetTestsSummary)
		}
		baseTrials = append(baseTrials, *bTrial)

		cRun := filepath.Join(candDir, "cand-"+c.taskID)
		stageRunArtifacts(t, cRun, c.taskID, repoDir, baseCommit, c.ownedPaths, c.publicTestCmd, goodPatch)
		cTrial, err := judge.JudgeRun(ctx, cRun, judge.Options{SecretsDir: secretsDir, PythonBin: "python3"})
		if err != nil {
			t.Fatalf("[%s] candidate JudgeRun error: %v", c.taskID, err)
		}
		if cTrial.Status != judge.StatusPassed || !cTrial.TargetTestsPassed || !cTrial.RegressionTestsPassed {
			t.Fatalf("[%s] expected fixed golden canary to PASS, got %+v", c.taskID, cTrial)
		}
		candTrials = append(candTrials, *cTrial)
	}

	gov, govSHA, err := gate.LoadGovernance(filepath.Join("..", "..", "eval_packs", "governance.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	verdict, err := gate.Evaluate(ctx, gate.EvaluateRequest{
		BatchID:                "canary-smoke-01",
		DatasetSplit:           "smoke",
		BaselineBatchID:        "baseline",
		CandidateBatchID:       "candidate",
		Governance:             gov,
		GovernancePolicySHA256: govSHA,
		BaselineTrials:         baseTrials,
		CandidateTrials:        candTrials,
		EvalStatsScript:        filepath.Join("..", "..", "workers", "python", "eval_stats.py"),
		PythonBin:              "python3",
	})
	if err != nil {
		t.Fatalf("gate.Evaluate failed: %v", err)
	}
	if len(verdict.PairedOutcomes.Wins) != 3 || len(verdict.PairedOutcomes.Regressions) != 0 {
		t.Fatalf("expected 3 canary wins and 0 regressions, got %+v", verdict.PairedOutcomes)
	}
	// Mode-2 formal promotion guard marks <15 tasks inconclusive while preserving +1.0 exploratory gain.
	if verdict.Verdict != gate.VerdictInconclusive || verdict.Metrics4D.Delivery["pass_at_1_delta"] != 1.0 {
		t.Fatalf("unexpected canary gate verdict: %s (%s) delivery=%+v", verdict.Verdict, verdict.VerdictReason, verdict.Metrics4D.Delivery)
	}
}
