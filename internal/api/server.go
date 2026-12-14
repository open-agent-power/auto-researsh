// Package api provides a lightweight read/approve HTTP + SSE server for the R3
// human-in-the-loop decision console (trace replay, 4D Pareto verdicts, Mode-B OKS).
package api

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math"
	"net/http"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/sweflow"
)

// Config configures local artifact roots served by the R3 HTTP/SSE console backend.
type Config struct {
	RunsDir       string
	KBDir         string
	WebDir        string
	RepoRoot      string
	AllowDispatch bool
}

// RunSummary aggregates execution, blind-judge, and R1 intent-alignment signals for one run bundle.
type RunSummary struct {
	RunID                    string                 `json:"run_id"`
	TaskID                   string                 `json:"task_id"`
	DatasetSplit             string                 `json:"dataset_split,omitempty"`
	Status                   string                 `json:"status"`
	FallbackTriggered        bool                   `json:"fallback_triggered,omitempty"`
	FailureCategory          domain.FailureCategory `json:"failure_category,omitempty"`
	ValidForFormalComparison bool                   `json:"valid_for_formal_comparison"`
	DeltaSpecVersion         int                    `json:"delta_spec_version,omitempty"`
	ClarificationRounds      int                    `json:"clarification_rounds,omitempty"`
	IntentHitRate            float64                `json:"intent_hit_rate,omitempty"`
	HasTrial                 bool                   `json:"has_trial"`
	BundleRelPath            string                 `json:"bundle_rel_path"`
}

// NewHandler constructs an http.Handler exposing the R3 decision-console API routes.
func NewHandler(cfg Config) http.Handler {
	if strings.TrimSpace(cfg.RunsDir) == "" {
		cfg.RunsDir = "runs"
	}
	if strings.TrimSpace(cfg.KBDir) == "" {
		cfg.KBDir = filepath.Join("kb", "oks")
	}
	if strings.TrimSpace(cfg.RepoRoot) == "" {
		cfg.RepoRoot = filepath.Dir(filepath.Clean(cfg.RunsDir))
	}

	s := &server{cfg: cfg}
	mux := http.NewServeMux()
	mux.HandleFunc("/api/v1/health", s.handleHealth)
	mux.HandleFunc("/api/v1/runs", s.handleRuns)
	mux.HandleFunc("/api/v1/runs/", s.handleRunSubroute)
	mux.HandleFunc("/api/v1/decisions", s.handleDecisions)
	mux.HandleFunc("/api/v1/verdicts", s.handleVerdicts)
	mux.HandleFunc("/api/v1/dispatch", s.handleDispatch)
	mux.HandleFunc("/api/v1/dispatch/", s.handleDispatchSubroute)
	mux.HandleFunc("/api/v1/evolution", s.handleEvolution)
	mux.HandleFunc("/api/v1/evolution/cycles", s.handleEvolutionCycles)
	mux.HandleFunc("/api/v1/evolve", s.handleTriggerEvolve)
	mux.HandleFunc("/api/v1/benchmarks/latest", s.handleBenchmarksLatest)
	mux.HandleFunc("/api/v1/search", s.handleSearch)
	mux.HandleFunc("/api/v1/budget", s.handleBudget)
	mux.HandleFunc("/api/v1/assets", s.handleAssets)
	mux.HandleFunc("/api/v1/notify", s.handleNotify)
	mux.HandleFunc("/api/v1/probes", s.handleProbes)
	mux.HandleFunc("/api/v1/doc", s.handleDoc)
	mux.HandleFunc("/api/v1/oks/drafts", s.handleOKSDrafts)
	mux.HandleFunc("/api/v1/oks/wiki", s.handleOKSWiki)
	mux.HandleFunc("/api/v1/oks/promote", s.handleOKSPromote)
	mux.HandleFunc("/api/v1/oks/deprecate", s.handleOKSDeprecate)
	if strings.TrimSpace(cfg.WebDir) != "" {
		mux.HandleFunc("/", s.handleStaticWeb)
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/api/v1/") {
			w.Header().Set("Cache-Control", "no-store")
		}
		mux.ServeHTTP(w, r)
	})
}

type server struct {
	cfg        Config
	decisionMu sync.Mutex
	dispatchMu sync.Mutex
	evolveMu   sync.Mutex
}

func (s *server) handleHealth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	snapRef, err := oks.SnapshotDir(filepath.Join(s.cfg.KBDir, "wiki"))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":               true,
		"runs_dir":         s.cfg.RunsDir,
		"kb_dir":           s.cfg.KBDir,
		"oks_snapshot_ref": snapRef,
	})
}

func (s *server) handleRuns(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	runs, _, err := scanRunBundles(s.cfg.RunsDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"total": len(runs),
		"runs":  runs,
	})
}

func (s *server) handleRunSubroute(w http.ResponseWriter, r *http.Request) {
	lowerEscaped := strings.ToLower(r.URL.EscapedPath())
	if strings.Contains(lowerEscaped, "%2e%2e") || strings.Contains(lowerEscaped, "%5c") {
		writeErr(w, http.StatusBadRequest, "unsafe run_id")
		return
	}
	rest := strings.TrimPrefix(r.URL.Path, "/api/v1/runs/")
	parts := strings.Split(strings.Trim(rest, "/"), "/")
	if len(parts) != 2 || !isSafeID(parts[0]) {
		writeErr(w, http.StatusBadRequest, "expected /api/v1/runs/{run_id}/events or /api/v1/runs/{run_id}/decision with safe run_id")
		return
	}
	switch parts[1] {
	case "events":
		s.handleRunEvents(w, r, parts[0])
	case "decision":
		s.handleRunDecision(w, r, parts[0])
	default:
		writeErr(w, http.StatusBadRequest, "expected /api/v1/runs/{run_id}/events or /api/v1/runs/{run_id}/decision")
	}
}

func (s *server) handleRunEvents(w http.ResponseWriter, r *http.Request, runID string) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}

	_, dirByID, err := scanRunBundles(s.cfg.RunsDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	runDir, ok := dirByID[runID]
	if !ok {
		dispatchDir := filepath.Join(s.cfg.RunsDir, "dispatch", runID)
		if info, statErr := os.Stat(filepath.Join(dispatchDir, "trace.jsonl")); statErr == nil && info.Mode().IsRegular() {
			runDir = dispatchDir
			ok = true
		}
	}
	if !ok {
		writeErr(w, http.StatusNotFound, "run_id not found: "+runID)
		return
	}

	events, err := readTraceEvents(filepath.Join(runDir, "trace.jsonl"))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}

	wantSSE := r.URL.Query().Get("stream") == "1" || strings.Contains(strings.ToLower(r.Header.Get("Accept")), "text/event-stream")
	if wantSSE {
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Connection", "keep-alive")
		w.WriteHeader(http.StatusOK)
		flusher, hasFlush := w.(http.Flusher)
		for _, rawLine := range events {
			fmt.Fprintf(w, "event: trace\ndata: %s\n\n", enrichAGUIEventLine(rawLine))
			if hasFlush {
				flusher.Flush()
			}
		}
		fmt.Fprintf(w, "event: done\ndata: {\"run_id\":%q,\"count\":%d,\"ag_ui_type\":\"RUN_FINISHED\"}\n\n", runID, len(events))
		if hasFlush {
			flusher.Flush()
		}
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"run_id": runID,
		"count":  len(events),
		"events": events,
	})
}

func (s *server) handleVerdicts(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	verdicts, err := scanBatchVerdicts(s.cfg.RunsDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"total":    len(verdicts),
		"verdicts": verdicts,
	})
}

func (s *server) handleOKSDrafts(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	items, err := oks.AuditDrafts(s.cfg.KBDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	promotable := 0
	for _, it := range items {
		if it.Promotable {
			promotable++
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"kb":               s.cfg.KBDir,
		"total_drafts":     len(items),
		"promotable_count": promotable,
		"drafts":           items,
	})
}

func (s *server) handleOKSWiki(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	wikiDir := filepath.Join(s.cfg.KBDir, "wiki")
	snapRef, err := oks.SnapshotDir(wikiDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	entries, err := os.ReadDir(wikiDir)
	if errors.Is(err, os.ErrNotExist) {
		writeJSON(w, http.StatusOK, map[string]any{
			"kb":               s.cfg.KBDir,
			"oks_snapshot_ref": snapRef,
			"total_cards":      0,
			"cards":            []oks.Candidate{},
		})
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var cards []oks.Candidate
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(strings.ToLower(e.Name()), ".json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(wikiDir, e.Name()))
		if err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
		var c oks.Candidate
		if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &c); err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
		cards = append(cards, c)
	}
	sort.Slice(cards, func(i, j int) bool { return cards[i].CandidateID < cards[j].CandidateID })
	if cards == nil {
		cards = []oks.Candidate{}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"kb":               s.cfg.KBDir,
		"oks_snapshot_ref": snapRef,
		"total_cards":      len(cards),
		"cards":            cards,
	})
}

func (s *server) handleOKSPromote(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var req struct {
		CandidateID string `json:"candidate_id"`
		Signoff     string `json:"signoff"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64*1024)).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON payload")
		return
	}
	wikiPath, err := oks.PromoteDraft(s.cfg.KBDir, req.CandidateID, req.Signoff)
	if err != nil {
		writeErr(w, statusForOKSError(err), err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"candidate_id": req.CandidateID,
		"signoff":      strings.TrimSpace(req.Signoff),
		"wiki_path":    wikiPath,
	})
}

func (s *server) handleOKSDeprecate(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var req struct {
		CandidateID string `json:"candidate_id"`
		Reason      string `json:"reason"`
		Signoff     string `json:"signoff"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64*1024)).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON payload")
		return
	}
	depPath, err := oks.DeprecateCard(s.cfg.KBDir, req.CandidateID, req.Reason, req.Signoff)
	if err != nil {
		writeErr(w, statusForOKSError(err), err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"candidate_id":    req.CandidateID,
		"reason":          strings.TrimSpace(req.Reason),
		"signoff":         strings.TrimSpace(req.Signoff),
		"deprecated_path": depPath,
	})
}

func statusForOKSError(err error) int {
	switch {
	case errors.Is(err, oks.ErrCandidateNotFound):
		return http.StatusNotFound
	case errors.Is(err, oks.ErrOverfitCheckFailed), errors.Is(err, oks.ErrSignoffRequired), errors.Is(err, oks.ErrDeprecateReason):
		return http.StatusConflict
	case errors.Is(err, oks.ErrInvalidCandidate):
		return http.StatusBadRequest
	default:
		return http.StatusInternalServerError
	}
}

func scanRunBundles(runsDir string) ([]RunSummary, map[string]string, error) {
	dirByID := make(map[string]string)
	info, err := os.Stat(runsDir)
	if errors.Is(err, os.ErrNotExist) || (err == nil && !info.IsDir()) {
		return []RunSummary{}, dirByID, nil
	}
	if err != nil {
		return nil, nil, err
	}

	var out []RunSummary
	walkErr := filepath.WalkDir(runsDir, func(path string, d fs.DirEntry, wErr error) error {
		if wErr != nil {
			return wErr
		}
		if d.IsDir() {
			name := d.Name()
			if name == ".git" || name == ".worktrees" {
				return filepath.SkipDir
			}
			return nil
		}
		if d.Name() != "task_input.json" {
			return nil
		}
		bundleDir := filepath.Dir(path)
		summary, ok := readRunSummary(runsDir, bundleDir)
		if !ok {
			return nil
		}
		dirByID[summary.RunID] = bundleDir
		out = append(out, summary)
		return nil
	})
	if walkErr != nil {
		return nil, nil, walkErr
	}
	sort.Slice(out, func(i, j int) bool { return out[i].RunID < out[j].RunID })
	if out == nil {
		out = []RunSummary{}
	}
	return out, dirByID, nil
}

func readRunSummary(runsDir, bundleDir string) (RunSummary, bool) {
	rawTask, err := os.ReadFile(filepath.Join(bundleDir, "task_input.json"))
	if err != nil {
		return RunSummary{}, false
	}
	var ti struct {
		RunID        string `json:"run_id"`
		TaskID       string `json:"task_id"`
		DatasetSplit string `json:"dataset_split"`
	}
	if json.Unmarshal(bytes.TrimPrefix(rawTask, []byte{0xef, 0xbb, 0xbf}), &ti) != nil || strings.TrimSpace(ti.RunID) == "" {
		return RunSummary{}, false
	}

	rel, _ := filepath.Rel(runsDir, bundleDir)
	s := RunSummary{
		RunID:                    ti.RunID,
		TaskID:                   ti.TaskID,
		DatasetSplit:             ti.DatasetSplit,
		Status:                   "executed",
		ValidForFormalComparison: true,
		BundleRelPath:            filepath.ToSlash(rel),
	}

	if rawDelta, err := os.ReadFile(filepath.Join(bundleDir, "delta_spec.json")); err == nil {
		var ds domain.DeltaSpec
		if json.Unmarshal(bytes.TrimPrefix(rawDelta, []byte{0xef, 0xbb, 0xbf}), &ds) == nil {
			s.DeltaSpecVersion = ds.Version
		}
	}
	if rawFric, err := os.ReadFile(filepath.Join(bundleDir, "friction.json")); err == nil {
		var fr domain.FrictionRecord
		if json.Unmarshal(bytes.TrimPrefix(rawFric, []byte{0xef, 0xbb, 0xbf}), &fr) == nil {
			s.ClarificationRounds = fr.ClarificationRounds
			s.IntentHitRate = fr.IntentHitRate
		}
	}
	if rawAttr, err := os.ReadFile(filepath.Join(bundleDir, "attribution.json")); err == nil {
		var at domain.TrialAttribution
		if json.Unmarshal(bytes.TrimPrefix(rawAttr, []byte{0xef, 0xbb, 0xbf}), &at) == nil {
			s.FallbackTriggered = at.FallbackTriggered
			s.FailureCategory = at.FailureCategory
			s.ValidForFormalComparison = at.ValidForFormalComparison()
		}
	}
	if rawTrial, err := os.ReadFile(filepath.Join(bundleDir, "task_trial.json")); err == nil {
		var tr judge.TaskTrial
		if json.Unmarshal(bytes.TrimPrefix(rawTrial, []byte{0xef, 0xbb, 0xbf}), &tr) == nil && tr.Status != "" {
			s.HasTrial = true
			s.Status = tr.Status
			s.FallbackTriggered = tr.FallbackTriggered
			s.FailureCategory = tr.FailureCategory
			s.ValidForFormalComparison = tr.ValidForFormalComparison
		}
	}
	return s, true
}

func scanBatchVerdicts(runsDir string) ([]gate.BatchVerdict, error) {
	info, err := os.Stat(runsDir)
	if errors.Is(err, os.ErrNotExist) || (err == nil && !info.IsDir()) {
		return []gate.BatchVerdict{}, nil
	}
	if err != nil {
		return nil, err
	}
	var verdicts []gate.BatchVerdict
	walkErr := filepath.WalkDir(runsDir, func(path string, d fs.DirEntry, wErr error) error {
		if wErr != nil {
			return wErr
		}
		if d.IsDir() {
			name := d.Name()
			if name == ".git" || name == ".worktrees" {
				return filepath.SkipDir
			}
			return nil
		}
		lower := strings.ToLower(d.Name())
		if !strings.HasPrefix(lower, "batch_verdict") || !strings.HasSuffix(lower, ".json") {
			return nil
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			return nil
		}
		var v gate.BatchVerdict
		if json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &v) != nil || v.BatchID == "" {
			return nil
		}
		verdicts = append(verdicts, v)
		return nil
	})
	if walkErr != nil {
		return nil, walkErr
	}
	sort.Slice(verdicts, func(i, j int) bool { return verdicts[i].BatchID < verdicts[j].BatchID })
	if verdicts == nil {
		verdicts = []gate.BatchVerdict{}
	}
	return verdicts, nil
}

func readTraceEvents(tracePath string) ([]json.RawMessage, error) {
	f, err := os.Open(tracePath)
	if errors.Is(err, os.ErrNotExist) {
		return []json.RawMessage{}, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()

	var events []json.RawMessage
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	first := true
	for sc.Scan() {
		raw := sc.Bytes()
		if first {
			raw = bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})
			first = false
		}
		trimmed := bytes.TrimSpace(raw)
		if len(trimmed) == 0 {
			continue
		}
		events = append(events, json.RawMessage(append([]byte(nil), trimmed...)))
	}
	if events == nil {
		events = []json.RawMessage{}
	}
	return events, sc.Err()
}

func isSafeID(id string) bool {
	if strings.TrimSpace(id) == "" || id == "." || id == ".." {
		return false
	}
	return !strings.ContainsAny(id, `/\`) && !strings.Contains(id, "..")
}

func writeJSON(w http.ResponseWriter, code int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	_ = enc.Encode(payload)
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func (s *server) handleStaticWeb(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	switch r.URL.Path {
	case "/", "/index.html":
		raw, err := os.ReadFile(filepath.Join(s.cfg.WebDir, "index.html"))
		if err != nil {
			writeErr(w, http.StatusNotFound, "packaged web index.html not found")
			return
		}
		html := strings.Replace(string(raw), "<body>", `<body data-case="r3-console">`, 1)
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(http.StatusOK)
		_, _ = io.WriteString(w, html)
	case "/app.js":
		s.serveAllowlistedAsset(w, "app.js", "application/javascript; charset=utf-8")
	case "/app.css":
		s.serveAllowlistedAsset(w, "app.css", "text/css; charset=utf-8")
	case "/vendor-licenses.txt":
		s.serveAllowlistedAsset(w, "vendor-licenses.txt", "text/plain; charset=utf-8")
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

func (s *server) serveAllowlistedAsset(w http.ResponseWriter, name, contentType string) {
	raw, err := os.ReadFile(filepath.Join(s.cfg.WebDir, name))
	if err != nil {
		writeErr(w, http.StatusNotFound, "asset not found: "+name)
		return
	}
	w.Header().Set("Content-Type", contentType)
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(raw)
}

type DispatchMissionMeta struct {
	UIPreset           string   `json:"ui_preset,omitempty"`
	BusinessModules    []string `json:"business_modules,omitempty"`
	AcceptanceCriteria string   `json:"acceptance_criteria,omitempty"`
	Prompt             string   `json:"prompt,omitempty"`
	AgyCommand         string   `json:"agy_command,omitempty"`
	ArSweCommand       string   `json:"ar_swe_command,omitempty"`
}

type dispatchRecord struct {
	Plan               sweflow.DispatchPlan        `json:"plan"`
	Proof              *sweflow.ProofBundle        `json:"proof,omitempty"`
	Mission            *DispatchMissionMeta        `json:"mission,omitempty"`
	VisualHealth       *sweflow.VisualHealthReport `json:"visual_health,omitempty"`
	AvailableArtifacts []string                    `json:"available_artifacts,omitempty"`
}

var allowedDispatchArtifacts = map[string]string{
	"changes.patch":      "text/plain; charset=utf-8",
	"before_proof.png":   "image/png",
	"after_proof.png":    "image/png",
	"visual_proof.png":   "image/png",
	"visual_health.json": "application/json",
	"proof_bundle.json":  "application/json",
	"plan.json":          "application/json",
	"checkpoint.json":    "application/json",
}

var dispatchArtifactOrder = []string{
	"changes.patch",
	"before_proof.png",
	"after_proof.png",
	"visual_proof.png",
	"visual_health.json",
	"proof_bundle.json",
	"plan.json",
	"checkpoint.json",
}

func listAvailableDispatchArtifacts(dir string) []string {
	var avail []string
	for _, name := range dispatchArtifactOrder {
		info, err := os.Lstat(filepath.Join(dir, name))
		if err == nil && info.Mode().IsRegular() {
			avail = append(avail, name)
		}
	}
	return avail
}

func (s *server) handleDispatch(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		s.handleGetDispatch(w)
	case http.MethodPost:
		s.handleCreateDispatch(w, r)
	default:
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

func (s *server) handleGetDispatch(w http.ResponseWriter) {
	dispatchRoot := filepath.Join(s.cfg.RunsDir, "dispatch")
	entries, err := os.ReadDir(dispatchRoot)
	if errors.Is(err, os.ErrNotExist) {
		writeJSON(w, http.StatusOK, map[string]any{"total": 0, "dispatches": []dispatchRecord{}})
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var records []dispatchRecord
	for _, entry := range entries {
		if !entry.IsDir() || !isSafeID(entry.Name()) {
			continue
		}
		planPath := filepath.Join(dispatchRoot, entry.Name(), "plan.json")
		rawPlan, err := os.ReadFile(planPath)
		if err != nil {
			continue
		}
		var plan sweflow.DispatchPlan
		if json.Unmarshal(bytes.TrimPrefix(rawPlan, []byte{0xef, 0xbb, 0xbf}), &plan) != nil {
			continue
		}
		rec := dispatchRecord{
			Plan:               plan,
			AvailableArtifacts: listAvailableDispatchArtifacts(filepath.Join(dispatchRoot, entry.Name())),
		}
		if rawProof, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "proof_bundle.json")); err == nil {
			var proof sweflow.ProofBundle
			if json.Unmarshal(bytes.TrimPrefix(rawProof, []byte{0xef, 0xbb, 0xbf}), &proof) == nil {
				rec.Proof = &proof
			}
		}
		if rawMission, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "mission.json")); err == nil {
			var mission DispatchMissionMeta
			if json.Unmarshal(bytes.TrimPrefix(rawMission, []byte{0xef, 0xbb, 0xbf}), &mission) == nil {
				rec.Mission = &mission
			}
		}
		if rawVH, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "visual_health.json")); err == nil {
			var vh sweflow.VisualHealthReport
			if json.Unmarshal(bytes.TrimPrefix(rawVH, []byte{0xef, 0xbb, 0xbf}), &vh) == nil {
				rec.VisualHealth = &vh
			}
		}
		records = append(records, rec)
	}
	sort.Slice(records, func(i, j int) bool {
		return records[i].Plan.UpdatedAt > records[j].Plan.UpdatedAt
	})
	if records == nil {
		records = []dispatchRecord{}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"total":      len(records),
		"dispatches": records,
	})
}

// DispatchQueueRecord represents one durable queued work item created via opt-in POST /api/v1/dispatch.
type DispatchQueueRecord struct {
	RequestID   string                 `json:"request_id"`
	RunID       string                 `json:"run_id"`
	TaskID      string                 `json:"task_id"`
	Title       string                 `json:"title"`
	Stack       string                 `json:"stack"`
	Source      string                 `json:"source"`
	Status      string                 `json:"status"`
	AGUIType    string                 `json:"ag_ui_type"`
	TargetPaths []string               `json:"target_paths,omitempty"`
	Triage      sweflow.TriageDecision `json:"triage"`
	QueuedAt    string                 `json:"queued_at"`
}

// MapAGUIEventType maps internal trace/stage records to AG-UI lifecycle event names.
func MapAGUIEventType(raw json.RawMessage) string {
	var obj map[string]any
	if json.Unmarshal(raw, &obj) != nil || obj == nil {
		return "CUSTOM"
	}
	for _, key := range []string{"ag_ui_type", "stage", "event_type", "type", "status"} {
		val, _ := obj[key].(string)
		norm := strings.ToUpper(strings.TrimSpace(val))
		switch norm {
		case "RUN_STARTED", "INTAKE", "DISPATCH_QUEUED", "QUEUED":
			return "RUN_STARTED"
		case "STEP_STARTED", "PREFLIGHT", "EXECUTING", "VERIFYING", "SELF_HEAL":
			return "STEP_STARTED"
		case "TOOL_CALL_START", "TOOL_CALL", "TOOL_EXEC", "ACI":
			return "TOOL_CALL_START"
		case "TOOL_CALL_RESULT", "TOOL_RESULT":
			return "TOOL_CALL_RESULT"
		case "STATE_DELTA":
			return "STATE_DELTA"
		case "RUN_FINISHED", "DELIVERED", "COMPLETED", "DONE":
			return "RUN_FINISHED"
		case "RUN_ERROR", "TRIPPED", "ERROR", "FAILED":
			return "RUN_ERROR"
		}
	}
	return "CUSTOM"
}

func enrichAGUIEventLine(raw json.RawMessage) string {
	var obj map[string]any
	if json.Unmarshal(raw, &obj) == nil && obj != nil {
		if _, exists := obj["ag_ui_type"]; !exists {
			obj["ag_ui_type"] = MapAGUIEventType(raw)
			if encoded, err := json.Marshal(obj); err == nil {
				return string(encoded)
			}
		}
	}
	return string(raw)
}

func (s *server) handleCreateDispatch(w http.ResponseWriter, r *http.Request) {
	if !s.cfg.AllowDispatch {
		writeErr(w, http.StatusForbidden, "dispatch write endpoint is disabled; start ar serve with --enable-dispatch to allow")
		return
	}

	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	defer r.Body.Close()

	var req struct {
		RequestID          string   `json:"request_id"`
		RunID              string   `json:"run_id"`
		TaskID             string   `json:"task_id"`
		Title              string   `json:"title"`
		Prompt             string   `json:"prompt"`
		AcceptanceCriteria string   `json:"acceptance_criteria"`
		Stack              string   `json:"stack"`
		TargetPaths        []string `json:"target_paths"`
		OwnedPaths         []string `json:"owned_paths"`
		Source             string   `json:"source"`
		RequestedTier      string   `json:"requested_tier"`
		UIPreset           string   `json:"ui_preset"`
		BusinessModules    []string `json:"business_modules"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		var maxBytesErr *http.MaxBytesError
		if errors.As(err, &maxBytesErr) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body exceeds 1MB limit")
			return
		}
		writeErr(w, http.StatusBadRequest, "invalid JSON payload")
		return
	}

	reqID := strings.TrimSpace(req.RequestID)
	if reqID == "" {
		writeErr(w, http.StatusBadRequest, "request_id is required")
		return
	}
	title := strings.TrimSpace(req.Title)
	if title == "" {
		writeErr(w, http.StatusBadRequest, "title is required")
		return
	}
	taskID := strings.TrimSpace(req.TaskID)
	if taskID == "" {
		taskID = "SWE-QUEUE"
	}
	stack := strings.TrimSpace(req.Stack)
	if stack == "" {
		stack = "go"
	}
	source := strings.TrimSpace(req.Source)
	if source == "" {
		source = "human"
	}

	triage := sweflow.Triage(sweflow.WorkItem{
		ID:            taskID,
		Title:         title,
		Source:        source,
		TrustedAuthor: true,
		Prompt:        strings.TrimSpace(req.Prompt),
		Stack:         stack,
		TargetPaths:   req.TargetPaths,
		OwnedPaths:    req.OwnedPaths,
		RequestedTier: sweflow.RiskTier(strings.ToUpper(strings.TrimSpace(req.RequestedTier))),
	})
	if triage.Blocked {
		writeErr(w, http.StatusBadRequest, triage.BlockReason)
		return
	}

	customRunID := strings.TrimSpace(req.RunID)
	if customRunID != "" && !isSafeID(customRunID) {
		writeErr(w, http.StatusBadRequest, "unsafe run_id")
		return
	}

	s.dispatchMu.Lock()
	defer s.dispatchMu.Unlock()

	queuePath := filepath.Join(s.cfg.RunsDir, "dispatch_queue.jsonl")
	existing, err := readDispatchQueueRecords(queuePath)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	for _, rec := range existing {
		if rec.RequestID == reqID {
			if rec.TaskID == taskID && rec.Title == title && rec.Stack == stack {
				writeJSON(w, http.StatusOK, map[string]any{
					"ok":                true,
					"idempotent_replay": true,
					"record":            rec,
				})
				return
			}
			writeErr(w, http.StatusConflict, fmt.Sprintf("request_id %q already queued for task_id=%s", reqID, rec.TaskID))
			return
		}
	}

	runID := customRunID
	if runID == "" {
		runID = fmt.Sprintf("swe-q-%d-%03d", time.Now().UTC().UnixNano(), len(existing)+1)
	}
	nowTS := time.Now().UTC().Format(time.RFC3339)
	rec := DispatchQueueRecord{
		RequestID:   reqID,
		RunID:       runID,
		TaskID:      taskID,
		Title:       title,
		Stack:       stack,
		Source:      source,
		Status:      "queued",
		AGUIType:    "RUN_STARTED",
		TargetPaths: triage.NormalizedOwnedPaths,
		Triage:      triage,
		QueuedAt:    nowTS,
	}

	dispatchDir := filepath.Join(s.cfg.RunsDir, "dispatch", runID)
	if err := os.MkdirAll(dispatchDir, 0o755); err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	plan := sweflow.DispatchPlan{
		RunID:        runID,
		TaskID:       taskID,
		Title:        title,
		Source:       source,
		Tier:         triage.Tier,
		FastLane:     triage.FastLane,
		CurrentStage: sweflow.StateIntake,
		OwnedPaths:   triage.NormalizedOwnedPaths,
		Tickets: []sweflow.TicketNode{
			{
				ID:         taskID + "-T1",
				Title:      title,
				Stage:      sweflow.StateIntake,
				OwnedPaths: triage.NormalizedOwnedPaths,
			},
		},
		UpdatedAt: nowTS,
	}
	planRaw, err := json.MarshalIndent(plan, "", "  ")
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	if err := os.WriteFile(filepath.Join(dispatchDir, "plan.json"), append(planRaw, '\n'), 0o644); err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	targetArg := ""
	if len(triage.NormalizedOwnedPaths) > 0 {
		targetArg = triage.NormalizedOwnedPaths[0]
	}
	agyCmd := fmt.Sprintf("agy.exe --mode accept-edits --print %q", fmt.Sprintf("Task %s (%s): %s. Target: %s. Criteria: %s", taskID, runID, title, targetArg, strings.TrimSpace(req.AcceptanceCriteria)))
	arSweCmd := fmt.Sprintf("./bin/ar-swe run --run-id %s --task-id %s --title %q --stack %s --source %s", runID, taskID, title, stack, source)
	if targetArg != "" {
		arSweCmd += fmt.Sprintf(" --target-path %q", targetArg)
	}
	missionMeta := DispatchMissionMeta{
		UIPreset:           strings.TrimSpace(req.UIPreset),
		BusinessModules:    req.BusinessModules,
		AcceptanceCriteria: strings.TrimSpace(req.AcceptanceCriteria),
		Prompt:             strings.TrimSpace(req.Prompt),
		AgyCommand:         agyCmd,
		ArSweCommand:       arSweCmd,
	}
	if missionRaw, err := json.MarshalIndent(missionMeta, "", "  "); err == nil {
		_ = os.WriteFile(filepath.Join(dispatchDir, "mission.json"), append(missionRaw, '\n'), 0o644)
	}
	initTrace := map[string]any{
		"type":       "RUN_STARTED",
		"ag_ui_type": "RUN_STARTED",
		"run_id":     runID,
		"task_id":    taskID,
		"stage":      string(sweflow.StateIntake),
		"timestamp":  nowTS,
	}
	if err := appendJSONLine(filepath.Join(dispatchDir, "trace.jsonl"), initTrace); err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	if err := appendJSONLine(queuePath, rec); err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusAccepted, map[string]any{
		"ok":                true,
		"idempotent_replay": false,
		"record":            rec,
		"mission":           missionMeta,
	})
}

func readDispatchQueueRecords(path string) ([]DispatchQueueRecord, error) {
	rawEvents, err := readTraceEvents(path)
	if err != nil {
		return nil, err
	}
	out := make([]DispatchQueueRecord, 0, len(rawEvents))
	for _, raw := range rawEvents {
		var rec DispatchQueueRecord
		if json.Unmarshal(raw, &rec) == nil && rec.RequestID != "" {
			out = append(out, rec)
		}
	}
	return out, nil
}

func (s *server) handleEvolution(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	evoPath := filepath.Join(s.cfg.RunsDir, "evolution.jsonl")
	rawEvents, err := readTraceEvents(evoPath)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	entries := make([]sweflow.EvolutionEntry, 0, len(rawEvents))
	for _, raw := range rawEvents {
		var item sweflow.EvolutionEntry
		if json.Unmarshal(raw, &item) == nil && item.RunID != "" {
			entries = append(entries, item)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"total":   len(entries),
		"entries": entries,
	})
}

func (s *server) handleEvolutionCycles(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	cycles, err := sweflow.ReadEvolutionCycles(s.cfg.RunsDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var fastLoop any
	if rawFast, err := os.ReadFile(filepath.Join(s.cfg.RunsDir, "fast_loop_latest.json")); err == nil {
		var obj map[string]any
		if json.Unmarshal(bytes.TrimPrefix(rawFast, []byte{0xef, 0xbb, 0xbf}), &obj) == nil {
			fastLoop = obj
		}
	}
	var latestSummary *sweflow.EvolutionHumanSummary
	if len(cycles) > 0 {
		latestSummary = cycles[len(cycles)-1].HumanSummary
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"total":                len(cycles),
		"cycles":               cycles,
		"latest_human_summary": latestSummary,
		"fast_loop":            fastLoop,
	})
}

func (s *server) handleTriggerEvolve(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	if !s.cfg.AllowDispatch {
		writeErr(w, http.StatusForbidden, "evolution trigger is disabled; start ar serve with --enable-dispatch to allow")
		return
	}
	s.evolveMu.Lock()
	defer s.evolveMu.Unlock()

	res, err := sweflow.RunEvolutionCycle(r.Context(), sweflow.EvolutionCycleConfig{
		RepoRoot:        s.cfg.RepoRoot,
		RunsDir:         s.cfg.RunsDir,
		KBDir:           s.cfg.KBDir,
		Generations:     2,
		OffspringPerGen: 2,
	})
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":            true,
		"cycle":         res,
		"human_summary": res.HumanSummary,
	})
}

func (s *server) handleBenchmarksLatest(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	benchPath := filepath.Join(s.cfg.RunsDir, "benchmarks", "latest.json")
	raw, err := os.ReadFile(benchPath)
	if errors.Is(err, os.ErrNotExist) {
		writeJSON(w, http.StatusOK, map[string]any{
			"ready":   false,
			"status":  "empty",
			"message": "no benchmark report found yet; run python3 workers/python/benchmark_swe_evolution.py",
			"path":    "runs/benchmarks/latest.json",
		})
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var doc map[string]any
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &doc); err != nil || doc == nil {
		writeJSON(w, http.StatusOK, map[string]any{
			"ready":   false,
			"status":  "invalid",
			"message": "benchmark report JSON is unreadable",
			"path":    "runs/benchmarks/latest.json",
		})
		return
	}
	doc["ready"] = true
	if _, ok := doc["status"]; !ok {
		doc["status"] = "ready"
	}
	writeJSON(w, http.StatusOK, doc)
}

func (s *server) handleSearch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	q := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("q")))
	if q == "" {
		writeJSON(w, http.StatusOK, map[string]any{"query": "", "total": 0, "hits": []any{}})
		return
	}
	type searchHit struct {
		Kind     string `json:"kind"`
		ID       string `json:"id"`
		Title    string `json:"title"`
		Subtitle string `json:"subtitle,omitempty"`
		Route    string `json:"route"`
		DocPath  string `json:"doc_path,omitempty"`
	}
	hits := make([]searchHit, 0, 24)
	addHit := func(h searchHit) {
		if len(hits) < 30 {
			hits = append(hits, h)
		}
	}

	// 1. Dispatches
	dispatchRoot := filepath.Join(s.cfg.RunsDir, "dispatch")
	if entries, err := os.ReadDir(dispatchRoot); err == nil {
		for _, entry := range entries {
			if !entry.IsDir() || !isSafeID(entry.Name()) {
				continue
			}
			rawPlan, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "plan.json"))
			if err != nil {
				continue
			}
			var plan sweflow.DispatchPlan
			if json.Unmarshal(bytes.TrimPrefix(rawPlan, []byte{0xef, 0xbb, 0xbf}), &plan) != nil {
				continue
			}
			hay := strings.ToLower(plan.RunID + " " + plan.TaskID + " " + plan.Title + " " + strings.Join(plan.OwnedPaths, " "))
			if strings.Contains(hay, q) {
				addHit(searchHit{
					Kind:     "dispatch",
					ID:       plan.RunID,
					Title:    plan.Title,
					Subtitle: string(plan.CurrentStage) + " · " + string(plan.Tier),
					Route:    "#/inbox?run=" + plan.RunID,
				})
			}
		}
	}

	// 2. Unified Catalog (UI presets + business modules)
	catPath := s.resolveCatalogPath()
	if catPath != "" {
		if rawCat, err := os.ReadFile(catPath); err == nil {
			var cat map[string]any
			if json.Unmarshal(bytes.TrimPrefix(rawCat, []byte{0xef, 0xbb, 0xbf}), &cat) == nil {
				for _, rawUI := range sliceAny(cat["ui_presets"], cat["ui_references"]) {
					m, _ := rawUI.(map[string]any)
					if m == nil {
						continue
					}
					id := strAny(m["id"])
					title := strAny(m["title"])
					arch := strAny(m["archetype"])
					if strings.Contains(strings.ToLower(id+" "+title+" "+arch), q) {
						addHit(searchHit{
							Kind:     "ui_preset",
							ID:       id,
							Title:    title,
							Subtitle: arch,
							Route:    "#/vault?tab=ui",
						})
					}
				}
				for _, rawMod := range sliceAny(cat["business_modules"], nil) {
					m, _ := rawMod.(map[string]any)
					if m == nil {
						continue
					}
					id := strAny(m["module_id"], m["id"])
					title := strAny(m["title"], m["domain"])
					pathRel := strings.TrimSuffix(strAny(m["path"]), "/")
					if strings.Contains(strings.ToLower(id+" "+title+" "+strAny(m["description"])), q) {
						docPath := ""
						if pathRel != "" {
							docPath = pathRel + "/blueprint.md"
						}
						addHit(searchHit{
							Kind:     "business_module",
							ID:       id,
							Title:    title,
							Subtitle: "业务模块包",
							Route:    "#/vault?tab=modules",
							DocPath:  docPath,
						})
					}
				}
			}
		}
	}

	// 3. OKS wiki & drafts
	for _, sub := range []string{"wiki", "drafts"} {
		dir := filepath.Join(s.cfg.KBDir, sub)
		entries, err := os.ReadDir(dir)
		if err != nil {
			continue
		}
		for _, ent := range entries {
			if ent.IsDir() || !strings.HasSuffix(ent.Name(), ".json") {
				continue
			}
			raw, err := os.ReadFile(filepath.Join(dir, ent.Name()))
			if err != nil {
				continue
			}
			var card map[string]any
			if json.Unmarshal(raw, &card) != nil {
				continue
			}
			cid := strAny(card["candidate_id"])
			anti := strAny(card["proposed_anti_pattern"])
			fail := strAny(card["failure_pattern"])
			if strings.Contains(strings.ToLower(cid+" "+anti+" "+fail), q) {
				addHit(searchHit{
					Kind:     "oks_" + sub,
					ID:       cid,
					Title:    anti,
					Subtitle: "OKS " + sub + " · " + cid,
					Route:    "#/vault?tab=oks",
					DocPath:  "kb/oks/" + sub + "/" + ent.Name(),
				})
			}
		}
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"query": r.URL.Query().Get("q"),
		"total": len(hits),
		"hits":  hits,
	})
}

func sliceAny(a, b any) []any {
	if arr, ok := a.([]any); ok {
		return arr
	}
	if arr, ok := b.([]any); ok {
		return arr
	}
	return nil
}

func strAny(vals ...any) string {
	for _, v := range vals {
		if s, ok := v.(string); ok && strings.TrimSpace(s) != "" {
			return s
		}
	}
	return ""
}

// DecisionRecord captures one human attention-alignment final signoff decision.
type DecisionRecord struct {
	RequestID      string   `json:"request_id"`
	RunID          string   `json:"run_id"`
	Decision       string   `json:"decision"`
	Reviewer       string   `json:"reviewer"`
	BlamedAssetIDs []string `json:"blamed_asset_ids,omitempty"`
	Notes          string   `json:"notes,omitempty"`
	RecordedAt     string   `json:"recorded_at"`
}

func (s *server) handleRunDecision(w http.ResponseWriter, r *http.Request, runID string) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	if !isSafeID(runID) {
		writeErr(w, http.StatusBadRequest, "unsafe run_id")
		return
	}
	s.recordDecision(w, r, runID)
}

func (s *server) recordDecision(w http.ResponseWriter, r *http.Request, pathRunID string) {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	defer r.Body.Close()

	var req struct {
		RequestID        string   `json:"request_id"`
		RunID            string   `json:"run_id"`
		Decision         string   `json:"decision"`
		Reviewer         string   `json:"reviewer"`
		BlamedAssetIDs   []string `json:"blamed_asset_ids"`
		ApprovedAssetIDs []string `json:"approved_asset_ids"`
		Notes            string   `json:"notes"`
		BaseRef          string   `json:"base_ref"`
		HeadRef          string   `json:"head_ref"`
	}
	dec := json.NewDecoder(r.Body)
	if err := dec.Decode(&req); err != nil {
		var maxBytesErr *http.MaxBytesError
		if errors.As(err, &maxBytesErr) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body exceeds 1MB limit")
			return
		}
		writeErr(w, http.StatusBadRequest, "invalid JSON payload")
		return
	}

	runID := strings.TrimSpace(pathRunID)
	bodyRunID := strings.TrimSpace(req.RunID)
	if runID == "" {
		runID = bodyRunID
	} else if bodyRunID != "" && bodyRunID != runID {
		writeErr(w, http.StatusBadRequest, "body run_id conflicts with URL run_id")
		return
	}
	if !isSafeID(runID) {
		writeErr(w, http.StatusBadRequest, "valid run_id is required")
		return
	}

	requestID := strings.TrimSpace(req.RequestID)
	if requestID == "" {
		writeErr(w, http.StatusBadRequest, "request_id is required")
		return
	}
	decision := strings.ToLower(strings.TrimSpace(req.Decision))
	switch decision {
	case "approve", "reject", "rollback":
	default:
		writeErr(w, http.StatusBadRequest, "decision must be one of approve, reject, rollback")
		return
	}
	reviewer := strings.TrimSpace(req.Reviewer)
	if reviewer == "" {
		reviewer = "human"
	}
	blamed := make([]string, 0, len(req.BlamedAssetIDs))
	seenBlamed := make(map[string]bool, len(req.BlamedAssetIDs))
	for _, rawID := range req.BlamedAssetIDs {
		trimmed := strings.TrimSpace(rawID)
		if trimmed != "" && !seenBlamed[trimmed] {
			seenBlamed[trimmed] = true
			blamed = append(blamed, trimmed)
		}
	}
	notes := strings.TrimSpace(req.Notes)

	s.decisionMu.Lock()
	defer s.decisionMu.Unlock()

	decisionsPath := filepath.Join(s.cfg.RunsDir, "decisions.jsonl")
	existing, err := readDecisionRecords(decisionsPath)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	for _, item := range existing {
		if item.RequestID == requestID {
			if item.RunID == runID && item.Decision == decision {
				writeJSON(w, http.StatusOK, map[string]any{
					"ok":                true,
					"idempotent_replay": true,
					"record":            item,
				})
				return
			}
			writeErr(w, http.StatusConflict, fmt.Sprintf("request_id %q already recorded for run_id=%s decision=%s", requestID, item.RunID, item.Decision))
			return
		}
	}

	record := DecisionRecord{
		RequestID:      requestID,
		RunID:          runID,
		Decision:       decision,
		Reviewer:       reviewer,
		BlamedAssetIDs: blamed,
		Notes:          notes,
		RecordedAt:     time.Now().UTC().Format(time.RFC3339),
	}
	if err := appendJSONLine(decisionsPath, record); err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}

	if len(record.BlamedAssetIDs) > 0 || record.Decision == "approve" || record.Decision == "reject" || record.Decision == "rollback" {
		blamedOut := record.BlamedAssetIDs
		if blamedOut == nil {
			blamedOut = []string{}
		}
		telemetry := map[string]any{
			"event":            "human_decision",
			"run_id":           record.RunID,
			"decision":         record.Decision,
			"blamed_asset_ids": blamedOut,
			"recorded_at":      record.RecordedAt,
		}
		if strings.TrimSpace(record.Notes) != "" {
			telemetry["notes"] = strings.TrimSpace(record.Notes)
		}
		if record.Decision == "approve" {
			approvedIDs := make([]string, 0, len(req.ApprovedAssetIDs))
			for _, id := range req.ApprovedAssetIDs {
				if t := strings.TrimSpace(id); t != "" {
					approvedIDs = append(approvedIDs, t)
				}
			}
			if len(approvedIDs) == 0 {
				if rawPlan, err := os.ReadFile(filepath.Join(s.cfg.RunsDir, "dispatch", record.RunID, "plan.json")); err == nil {
					var dp sweflow.DispatchPlan
					if json.Unmarshal(bytes.TrimPrefix(rawPlan, []byte{0xef, 0xbb, 0xbf}), &dp) == nil && len(dp.InjectedAssetIDs) > 0 {
						approvedIDs = dp.InjectedAssetIDs
					}
				}
			}
			if len(approvedIDs) > 0 {
				telemetry["approved_asset_ids"] = approvedIDs
				telemetry["utility_weight_delta"] = 0.15
			}
		} else if len(blamedOut) > 0 {
			telemetry["utility_weight_delta"] = -0.50
		}
		telemetryPath := filepath.Join(s.cfg.RunsDir, "asset-telemetry.jsonl")
		if err := appendJSONLine(telemetryPath, telemetry); err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
	}

	var fixupDraftRel string
	if (record.Decision == "reject" || record.Decision == "rollback") &&
		(strings.TrimSpace(req.BaseRef) != "" && strings.TrimSpace(req.HeadRef) != "" || record.Notes != "") {
		if fx, fxErr := sweflow.CaptureFixupDiff(r.Context(), sweflow.FixupDiffConfig{
			RepoRoot:       s.cfg.RepoRoot,
			RunsDir:        s.cfg.RunsDir,
			KBDir:          s.cfg.KBDir,
			RunID:          record.RunID,
			BaseRef:        strings.TrimSpace(req.BaseRef),
			HeadRef:        strings.TrimSpace(req.HeadRef),
			ReviewNotes:    record.Notes,
			BlamedAssetIDs: record.BlamedAssetIDs,
			SkipTelemetry:  true,
			SkipFastLoop:   true,
		}); fxErr == nil && fx != nil {
			fixupDraftRel = fx.DraftRelPath
		}
	}

	var fastLoopOut any
	vaultScript := filepath.Join(s.cfg.RepoRoot, "scripts", "swe_vault.py")
	vaultDir := filepath.Join(s.cfg.RepoRoot, "vault")
	if _, err := os.Stat(vaultScript); err == nil {
		if _, err2 := os.Stat(vaultDir); err2 == nil {
			if fl, flErr := sweflow.RunFastLoopRefresh(r.Context(), s.cfg.RepoRoot, s.cfg.RunsDir); flErr == nil {
				fastLoopOut = fl
			}
		}
	}

	respBody := map[string]any{
		"ok":                true,
		"idempotent_replay": false,
		"record":            record,
		"fast_loop":         fastLoopOut,
	}
	if fixupDraftRel != "" {
		respBody["fixup_draft_rel_path"] = fixupDraftRel
	}
	writeJSON(w, http.StatusOK, respBody)
}

func (s *server) handleDecisions(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		s.decisionMu.Lock()
		records, err := readDecisionRecords(filepath.Join(s.cfg.RunsDir, "decisions.jsonl"))
		s.decisionMu.Unlock()
		if err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{
			"total":     len(records),
			"decisions": records,
		})
	case http.MethodPost:
		s.recordDecision(w, r, "")
	default:
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

func readDecisionRecords(path string) ([]DecisionRecord, error) {
	rawEvents, err := readTraceEvents(path)
	if err != nil {
		return nil, err
	}
	records := make([]DecisionRecord, 0, len(rawEvents))
	for _, raw := range rawEvents {
		var item DecisionRecord
		if json.Unmarshal(raw, &item) == nil && item.RequestID != "" {
			records = append(records, item)
		}
	}
	return records, nil
}

func appendJSONLine(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	raw, err := json.Marshal(v)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(append(raw, '\n'))
	return err
}

func (s *server) handleDispatchSubroute(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	lowerEscaped := strings.ToLower(r.URL.EscapedPath())
	if strings.Contains(lowerEscaped, "%2e%2e") || strings.Contains(lowerEscaped, "%2f") || strings.Contains(lowerEscaped, "%5c") {
		writeErr(w, http.StatusBadRequest, "unsafe artifact path")
		return
	}

	rest := strings.TrimPrefix(r.URL.Path, "/api/v1/dispatch/")
	parts := strings.Split(rest, "/")
	if len(parts) != 3 || parts[1] != "artifact" {
		writeErr(w, http.StatusBadRequest, "expected /api/v1/dispatch/{id}/artifact/{name}")
		return
	}
	runID := parts[0]
	artifactName := parts[2]
	if !isSafeID(runID) {
		writeErr(w, http.StatusBadRequest, "unsafe dispatch id")
		return
	}
	contentType, allowed := allowedDispatchArtifacts[artifactName]
	if !allowed {
		writeErr(w, http.StatusForbidden, "artifact not allowlisted: "+artifactName)
		return
	}

	runDir := filepath.Clean(filepath.Join(s.cfg.RunsDir, "dispatch", runID))
	targetPath := filepath.Clean(filepath.Join(runDir, artifactName))
	rel, err := filepath.Rel(runDir, targetPath)
	if err != nil || rel != artifactName {
		writeErr(w, http.StatusForbidden, "artifact path escapes dispatch directory")
		return
	}

	info, err := os.Lstat(targetPath)
	if errors.Is(err, os.ErrNotExist) {
		writeErr(w, http.StatusNotFound, "artifact not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	if !info.Mode().IsRegular() {
		writeErr(w, http.StatusForbidden, "artifact must be a regular file")
		return
	}

	w.Header().Set("Content-Type", contentType)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if r.Method == http.MethodHead {
		w.WriteHeader(http.StatusOK)
		return
	}
	raw, err := os.ReadFile(targetPath)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(raw)
}

type toolchainProbeSpec struct {
	ID       string
	Name     string
	Category string
	Binary   string
	Args     []string
}

type toolchainProbeResult struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	Category  string `json:"category"`
	Binary    string `json:"binary"`
	Path      string `json:"path,omitempty"`
	Status    string `json:"status"` // ready | broken | missing
	Available bool   `json:"available"`
	Version   string `json:"version,omitempty"`
	Detail    string `json:"detail,omitempty"`
}

func (s *server) handleProbes(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}

	specs := []toolchainProbeSpec{
		{ID: "go", Name: "Go 编译与底座", Category: "runtime", Binary: "go", Args: []string{"version"}},
		{ID: "python3", Name: "Python 评测与演化脚本", Category: "runtime", Binary: "python3", Args: []string{"--version"}},
		{ID: "node", Name: "Node.js 前端构建工具链", Category: "runtime", Binary: "node", Args: []string{"--version"}},
		{ID: "git", Name: "Git 隔离工作区", Category: "runtime", Binary: "git", Args: []string{"--version"}},
		{ID: "agy", Name: "Antigravity CLI (Windows 宿主机)", Category: "agent", Binary: "agy", Args: []string{"--version"}},
		{ID: "docker", Name: "Docker 无网盲审容器", Category: "sandbox", Binary: "docker", Args: []string{"--version"}},
		{ID: "codex", Name: "Codex 原厂编程 Agent", Category: "agent", Binary: "codex", Args: []string{"--version"}},
		{ID: "claude", Name: "Claude Code 原厂编程 Agent", Category: "agent", Binary: "claude", Args: []string{"--version"}},
		{ID: "gemini", Name: "Gemini CLI 原厂编程 Agent", Category: "agent", Binary: "gemini", Args: []string{"--version"}},
	}

	results := make([]toolchainProbeResult, len(specs))
	var wg sync.WaitGroup
	for i, spec := range specs {
		wg.Add(1)
		go func(idx int, sp toolchainProbeSpec) {
			defer wg.Done()
			res := toolchainProbeResult{
				ID:       sp.ID,
				Name:     sp.Name,
				Category: sp.Category,
				Binary:   sp.Binary,
				Status:   "missing",
			}
			binPath, err := exec.LookPath(sp.Binary)
			if err != nil && sp.Binary == "agy" {
				if exePath, exeErr := exec.LookPath("agy.exe"); exeErr == nil {
					binPath = exePath
					err = nil
					res.Binary = "agy.exe"
				}
			}
			if err != nil {
				res.Detail = "未在当前环境 PATH 中找到可执行文件"
				results[idx] = res
				return
			}
			res.Path = binPath
			ctx, cancel := context.WithTimeout(r.Context(), 1500*time.Millisecond)
			defer cancel()
			cmd := exec.CommandContext(ctx, binPath, sp.Args...)
			out, runErr := cmd.CombinedOutput()
			firstLine := ""
			for _, ln := range strings.Split(strings.ReplaceAll(string(out), "\r\n", "\n"), "\n") {
				trimmed := strings.TrimSpace(ln)
				if trimmed != "" {
					firstLine = trimmed
					break
				}
			}
			if len(firstLine) > 120 {
				firstLine = firstLine[:120] + "..."
			}
			if runErr == nil {
				res.Status = "ready"
				res.Available = true
				res.Version = firstLine
				if firstLine == "" {
					res.Version = "可用"
				}
			} else {
				res.Status = "broken"
				res.Available = false
				res.Version = firstLine
				if strings.Contains(strings.ToLower(firstLine), "volta") {
					res.Detail = "检测到失效的 Windows/Volta 垫片，请安装原生 Linux CLI 或切换可用 Worker"
				} else {
					res.Detail = fmt.Sprintf("命令退出失败: %v", runErr)
				}
			}
			results[idx] = res
		}(i, spec)
	}
	wg.Wait()

	readyCount := 0
	for _, item := range results {
		if item.Available {
			readyCount++
		}
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"checked_at":  time.Now().UTC().Format(time.RFC3339),
		"repo_root":   s.cfg.RepoRoot,
		"ready_count": readyCount,
		"total_count": len(results),
		"probes":      results,
	})
}

func (s *server) handleDoc(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}

	raw := strings.TrimSpace(r.URL.Query().Get("path"))
	if raw == "" || strings.ContainsRune(raw, 0) || strings.HasPrefix(raw, "/") || strings.HasPrefix(raw, "\\") {
		writeErr(w, http.StatusForbidden, "invalid or forbidden doc path")
		return
	}
	slashRaw := strings.ReplaceAll(raw, "\\", "/")
	for _, seg := range strings.Split(slashRaw, "/") {
		if seg == ".." || seg == ".git" {
			writeErr(w, http.StatusForbidden, "path traversal not allowed")
			return
		}
	}
	cleanSlash := strings.TrimPrefix(path.Clean(slashRaw), "./")
	if cleanSlash == "." || cleanSlash == "" || strings.HasPrefix(cleanSlash, "../") {
		writeErr(w, http.StatusForbidden, "invalid doc path")
		return
	}

	allowedPrefix := false
	for _, prefix := range []string{"assets/", "vault/", "kb/", "docs/", "contracts/", "runs/"} {
		if strings.HasPrefix(cleanSlash, prefix) {
			allowedPrefix = true
			break
		}
	}
	if !allowedPrefix {
		writeErr(w, http.StatusForbidden, "doc path outside allowlisted directories")
		return
	}

	ext := strings.ToLower(filepath.Ext(cleanSlash))
	switch ext {
	case ".md", ".sql", ".json", ".patch", ".diff", ".txt", ".yaml", ".yml", ".jsonl", ".log", ".csv":
	default:
		writeErr(w, http.StatusForbidden, "unsupported doc file extension")
		return
	}

	baseRoot := s.cfg.RepoRoot
	relPath := cleanSlash
	if strings.HasPrefix(cleanSlash, "runs/") {
		baseRoot = s.cfg.RunsDir
		relPath = strings.TrimPrefix(cleanSlash, "runs/")
	}
	if strings.TrimSpace(baseRoot) == "" || strings.TrimSpace(relPath) == "" {
		writeErr(w, http.StatusForbidden, "root directory unavailable")
		return
	}

	realRoot, err := filepath.EvalSymlinks(baseRoot)
	if err != nil {
		writeErr(w, http.StatusNotFound, "base directory not found")
		return
	}
	candidate := filepath.Join(baseRoot, filepath.FromSlash(relPath))
	realTarget, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		if os.IsNotExist(err) {
			writeErr(w, http.StatusNotFound, "doc not found")
			return
		}
		writeErr(w, http.StatusForbidden, "unresolvable doc path")
		return
	}
	relFromRoot, err := filepath.Rel(realRoot, realTarget)
	if err != nil || relFromRoot == ".." || strings.HasPrefix(relFromRoot, ".."+string(os.PathSeparator)) {
		writeErr(w, http.StatusForbidden, "symlink escape blocked")
		return
	}

	info, err := os.Stat(realTarget)
	if err != nil || !info.Mode().IsRegular() {
		writeErr(w, http.StatusNotFound, "doc is not a regular file")
		return
	}

	const maxDocBytes = 512 * 1024
	f, err := os.Open(realTarget)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "failed to open doc")
		return
	}
	defer func() { _ = f.Close() }()

	buf, err := io.ReadAll(io.LimitReader(f, maxDocBytes+1))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "failed to read doc")
		return
	}
	truncated := false
	if len(buf) > maxDocBytes {
		buf = buf[:maxDocBytes]
		truncated = true
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"path":       cleanSlash,
		"name":       filepath.Base(realTarget),
		"ext":        ext,
		"size_bytes": info.Size(),
		"truncated":  truncated,
		"content":    string(buf),
	})
}

func (s *server) resolveCatalogPath() string {
	livePath := filepath.Join(s.cfg.RunsDir, "catalog_live.json")
	staticPath := filepath.Join(s.cfg.RepoRoot, "assets", "catalog.json")
	liveInfo, liveErr := os.Stat(livePath)
	staticInfo, staticErr := os.Stat(staticPath)
	if liveErr == nil {
		if staticErr != nil || !liveInfo.ModTime().Before(staticInfo.ModTime()) {
			return livePath
		}
	}
	if staticErr == nil {
		return staticPath
	}
	return ""
}

func (s *server) handleAssets(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	catalogPath := s.resolveCatalogPath()
	var raw []byte
	var err error
	if catalogPath == "" {
		err = os.ErrNotExist
	} else {
		raw, err = os.ReadFile(catalogPath)
	}
	if errors.Is(err, os.ErrNotExist) {
		writeJSON(w, http.StatusOK, map[string]any{
			"ready":            false,
			"ui_presets":       []any{},
			"business_modules": []any{},
			"enforcers":        []any{},
			"vault_summary":    nil,
		})
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var payload map[string]any
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &payload); err != nil {
		writeErr(w, http.StatusInternalServerError, "invalid assets/catalog.json: "+err.Error())
		return
	}
	if payload == nil {
		payload = map[string]any{}
	}
	payload["ready"] = true
	if _, ok := payload["ui_presets"]; !ok {
		if refs, hasRefs := payload["ui_references"]; hasRefs {
			payload["ui_presets"] = refs
		}
	}
	if _, ok := payload["vault_summary"]; !ok {
		if sum, hasSum := payload["summary"]; hasSum {
			payload["vault_summary"] = sum
		}
	}
	if _, ok := payload["health_summary"]; !ok {
		if sumMap, ok := payload["summary"].(map[string]any); ok {
			if h, hasH := sumMap["health"]; hasH {
				payload["health_summary"] = h
			}
		}
	}
	for _, listKey := range []string{"ui_presets", "business_modules", "enforcers", "vault_cards"} {
		if _, ok := payload[listKey]; !ok {
			payload[listKey] = []any{}
		}
	}
	if _, ok := payload["vault_summary"]; !ok {
		payload["vault_summary"] = nil
	}
	writeJSON(w, http.StatusOK, payload)
}

func (s *server) handleNotify(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	latestPath := filepath.Join(s.cfg.RepoRoot, "notify", "latest.json")
	raw, err := os.ReadFile(latestPath)
	if errors.Is(err, os.ErrNotExist) {
		writeJSON(w, http.StatusOK, map[string]any{
			"has_report": false,
			"latest":     nil,
		})
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var parsed any
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &parsed); err != nil {
		writeErr(w, http.StatusInternalServerError, "invalid notify/latest.json: "+err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"has_report": true,
		"latest":     parsed,
	})
}

// BudgetSnapshot is returned by GET /api/v1/budget with honest run & cost accounting.
type BudgetSnapshot struct {
	Status               string   `json:"status"`
	SettledUSD           *float64 `json:"settled_usd"`
	ReservedUSD          float64  `json:"reserved_usd"`
	CacheSavedUSD        float64  `json:"cache_saved_usd"`
	PendingRuns          int      `json:"pending_runs"`
	RunsTotal            int      `json:"runs_total"`
	RunsToday            int      `json:"runs_today"`
	DeliveredRuns        int      `json:"delivered_runs"`
	CostPerSuccessUSD    *float64 `json:"cost_per_success_usd"`
	DailyCapUSD          float64  `json:"daily_cap_usd"`
	PricingCatalogLoaded bool     `json:"pricing_catalog_loaded"`
	UpdatedAt            string   `json:"updated_at"`
}

type modelPricing struct {
	InputPer1M       float64
	OutputPer1M      float64
	CachedInputPer1M float64
}

type budgetRunAcct struct {
	runID         string
	delivered     bool
	timestamp     string
	hasCost       bool
	settledUSD    float64
	reservedUSD   float64
	cacheSavedUSD float64
	model         string
	inputTokens   int64
	outputTokens  int64
	cachedTokens  int64
}

func (s *server) handleBudget(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}

	pricingLoaded, pricingModels, catalogDailyCap := loadPricingCatalog(filepath.Join(s.cfg.RepoRoot, "config", "pricing-catalog.json"))
	dailyCapUSD := loadHarnessDailyCap(filepath.Join(s.cfg.RepoRoot, "project-harness.json"))
	if dailyCapUSD <= 0 && catalogDailyCap > 0 {
		dailyCapUSD = catalogDailyCap
	}

	runsByID := make(map[string]*budgetRunAcct)
	mergeRun := func(id string) *budgetRunAcct {
		rec, ok := runsByID[id]
		if !ok {
			rec = &budgetRunAcct{runID: id}
			runsByID[id] = rec
		}
		return rec
	}

	// 1. Scan runs/dispatch/*/proof_bundle.json
	dispatchRoot := filepath.Join(s.cfg.RunsDir, "dispatch")
	if entries, err := os.ReadDir(dispatchRoot); err == nil {
		for _, entry := range entries {
			if !entry.IsDir() || !isSafeID(entry.Name()) {
				continue
			}
			raw, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "proof_bundle.json"))
			if err != nil {
				continue
			}
			var pb struct {
				RunID         string   `json:"run_id"`
				Passed        bool     `json:"passed"`
				CreatedAt     string   `json:"created_at"`
				CostUSD       *float64 `json:"cost_usd"`
				SettledUSD    *float64 `json:"settled_usd"`
				ReservedUSD   *float64 `json:"reserved_usd"`
				CacheSavedUSD *float64 `json:"cache_saved_usd"`
				Model         string   `json:"model"`
				Usage         *struct {
					Model         string   `json:"model"`
					InputTokens   int64    `json:"input_tokens"`
					OutputTokens  int64    `json:"output_tokens"`
					CachedTokens  int64    `json:"cached_tokens"`
					CostUSD       *float64 `json:"cost_usd"`
					SettledUSD    *float64 `json:"settled_usd"`
					ReservedUSD   *float64 `json:"reserved_usd"`
					CacheSavedUSD *float64 `json:"cache_saved_usd"`
				} `json:"usage"`
				Budget *struct {
					ModelID       string   `json:"model_id"`
					SettledUSD    *float64 `json:"settled_usd"`
					CacheSavedUSD float64  `json:"cache_saved_usd"`
					PricingStatus string   `json:"pricing_status"`
				} `json:"budget"`
			}
			if json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &pb) != nil {
				continue
			}
			runID := strings.TrimSpace(pb.RunID)
			if runID == "" {
				runID = entry.Name()
			}
			acc := mergeRun(runID)
			if pb.Passed {
				acc.delivered = true
			}
			if pb.CreatedAt != "" {
				acc.timestamp = pb.CreatedAt
			}
			if pb.Model != "" {
				acc.model = pb.Model
			}
			if pb.SettledUSD != nil {
				acc.hasCost = true
				acc.settledUSD = *pb.SettledUSD
			} else if pb.CostUSD != nil {
				acc.hasCost = true
				acc.settledUSD = *pb.CostUSD
			}
			if pb.ReservedUSD != nil {
				acc.reservedUSD = *pb.ReservedUSD
			}
			if pb.CacheSavedUSD != nil {
				acc.cacheSavedUSD = *pb.CacheSavedUSD
			}
			if pb.Usage != nil {
				if pb.Usage.Model != "" {
					acc.model = pb.Usage.Model
				}
				acc.inputTokens = pb.Usage.InputTokens
				acc.outputTokens = pb.Usage.OutputTokens
				acc.cachedTokens = pb.Usage.CachedTokens
				if !acc.hasCost && pb.Usage.SettledUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *pb.Usage.SettledUSD
				} else if !acc.hasCost && pb.Usage.CostUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *pb.Usage.CostUSD
				}
				if pb.Usage.ReservedUSD != nil && acc.reservedUSD == 0 {
					acc.reservedUSD = *pb.Usage.ReservedUSD
				}
				if pb.Usage.CacheSavedUSD != nil && acc.cacheSavedUSD == 0 {
					acc.cacheSavedUSD = *pb.Usage.CacheSavedUSD
				}
			}
			if pb.Budget != nil {
				if acc.model == "" && pb.Budget.ModelID != "" {
					acc.model = pb.Budget.ModelID
				}
				if !acc.hasCost && pb.Budget.SettledUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *pb.Budget.SettledUSD
				}
				if acc.cacheSavedUSD == 0 && pb.Budget.CacheSavedUSD > 0 {
					acc.cacheSavedUSD = pb.Budget.CacheSavedUSD
				}
			}
		}
	}

	// 2. Scan runs/evolution.jsonl
	if rawEvents, err := readTraceEvents(filepath.Join(s.cfg.RunsDir, "evolution.jsonl")); err == nil {
		for _, raw := range rawEvents {
			var ev struct {
				RunID         string   `json:"run_id"`
				Status        string   `json:"status"`
				RecordedAt    string   `json:"recorded_at"`
				CostUSD       *float64 `json:"cost_usd"`
				SettledUSD    *float64 `json:"settled_usd"`
				ReservedUSD   *float64 `json:"reserved_usd"`
				CacheSavedUSD *float64 `json:"cache_saved_usd"`
				Model         string   `json:"model"`
				Budget        *struct {
					ModelID       string   `json:"model_id"`
					SettledUSD    *float64 `json:"settled_usd"`
					CacheSavedUSD float64  `json:"cache_saved_usd"`
				} `json:"budget"`
			}
			if json.Unmarshal(raw, &ev) != nil || strings.TrimSpace(ev.RunID) == "" {
				continue
			}
			acc := mergeRun(strings.TrimSpace(ev.RunID))
			if strings.EqualFold(ev.Status, "delivered") {
				acc.delivered = true
			}
			if acc.timestamp == "" && ev.RecordedAt != "" {
				acc.timestamp = ev.RecordedAt
			}
			if acc.model == "" && ev.Model != "" {
				acc.model = ev.Model
			}
			if !acc.hasCost {
				if ev.SettledUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *ev.SettledUSD
				} else if ev.CostUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *ev.CostUSD
				}
			}
			if acc.reservedUSD == 0 && ev.ReservedUSD != nil {
				acc.reservedUSD = *ev.ReservedUSD
			}
			if acc.cacheSavedUSD == 0 && ev.CacheSavedUSD != nil {
				acc.cacheSavedUSD = *ev.CacheSavedUSD
			}
			if ev.Budget != nil {
				if acc.model == "" && ev.Budget.ModelID != "" {
					acc.model = ev.Budget.ModelID
				}
				if !acc.hasCost && ev.Budget.SettledUSD != nil {
					acc.hasCost = true
					acc.settledUSD = *ev.Budget.SettledUSD
				}
				if acc.cacheSavedUSD == 0 && ev.Budget.CacheSavedUSD > 0 {
					acc.cacheSavedUSD = ev.Budget.CacheSavedUSD
				}
			}
		}
	}

	nowUTC := time.Now().UTC()
	todayPrefix := nowUTC.Format("2006-01-02")

	var (
		runsTotal      = len(runsByID)
		runsToday      int
		deliveredRuns  int
		pendingRuns    int
		hasPricedRun   bool
		settledTotal   float64
		reservedTotal  float64
		cacheSavedSum  float64
	)

	for _, acc := range runsByID {
		if acc.delivered {
			deliveredRuns++
		}
		if isSameUTCDate(acc.timestamp, todayPrefix) {
			runsToday++
		}
		reservedTotal += acc.reservedUSD
		cacheSavedSum += acc.cacheSavedUSD

		if acc.hasCost {
			hasPricedRun = true
			settledTotal += acc.settledUSD
			continue
		}
		if pricingLoaded && acc.model != "" && (acc.inputTokens > 0 || acc.outputTokens > 0 || acc.cachedTokens > 0) {
			if p, ok := pricingModels[strings.ToLower(acc.model)]; ok {
				uncachedIn := acc.inputTokens - acc.cachedTokens
				if uncachedIn < 0 {
					uncachedIn = 0
				}
				cost := (float64(uncachedIn)/1e6)*p.InputPer1M +
					(float64(acc.cachedTokens)/1e6)*p.CachedInputPer1M +
					(float64(acc.outputTokens)/1e6)*p.OutputPer1M
				hasPricedRun = true
				settledTotal += cost
				if acc.cachedTokens > 0 && p.InputPer1M > p.CachedInputPer1M && acc.cacheSavedUSD == 0 {
					cacheSavedSum += (float64(acc.cachedTokens) / 1e6) * (p.InputPer1M - p.CachedInputPer1M)
				}
				continue
			}
		}
		pendingRuns++
	}

	var settledPtr *float64
	if runsTotal == 0 {
		zero := 0.0
		settledPtr = &zero
	} else if hasPricedRun {
		v := roundUSD(settledTotal)
		settledPtr = &v
	}

	var costPerSuccessPtr *float64
	if deliveredRuns > 0 && settledPtr != nil && pendingRuns == 0 {
		v := roundUSD(*settledPtr / float64(deliveredRuns))
		costPerSuccessPtr = &v
	}

	status := "ok"
	effectiveSpend := reservedTotal
	if settledPtr != nil {
		effectiveSpend += *settledPtr
	}
	if dailyCapUSD > 0 && effectiveSpend >= dailyCapUSD {
		status = "tripped"
	} else if dailyCapUSD > 0 && effectiveSpend >= 0.8*dailyCapUSD {
		status = "warn"
	} else if pendingRuns > 0 {
		status = "pending"
	}

	writeJSON(w, http.StatusOK, BudgetSnapshot{
		Status:               status,
		SettledUSD:           settledPtr,
		ReservedUSD:          roundUSD(reservedTotal),
		CacheSavedUSD:        roundUSD(cacheSavedSum),
		PendingRuns:          pendingRuns,
		RunsTotal:            runsTotal,
		RunsToday:            runsToday,
		DeliveredRuns:        deliveredRuns,
		CostPerSuccessUSD:    costPerSuccessPtr,
		DailyCapUSD:          roundUSD(dailyCapUSD),
		PricingCatalogLoaded: pricingLoaded,
		UpdatedAt:            nowUTC.Format(time.RFC3339),
	})
}

func loadPricingCatalog(path string) (bool, map[string]modelPricing, float64) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return false, nil, 0
	}
	var doc map[string]any
	if json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &doc) != nil || doc == nil {
		return false, nil, 0
	}
	models := make(map[string]modelPricing)
	if rawModels, ok := doc["models"].(map[string]any); ok {
		for name, entry := range rawModels {
			m, ok := entry.(map[string]any)
			if !ok {
				continue
			}
			inRate := firstFloat(m, "input_per_1m_usd", "input_usd_per_1m", "input_per_million_usd")
			outRate := firstFloat(m, "output_per_1m_usd", "output_usd_per_1m", "output_per_million_usd")
			cachedRate := firstFloat(m, "cached_input_per_1m_usd", "cache_read_per_1m_usd", "cached_per_1m_usd")
			if cachedRate == 0 && inRate > 0 {
				cachedRate = inRate
			}
			models[strings.ToLower(strings.TrimSpace(name))] = modelPricing{
				InputPer1M:       inRate,
				OutputPer1M:      outRate,
				CachedInputPer1M: cachedRate,
			}
		}
	}
	dailyCap := firstFloat(doc, "daily_cap_usd")
	return true, models, dailyCap
}

func loadHarnessDailyCap(path string) float64 {
	raw, err := os.ReadFile(path)
	if err != nil {
		return 0
	}
	var doc map[string]any
	if json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &doc) != nil || doc == nil {
		return 0
	}
	if v := firstFloat(doc, "daily_cap_usd"); v > 0 {
		return v
	}
	for _, key := range []string{"budget", "cost_budget", "limits"} {
		if sub, ok := doc[key].(map[string]any); ok {
			if v := firstFloat(sub, "daily_cap_usd"); v > 0 {
				return v
			}
		}
	}
	return 0
}

func firstFloat(m map[string]any, keys ...string) float64 {
	for _, k := range keys {
		if raw, ok := m[k]; ok {
			if v, ok := raw.(float64); ok && !math.IsNaN(v) && !math.IsInf(v, 0) {
				return v
			}
		}
	}
	return 0
}

func isSameUTCDate(ts, todayPrefix string) bool {
	ts = strings.TrimSpace(ts)
	if ts == "" {
		return false
	}
	if parsed, err := time.Parse(time.RFC3339, ts); err == nil {
		return parsed.UTC().Format("2006-01-02") == todayPrefix
	}
	return strings.HasPrefix(ts, todayPrefix)
}

func roundUSD(v float64) float64 {
	return math.Round(v*1e6) / 1e6
}
