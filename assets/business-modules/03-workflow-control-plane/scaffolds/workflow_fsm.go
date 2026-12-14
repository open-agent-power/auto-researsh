package workflow

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"time"
)

type Stage string

const (
	StageIntake    Stage = "INTAKE"
	StagePreflight Stage = "PREFLIGHT"
	StageExecuting Stage = "EXECUTING"
	StageVerifying Stage = "VERIFYING"
	StageDelivered Stage = "DELIVERED"
	StageTripped   Stage = "TRIPPED"
)

var (
	ErrIllegalTransition = errors.New("workflow: illegal FSM stage transition")
	ErrApprovalBlocked   = errors.New("workflow: cannot approve unpassed or missing proof bundle")
)

var allowedTransitions = map[Stage]map[Stage]bool{
	StageIntake:    {StagePreflight: true, StageTripped: true},
	StagePreflight: {StageExecuting: true, StageTripped: true},
	StageExecuting: {StageVerifying: true, StageTripped: true},
	StageVerifying: {StageDelivered: true, StageExecuting: true, StageTripped: true},
	StageDelivered: {},
	StageTripped:   {},
}

type FSMStore struct {
	db *sql.DB
}

func NewFSMStore(db *sql.DB) *FSMStore {
	return &FSMStore{db: db}
}

// TransitionAndCheckpoint atomically validates stage transition, writes checkpoint, and appends SSE replay row.
func (s *FSMStore) TransitionAndCheckpoint(
	ctx context.Context,
	tenantID, runID, checkpointID string,
	attempt int,
	nextStage Stage,
	stateJSON string,
	now time.Time,
) error {
	conn, err := s.db.Conn(ctx)
	if err != nil {
		return err
	}
	defer conn.Close()

	if _, err := conn.ExecContext(ctx, "BEGIN IMMEDIATE"); err != nil {
		return err
	}
	committed := false
	defer func() {
		if !committed {
			_, _ = conn.ExecContext(context.Background(), "ROLLBACK")
		}
	}()

	var currentRaw string
	if err := conn.QueryRowContext(ctx,
		`SELECT current_stage FROM wf_runs WHERE run_id = ? AND tenant_id = ?`,
		runID, tenantID,
	).Scan(&currentRaw); err != nil {
		return err
	}
	cur := Stage(currentRaw)
	if !allowedTransitions[cur][nextStage] {
		return fmt.Errorf("%w: %s -> %s", ErrIllegalTransition, cur, nextStage)
	}

	ts := now.UTC().Format(time.RFC3339)
	if _, err := conn.ExecContext(ctx,
		`UPDATE wf_runs SET current_stage = ?, updated_at = ? WHERE run_id = ? AND tenant_id = ?`,
		string(nextStage), ts, runID, tenantID,
	); err != nil {
		return err
	}
	if _, err := conn.ExecContext(ctx,
		`INSERT INTO wf_checkpoints (checkpoint_id, tenant_id, run_id, attempt, stage, state_json, created_at)
		 VALUES (?, ?, ?, ?, ?, ?, ?)`,
		checkpointID, tenantID, runID, attempt, string(nextStage), stateJSON, ts,
	); err != nil {
		return err
	}
	if _, err := conn.ExecContext(ctx,
		`INSERT INTO wf_stream_events (tenant_id, run_id, event_type, payload_json, created_at)
		 VALUES (?, ?, 'workflow.run.checkpointed.v1', ?, ?)`,
		tenantID, runID, stateJSON, ts,
	); err != nil {
		return err
	}

	if _, err := conn.ExecContext(ctx, "COMMIT"); err != nil {
		return err
	}
	committed = true
	return nil
}
