package evalpack

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func liveCanaryCases() []canaryCase {
	return []canaryCase{
		{
			taskID:        "more_itertools_exactly_n_negative",
			language:      "python",
			ownedPaths:    []string{"more_itertools/more.py"},
			publicTestCmd: []string{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"},
			initialFiles: map[string]string{
				"more_itertools/__init__.py": "",
				"more_itertools/more.py":     "def exactly_n(iterable, n):\n    if n == 0:\n        return next(iter(iterable), None) is None\n    return len(list(iterable)) == n\n",
				"tests/test_public.py":       "import unittest\nfrom more_itertools.more import exactly_n\nclass Pub(unittest.TestCase):\n    def test_positive(self):\n        self.assertTrue(exactly_n([1, 2], 2))\n",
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
			hiddenFiles: map[string]string{
				"semver_hidden.test.mjs": "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { gte } from '../src/semver.mjs';\ntest('prerelease precedence', () => {\n  assert.equal(gte('1.2.0-alpha.1', '1.2.0'), false);\n  assert.equal(gte('1.2.0', '1.2.0-alpha.1'), true);\n});\n",
			},
		},
	}
}

func TestLive32BGoldenCanaries(t *testing.T) {
	baseURL := strings.TrimSpace(os.Getenv("AR_LIVE_LLM_BASE_URL"))
	if baseURL == "" {
		t.Skip("AR_LIVE_LLM_BASE_URL not set; skipping live LLM canary test")
	}
	apiKey := strings.TrimSpace(os.Getenv("AR_LIVE_LLM_API_KEY"))
	model := strings.TrimSpace(os.Getenv("AR_LIVE_LLM_MODEL"))
	if model == "" {
		model = "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ"
	}

	problems := map[string]string{
		"more_itertools_exactly_n_negative": "In more_itertools/more.py, fix exactly_n(iterable, n) so that when n < 0 it returns False immediately without consuming the iterator (do not call list(iterable) or advance iterable when n < 0). Keep behavior for n == 0 and n > 0 intact.",
		"go_bounded_queue_race_edge":        "In queue.go, fix Queue so that: (1) Push and Pop are safe for concurrent use by multiple goroutines without data races under go test -race; (2) NewQueue with negative cap and Push when cap <= 0 must return false and never panic or accept items.",
		"js_semver_range_matcher":           "In src/semver.mjs, fix gte(a, b) to handle semver prerelease tags (for example '1.2.0-alpha.1' vs '1.2.0'): split core 'major.minor.patch' from optional '-prerelease'; a release without a prerelease tag is greater than one with a prerelease tag on the same core version, and two prerelease tags on the same core version compare lexicographically.",
	}

	srcRecipe, err := recipe.LoadRecipe(filepath.Join("..", "..", "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"))
	if err != nil {
		t.Fatal(err)
	}
	resolved, err := recipe.Resolve(srcRecipe, recipe.ResolveOptions{DefaultModel: model})
	if err != nil {
		t.Fatal(err)
	}

	tmp := t.TempDir()
	secretsDir := filepath.Join(tmp, "off-repo-secrets")
	st, err := store.OpenSQLiteStore(filepath.Join(tmp, "live_exp002.sqlite"), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()

	client := &agentloop.OpenAICompatibleClient{
		Endpoint: agentloop.EndpointConfig{
			ID:            "live-colab-vllm",
			BaseURL:       baseURL,
			APIKey:        apiKey,
			ModelOverride: model,
			Timeout:       90 * time.Second,
		},
	}

	type canarySummary struct {
		TaskID                string  `json:"task_id"`
		Language              string  `json:"language"`
		TerminalStatus        string  `json:"terminal_status"`
		TerminalReason        string  `json:"terminal_reason,omitempty"`
		StepsExecuted         int     `json:"steps_executed"`
		RepairRounds          int     `json:"repair_rounds"`
		HardResets            int     `json:"hard_resets"`
		PrefixHashInvariant   bool    `json:"prefix_hash_invariant"`
		PromptTokens          int     `json:"prompt_tokens"`
		CompletionTokens      int     `json:"completion_tokens"`
		WallClockSec          float64 `json:"wall_clock_sec"`
		JudgeStatus           string  `json:"judge_status"`
		PatchApplied          bool    `json:"patch_applied"`
		TargetTestsPassed     bool    `json:"target_tests_passed"`
		RegressionTestsPassed bool    `json:"regression_tests_passed"`
		JudgeReason           string  `json:"judge_reason,omitempty"`
	}

	var results []canarySummary
	ctx := context.Background()

	for _, c := range liveCanaryCases() {
		hiddenDir := filepath.Join(secretsDir, "smoke", c.taskID)
		for rel, content := range c.hiddenFiles {
			dst := filepath.Join(hiddenDir, filepath.FromSlash(rel))
			if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(dst, []byte(content), 0o644); err != nil {
				t.Fatal(err)
			}
		}

		repoDir, baseCommit, _, _ := buildRepoAndPatches(t, tmp, c)
		worktreeDir := filepath.Join(tmp, "wt-"+c.taskID)
		if out, err := exec.Command("git", "-C", repoDir, "worktree", "add", "--detach", worktreeDir, baseCommit).CombinedOutput(); err != nil {
			t.Fatalf("[%s] git worktree add failed: %v (%s)", c.taskID, err, string(out))
		}

		runID := "live-exp002-" + c.taskID
		recallRes, err := oks.Recall(filepath.Join("..", "..", "kb", "oks"), runID, "plan", "worktree cache prefix", 2, false, "")
		if err != nil {
			t.Fatalf("[%s] OKS recall failed: %v", c.taskID, err)
		}
		var guidance []string
		for _, item := range recallRes.RecalledItems {
			guidance = append(guidance, item.ProposedAntiPattern)
		}

		runDir := filepath.Join(tmp, "runs", runID)
		start := time.Now()
		res, err := agentloop.Execute(ctx, agentloop.RunConfig{
			RunDir:        runDir,
			WorkspaceDir:  worktreeDir,
			BuildCacheDir: filepath.Join(tmp, "cache-"+c.taskID),
			Task: agentloop.TaskInput{
				TaskID:           c.taskID,
				DatasetSplit:     "smoke",
				RepoPath:         repoDir,
				BaseCommit:       baseCommit,
				ProblemStatement: problems[c.taskID],
				OwnedPaths:       c.ownedPaths,
				PublicTestCmd:    c.publicTestCmd,
				OKSGudanceItems:  guidance,
			},
			ResolvedRecipe: resolved,
			Completer: &agentloop.FailoverCompleter{
				Primary:            client,
				Store:              st,
				DefaultEstimateUSD: 0.01,
			},
			Store:          st,
			RepoCommitSHA:  "cccccccccccccccccccccccccccccccccccccccc",
			OKSSnapshotRef: recallRes.OKSSnapshotRef,
		})
		wallSec := time.Since(start).Seconds()
		if err != nil {
			t.Fatalf("[%s] agentloop.Execute returned unexpected error: %v", c.taskID, err)
		}
		if res.TerminalStatus == agentloop.TerminalInfraError {
			t.Fatalf("[%s] infrastructure/transport error: %s", c.taskID, res.TerminalReason)
		}

		prefixInvariant := len(res.ObservedPrefixHashes) > 0
		for _, h := range res.ObservedPrefixHashes {
			if h != res.StaticPrefixSHA256 {
				prefixInvariant = false
				break
			}
		}

		var ptTotal, ctTotal int
		events, evErr := st.ListEvents(runID)
		if evErr == nil {
			for _, ev := range events {
				if ev.Type != "model_reply" {
					continue
				}
				if v, ok := ev.Payload["prompt_tokens"].(float64); ok {
					ptTotal += int(v)
				} else if v, ok := ev.Payload["prompt_tokens"].(int); ok {
					ptTotal += v
				}
				if v, ok := ev.Payload["completion_tokens"].(float64); ok {
					ctTotal += int(v)
				} else if v, ok := ev.Payload["completion_tokens"].(int); ok {
					ctTotal += v
				}
			}
		}

		summary := canarySummary{
			TaskID:              c.taskID,
			Language:            c.language,
			TerminalStatus:      res.TerminalStatus,
			TerminalReason:      res.TerminalReason,
			StepsExecuted:       res.StepsExecuted,
			RepairRounds:        res.RepairRounds,
			HardResets:          res.HardResets,
			PrefixHashInvariant: prefixInvariant,
			PromptTokens:        ptTotal,
			CompletionTokens:    ctTotal,
			WallClockSec:        wallSec,
		}

		if res.TerminalStatus == agentloop.TerminalCompleted {
			rep, verErr := contracts.VerifyRunDir(runDir)
			if verErr != nil || !rep.OK {
				t.Fatalf("[%s] VerifyRunDir failed on completed run: ok=%v err=%v checks=%+v", c.taskID, rep.OK, verErr, rep.Checks)
			}
			trial, jErr := judge.JudgeRun(ctx, runDir, judge.Options{
				SecretsDir: secretsDir,
				PythonBin:  "python3",
			})
			if jErr != nil {
				t.Fatalf("[%s] JudgeRun error: %v", c.taskID, jErr)
			}
			summary.JudgeStatus = trial.Status
			summary.PatchApplied = trial.PatchApplied
			summary.TargetTestsPassed = trial.TargetTestsPassed
			summary.RegressionTestsPassed = trial.RegressionTestsPassed
			if trial.TargetTestsSummary != nil {
				summary.JudgeReason = *trial.TargetTestsSummary
			}
		} else {
			summary.JudgeStatus = "not_run_" + res.TerminalStatus
		}

		results = append(results, summary)
		line, _ := json.Marshal(summary)
		t.Logf("EXP-002 RESULT: %s", string(line))
	}

	if len(results) != 3 {
		t.Fatalf("expected 3 canary results, got %d", len(results))
	}
	for _, r := range results {
		if !r.PrefixHashInvariant {
			t.Fatalf("[%s] static prefix hash mutated during run", r.TaskID)
		}
	}
}
