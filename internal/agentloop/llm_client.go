package agentloop

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"math/rand/v2"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

var retryDelayRe = regexp.MustCompile(`"retryDelay"\s*:\s*"(\d+)s"`)

// CompletionRequest describes a single OpenAI-compatible chat completion turn.
type CompletionRequest struct {
	RunID        string
	TurnIndex    int
	Stage        string
	Model        string
	Temperature  float64
	MaxTokens    int
	Messages     []ChatMessage
	Tools        []map[string]any
	EstimatedUSD float64
}

// CompletionResponse returns the parsed assistant message and token/cost accounting metadata.
type CompletionResponse struct {
	Message          ChatMessage `json:"message"`
	Model            string      `json:"model"`
	EndpointID       string      `json:"endpoint_id"`
	PromptTokens     int         `json:"prompt_tokens"`
	CompletionTokens int         `json:"completion_tokens"`
	ActualCostUSD    float64     `json:"actual_cost_usd"`
	UsedFallback     bool        `json:"used_fallback"`
}

// ChatCompleter abstracts an OpenAI-compatible model client (live HTTP or deterministic test double).
type ChatCompleter interface {
	Complete(ctx context.Context, req CompletionRequest) (CompletionResponse, error)
}

// EndpointConfig configures one OpenAI-compatible HTTP endpoint (e.g. Colab A100 vLLM or Gemini OpenAI API).
type EndpointConfig struct {
	ID                 string
	BaseURL            string
	APIKey             string
	ModelOverride      string
	PromptUSDPer1K     float64
	CompletionUSDPer1K float64
	Timeout            time.Duration
	Stream             bool
	MaxRetries         int
}

// OpenAICompatibleClient calls `/chat/completions` on any OpenAI-compatible HTTP server (vLLM, Gemini OpenAI API).
// Streaming SSE tool-call assembly and retry semantics incorporate patterns adapted from Apache-2.0
// `cloudwego/eino` (`schema/message.go:concatToolCalls`, `adk/retry_chatmodel.go`) and `google/adk-go`
// (`internal/llminternal/stream_aggregator.go`).
type OpenAICompatibleClient struct {
	Endpoint   EndpointConfig
	HTTPClient *http.Client
}

type openAIStreamOptions struct {
	IncludeUsage bool `json:"include_usage"`
}

type openAIChatRequest struct {
	Model         string               `json:"model"`
	Messages      []ChatMessage        `json:"messages"`
	Tools         []map[string]any     `json:"tools,omitempty"`
	Temperature   float64              `json:"temperature"`
	MaxTokens     int                  `json:"max_tokens,omitempty"`
	Stream        bool                 `json:"stream,omitempty"`
	StreamOptions *openAIStreamOptions `json:"stream_options,omitempty"`
}

type openAIChatResponse struct {
	Model   string `json:"model"`
	Choices []struct {
		Message ChatMessage `json:"message"`
	} `json:"choices"`
	Usage struct {
		PromptTokens     int `json:"prompt_tokens"`
		CompletionTokens int `json:"completion_tokens"`
	} `json:"usage"`
}

type streamToolCallDelta struct {
	Index        *int             `json:"index,omitempty"`
	ID           string           `json:"id,omitempty"`
	Type         string           `json:"type,omitempty"`
	Function     ToolFunctionCall `json:"function"`
	ExtraContent json.RawMessage  `json:"extra_content,omitempty"`
}

type openAIStreamChunk struct {
	Model   string `json:"model"`
	Choices []struct {
		Delta struct {
			Role             string                `json:"role,omitempty"`
			Content          string                `json:"content,omitempty"`
			ReasoningContent string                `json:"reasoning_content,omitempty"`
			ToolCalls        []streamToolCallDelta `json:"tool_calls,omitempty"`
		} `json:"delta"`
		FinishReason *string `json:"finish_reason,omitempty"`
	} `json:"choices"`
	Usage *struct {
		PromptTokens     int `json:"prompt_tokens"`
		CompletionTokens int `json:"completion_tokens"`
	} `json:"usage,omitempty"`
	Error *struct {
		Message string `json:"message"`
		Type    string `json:"type"`
	} `json:"error,omitempty"`
}

// Complete executes an HTTP POST against `<BaseURL>/chat/completions` (JSON or SSE stream).
func (c *OpenAICompatibleClient) Complete(ctx context.Context, req CompletionRequest) (CompletionResponse, error) {
	base := strings.TrimRight(strings.TrimSpace(c.Endpoint.BaseURL), "/")
	if base == "" {
		return CompletionResponse{}, fmt.Errorf("endpoint %q has empty BaseURL", c.Endpoint.ID)
	}
	url := base + "/chat/completions"
	model := req.Model
	if c.Endpoint.ModelOverride != "" {
		model = c.Endpoint.ModelOverride
	}
	payload := openAIChatRequest{
		Model:       model,
		Messages:    req.Messages,
		Tools:       req.Tools,
		Temperature: req.Temperature,
		MaxTokens:   req.MaxTokens,
		Stream:      c.Endpoint.Stream,
	}
	if c.Endpoint.Stream {
		payload.StreamOptions = &openAIStreamOptions{IncludeUsage: true}
	}
	bodyBytes, err := json.Marshal(payload)
	if err != nil {
		return CompletionResponse{}, err
	}

	timeout := c.Endpoint.Timeout
	if timeout <= 0 {
		timeout = 90 * time.Second
	}
	hc := c.HTTPClient
	if hc == nil {
		hc = http.DefaultClient
	}

	maxRetries := c.Endpoint.MaxRetries
	if maxRetries <= 0 {
		maxRetries = 3
	}

	var parsed openAIChatResponse
	for attempt := 0; attempt <= maxRetries; attempt++ {
		reqCtx, cancel := context.WithTimeout(ctx, timeout)
		httpReq, reqErr := http.NewRequestWithContext(reqCtx, http.MethodPost, url, bytes.NewReader(bodyBytes))
		if reqErr != nil {
			cancel()
			return CompletionResponse{}, reqErr
		}
		httpReq.Header.Set("Content-Type", "application/json")
		if c.Endpoint.Stream {
			httpReq.Header.Set("Accept", "text/event-stream")
		}
		if c.Endpoint.APIKey != "" {
			httpReq.Header.Set("Authorization", "Bearer "+c.Endpoint.APIKey)
		}

		resp, doErr := hc.Do(httpReq)
		if doErr != nil {
			cancel()
			if attempt < maxRetries && ctx.Err() == nil && isRetryableTransportErr(doErr) {
				if sleepErr := sleepWithContext(ctx, jitteredBackoff(attempt, 1500*time.Millisecond)); sleepErr != nil {
					return CompletionResponse{}, sleepErr
				}
				continue
			}
			return CompletionResponse{}, fmt.Errorf("endpoint %s transport error: %w", c.Endpoint.ID, doErr)
		}

		contentType := strings.ToLower(resp.Header.Get("Content-Type"))
		if resp.StatusCode >= 200 && resp.StatusCode < 300 && (c.Endpoint.Stream || strings.Contains(contentType, "text/event-stream")) {
			streamResp, streamErr := parseSSEChatStream(io.LimitReader(resp.Body, 8*1024*1024))
			resp.Body.Close()
			cancel()
			if streamErr != nil {
				if attempt < maxRetries && ctx.Err() == nil && isRetryableTransportErr(streamErr) {
					if sleepErr := sleepWithContext(ctx, jitteredBackoff(attempt, 1500*time.Millisecond)); sleepErr != nil {
						return CompletionResponse{}, sleepErr
					}
					continue
				}
				return CompletionResponse{}, fmt.Errorf("endpoint %s stream error: %w", c.Endpoint.ID, streamErr)
			}
			parsed = streamResp
			break
		}

		body, readErr := io.ReadAll(io.LimitReader(resp.Body, 4*1024*1024))
		resp.Body.Close()
		cancel()
		if readErr != nil {
			if attempt < maxRetries && ctx.Err() == nil && isRetryableTransportErr(readErr) {
				if sleepErr := sleepWithContext(ctx, jitteredBackoff(attempt, 1500*time.Millisecond)); sleepErr != nil {
					return CompletionResponse{}, sleepErr
				}
				continue
			}
			return CompletionResponse{}, fmt.Errorf("endpoint %s read error: %w", c.Endpoint.ID, readErr)
		}

		if isRetryableHTTPStatus(resp.StatusCode) && attempt < maxRetries {
			wait := jitteredBackoff(attempt, 2*time.Second)
			if resp.StatusCode == http.StatusTooManyRequests {
				wait = parseRetryAfter(resp.Header.Get("Retry-After"), body, attempt)
			}
			if sleepErr := sleepWithContext(ctx, wait); sleepErr != nil {
				return CompletionResponse{}, sleepErr
			}
			continue
		}
		if resp.StatusCode < 200 || resp.StatusCode >= 300 {
			return CompletionResponse{}, fmt.Errorf("endpoint %s HTTP %d: %s", c.Endpoint.ID, resp.StatusCode, strings.TrimSpace(string(body)))
		}
		if err := json.Unmarshal(body, &parsed); err != nil {
			return CompletionResponse{}, fmt.Errorf("endpoint %s invalid JSON: %w", c.Endpoint.ID, err)
		}
		break
	}

	if len(parsed.Choices) == 0 {
		return CompletionResponse{}, fmt.Errorf("endpoint %s returned zero choices", c.Endpoint.ID)
	}

	pt := parsed.Usage.PromptTokens
	ct := parsed.Usage.CompletionTokens
	cost := (float64(pt)/1000.0)*c.Endpoint.PromptUSDPer1K + (float64(ct)/1000.0)*c.Endpoint.CompletionUSDPer1K
	cost = math.Round(cost*1_000_000) / 1_000_000

	retModel := parsed.Model
	if retModel == "" {
		retModel = model
	}
	return CompletionResponse{
		Message:          parsed.Choices[0].Message,
		Model:            retModel,
		EndpointID:       c.Endpoint.ID,
		PromptTokens:     pt,
		CompletionTokens: ct,
		ActualCostUSD:    cost,
	}, nil
}

// parseSSEChatStream aggregates OpenAI/vLLM/Gemini SSE `data:` frames into a single ChatMessage,
// concatenating indexed tool_calls chunks (`eino/schema:concatToolCalls`) and preserving Gemini
// `extra_content` (`thought_signature`) across partial chunks (`adk-go:stream_aggregator`).
func parseSSEChatStream(r io.Reader) (openAIChatResponse, error) {
	scanner := bufio.NewScanner(r)
	scanner.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)

	var (
		modelName      string
		role           string
		contentBuilder strings.Builder
		toolDeltas     []streamToolCallDelta
		promptTokens   int
		compTokens     int
		chunkCount     int
	)

	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" || strings.HasPrefix(line, ":") {
			continue
		}
		if !strings.HasPrefix(line, "data:") {
			continue
		}
		data := strings.TrimSpace(strings.TrimPrefix(line, "data:"))
		if data == "" {
			continue
		}
		if data == "[DONE]" {
			break
		}

		var chunk openAIStreamChunk
		if err := json.Unmarshal([]byte(data), &chunk); err != nil {
			return openAIChatResponse{}, fmt.Errorf("decode SSE chunk: %w", err)
		}
		if chunk.Error != nil && chunk.Error.Message != "" {
			return openAIChatResponse{}, fmt.Errorf("mid-stream provider error (%s): %s", chunk.Error.Type, chunk.Error.Message)
		}
		chunkCount++
		if chunk.Model != "" {
			modelName = chunk.Model
		}
		if chunk.Usage != nil {
			promptTokens = chunk.Usage.PromptTokens
			compTokens = chunk.Usage.CompletionTokens
		}
		for _, ch := range chunk.Choices {
			if ch.Delta.Role != "" && role == "" {
				role = ch.Delta.Role
			}
			if ch.Delta.Content != "" {
				contentBuilder.WriteString(ch.Delta.Content)
			}
			if len(ch.Delta.ToolCalls) > 0 {
				toolDeltas = append(toolDeltas, ch.Delta.ToolCalls...)
			}
		}
	}
	if err := scanner.Err(); err != nil {
		return openAIChatResponse{}, err
	}
	if chunkCount == 0 {
		return openAIChatResponse{}, io.ErrUnexpectedEOF
	}

	mergedCalls, err := concatToolCallDeltas(toolDeltas)
	if err != nil {
		return openAIChatResponse{}, err
	}
	if role == "" {
		role = "assistant"
	}

	var out openAIChatResponse
	out.Model = modelName
	out.Choices = []struct {
		Message ChatMessage `json:"message"`
	}{
		{
			Message: ChatMessage{
				Role:      role,
				Content:   contentBuilder.String(),
				ToolCalls: mergedCalls,
			},
		},
	}
	out.Usage.PromptTokens = promptTokens
	out.Usage.CompletionTokens = compTokens
	return out, nil
}

// concatToolCallDeltas merges streamed OpenAI/vLLM tool_call deltas by index while enforcing
// single-ID/single-Name consistency per index (adapted from Apache-2.0 cloudwego/eino concatToolCalls)
// and carrying forward provider `extra_content` (`thought_signature`) across chunks.
func concatToolCallDeltas(deltas []streamToolCallDelta) ([]ToolCall, error) {
	if len(deltas) == 0 {
		return nil, nil
	}

	type indexedBucket struct {
		index int
		items []streamToolCallDelta
	}
	byIndex := make(map[int]*indexedBucket)
	var order []int
	var unindexed []ToolCall
	lastOpenIndex := -1

	for _, d := range deltas {
		idx := 0
		if d.Index != nil {
			idx = *d.Index
			lastOpenIndex = idx
		} else if d.ID != "" || d.Function.Name != "" {
			// New named call without an explicit index starts a fresh slot (adk-go stream_aggregator pattern).
			idx = len(order) + len(unindexed)
			lastOpenIndex = idx
		} else if lastOpenIndex >= 0 {
			idx = lastOpenIndex
		} else {
			unindexed = append(unindexed, ToolCall{
				ID:           d.ID,
				Type:         d.Type,
				Function:     d.Function,
				ExtraContent: d.ExtraContent,
			})
			continue
		}

		b, exists := byIndex[idx]
		if !exists {
			b = &indexedBucket{index: idx}
			byIndex[idx] = b
			order = append(order, idx)
		}
		b.items = append(b.items, d)
	}

	sort.Ints(order)
	merged := make([]ToolCall, 0, len(order)+len(unindexed))
	var argsBuilder strings.Builder

	for _, idx := range order {
		b := byIndex[idx]
		argsBuilder.Reset()
		var toolID, toolType, toolName string
		var extraContent json.RawMessage

		for _, chunk := range b.items {
			if chunk.ID != "" {
				if toolID == "" {
					toolID = chunk.ID
				} else if toolID != chunk.ID {
					return nil, fmt.Errorf("conflicting streamed tool_call id at index %d: %q vs %q", idx, toolID, chunk.ID)
				}
			}
			if chunk.Type != "" {
				if toolType == "" {
					toolType = chunk.Type
				} else if toolType != chunk.Type {
					return nil, fmt.Errorf("conflicting streamed tool_call type at index %d: %q vs %q", idx, toolType, chunk.Type)
				}
			}
			if chunk.Function.Name != "" {
				if toolName == "" {
					toolName = chunk.Function.Name
				} else if toolName != chunk.Function.Name {
					return nil, fmt.Errorf("conflicting streamed tool_call name at index %d: %q vs %q", idx, toolName, chunk.Function.Name)
				}
			}
			if chunk.Function.Arguments != "" {
				argsBuilder.WriteString(chunk.Function.Arguments)
			}
			if len(chunk.ExtraContent) > 0 && len(extraContent) == 0 {
				extraContent = append(json.RawMessage(nil), chunk.ExtraContent...)
			}
		}

		if toolID == "" {
			toolID = fmt.Sprintf("call-stream-%d", idx)
		}
		if toolType == "" {
			toolType = "function"
		}
		argsStr := strings.TrimSpace(argsBuilder.String())
		if argsStr == "" {
			argsStr = "{}"
		}
		merged = append(merged, ToolCall{
			ID:   toolID,
			Type: toolType,
			Function: ToolFunctionCall{
				Name:      toolName,
				Arguments: argsStr,
			},
			ExtraContent: extraContent,
		})
	}
	merged = append(merged, unindexed...)
	return merged, nil
}

func isRetryableHTTPStatus(code int) bool {
	switch code {
	case http.StatusRequestTimeout,
		http.StatusTooManyRequests,
		http.StatusInternalServerError,
		http.StatusBadGateway,
		http.StatusServiceUnavailable,
		http.StatusGatewayTimeout:
		return true
	default:
		return false
	}
}

func isRetryableTransportErr(err error) bool {
	if err == nil {
		return false
	}
	if errors.Is(err, context.Canceled) {
		return false
	}
	if errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) {
		return true
	}
	msg := strings.ToLower(err.Error())
	return strings.Contains(msg, "connection reset") ||
		strings.Contains(msg, "broken pipe") ||
		strings.Contains(msg, "eof") ||
		strings.Contains(msg, "bad gateway")
}

func jitteredBackoff(attempt int, base time.Duration) time.Duration {
	shift := min(attempt, 4)
	raw := base * time.Duration(1<<shift)
	if raw > 20*time.Second {
		raw = 20 * time.Second
	}
	// Apply +/-15% jitter to prevent synchronized thundering-herd retries across K SWE-Search branches.
	factor := 0.85 + rand.Float64()*0.30
	return time.Duration(float64(raw) * factor)
}

func sleepWithContext(ctx context.Context, d time.Duration) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(d):
		return nil
	}
}

// FailoverCompleter wraps a primary ChatCompleter (e.g. volatile Colab A100 vLLM) and an optional
// fallback ChatCompleter (e.g. Gemini API) with pre-write budget reservation and UNKNOWN_PENDING freeze.
type FailoverCompleter struct {
	Primary            ChatCompleter
	Fallback           ChatCompleter
	Store              store.Store
	DefaultEstimateUSD float64
	ForceFallbackTag   bool // True when upstream EndpointRegistry already routed past unhealthy primary endpoints
}

// FallbackAttemptError wraps an all-endpoints failure when the fallback tier was exercised.
type FallbackAttemptError struct {
	Err error
}

func (e *FallbackAttemptError) Error() string { return e.Err.Error() }
func (e *FallbackAttemptError) Unwrap() error { return e.Err }

// Complete reserves budget before each attempt, marks crashed/timed-out attempts UNKNOWN_PENDING
// (never silently refunded), and fails over to Fallback when Primary disconnects.
func (f *FailoverCompleter) Complete(ctx context.Context, req CompletionRequest) (CompletionResponse, error) {
	if f.Primary == nil && f.Fallback == nil {
		return CompletionResponse{}, fmt.Errorf("no LLM completer configured")
	}
	est := req.EstimatedUSD
	if est <= 0 {
		est = f.DefaultEstimateUSD
	}
	if est <= 0 {
		est = 0.02
	}

	type candidate struct {
		client     ChatCompleter
		isFallback bool
		tag        string
	}
	var chain []candidate
	if f.Primary != nil {
		chain = append(chain, candidate{client: f.Primary, isFallback: false, tag: "primary"})
	}
	if f.Fallback != nil {
		chain = append(chain, candidate{client: f.Fallback, isFallback: len(chain) > 0 || f.ForceFallbackTag, tag: "fallback"})
	}

	var lastErr error
	attemptedFallback := false
	for _, cand := range chain {
		if cand.isFallback {
			attemptedFallback = true
		}
		reqID := fmt.Sprintf("%s-t%d-%s", req.RunID, req.TurnIndex, cand.tag)
		if f.Store != nil {
			if _, err := f.Store.ReserveBudget(req.RunID, reqID, est); err != nil {
				return CompletionResponse{}, err
			}
		}

		resp, err := cand.client.Complete(ctx, req)
		if err != nil {
			lastErr = err
			if errors.Is(err, store.ErrBudgetExceeded) {
				return CompletionResponse{}, err
			}
			// Conservative ledger rule: unconfirmed outbound LLM calls freeze as UNKNOWN_PENDING.
			if f.Store != nil {
				_, _ = f.Store.MarkUnknownPending(reqID, err.Error())
				_, _ = f.Store.AppendEvent(req.RunID, "endpoint_call_failed", map[string]any{
					"request_id": reqID,
					"tier":       cand.tag,
					"error":      err.Error(),
					"will_retry": !cand.isFallback && f.Fallback != nil,
				})
			}
			continue
		}

		resp.UsedFallback = cand.isFallback
		actual := resp.ActualCostUSD
		if actual < 0 {
			actual = 0
		}
		if f.Store != nil {
			if _, err := f.Store.SettleBudget(reqID, actual); err != nil {
				return CompletionResponse{}, err
			}
			_, _ = f.Store.AppendEvent(req.RunID, "model_reply", map[string]any{
				"request_id":        reqID,
				"endpoint_id":       resp.EndpointID,
				"model":             resp.Model,
				"stage":             req.Stage,
				"used_fallback":     resp.UsedFallback,
				"prompt_tokens":     resp.PromptTokens,
				"completion_tokens": resp.CompletionTokens,
				"cost_usd":          actual,
			})
		}
		return resp, nil
	}
	wrapped := fmt.Errorf("all LLM endpoints failed: %w", lastErr)
	if attemptedFallback {
		return CompletionResponse{}, &FallbackAttemptError{Err: wrapped}
	}
	return CompletionResponse{}, wrapped
}

func parseRetryAfter(headerVal string, body []byte, attempt int) time.Duration {
	if s := strings.TrimSpace(headerVal); s != "" {
		if secs, err := strconv.Atoi(s); err == nil && secs > 0 {
			return time.Duration(secs+1) * time.Second
		}
	}
	if m := retryDelayRe.FindSubmatch(body); len(m) == 2 {
		if secs, err := strconv.Atoi(string(m[1])); err == nil && secs > 0 {
			return time.Duration(secs+2) * time.Second
		}
	}
	return time.Duration(12*(attempt+1)) * time.Second
}
