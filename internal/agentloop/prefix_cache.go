// Package agentloop implements the pure Go inner execution loop (`scheduler -> agentloop -> stopgates -> aci -> store`),
// eliminating high-frequency Go <-> Python cross-process glue while maximizing vLLM/Gemini Prefix Cache hits.
package agentloop

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

// ToolFunctionCall encodes a single OpenAI-compatible function call name and JSON arguments string.
type ToolFunctionCall struct {
	Name      string `json:"name"`
	Arguments string `json:"arguments"`
}

// ToolCall represents an OpenAI-compatible assistant tool call.
// ExtraContent preserves provider-specific metadata (e.g. Gemini 2.5/3 thought_signature) across turns.
type ToolCall struct {
	ID           string           `json:"id"`
	Type         string           `json:"type"`
	Function     ToolFunctionCall `json:"function"`
	ExtraContent json.RawMessage  `json:"extra_content,omitempty"`
}

// ChatMessage represents a single message in an OpenAI-compatible chat completion sequence.
type ChatMessage struct {
	Role       string     `json:"role"`
	Content    string     `json:"content,omitempty"`
	ToolCallID string     `json:"tool_call_id,omitempty"`
	Name       string     `json:"name,omitempty"`
	ToolCalls  []ToolCall `json:"tool_calls,omitempty"`
}

// PrefixConfig defines the immutable static context compiled once at run start.
type PrefixConfig struct {
	TaskID               string
	ProblemStatement     string
	ResolvedRecipeSHA256 string
	OwnedPaths           []string
	PublicTestCmd        []string
	AllowedCommands      []string
	OKSGudanceItems      []string // Non-parametric AWM/ExpeL/SIM distilled guidance (no raw code diffs)
	RepoMapSummary       string
	DeltaSpec            *domain.DeltaSpec // Optional living DeltaSpec frozen into messages[1] after S1 clarification
}

// DynamicState carries mutable stage, reset summary, and turn history appended strictly after messages[0:2].
type DynamicState struct {
	Stage                string
	AllowedTools         []string
	ResetCount           int
	DistilledResetNotes  []string
	TurnMessages         []ChatMessage
	MaxHistoryMessages   int
}

// PrefixCacheCompiler guarantees that `messages[0:2]` remain byte-for-byte identical across all stages,
// tool turns, and HARD_RESET cycles so vLLM Automatic Prefix Caching and Gemini Context Caching stay hot.
type PrefixCacheCompiler struct {
	staticMessages []ChatMessage
	prefixSHA256   string
}

const ToolFinishTask = "finish_task"

// NewPrefixCacheCompiler freezes messages[0] (system contract + ACI tool schemas) and messages[1]
// (task problem + frozen recipe digest + non-parametric OKS/SIM snapshot).
func NewPrefixCacheCompiler(cfg PrefixConfig) (*PrefixCacheCompiler, error) {
	toolDefs, err := contracts.CanonicalJSON(FrozenACIToolDefinitions())
	if err != nil {
		return nil, err
	}
	sysPrompt := strings.Join([]string{
		"You are the Auto-Research SWE Execution Loop operating inside a bounded WorkspaceExecutor.",
		"Hard rules:",
		"1. Modify ONLY files inside owned_paths; never weaken, skip, or delete test assertions.",
		"2. In stage 'plan' (read-only), read the target file in 1 turn; stage 'build' unlocks apply_edit and run_shell.",
		"3. Keep diffs minimal, run public_test_cmd via run_shell to verify, and immediately call finish_task (or reply `{\"done\": true, \"summary\": \"...\"}`) once tests pass.",
		"Frozen ACI Tool Schemas: " + string(toolDefs),
	}, "\n")

	owned := append([]string(nil), cfg.OwnedPaths...)
	sort.Strings(owned)
	allowedCmds := append([]string(nil), cfg.AllowedCommands...)
	sort.Strings(allowedCmds)
	guidance := append([]string(nil), cfg.OKSGudanceItems...)
	sort.Strings(guidance)

	taskPayload := map[string]any{
		"task_id":                cfg.TaskID,
		"problem_statement":      strings.TrimSpace(cfg.ProblemStatement),
		"resolved_recipe_sha256": cfg.ResolvedRecipeSHA256,
		"owned_paths":            owned,
		"public_test_cmd":        cfg.PublicTestCmd,
		"allowed_commands":       allowedCmds,
		"oks_sim_guidance":       guidance,
		"repo_map_summary":       strings.TrimSpace(cfg.RepoMapSummary),
	}
	if cfg.DeltaSpec != nil {
		taskPayload["delta_spec"] = map[string]any{
			"version":             cfg.DeltaSpec.Version,
			"goal":                strings.TrimSpace(cfg.DeltaSpec.Goal),
			"invariants":          cfg.DeltaSpec.Invariants,
			"non_goals":           cfg.DeltaSpec.NonGoals,
			"acceptance_criteria": cfg.DeltaSpec.AcceptanceCriteria,
			"open_ambiguities":    cfg.DeltaSpec.OpenAmbiguities,
		}
	}
	taskBytes, err := contracts.CanonicalJSON(taskPayload)
	if err != nil {
		return nil, err
	}

	staticMsgs := []ChatMessage{
		{Role: "system", Content: sysPrompt},
		{Role: "user", Content: "FROZEN_TASK_CONTEXT:\n" + string(taskBytes)},
	}
	rawPrefix, err := contracts.CanonicalJSON(staticMsgs)
	if err != nil {
		return nil, err
	}
	return &PrefixCacheCompiler{
		staticMessages: staticMsgs,
		prefixSHA256:   contracts.SHA256Bytes(rawPrefix),
	}, nil
}

// StaticPrefixSHA256 returns the deterministic SHA-256 of `messages[0:2]`.
func (c *PrefixCacheCompiler) StaticPrefixSHA256() string {
	return c.prefixSHA256
}

// Compile produces a full OpenAI message slice whose first two elements are always byte-identical
// to the initial frozen prefix, followed by current stage directives and bounded dynamic history.
func (c *PrefixCacheCompiler) Compile(dyn DynamicState) []ChatMessage {
	tools := append([]string(nil), dyn.AllowedTools...)
	sort.Strings(tools)

	var header strings.Builder
	fmt.Fprintf(&header, "ACTIVE_STAGE=%s | ALLOWED_TOOLS=%s | RESET_COUNT=%d",
		dyn.Stage, strings.Join(tools, ","), dyn.ResetCount)
	if len(dyn.DistilledResetNotes) > 0 {
		header.WriteString("\nDISTILLED_PRIOR_FAILURES (do not repeat):\n")
		for i, note := range dyn.DistilledResetNotes {
			fmt.Fprintf(&header, "- [%d] %s\n", i+1, strings.TrimSpace(note))
		}
	}

	history := dyn.TurnMessages
	maxHist := dyn.MaxHistoryMessages
	if maxHist > 0 && len(history) > maxHist {
		start := len(history) - maxHist
		// Never orphan a leading `role == "tool"` message from its preceding `assistant` tool_calls turn.
		for start < len(history) && history[start].Role == "tool" {
			start++
		}
		history = history[start:]
	}
	history = patchDanglingToolCalls(history)

	out := make([]ChatMessage, 0, 3+len(history))
	out = append(out, c.staticMessages[0], c.staticMessages[1])
	out = append(out, ChatMessage{
		Role:    "user",
		Content: header.String(),
	})
	out = append(out, history...)
	return out
}

// patchDanglingToolCalls scans dynamic turn history and injects placeholder `role: "tool"` messages
// for any assistant `tool_calls` that lack a matching `tool_call_id` response (adapted from Apache-2.0
// `cloudwego/eino/adk/middlewares/patchtoolcalls`). This prevents HTTP 400 errors on OpenAI/vLLM/Gemini
// when multi-call turns are interrupted mid-batch without mutating `messages[0:2]` static prefix cache.
func patchDanglingToolCalls(history []ChatMessage) []ChatMessage {
	if len(history) == 0 {
		return nil
	}
	answered := make(map[string]bool)
	for _, m := range history {
		if m.Role == "tool" && m.ToolCallID != "" {
			answered[m.ToolCallID] = true
		}
	}

	needsPatch := false
	for _, m := range history {
		if m.Role == "assistant" {
			for _, tc := range m.ToolCalls {
				if tc.ID != "" && !answered[tc.ID] {
					needsPatch = true
					break
				}
			}
		}
		if needsPatch {
			break
		}
	}
	if !needsPatch {
		return history
	}

	patched := make([]ChatMessage, 0, len(history)+2)
	for i := 0; i < len(history); i++ {
		msg := history[i]
		patched = append(patched, msg)
		if msg.Role != "assistant" || len(msg.ToolCalls) == 0 {
			continue
		}
		// Consume immediately following tool messages belonging to this assistant turn first.
		localAnswered := make(map[string]bool, len(msg.ToolCalls))
		for i+1 < len(history) && history[i+1].Role == "tool" {
			i++
			tm := history[i]
			patched = append(patched, tm)
			if tm.ToolCallID != "" {
				localAnswered[tm.ToolCallID] = true
			}
		}
		for _, tc := range msg.ToolCalls {
			if tc.ID != "" && !localAnswered[tc.ID] && !answered[tc.ID] {
				patched = append(patched, ChatMessage{
					Role:       "tool",
					ToolCallID: tc.ID,
					Name:       tc.Function.Name,
					Content:    fmt.Sprintf(`{"error":"tool call %s (%s) canceled before completion"}`, tc.Function.Name, tc.ID),
				})
				answered[tc.ID] = true
			}
		}
	}
	return patched
}

// FrozenACIToolDefinitions returns the canonical OpenAI function-calling schema list for the 4 ACI primitives.
func FrozenACIToolDefinitions() []map[string]any {
	return []map[string]any{
		{
			"type": "function",
			"function": map[string]any{
				"name":        aci.ToolReadFile,
				"description": "Read a 1-indexed inclusive line window from a workspace file.",
				"parameters": map[string]any{
					"type": "object",
					"properties": map[string]any{
						"path":       map[string]any{"type": "string"},
						"start_line": map[string]any{"type": "integer"},
						"end_line":   map[string]any{"type": "integer"},
					},
					"required": []string{"path"},
				},
			},
		},
		{
			"type": "function",
			"function": map[string]any{
				"name":        aci.ToolSearchCode,
				"description": "Search workspace source files by regular expression.",
				"parameters": map[string]any{
					"type": "object",
					"properties": map[string]any{
						"pattern":     map[string]any{"type": "string"},
						"sub_path":    map[string]any{"type": "string"},
						"max_matches": map[string]any{"type": "integer"},
					},
					"required": []string{"pattern"},
				},
			},
		},
		{
			"type": "function",
			"function": map[string]any{
				"name":        aci.ToolApplyEdit,
				"description": "Replace a unique exact text block inside an owned_paths file and return stateless CLI diagnostics.",
				"parameters": map[string]any{
					"type": "object",
					"properties": map[string]any{
						"path":        map[string]any{"type": "string"},
						"target":      map[string]any{"type": "string"},
						"replacement": map[string]any{"type": "string"},
					},
					"required": []string{"path", "target", "replacement"},
				},
			},
		},
		{
			"type": "function",
			"function": map[string]any{
				"name":        aci.ToolRunShell,
				"description": "Execute an allowlisted argv command inside the workspace without shell expansion.",
				"parameters": map[string]any{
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
		},
		{
			"type": "function",
			"function": map[string]any{
				"name":        ToolFinishTask,
				"description": "Declare that the bug fix in owned_paths is complete and ready for final verification.",
				"parameters": map[string]any{
					"type": "object",
					"properties": map[string]any{
						"summary": map[string]any{"type": "string"},
					},
					"required": []string{"summary"},
				},
			},
		},
	}
}
