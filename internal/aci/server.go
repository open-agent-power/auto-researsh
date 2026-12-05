package aci

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// ServerConfig configures the local loopback HTTP + MCP gateway consumed by stateless Python workers.
// Budget reservations/settlements and immutable events delegate strictly to the injected store.Store.
type ServerConfig struct {
	Gateway      *Gateway
	Store        store.Store
	StopGates    stopgates.Config
	ResetTracker *stopgates.ResetTracker
	BaseRef      string
}

// Server exposes ACI tools, hard stop gates, and store.Store ledger/event endpoints over loopback HTTP and MCP JSON-RPC 2.0.
type Server struct {
	mu           sync.RWMutex
	gateway      *Gateway
	store        store.Store
	stopGates    stopgates.Config
	resetTracker *stopgates.ResetTracker
	baseRef      string
	mux          *http.ServeMux
}

// NewServer builds an ACI HTTP + MCP server wired to the injected Gateway and store.Store.
func NewServer(cfg ServerConfig) (*Server, error) {
	if cfg.Gateway == nil {
		return nil, fmt.Errorf("aci gateway is required")
	}
	if cfg.Store == nil {
		return nil, fmt.Errorf("store.Store dependency is required")
	}
	tracker := cfg.ResetTracker
	if tracker == nil {
		tracker = stopgates.NewResetTracker(2)
	}
	baseRef := strings.TrimSpace(cfg.BaseRef)
	if baseRef == "" {
		baseRef = "HEAD"
	}
	sg := cfg.StopGates
	if len(sg.OwnedPaths) == 0 {
		sg.OwnedPaths = cfg.Gateway.PolicySnapshot().OwnedPaths
	}
	s := &Server{
		gateway:      cfg.Gateway,
		store:        cfg.Store,
		stopGates:    sg,
		resetTracker: tracker,
		baseRef:      baseRef,
		mux:          http.NewServeMux(),
	}
	s.registerRoutes()
	return s, nil
}

// Handler returns the underlying http.Handler for embedded or httptest usage.
func (s *Server) Handler() http.Handler {
	return s.mux
}

// StartLoopback binds a loopback TCP listener (default 127.0.0.1:0) and serves until ctx or Shutdown.
func (s *Server) StartLoopback(addr string) (string, func(context.Context) error, error) {
	if strings.TrimSpace(addr) == "" {
		addr = "127.0.0.1:0"
	}
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return "", nil, err
	}
	httpSrv := &http.Server{
		Handler:           s.mux,
		ReadHeaderTimeout: 10 * time.Second,
	}
	go func() {
		_ = httpSrv.Serve(ln)
	}()
	url := "http://" + ln.Addr().String()
	return url, httpSrv.Shutdown, nil
}

func (s *Server) registerRoutes() {
	s.mux.HandleFunc("/v1/health", s.handleHealth)
	s.mux.HandleFunc("/v1/policy", s.handlePolicy)
	s.mux.HandleFunc("/v1/tools/read_file", s.handleReadFile)
	s.mux.HandleFunc("/v1/tools/search_code", s.handleSearchCode)
	s.mux.HandleFunc("/v1/tools/apply_edit", s.handleApplyEdit)
	s.mux.HandleFunc("/v1/tools/run_shell", s.handleRunShell)
	s.mux.HandleFunc("/v1/stopgates/evaluate", s.handleStopGatesEvaluate)
	s.mux.HandleFunc("/v1/stopgates/record_failure", s.handleRecordFailure)
	s.mux.HandleFunc("/v1/stopgates/record_success", s.handleRecordSuccess)
	s.mux.HandleFunc("/v1/stopgates/hard_reset", s.handleHardReset)
	s.mux.HandleFunc("/v1/budget/reserve", s.handleBudgetReserve)
	s.mux.HandleFunc("/v1/budget/settle", s.handleBudgetSettle)
	s.mux.HandleFunc("/v1/budget/unknown_pending", s.handleBudgetUnknownPending)
	s.mux.HandleFunc("/v1/budget/summary", s.handleBudgetSummary)
	s.mux.HandleFunc("/v1/events", s.handleEvents)
	s.mux.HandleFunc("/mcp", s.handleMCP)
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(body)
}

func writeErr(w http.ResponseWriter, status int, code string, err error) {
	msg := code
	if err != nil {
		msg = err.Error()
	}
	writeJSON(w, status, map[string]any{
		"ok":    false,
		"code":  code,
		"error": msg,
	})
}

func classifyACIError(err error) (int, string) {
	switch {
	case errors.Is(err, ErrToolNotAllowed):
		return http.StatusForbidden, "tool_not_allowed"
	case errors.Is(err, ErrPathOutOfBounds):
		return http.StatusForbidden, "path_out_of_bounds"
	case errors.Is(err, ErrPathNotOwned):
		return http.StatusForbidden, "path_not_owned"
	case errors.Is(err, ErrCommandNotAllowed):
		return http.StatusForbidden, "command_not_allowed"
	case errors.Is(err, ErrTargetNotFound):
		return http.StatusUnprocessableEntity, "target_not_found"
	case errors.Is(err, ErrTargetAmbiguous):
		return http.StatusUnprocessableEntity, "target_ambiguous"
	default:
		return http.StatusBadRequest, "aci_error"
	}
}

func decodeJSONBody(r *http.Request, dst any) error {
	defer r.Body.Close()
	dec := json.NewDecoder(r.Body)
	return dec.Decode(dst)
}

func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	snap := s.gateway.PolicySnapshot()
	var tools []string
	for k, ok := range snap.AllowedTools {
		if ok {
			tools = append(tools, k)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":             true,
		"run_id":         snap.RunID,
		"workspace_root": snap.WorkspaceRoot,
		"allowed_tools":  tools,
		"owned_paths":    snap.OwnedPaths,
	})
}

type policyUpdateRequest struct {
	Stage               string          `json:"stage,omitempty"`
	AllowedTools        map[string]bool `json:"allowed_tools"`
	OwnedPaths          []string        `json:"owned_paths,omitempty"`
	AllowedCommands     []string        `json:"allowed_commands,omitempty"`
	CommandTimeoutMS    int64           `json:"command_timeout_ms,omitempty"`
	MaxReadLines        int             `json:"max_read_lines,omitempty"`
	MaxUnverifiedLines  *int            `json:"max_unverified_lines,omitempty"`
	ForbidTestWeakening *bool           `json:"forbid_test_weakening,omitempty"`
}

func (s *Server) handlePolicy(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		s.mu.RLock()
		sg := s.stopGates
		s.mu.RUnlock()
		writeJSON(w, http.StatusOK, map[string]any{
			"ok":         true,
			"policy":     s.gateway.PolicySnapshot(),
			"stop_gates": sg,
		})
	case http.MethodPost:
		var req policyUpdateRequest
		if err := decodeJSONBody(r, &req); err != nil {
			writeErr(w, http.StatusBadRequest, "invalid_json", err)
			return
		}
		cur := s.gateway.PolicySnapshot()
		if req.AllowedTools != nil {
			cur.AllowedTools = req.AllowedTools
		}
		if req.OwnedPaths != nil {
			cur.OwnedPaths = req.OwnedPaths
		}
		if req.AllowedCommands != nil {
			cur.AllowedCommands = req.AllowedCommands
		}
		if req.CommandTimeoutMS > 0 {
			cur.CommandTimeout = time.Duration(req.CommandTimeoutMS) * time.Millisecond
		}
		if req.MaxReadLines > 0 {
			cur.MaxReadLines = req.MaxReadLines
		}
		if err := s.gateway.UpdatePolicy(cur); err != nil {
			writeErr(w, http.StatusBadRequest, "policy_update_failed", err)
			return
		}
		s.mu.Lock()
		if req.OwnedPaths != nil {
			s.stopGates.OwnedPaths = append([]string(nil), req.OwnedPaths...)
		}
		if req.MaxUnverifiedLines != nil {
			s.stopGates.MaxUnverifiedLines = *req.MaxUnverifiedLines
		}
		if req.ForbidTestWeakening != nil {
			s.stopGates.AllowTestModifications = !*req.ForbidTestWeakening
		}
		sg := s.stopGates
		s.mu.Unlock()
		if req.Stage != "" {
			_, _ = s.store.AppendEvent(cur.RunID, "stage_entered", map[string]any{
				"stage":       req.Stage,
				"owned_paths": cur.OwnedPaths,
			})
		}
		writeJSON(w, http.StatusOK, map[string]any{
			"ok":         true,
			"policy":     s.gateway.PolicySnapshot(),
			"stop_gates": sg,
		})
	default:
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
	}
}

func (s *Server) handleReadFile(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		Path      string `json:"path"`
		StartLine int    `json:"start_line"`
		EndLine   int    `json:"end_line"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	res, err := s.gateway.ReadFile(req.Path, req.StartLine, req.EndLine)
	if err != nil {
		st, code := classifyACIError(err)
		writeErr(w, st, code, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "result": res})
}

func (s *Server) handleSearchCode(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		Pattern    string `json:"pattern"`
		SubPath    string `json:"sub_path"`
		MaxMatches int    `json:"max_matches"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	matches, err := s.gateway.SearchCode(req.Pattern, req.SubPath, req.MaxMatches)
	if err != nil {
		st, code := classifyACIError(err)
		writeErr(w, st, code, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "matches": matches})
}

func (s *Server) handleApplyEdit(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		Path        string `json:"path"`
		Target      string `json:"target"`
		Replacement string `json:"replacement"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	res, err := s.gateway.ApplyEdit(req.Path, req.Target, req.Replacement)
	if err != nil {
		st, code := classifyACIError(err)
		writeErr(w, st, code, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "result": res})
}

func (s *Server) handleRunShell(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		Argv []string `json:"argv"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	res, err := s.gateway.RunShell(r.Context(), req.Argv)
	if err != nil {
		st, code := classifyACIError(err)
		writeErr(w, st, code, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "result": res})
}

func (s *Server) handleStopGatesEvaluate(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		BaseRef string                 `json:"base_ref"`
		Changes []stopgates.FileChange `json:"changes"`
	}
	if r.ContentLength != 0 {
		if err := decodeJSONBody(r, &req); err != nil {
			writeErr(w, http.StatusBadRequest, "invalid_json", err)
			return
		}
	}
	s.mu.RLock()
	sg := s.stopGates
	baseRef := s.baseRef
	s.mu.RUnlock()
	if strings.TrimSpace(req.BaseRef) != "" {
		baseRef = req.BaseRef
	}
	snap := s.gateway.PolicySnapshot()
	changes := req.Changes
	if changes == nil {
		var err error
		changes, err = stopgates.InspectWorkspaceChanges(r.Context(), snap.WorkspaceRoot, baseRef)
		if err != nil {
			writeErr(w, http.StatusBadRequest, "inspect_diff_failed", err)
			return
		}
	}
	violations := stopgates.Evaluate(sg, changes, s.store, snap.RunID)
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":         len(violations) == 0,
		"violations": violations,
	})
}

func (s *Server) handleRecordFailure(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		Summary   string `json:"summary"`
		AutoReset bool   `json:"auto_reset"`
		BaseRef   string `json:"base_ref"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	s.mu.Lock()
	triggered := s.resetTracker.RecordFailure(req.Summary)
	baseRef := s.baseRef
	if strings.TrimSpace(req.BaseRef) != "" {
		baseRef = req.BaseRef
	}
	snap := s.gateway.PolicySnapshot()
	var receipt *stopgates.ResetReceipt
	if triggered && req.AutoReset {
		rec, err := s.resetTracker.ExecuteHardReset(r.Context(), snap.WorkspaceRoot, baseRef, snap.RunID, s.store)
		if err != nil {
			s.mu.Unlock()
			writeErr(w, http.StatusInternalServerError, "hard_reset_failed", err)
			return
		}
		receipt = &rec
	}
	consecutive := s.resetTracker.ConsecutiveFail
	totalResets := s.resetTracker.TotalResets
	s.mu.Unlock()

	writeJSON(w, http.StatusOK, map[string]any{
		"ok":                true,
		"reset_triggered":   triggered,
		"consecutive_fails": consecutive,
		"total_resets":      totalResets,
		"receipt":           receipt,
	})
}

func (s *Server) handleRecordSuccess(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	s.mu.Lock()
	s.resetTracker.RecordSuccess()
	s.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

func (s *Server) handleHardReset(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		BaseRef string `json:"base_ref"`
	}
	if r.ContentLength != 0 {
		if err := decodeJSONBody(r, &req); err != nil {
			writeErr(w, http.StatusBadRequest, "invalid_json", err)
			return
		}
	}
	s.mu.Lock()
	baseRef := s.baseRef
	if strings.TrimSpace(req.BaseRef) != "" {
		baseRef = req.BaseRef
	}
	snap := s.gateway.PolicySnapshot()
	rec, err := s.resetTracker.ExecuteHardReset(r.Context(), snap.WorkspaceRoot, baseRef, snap.RunID, s.store)
	s.mu.Unlock()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "hard_reset_failed", err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "receipt": rec})
}

func (s *Server) handleBudgetReserve(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		RunID        string  `json:"run_id"`
		RequestID    string  `json:"request_id"`
		EstimatedUSD float64 `json:"estimated_usd"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	if req.RunID == "" {
		req.RunID = s.gateway.PolicySnapshot().RunID
	}
	res, err := s.store.ReserveBudget(req.RunID, req.RequestID, req.EstimatedUSD)
	if err != nil {
		switch {
		case errors.Is(err, store.ErrDuplicateRequest):
			writeErr(w, http.StatusConflict, "duplicate_request_id", err)
		case errors.Is(err, store.ErrBudgetExceeded):
			writeErr(w, http.StatusPaymentRequired, "budget_exceeded", err)
		default:
			writeErr(w, http.StatusBadRequest, "reserve_failed", err)
		}
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "reservation": res})
}

func (s *Server) handleBudgetSettle(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		RequestID string  `json:"request_id"`
		ActualUSD float64 `json:"actual_usd"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	res, err := s.store.SettleBudget(req.RequestID, req.ActualUSD)
	if err != nil {
		switch {
		case errors.Is(err, store.ErrRequestNotFound):
			writeErr(w, http.StatusNotFound, "request_not_found", err)
		case errors.Is(err, store.ErrInvalidState):
			writeErr(w, http.StatusConflict, "invalid_state", err)
		default:
			writeErr(w, http.StatusBadRequest, "settle_failed", err)
		}
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "reservation": res})
}

func (s *Server) handleBudgetUnknownPending(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req struct {
		RequestID string `json:"request_id"`
		Reason    string `json:"reason"`
	}
	if err := decodeJSONBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid_json", err)
		return
	}
	res, err := s.store.MarkUnknownPending(req.RequestID, req.Reason)
	if err != nil {
		switch {
		case errors.Is(err, store.ErrRequestNotFound):
			writeErr(w, http.StatusNotFound, "request_not_found", err)
		case errors.Is(err, store.ErrInvalidState):
			writeErr(w, http.StatusConflict, "invalid_state", err)
		default:
			writeErr(w, http.StatusBadRequest, "unknown_pending_failed", err)
		}
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "reservation": res})
}

func (s *Server) handleBudgetSummary(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":      true,
		"summary": s.store.BudgetSummary(),
	})
}

func (s *Server) handleEvents(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		runID := r.URL.Query().Get("run_id")
		events, err := s.store.ListEvents(runID)
		if err != nil {
			writeErr(w, http.StatusInternalServerError, "list_events_failed", err)
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "events": events})
	case http.MethodPost:
		var req struct {
			RunID   string         `json:"run_id"`
			Type    string         `json:"type"`
			Payload map[string]any `json:"payload"`
		}
		if err := decodeJSONBody(r, &req); err != nil {
			writeErr(w, http.StatusBadRequest, "invalid_json", err)
			return
		}
		if req.RunID == "" {
			req.RunID = s.gateway.PolicySnapshot().RunID
		}
		if strings.TrimSpace(req.Type) == "" {
			writeErr(w, http.StatusBadRequest, "missing_event_type", fmt.Errorf("type is required"))
			return
		}
		ev, err := s.store.AppendEvent(req.RunID, req.Type, req.Payload)
		if err != nil {
			writeErr(w, http.StatusInternalServerError, "append_event_failed", err)
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "event": ev})
	default:
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
	}
}

// --- MCP JSON-RPC 2.0 Transport (/mcp) ---

type jsonRPCRequest struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      any             `json:"id"`
	Method  string          `json:"method"`
	Params  json.RawMessage `json:"params,omitempty"`
}

func writeRPCResult(w http.ResponseWriter, id any, result any) {
	writeJSON(w, http.StatusOK, map[string]any{
		"jsonrpc": "2.0",
		"id":      id,
		"result":  result,
	})
}

func writeRPCError(w http.ResponseWriter, id any, code int, message string) {
	writeJSON(w, http.StatusOK, map[string]any{
		"jsonrpc": "2.0",
		"id":      id,
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}

func (s *Server) handleMCP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, http.StatusMethodNotAllowed, "method_not_allowed", nil)
		return
	}
	var req jsonRPCRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeRPCError(w, nil, -32700, "parse error: "+err.Error())
		return
	}
	if req.JSONRPC != "2.0" {
		writeRPCError(w, req.ID, -32600, "invalid Request: jsonrpc must be 2.0")
		return
	}

	switch req.Method {
	case "initialize":
		writeRPCResult(w, req.ID, map[string]any{
			"protocolVersion": "2024-11-05",
			"capabilities": map[string]any{
				"tools": map[string]any{"listChanged": true},
			},
			"serverInfo": map[string]any{
				"name":    "auto-research-aci",
				"version": "0.2.0",
			},
		})
	case "notifications/initialized":
		w.WriteHeader(http.StatusAccepted)
	case "tools/list":
		writeRPCResult(w, req.ID, map[string]any{
			"tools": s.activeMCPTools(),
		})
	case "tools/call":
		var call struct {
			Name      string          `json:"name"`
			Arguments json.RawMessage `json:"arguments"`
		}
		if err := json.Unmarshal(req.Params, &call); err != nil {
			writeRPCError(w, req.ID, -32602, "invalid params: "+err.Error())
			return
		}
		payload, isErr := s.dispatchMCPTool(r.Context(), call.Name, call.Arguments)
		rawText, _ := json.Marshal(payload)
		writeRPCResult(w, req.ID, map[string]any{
			"content": []map[string]any{
				{"type": "text", "text": string(rawText)},
			},
			"isError": isErr,
		})
	default:
		writeRPCError(w, req.ID, -32601, "method not found: "+req.Method)
	}
}

func (s *Server) activeMCPTools() []map[string]any {
	snap := s.gateway.PolicySnapshot()
	all := []struct {
		name   string
		desc   string
		schema map[string]any
	}{
		{
			name: ToolReadFile,
			desc: "Read a bounded 1-indexed line window from a workspace file.",
			schema: map[string]any{
				"type": "object",
				"properties": map[string]any{
					"path":       map[string]any{"type": "string"},
					"start_line": map[string]any{"type": "integer", "minimum": 1},
					"end_line":   map[string]any{"type": "integer", "minimum": 1},
				},
				"required": []string{"path"},
			},
		},
		{
			name: ToolSearchCode,
			desc: "Search UTF-8 workspace files using a regular expression.",
			schema: map[string]any{
				"type": "object",
				"properties": map[string]any{
					"pattern":     map[string]any{"type": "string"},
					"sub_path":    map[string]any{"type": "string"},
					"max_matches": map[string]any{"type": "integer", "minimum": 1},
				},
				"required": []string{"pattern"},
			},
		},
		{
			name: ToolApplyEdit,
			desc: "Replace a unique exact target snippet inside an owned_paths file and run syntax diagnostics.",
			schema: map[string]any{
				"type": "object",
				"properties": map[string]any{
					"path":        map[string]any{"type": "string"},
					"target":      map[string]any{"type": "string"},
					"replacement": map[string]any{"type": "string"},
				},
				"required": []string{"path", "target", "replacement"},
			},
		},
		{
			name: ToolRunShell,
			desc: "Execute an allowlisted argv command inside the workspace root (never via shell).",
			schema: map[string]any{
				"type": "object",
				"properties": map[string]any{
					"argv": map[string]any{
						"type":  "array",
						"items": map[string]any{"type": "string"},
					},
				},
				"required": []string{"argv"},
			},
		},
	}

	var out []map[string]any
	for _, t := range all {
		if snap.AllowedTools[t.name] {
			out = append(out, map[string]any{
				"name":        t.name,
				"description": t.desc,
				"inputSchema": t.schema,
			})
		}
	}
	return out
}

func (s *Server) dispatchMCPTool(ctx context.Context, name string, rawArgs json.RawMessage) (any, bool) {
	switch name {
	case ToolReadFile:
		var a struct {
			Path      string `json:"path"`
			StartLine int    `json:"start_line"`
			EndLine   int    `json:"end_line"`
		}
		if err := json.Unmarshal(rawArgs, &a); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		res, err := s.gateway.ReadFile(a.Path, a.StartLine, a.EndLine)
		if err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return res, false
	case ToolSearchCode:
		var a struct {
			Pattern    string `json:"pattern"`
			SubPath    string `json:"sub_path"`
			MaxMatches int    `json:"max_matches"`
		}
		if err := json.Unmarshal(rawArgs, &a); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		matches, err := s.gateway.SearchCode(a.Pattern, a.SubPath, a.MaxMatches)
		if err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return map[string]any{"matches": matches}, false
	case ToolApplyEdit:
		var a struct {
			Path        string `json:"path"`
			Target      string `json:"target"`
			Replacement string `json:"replacement"`
		}
		if err := json.Unmarshal(rawArgs, &a); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		res, err := s.gateway.ApplyEdit(a.Path, a.Target, a.Replacement)
		if err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return res, false
	case ToolRunShell:
		var a struct {
			Argv []string `json:"argv"`
		}
		if err := json.Unmarshal(rawArgs, &a); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		res, err := s.gateway.RunShell(ctx, a.Argv)
		if err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return res, res.ExitCode != 0
	default:
		return map[string]any{"error": fmt.Sprintf("unknown tool %q", name)}, true
	}
}
