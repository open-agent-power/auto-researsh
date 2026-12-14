package evalpack

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func TestFullABPipelineWithSQLiteWALOKSAndBlindJudge(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping heavy nested-build/worktree E2E test in -short mode")
	}
	tmp := t.TempDir()

	// 1. Create clean Python fixture repo with a negative-count bug.
	originRepo := filepath.Join(tmp, "origin-repo")
	if err := os.MkdirAll(filepath.Join(originRepo, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(originRepo, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "pkg", "limiter.py"), []byte(
		"def take_n(items, n):\n    return [x for i, x in enumerate(items) if i < n]\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "tests", "test_public.py"), []byte(
		"import unittest\nfrom pkg.limiter import take_n\nclass Pub(unittest.TestCase):\n    def test_pos(self):\n        self.assertEqual(take_n([1, 2, 3], 2), [1, 2])\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	runGitCmd(t, originRepo, "init")
	runGitCmd(t, originRepo, "config", "user.email", "e2e@example.invalid")
	runGitCmd(t, originRepo, "config", "user.name", "E2E")
	runGitCmd(t, originRepo, "add", ".")
	runGitCmd(t, originRepo, "commit", "-m", "initial fixture")
	baseSHA := trimHead(runGitCmd(t, originRepo, "rev-parse", "HEAD"))

	// Separate execution worktree for Track A.
	worktreeDir := filepath.Join(tmp, "agent-worktree")
	if out, err := exec.Command("git", "-C", originRepo, "worktree", "add", "--detach", worktreeDir, baseSHA).CombinedOutput(); err != nil {
		t.Fatalf("git worktree add failed: %v (%s)", err, string(out))
	}

	// Off-repo hidden assertions ($AR_EVAL_SECRETS_DIR).
	secretsDir := filepath.Join(tmp, "off-repo-secrets")
	hiddenDir := filepath.Join(secretsDir, "smoke", "limiter_neg_e2e")
	if err := os.MkdirAll(hiddenDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(hiddenDir, "test_hidden.py"), []byte(
		"import unittest\nfrom pkg.limiter import take_n\nclass Hidden(unittest.TestCase):\n    def test_negative_does_not_consume_iterator(self):\n        it = iter([10, 20])\n        self.assertEqual(take_n(it, -1), [])\n        self.assertEqual(list(it), [10, 20])\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}

	// 2. Recall guidance from real repository OKS wiki.
	recallRes, err := oks.Recall(filepath.Join("..", "..", "kb", "oks"), "run-ab-e2e-01", "plan", "worktree cache", 2, false, "")
	if err != nil || len(recallRes.RecalledItems) == 0 {
		t.Fatalf("expected OKS recall items from kb/oks, got %+v (err=%v)", recallRes, err)
	}

	// 3. Freeze v0.4 recipe via Track B recipe engine.
	srcRecipe, err := recipe.LoadRecipe(filepath.Join("..", "..", "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"))
	if err != nil {
		t.Fatal(err)
	}
	resolved, err := recipe.Resolve(srcRecipe, recipe.ResolveOptions{DefaultModel: "qwen2.5-coder-32b-deterministic-double"})
	if err != nil {
		t.Fatal(err)
	}

	// 4. Open Track B pure-Go SQLite WAL store.
	st, err := store.OpenSQLiteStore(filepath.Join(tmp, "ledger.sqlite"), 1.00)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()

	// 5. Deterministic OpenAI-compatible HTTP server driving Track A agentloop.
	var turn atomic.Int32
	mockLLM := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var msg agentloop.ChatMessage
		switch turn.Add(1) {
		case 1:
			msg = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:   "tc-1",
					Type: "function",
					Function: agentloop.ToolFunctionCall{
						Name:      aci.ToolReadFile,
						Arguments: `{"path":"pkg/limiter.py","start_line":1,"end_line":20}`,
					},
				}},
			}
		case 2:
			msg = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:   "tc-2",
					Type: "function",
					Function: agentloop.ToolFunctionCall{
						Name:      aci.ToolApplyEdit,
						Arguments: `{"path":"pkg/limiter.py","target":"def take_n(items, n):\n    return [x for i, x in enumerate(items) if i < n]","replacement":"def take_n(items, n):\n    if n <= 0:\n        return []\n    return [x for i, x in enumerate(items) if i < n]"}`,
					},
				}},
			}
		default:
			msg = agentloop.ChatMessage{
				Role:    "assistant",
				Content: `{"done":true,"summary":"guard n <= 0 before consuming iterator"}`,
			}
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"model":   "qwen2.5-coder-32b-deterministic-double",
			"choices": []map[string]any{{"message": msg}},
			"usage":   map[string]any{"prompt_tokens": 150, "completion_tokens": 35},
		})
	}))
	defer mockLLM.Close()

	completer := &agentloop.FailoverCompleter{
		Primary: &agentloop.OpenAICompatibleClient{
			Endpoint: agentloop.EndpointConfig{
				ID:                 "mock-vllm-32b",
				BaseURL:            mockLLM.URL,
				PromptUSDPer1K:     0.001,
				CompletionUSDPer1K: 0.002,
				Timeout:            5 * time.Second,
			},
		},
		Store:              st,
		DefaultEstimateUSD: 0.01,
	}

	runDir := filepath.Join(tmp, "runs", "run-ab-e2e-01")
	res, err := agentloop.Execute(context.Background(), agentloop.RunConfig{
		RunDir:        runDir,
		WorkspaceDir:  worktreeDir,
		BuildCacheDir: filepath.Join(tmp, "node-cache"),
		Task: agentloop.TaskInput{
			TaskID:           "limiter_neg_e2e",
			DatasetSplit:     "smoke",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "take_n(items, n) must not consume iterator when n < 0.",
			OwnedPaths:       []string{"pkg/limiter.py"},
			PublicTestCmd:    []string{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"},
			OKSGudanceItems:  []string{recallRes.RecalledItems[0].ProposedAntiPattern},
		},
		ResolvedRecipe: resolved,
		Completer:      completer,
		Store:          st,
		RepoCommitSHA:  "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		OKSSnapshotRef: recallRes.OKSSnapshotRef,
	})
	if err != nil {
		t.Fatalf("agentloop.Execute failed: %v", err)
	}
	if res.TerminalStatus != agentloop.TerminalCompleted {
		t.Fatalf("expected TerminalCompleted, got %+v", res)
	}

	// 6. Verify 5 cross-file SHA-256 contract invariants.
	rep, err := contracts.VerifyRunDir(runDir)
	if err != nil || !rep.OK {
		t.Fatalf("VerifyRunDir failed: ok=%v checks=%+v err=%v", rep.OK, rep.Checks, err)
	}

	// 7. Run independent blind judge (Tier-1).
	trial, err := judge.JudgeRun(context.Background(), runDir, judge.Options{
		SecretsDir: secretsDir,
		PythonBin:  "python3",
	})
	if err != nil {
		t.Fatalf("JudgeRun failed: %v", err)
	}
	if trial.Status != judge.StatusPassed || !trial.PatchApplied || !trial.TargetTestsPassed || !trial.RegressionTestsPassed {
		t.Fatalf("expected passed E2E trial, got %+v", trial)
	}

	// 8. Verify SQLiteStore WAL durability and settled spend.
	sum := st.BudgetSummary()
	if sum.ConfirmedSpentUSD <= 0 || sum.FrozenReservedUSD != 0 {
		t.Fatalf("expected settled positive spend and 0 leftover reserved, got %+v", sum)
	}
	events, err := st.ListEvents("run-ab-e2e-01")
	if err != nil || len(events) < 4 {
		t.Fatalf("expected >=4 durable SQLite events, got %d (err=%v)", len(events), err)
	}
}

func trimHead(s string) string {
	for len(s) > 0 && (s[len(s)-1] == '\n' || s[len(s)-1] == '\r' || s[len(s)-1] == ' ') {
		s = s[:len(s)-1]
	}
	return s
}
