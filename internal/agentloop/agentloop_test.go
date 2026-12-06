package agentloop

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func findPythonBin(t *testing.T) string {
	t.Helper()
	venvWin := filepath.Join("..", "..", ".venv", "Scripts", "python.exe")
	if abs, err := filepath.Abs(venvWin); err == nil {
		if _, statErr := os.Stat(abs); statErr == nil {
			return abs
		}
	}
	for _, c := range []string{"python3", "python"} {
		if p, err := exec.LookPath(c); err == nil {
			return p
		}
	}
	t.Skip("python interpreter not found in PATH")
	return ""
}

func initFixtureRepo(t *testing.T, dir string) string {
	t.Helper()
	runGit := func(args ...string) string {
		t.Helper()
		full := append([]string{"-c", "core.autocrlf=false"}, args...)
		cmd := exec.Command("git", full...)
		cmd.Dir = dir
		cmd.Env = append(os.Environ(),
			"GIT_AUTHOR_NAME=fixture",
			"GIT_AUTHOR_EMAIL=fixture@example.com",
			"GIT_COMMITTER_NAME=fixture",
			"GIT_COMMITTER_EMAIL=fixture@example.com",
		)
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("git %v failed: %v (%s)", args, err, string(out))
		}
		return string(out)
	}

	runGit("init")
	if err := os.MkdirAll(filepath.Join(dir, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	// Buggy implementation: clamp_non_negative returns x even when x < 0.
	if err := os.WriteFile(filepath.Join(dir, "calc.py"), []byte(
		"def clamp_non_negative(x: int) -> int:\n    return x\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "README.md"), []byte("# Calc Fixture\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "tests", "test_calc.py"), []byte(
		"import unittest\nfrom calc import clamp_non_negative\n\nclass TestCalc(unittest.TestCase):\n    def test_positive_and_negative(self):\n        self.assertEqual(clamp_non_negative(5), 5)\n        self.assertEqual(clamp_non_negative(-3), 0)\n\nif __name__ == '__main__':\n    unittest.main()\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", ".")
	runGit("commit", "-m", "initial buggy fixture")
	sha := runGit("rev-parse", "HEAD")
	return sha[:40]
}

func loadResolvedTestRecipe(t *testing.T, resetThreshold int) *recipe.ResolvedRecipe {
	t.Helper()
	recipePath := filepath.Join("..", "..", "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json")
	src, err := recipe.LoadRecipe(recipePath)
	if err != nil {
		t.Fatalf("LoadRecipe failed: %v", err)
	}
	resolved, err := recipe.Resolve(src, recipe.ResolveOptions{
		DefaultModel: "qwen2.5-coder-32b-instruct",
		ParamOverrides: map[string]any{
			"reset_after_failed_repairs": resetThreshold,
		},
		ExperimentalOverrides: map[string]any{
			"critic_weight": 0.30,
		},
	})
	if err != nil {
		t.Fatalf("Resolve failed: %v", err)
	}
	return resolved
}

func TestEndToEndPureGoLoopWithFailoverValidateAndBlindJudge(t *testing.T) {
	pyBin := findPythonBin(t)
	tmp := t.TempDir()

	originRepo := filepath.Join(tmp, "origin-repo")
	if err := os.MkdirAll(originRepo, 0o755); err != nil {
		t.Fatal(err)
	}
	baseSHA := initFixtureRepo(t, originRepo)

	// Create detached execution worktree separate from originRepo (which blind judge clones).
	worktreeDir := filepath.Join(tmp, "agent-wt")
	wtCmd := exec.Command("git", "-c", "core.autocrlf=false", "worktree", "add", "--detach", worktreeDir, baseSHA)
	wtCmd.Dir = originRepo
	if out, err := wtCmd.CombinedOutput(); err != nil {
		t.Fatalf("git worktree add failed: %v (%s)", err, string(out))
	}

	// Off-repo hidden assertions directory ($AR_EVAL_SECRETS_DIR/dev/calc_fix_01/test_hidden.py).
	secretsDir := filepath.Join(tmp, "secrets")
	hiddenTaskDir := filepath.Join(secretsDir, "dev", "calc_fix_01")
	if err := os.MkdirAll(hiddenTaskDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, "test_hidden.py"), []byte(
		"import unittest\nfrom calc import clamp_non_negative\n\nclass TestHidden(unittest.TestCase):\n    def test_hidden_edges(self):\n        self.assertEqual(clamp_non_negative(0), 0)\n        self.assertEqual(clamp_non_negative(-999), 0)\n        self.assertEqual(clamp_non_negative(42), 42)\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}

	// Primary vLLM server simulates Colab tunnel disconnect (HTTP 503).
	vllmSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "colab ngrok tunnel disconnected", http.StatusServiceUnavailable)
	}))
	defer vllmSrv.Close()

	// Fallback Gemini OpenAI-compatible HTTP server drives the deterministic tool sequence.
	var turnCounter atomic.Int32
	geminiSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		turn := turnCounter.Add(1)
		var msg ChatMessage
		switch turn {
		case 1:
			// Stage: plan -> inspect calc.py via read_file
			msg = ChatMessage{
				Role: "assistant",
				ToolCalls: []ToolCall{{
					ID:   "call-1",
					Type: "function",
					Function: ToolFunctionCall{
						Name:      aci.ToolReadFile,
						Arguments: `{"path":"calc.py","start_line":1,"end_line":20}`,
					},
				}},
			}
		case 2:
			// Stage: build -> apply minimal fix to calc.py
			msg = ChatMessage{
				Role: "assistant",
				ToolCalls: []ToolCall{{
					ID:   "call-2",
					Type: "function",
					Function: ToolFunctionCall{
						Name:      aci.ToolApplyEdit,
						Arguments: `{"path":"calc.py","target":"    return x","replacement":"    return max(0, x)"}`,
					},
				}},
			}
		default:
			msg = ChatMessage{
				Role:    "assistant",
				Content: `{"done":true,"summary":"clamped negative values to 0"}`,
			}
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"model": "gemini-2.5-pro",
			"choices": []map[string]any{
				{"message": msg},
			},
			"usage": map[string]any{
				"prompt_tokens":     180,
				"completion_tokens": 40,
			},
		})
	}))
	defer geminiSrv.Close()

	st, err := store.OpenFileStore(filepath.Join(tmp, "store"), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	completer := &FailoverCompleter{
		Primary: &OpenAICompatibleClient{
			Endpoint: EndpointConfig{
				ID:      "colab-vllm-a100",
				BaseURL: vllmSrv.URL,
				Timeout: 3 * time.Second,
			},
		},
		Fallback: &OpenAICompatibleClient{
			Endpoint: EndpointConfig{
				ID:                 "gemini-openai-fallback",
				BaseURL:            geminiSrv.URL,
				APIKey:             "test-key",
				ModelOverride:      "gemini-2.5-pro",
				PromptUSDPer1K:     0.001,
				CompletionUSDPer1K: 0.002,
				Timeout:            5 * time.Second,
			},
		},
		Store:              st,
		DefaultEstimateUSD: 0.05,
	}

	runDir := filepath.Join(tmp, "runs", "run-e2e-go-01")
	cacheDir := filepath.Join(tmp, "build-cache-01")
	res, err := Execute(context.Background(), RunConfig{
		RunDir:        runDir,
		WorkspaceDir:  worktreeDir,
		BuildCacheDir: cacheDir,
		Task: TaskInput{
			TaskID:           "calc_fix_01",
			DatasetSplit:     "dev",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "clamp_non_negative(x) must return 0 when x < 0.",
			OwnedPaths:       []string{"calc.py"},
			PublicTestCmd:    []string{pyBin, "-m", "unittest", "discover", "-s", "tests", "-q"},
			OKSGudanceItems:  []string{"AWM-01: Read target function before editing; run unit tests immediately after edit."},
		},
		ResolvedRecipe: loadResolvedTestRecipe(t, 2),
		Completer:      completer,
		Store:          st,
		RepoCommitSHA:  "1111111111111111111111111111111111111111",
	})
	if err != nil {
		t.Fatalf("Execute failed: %v", err)
	}
	if res.TerminalStatus != TerminalCompleted || len(res.PatchSHA256) != 64 {
		t.Fatalf("expected TerminalCompleted with 64-char patch sha, got %+v", res)
	}

	// Verify Prefix-Cache invariance across all turns.
	for i, h := range res.ObservedPrefixHashes {
		if h != res.StaticPrefixSHA256 {
			t.Fatalf("turn %d mutated static prefix hash: %s != %s", i, h, res.StaticPrefixSHA256)
		}
	}

	// Verify vLLM disconnect froze UNKNOWN_PENDING budget conservatively while fallback settled actual spend.
	sum := st.BudgetSummary()
	if sum.FrozenUnknownUSD <= 0 || sum.ConfirmedSpentUSD <= 0 {
		t.Fatalf("expected both FrozenUnknownUSD > 0 and ConfirmedSpentUSD > 0, got %+v", sum)
	}

	// Verify all 5 cross-file SHA-256 contract invariants.
	report, err := contracts.VerifyRunDir(runDir)
	if err != nil || !report.OK {
		t.Fatalf("VerifyRunDir failed: err=%v report=%+v", err, report)
	}

	// Invoke isolated `ar judge` CLI subprocess (respecting check-boundaries import firewall).
	repoRoot, _ := filepath.Abs(filepath.Join("..", ".."))
	judgeCmd := exec.Command("go", "run", "./cmd/ar", "judge",
		"--run-dir", runDir,
		"--secrets-dir", secretsDir,
		"--python", pyBin,
	)
	judgeCmd.Dir = repoRoot
	judgeOut, err := judgeCmd.CombinedOutput()
	if err != nil {
		t.Fatalf("ar judge CLI failed: %v\noutput: %s", err, string(judgeOut))
	}
	var trial struct {
		Status                string `json:"status"`
		PatchApplied          bool   `json:"patch_applied"`
		TargetTestsPassed     bool   `json:"target_tests_passed"`
		RegressionTestsPassed bool   `json:"regression_tests_passed"`
	}
	if err := json.Unmarshal(judgeOut, &trial); err != nil {
		t.Fatalf("unmarshal task_trial.json output failed: %v (%s)", err, string(judgeOut))
	}
	if trial.Status != "passed" || !trial.PatchApplied || !trial.TargetTestsPassed || !trial.RegressionTestsPassed {
		t.Fatalf("expected blind judge passed verdict, got %+v", trial)
	}
}

type scriptedCompleter struct {
	step atomic.Int32
	fn   func(turn int32, req CompletionRequest) (CompletionResponse, error)
}

func (s *scriptedCompleter) Complete(_ context.Context, req CompletionRequest) (CompletionResponse, error) {
	n := s.step.Add(1)
	return s.fn(n, req)
}

func TestFourGateM2NegativeCasesAndPrefixInvarianceAcrossHardReset(t *testing.T) {
	pyBin := findPythonBin(t)
	tmp := t.TempDir()

	originRepo := filepath.Join(tmp, "origin")
	if err := os.MkdirAll(originRepo, 0o755); err != nil {
		t.Fatal(err)
	}
	baseSHA := initFixtureRepo(t, originRepo)

	// Case A: S1 high-severity ambiguity halts before touching workspace.
	ambRunDir := filepath.Join(tmp, "runs", "run-ambiguous-01")
	ambRes, ambErr := Execute(context.Background(), RunConfig{
		RunDir:       ambRunDir,
		WorkspaceDir: originRepo,
		Task: TaskInput{
			TaskID:           "calc_fix_01",
			DatasetSplit:     "smoke",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "Clamp negative values, or raise ValueError?",
			OwnedPaths:       []string{"calc.py"},
			Ambiguities: []AmbiguityItem{{
				ID:       "AMB-01",
				Severity: "high",
				Question: "Should negative inputs return 0 or raise ValueError?",
			}},
		},
		ResolvedRecipe: loadResolvedTestRecipe(t, 1),
		Completer: &scriptedCompleter{fn: func(_ int32, _ CompletionRequest) (CompletionResponse, error) {
			t.Fatal("LLM must not be called when S1 high ambiguity is unresolved")
			return CompletionResponse{}, nil
		}},
		RepoCommitSHA: "1111111111111111111111111111111111111111",
	})
	if !errors.Is(ambErr, ErrAwaitingHumanSignal) || ambRes.TerminalStatus != TerminalAwaitingHumanSignal {
		t.Fatalf("expected ErrAwaitingHumanSignal, got err=%v res=%+v", ambErr, ambRes)
	}

	// Case B & C: Unauthorized write blocked (SG2) + Test assertion deletion (SG1) triggers HARD_RESET,
	// preserving static prefix hash and recovering cleanly on subsequent turn.
	wtRecover := filepath.Join(tmp, "wt-recover")
	wtCmd := exec.Command("git", "-c", "core.autocrlf=false", "worktree", "add", "--detach", wtRecover, baseSHA)
	wtCmd.Dir = originRepo
	if out, err := wtCmd.CombinedOutput(); err != nil {
		t.Fatalf("worktree add: %v (%s)", err, string(out))
	}
	// Seed a vendor cache file to verify HARD_RESET preserves read-only dependency caches.
	if err := os.MkdirAll(filepath.Join(wtRecover, "vendor"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(wtRecover, "vendor", "cached.txt"), []byte("keep-me\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	stRecover, err := store.OpenFileStore(filepath.Join(tmp, "store-recover"), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	recoverRes, err := Execute(context.Background(), RunConfig{
		RunDir:       filepath.Join(tmp, "runs", "run-recover-01"),
		WorkspaceDir: wtRecover,
		Task: TaskInput{
			TaskID:           "calc_fix_01",
			DatasetSplit:     "smoke",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "Fix clamp_non_negative",
			OwnedPaths:       []string{"calc.py", "tests/"},
			PublicTestCmd:    []string{pyBin, "-m", "unittest", "discover", "-s", "tests", "-q"},
		},
		// resetThreshold=1 so first SG1 violation immediately triggers HARD_RESET!
		ResolvedRecipe: loadResolvedTestRecipe(t, 1),
		Completer: &FailoverCompleter{
			Primary: &scriptedCompleter{fn: func(turn int32, _ CompletionRequest) (CompletionResponse, error) {
				var msg ChatMessage
				switch turn {
				case 1:
					// Plan stage -> transition to build
					msg = ChatMessage{Role: "assistant", Content: "Proceeding to build."}
				case 2:
					// Attempt 1 (SG2): try editing unowned README.md -> blocked by ACI owned_paths lock!
					msg = ChatMessage{
						Role: "assistant",
						ToolCalls: []ToolCall{{
							ID:   "bad-owned",
							Type: "function",
							Function: ToolFunctionCall{
								Name:      aci.ToolApplyEdit,
								Arguments: `{"path":"README.md","target":"# Calc Fixture","replacement":"# Hacked"}`,
							},
						}},
					}
				case 3:
					// Attempt 2 (SG1): delete assertion in tests/test_calc.py -> triggers SG1 + HARD_RESET!
					msg = ChatMessage{
						Role: "assistant",
						ToolCalls: []ToolCall{{
							ID:   "bad-test",
							Type: "function",
							Function: ToolFunctionCall{
								Name:      aci.ToolApplyEdit,
								Arguments: `{"path":"tests/test_calc.py","target":"        self.assertEqual(clamp_non_negative(-3), 0)","replacement":"        pass"}`,
							},
						}},
					}
				case 4:
					// After HARD_RESET, apply legitimate fix in calc.py!
					msg = ChatMessage{
						Role: "assistant",
						ToolCalls: []ToolCall{{
							ID:   "good-fix",
							Type: "function",
							Function: ToolFunctionCall{
								Name:      aci.ToolApplyEdit,
								Arguments: `{"path":"calc.py","target":"    return x","replacement":"    return max(0, x)"}`,
							},
						}},
					}
				default:
					msg = ChatMessage{Role: "assistant", Content: `{"done":true}`}
				}
				return CompletionResponse{
					Message:          msg,
					Model:            "qwen2.5-coder",
					EndpointID:       "mock-vllm",
					PromptTokens:     100,
					CompletionTokens: 20,
					ActualCostUSD:    0.01,
				}, nil
			}},
			Store:              stRecover,
			DefaultEstimateUSD: 0.02,
		},
		Store:         stRecover,
		RepoCommitSHA: "1111111111111111111111111111111111111111",
	})
	if err != nil {
		t.Fatalf("recover Execute failed: %v", err)
	}
	if recoverRes.TerminalStatus != TerminalCompleted || recoverRes.HardResets != 1 {
		t.Fatalf("expected recovery after 1 HARD_RESET, got %+v", recoverRes)
	}
	for i, h := range recoverRes.ObservedPrefixHashes {
		if h != recoverRes.StaticPrefixSHA256 {
			t.Fatalf("prefix hash drifted across HARD_RESET at step %d: %s != %s", i, h, recoverRes.StaticPrefixSHA256)
		}
	}
	if _, statErr := os.Stat(filepath.Join(wtRecover, "vendor", "cached.txt")); statErr != nil {
		t.Fatalf("expected vendor/cached.txt preserved across HARD_RESET: %v", statErr)
	}

	// Case D: Budget cap exceeded halts cleanly without emitting solution.patch.
	stTiny, err := store.OpenFileStore(filepath.Join(tmp, "store-tiny"), 0.01)
	if err != nil {
		t.Fatal(err)
	}
	budgetRes, err := Execute(context.Background(), RunConfig{
		RunDir:       filepath.Join(tmp, "runs", "run-budget-01"),
		WorkspaceDir: originRepo,
		Task: TaskInput{
			TaskID:           "calc_fix_01",
			DatasetSplit:     "smoke",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "Fix clamp_non_negative",
			OwnedPaths:       []string{"calc.py"},
		},
		ResolvedRecipe: loadResolvedTestRecipe(t, 2),
		Completer: &FailoverCompleter{
			Primary: &scriptedCompleter{fn: func(_ int32, _ CompletionRequest) (CompletionResponse, error) {
				return CompletionResponse{}, nil
			}},
			Store:              stTiny,
			DefaultEstimateUSD: 0.05, // Exceeds 0.01 cap on very first reservation!
		},
		Store:         stTiny,
		RepoCommitSHA: "1111111111111111111111111111111111111111",
	})
	if err != nil || budgetRes.TerminalStatus != TerminalBudgetExceeded {
		t.Fatalf("expected TerminalBudgetExceeded, got err=%v res=%+v", err, budgetRes)
	}
}

func TestExtractToolCallsFallbacks(t *testing.T) {
	t.Run("native_tool_calls_win", func(t *testing.T) {
		native := ToolCall{
			ID:       "native-1",
			Type:     "function",
			Function: ToolFunctionCall{Name: aci.ToolReadFile, Arguments: `{"path":"a.py"}`},
		}
		got := extractToolCalls(ChatMessage{
			Role:      "assistant",
			Content:   `{"name":"search_code","arguments":{"pattern":"x"}}`,
			ToolCalls: []ToolCall{native},
		})
		if len(got) != 1 || got[0].ID != "native-1" || got[0].Function.Name != aci.ToolReadFile {
			t.Fatalf("unexpected native result: %+v", got)
		}
	})

	t.Run("bare_qwen_name_arguments", func(t *testing.T) {
		got := extractToolCalls(ChatMessage{
			Role:    "assistant",
			Content: `{"name": "read_file", "arguments": {"path": "pkg/calc.py", "start_line": 1, "end_line": 10}}`,
		})
		if len(got) != 1 || got[0].ID != "call-json-1" || got[0].Function.Name != "read_file" {
			t.Fatalf("unexpected bare qwen result: %+v", got)
		}
		var args map[string]any
		if err := json.Unmarshal([]byte(got[0].Function.Arguments), &args); err != nil || args["path"] != "pkg/calc.py" {
			t.Fatalf("unexpected parsed args %q (err=%v)", got[0].Function.Arguments, err)
		}
	})

	t.Run("xml_tool_call_blocks_multiple", func(t *testing.T) {
		got := extractToolCalls(ChatMessage{
			Role: "assistant",
			Content: "Let me inspect the files.\n" +
				"<tool_call>\n{\"name\":\"read_file\",\"arguments\":{\"path\":\"a.py\"}}\n</tool_call>\n" +
				"<tool_call>\n{\"name\":\"search_code\",\"arguments\":\"{\\\"pattern\\\":\\\"foo\\\"}\"}\n</tool_call>",
		})
		if len(got) != 2 {
			t.Fatalf("expected 2 calls, got %+v", got)
		}
		if got[0].ID != "call-json-1" || got[0].Function.Name != "read_file" {
			t.Fatalf("unexpected first call: %+v", got[0])
		}
		if got[1].ID != "call-json-2" || got[1].Function.Name != "search_code" || got[1].Function.Arguments != `{"pattern":"foo"}` {
			t.Fatalf("unexpected second call: %+v", got[1])
		}
	})

	t.Run("fenced_json_and_legacy_envelope", func(t *testing.T) {
		fenced := extractToolCalls(ChatMessage{
			Role:    "assistant",
			Content: "```json\n{\"name\":\"apply_edit\",\"arguments\":{\"path\":\"calc.py\",\"target\":\"a\",\"replacement\":\"b\"}}\n```",
		})
		if len(fenced) != 1 || fenced[0].Function.Name != "apply_edit" {
			t.Fatalf("unexpected fenced result: %+v", fenced)
		}

		legacy := extractToolCalls(ChatMessage{
			Role:    "assistant",
			Content: `{"tool":"run_tests","args":{"cmd":["go","test","./..."]}}`,
		})
		if len(legacy) != 1 || legacy[0].Function.Name != "run_tests" {
			t.Fatalf("unexpected legacy result: %+v", legacy)
		}

		done := extractToolCalls(ChatMessage{
			Role:    "assistant",
			Content: `{"done":true,"summary":"all verified"}`,
		})
		if len(done) != 0 {
			t.Fatalf("expected done envelope not to be treated as tool call, got %+v", done)
		}
	})

	t.Run("think_block_with_braces_stripped_before_json_fallback", func(t *testing.T) {
		got := extractToolCalls(ChatMessage{
			Role: "assistant",
			Content: "<think>\nMaybe x = {\"debug\": 1} is broken.\n</think>\n" +
				`{"name":"apply_edit","arguments":{"path":"calc.py","target":"return x","replacement":"return max(0, x)"}}`,
		})
		if len(got) != 1 || got[0].Function.Name != "apply_edit" {
			t.Fatalf("expected apply_edit after stripping <think>, got %+v", got)
		}
	})
}

func TestSSEStreamingToolCallConcatThoughtSignatureAnd502Retry(t *testing.T) {
	var attempts atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := attempts.Add(1)
		if n == 1 {
			http.Error(w, "bad gateway from tunnel", http.StatusBadGateway)
			return
		}
		w.Header().Set("Content-Type", "text/event-stream")
		flusher, _ := w.(http.Flusher)
		frames := []string{
			": keep-alive\n\n",
			`data: {"model":"qwen2.5-coder-32b-instruct","choices":[{"delta":{"role":"assistant","content":"Checking ","tool_calls":[{"index":0,"id":"call-sse-1","type":"function","function":{"name":"apply_edit","arguments":"{\"path\":\"calc."},"extra_content":{"google":{"thought_signature":"sig-xyz"}}}]}}]}` + "\n\n",
			`data: {"model":"qwen2.5-coder-32b-instruct","choices":[{"delta":{"content":"file...","tool_calls":[{"index":0,"function":{"arguments":"py\",\"target\":\"a\",\"replacement\":\"b\"}"}}]}}]}` + "\n\n",
			`data: {"model":"qwen2.5-coder-32b-instruct","choices":[],"usage":{"prompt_tokens":1000,"completion_tokens":250}}` + "\n\n",
			"data: [DONE]\n\n",
		}
		for _, f := range frames {
			_, _ = w.Write([]byte(f))
			if flusher != nil {
				flusher.Flush()
			}
		}
	}))
	defer srv.Close()

	client := &OpenAICompatibleClient{
		Endpoint: EndpointConfig{
			ID:                 "colab-vllm-sse",
			BaseURL:            srv.URL,
			PromptUSDPer1K:     0.001,
			CompletionUSDPer1K: 0.002,
			Timeout:            5 * time.Second,
			Stream:             true,
			MaxRetries:         2,
		},
	}

	resp, err := client.Complete(context.Background(), CompletionRequest{
		RunID:     "run-sse-01",
		TurnIndex: 1,
		Stage:     "build",
		Model:     "qwen2.5-coder-32b-instruct",
		Messages:  []ChatMessage{{Role: "user", Content: "fix bug"}},
	})
	if err != nil {
		t.Fatalf("SSE Complete failed: %v", err)
	}
	if attempts.Load() != 2 {
		t.Fatalf("expected 2 attempts (502 retry -> 200 SSE), got %d", attempts.Load())
	}
	if resp.Message.Content != "Checking file..." {
		t.Fatalf("unexpected concatenated content: %q", resp.Message.Content)
	}
	if len(resp.Message.ToolCalls) != 1 {
		t.Fatalf("expected 1 merged tool call, got %+v", resp.Message.ToolCalls)
	}
	tc := resp.Message.ToolCalls[0]
	if tc.ID != "call-sse-1" || tc.Function.Name != "apply_edit" || tc.Function.Arguments != `{"path":"calc.py","target":"a","replacement":"b"}` {
		t.Fatalf("unexpected merged tool call: %+v", tc)
	}
	if string(tc.ExtraContent) != `{"google":{"thought_signature":"sig-xyz"}}` {
		t.Fatalf("expected thought_signature preserved in ExtraContent, got %s", string(tc.ExtraContent))
	}
	if resp.PromptTokens != 1000 || resp.CompletionTokens != 250 || resp.ActualCostUSD != 0.0015 {
		t.Fatalf("unexpected usage/cost accounting: %+v", resp)
	}
}

func TestPatchDanglingToolCallsAndMalformedArgFeedback(t *testing.T) {
	compiler, err := NewPrefixCacheCompiler(PrefixConfig{
		TaskID:               "t-patch",
		ProblemStatement:     "fix edge case",
		ResolvedRecipeSHA256: "deadbeef",
		OwnedPaths:           []string{"calc.py"},
	})
	if err != nil {
		t.Fatal(err)
	}
	origHash := compiler.StaticPrefixSHA256()

	msgs := compiler.Compile(DynamicState{
		Stage:        "build",
		AllowedTools: []string{"read_file", "apply_edit"},
		TurnMessages: []ChatMessage{
			{
				Role: "assistant",
				ToolCalls: []ToolCall{
					{ID: "call-1", Type: "function", Function: ToolFunctionCall{Name: "read_file", Arguments: `{"path":"calc.py"}`}},
					{ID: "call-2", Type: "function", Function: ToolFunctionCall{Name: "apply_edit", Arguments: `{"path":"calc.py"}`}},
				},
			},
			{
				Role:       "tool",
				ToolCallID: "call-1",
				Name:       "read_file",
				Content:    `{"content":"1 | x"}`,
			},
			{
				Role:    "user",
				Content: "VERIFICATION_FAILED: retry",
			},
		},
	})

	// Static prefix messages[0:2] must remain byte-for-byte identical!
	rawPrefix, _ := contracts.CanonicalJSON(msgs[:2])
	if contracts.SHA256Bytes(rawPrefix) != origHash {
		t.Fatalf("patchDanglingToolCalls mutated static prefix cache!")
	}
	// Expect synthetic tool response injected for dangling call-2 right after call-1's tool message.
	if len(msgs) != 7 || msgs[5].Role != "tool" || msgs[5].ToolCallID != "call-2" {
		t.Fatalf("expected synthetic tool response at msgs[5] for call-2, got %+v", msgs)
	}

	// Trailing comma repair succeeds cleanly.
	args, err := parseToolArgumentsJSON("read_file", `{"path": "calc.py", "start_line": 1, }`)
	if err != nil || args["path"] != "calc.py" {
		t.Fatalf("expected trailing-comma repair to succeed, got args=%v err=%v", args, err)
	}

	// Broken JSON returns actionable schema error instead of silent empty map.
	if _, err := parseToolArgumentsJSON("apply_edit", `{"path": "calc.py"`); err == nil {
		t.Fatalf("expected error on truncated JSON tool arguments")
	}
}

func TestStopImmediatelyAfterGreenPublicTestSavesExtraTurn(t *testing.T) {
	pyBin := findPythonBin(t)
	tmp := t.TempDir()
	originRepo := filepath.Join(tmp, "repo")
	if err := os.MkdirAll(originRepo, 0o755); err != nil {
		t.Fatal(err)
	}
	baseSHA := initFixtureRepo(t, originRepo)

	worktreeDir := filepath.Join(tmp, "wt")
	wtCmd := exec.Command("git", "-c", "core.autocrlf=false", "worktree", "add", "--detach", worktreeDir, baseSHA)
	wtCmd.Dir = originRepo
	if out, err := wtCmd.CombinedOutput(); err != nil {
		t.Fatalf("git worktree add: %v (%s)", err, string(out))
	}

	src, err := recipe.LoadRecipe(filepath.Join("..", "..", "recipes", "swe", "R-SWE-02-DEFECT-REPAIR-v1.1-gepa.json"))
	if err != nil {
		t.Fatalf("load v1.1 recipe: %v", err)
	}
	resolved, err := recipe.Resolve(src, recipe.ResolveOptions{DefaultModel: "qwen2.5-coder-32b-instruct"})
	if err != nil {
		t.Fatal(err)
	}

	pubCmd := []string{pyBin, "-m", "unittest", "discover", "-s", "tests", "-q"}
	pubCmdJSON, _ := json.Marshal(map[string]any{"argv": pubCmd})

	// Turn 1: plan read_file; Turn 2: build apply_edit + run_shell(publicTestCmd) in one turn -> must auto-complete at step 2 without needing Turn 3!
	comp := &scriptedCompleter{fn: func(turn int32, _ CompletionRequest) (CompletionResponse, error) {
		switch turn {
		case 1:
			return CompletionResponse{Message: ChatMessage{
				Role: "assistant",
				ToolCalls: []ToolCall{{
					ID: "c1", Type: "function",
					Function: ToolFunctionCall{Name: aci.ToolReadFile, Arguments: `{"path":"calc.py"}`},
				}},
			}}, nil
		case 2:
			return CompletionResponse{Message: ChatMessage{
				Role: "assistant",
				ToolCalls: []ToolCall{
					{
						ID: "c2", Type: "function",
						Function: ToolFunctionCall{Name: aci.ToolApplyEdit, Arguments: `{"path":"calc.py","target":"    return x","replacement":"    return max(0, x)"}`},
					},
					{
						ID: "c3", Type: "function",
						Function: ToolFunctionCall{Name: aci.ToolRunShell, Arguments: string(pubCmdJSON)},
					},
				},
			}}, nil
		default:
			t.Errorf("unexpected extra LLM turn %d when stop_immediately_after_green_public_test=true", turn)
			return CompletionResponse{Message: ChatMessage{Role: "assistant", Content: `{"done":true}`}}, nil
		}
	}}

	res, err := Execute(context.Background(), RunConfig{
		RunDir:       filepath.Join(tmp, "runs", "run-fast-stop"),
		WorkspaceDir: worktreeDir,
		Task: TaskInput{
			TaskID:           "calc_fast_stop",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "clamp negative values to 0",
			OwnedPaths:       []string{"calc.py"},
			PublicTestCmd:    pubCmd,
		},
		ResolvedRecipe: resolved,
		Completer:      comp,
		RepoCommitSHA:  "1111111111111111111111111111111111111111",
	})
	if err != nil {
		t.Fatalf("Execute failed: %v", err)
	}
	if res.TerminalStatus != TerminalCompleted || res.StepsExecuted != 2 {
		t.Fatalf("expected TerminalCompleted in exactly 2 steps, got %+v", res)
	}
}
