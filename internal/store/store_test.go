package store

import (
	"errors"
	"math"
	"testing"
)

func TestConservativeBudgetAndIdempotency(t *testing.T) {
	dir := t.TempDir()
	st, err := OpenFileStore(dir, 1.00)
	if err != nil {
		t.Fatalf("OpenFileStore: %v", err)
	}

	// Reserve req-1 ($0.40) and settle at $0.15.
	if _, err := st.ReserveBudget("run-1", "req-1", 0.40); err != nil {
		t.Fatalf("ReserveBudget req-1: %v", err)
	}
	if _, err := st.ReserveBudget("run-1", "req-1", 0.40); !errors.Is(err, ErrDuplicateRequest) {
		t.Fatalf("expected ErrDuplicateRequest on replay, got %v", err)
	}
	if _, err := st.SettleBudget("req-1", 0.15); err != nil {
		t.Fatalf("SettleBudget req-1: %v", err)
	}

	// Reserve req-2 ($0.60) and mark UNKNOWN_PENDING -> must stay conservatively frozen!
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

	// Circuit breaker must block a $0.30 reservation when only $0.25 remains.
	if _, err := st.ReserveBudget("run-1", "req-3", 0.30); !errors.Is(err, ErrBudgetExceeded) {
		t.Fatalf("expected ErrBudgetExceeded, got %v", err)
	}

	// Re-open from disk and verify durable recovery of state and events.
	st2, err := OpenFileStore(dir, 999.0) // persisted limit must not be silently reset
	if err != nil {
		t.Fatalf("reopen FileStore: %v", err)
	}
	sum2 := st2.BudgetSummary()
	if math.Abs(sum2.LimitUSD-1.00) > 1e-9 || math.Abs(sum2.FrozenUnknownUSD-0.60) > 1e-9 {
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
