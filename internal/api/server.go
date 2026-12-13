// Package api provides a lightweight read/approve HTTP + SSE server for the R3
// human-in-the-loop decision console (trace replay, 4D Pareto verdicts, Mode-B OKS).
package api

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/gate"
	"github.com/open-agent-power/auto-research-agentarts/internal/judge"
	"github.com/open-agent-power/auto-research-agentarts/internal/oks"
	"github.com/open-agent-power/auto-research-agentarts/internal/sweflow"
)

// Config configures local artifact roots served by the R3 HTTP/SSE console backend.
type Config struct {
	RunsDir string
	KBDir   string
	WebDir  string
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

	s := &server{cfg: cfg}
	mux := http.NewServeMux()
	mux.HandleFunc("/api/v1/health", s.handleHealth)
	mux.HandleFunc("/api/v1/runs", s.handleRuns)
	mux.HandleFunc("/api/v1/runs/", s.handleRunSubroute)
	mux.HandleFunc("/api/v1/verdicts", s.handleVerdicts)
	mux.HandleFunc("/api/v1/dispatch", s.handleDispatch)
	mux.HandleFunc("/api/v1/evolution", s.handleEvolution)
	mux.HandleFunc("/api/v1/oks/drafts", s.handleOKSDrafts)
	mux.HandleFunc("/api/v1/oks/wiki", s.handleOKSWiki)
	mux.HandleFunc("/api/v1/oks/promote", s.handleOKSPromote)
	mux.HandleFunc("/api/v1/oks/deprecate", s.handleOKSDeprecate)
	if strings.TrimSpace(cfg.WebDir) != "" {
		mux.HandleFunc("/", s.handleStaticWeb)
	}
	return mux
}

type server struct {
	cfg Config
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
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	rest := strings.TrimPrefix(r.URL.Path, "/api/v1/runs/")
	parts := strings.Split(strings.Trim(rest, "/"), "/")
	if len(parts) != 2 || parts[1] != "events" || !isSafeID(parts[0]) {
		writeErr(w, http.StatusBadRequest, "expected /api/v1/runs/{run_id}/events with safe run_id")
		return
	}
	runID := parts[0]

	_, dirByID, err := scanRunBundles(s.cfg.RunsDir)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	runDir, ok := dirByID[runID]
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
			fmt.Fprintf(w, "event: trace\ndata: %s\n\n", string(rawLine))
			if hasFlush {
				flusher.Flush()
			}
		}
		fmt.Fprintf(w, "event: done\ndata: {\"run_id\":%q,\"count\":%d}\n\n", runID, len(events))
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
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(raw)
}

type dispatchRecord struct {
	Plan  sweflow.DispatchPlan `json:"plan"`
	Proof *sweflow.ProofBundle `json:"proof,omitempty"`
}

func (s *server) handleDispatch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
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
		rec := dispatchRecord{Plan: plan}
		if rawProof, err := os.ReadFile(filepath.Join(dispatchRoot, entry.Name(), "proof_bundle.json")); err == nil {
			var proof sweflow.ProofBundle
			if json.Unmarshal(bytes.TrimPrefix(rawProof, []byte{0xef, 0xbb, 0xbf}), &proof) == nil {
				rec.Proof = &proof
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
