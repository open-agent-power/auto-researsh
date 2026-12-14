package jobs

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"errors"
	"time"
)

var (
	ErrNoJobAvailable = errors.New("jobs: no claimable job ready")
	ErrStaleLease     = errors.New("jobs: lease token expired or superseded")
)

type ClaimedJob struct {
	JobID       string
	TenantID    string
	QueueName   string
	JobType     string
	PayloadJSON string
	Attempt     int
	MaxAttempts int
	LeaseToken  string
}

type QueueStore struct {
	db *sql.DB
}

func NewQueueStore(db *sql.DB) *QueueStore {
	return &QueueStore{db: db}
}

// ComputeBackoff returns bounded exponential backoff for a 1-based attempt number.
func ComputeBackoff(attempt int, base, maxDelay time.Duration) time.Duration {
	if attempt < 1 {
		attempt = 1
	}
	if base <= 0 {
		base = 2 * time.Second
	}
	if maxDelay <= 0 {
		maxDelay = 5 * time.Minute
	}
	shift := attempt - 1
	if shift > 10 {
		shift = 10
	}
	d := base << shift
	if d > maxDelay || d <= 0 {
		return maxDelay
	}
	return d
}

// ClaimNextWithLease atomically claims a ready or lease-expired job under BEGIN IMMEDIATE.
func (q *QueueStore) ClaimNextWithLease(
	ctx context.Context,
	queueName, workerID string,
	leaseTTL time.Duration,
	now time.Time,
) (ClaimedJob, error) {
	if leaseTTL < 5*time.Second {
		leaseTTL = 30 * time.Second
	}
	tokenBytes := make([]byte, 12)
	if _, err := rand.Read(tokenBytes); err != nil {
		return ClaimedJob{}, err
	}
	leaseToken := "lease_" + hex.EncodeToString(tokenBytes)
	nowStr := now.UTC().Format(time.RFC3339)
	expStr := now.UTC().Add(leaseTTL).Format(time.RFC3339)

	conn, err := q.db.Conn(ctx)
	if err != nil {
		return ClaimedJob{}, err
	}
	defer conn.Close()

	if _, err := conn.ExecContext(ctx, "BEGIN IMMEDIATE"); err != nil {
		return ClaimedJob{}, err
	}
	committed := false
	defer func() {
		if !committed {
			_, _ = conn.ExecContext(context.Background(), "ROLLBACK")
		}
	}()

	var job ClaimedJob
	err = conn.QueryRowContext(ctx,
		`SELECT job_id, tenant_id, queue_name, job_type, payload_json, attempt_count, max_attempts
		 FROM async_jobs
		 WHERE queue_name = ?
		   AND ((state IN ('pending', 'retry_wait') AND run_after <= ?)
		     OR (state = 'leased' AND lease_expires_at <= ?))
		 ORDER BY run_after ASC, created_at ASC
		 LIMIT 1`,
		queueName, nowStr, nowStr,
	).Scan(&job.JobID, &job.TenantID, &job.QueueName, &job.JobType, &job.PayloadJSON, &job.Attempt, &job.MaxAttempts)
	if errors.Is(err, sql.ErrNoRows) {
		return ClaimedJob{}, ErrNoJobAvailable
	}
	if err != nil {
		return ClaimedJob{}, err
	}

	res, err := conn.ExecContext(ctx,
		`UPDATE async_jobs
		 SET state = 'leased', attempt_count = attempt_count + 1,
		     lease_owner = ?, lease_token = ?, lease_expires_at = ?, updated_at = ?
		 WHERE job_id = ?`,
		workerID, leaseToken, expStr, nowStr, job.JobID,
	)
	if err != nil {
		return ClaimedJob{}, err
	}
	n, _ := res.RowsAffected()
	if n != 1 {
		return ClaimedJob{}, ErrStaleLease
	}

	if _, err := conn.ExecContext(ctx, "COMMIT"); err != nil {
		return ClaimedJob{}, err
	}
	committed = true
	job.Attempt++
	job.LeaseToken = leaseToken
	return job, nil
}
