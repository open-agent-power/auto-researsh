package billing

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"time"
)

var (
	ErrQuotaExceeded    = errors.New("billing: quota pool exhausted")
	ErrInvalidAmount    = errors.New("billing: micro_usd amount must be non-negative")
	ErrUnknownPending   = errors.New("billing: reservation is locked in unknown_pending")
	ErrInvalidIdemKey   = errors.New("billing: idempotency_key is required")
)

type Reservation struct {
	ReservationID     string
	PoolID            string
	TenantID          string
	EstimatedMicroUSD int64
	SettledMicroUSD   int64
	Status            string
}

type LedgerService struct {
	db *sql.DB
}

func NewLedgerService(db *sql.DB) *LedgerService {
	return &LedgerService{db: db}
}

// ReserveMicroUSD atomically reserves integer micro_usd under BEGIN IMMEDIATE and enforces idempotency.
func (s *LedgerService) ReserveMicroUSD(
	ctx context.Context,
	tenantID, poolID, runID, idempotencyKey, reservationID string,
	estimatedMicroUSD int64,
	now time.Time,
) (Reservation, error) {
	if estimatedMicroUSD < 0 {
		return Reservation{}, ErrInvalidAmount
	}
	if len(idempotencyKey) < 8 {
		return Reservation{}, ErrInvalidIdemKey
	}

	conn, err := s.db.Conn(ctx)
	if err != nil {
		return Reservation{}, err
	}
	defer conn.Close()

	if _, err := conn.ExecContext(ctx, "BEGIN IMMEDIATE"); err != nil {
		return Reservation{}, err
	}
	committed := false
	defer func() {
		if !committed {
			_, _ = conn.ExecContext(context.Background(), "ROLLBACK")
		}
	}()

	// Idempotent replay check before deducting pool balance.
	var existing Reservation
	err = conn.QueryRowContext(ctx,
		`SELECT reservation_id, pool_id, tenant_id, estimated_micro_usd, settled_micro_usd, status
		 FROM billing_reservations WHERE tenant_id = ? AND idempotency_key = ?`,
		tenantID, idempotencyKey,
	).Scan(&existing.ReservationID, &existing.PoolID, &existing.TenantID, &existing.EstimatedMicroUSD, &existing.SettledMicroUSD, &existing.Status)
	if err == nil {
		if _, err := conn.ExecContext(ctx, "COMMIT"); err != nil {
			return Reservation{}, err
		}
		committed = true
		return existing, nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Reservation{}, err
	}

	var limitMicroUSD, reservedMicroUSD, settledMicroUSD int64
	var poolStatus string
	err = conn.QueryRowContext(ctx,
		`SELECT limit_micro_usd, reserved_micro_usd, settled_micro_usd, status
		 FROM billing_quota_pools WHERE pool_id = ? AND tenant_id = ?`,
		poolID, tenantID,
	).Scan(&limitMicroUSD, &reservedMicroUSD, &settledMicroUSD, &poolStatus)
	if err != nil {
		return Reservation{}, err
	}
	available := limitMicroUSD - reservedMicroUSD - settledMicroUSD
	if poolStatus != "active" || available < estimatedMicroUSD {
		return Reservation{}, ErrQuotaExceeded
	}

	ts := now.UTC().Format(time.RFC3339)
	if _, err := conn.ExecContext(ctx,
		`UPDATE billing_quota_pools SET reserved_micro_usd = reserved_micro_usd + ?, updated_at = ?
		 WHERE pool_id = ? AND tenant_id = ?`,
		estimatedMicroUSD, ts, poolID, tenantID,
	); err != nil {
		return Reservation{}, err
	}
	if _, err := conn.ExecContext(ctx,
		`INSERT INTO billing_reservations
		 (reservation_id, pool_id, tenant_id, run_id, idempotency_key, estimated_micro_usd, settled_micro_usd, status, created_at, updated_at)
		 VALUES (?, ?, ?, ?, ?, ?, 0, 'reserved', ?, ?)`,
		reservationID, poolID, tenantID, runID, idempotencyKey, estimatedMicroUSD, ts, ts,
	); err != nil {
		return Reservation{}, err
	}
	if _, err := conn.ExecContext(ctx,
		`INSERT INTO billing_ledger_entries
		 (entry_id, pool_id, tenant_id, reservation_id, idempotency_key, entry_type, delta_micro_usd, created_at)
		 VALUES (?, ?, ?, ?, ?, 'reserve', ?, ?)`,
		fmt.Sprintf("led_%s_res", reservationID), poolID, tenantID, reservationID, idempotencyKey, estimatedMicroUSD, ts,
	); err != nil {
		return Reservation{}, err
	}

	if _, err := conn.ExecContext(ctx, "COMMIT"); err != nil {
		return Reservation{}, err
	}
	committed = true
	return Reservation{
		ReservationID:     reservationID,
		PoolID:            poolID,
		TenantID:          tenantID,
		EstimatedMicroUSD: estimatedMicroUSD,
		Status:            "reserved",
	}, nil
}
