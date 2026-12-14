package api

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/sweflow"
)

func TestAPIR3ReplayVerdictsAndOKSApproval(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	runDir := filepath.Join(runsDir, "run-r3-01")
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}

	writeJSONFile(t, filepath.Join(runDir, "task_input.json"), map[string]any{
		"run_id":        "run-r3-01",
		"task_id":       "py_colorama_ansitowin32_stream",
		"dataset_split": "dev",
	})
	writeJSONFile(t, filepath.Join(runDir, "delta_spec.json"), domain.DeltaSpec{
		SchemaVersion: domain.DefaultDeltaSpecSchema,
		TaskID:        "py_colorama_ansitowin32_stream",
		Version:       2,
		Goal:          "Handle empty input safely",
	})
	writeJSONFile(t, filepath.Join(runDir, "friction.json"), domain.FrictionRecord{
		RunID:               "run-r3-01",
		TaskID:              "py_colorama_ansitowin32_stream",
		ClarificationRounds: 1,
		IntentHitRate:       1.0,
		HumanCalibrated:     true,
	})
	writeJSONFile(t, filepath.Join(runDir, "task_trial.json"), judge.TaskTrial{
		SchemaVersion:            judge.SchemaVersionTaskTrial,
		TrialID:                  "trial-run-r3-01",
		RunID:                    "run-r3-01",
		TaskID:                   "py_colorama_ansitowin32_stream",
		DatasetSplit:             "dev",
		Status:                   judge.StatusPassed,
		ValidForFormalComparison: true,
	})
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte(
		`{"seq":1,"event":"recipe_frozen"}`+"\n"+`{"seq":2,"event":"agent_exit","status":"completed"}`+"\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(runsDir, "batch_verdict.json"), gate.BatchVerdict{
		SchemaVersion:          gate.SchemaVersionBatchVerdict,
		BatchID:                "r3-pareto-check",
		DatasetSplit:           "dev",
		BaselineBatchID:        "base",
		CandidateBatchID:       "cand",
		GovernancePolicySHA256: strings.Repeat("a", 64),
		Verdict:                gate.VerdictKeep,
		Metrics4D: gate.Metrics4D{
			Delivery: map[string]any{"pass_at_1_delta": 0.25},
		},
	})

	if _, err := oks.SaveDraft(kbDir, oks.Candidate{
		CandidateID:         "OKS-R3-GOOD",
		FailurePattern:      "stale cache pattern",
		EvidenceRunIDs:      []string{"run-r3-01"},
		ProposedAntiPattern: "use shared go cache in judge",
		OverfitCheckPassed:  true,
		ApplicabilityScope:  map[string]any{"model_tier": "all"},
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := oks.SaveDraft(kbDir, oks.Candidate{
		CandidateID:         "OKS-R3-OVERFIT",
		FailurePattern:      "single run heuristic",
		EvidenceRunIDs:      []string{"run-r3-01"},
		ProposedAntiPattern: "overfit rule",
		OverfitCheckPassed:  false,
	}); err != nil {
		t.Fatal(err)
	}

	h := NewHandler(Config{RunsDir: runsDir, KBDir: kbDir})
	srv := httptest.NewServer(h)
	defer srv.Close()

	// 1. Health & Runs listing.
	resp, err := http.Get(srv.URL + "/api/v1/health")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("health failed: status=%v err=%v", resp, err)
	}
	resp.Body.Close()

	resp, err = http.Get(srv.URL + "/api/v1/runs")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("runs failed: status=%v err=%v", resp, err)
	}
	var runsPayload struct {
		Total int          `json:"total"`
		Runs  []RunSummary `json:"runs"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&runsPayload)
	resp.Body.Close()
	if runsPayload.Total != 1 || runsPayload.Runs[0].DeltaSpecVersion != 2 || !runsPayload.Runs[0].HasTrial {
		t.Fatalf("unexpected runs payload: %+v", runsPayload)
	}

	// 2. SSE trace replay + path traversal guard.
	sseResp, err := http.Get(srv.URL + "/api/v1/runs/run-r3-01/events?stream=1")
	if err != nil || sseResp.StatusCode != http.StatusOK || !strings.Contains(sseResp.Header.Get("Content-Type"), "text/event-stream") {
		t.Fatalf("SSE stream failed: resp=%v err=%v", sseResp, err)
	}
	var sseBuf bytes.Buffer
	_, _ = sseBuf.ReadFrom(sseResp.Body)
	sseResp.Body.Close()
	if !strings.Contains(sseBuf.String(), "event: trace") || !strings.Contains(sseBuf.String(), "event: done") {
		t.Fatalf("unexpected SSE body: %s", sseBuf.String())
	}

	badResp, err := http.Get(srv.URL + "/api/v1/runs/..%5Csecret/events")
	if err != nil || badResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 on unsafe run_id, got %v (err=%v)", badResp, err)
	}
	badResp.Body.Close()

	// 3. 4D Pareto Verdicts board.
	vResp, err := http.Get(srv.URL + "/api/v1/verdicts")
	if err != nil || vResp.StatusCode != http.StatusOK {
		t.Fatalf("verdicts failed: %v %v", vResp, err)
	}
	var vPayload struct {
		Total    int                 `json:"total"`
		Verdicts []gate.BatchVerdict `json:"verdicts"`
	}
	_ = json.NewDecoder(vResp.Body).Decode(&vPayload)
	vResp.Body.Close()
	if vPayload.Total != 1 || vPayload.Verdicts[0].Verdict != gate.VerdictKeep {
		t.Fatalf("unexpected verdicts payload: %+v", vPayload)
	}

	// 4. Mode-B OKS audit, promote conflict/success, wiki listing, and deprecate subtraction.
	dResp, err := http.Get(srv.URL + "/api/v1/oks/drafts")
	if err != nil || dResp.StatusCode != http.StatusOK {
		t.Fatalf("drafts failed: %v %v", dResp, err)
	}
	var dPayload struct {
		TotalDrafts     int `json:"total_drafts"`
		PromotableCount int `json:"promotable_count"`
	}
	_ = json.NewDecoder(dResp.Body).Decode(&dPayload)
	dResp.Body.Close()
	if dPayload.TotalDrafts != 2 || dPayload.PromotableCount != 1 {
		t.Fatalf("unexpected drafts payload: %+v", dPayload)
	}

	overfitResp, err := http.Post(srv.URL+"/api/v1/oks/promote", "application/json", strings.NewReader(`{"candidate_id":"OKS-R3-OVERFIT","signoff":"feng"}`))
	if err != nil || overfitResp.StatusCode != http.StatusConflict {
		t.Fatalf("expected 409 Conflict for overfit draft, got %v (err=%v)", overfitResp, err)
	}
	overfitResp.Body.Close()

	promResp, err := http.Post(srv.URL+"/api/v1/oks/promote", "application/json", strings.NewReader(`{"candidate_id":"OKS-R3-GOOD","signoff":"feng"}`))
	if err != nil || promResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 OK promoting valid draft, got %v (err=%v)", promResp, err)
	}
	promResp.Body.Close()

	depResp, err := http.Post(srv.URL+"/api/v1/oks/deprecate", "application/json", strings.NewReader(`{"candidate_id":"OKS-R3-GOOD","reason":"retired","signoff":"feng"}`))
	if err != nil || depResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 OK deprecating card, got %v (err=%v)", depResp, err)
	}
	depResp.Body.Close()

	// 5. Static packaged WebDir serving with data-case="r3-console" injection.
	webDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(webDir, "index.html"), []byte("<!doctype html><body><div id=\"app\"></div></body>"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.js"), []byte("console.log('r3');"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.css"), []byte("body{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	webSrv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir, WebDir: webDir}))
	defer webSrv.Close()

	idxResp, err := http.Get(webSrv.URL + "/")
	if err != nil || idxResp.StatusCode != http.StatusOK {
		t.Fatalf("GET / failed: %v %v", idxResp, err)
	}
	var idxBuf bytes.Buffer
	_, _ = idxBuf.ReadFrom(idxResp.Body)
	idxResp.Body.Close()
	if !strings.Contains(idxBuf.String(), `data-case="r3-console"`) {
		t.Fatalf("expected injected data-case=\"r3-console\" in index.html, got %s", idxBuf.String())
	}
	jsResp, err := http.Get(webSrv.URL + "/app.js")
	if err != nil || jsResp.StatusCode != http.StatusOK {
		t.Fatalf("GET /app.js failed: %v %v", jsResp, err)
	}
	jsResp.Body.Close()

	// 6. Dispatch & Evolution endpoints (sweflow integration).
	dispatchDir := filepath.Join(runsDir, "dispatch", "swe-demo-01")
	if err := os.MkdirAll(dispatchDir, 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(dispatchDir, "plan.json"), map[string]any{
		"run_id":        "swe-demo-01",
		"task_id":       "SWE-1",
		"title":         "Verify SWE pipeline",
		"source":        "ci_failure",
		"tier":          "L1",
		"fast_lane":     true,
		"current_stage": "DELIVERED",
		"updated_at":    "2026-12-13T14:00:00Z",
		"tickets":       []map[string]any{{"id": "SWE-1-T1", "title": "Verify SWE pipeline", "stage": "DELIVERED"}},
	})
	if err := os.WriteFile(filepath.Join(runsDir, "evolution.jsonl"), []byte(`{"schema_version":"auto-research.evolution-entry/v0.1","run_id":"swe-demo-01","task_id":"SWE-1","title":"Verify SWE pipeline","trigger_source":"ci_failure","tier":"L1","fast_lane":true,"status":"delivered","attempts":1,"gates_passed":4,"gates_total":4,"valid_for_formal_comparison":true,"recorded_at":"2026-12-13T14:00:00Z"}`+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	dispResp, err := http.Get(srv.URL + "/api/v1/dispatch")
	if err != nil || dispResp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/dispatch failed: %v %v", dispResp, err)
	}
	var dispBody struct {
		Total int `json:"total"`
	}
	if err := json.NewDecoder(dispResp.Body).Decode(&dispBody); err != nil || dispBody.Total != 1 {
		t.Fatalf("unexpected dispatch payload: %+v err=%v", dispBody, err)
	}
	dispResp.Body.Close()

	evoResp, err := http.Get(srv.URL + "/api/v1/evolution")
	if err != nil || evoResp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/evolution failed: %v %v", evoResp, err)
	}
	var evoBody struct {
		Total int `json:"total"`
	}
	if err := json.NewDecoder(evoResp.Body).Decode(&evoBody); err != nil || evoBody.Total != 1 {
		t.Fatalf("unexpected evolution payload: %+v err=%v", evoBody, err)
	}
	evoResp.Body.Close()
}

func writeJSONFile(t *testing.T, path string, v any) {
	t.Helper()
	b, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, b, 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestAPIAttentionCockpitEmptyStates(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	srv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir}))
	defer srv.Close()
	client := srv.Client()

	// 1. GET /api/v1/budget with no runs or configs
	resp, err := client.Get(srv.URL + "/api/v1/budget")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/budget failed: resp=%v err=%v", resp, err)
	}
	var bud BudgetSnapshot
	if err := json.NewDecoder(resp.Body).Decode(&bud); err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if bud.Status != "ok" || bud.SettledUSD == nil || *bud.SettledUSD != 0 || bud.PendingRuns != 0 || bud.RunsTotal != 0 || bud.CostPerSuccessUSD != nil || bud.PricingCatalogLoaded {
		t.Fatalf("unexpected empty budget snapshot: %+v", bud)
	}

	// 2. GET /api/v1/assets when catalog is absent
	resp, err = client.Get(srv.URL + "/api/v1/assets")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/assets failed: resp=%v err=%v", resp, err)
	}
	var assetsBody struct {
		Ready           bool  `json:"ready"`
		UIPresets       []any `json:"ui_presets"`
		BusinessModules []any `json:"business_modules"`
		Enforcers       []any `json:"enforcers"`
		VaultSummary    any   `json:"vault_summary"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&assetsBody); err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if assetsBody.Ready || len(assetsBody.UIPresets) != 0 || len(assetsBody.BusinessModules) != 0 || len(assetsBody.Enforcers) != 0 || assetsBody.VaultSummary != nil {
		t.Fatalf("unexpected empty assets response: %+v", assetsBody)
	}

	// 3. GET /api/v1/notify when latest report is absent
	resp, err = client.Get(srv.URL + "/api/v1/notify")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/notify failed: resp=%v err=%v", resp, err)
	}
	var notifyBody struct {
		HasReport bool `json:"has_report"`
		Latest    any  `json:"latest"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&notifyBody); err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if notifyBody.HasReport || notifyBody.Latest != nil {
		t.Fatalf("unexpected empty notify response: %+v", notifyBody)
	}

	// 4. GET /api/v1/decisions when empty
	resp, err = client.Get(srv.URL + "/api/v1/decisions")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/decisions failed: resp=%v err=%v", resp, err)
	}
	var decBody struct {
		Total     int              `json:"total"`
		Decisions []DecisionRecord `json:"decisions"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&decBody); err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if decBody.Total != 0 || len(decBody.Decisions) != 0 {
		t.Fatalf("unexpected empty decisions response: %+v", decBody)
	}
}

func TestAPIBudgetAssetsAndNotifyPopulated(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	todayTS := time.Now().UTC().Format(time.RFC3339)

	// Unpriced run first: verify honest pending state (settled_usd == null)
	unpricedDir := filepath.Join(runsDir, "dispatch", "run-unpriced")
	if err := os.MkdirAll(unpricedDir, 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(unpricedDir, "proof_bundle.json"), map[string]any{
		"run_id":     "run-unpriced",
		"passed":     true,
		"created_at": todayTS,
	})

	srv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir, RepoRoot: tmp}))
	defer srv.Close()
	client := srv.Client()

	resp, err := client.Get(srv.URL + "/api/v1/budget")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("budget unpriced failed: %v %v", resp, err)
	}
	var bud BudgetSnapshot
	_ = json.NewDecoder(resp.Body).Decode(&bud)
	resp.Body.Close()
	if bud.Status != "pending" || bud.SettledUSD != nil || bud.PendingRuns != 1 || bud.RunsTotal != 1 || bud.RunsToday != 1 || bud.DeliveredRuns != 1 || bud.CostPerSuccessUSD != nil {
		t.Fatalf("expected honest pending budget with null settled_usd, got: %+v", bud)
	}

	// Add pricing catalog, harness daily cap, and priced runs triggering warn -> tripped
	if err := os.MkdirAll(filepath.Join(tmp, "config"), 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(tmp, "config", "pricing-catalog.json"), map[string]any{
		"models": map[string]any{
			"gpt-5-codex": map[string]any{
				"input_per_1m_usd":        2.0,
				"cached_input_per_1m_usd": 0.5,
				"output_per_1m_usd":       8.0,
			},
		},
	})
	writeJSONFile(t, filepath.Join(tmp, "project-harness.json"), map[string]any{
		"daily_cap_usd": 10.0,
		"max_run_usd":   3.0,
	})

	// Update run-unpriced to include usage tokens so pricing catalog computes cost
	writeJSONFile(t, filepath.Join(unpricedDir, "proof_bundle.json"), map[string]any{
		"run_id":     "run-unpriced",
		"passed":     true,
		"created_at": todayTS,
		"usage": map[string]any{
			"model":         "gpt-5-codex",
			"input_tokens":  1000000,
			"cached_tokens": 500000,
			"output_tokens": 500000,
		},
	})
	// Cost = (0.5M * 2.0) + (0.5M * 0.5) + (0.5M * 8.0) = 1.0 + 0.25 + 4.0 = 5.25
	// Cache saved = 0.5M * (2.0 - 0.5) = 0.75

	// Second run in evolution.jsonl with explicit cost_usd = 3.25 -> total 8.50 (>= 80% of 10.0 -> warn)
	if err := os.WriteFile(filepath.Join(runsDir, "evolution.jsonl"), []byte(
		`{"run_id":"run-priced-2","status":"delivered","cost_usd":3.25,"reserved_usd":0.25,"recorded_at":"`+todayTS+`"}`+"\n",
	), 0o644); err != nil {
		t.Fatal(err)
	}

	resp, err = client.Get(srv.URL + "/api/v1/budget")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("budget warn failed: %v %v", resp, err)
	}
	bud = BudgetSnapshot{}
	_ = json.NewDecoder(resp.Body).Decode(&bud)
	resp.Body.Close()
	if bud.Status != "warn" || !bud.PricingCatalogLoaded || bud.DailyCapUSD != 10.0 || bud.PendingRuns != 0 || bud.RunsTotal != 2 || bud.DeliveredRuns != 2 {
		t.Fatalf("unexpected warn budget: %+v", bud)
	}
	if bud.SettledUSD == nil || *bud.SettledUSD != 8.5 || bud.ReservedUSD != 0.25 || bud.CacheSavedUSD != 0.75 {
		t.Fatalf("unexpected cost math: settled=%v reserved=%v cache_saved=%v", bud.SettledUSD, bud.ReservedUSD, bud.CacheSavedUSD)
	}
	if bud.CostPerSuccessUSD == nil || *bud.CostPerSuccessUSD != 4.25 {
		t.Fatalf("expected cost_per_success_usd=4.25, got %v", bud.CostPerSuccessUSD)
	}

	// Add third run pushing total >= 10.0 -> tripped
	f, err := os.OpenFile(filepath.Join(runsDir, "evolution.jsonl"), os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = f.WriteString(`{"run_id":"run-priced-3","status":"tripped","cost_usd":2.0,"recorded_at":"` + todayTS + `"}` + "\n")
	f.Close()

	resp, err = client.Get(srv.URL + "/api/v1/budget")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("budget tripped failed: %v %v", resp, err)
	}
	bud = BudgetSnapshot{}
	_ = json.NewDecoder(resp.Body).Decode(&bud)
	resp.Body.Close()
	if bud.Status != "tripped" || bud.SettledUSD == nil || *bud.SettledUSD != 10.5 {
		t.Fatalf("expected tripped budget at 10.5, got %+v", bud)
	}

	// Populate assets/catalog.json and notify/latest.json
	if err := os.MkdirAll(filepath.Join(tmp, "assets"), 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(tmp, "assets", "catalog.json"), map[string]any{
		"ui_presets":       []map[string]any{{"id": "01-botanical", "title": "Botanical Mist"}},
		"business_modules": []map[string]any{{"id": "01-iam-workspace", "owned_tables": []string{"users", "workspaces"}}},
		"enforcers":        []map[string]any{{"rule_id": "enforcer-no-transition-all-css"}},
		"vault_summary":    map[string]any{"total_cards": 47, "lint_errors": 0, "drift_warnings": 1},
	})
	resp, err = client.Get(srv.URL + "/api/v1/assets")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/assets populated failed: %v %v", resp, err)
	}
	var assetsPop map[string]any
	_ = json.NewDecoder(resp.Body).Decode(&assetsPop)
	resp.Body.Close()
	if assetsPop["ready"] != true {
		t.Fatalf("expected ready=true, got %+v", assetsPop)
	}

	if err := os.MkdirAll(filepath.Join(tmp, "notify"), 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(tmp, "notify", "latest.json"), map[string]any{
		"title":   "Nightly SWE Dispatch Digest",
		"summary": "2 delivered, 0 regressions",
	})
	resp, err = client.Get(srv.URL + "/api/v1/notify")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/notify populated failed: %v %v", resp, err)
	}
	var notifyPop struct {
		HasReport bool           `json:"has_report"`
		Latest    map[string]any `json:"latest"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&notifyPop)
	resp.Body.Close()
	if !notifyPop.HasReport || notifyPop.Latest["title"] != "Nightly SWE Dispatch Digest" {
		t.Fatalf("unexpected notify response: %+v", notifyPop)
	}
}

func TestAPIDecisionIdempotencyConflictTelemetryAndRace(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	srv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir}))
	defer srv.Close()
	client := srv.Client()

	// Validation errors
	for _, tc := range []struct {
		url  string
		body string
	}{
		{srv.URL + "/api/v1/runs/..%5Cbad/decision", `{"request_id":"r1","decision":"approve"}`},
		{srv.URL + "/api/v1/runs/run-01/decision", `{"decision":"approve"}`},
		{srv.URL + "/api/v1/runs/run-01/decision", `{"request_id":"r1","decision":"invalid"}`},
	} {
		resp, err := client.Post(tc.url, "application/json", strings.NewReader(tc.body))
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusBadRequest {
			t.Fatalf("expected 400 for %s %s, got %d", tc.url, tc.body, resp.StatusCode)
		}
	}

	// First approve request
	reqBody := `{"request_id":"req-approve-1","decision":"approve","notes":"looks solid"}`
	resp, err := client.Post(srv.URL+"/api/v1/runs/swe-01/decision", "application/json", strings.NewReader(reqBody))
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("first decision failed: resp=%v err=%v", resp, err)
	}
	var firstRes struct {
		OK               bool           `json:"ok"`
		IdempotentReplay bool           `json:"idempotent_replay"`
		Record           DecisionRecord `json:"record"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&firstRes)
	resp.Body.Close()
	if !firstRes.OK || firstRes.IdempotentReplay || firstRes.Record.Reviewer != "human" || firstRes.Record.RunID != "swe-01" {
		t.Fatalf("unexpected first decision result: %+v", firstRes)
	}

	// Idempotent replay with same request_id + run_id + decision
	resp, err = client.Post(srv.URL+"/api/v1/runs/swe-01/decision", "application/json", strings.NewReader(reqBody))
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("idempotent replay failed: resp=%v err=%v", resp, err)
	}
	var replayRes struct {
		OK               bool           `json:"ok"`
		IdempotentReplay bool           `json:"idempotent_replay"`
		Record           DecisionRecord `json:"record"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&replayRes)
	resp.Body.Close()
	if !replayRes.OK || !replayRes.IdempotentReplay || replayRes.Record.RecordedAt != firstRes.Record.RecordedAt {
		t.Fatalf("expected idempotent replay with original record, got: %+v", replayRes)
	}

	// Conflict with same request_id but different decision
	resp, err = client.Post(srv.URL+"/api/v1/runs/swe-01/decision", "application/json", strings.NewReader(`{"request_id":"req-approve-1","decision":"reject"}`))
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusConflict {
		t.Fatalf("expected 409 Conflict on mismatched decision, got %d", resp.StatusCode)
	}

	// Conflict with same request_id on different run_id
	resp, err = client.Post(srv.URL+"/api/v1/runs/swe-02/decision", "application/json", strings.NewReader(`{"request_id":"req-approve-1","decision":"approve"}`))
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusConflict {
		t.Fatalf("expected 409 Conflict on mismatched run_id, got %d", resp.StatusCode)
	}

	// Reject with blamed_asset_ids + concurrent race check
	var wg sync.WaitGroup
	errs := make(chan error, 8)
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			payload := `{"request_id":"req-reject-concurrent","decision":"reject","reviewer":"feng","blamed_asset_ids":["ui-01","backend-03"],"notes":"stale card"}`
			r, err := client.Post(srv.URL+"/api/v1/runs/swe-02/decision", "application/json", strings.NewReader(payload))
			if err != nil {
				errs <- err
				return
			}
			r.Body.Close()
			if r.StatusCode != http.StatusOK {
				errs <- os.ErrInvalid
			}
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Fatalf("concurrent decision error: %v", err)
	}

	// Verify GET /api/v1/decisions has exactly 2 deduplicated records
	resp, err = client.Get(srv.URL + "/api/v1/decisions")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/decisions failed: %v %v", resp, err)
	}
	var listRes struct {
		Total     int              `json:"total"`
		Decisions []DecisionRecord `json:"decisions"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&listRes)
	resp.Body.Close()
	if listRes.Total != 2 || len(listRes.Decisions) != 2 {
		t.Fatalf("expected exactly 2 decisions after replays, got: %+v", listRes)
	}

	// Verify asset-telemetry.jsonl recorded both approve and reject with blamed_asset_ids
	teleRaw, err := os.ReadFile(filepath.Join(runsDir, "asset-telemetry.jsonl"))
	if err != nil {
		t.Fatalf("expected asset-telemetry.jsonl to exist: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(string(teleRaw)), "\n")
	if len(lines) != 2 || !strings.Contains(string(teleRaw), `"ui-01"`) || !strings.Contains(string(teleRaw), `"human_decision"`) {
		t.Fatalf("unexpected asset-telemetry.jsonl contents: %s", string(teleRaw))
	}
}

func TestAPIDispatchArtifactsAllowlistAndSecurity(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	dispatchDir := filepath.Join(runsDir, "dispatch", "swe-art-01")
	if err := os.MkdirAll(dispatchDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dispatchDir, "changes.patch"), []byte("diff --git a/a.go b/a.go\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	// Minimal 1x1 PNG header bytes for visual_proof.png
	pngBytes := []byte{0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'}
	if err := os.WriteFile(filepath.Join(dispatchDir, "visual_proof.png"), pngBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(dispatchDir, "plan.json"), map[string]any{"run_id": "swe-art-01", "title": "Art test", "updated_at": "2026-12-14T00:00:00Z"})
	if err := os.WriteFile(filepath.Join(dispatchDir, "secret.env"), []byte("TOP_SECRET=1\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	srv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir}))
	defer srv.Close()
	client := srv.Client()

	// Allowed patch artifact
	resp, err := client.Get(srv.URL + "/api/v1/dispatch/swe-art-01/artifact/changes.patch")
	if err != nil || resp.StatusCode != http.StatusOK || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/plain") {
		t.Fatalf("changes.patch failed: resp=%v err=%v", resp, err)
	}
	resp.Body.Close()

	// Allowed PNG artifact
	resp, err = client.Get(srv.URL + "/api/v1/dispatch/swe-art-01/artifact/visual_proof.png")
	if err != nil || resp.StatusCode != http.StatusOK || resp.Header.Get("Content-Type") != "image/png" {
		t.Fatalf("visual_proof.png failed: resp=%v err=%v", resp, err)
	}
	resp.Body.Close()

	// Allowed JSON artifact
	resp, err = client.Get(srv.URL + "/api/v1/dispatch/swe-art-01/artifact/plan.json")
	if err != nil || resp.StatusCode != http.StatusOK || resp.Header.Get("Content-Type") != "application/json" {
		t.Fatalf("plan.json failed: resp=%v err=%v", resp, err)
	}
	resp.Body.Close()

	// Missing allowlisted artifact -> 404
	resp, err = client.Get(srv.URL + "/api/v1/dispatch/swe-art-01/artifact/checkpoint.json")
	if err != nil || resp.StatusCode != http.StatusNotFound {
		t.Fatalf("expected 404 for missing checkpoint.json, got %v err=%v", resp, err)
	}
	resp.Body.Close()

	// Non-allowlisted artifact -> 403
	resp, err = client.Get(srv.URL + "/api/v1/dispatch/swe-art-01/artifact/secret.env")
	if err != nil || (resp.StatusCode != http.StatusForbidden && resp.StatusCode != http.StatusBadRequest) {
		t.Fatalf("expected 403/400 for non-allowlisted file, got %v err=%v", resp, err)
	}
	resp.Body.Close()

	// Path traversal attempts -> 400 or 403
	for _, badURL := range []string{
		srv.URL + "/api/v1/dispatch/..%5Csecret/artifact/plan.json",
		srv.URL + "/api/v1/dispatch/swe-art-01/artifact/..%2f..%2fetc%2fpasswd",
		srv.URL + "/api/v1/dispatch/swe-art-01/artifact/plan.json/extra",
	} {
		resp, err := client.Get(badURL)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusBadRequest && resp.StatusCode != http.StatusForbidden {
			t.Fatalf("expected 400/403 for %s, got %d", badURL, resp.StatusCode)
		}
	}

	// Verify /api/v1/dispatch surfaces available_artifacts
	resp, err = client.Get(srv.URL + "/api/v1/dispatch")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET /api/v1/dispatch failed: %v %v", resp, err)
	}
	var dispList struct {
		Dispatches []struct {
			AvailableArtifacts []string `json:"available_artifacts"`
		} `json:"dispatches"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&dispList)
	resp.Body.Close()
	if len(dispList.Dispatches) != 1 || len(dispList.Dispatches[0].AvailableArtifacts) != 3 {
		t.Fatalf("expected 3 available artifacts (changes.patch, visual_proof.png, plan.json), got %+v", dispList)
	}
}

func TestAPIProbesAndDocAllowlist(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")
	modDir := filepath.Join(tmp, "assets", "business-modules", "auth-rbac")
	patchDir := filepath.Join(runsDir, "dispatch", "swe-real-patch-01")
	if err := os.MkdirAll(kbDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(modDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(patchDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(modDir, "schema.sql"), []byte("CREATE TABLE users (id TEXT PRIMARY KEY);\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(patchDir, "changes.patch"), []byte("diff --git a/x.go b/x.go\n+ok\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmp, ".env.local"), []byte("SECRET_TOKEN=nope\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	outsideFile := filepath.Join(t.TempDir(), "escape.md")
	if err := os.WriteFile(outsideFile, []byte("secret"), 0o644); err != nil {
		t.Fatal(err)
	}
	_ = os.Symlink(outsideFile, filepath.Join(tmp, "assets", "escape.md"))

	h := NewHandler(Config{RunsDir: runsDir, KBDir: kbDir, RepoRoot: tmp})

	// 1. Probes endpoint returns 200 with go/python3/git/codex/claude/gemini probes.
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/probes", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /api/v1/probes expected 200, got %d: %s", rec.Code, rec.Body.String())
	}
	var probesPayload struct {
		TotalCount int `json:"total_count"`
		ReadyCount int `json:"ready_count"`
		Probes     []struct {
			ID        string `json:"id"`
			Status    string `json:"status"`
			Available bool   `json:"available"`
		} `json:"probes"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &probesPayload); err != nil {
		t.Fatalf("decode /api/v1/probes failed: %v", err)
	}
	if probesPayload.TotalCount < 6 || len(probesPayload.Probes) != probesPayload.TotalCount {
		t.Fatalf("unexpected probes payload: %+v", probesPayload)
	}
	hasAgy := false
	for _, p := range probesPayload.Probes {
		if p.ID == "agy" {
			hasAgy = true
		}
	}
	if !hasAgy {
		t.Fatalf("expected agy probe in /api/v1/probes: %+v", probesPayload.Probes)
	}

	// 2. Doc reader loads allowlisted assets SQL and runs patch.
	if err := os.MkdirAll(filepath.Join(tmp, "vault", "ui-craft"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmp, "vault", "ui-craft", "12-outcome.md"), []byte("# Outcome First\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, wantPath := range []string{
		"assets/business-modules/auth-rbac/schema.sql",
		"vault/ui-craft/12-outcome.md",
		"runs/dispatch/swe-real-patch-01/changes.patch",
	} {
		dRec := httptest.NewRecorder()
		h.ServeHTTP(dRec, httptest.NewRequest(http.MethodGet, "/api/v1/doc?path="+wantPath, nil))
		if dRec.Code != http.StatusOK {
			t.Fatalf("GET /api/v1/doc?path=%s expected 200, got %d: %s", wantPath, dRec.Code, dRec.Body.String())
		}
		if !strings.Contains(dRec.Body.String(), `"content":`) {
			t.Fatalf("missing content in response for %s", wantPath)
		}
	}

	// 3. Path traversal, .env.local, and symlink escape must all be blocked (403).
	for _, badPath := range []string{
		"../.env.local",
		".env.local",
		"assets/../../.env.local",
		"assets/escape.md",
		"internal/store/sqlite.go",
	} {
		bRec := httptest.NewRecorder()
		h.ServeHTTP(bRec, httptest.NewRequest(http.MethodGet, "/api/v1/doc?path="+badPath, nil))
		if bRec.Code != http.StatusForbidden {
			t.Fatalf("GET /api/v1/doc?path=%s expected 403 Forbidden, got %d: %s", badPath, bRec.Code, bRec.Body.String())
		}
	}

	// 4. Evolution cycles and global search endpoints work safely.
	cRec := httptest.NewRecorder()
	h.ServeHTTP(cRec, httptest.NewRequest(http.MethodGet, "/api/v1/evolution/cycles", nil))
	if cRec.Code != http.StatusOK || !strings.Contains(cRec.Body.String(), `"cycles":`) {
		t.Fatalf("GET /api/v1/evolution/cycles unexpected response %d: %s", cRec.Code, cRec.Body.String())
	}

	if err := os.WriteFile(filepath.Join(patchDir, "plan.json"), []byte(`{"run_id":"swe-real-patch-01","task_id":"T1","title":"Fix sqlite WAL ordering","tier":"L2","current_stage":"DELIVERED","owned_paths":["internal/store/sqlite.go"]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	sRec := httptest.NewRecorder()
	h.ServeHTTP(sRec, httptest.NewRequest(http.MethodGet, "/api/v1/search?q=sqlite", nil))
	if sRec.Code != http.StatusOK || !strings.Contains(sRec.Body.String(), `"swe-real-patch-01"`) {
		t.Fatalf("GET /api/v1/search?q=sqlite unexpected response %d: %s", sRec.Code, sRec.Body.String())
	}

	// 5. Before/After PNG artifacts serve cleanly when present.
	if err := os.WriteFile(filepath.Join(patchDir, "before_proof.png"), []byte("\x89PNG\r\n\x1a\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(patchDir, "after_proof.png"), []byte("\x89PNG\r\n\x1a\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, art := range []string{"before_proof.png", "after_proof.png"} {
		aRec := httptest.NewRecorder()
		h.ServeHTTP(aRec, httptest.NewRequest(http.MethodGet, "/api/v1/dispatch/swe-real-patch-01/artifact/"+art, nil))
		if aRec.Code != http.StatusOK || aRec.Header().Get("Content-Type") != "image/png" {
			t.Fatalf("expected 200 image/png for %s, got %d (%s)", art, aRec.Code, aRec.Header().Get("Content-Type"))
		}
	}
}

func TestDispatchPostOptInIdempotencyValidationAndAGUIEvents(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb")

	// 1. Safe default: AllowDispatch=false returns 403 Forbidden.
	readOnlySrv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir, RepoRoot: tmp}))
	defer readOnlySrv.Close()
	client := readOnlySrv.Client()
	resp, err := client.Post(readOnlySrv.URL+"/api/v1/dispatch", "application/json", strings.NewReader(`{"request_id":"q-1","title":"Add auth test"}`))
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("expected 403 when AllowDispatch=false, got %d", resp.StatusCode)
	}

	// 2. Opt-in enabled: POST /api/v1/dispatch queues work item, supports idempotent replay, rejects conflicts & path traversal.
	srv := httptest.NewServer(NewHandler(Config{RunsDir: runsDir, KBDir: kbDir, RepoRoot: tmp, AllowDispatch: true}))
	defer srv.Close()
	client = srv.Client()

	badResp, err := client.Post(srv.URL+"/api/v1/dispatch", "application/json", strings.NewReader(`{"request_id":"q-bad","title":"Bad path","target_paths":["../etc/passwd"]}`))
	if err != nil {
		t.Fatal(err)
	}
	badResp.Body.Close()
	if badResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for unsafe target_path, got %d", badResp.StatusCode)
	}

	reqBody := `{"request_id":"q-100","task_id":"SWE-42","title":"Harden store PRAGMAs","stack":"go","target_paths":["internal/store/sqlite.go"]}`
	resp, err = client.Post(srv.URL+"/api/v1/dispatch", "application/json", strings.NewReader(reqBody))
	if err != nil {
		t.Fatal(err)
	}
	var created struct {
		OK               bool                `json:"ok"`
		IdempotentReplay bool                `json:"idempotent_replay"`
		Record           DispatchQueueRecord `json:"record"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&created); err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusAccepted || !created.OK || created.IdempotentReplay || created.Record.AGUIType != "RUN_STARTED" {
		t.Fatalf("unexpected 202 dispatch response (%d): %+v", resp.StatusCode, created)
	}

	// Identical replay -> 200 idempotent_replay=true.
	repResp, err := client.Post(srv.URL+"/api/v1/dispatch", "application/json", strings.NewReader(reqBody))
	if err != nil {
		t.Fatal(err)
	}
	var replayed struct {
		OK               bool                `json:"ok"`
		IdempotentReplay bool                `json:"idempotent_replay"`
		Record           DispatchQueueRecord `json:"record"`
	}
	_ = json.NewDecoder(repResp.Body).Decode(&replayed)
	repResp.Body.Close()
	if repResp.StatusCode != http.StatusOK || !replayed.IdempotentReplay || replayed.Record.RunID != created.Record.RunID {
		t.Fatalf("expected idempotent 200 replay, got %d %+v", repResp.StatusCode, replayed)
	}

	// Conflicting title with same request_id -> 409.
	confResp, err := client.Post(srv.URL+"/api/v1/dispatch", "application/json", strings.NewReader(`{"request_id":"q-100","task_id":"SWE-42","title":"Different task","stack":"go"}`))
	if err != nil {
		t.Fatal(err)
	}
	confResp.Body.Close()
	if confResp.StatusCode != http.StatusConflict {
		t.Fatalf("expected 409 Conflict on mismatched replay, got %d", confResp.StatusCode)
	}

	// Verify AG-UI event mapping & SSE enrichment.
	if got := MapAGUIEventType(json.RawMessage(`{"stage":"EXECUTING"}`)); got != "STEP_STARTED" {
		t.Fatalf("expected STEP_STARTED, got %s", got)
	}
	if got := MapAGUIEventType(json.RawMessage(`{"type":"tool_call"}`)); got != "TOOL_CALL_START" {
		t.Fatalf("expected TOOL_CALL_START, got %s", got)
	}
	if got := MapAGUIEventType(json.RawMessage(`{"stage":"TRIPPED"}`)); got != "RUN_ERROR" {
		t.Fatalf("expected RUN_ERROR, got %s", got)
	}

	runDir := filepath.Join(runsDir, "run-sse-agui")
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(runDir, "task_input.json"), []byte(`{"run_id":"run-sse-agui","task_id":"T1"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte("{\"stage\":\"INTAKE\"}\n{\"stage\":\"EXECUTING\"}\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	sseResp, err := client.Get(srv.URL + "/api/v1/runs/run-sse-agui/events?stream=1")
	if err != nil {
		t.Fatal(err)
	}
	rawSSE, _ := io.ReadAll(sseResp.Body)
	sseResp.Body.Close()
	sseText := string(rawSSE)
	if !strings.Contains(sseText, `"ag_ui_type":"RUN_STARTED"`) || !strings.Contains(sseText, `"ag_ui_type":"STEP_STARTED"`) || !strings.Contains(sseText, `"ag_ui_type":"RUN_FINISHED"`) {
		t.Fatalf("expected enriched ag_ui_type events in SSE output, got:\n%s", sseText)
	}

	// Verify newly queued dispatch run also streams initial AG-UI event cleanly.
	qSSE, err := client.Get(srv.URL + "/api/v1/runs/" + created.Record.RunID + "/events?stream=1")
	if err != nil {
		t.Fatal(err)
	}
	rawQSSE, _ := io.ReadAll(qSSE.Body)
	qSSE.Body.Close()
	if qSSE.StatusCode != http.StatusOK || !strings.Contains(string(rawQSSE), `"ag_ui_type":"RUN_STARTED"`) {
		t.Fatalf("expected queued dispatch SSE to emit RUN_STARTED, status=%d body=\n%s", qSSE.StatusCode, string(rawQSSE))
	}
}

func TestAPIBenchmarksLatestVisualHealthAndPostDecisions(t *testing.T) {
	repoRoot, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb", "oks")

	srv := httptest.NewServer(NewHandler(Config{
		RepoRoot:      repoRoot,
		RunsDir:       runsDir,
		KBDir:         kbDir,
		AllowDispatch: true,
	}))
	defer srv.Close()
	client := srv.Client()

	// 1. GET /api/v1/benchmarks/latest gracefully returns ready=false when missing (no 500).
	bResp, err := client.Get(srv.URL + "/api/v1/benchmarks/latest")
	if err != nil {
		t.Fatal(err)
	}
	var emptyBench struct {
		Ready  bool   `json:"ready"`
		Status string `json:"status"`
	}
	_ = json.NewDecoder(bResp.Body).Decode(&emptyBench)
	bResp.Body.Close()
	if bResp.StatusCode != http.StatusOK || emptyBench.Ready || emptyBench.Status != "empty" {
		t.Fatalf("expected 200 ready=false empty state, got %d %+v", bResp.StatusCode, emptyBench)
	}

	// 2. When runs/benchmarks/latest.json exists, GET /api/v1/benchmarks/latest returns it with ready=true.
	benchDir := filepath.Join(runsDir, "benchmarks")
	if err := os.MkdirAll(benchDir, 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(benchDir, "latest.json"), map[string]any{
		"schema_version": "auto-research.swe-benchmark/v0.1",
		"paid_api_calls": 0,
		"summary":        map[string]any{"all_passed": true},
	})
	bResp2, err := client.Get(srv.URL + "/api/v1/benchmarks/latest")
	if err != nil {
		t.Fatal(err)
	}
	var readyBench struct {
		Ready        bool `json:"ready"`
		PaidAPICalls int  `json:"paid_api_calls"`
	}
	_ = json.NewDecoder(bResp2.Body).Decode(&readyBench)
	bResp2.Body.Close()
	if bResp2.StatusCode != http.StatusOK || !readyBench.Ready || readyBench.PaidAPICalls != 0 {
		t.Fatalf("expected 200 ready=true benchmark payload, got %d %+v", bResp2.StatusCode, readyBench)
	}

	// 3. GET /api/v1/dispatch exposes visual_health.json and artifact route serves it.
	dispatchDir := filepath.Join(runsDir, "dispatch", "swe-vis-01")
	if err := os.MkdirAll(dispatchDir, 0o755); err != nil {
		t.Fatal(err)
	}
	writeJSONFile(t, filepath.Join(dispatchDir, "plan.json"), sweflow.DispatchPlan{
		RunID:              "swe-vis-01",
		TaskID:             "UI-VIS",
		Title:              "Visual gate check",
		CurrentStage:       sweflow.StateDelivered,
		InjectedAssetIDs:   []string{"ui-01-visual-hierarchy-and-anti-slop"},
		UpdatedAt:          "2026-12-14T12:00:00Z",
	})
	writeJSONFile(t, filepath.Join(dispatchDir, "visual_health.json"), sweflow.VisualHealthReport{
		SchemaVersion: sweflow.VisualHealthSchemaVersion,
		RunID:         "swe-vis-01",
		Triggered:     true,
		Status:        sweflow.VisualStatusDegradedStatic,
		CaptureMode:   sweflow.VisualCaptureModeStaticAudit,
		Passed:        true,
	})
	dResp, err := client.Get(srv.URL + "/api/v1/dispatch")
	if err != nil {
		t.Fatal(err)
	}
	var dList struct {
		Dispatches []dispatchRecord `json:"dispatches"`
	}
	_ = json.NewDecoder(dResp.Body).Decode(&dList)
	dResp.Body.Close()
	if len(dList.Dispatches) != 1 || dList.Dispatches[0].VisualHealth == nil || dList.Dispatches[0].VisualHealth.Status != sweflow.VisualStatusDegradedStatic {
		t.Fatalf("expected visual_health in GET /api/v1/dispatch, got %+v", dList.Dispatches)
	}
	vhArt, err := client.Get(srv.URL + "/api/v1/dispatch/swe-vis-01/artifact/visual_health.json")
	if err != nil || vhArt.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for visual_health.json artifact, got %v err=%v", vhArt, err)
	}
	vhArt.Body.Close()

	// 4. POST /api/v1/decisions (reject with notes + blame) triggers FastLoopRefresh + Mode-B draft, and approve records positive utility weight.
	rejResp, err := client.Post(srv.URL+"/api/v1/decisions", "application/json", strings.NewReader(`{
		"request_id": "dec-post-rej-1",
		"run_id": "swe-vis-01",
		"decision": "reject",
		"reviewer": "feng",
		"blamed_asset_ids": ["ui-10-motion-discipline-and-micro-interactions"],
		"notes": "Layout spacing felt cramped on mobile"
	}`))
	if err != nil {
		t.Fatal(err)
	}
	var rejOut struct {
		OK                bool                    `json:"ok"`
		FastLoop          *sweflow.FastLoopResult `json:"fast_loop"`
		FixupDraftRelPath string                  `json:"fixup_draft_rel_path"`
	}
	_ = json.NewDecoder(rejResp.Body).Decode(&rejOut)
	rejResp.Body.Close()
	if rejResp.StatusCode != http.StatusOK || !rejOut.OK || rejOut.FastLoop == nil || rejOut.FastLoop.TotalCards == 0 {
		t.Fatalf("expected POST /api/v1/decisions reject to return fast_loop, got %d %+v", rejResp.StatusCode, rejOut)
	}
	if _, statErr := os.Stat(filepath.Join(kbDir, "drafts", "fixup-swe-vis-01.json")); statErr != nil {
		t.Fatalf("expected fixup Mode-B draft created on reject with notes: %v", statErr)
	}

	appResp, err := client.Post(srv.URL+"/api/v1/decisions", "application/json", strings.NewReader(`{
		"request_id": "dec-post-app-1",
		"run_id": "swe-vis-01",
		"decision": "approve",
		"reviewer": "feng"
	}`))
	if err != nil {
		t.Fatal(err)
	}
	var appOut struct {
		OK       bool                    `json:"ok"`
		FastLoop *sweflow.FastLoopResult `json:"fast_loop"`
	}
	_ = json.NewDecoder(appResp.Body).Decode(&appOut)
	appResp.Body.Close()
	if appResp.StatusCode != http.StatusOK || !appOut.OK || appOut.FastLoop == nil {
		t.Fatalf("expected POST /api/v1/decisions approve to return fast_loop, got %d %+v", appResp.StatusCode, appOut)
	}
	teleRaw, err := os.ReadFile(filepath.Join(runsDir, "asset-telemetry.jsonl"))
	if err != nil || !strings.Contains(string(teleRaw), `"utility_weight_delta":0.15`) || !strings.Contains(string(teleRaw), `"ui-01-visual-hierarchy-and-anti-slop"`) {
		t.Fatalf("expected positive utility_weight_delta and approved_asset_ids in telemetry, err=%v raw=%s", err, string(teleRaw))
	}
}

func TestNoStoreCacheHeadersOnStaticAndAPI(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb", "oks")
	webDir := filepath.Join(tmp, "web")
	if err := os.MkdirAll(filepath.Join(kbDir, "wiki"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(runsDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(webDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "index.html"), []byte("<!doctype html><html><body><div>ok</div></body></html>"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.js"), []byte("console.log('ok');"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.css"), []byte("body{margin:0}"), 0o644); err != nil {
		t.Fatal(err)
	}

	srv := httptest.NewServer(NewHandler(Config{
		RepoRoot: tmp,
		RunsDir:  runsDir,
		KBDir:    kbDir,
		WebDir:   webDir,
	}))
	defer srv.Close()

	client := &http.Client{Timeout: 5 * time.Second}
	for _, path := range []string{"/", "/index.html", "/app.js", "/app.css", "/api/v1/health", "/api/v1/benchmarks/latest", "/api/v1/dispatch"} {
		resp, err := client.Get(srv.URL + path)
		if err != nil {
			t.Fatalf("GET %s: %v", path, err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			t.Fatalf("GET %s expected 200, got %d", path, resp.StatusCode)
		}
		if got := resp.Header.Get("Cache-Control"); got != "no-store" {
			t.Fatalf("GET %s expected Cache-Control=no-store, got %q", path, got)
		}
	}
}
