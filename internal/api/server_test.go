package api

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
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
