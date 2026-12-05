package store

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"
)

var (
	ErrDuplicateRequest = errors.New("duplicate request_id: idempotent replay rejected")
	ErrBudgetExceeded   = errors.New("budget ceiling exceeded: circuit breaker tripped")
	ErrRequestNotFound  = errors.New("reservation request_id not found")
	ErrInvalidState     = errors.New("invalid reservation state transition")
)

type ReservationStatus string

const (
	StatusReserved       ReservationStatus = "RESERVED"
	StatusSettled        ReservationStatus = "SETTLED"
	StatusUnknownPending ReservationStatus = "UNKNOWN_PENDING"
)

// Event is an immutable append-only record in the event-sourced run log.
type Event struct {
	Seq       int64          `json:"seq"`
	Timestamp string         `json:"timestamp"`
	RunID     string         `json:"run_id"`
	Type      string         `json:"type"`
	Payload   map[string]any `json:"payload,omitempty"`
}

// Reservation tracks a write-ahead budget slot with conservative freeze semantics.
type Reservation struct {
	RequestID    string            `json:"request_id"`
	RunID        string            `json:"run_id"`
	EstimatedUSD float64           `json:"estimated_usd"`
	ActualUSD    *float64          `json:"actual_usd,omitempty"`
	Status       ReservationStatus `json:"status"`
	CreatedAt    string            `json:"created_at"`
	UpdatedAt    string            `json:"updated_at"`
	Reason       string            `json:"reason,omitempty"`
}

// BudgetSummary reports confirmed spend plus conservatively frozen pending/unknown amounts.
type BudgetSummary struct {
	LimitUSD          float64 `json:"limit_usd"`
	ConfirmedSpentUSD float64 `json:"confirmed_spent_usd"`
	FrozenReservedUSD float64 `json:"frozen_reserved_usd"`
	FrozenUnknownUSD  float64 `json:"frozen_unknown_usd"`
	RemainingUSD      float64 `json:"remaining_usd"`
}

// Store defines the persistence contract shared across backends (FileStore now, modernc.org/sqlite WAL / Postgres next).
type Store interface {
	AppendEvent(runID, eventType string, payload map[string]any) (Event, error)
	ListEvents(runID string) ([]Event, error)
	ReserveBudget(runID, requestID string, estimatedUSD float64) (Reservation, error)
	SettleBudget(requestID string, actualUSD float64) (Reservation, error)
	MarkUnknownPending(requestID, reason string) (Reservation, error)
	BudgetSummary() BudgetSummary
}

type ledgerSnapshot struct {
	LimitUSD     float64                 `json:"limit_usd"`
	NextSeq      int64                   `json:"next_seq"`
	Reservations map[string]*Reservation `json:"reservations"`
}

// FileStore is a pure-stdlib, cross-platform (zero fcntl) durable event + atomic ledger backend.
// It satisfies the exact Store interface that the SQLite WAL backend will implement.
type FileStore struct {
	mu           sync.Mutex
	dir          string
	eventsPath   string
	ledgerPath   string
	limitUSD     float64
	nextSeq      int64
	reservations map[string]*Reservation
}

// OpenFileStore opens or initializes a FileStore rooted at dir with a hard USD budget ceiling.
func OpenFileStore(dir string, limitUSD float64) (*FileStore, error) {
	if limitUSD < 0 {
		return nil, fmt.Errorf("limitUSD must be non-negative")
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	fs := &FileStore{
		dir:          dir,
		eventsPath:   filepath.Join(dir, "events.jsonl"),
		ledgerPath:   filepath.Join(dir, "ledger.json"),
		limitUSD:     limitUSD,
		reservations: make(map[string]*Reservation),
	}
	if raw, err := os.ReadFile(fs.ledgerPath); err == nil {
		var snap ledgerSnapshot
		if err := json.Unmarshal(raw, &snap); err != nil {
			return nil, fmt.Errorf("load ledger.json: %w", err)
		}
		fs.limitUSD = snap.LimitUSD
		fs.nextSeq = snap.NextSeq
		if snap.Reservations != nil {
			fs.reservations = snap.Reservations
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	} else {
		if err := fs.persistLedgerLocked(); err != nil {
			return nil, err
		}
	}
	return fs, nil
}

func (fs *FileStore) AppendEvent(runID, eventType string, payload map[string]any) (Event, error) {
	fs.mu.Lock()
	defer fs.mu.Unlock()
	return fs.appendEventLocked(runID, eventType, payload)
}

func (fs *FileStore) appendEventLocked(runID, eventType string, payload map[string]any) (Event, error) {
	fs.nextSeq++
	ev := Event{
		Seq:       fs.nextSeq,
		Timestamp: time.Now().UTC().Format(time.RFC3339Nano),
		RunID:     runID,
		Type:      eventType,
		Payload:   payload,
	}
	line, err := json.Marshal(ev)
	if err != nil {
		fs.nextSeq--
		return Event{}, err
	}
	f, err := os.OpenFile(fs.eventsPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fs.nextSeq--
		return Event{}, err
	}
	_, writeErr := f.Write(append(line, '\n'))
	syncErr := f.Sync()
	closeErr := f.Close()
	if writeErr != nil {
		fs.nextSeq--
		return Event{}, writeErr
	}
	if syncErr != nil {
		return Event{}, syncErr
	}
	if closeErr != nil {
		return Event{}, closeErr
	}
	if err := fs.persistLedgerLocked(); err != nil {
		return Event{}, err
	}
	return ev, nil
}

func (fs *FileStore) ListEvents(runID string) ([]Event, error) {
	fs.mu.Lock()
	defer fs.mu.Unlock()

	f, err := os.Open(fs.eventsPath)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()

	var out []Event
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for scanner.Scan() {
		var ev Event
		if err := json.Unmarshal(scanner.Bytes(), &ev); err != nil {
			return nil, err
		}
		if runID == "" || ev.RunID == runID {
			out = append(out, ev)
		}
	}
	return out, scanner.Err()
}

func (fs *FileStore) ReserveBudget(runID, requestID string, estimatedUSD float64) (Reservation, error) {
	fs.mu.Lock()
	defer fs.mu.Unlock()

	if requestID == "" {
		return Reservation{}, fmt.Errorf("request_id is required")
	}
	if estimatedUSD < 0 {
		return Reservation{}, fmt.Errorf("estimatedUSD must be non-negative")
	}
	if _, exists := fs.reservations[requestID]; exists {
		return Reservation{}, ErrDuplicateRequest
	}
	summary := fs.budgetSummaryLocked()
	if estimatedUSD > summary.RemainingUSD+1e-12 {
		return Reservation{}, fmt.Errorf("%w: need %.6f, remaining %.6f", ErrBudgetExceeded, estimatedUSD, summary.RemainingUSD)
	}
	now := time.Now().UTC().Format(time.RFC3339Nano)
	res := &Reservation{
		RequestID:    requestID,
		RunID:        runID,
		EstimatedUSD: estimatedUSD,
		Status:       StatusReserved,
		CreatedAt:    now,
		UpdatedAt:    now,
	}
	fs.reservations[requestID] = res
	if _, err := fs.appendEventLocked(runID, "budget_reserved", map[string]any{
		"request_id":    requestID,
		"estimated_usd": estimatedUSD,
	}); err != nil {
		delete(fs.reservations, requestID)
		return Reservation{}, err
	}
	return *res, nil
}

func (fs *FileStore) SettleBudget(requestID string, actualUSD float64) (Reservation, error) {
	fs.mu.Lock()
	defer fs.mu.Unlock()

	res, ok := fs.reservations[requestID]
	if !ok {
		return Reservation{}, ErrRequestNotFound
	}
	if res.Status != StatusReserved && res.Status != StatusUnknownPending {
		return Reservation{}, fmt.Errorf("%w: cannot settle from %s", ErrInvalidState, res.Status)
	}
	if actualUSD < 0 {
		return Reservation{}, fmt.Errorf("actualUSD must be non-negative")
	}
	v := actualUSD
	res.ActualUSD = &v
	res.Status = StatusSettled
	res.UpdatedAt = time.Now().UTC().Format(time.RFC3339Nano)
	if _, err := fs.appendEventLocked(res.RunID, "budget_settled", map[string]any{
		"request_id": requestID,
		"actual_usd": actualUSD,
	}); err != nil {
		return Reservation{}, err
	}
	return *res, nil
}

// MarkUnknownPending transitions a timed-out or crashed reservation into conservative freeze.
// Frozen funds are NEVER refunded back to RemainingUSD automatically.
func (fs *FileStore) MarkUnknownPending(requestID, reason string) (Reservation, error) {
	fs.mu.Lock()
	defer fs.mu.Unlock()

	res, ok := fs.reservations[requestID]
	if !ok {
		return Reservation{}, ErrRequestNotFound
	}
	if res.Status != StatusReserved {
		return Reservation{}, fmt.Errorf("%w: cannot mark UNKNOWN_PENDING from %s", ErrInvalidState, res.Status)
	}
	res.Status = StatusUnknownPending
	res.Reason = reason
	res.UpdatedAt = time.Now().UTC().Format(time.RFC3339Nano)
	if _, err := fs.appendEventLocked(res.RunID, "budget_unknown_pending", map[string]any{
		"request_id":    requestID,
		"estimated_usd": res.EstimatedUSD,
		"reason":        reason,
	}); err != nil {
		return Reservation{}, err
	}
	return *res, nil
}

func (fs *FileStore) BudgetSummary() BudgetSummary {
	fs.mu.Lock()
	defer fs.mu.Unlock()
	return fs.budgetSummaryLocked()
}

func (fs *FileStore) budgetSummaryLocked() BudgetSummary {
	var confirmed, reserved, unknown float64
	for _, r := range fs.reservations {
		switch r.Status {
		case StatusSettled:
			if r.ActualUSD != nil {
				confirmed += *r.ActualUSD
			}
		case StatusReserved:
			reserved += r.EstimatedUSD
		case StatusUnknownPending:
			unknown += r.EstimatedUSD
		}
	}
	rem := fs.limitUSD - confirmed - reserved - unknown
	if rem < 0 {
		rem = 0
	}
	return BudgetSummary{
		LimitUSD:          fs.limitUSD,
		ConfirmedSpentUSD: confirmed,
		FrozenReservedUSD: reserved,
		FrozenUnknownUSD:  unknown,
		RemainingUSD:      rem,
	}
}

func (fs *FileStore) persistLedgerLocked() error {
	snap := ledgerSnapshot{
		LimitUSD:     fs.limitUSD,
		NextSeq:      fs.nextSeq,
		Reservations: fs.reservations,
	}
	raw, err := json.MarshalIndent(snap, "", "  ")
	if err != nil {
		return err
	}
	tmpPath := fs.ledgerPath + ".tmp"
	if err := os.WriteFile(tmpPath, raw, 0o644); err != nil {
		return err
	}
	return os.Rename(tmpPath, fs.ledgerPath)
}
