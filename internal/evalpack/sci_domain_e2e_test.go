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
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/recipe"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// TestR4SciDomainPackZeroKernelChangeE2E proves that plugging in DomainPack #2
// ("scientific-computing") and R-SCI-01 works end-to-end across unmodified
// agentloop, contracts, judge, and gate packages.
func TestR4SciDomainPackZeroKernelChangeE2E(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping heavy nested-build/worktree E2E test in -short mode")
	}
	tmp := t.TempDir()
	repoRootAbs, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}

	originRepo := filepath.Join(tmp, "sci-origin")
	if err := os.MkdirAll(filepath.Join(originRepo, "physics"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(originRepo, "tests"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "physics", "__init__.py"), []byte(""), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "physics", "arrhenius.py"), []byte(
		"import math\nR_GAS = 8.314462618\n\ndef rate_constant(a_factor, ea_j_mol, temp_k):\n    return a_factor * math.exp(-ea_j_mol / (R_GAS * temp_k))\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(originRepo, "tests", "test_public.py"), []byte(
		"import unittest\nfrom physics.arrhenius import rate_constant\nclass PubPhysics(unittest.TestCase):\n    def test_positive_temp(self):\n        self.assertGreater(rate_constant(1.0, 1000.0, 300.0), 0.0)\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	runGitCmd(t, originRepo, "init")
	runGitCmd(t, originRepo, "config", "user.email", "sci@example.invalid")
	runGitCmd(t, originRepo, "config", "user.name", "SciR4")
	runGitCmd(t, originRepo, "add", ".")
	runGitCmd(t, originRepo, "commit", "-m", "initial arrhenius fixture")
	baseSHA := trimHead(runGitCmd(t, originRepo, "rev-parse", "HEAD"))

	wtDir := filepath.Join(tmp, "sci-wt")
	if out, wtErr := exec.Command("git", "-C", originRepo, "worktree", "add", "--detach", wtDir, baseSHA).CombinedOutput(); wtErr != nil {
		t.Fatalf("worktree add: %v (%s)", wtErr, string(out))
	}

	// Off-repo hidden scientific ground-truth + numerical physics assertions.
	secretsDir := filepath.Join(tmp, "off-repo-sci-secrets")
	hiddenTaskDir := filepath.Join(secretsDir, "smoke", "sci_arrhenius_bounds")
	if err := os.MkdirAll(hiddenTaskDir, 0o755); err != nil {
		t.Fatal(err)
	}
	truthBytes, _ := json.Marshal(domain.HiddenGroundTruthSpec{
		TaskID: "sci_arrhenius_bounds",
		HiddenRules: map[string]string{
			"sci-units-tolerance":     "Raise ValueError if temp_k <= 0 or ea_j_mol < 0; return deterministic float64 rate",
			"sci-conservation-bounds": "Preserve R_GAS = 8.314462618 precision within rtol=1e-9",
		},
		AcceptanceNotes: []string{"Reject non-positive Kelvin temperature with ValueError"},
	})
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, HiddenRequirementsFilename), truthBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(hiddenTaskDir, "test_hidden_physics.py"), []byte(
		"import unittest\nfrom physics.arrhenius import rate_constant\nclass HiddenPhysics(unittest.TestCase):\n    def test_non_positive_kelvin_raises(self):\n        with self.assertRaises(ValueError):\n            rate_constant(1.0, 1000.0, 0.0)\n        with self.assertRaises(ValueError):\n            rate_constant(1.0, 1000.0, -50.0)\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}

	sim := &OffRepoUserSimulator{}
	responder, err := sim.NewClarificationResponder(secretsDir, originRepo, "smoke", "sci_arrhenius_bounds")
	if err != nil {
		t.Fatalf("NewClarificationResponder failed: %v", err)
	}

	srcRecipe, err := recipe.LoadRecipe(filepath.Join(repoRootAbs, "recipes", "sci", "R-SCI-01-NUMERICAL-EXPERIMENT.json"))
	if err != nil {
		t.Fatalf("LoadRecipe(R-SCI-01) failed: %v", err)
	}
	if srcRecipe.Domain != domain.SciPackID {
		t.Fatalf("expected recipe domain %q, got %q", domain.SciPackID, srcRecipe.Domain)
	}
	resolved, err := recipe.Resolve(srcRecipe, recipe.ResolveOptions{DefaultModel: "mock-sci-model"})
	if err != nil {
		t.Fatalf("recipe.Resolve(R-SCI-01) failed: %v", err)
	}

	var turn atomic.Int32
	mockLLM := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var msg agentloop.ChatMessage
		switch turn.Add(1) {
		case 1:
			msg = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:   "sci-tc-1",
					Type: "function",
					Function: agentloop.ToolFunctionCall{
						Name:      aci.ToolReadFile,
						Arguments: `{"path":"physics/arrhenius.py","start_line":1,"end_line":20}`,
					},
				}},
			}
		case 2:
			args, _ := json.Marshal(map[string]string{
				"path":        "physics/arrhenius.py",
				"target":      "def rate_constant(a_factor, ea_j_mol, temp_k):\n    return a_factor * math.exp(-ea_j_mol / (R_GAS * temp_k))",
				"replacement": "def rate_constant(a_factor, ea_j_mol, temp_k):\n    if temp_k <= 0 or ea_j_mol < 0:\n        raise ValueError('temp_k must be > 0 K and ea_j_mol >= 0')\n    return a_factor * math.exp(-ea_j_mol / (R_GAS * temp_k))",
			})
			msg = agentloop.ChatMessage{
				Role: "assistant",
				ToolCalls: []agentloop.ToolCall{{
					ID:       "sci-tc-2",
					Type:     "function",
					Function: agentloop.ToolFunctionCall{Name: aci.ToolApplyEdit, Arguments: string(args)},
				}},
			}
		default:
			msg = agentloop.ChatMessage{Role: "assistant", Content: `{"done":true,"summary":"validated Kelvin > 0 physical invariant"}`}
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"model":   "mock-sci-model",
			"choices": []map[string]any{{"message": msg}},
			"usage":   map[string]any{"prompt_tokens": 160, "completion_tokens": 40},
		})
	}))
	defer mockLLM.Close()

	st, err := store.OpenSQLiteStore(filepath.Join(tmp, "r4_sci.sqlite"), 2.0)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()

	runDir := filepath.Join(tmp, "runs", "sci-r4-01")
	execRes, err := agentloop.Execute(context.Background(), agentloop.RunConfig{
		RunDir:         runDir,
		WorkspaceDir:   wtDir,
		ResolvedRecipe: resolved,
		DomainPack:     domain.NewSciPack(),
		ClarificationResponder: responder,
		Completer: &agentloop.FailoverCompleter{
			Primary: &agentloop.OpenAICompatibleClient{
				Endpoint: agentloop.EndpointConfig{ID: "mock-sci", BaseURL: mockLLM.URL, Timeout: 5 * time.Second},
			},
			Store:              st,
			DefaultEstimateUSD: 0.01,
		},
		Store:         st,
		RepoCommitSHA: "dddddddddddddddddddddddddddddddddddddddd",
		Task: agentloop.TaskInput{
			TaskID:           "sci_arrhenius_bounds",
			DatasetSplit:     "smoke",
			RepoPath:         originRepo,
			BaseCommit:       baseSHA,
			ProblemStatement: "Compute Arrhenius rate_constant for physical parameters.",
			OwnedPaths:       []string{"physics/arrhenius.py"},
			PublicTestCmd:    []string{"python3", "-m", "unittest", "discover", "-s", "tests", "-q"},
		},
	})
	if err != nil || execRes.TerminalStatus != agentloop.TerminalCompleted {
		t.Fatalf("R4 sci Execute failed: err=%v res=%+v", err, execRes)
	}
	if execRes.DeltaSpecVersion != 2 || execRes.ClarificationRounds != 1 {
		t.Fatalf("expected DeltaSpec v2 after 1 sci clarification round, got %+v", execRes)
	}

	rep, err := contracts.VerifyRunDir(runDir)
	if err != nil || !rep.OK {
		t.Fatalf("VerifyRunDir failed: %v %+v", err, rep)
	}
	trial, err := judge.JudgeRun(context.Background(), runDir, judge.Options{SecretsDir: secretsDir, PythonBin: "python3"})
	if err != nil {
		t.Fatalf("JudgeRun failed: %v", err)
	}
	if trial.Status != judge.StatusPassed || !trial.ValidForFormalComparison || trial.RecipeID != "R-SCI-01-NUMERICAL-EXPERIMENT" {
		t.Fatalf("unexpected R4 sci trial verdict: %+v", trial)
	}

	gov, govSHA, err := gate.LoadGovernance(filepath.Join(repoRootAbs, "eval_packs", "governance.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	verdict, err := gate.Evaluate(context.Background(), gate.EvaluateRequest{
		BatchID:                "r4-sci-closed-loop",
		DatasetSplit:           "smoke",
		BaselineBatchID:        "sci-base",
		CandidateBatchID:       "sci-cand",
		Governance:             gov,
		GovernancePolicySHA256: govSHA,
		BaselineTrials: []judge.TaskTrial{{
			TrialID:               "t-sci-base",
			RunID:                 "sci-base-01",
			TaskID:                "sci_arrhenius_bounds",
			DatasetSplit:          "smoke",
			RecipeID:              "R-SCI-01-NUMERICAL-EXPERIMENT",
			RecipeContentSHA256:   trial.RecipeContentSHA256,
			Status:                judge.StatusFailed,
			FailureCategory:       domain.FailureIntentGap,
			PatchApplied:          true,
			RegressionTestsPassed: true,
		}},
		CandidateTrials: []judge.TaskTrial{*trial},
	})
	if err != nil {
		t.Fatalf("gate.Evaluate failed: %v", err)
	}
	if verdict.Metrics4D.Delivery["candidate_pass_at_1"] != 1.0 {
		t.Fatalf("expected candidate_pass_at_1 == 1.0, got %+v", verdict.Metrics4D.Delivery)
	}
}
