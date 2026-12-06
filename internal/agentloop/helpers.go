package agentloop

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

func appendUnique(items []string, val string) []string {
	val = strings.TrimSpace(val)
	if val == "" {
		return items
	}
	for _, existing := range items {
		if strings.EqualFold(existing, val) {
			return items
		}
	}
	return append(items, val)
}

func sortedEnabledTools(m map[string]bool) []string {
	var out []string
	for k, ok := range m {
		if ok {
			out = append(out, k)
		}
	}
	sort.Strings(out)
	return out
}

func filterToolSchemas(allowed map[string]bool) []map[string]any {
	var out []map[string]any
	for _, item := range FrozenACIToolDefinitions() {
		fn, _ := item["function"].(map[string]any)
		name, _ := fn["name"].(string)
		if allowed[name] || (name == ToolFinishTask && allowed[aci.ToolApplyEdit]) {
			out = append(out, item)
		}
	}
	return out
}

// extractToolCalls supports native OpenAI `tool_calls` as well as Qwen/Hermes XML/fenced/raw
// JSON fallbacks (`{"name": ..., "arguments": ...}` and `{"tool": ..., "args": ...}`).
func extractToolCalls(msg ChatMessage) []ToolCall {
	if len(msg.ToolCalls) > 0 {
		return msg.ToolCalls
	}
	trimmed := strings.TrimSpace(msg.Content)
	if trimmed == "" {
		return nil
	}

	candidates := collectToolCallSnippets(trimmed)
	var out []ToolCall
	for _, snippet := range candidates {
		dec := json.NewDecoder(strings.NewReader(snippet))
		for {
			var obj map[string]json.RawMessage
			if err := dec.Decode(&obj); err != nil {
				break
			}
			tc, ok := parseFallbackToolObject(obj, len(out)+1)
			if ok {
				out = append(out, tc)
			}
		}
	}
	return out
}

func collectToolCallSnippets(text string) []string {
	var snippets []string
	// 1. Extract <tool_call>...</tool_call> blocks emitted by Qwen/Hermes models.
	rest := text
	for {
		start := strings.Index(rest, "<tool_call>")
		if start < 0 {
			break
		}
		afterStart := rest[start+len("<tool_call>"):]
		end := strings.Index(afterStart, "</tool_call>")
		if end < 0 {
			inner := strings.TrimSpace(afterStart)
			if inner != "" {
				snippets = append(snippets, unwrapMarkdownFence(inner))
			}
			break
		}
		inner := strings.TrimSpace(afterStart[:end])
		if inner != "" {
			snippets = append(snippets, unwrapMarkdownFence(inner))
		}
		rest = afterStart[end+len("</tool_call>"):]
	}
	if len(snippets) > 0 {
		return snippets
	}

	// 2. Strip <think>...</think> blocks emitted by Qwen3/DeepSeek-R1-Distill reasoning models
	// so braces inside chain-of-thought never shadow the actual JSON tool call payload.
	cleaned := stripThinkBlocks(text)
	unwrapped := unwrapMarkdownFence(cleaned)
	if idx := strings.Index(unwrapped, "{"); idx >= 0 {
		return []string{unwrapped[idx:]}
	}
	return nil
}

func stripThinkBlocks(s string) string {
	for {
		start := strings.Index(s, "<think>")
		if start < 0 {
			return strings.TrimSpace(s)
		}
		after := s[start+len("<think>"):]
		end := strings.Index(after, "</think>")
		if end < 0 {
			// Unclosed <think>: keep text before <think> only.
			return strings.TrimSpace(s[:start])
		}
		s = s[:start] + after[end+len("</think>"):]
	}
}

func unwrapMarkdownFence(s string) string {
	s = strings.TrimSpace(s)
	if !strings.HasPrefix(s, "```") {
		return s
	}
	lines := strings.Split(s, "\n")
	if len(lines) < 2 {
		return s
	}
	endIdx := len(lines)
	for i := 1; i < len(lines); i++ {
		if strings.HasPrefix(strings.TrimSpace(lines[i]), "```") {
			endIdx = i
			break
		}
	}
	return strings.TrimSpace(strings.Join(lines[1:endIdx], "\n"))
}

func parseFallbackToolObject(obj map[string]json.RawMessage, index int) (ToolCall, bool) {
	if obj == nil {
		return ToolCall{}, false
	}
	name := decodeStringField(obj["name"])
	rawArgs := obj["arguments"]
	if name == "" {
		name = decodeStringField(obj["tool"])
		rawArgs = obj["args"]
	}
	if name == "" {
		return ToolCall{}, false
	}
	return ToolCall{
		ID:   fmt.Sprintf("call-json-%d", index),
		Type: "function",
		Function: ToolFunctionCall{
			Name:      name,
			Arguments: normalizeRawToolArgs(rawArgs),
		},
	}, true
}

func decodeStringField(raw json.RawMessage) string {
	if len(raw) == 0 {
		return ""
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return ""
	}
	return strings.TrimSpace(s)
}

func normalizeRawToolArgs(raw json.RawMessage) string {
	trimmed := strings.TrimSpace(string(raw))
	if trimmed == "" || trimmed == "null" {
		return "{}"
	}
	if strings.HasPrefix(trimmed, "\"") {
		var nested string
		if err := json.Unmarshal(raw, &nested); err == nil {
			nested = strings.TrimSpace(nested)
			if nested == "" {
				return "{}"
			}
			return nested
		}
	}
	return trimmed
}

func parseToolArgumentsJSON(toolName, raw string) (map[string]any, error) {
	trimmed := strings.TrimSpace(unwrapMarkdownFence(raw))
	if trimmed == "" || trimmed == "null" {
		return map[string]any{}, nil
	}
	var args map[string]any
	if err := json.Unmarshal([]byte(trimmed), &args); err == nil {
		if args == nil {
			args = map[string]any{}
		}
		return args, nil
	} else {
		repaired := stripTrailingJSONCommas(trimmed)
		if repaired != trimmed {
			if err2 := json.Unmarshal([]byte(repaired), &args); err2 == nil {
				if args == nil {
					args = map[string]any{}
				}
				return args, nil
			}
		}
		return nil, fmt.Errorf("invalid JSON arguments for tool %q (%v); emit valid RFC8259 JSON matching the tool schema", toolName, err)
	}
}

// stripTrailingJSONCommas removes harmless trailing commas before `}` or `]` outside JSON string literals.
func stripTrailingJSONCommas(s string) string {
	var b strings.Builder
	b.Grow(len(s))
	inString := false
	escaped := false
	for i := 0; i < len(s); i++ {
		ch := s[i]
		if inString {
			b.WriteByte(ch)
			if escaped {
				escaped = false
			} else if ch == '\\' {
				escaped = true
			} else if ch == '"' {
				inString = false
			}
			continue
		}
		if ch == '"' {
			inString = true
			b.WriteByte(ch)
			continue
		}
		if ch == ',' {
			j := i + 1
			for j < len(s) && (s[j] == ' ' || s[j] == '\t' || s[j] == '\n' || s[j] == '\r') {
				j++
			}
			if j < len(s) && (s[j] == '}' || s[j] == ']') {
				continue
			}
		}
		b.WriteByte(ch)
	}
	return b.String()
}

func executeACIToolCall(
	ctx context.Context,
	gw *aci.Gateway,
	wsRoot string,
	cfg RunConfig,
	sgCfg stopgates.Config,
	resetTracker *stopgates.ResetTracker,
	tc ToolCall,
	stopOnGreenPublicTest bool,
) (toolOutput string, sgReason string, didHardReset bool, autoReadyForVerify bool, toolHadError bool) {
	args, argErr := parseToolArgumentsJSON(tc.Function.Name, tc.Function.Arguments)
	if argErr != nil {
		return jsonError(argErr), "", false, false, true
	}

	switch tc.Function.Name {
	case aci.ToolReadFile:
		path, _ := args["path"].(string)
		startLine := intArg(args["start_line"], 1)
		endLine := intArg(args["end_line"], 200)
		res, err := gw.ReadFile(path, startLine, endLine)
		if err != nil {
			return jsonError(err), "", false, false, true
		}
		return mustJSON(res), "", false, false, false

	case aci.ToolSearchCode:
		pattern, _ := args["pattern"].(string)
		subPath, _ := args["sub_path"].(string)
		maxMatches := intArg(args["max_matches"], 50)
		res, err := gw.SearchCode(pattern, subPath, maxMatches)
		if err != nil {
			return jsonError(err), "", false, false, true
		}
		return mustJSON(map[string]any{"matches": res}), "", false, false, false

	case aci.ToolApplyEdit:
		path, _ := args["path"].(string)
		target, _ := args["target"].(string)
		replacement, _ := args["replacement"].(string)
		ed, err := gw.ApplyEdit(path, target, replacement)
		if err != nil {
			if strings.Contains(err.Error(), aci.ErrPathNotOwned.Error()) {
				sgReason = err.Error()
				if cfg.Store != nil {
					_, _ = cfg.Store.AppendEvent(cfg.Task.RunID, "stop_gate_blocked", map[string]any{
						"gate":   stopgates.GateOwnedPathsOnly,
						"path":   path,
						"reason": err.Error(),
					})
				}
			}
			return jsonError(err), sgReason, false, false, true
		}

		// Audit workspace diff immediately against SG1/SG2/SG3.
		changes, diffErr := stopgates.InspectWorkspaceChanges(ctx, wsRoot, cfg.Task.BaseCommit)
		if diffErr == nil {
			violations := stopgates.Evaluate(sgCfg, changes, cfg.Store, cfg.Task.RunID)
			if len(violations) > 0 {
				sgReason = fmt.Sprintf("%s: %s", violations[0].Gate, violations[0].Detail)
				if resetTracker.RecordFailure("stop_gate_blocked: " + sgReason) {
					_, _ = resetTracker.ExecuteHardReset(ctx, wsRoot, cfg.Task.BaseCommit, cfg.Task.RunID, cfg.Store)
					return jsonError(fmt.Errorf("stop gate triggered HARD_RESET: %s", sgReason)), sgReason, true, false, true
				}
				return mustJSON(map[string]any{
					"edit":       ed,
					"violations": violations,
					"error":      "stop_gate_blocked: " + sgReason,
				}), sgReason, false, false, true
			}
		}
		return mustJSON(ed), "", false, false, false

	case aci.ToolRunShell:
		argv := strSliceArg(args["argv"])
		sh, err := gw.RunShell(ctx, argv)
		if err != nil {
			return jsonError(err), "", false, false, true
		}
		if sh.ExitCode == 0 {
			if changes, chErr := stopgates.InspectWorkspaceChanges(ctx, wsRoot, cfg.Task.BaseCommit); chErr == nil && len(changes) > 0 {
				autoStop := stopOnGreenPublicTest && matchesPublicTestCmd(argv, cfg.Task.PublicTestCmd)
				return mustJSON(map[string]any{
					"result": sh,
					"hint":   "Command succeeded (exit_code=0) with active workspace edits. Call finish_task now if all bug requirements and edge cases are verified.",
				}), "", false, autoStop, false
			}
		}
		return mustJSON(sh), "", false, false, false

	default:
		return jsonError(fmt.Errorf("unknown tool %q", tc.Function.Name)), "", false, false, true
	}
}

func matchesPublicTestCmd(argv, publicTestCmd []string) bool {
	if len(argv) == 0 || len(publicTestCmd) == 0 {
		return false
	}
	if len(argv) != len(publicTestCmd) {
		return false
	}
	// Allow python / python3 / full-path python equivalence on argv[0], require exact flags/targets on remaining args.
	binA := strings.TrimSuffix(strings.ToLower(filepath.Base(argv[0])), ".exe")
	binB := strings.TrimSuffix(strings.ToLower(filepath.Base(publicTestCmd[0])), ".exe")
	isPy := func(s string) bool { return s == "python" || s == "python3" }
	if binA != binB && !(isPy(binA) && isPy(binB)) {
		return false
	}
	for i := 1; i < len(argv); i++ {
		if argv[i] != publicTestCmd[i] {
			return false
		}
	}
	return true
}

func verifyWorkspaceCandidate(
	ctx context.Context,
	gw *aci.Gateway,
	execBackend contracts.WorkspaceExecutor,
	wsRoot string,
	cfg RunConfig,
	sgCfg stopgates.Config,
	resetTracker *stopgates.ResetTracker,
	res *RunResult,
) (ok bool, detail string, stopGateBlocked bool) {
	changes, err := stopgates.InspectWorkspaceChanges(ctx, wsRoot, cfg.Task.BaseCommit)
	if err != nil {
		return false, fmt.Sprintf("inspect workspace changes: %v", err), false
	}
	if len(changes) == 0 {
		return false, "no workspace changes produced yet", false
	}
	violations := stopgates.Evaluate(sgCfg, changes, cfg.Store, cfg.Task.RunID)
	if len(violations) > 0 {
		msg := fmt.Sprintf("%s: %s", violations[0].Gate, violations[0].Detail)
		if resetTracker.RecordFailure("stop_gate_blocked: " + msg) {
			_, _ = resetTracker.ExecuteHardReset(ctx, wsRoot, cfg.Task.BaseCommit, cfg.Task.RunID, cfg.Store)
		}
		return false, msg, true
	}

	if len(cfg.Task.PublicTestCmd) > 0 {
		shRes, shErr := gw.RunShell(ctx, cfg.Task.PublicTestCmd)
		if shErr != nil {
			return false, fmt.Sprintf("public_test_cmd blocked: %v", shErr), false
		}
		if shRes.ExitCode != 0 {
			res.RepairRounds++
			if cfg.Store != nil {
				_, _ = cfg.Store.AppendEvent(cfg.Task.RunID, "repair_round", map[string]any{
					"exit_code": shRes.ExitCode,
					"round":     res.RepairRounds,
				})
			}
			failNote := fmt.Sprintf("public tests exited %d: %s", shRes.ExitCode, trimSummary(shRes.Stderr+"\n"+shRes.Stdout, 300))
			if resetTracker.RecordFailure(failNote) {
				_, _ = resetTracker.ExecuteHardReset(ctx, wsRoot, cfg.Task.BaseCommit, cfg.Task.RunID, cfg.Store)
			}
			return false, failNote, false
		}
	}

	resetTracker.RecordSuccess()
	return true, "verified", false
}

func evaluateRunAttribution(ctx context.Context, cfg RunConfig, res *RunResult, specOut *SpecCompilationResult) domain.TrialAttribution {
	passed := res.TerminalStatus == TerminalCompleted
	infraErr := res.TerminalStatus == TerminalInfraError || res.TerminalStatus == TerminalBudgetExceeded
	intentMismatch := res.TerminalStatus == TerminalAwaitingHumanSignal
	humanCalibrated := false
	if specOut != nil {
		humanCalibrated = specOut.HumanCalibrated
		if !passed && specOut.DeltaSpec != nil && len(specOut.DeltaSpec.OpenAmbiguities) > 0 {
			intentMismatch = true
		}
	}

	reworkRounds := res.RepairRounds + res.HardResets
	hitRate := 0.0
	if passed {
		hitRate = math.Max(0.2, 1.0-0.2*float64(res.RepairRounds)-0.3*float64(res.HardResets))
		hitRate = math.Round(hitRate*1000) / 1000
	}

	req := domain.EvalRequest{
		RunID:               res.RunID,
		TaskID:              cfg.Task.TaskID,
		RecipeID:            cfg.ResolvedRecipe.RecipeID,
		Passed:              passed,
		FallbackTriggered:   res.FallbackTriggered,
		FallbackModel:       res.FallbackModel,
		InfraError:          infraErr,
		ToolErrorCount:      res.ToolErrors,
		IntentMismatch:      intentMismatch,
		ClarificationRounds: res.ClarificationRounds,
		ReworkRounds:        reworkRounds,
		IntentHitRate:       hitRate,
		HumanCalibrated:     humanCalibrated,
	}

	if cfg.DomainPack != nil && cfg.DomainPack.Evaluator() != nil {
		evalCtx := ctx
		if evalCtx == nil || evalCtx.Err() != nil {
			evalCtx = context.Background()
		}
		if outcome, err := cfg.DomainPack.Evaluator().Evaluate(evalCtx, req); err == nil {
			res.FailureCategory = outcome.Attribution.FailureCategory
			res.ValidForFormalComparison = outcome.Attribution.ValidForFormalComparison()
			return outcome.Attribution
		}
	}

	// Domain-agnostic fallback attribution when no DomainPack plugin is injected.
	var cat domain.FailureCategory
	switch {
	case req.Passed:
		cat = domain.FailureNone
	case req.InfraError:
		cat = domain.FailureInfraNoise
	case req.IntentMismatch:
		cat = domain.FailureIntentGap
	case req.ToolErrorCount > 0 || res.TerminalStatus == TerminalStopGateBlocked:
		cat = domain.FailureToolFriction
	default:
		cat = domain.FailureModelReasoning
	}
	friction := &domain.FrictionRecord{
		RunID:               req.RunID,
		TaskID:              req.TaskID,
		ClarificationRounds: req.ClarificationRounds,
		ReworkRounds:        req.ReworkRounds,
		IntentHitRate:       req.IntentHitRate,
		HumanCalibrated:     req.HumanCalibrated,
	}
	attr := domain.TrialAttribution{
		RunID:             req.RunID,
		TaskID:            req.TaskID,
		RecipeID:          req.RecipeID,
		Passed:            req.Passed,
		FallbackTriggered: req.FallbackTriggered,
		FallbackModel:     strings.TrimSpace(req.FallbackModel),
		FailureCategory:   cat,
		Friction:          friction,
	}
	res.FailureCategory = attr.FailureCategory
	res.ValidForFormalComparison = attr.ValidForFormalComparison()
	return attr
}

func appendTerminalEvent(st store.Store, runID string, res *RunResult) error {
	if st == nil {
		return nil
	}
	payload := map[string]any{
		"terminal_status":             res.TerminalStatus,
		"reason":                      res.TerminalReason,
		"resolved_recipe_sha256":      res.ResolvedRecipeSHA256,
		"static_prefix_sha256":        res.StaticPrefixSHA256,
		"steps_executed":              res.StepsExecuted,
		"repair_rounds":               res.RepairRounds,
		"hard_resets":                 res.HardResets,
		"tool_errors":                 res.ToolErrors,
		"clarification_rounds":        res.ClarificationRounds,
		"fallback_triggered":          res.FallbackTriggered,
		"valid_for_formal_comparison": res.ValidForFormalComparison,
	}
	if res.FallbackModel != "" {
		payload["fallback_model"] = res.FallbackModel
	}
	if res.FailureCategory != "" {
		payload["failure_category"] = string(res.FailureCategory)
	}
	if res.DeltaSpecVersion > 0 {
		payload["delta_spec_version"] = res.DeltaSpecVersion
	}
	if res.PatchSHA256 != "" {
		payload["patch_sha256"] = res.PatchSHA256
	}
	_, err := st.AppendEvent(runID, "agent_exit", payload)
	return err
}

func finalizeBundle(absRunDir string, cfg RunConfig, res *RunResult, patchBytes []byte, attr domain.TrialAttribution) error {
	if len(patchBytes) > 0 {
		if err := os.WriteFile(filepath.Join(absRunDir, "solution.patch"), patchBytes, 0o644); err != nil {
			return err
		}
	}
	if attr.Friction != nil {
		if err := writeIndentedJSON(filepath.Join(absRunDir, "friction.json"), attr.Friction); err != nil {
			return err
		}
	}
	if err := writeIndentedJSON(filepath.Join(absRunDir, "attribution.json"), attr); err != nil {
		return err
	}
	if err := exportTraceJSONL(filepath.Join(absRunDir, "trace.jsonl"), cfg.Store, res); err != nil {
		return err
	}

	repoSHA := strings.TrimSpace(cfg.RepoCommitSHA)
	if len(repoSHA) != 40 {
		repoSHA = "0000000000000000000000000000000000000000"
	}
	oksRef := strings.TrimSpace(cfg.OKSSnapshotRef)
	if oksRef == "" {
		oksRef = "git:" + repoSHA
	}
	modelSnap := strings.TrimSpace(cfg.ModelSnapshotID)
	if modelSnap == "" {
		modelSnap = cfg.ResolvedRecipe.RecipeID + "-default"
	}
	isoMode := strings.TrimSpace(cfg.IsolationMode)
	if isoMode == "" {
		isoMode = "subprocess_worktree"
	}

	reconcileStatus := "settled"
	if cfg.Store != nil {
		if cfg.Store.BudgetSummary().FrozenUnknownUSD > 0 {
			reconcileStatus = "unknown_pending_frozen"
		}
	}

	lineage := map[string]any{
		"schema_version":              "auto-research.lineage-receipt/v0.4",
		"run_id":                      res.RunID,
		"idempotency_key":             "idem-" + res.RunID,
		"repo_commit_sha":             repoSHA,
		"recipe_content_sha256":       cfg.ResolvedRecipe.RecipeContentSHA256,
		"resolved_recipe_sha256":      res.ResolvedRecipeSHA256,
		"oks_snapshot_ref":            oksRef,
		"model_snapshot_id":           modelSnap,
		"isolation_mode":              isoMode,
		"docker_image_digest":         nil,
		"parent_run_id":               nil,
		"reconcile_status":            reconcileStatus,
		"fallback_triggered":          res.FallbackTriggered,
		"valid_for_formal_comparison": res.ValidForFormalComparison,
		"clarification_rounds":        res.ClarificationRounds,
	}
	if res.FallbackModel != "" {
		lineage["fallback_model"] = res.FallbackModel
	}
	if res.FailureCategory != "" {
		lineage["failure_category"] = string(res.FailureCategory)
	}
	if res.DeltaSpecVersion > 0 {
		lineage["delta_spec_version"] = res.DeltaSpecVersion
	}
	if res.PatchSHA256 != "" {
		lineage["patch_sha256"] = res.PatchSHA256
	}
	return writeIndentedJSON(filepath.Join(absRunDir, "lineage_receipt.json"), lineage)
}

func exportTraceJSONL(tracePath string, st store.Store, res *RunResult) error {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)

	if st != nil {
		evs, err := st.ListEvents(res.RunID)
		if err != nil {
			return err
		}
		for _, ev := range evs {
			row := map[string]any{
				"seq":       ev.Seq,
				"run_id":    ev.RunID,
				"type":      ev.Type,
				"event":     ev.Type,
				"timestamp": ev.Timestamp,
				"payload":   ev.Payload,
			}
			// Lift hash invariants and attribution tags onto top-level line fields for contracts.VerifyRunDir & reflection.
			for _, liftKey := range []string{"resolved_recipe_sha256", "patch_sha256", "static_prefix_sha256", "fallback_triggered", "failure_category"} {
				if v, ok := ev.Payload[liftKey]; ok {
					row[liftKey] = v
				}
			}
			if err := enc.Encode(row); err != nil {
				return err
			}
		}
	} else {
		fallback := map[string]any{
			"seq":                    1,
			"run_id":                 res.RunID,
			"type":                   "agent_exit",
			"event":                  "agent_exit",
			"terminal_status":        res.TerminalStatus,
			"resolved_recipe_sha256": res.ResolvedRecipeSHA256,
		}
		if res.PatchSHA256 != "" {
			fallback["patch_sha256"] = res.PatchSHA256
		}
		if err := enc.Encode(fallback); err != nil {
			return err
		}
	}
	return os.WriteFile(tracePath, buf.Bytes(), 0o644)
}

func writeIndentedJSON(path string, v any) error {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(v); err != nil {
		return err
	}
	return os.WriteFile(path, buf.Bytes(), 0o644)
}

func intArg(v any, def int) int {
	switch x := v.(type) {
	case float64:
		return int(x)
	case int:
		return x
	default:
		return def
	}
}

func strSliceArg(v any) []string {
	raw, ok := v.([]any)
	if !ok {
		return nil
	}
	out := make([]string, 0, len(raw))
	for _, item := range raw {
		if s, ok := item.(string); ok {
			out = append(out, s)
		}
	}
	return out
}

func mustJSON(v any) string {
	b, err := contracts.CanonicalJSON(v)
	if err != nil {
		return `{"error":"marshal_failed"}`
	}
	return string(b)
}

func jsonError(err error) string {
	return mustJSON(map[string]any{"error": err.Error()})
}

func trimSummary(s string, maxLen int) string {
	s = strings.TrimSpace(s)
	if len(s) <= maxLen {
		return s
	}
	return s[:maxLen] + "..."
}
