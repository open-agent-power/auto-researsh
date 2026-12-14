package store

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	_ "modernc.org/sqlite"
)

// SQLiteStore is a pure-Go, zero-CGO SQLite WAL implementation of Store.
// It uses atomic transactions across the event log and conservative budget ledger
// and never silently resets an already-persisted limit_usd ceiling on reopen.
type SQLiteStore struct {
	mu       sync.Mutex
	db       *sql.DB
	dbPath   string
	limitUSD float64
}

var _ Store = (*SQLiteStore)(nil)

// OpenSQLiteStore opens or initializes a WAL-mode SQLite database at dbPath with limitUSD.
func OpenSQLiteStore(dbPath string, limitUSD float64) (*SQLiteStore, error) {
	if strings.TrimSpace(dbPath) == "" {
		return nil, fmt.Errorf("dbPath is required")
	}
	if limitUSD < 0 {
		return nil, fmt.Errorf("limitUSD must be non-negative")
	}
	absPath, err := filepath.Abs(dbPath)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(filepath.Dir(absPath), 0o755); err != nil {
		return nil, err
	}

	db, err := sql.Open("sqlite", absPath)
	if err != nil {
		return nil, fmt.Errorf("open sqlite %s: %w", absPath, err)
	}
	// Single writer pool + busy_timeout avoids SQLITE_BUSY under concurrent goroutines.
	db.SetMaxOpenConns(1)

	// busy_timeout must precede journal_mode=WAL so concurrent openers wait cleanly before switching modes.
	pragmas := []string{
		"PRAGMA busy_timeout = 10000;",
		"PRAGMA journal_mode = WAL;",
		"PRAGMA journal_size_limit = 200000000;",
		"PRAGMA synchronous = FULL;",
		"PRAGMA foreign_keys = ON;",
		"PRAGMA temp_store = MEMORY;",
		"PRAGMA cache_size = -32000;",
	}
	for _, p := range pragmas {
		if _, err := db.Exec(p); err != nil {
			_ = db.Close()
			return nil, fmt.Errorf("exec %s: %w", p, err)
		}
	}

	schema := `
CREATE TABLE IF NOT EXISTS meta (
	key   TEXT PRIMARY KEY,
	value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
	seq          INTEGER PRIMARY KEY AUTOINCREMENT,
	timestamp    TEXT NOT NULL,
	run_id       TEXT NOT NULL,
	type         TEXT NOT NULL,
	payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_run_seq ON events(run_id, seq);
CREATE TABLE IF NOT EXISTS reservations (
	request_id    TEXT PRIMARY KEY,
	run_id        TEXT NOT NULL,
	estimated_usd REAL NOT NULL,
	actual_usd    REAL,
	status        TEXT NOT NULL,
	created_at    TEXT NOT NULL,
	updated_at    TEXT NOT NULL,
	reason        TEXT NOT NULL DEFAULT ''
);`
	if _, err := db.Exec(schema); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("init sqlite schema: %w", err)
	}

	if _, err := db.Exec(`INSERT OR IGNORE INTO meta (key, value) VALUES ('limit_usd', ?)`, strconv.FormatFloat(limitUSD, 'g', -1, 64)); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("persist limit_usd: %w", err)
	}
	var persistedStr string
	if err := db.QueryRow(`SELECT value FROM meta WHERE key = 'limit_usd'`).Scan(&persistedStr); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("read limit_usd: %w", err)
	}
	effectiveLimit, err := strconv.ParseFloat(persistedStr, 64)
	if err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("parse persisted limit_usd %q: %w", persistedStr, err)
	}

	return &SQLiteStore{
		db:       db,
		dbPath:   absPath,
		limitUSD: effectiveLimit,
	}, nil
}

// Close closes the underlying SQLite database handle.
func (s *SQLiteStore) Close() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.db == nil {
		return nil
	}
	err := s.db.Close()
	s.db = nil
	return err
}

// JournalMode returns the active SQLite journal_mode pragma (expected "wal").
func (s *SQLiteStore) JournalMode() (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var mode string
	if err := s.db.QueryRow(`PRAGMA journal_mode;`).Scan(&mode); err != nil {
		return "", err
	}
	return strings.ToLower(strings.TrimSpace(mode)), nil
}

// ForeignKeysEnabled reports whether SQLite PRAGMA foreign_keys enforcement is active.
func (s *SQLiteStore) ForeignKeysEnabled() (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var enabled int
	if err := s.db.QueryRow(`PRAGMA foreign_keys;`).Scan(&enabled); err != nil {
		return false, err
	}
	return enabled == 1, nil
}

func (s *SQLiteStore) AppendEvent(runID, eventType string, payload map[string]any) (Event, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		return Event{}, err
	}
	defer tx.Rollback()

	ev, err := appendEventTx(tx, runID, eventType, payload)
	if err != nil {
		return Event{}, err
	}
	if err := tx.Commit(); err != nil {
		return Event{}, err
	}
	return ev, nil
}

func appendEventTx(tx *sql.Tx, runID, eventType string, payload map[string]any) (Event, error) {
	ts := time.Now().UTC().Format(time.RFC3339Nano)
	var payloadJSON sql.NullString
	if payload != nil {
		b, err := json.Marshal(payload)
		if err != nil {
			return Event{}, err
		}
		payloadJSON = sql.NullString{String: string(b), Valid: true}
	}
	res, err := tx.Exec(`INSERT INTO events (timestamp, run_id, type, payload_json) VALUES (?, ?, ?, ?)`, ts, runID, eventType, payloadJSON)
	if err != nil {
		return Event{}, err
	}
	seq, err := res.LastInsertId()
	if err != nil {
		return Event{}, err
	}
	return Event{
		Seq:       seq,
		Timestamp: ts,
		RunID:     runID,
		Type:      eventType,
		Payload:   payload,
	}, nil
}

func (s *SQLiteStore) ListEvents(runID string) ([]Event, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	var rows *sql.Rows
	var err error
	if runID == "" {
		rows, err = s.db.Query(`SELECT seq, timestamp, run_id, type, payload_json FROM events ORDER BY seq ASC`)
	} else {
		rows, err = s.db.Query(`SELECT seq, timestamp, run_id, type, payload_json FROM events WHERE run_id = ? ORDER BY seq ASC`, runID)
	}
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []Event
	for rows.Next() {
		var ev Event
		var payloadJSON sql.NullString
		if err := rows.Scan(&ev.Seq, &ev.Timestamp, &ev.RunID, &ev.Type, &payloadJSON); err != nil {
			return nil, err
		}
		if payloadJSON.Valid && payloadJSON.String != "" {
			if err := json.Unmarshal([]byte(payloadJSON.String), &ev.Payload); err != nil {
				return nil, err
			}
		}
		out = append(out, ev)
	}
	return out, rows.Err()
}

func (s *SQLiteStore) ReserveBudget(runID, requestID string, estimatedUSD float64) (Reservation, error) {
	if requestID == "" {
		return Reservation{}, fmt.Errorf("request_id is required")
	}
	if estimatedUSD < 0 {
		return Reservation{}, fmt.Errorf("estimatedUSD must be non-negative")
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		return Reservation{}, err
	}
	defer tx.Rollback()

	var exists int
	if err := tx.QueryRow(`SELECT COUNT(1) FROM reservations WHERE request_id = ?`, requestID).Scan(&exists); err != nil {
		return Reservation{}, err
	}
	if exists > 0 {
		return Reservation{}, ErrDuplicateRequest
	}

	summary, err := budgetSummaryTx(tx, s.limitUSD)
	if err != nil {
		return Reservation{}, err
	}
	if estimatedUSD > summary.RemainingUSD+1e-12 {
		return Reservation{}, fmt.Errorf("%w: need %.6f, remaining %.6f", ErrBudgetExceeded, estimatedUSD, summary.RemainingUSD)
	}

	now := time.Now().UTC().Format(time.RFC3339Nano)
	res := Reservation{
		RequestID:    requestID,
		RunID:        runID,
		EstimatedUSD: estimatedUSD,
		Status:       StatusReserved,
		CreatedAt:    now,
		UpdatedAt:    now,
	}
	if _, err := tx.Exec(
		`INSERT INTO reservations (request_id, run_id, estimated_usd, actual_usd, status, created_at, updated_at, reason) VALUES (?, ?, ?, NULL, ?, ?, ?, '')`,
		res.RequestID, res.RunID, res.EstimatedUSD, string(res.Status), res.CreatedAt, res.UpdatedAt,
	); err != nil {
		return Reservation{}, err
	}
	if _, err := appendEventTx(tx, runID, "budget_reserved", map[string]any{
		"request_id":    requestID,
		"estimated_usd": estimatedUSD,
	}); err != nil {
		return Reservation{}, err
	}
	if err := tx.Commit(); err != nil {
		return Reservation{}, err
	}
	return res, nil
}

func (s *SQLiteStore) SettleBudget(requestID string, actualUSD float64) (Reservation, error) {
	if actualUSD < 0 {
		return Reservation{}, fmt.Errorf("actualUSD must be non-negative")
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		return Reservation{}, err
	}
	defer tx.Rollback()

	res, err := loadReservationTx(tx, requestID)
	if err != nil {
		return Reservation{}, err
	}
	if res.Status != StatusReserved && res.Status != StatusUnknownPending {
		return Reservation{}, fmt.Errorf("%w: cannot settle from %s", ErrInvalidState, res.Status)
	}

	now := time.Now().UTC().Format(time.RFC3339Nano)
	v := actualUSD
	res.ActualUSD = &v
	res.Status = StatusSettled
	res.UpdatedAt = now

	if _, err := tx.Exec(
		`UPDATE reservations SET actual_usd = ?, status = ?, updated_at = ? WHERE request_id = ?`,
		actualUSD, string(StatusSettled), now, requestID,
	); err != nil {
		return Reservation{}, err
	}
	if _, err := appendEventTx(tx, res.RunID, "budget_settled", map[string]any{
		"request_id": requestID,
		"actual_usd": actualUSD,
	}); err != nil {
		return Reservation{}, err
	}
	if err := tx.Commit(); err != nil {
		return Reservation{}, err
	}
	return res, nil
}

// MarkUnknownPending transitions a timed-out or crashed reservation into conservative freeze.
// Frozen funds are NEVER refunded back to RemainingUSD automatically.
func (s *SQLiteStore) MarkUnknownPending(requestID, reason string) (Reservation, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		return Reservation{}, err
	}
	defer tx.Rollback()

	res, err := loadReservationTx(tx, requestID)
	if err != nil {
		return Reservation{}, err
	}
	if res.Status != StatusReserved {
		return Reservation{}, fmt.Errorf("%w: cannot mark UNKNOWN_PENDING from %s", ErrInvalidState, res.Status)
	}

	now := time.Now().UTC().Format(time.RFC3339Nano)
	res.Status = StatusUnknownPending
	res.Reason = reason
	res.UpdatedAt = now

	if _, err := tx.Exec(
		`UPDATE reservations SET status = ?, reason = ?, updated_at = ? WHERE request_id = ?`,
		string(StatusUnknownPending), reason, now, requestID,
	); err != nil {
		return Reservation{}, err
	}
	if _, err := appendEventTx(tx, res.RunID, "budget_unknown_pending", map[string]any{
		"request_id":    requestID,
		"estimated_usd": res.EstimatedUSD,
		"reason":        reason,
	}); err != nil {
		return Reservation{}, err
	}
	if err := tx.Commit(); err != nil {
		return Reservation{}, err
	}
	return res, nil
}

func (s *SQLiteStore) BudgetSummary() BudgetSummary {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.db == nil {
		return BudgetSummary{LimitUSD: s.limitUSD}
	}
	tx, err := s.db.Begin()
	if err != nil {
		return BudgetSummary{LimitUSD: s.limitUSD}
	}
	defer tx.Rollback()
	sum, err := budgetSummaryTx(tx, s.limitUSD)
	if err != nil {
		return BudgetSummary{LimitUSD: s.limitUSD}
	}
	return sum
}

func loadReservationTx(tx *sql.Tx, requestID string) (Reservation, error) {
	var res Reservation
	var actual sql.NullFloat64
	var status string
	err := tx.QueryRow(
		`SELECT request_id, run_id, estimated_usd, actual_usd, status, created_at, updated_at, reason FROM reservations WHERE request_id = ?`,
		requestID,
	).Scan(&res.RequestID, &res.RunID, &res.EstimatedUSD, &actual, &status, &res.CreatedAt, &res.UpdatedAt, &res.Reason)
	if errors.Is(err, sql.ErrNoRows) {
		return Reservation{}, ErrRequestNotFound
	}
	if err != nil {
		return Reservation{}, err
	}
	res.Status = ReservationStatus(status)
	if actual.Valid {
		v := actual.Float64
		res.ActualUSD = &v
	}
	return res, nil
}

func budgetSummaryTx(tx *sql.Tx, limitUSD float64) (BudgetSummary, error) {
	rows, err := tx.Query(`SELECT status, estimated_usd, actual_usd FROM reservations`)
	if err != nil {
		return BudgetSummary{}, err
	}
	defer rows.Close()

	var confirmed, reserved, unknown float64
	for rows.Next() {
		var status string
		var est float64
		var act sql.NullFloat64
		if err := rows.Scan(&status, &est, &act); err != nil {
			return BudgetSummary{}, err
		}
		switch ReservationStatus(status) {
		case StatusSettled:
			if act.Valid {
				confirmed += act.Float64
			}
		case StatusReserved:
			reserved += est
		case StatusUnknownPending:
			unknown += est
		}
	}
	if err := rows.Err(); err != nil {
		return BudgetSummary{}, err
	}
	rem := limitUSD - confirmed - reserved - unknown
	if rem < 0 {
		rem = 0
	}
	return BudgetSummary{
		LimitUSD:          limitUSD,
		ConfirmedSpentUSD: confirmed,
		FrozenReservedUSD: reserved,
		FrozenUnknownUSD:  unknown,
		RemainingUSD:      rem,
	}, nil
}
