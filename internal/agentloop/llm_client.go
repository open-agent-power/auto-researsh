package agentloop

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

var retryDelayRe = regexp.MustCompile(`"retryDelay"\s*:\s*"(\d+)s"`)

// CompletionRequest describes a single OpenAI-compatible chat completion turn.
type CompletionRequest struct {
	RunID         string
	TurnIndex     int
	Stage         string
	Model         string
	Temperature   float64
	MaxTokens     int
	Messages      []ChatMessage
	Tools         []map[string]any
	EstimatedUSD  float64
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
	ID                  string
	BaseURL             string
	APIKey              string
	ModelOverride       string
	PromptUSDPer1K      float64
	CompletionUSDPer1K  float64
	Timeout             time.Duration
}

// OpenAICompatibleClient calls `/chat/completions` on any OpenAI-compatible HTTP server (vLLM, Gemini OpenAI API).
type OpenAICompatibleClient struct {
	Endpoint   EndpointConfig
	HTTPClient *http.Client
}

type openAIChatRequest struct {
	Model       string           `json:"model"`
	Messages    []ChatMessage    `json:"messages"`
	Tools       []map[string]any `json:"tools,omitempty"`
	Temperature float64          `json:"temperature"`
	MaxTokens   int              `json:"max_tokens,omitempty"`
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

// Complete executes a single HTTP POST against `<BaseURL>/chat/completions`.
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

	const maxRateLimitRetries = 3
	var respBody []byte
	for attempt := 0; attempt <= maxRateLimitRetries; attempt++ {
		reqCtx, cancel := context.WithTimeout(ctx, timeout)
		httpReq, reqErr := http.NewRequestWithContext(reqCtx, http.MethodPost, url, bytes.NewReader(bodyBytes))
		if reqErr != nil {
			cancel()
			return CompletionResponse{}, reqErr
		}
		httpReq.Header.Set("Content-Type", "application/json")
		if c.Endpoint.APIKey != "" {
			httpReq.Header.Set("Authorization", "Bearer "+c.Endpoint.APIKey)
		}

		resp, doErr := hc.Do(httpReq)
		if doErr != nil {
			cancel()
			return CompletionResponse{}, fmt.Errorf("endpoint %s transport error: %w", c.Endpoint.ID, doErr)
		}
		body, readErr := io.ReadAll(io.LimitReader(resp.Body, 4*1024*1024))
		resp.Body.Close()
		cancel()
		if readErr != nil {
			return CompletionResponse{}, fmt.Errorf("endpoint %s read error: %w", c.Endpoint.ID, readErr)
		}

		isRateLimit := resp.StatusCode == http.StatusTooManyRequests
		isDemandSpike := resp.StatusCode == http.StatusServiceUnavailable && bytes.Contains(body, []byte(`"UNAVAILABLE"`))
		if (isRateLimit || isDemandSpike) && attempt < maxRateLimitRetries {
			wait := time.Duration(2*(attempt+1)) * time.Second
			if isRateLimit {
				wait = parseRetryAfter(resp.Header.Get("Retry-After"), body, attempt)
			}
			select {
			case <-ctx.Done():
				return CompletionResponse{}, ctx.Err()
			case <-time.After(wait):
				continue
			}
		}
		if resp.StatusCode < 200 || resp.StatusCode >= 300 {
			return CompletionResponse{}, fmt.Errorf("endpoint %s HTTP %d: %s", c.Endpoint.ID, resp.StatusCode, strings.TrimSpace(string(body)))
		}
		respBody = body
		break
	}

	var parsed openAIChatResponse
	if err := json.Unmarshal(respBody, &parsed); err != nil {
		return CompletionResponse{}, fmt.Errorf("endpoint %s invalid JSON: %w", c.Endpoint.ID, err)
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

// FailoverCompleter wraps a primary ChatCompleter (e.g. volatile Colab A100 vLLM) and an optional
// fallback ChatCompleter (e.g. Gemini API) with pre-write budget reservation and UNKNOWN_PENDING freeze.
type FailoverCompleter struct {
	Primary            ChatCompleter
	Fallback           ChatCompleter
	Store              store.Store
	DefaultEstimateUSD float64
}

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
		chain = append(chain, candidate{client: f.Fallback, isFallback: len(chain) > 0, tag: "fallback"})
	}

	var lastErr error
	for _, cand := range chain {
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
					"request_id":  reqID,
					"tier":        cand.tag,
					"error":       err.Error(),
					"will_retry":  !cand.isFallback && f.Fallback != nil,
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
	return CompletionResponse{}, fmt.Errorf("all LLM endpoints failed: %w", lastErr)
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
