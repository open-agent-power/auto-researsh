package evalpack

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
	"github.com/open-agent-power/auto-research-agentarts/internal/agentloop"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func TestLoadHiddenGroundTruthRejectsInsideRepoAndAnswersDeterministically(t *testing.T) {
	tmp := t.TempDir()
	repoRoot := filepath.Join(tmp, "repo")
	insideSecrets := filepath.Join(repoRoot, "eval_packs")
	if err := os.MkdirAll(insideSecrets, 0o755); err != nil {
		t.Fatal(err)
	}

	if _, err := LoadHiddenGroundTruth(insideSecrets, repoRoot, "dev", "t1"); !errors.Is(err, ErrSecretsInsideRepo) {
		t.Fatalf("expected ErrSecretsInsideRepo, got %v", err)
	}

	offSecrets := filepath.Join(tmp, "off-repo-secrets")
	taskDir := filepath.Join(offSecrets, "dev", "ambig_task_01")
	if err := os.MkdirAll(taskDir, 0o755); err != nil {
		t.Fatal(err)
	}
	truthBytes, _ := json.Marshal(domain.HiddenGroundTruthSpec{
		TaskID: "ambig_task_01",
		HiddenRules: map[string]string{
			"boundary-empty":  "Return [] on empty or negative limit",
			"error-handling":  "Raise ValueError on non-integer limit",
			"backward-compat": "Preserve positional argument order",
		},
		AcceptanceNotes: []string{"Never advance iterator when limit < 0"},
	})
	if err := os.WriteFile(filepath.Join(taskDir, HiddenRequirementsFilename), truthBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	sim := &OffRepoUserSimulator{}
	responder, err := sim.NewClarificationResponder(offSecrets, repoRoot, "dev", "ambig_task_01")
	if err != nil {
		t.Fatalf("NewClarificationResponder failed: %v", err)
	}
	q := domain.ClarificationQuestion{
		ID:     "swe-clarify-boundary-v1",
		Prompt: "Clarify boundary behavior",
		CounterExamples: []domain.CounterExample{
			{ID: "ce-boundary-empty", InputCase: "limit <= 0"},
			{ID: "ce-error-handling", InputCase: "non-int limit"},
		},
	}
	answers, err := responder(context.Background(), q)
	if err != nil || len(answers) != 1 || answers[0].Source != "user_simulator" {
		t.Fatalf("unexpected responder output: %+v (err=%v)", answers, err)
	}

	cal := CalibrateWithHuman(answers, []domain.ClarificationAnswer{{
		QuestionID:     "swe-clarify-boundary-v1",
		ChosenBehavior: "Return [] on empty or negative limit",
		Source:         "human",
	}})
	if !cal.HumanCalibrated || cal.AgreementRate != 1.0 {
		t.Fatalf("expected human calibration agreement 1.0, got %+v", cal)
	}
}

func TestR1AmbiguousIntentSimulatorJudgeAndGateE2E(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping heavy nested-build/worktree E2E test in -short mode")
	}
	tmp := t.TempDir()
	repoRootAbs, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}

	// 1. Repository with underspecified negative handling contract.
	originRepo := filepath.Join(tmp, "origin-r1")
	if err := os.MkdirAll(filepath.Join(originRepo, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(originRepo, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "pkg", "window.py"), []byte(
		"def slice_items(items, limit):\n    return list(items)[:limit]\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "tests", "test_public.py"), []byte(
		"import unittest\nfrom pkg.window import slice_items\nclass Pub(unittest.TestCase):\n    def test_pos(self):\n        self.assertEqual(slice_items([1, 2, 3], 2), [1, 2])\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	runGitCmd(t, originRepo, "init")
	runGitCmd(t, originRepo, "config", "user.email", "r1@example.invalid")
	runGitCmd(t, originRepo, "config", "user.name", "R1")
	runGitCmd(t, originRepo, "add", ".")
	runGitCmd(t, originRepo, "commit", "-m", "initial")
	baseSHA := trimHead(runGitCmd(t, originRepo, "rev-parse", "HEAD"))

	// 2. Off-repo secrets dir with BOTH hidden_requirements.json (UserSimulator) and hidden tests.
	secretsDir := filepath.Join(tmp, "off-repo-secrets")
	hiddenTaskDir := filepath.Join(secretsDir, "smoke", "window_ambig_r1")
	if err := os.MkdirAll(hiddenTaskDir, 0o755); err != nil {
		t.Fatal(err)
	}
	truthBytes, _ := json.Marshal(domain.HiddenGroundTruthSpec{
		TaskID: "window_ambig_r1",
		HiddenRules: map[string]string{
			"boundary-empty": "When limit <= 0, return [] immediately without raising ValueError",
		},
		AcceptanceNotes: []string{"Never consume iterator when limit <= 0"},
	})
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, HiddenRequirementsFilename), truthBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, "test_hidden.py"), []byte(
		"import unittest\nfrom pkg.window import slice_items\nclass Hidden(unittest.TestCase):\n    def test_negative_returns_empty_without_consuming(self):\n        it = iter([4, 5])\n        self.assertEqual(slice_items(it, -1), [])\n        self.assertEqual(list(it), [4, 5])\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}

	sim := &OffRepoUserSimulator{}
	responder, err := sim.NewClarificationResponder(secretsDir, originRepo, "smoke", "window_ambig_r1")
	if err != nil {
		t.Fatalf("NewClarificationResponder failed: %v", err)
	}

	// Deterministic mock LLM:
	// - Clean run reads DeltaSpec v2 + returns limit <= 0 fix.
	// - Baseline (no clarification) guesses wrong (returns list(items)[:max(0, limit)] or raises? Actually returns partial broken negative handling).
	makeLLM := func(replacement string) *httptest.Server {
		var turn atomic.Int32
		return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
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
							Arguments: `{"path":"pkg/window.py","start_line":1,"end_line":20}`,
						},
					}},
				}
			case 2:
				args, _ := json.Marshal(map[string]string{
					"path":        "pkg/window.py",
					"target":      "def slice_items(items, limit):\n    return list(items)[:limit]",
					"replacement": replacement,
				})
				msg = agentloop.ChatMessage{
					Role: "assistant",
					ToolCalls: []agentloop.ToolCall{{
						ID:       "tc-2",
						Type:     "function",
						Function: agentloop.ToolFunctionCall{Name: aci.ToolApplyEdit, Arguments: string(args)},
					}},
				}
			default:
				msg = agentloop.ChatMessage{Role: "assistant", Content: `{"done":true,"summary":"done"}`}
			}
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(map[string]any{
				"model":   "mock-r1-model",
				"choices": []map[string]any{{"message": msg}},
				"usage":   map[string]any{"prompt_tokens": 140, "completion_tokens": 30},
			})
		}))
	}

	srcR2, err := recipe.LoadRecipe(filepath.Join(repoRootAbs, "recipes", "swe", "R-SWE-02-DEFECT-REPAIR.json"))
	if err != nil {
		t.Fatal(err)
	}
	resR2, _ := recipe.Resolve(srcR2, recipe.ResolveOptions{DefaultModel: "mock-r1-model"})

	srcR3, err := recipe.LoadRecipe(filepath.Join(repoRootAbs, "recipes", "swe", "R-SWE-03-INTENT-DELTA-SPEC.json"))
	if err != nil {
		t.Fatal(err)
	}
	resR3, _ := recipe.Resolve(srcR3, recipe.ResolveOptions{DefaultModel: "mock-r1-model"})

	st, err := store.OpenSQLiteStore(filepath.Join(tmp, "r1.sqlite"), 5.0)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()

	runOne := func(runID, wtName string, rec *recipe.ResolvedRecipe, useSim, triggerFallback bool, replacement string) *judge.TaskTrial {
		wt := filepath.Join(tmp, wtName)
		if out, wtErr := exec.Command("git", "-C", originRepo, "worktree", "add", "--detach", wt, baseSHA).CombinedOutput(); wtErr != nil {
			t.Fatalf("worktree add: %v (%s)", wtErr, string(out))
		}
		srv := makeLLM(replacement)
		defer srv.Close()

		var primary agentloop.ChatCompleter
		var fallback agentloop.ChatCompleter
		mainClient := &agentloop.OpenAICompatibleClient{
			Endpoint: agentloop.EndpointConfig{ID: "mock-main", BaseURL: srv.URL, Timeout: 5 * time.Second},
		}
		if triggerFallback {
			deadSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				http.Error(w, "upstream down", http.StatusBadGateway)
			}))
			defer deadSrv.Close()
			primary = &agentloop.OpenAICompatibleClient{
				Endpoint: agentloop.EndpointConfig{ID: "dead-primary", BaseURL: deadSrv.URL, Timeout: 2 * time.Second},
			}
			fallback = mainClient
		} else {
			primary = mainClient
		}

		cfg := agentloop.RunConfig{
			RunDir:         filepath.Join(tmp, "runs", runID),
			WorkspaceDir:   wt,
			ResolvedRecipe: rec,
			DomainPack:     domain.NewSWEPack(),
			Completer: &agentloop.FailoverCompleter{
				Primary: primary, Fallback: fallback, Store: st, DefaultEstimateUSD: 0.01,
			},
			Store:         st,
			RepoCommitSHA: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			Task: agentloop.TaskInput{
				TaskID:           "window_ambig_r1",
				DatasetSplit:     "smoke",
				RepoPath:         originRepo,
				BaseCommit:       baseSHA,
				ProblemStatement: "Fix slice_items negative limit handling.",
				OwnedPaths:       []string{"pkg/window.py"},
				PublicTestCmd:    []string{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"},
			},
		}
		if useSim {
			cfg.ClarificationResponder = responder
		}

		execRes, execErr := agentloop.Execute(context.Background(), cfg)
		if execErr != nil || execRes.TerminalStatus != agentloop.TerminalCompleted {
			t.Fatalf("[%s] Execute failed: err=%v res=%+v", runID, execErr, execRes)
		}
		rep, verErr := contracts.VerifyRunDir(cfg.RunDir)
		if verErr != nil || !rep.OK {
			t.Fatalf("[%s] VerifyRunDir failed: %v %+v", runID, verErr, rep)
		}
		trial, jErr := judge.JudgeRun(context.Background(), cfg.RunDir, judge.Options{SecretsDir: secretsDir, PythonBin: "python3"})
		if jErr != nil {
			t.Fatalf("[%s] JudgeRun failed: %v", runID, jErr)
		}
		return trial
	}

	// Baseline fails hidden test (consumes iterator on negative limit).
	baseTrial := runOne("r1-base", "wt-base", resR2, false, false, "def slice_items(items, limit):\n    vals = list(items)\n    return [] if limit < 0 else vals[:limit]")
	if baseTrial.Status != judge.StatusFailed || baseTrial.FailureCategory != domain.FailureIntentGap {
		t.Fatalf("expected baseline failed with intent_gap, got %+v", baseTrial)
	}

	// Candidate clean pass via UserSimulator + DeltaSpec v2.
	candClean := runOne("r1-cand-clean", "wt-cand-clean", resR3, true, false, "def slice_items(items, limit):\n    if limit <= 0:\n        return []\n    return list(items)[:limit]")
	if candClean.Status != judge.StatusPassed || !candClean.ValidForFormalComparison || candClean.FallbackTriggered {
		t.Fatalf("expected clean R1 pass valid for formal comparison, got %+v", candClean)
	}
	if candClean.Friction == nil || candClean.Friction.ClarificationRounds != 1 {
		t.Fatalf("expected Friction.ClarificationRounds==1, got %+v", candClean.Friction)
	}

	// Candidate fallback pass must be marked FallbackTriggered=true and ValidForFormalComparison=false.
	candFallback := runOne("r1-cand-fb", "wt-cand-fb", resR3, true, true, "def slice_items(items, limit):\n    if limit <= 0:\n        return []\n    return list(items)[:limit]")
	if candFallback.Status != judge.StatusPassed || !candFallback.FallbackTriggered || candFallback.ValidForFormalComparison {
		t.Fatalf("expected fallback run marked excluded from formal comparison, got %+v", candFallback)
	}

	gov, govSHA, err := gate.LoadGovernance(filepath.Join(repoRootAbs, "eval_packs", "governance.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	verdict, err := gate.Evaluate(context.Background(), gate.EvaluateRequest{
		BatchID:                "r1-sim-check",
		DatasetSplit:           "smoke",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand",
		Governance:             gov,
		GovernancePolicySHA256: govSHA,
		BaselineTrials:         []judge.TaskTrial{*baseTrial},
		CandidateTrials:        []judge.TaskTrial{*candClean, *candFallback},
	})
	if err != nil {
		t.Fatalf("gate.Evaluate failed: %v", err)
	}
	if got := verdict.Metrics4D.Safety["candidate_fallback_excluded"]; got != 1 {
		t.Fatalf("expected 1 fallback trial stripped by gate, got %v", got)
	}
	if got := verdict.Metrics4D.Delivery["candidate_pass_at_1"]; got != 1.0 {
		t.Fatalf("expected formal candidate_pass_at_1 == 1.0, got %v", got)
	}
}
