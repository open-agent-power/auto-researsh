package scheduler

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

var (
	ErrNoHealthyEndpoint = errors.New("no healthy inference endpoint available")
)

// Endpoint describes an inference provider (volatile Colab A100 vLLM or cloud Gemini fallback).
type Endpoint struct {
	ID               string    `json:"id"`
	BaseURL          string    `json:"base_url"`
	ModelID          string    `json:"model_id"`
	Kind             string    `json:"kind"` // "colab_vllm" | "cloud_fallback"
	LastHeartbeat    time.Time `json:"last_heartbeat"`
	ConsecutiveFails int       `json:"consecutive_fails"`
	Tripped          bool      `json:"tripped"`
}

// EndpointRegistry manages dynamic Colab GPU vLLM endpoints and automatic Gemini cloud fallback.
type EndpointRegistry struct {
	mu                  sync.Mutex
	endpoints           map[string]*Endpoint
	order               []string
	fallback            *Endpoint
	ttl                 time.Duration
	maxConsecutiveFails int
	store               store.Store
	nowFn               func() time.Time
}

// RegistryOptions configures TTL eviction and circuit-breaker thresholds for volatile GPU endpoints.
type RegistryOptions struct {
	TTL                 time.Duration
	MaxConsecutiveFails int
	Fallback            *Endpoint
	Store               store.Store
	NowFn               func() time.Time
}

// NewEndpointRegistry constructs a thread-safe volatile endpoint registry.
func NewEndpointRegistry(opts RegistryOptions) *EndpointRegistry {
	ttl := opts.TTL
	if ttl <= 0 {
		ttl = 2 * time.Minute
	}
	maxFails := opts.MaxConsecutiveFails
	if maxFails <= 0 {
		maxFails = 2
	}
	nowFn := opts.NowFn
	if nowFn == nil {
		nowFn = func() time.Time { return time.Now().UTC() }
	}
	var fb *Endpoint
	if opts.Fallback != nil {
		cp := *opts.Fallback
		if cp.Kind == "" {
			cp.Kind = "cloud_fallback"
		}
		fb = &cp
	}
	return &EndpointRegistry{
		endpoints:           make(map[string]*Endpoint),
		fallback:            fb,
		ttl:                 ttl,
		maxConsecutiveFails: maxFails,
		store:               opts.Store,
		nowFn:               nowFn,
	}
}

// RegisterOrUpdate registers a volatile Colab vLLM tunnel URL or refreshes its heartbeat.
func (er *EndpointRegistry) RegisterOrUpdate(id, baseURL, modelID string) Endpoint {
	er.mu.Lock()
	defer er.mu.Unlock()
	now := er.nowFn()
	ep, exists := er.endpoints[id]
	if !exists {
		ep = &Endpoint{
			ID:      id,
			Kind:    "colab_vllm",
			BaseURL: baseURL,
			ModelID: modelID,
		}
		er.endpoints[id] = ep
		er.order = append(er.order, id)
	} else {
		ep.BaseURL = baseURL
		if modelID != "" {
			ep.ModelID = modelID
		}
	}
	ep.LastHeartbeat = now
	ep.ConsecutiveFails = 0
	ep.Tripped = false
	if er.store != nil {
		_, _ = er.store.AppendEvent("", "colab_endpoint_registered", map[string]any{
			"endpoint_id": id,
			"base_url":    baseURL,
			"model_id":    ep.ModelID,
		})
	}
	return *ep
}

// Heartbeat refreshes LastHeartbeat for an active Colab worker.
func (er *EndpointRegistry) Heartbeat(id string) error {
	er.mu.Lock()
	defer er.mu.Unlock()
	ep, ok := er.endpoints[id]
	if !ok {
		return fmt.Errorf("unknown endpoint %q", id)
	}
	ep.LastHeartbeat = er.nowFn()
	return nil
}

// ReportFailure increments consecutive failure count and trips the endpoint if threshold reached.
func (er *EndpointRegistry) ReportFailure(id, reason string) {
	er.mu.Lock()
	defer er.mu.Unlock()
	ep, ok := er.endpoints[id]
	if !ok {
		return
	}
	ep.ConsecutiveFails++
	if ep.ConsecutiveFails >= er.maxConsecutiveFails {
		ep.Tripped = true
		if er.store != nil {
			_, _ = er.store.AppendEvent("", "colab_endpoint_tripped", map[string]any{
				"endpoint_id":       id,
				"consecutive_fails": ep.ConsecutiveFails,
				"reason":            reason,
			})
		}
	}
}

// Resolve returns the first healthy non-expired Colab vLLM endpoint, or seamlessly falls back to Gemini cloud.
func (er *EndpointRegistry) Resolve(runID string) (Endpoint, bool, error) {
	er.mu.Lock()
	defer er.mu.Unlock()
	now := er.nowFn()
	for _, id := range er.order {
		ep := er.endpoints[id]
		if ep == nil || ep.Tripped {
			continue
		}
		if now.Sub(ep.LastHeartbeat) > er.ttl {
			continue
		}
		return *ep, false, nil
	}
	if er.fallback != nil {
		if er.store != nil {
			_, _ = er.store.AppendEvent(runID, "scheduler_endpoint_fallback", map[string]any{
				"fallback_id":  er.fallback.ID,
				"fallback_url": er.fallback.BaseURL,
				"model_id":     er.fallback.ModelID,
			})
		}
		return *er.fallback, true, nil
	}
	return Endpoint{}, false, ErrNoHealthyEndpoint
}

// EndpointRegistrationRecord describes one JSON entry inside a volatile Colab endpoints file.
type EndpointRegistrationRecord struct {
	ID      string `json:"id"`
	BaseURL string `json:"base_url"`
	ModelID string `json:"model_id"`
}

// SyncFromFile loads volatile Colab vLLM tunnel registrations from a JSON file (`[{"id":..., "base_url":..., "model_id":...}]`)
// and refreshes their heartbeats in the registry, enabling hot tunnel swaps mid-batch without restarting `ar-solve`.
func (er *EndpointRegistry) SyncFromFile(path string) (int, error) {
	if strings.TrimSpace(path) == "" {
		return 0, nil
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return 0, nil
		}
		return 0, err
	}
	var records []EndpointRegistrationRecord
	if err := json.Unmarshal(raw, &records); err != nil {
		return 0, fmt.Errorf("parse endpoints file %s: %w", path, err)
	}
	updated := 0
	for i, rec := range records {
		url := strings.TrimSpace(rec.BaseURL)
		if url == "" {
			continue
		}
		id := strings.TrimSpace(rec.ID)
		if id == "" {
			id = fmt.Sprintf("colab-vllm-%d", i+1)
		}
		er.RegisterOrUpdate(id, url, strings.TrimSpace(rec.ModelID))
		updated++
	}
	return updated, nil
}
