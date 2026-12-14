package store

import (
	"errors"
	"fmt"
	"math"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
)

func TestSQLiteStoreConservativeBudgetAndDurableReopen(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "state", "ledger.sqlite")
	st, err := OpenSQLiteStore(dbPath, 1.00)
	if err != nil {
		t.Fatalf("OpenSQLiteStore: %v", err)
	}

	mode, err := st.JournalMode()
	if err != nil || mode != "wal" {
		t.Fatalf("expected WAL journal_mode, got %q (err=%v)", mode, err)
	}
	fkEnabled, err := st.ForeignKeysEnabled()
	if err != nil || !fkEnabled {
		t.Fatalf("expected foreign_keys pragma ON, got %v (err=%v)", fkEnabled, err)
	}

	// Reserve req-1 ($0.40), block duplicate replay, settle at $0.15.
	if _, err := st.ReserveBudget("run-1", "req-1", 0.40); err != nil {
		t.Fatalf("ReserveBudget req-1: %v", err)
	}
	if _, err := st.ReserveBudget("run-1", "req-1", 0.40); !errors.Is(err, ErrDuplicateRequest) {
		t.Fatalf("expected ErrDuplicateRequest, got %v", err)
	}
	if _, err := st.SettleBudget("req-1", 0.15); err != nil {
		t.Fatalf("SettleBudget req-1: %v", err)
	}

	// Reserve req-2 ($0.60) and mark UNKNOWN_PENDING -> frozen conservatively.
	if _, err := st.ReserveBudget("run-1", "req-2", 0.60); err != nil {
		t.Fatalf("ReserveBudget req-2: %v", err)
	}
	if _, err := st.MarkUnknownPending("req-2", "colab_disconnected"); err != nil {
		t.Fatalf("MarkUnknownPending req-2: %v", err)
	}

	sum := st.BudgetSummary()
	if math.Abs(sum.ConfirmedSpentUSD-0.15) > 1e-9 || math.Abs(sum.FrozenUnknownUSD-0.60) > 1e-9 || math.Abs(sum.RemainingUSD-0.25) > 1e-9 {
		t.Fatalf("unexpected budget summary: %+v", sum)
	}

	// Circuit breaker must block $0.30 when only $0.25 remains.
	if _, err := st.ReserveBudget("run-1", "req-3", 0.30); !errors.Is(err, ErrBudgetExceeded) {
		t.Fatalf("expected ErrBudgetExceeded, got %v", err)
	}
	if err := st.Close(); err != nil {
		t.Fatal(err)
	}

	// Re-open with higher limit argument -> persisted limit_usd ($1.00) must NOT be reset!
	st2, err := OpenSQLiteStore(dbPath, 999.0)
	if err != nil {
		t.Fatalf("reopen SQLiteStore: %v", err)
	}
	defer st2.Close()

	sum2 := st2.BudgetSummary()
	if math.Abs(sum2.LimitUSD-1.00) > 1e-9 || math.Abs(sum2.FrozenUnknownUSD-0.60) > 1e-9 || math.Abs(sum2.RemainingUSD-0.25) > 1e-9 {
		t.Fatalf("reopened budget mismatch: %+v", sum2)
	}
	events, err := st2.ListEvents("run-1")
	if err != nil {
		t.Fatalf("ListEvents: %v", err)
	}
	if len(events) != 4 {
		t.Fatalf("expected 4 durable events, got %d", len(events))
	}
}

func TestSQLiteStoreConcurrentReservationsRace(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "concurrent.sqlite")
	st, err := OpenSQLiteStore(dbPath, 1.00)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()

	const totalWorkers = 20
	var okCount atomic.Int32
	var exceededCount atomic.Int32
	var otherErrCount atomic.Int32

	var wg sync.WaitGroup
	for i := 0; i < totalWorkers; i++ {
		wg.Add(1)
		go func(idx int) {
			defer wg.Done()
			reqID := fmt.Sprintf("conc-req-%02d", idx)
			_, err := st.ReserveBudget("conc-run", reqID, 0.10)
			switch {
			case err == nil:
				okCount.Add(1)
			case errors.Is(err, ErrBudgetExceeded):
				exceededCount.Add(1)
			default:
				otherErrCount.Add(1)
				t.Errorf("worker %d unexpected error: %v", idx, err)
			}
		}(i)
	}
	wg.Wait()

	if otherErrCount.Load() != 0 || okCount.Load() != 10 || exceededCount.Load() != 10 {
		t.Fatalf("unexpected concurrent reserve counts: ok=%d exceeded=%d other=%d",
			okCount.Load(), exceededCount.Load(), otherErrCount.Load())
	}
	sum := st.BudgetSummary()
	if math.Abs(sum.FrozenReservedUSD-1.00) > 1e-9 || sum.RemainingUSD > 1e-9 {
		t.Fatalf("expected exact $1.00 reserved and $0 remaining, got %+v", sum)
	}
}
