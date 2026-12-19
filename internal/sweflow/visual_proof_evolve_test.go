package sweflow

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

type stubVisualCapturer struct {
	called bool
	report VisualHealthReport
}

func (s *stubVisualCapturer) Capture(_ context.Context, req VisualProofRequest) (VisualHealthReport, error) {
	s.called = true
	if err := os.WriteFile(filepath.Join(req.DispatchDir, "before_proof.png"), []byte("\x89PNG\r\n\x1a\n"), 0o644); err != nil {
		return VisualHealthReport{}, err
	}
	if err := os.WriteFile(filepath.Join(req.DispatchDir, "after_proof.png"), []byte("\x89PNG\r\n\x1a\n"), 0o644); err != nil {
		return VisualHealthReport{}, err
	}
	out := s.report
	out.RunID = req.RunID
	out.ModifiedFiles = req.ModifiedFiles
	return out, nil
}

func TestEngineSkipsVisualProofOnBackendOnlyChanges(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	stub := &stubVisualCapturer{
		report: VisualHealthReport{SchemaVersion: VisualHealthSchemaVersion, Triggered: true, Status: VisualStatusPassed, Passed: true},
	}

	eng, err := NewEngine(EngineConfig{
		RepoRoot:    tmp,
		RunsDir:     runsDir,
		VisualProof: stub,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			return WorkerResult{ModifiedFiles: []string{"internal/sweflow/engine.go", "internal/api/server.go"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "go-test", Passed: true, Summary: "ok"}}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-backend-only", WorkItem{
		ID:            "BE-1",
		Title:         "Backend refactor",
		Source:        "human",
		TrustedAuthor: true,
		Stack:         "go",
		OwnedPaths:    []string{"internal/sweflow", "internal/api"},
	})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if stub.called {
		t.Fatal("VisualProofCapturer must NOT be invoked for pure backend changes")
	}
	if out.VisualHealth != nil {
		t.Fatalf("expected nil VisualHealth on pure backend run, got %+v", out.VisualHealth)
	}
	if _, statErr := os.Stat(filepath.Join(out.DispatchDir, "visual_health.json")); !os.IsNotExist(statErr) {
		t.Fatalf("expected no visual_health.json on pure backend run, statErr=%v", statErr)
	}
}

func TestEngineVisualProofDegradedStaticAuditOnFrontendChanges(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	webDir := filepath.Join(tmp, "src", "autoresearch", "web")
	if err := os.MkdirAll(webDir, 0o755); err != nil {
		t.Fatal(err)
	}
	html := `<!doctype html><html><head><title>Studio</title><link rel="stylesheet" href="/app.css"/><script src="/app.js" defer></script></head><body><div id="ar-shell">Hello Studio</div></body></html>`
	if err := os.WriteFile(filepath.Join(webDir, "index.html"), []byte(html), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.css"), []byte("body { background: #F8F7F4; transition: opacity .15s ease; }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(webDir, "app.js"), []byte("console.log('studio ready');\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	eng, err := NewEngine(EngineConfig{
		RepoRoot: tmp,
		RunsDir:  runsDir,
		VisualProof: &DefaultVisualProofCapturer{
			BrowserProbe: func() (string, string) { return "", "" },
		},
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			return WorkerResult{ModifiedFiles: []string{"frontend/src/workbench.ts", "frontend/src/styles.css"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "npm-build", Passed: true, Summary: "built"}}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-ui-static", WorkItem{
		ID:            "UI-1",
		Title:         "Polish light studio tokens",
		Source:        "human",
		TrustedAuthor: true,
		Stack:         "typescript",
		OwnedPaths:    []string{"frontend"},
	})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if out.FinalStage != StateDelivered || !out.Proof.Passed {
		t.Fatalf("expected DELIVERED under clean static audit, got stage=%s passed=%v trip=%s", out.FinalStage, out.Proof.Passed, out.Proof.TripReason)
	}
	if out.VisualHealth == nil || out.VisualHealth.Status != VisualStatusDegradedStatic || out.VisualHealth.CaptureMode != VisualCaptureModeStaticAudit {
		t.Fatalf("expected degraded_static_audit visual health, got %+v", out.VisualHealth)
	}
	if out.VisualHealth.BeforeProofRel != "" || out.VisualHealth.AfterProofRel != "" {
		t.Fatalf("must never fabricate PNG screenshots when browser unavailable, got %+v", out.VisualHealth)
	}
	if !out.VisualHealth.DOMMetrics.AssetRefsValid || !out.VisualHealth.DOMMetrics.RootMountPresent {
		t.Fatalf("expected valid DOM static audit metrics, got %+v", out.VisualHealth.DOMMetrics)
	}
	if _, err := os.Stat(filepath.Join(out.DispatchDir, "visual_health.json")); err != nil {
		t.Fatalf("expected visual_health.json on disk: %v", err)
	}
}

func TestDefaultVisualProofCapturerDetectsBrokenBundleAndSlop(t *testing.T) {
	tmp := t.TempDir()
	webDir := filepath.Join(tmp, "src", "autoresearch", "web")
	if err := os.MkdirAll(webDir, 0o755); err != nil {
		t.Fatal(err)
	}
	// Missing app.js + missing root mount + forbidden CSS slop pattern.
	if err := os.WriteFile(filepath.Join(webDir, "index.html"), []byte(`<html><body><script src="/missing.js"></script></body></html>`), 0o644); err != nil {
		t.Fatal(err)
	}
	badHex := "#7C" + "3AED"
	if err := os.WriteFile(filepath.Join(webDir, "app.css"), []byte(".x { color: "+badHex+"; transition: all 0.2s; }\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	cap := &DefaultVisualProofCapturer{
		BrowserProbe: func() (string, string) { return "", "" },
	}
	rep, err := cap.Capture(context.Background(), VisualProofRequest{
		RepoRoot:      tmp,
		DispatchDir:   t.TempDir(),
		RunID:         "run-broken-ui",
		ModifiedFiles: []string{"frontend/src/styles.css"},
	})
	if err != nil {
		t.Fatalf("Capture: %v", err)
	}
	if rep.Passed || rep.Status != VisualStatusDegradedStatic {
		t.Fatalf("expected failed degraded_static_audit report, got %+v", rep)
	}
	if rep.DOMMetrics.AssetRefsValid || len(rep.DOMMetrics.MissingAssetRefs) == 0 {
		t.Fatalf("expected missing asset ref detection, got %+v", rep.DOMMetrics)
	}
	if len(rep.DOMMetrics.ForbiddenSlopMatches) < 2 {
		t.Fatalf("expected slop matches in CSS, got %+v", rep.DOMMetrics.ForbiddenSlopMatches)
	}
}

func TestEnginePluggableVisualProofCapturer(t *testing.T) {
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	stub := &stubVisualCapturer{
		report: VisualHealthReport{
			SchemaVersion:  VisualHealthSchemaVersion,
			Triggered:      true,
			Status:         VisualStatusPassed,
			CaptureMode:    VisualCaptureModePlaywright,
			BeforeProofRel: "before_proof.png",
			AfterProofRel:  "after_proof.png",
			DOMMetrics:     DOMHealthMetrics{HTMLExists: true, RootMountPresent: true, NonEmptyBody: true, AssetRefsValid: true, DOMTextLength: 420},
			Passed:         true,
		},
	}

	eng, err := NewEngine(EngineConfig{
		RepoRoot:    tmp,
		RunsDir:     runsDir,
		VisualProof: stub,
		Worker: scriptWorker{fn: func(_ WorkerRequest) (WorkerResult, error) {
			return WorkerResult{ModifiedFiles: []string{"src/autoresearch/web/app.js"}}, nil
		}},
		Verifier: scriptVerifier{fn: func(_ int, _ []string) ([]GateCheckResult, error) {
			return []GateCheckResult{{Level: "L1", Name: "lint", Passed: true, Summary: "ok"}}, nil
		}},
	})
	if err != nil {
		t.Fatalf("NewEngine: %v", err)
	}

	out, err := eng.Run(context.Background(), "run-pw-01", WorkItem{
		ID:            "UI-PW",
		Title:         "Update web studio",
		Source:        "human",
		TrustedAuthor: true,
		Stack:         "typescript",
		OwnedPaths:    []string{"src/autoresearch/web"},
	})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if !stub.called || out.VisualHealth == nil || out.VisualHealth.AfterProofRel != "after_proof.png" {
		t.Fatalf("expected pluggable capturer output in RunOutcome, got %+v", out.VisualHealth)
	}
}

func TestDefaultVisualProofCapturerExplicitBrowserAndExternalURL(t *testing.T) {
	tmp := t.TempDir()
	outDir := filepath.Join(tmp, "out")
	if err := os.MkdirAll(outDir, 0o755); err != nil {
		t.Fatal(err)
	}
	stubBin := filepath.Join(tmp, "fake-chromium")
	stubScript := `#!/usr/bin/env bash
set -eu
for arg in "$@"; do
  case "$arg" in
    --screenshot=*)
      out="${arg#--screenshot=}"
      printf 'PNGDATA123456' > "$out"
      exit 0
      ;;
    --dump-dom)
      printf '<!doctype html><html><head><title>Ext</title></head><body><div id="app">Rendered Studio Content</div></body></html>'
      exit 0
      ;;
  esac
done
exit 0
`
	if err := os.WriteFile(stubBin, []byte(stubScript), 0o755); err != nil {
		t.Fatal(err)
	}

	// RepoRoot intentionally has no local src/autoresearch/web; HealthURL is explicitly provided.
	cap := &DefaultVisualProofCapturer{}
	rep, err := cap.Capture(context.Background(), VisualProofRequest{
		RepoRoot:       tmp,
		DispatchDir:    outDir,
		RunID:          "run-before-ext",
		ModifiedFiles:  []string{"frontend/index.html"},
		HealthURL:      "http://127.0.0.1:8090/#/inbox",
		OutputFilename: "before_proof.png",
		BrowserBinary:  stubBin,
	})
	if err != nil {
		t.Fatalf("Capture: %v", err)
	}
	if !rep.Passed || rep.Status != VisualStatusPassed {
		t.Fatalf("expected passed visual report, got %+v", rep)
	}
	if rep.BeforeProofRel != "before_proof.png" || rep.AfterProofRel != "" {
		t.Fatalf("expected before_proof_rel=before_proof.png, got before=%q after=%q", rep.BeforeProofRel, rep.AfterProofRel)
	}
	if rep.DOMMetrics.DOMTextLength == 0 || !rep.DOMMetrics.NonEmptyBody || !rep.DOMMetrics.RootMountPresent {
		t.Fatalf("expected rendered DOM metrics from dump-dom, got %+v", rep.DOMMetrics)
	}
	if _, statErr := os.Stat(filepath.Join(outDir, "before_proof.png")); statErr != nil {
		t.Fatalf("expected before_proof.png on disk: %v", statErr)
	}
}

func TestCaptureFixupDiffGitAndFastLoop(t *testing.T) {
	repoRoot, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	tmp := t.TempDir()
	runGit := func(args ...string) string {
		t.Helper()
		cmd := exec.Command("git", args...)
		cmd.Dir = tmp
		out, gErr := cmd.CombinedOutput()
		if gErr != nil {
			t.Fatalf("git %v failed: %v\n%s", args, gErr, string(out))
		}
		return strings.TrimSpace(string(out))
	}
	runGit("init")
	runGit("config", "user.email", "test@example.com")
	runGit("config", "user.name", "Tester")

	if err := os.MkdirAll(filepath.Join(tmp, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmp, "pkg", "handler.go"), []byte("package pkg\nfunc Handle() int { return 1 }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", ".")
	runGit("commit", "-m", "agent delivery")
	baseSHA := runGit("rev-parse", "HEAD")

	if err := os.WriteFile(filepath.Join(tmp, "pkg", "handler.go"), []byte("package pkg\nfunc Handle() int { return 200 }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", ".")
	runGit("commit", "-m", "human fixup")
	headSHA := runGit("rev-parse", "HEAD")

	// Copy scripts/swe_vault.py and vault/ into temp git repo so FastLoopRefresh runs without symlink path resolution issues.
	if err := os.MkdirAll(filepath.Join(tmp, "scripts"), 0o755); err != nil {
		t.Fatal(err)
	}
	copyTestTree(t, filepath.Join(repoRoot, "scripts", "swe_vault.py"), filepath.Join(tmp, "scripts", "swe_vault.py"))
	copyTestTree(t, filepath.Join(repoRoot, "vault"), filepath.Join(tmp, "vault"))

	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb", "oks")
	res, err := CaptureFixupDiff(context.Background(), FixupDiffConfig{
		RepoRoot:       tmp,
		RunsDir:        runsDir,
		KBDir:          kbDir,
		RunID:          "run-fixup-01",
		BaseRef:        baseSHA,
		HeadRef:        headSHA,
		ReviewNotes:    "Agent returned status 1 instead of HTTP 200",
		BlamedAssetIDs: []string{"backend-03-explicit-error-bounds-timeouts-and-race-safety"},
	})
	if err != nil {
		t.Fatalf("CaptureFixupDiff: %v", err)
	}
	if !res.OK || res.ChangedLines == 0 || len(res.ModifiedFiles) != 1 || res.ModifiedFiles[0] != "pkg/handler.go" {
		t.Fatalf("unexpected fixup result: %+v", res)
	}
	if res.FastLoop == nil || res.FastLoop.TotalCards == 0 || len(res.FastLoop.BlamedCardIDs) == 0 {
		t.Fatalf("expected FastLoop refresh with blamed card IDs, got %+v", res.FastLoop)
	}

	draftRaw, err := os.ReadFile(res.DraftPath)
	if err != nil {
		t.Fatalf("read draft %s: %v", res.DraftPath, err)
	}
	var draft map[string]any
	if err := json.Unmarshal(draftRaw, &draft); err != nil {
		t.Fatal(err)
	}
	if draft["schema_version"] != "auto-research.oks-candidate/v0.4" || draft["reviewer_signoff"] != nil {
		t.Fatalf("unexpected Mode-B draft payload: %+v", draft)
	}
	evoRaw, err := os.ReadFile(res.EvolutionPath)
	if err != nil || !strings.Contains(string(evoRaw), "human_fixup_diff") {
		t.Fatalf("expected human_fixup_diff in evolution.jsonl, err=%v", err)
	}
	teleRaw, err := os.ReadFile(res.TelemetryPath)
	if err != nil || !strings.Contains(string(teleRaw), "backend-03-explicit-error-bounds-timeouts-and-race-safety") {
		t.Fatalf("expected blamed card in asset-telemetry.jsonl, err=%v", err)
	}
}

func TestRunEvolutionCycleIntegratesEvalStatsAndHumanSummary(t *testing.T) {
	repoRoot, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	tmp := t.TempDir()
	runsDir := filepath.Join(tmp, "runs")
	kbDir := filepath.Join(tmp, "kb", "oks")

	for _, pair := range []struct {
		runID  string
		taskID string
		status string
	}{
		{"r-t1-base", "task-alpha", "failed"},
		{"r-t1-cand", "task-alpha", "passed"},
		{"r-t2-cand", "task-beta", "passed"},
	} {
		d := filepath.Join(runsDir, "dispatch", pair.runID)
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "task_input.json"), []byte(`{"run_id":"`+pair.runID+`","task_id":"`+pair.taskID+`","owned_paths":["internal/api/server.go"]}`), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "task_trial.json"), []byte(`{"run_id":"`+pair.runID+`","task_id":"`+pair.taskID+`","status":"`+pair.status+`","cost_usd":0.01,"regression_tests_passed":`+map[bool]string{true: "true", false: "false"}[pair.status == "passed"]+`}`), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "trace.jsonl"), []byte(`{"type":"model_reply","payload":{"cost_usd":0.01}}`+"\n"+`{"type":"aci_apply_edit","payload":{"path":"internal/api/server.go","diagnostic_count":0}}`+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}

	res, err := RunEvolutionCycle(context.Background(), EvolutionCycleConfig{
		RepoRoot:        repoRoot,
		RunsDir:         runsDir,
		KBDir:           kbDir,
		Generations:     1,
		OffspringPerGen: 1,
	})
	if err != nil {
		t.Fatalf("RunEvolutionCycle: %v", err)
	}
	if res.EvalStats == nil || res.EvalStatsRelPath == "" {
		t.Fatalf("expected EvalStats from eval_stats.py, got %+v", res)
	}
	if res.HumanSummary == nil || !strings.Contains(res.HumanSummary.FullText, "本轮学会了什么") || !strings.Contains(res.HumanSummary.FullText, "淘汰了什么") || !strings.Contains(res.HumanSummary.FullText, "提升指标") {
		t.Fatalf("expected plain Chinese human_summary, got %+v", res.HumanSummary)
	}

	cycles, err := ReadEvolutionCycles(runsDir)
	if err != nil || len(cycles) != 1 || cycles[0].HumanSummary == nil {
		t.Fatalf("expected ReadEvolutionCycles to restore HumanSummary, err=%v cycles=%+v", err, cycles)
	}
}

func copyTestTree(t *testing.T, src, dst string) {
	t.Helper()
	info, err := os.Stat(src)
	if err != nil {
		t.Fatal(err)
	}
	if !info.IsDir() {
		raw, rErr := os.ReadFile(src)
		if rErr != nil {
			t.Fatal(rErr)
		}
		if wErr := os.WriteFile(dst, raw, 0o644); wErr != nil {
			t.Fatal(wErr)
		}
		return
	}
	if err := os.MkdirAll(dst, 0o755); err != nil {
		t.Fatal(err)
	}
	entries, err := os.ReadDir(src)
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		copyTestTree(t, filepath.Join(src, entry.Name()), filepath.Join(dst, entry.Name()))
	}
}
