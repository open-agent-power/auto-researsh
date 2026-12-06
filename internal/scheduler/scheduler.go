package scheduler

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"sync"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// SlotStatus represents the durable execution state of one (Task x Config x Repeat) slot.
type SlotStatus string

const (
	SlotPending        SlotStatus = "PENDING"
	SlotRunning        SlotStatus = "RUNNING"
	SlotAwaitingSignal SlotStatus = "AWAITING_SIGNAL" // Parked at zero compute waiting for Mode B human decision
	SlotAwaitingJob    SlotStatus = "AWAITING_JOB"    // Waiting on async GPU training / long compute heartbeat
	SlotCompleted      SlotStatus = "COMPLETED"
	SlotFailed         SlotStatus = "FAILED"
)

// Slot Spec defines one deterministic batch trial slot.
type SlotSpec struct {
	TaskID     string `json:"task_id"`
	ConfigID   string `json:"config_id"`
	RepeatIdx  int    `json:"repeat_idx"`
	BaseCommit string `json:"base_commit"`
	RepoPath   string `json:"repo_path,omitempty"`
}

// SlotID returns the canonical deterministic key for a SlotSpec.
func (s SlotSpec) SlotID() string {
	return fmt.Sprintf("%s__%s__r%d", s.TaskID, s.ConfigID, s.RepeatIdx)
}

// SlotState persists the runtime progress and async signal/job metadata of a slot.
type SlotState struct {
	SlotID            string     `json:"slot_id"`
	Spec              SlotSpec   `json:"spec"`
	Status            SlotStatus `json:"status"`
	Attempts          int        `json:"attempts"`
	PendingSignalWhy  string     `json:"pending_signal_why,omitempty"`
	HumanResolution   string     `json:"human_resolution,omitempty"`
	ActiveJobID       string     `json:"active_job_id,omitempty"`
	LastHeartbeatAt   string     `json:"last_heartbeat_at,omitempty"`
	ResultPatchSHA256 string     `json:"result_patch_sha256,omitempty"`
	LastError         string     `json:"last_error,omitempty"`
	UpdatedAt         string     `json:"updated_at"`
}

// SlotRunner executes one slot inside an isolated detached Git worktree.
type SlotRunner func(ctx context.Context, slot SlotState, worktreeDir string) (patchSHA256 string, err error)

// Config configures the durable multi-worktree batch scheduler.
type Config struct {
	StateDir       string
	MaxConcurrency int
	Pool           *WorktreePool
	Store          store.Store
	NowFn          func() time.Time
}

// Scheduler coordinates deterministic batch slots, disconnect recovery, Mode B signals, and job stall detection.
type Scheduler struct {
	mu             sync.Mutex
	statePath      string
	maxConcurrency int
	pool           *WorktreePool
	repoPools      map[string]*WorktreePool
	store          store.Store
	nowFn          func() time.Time
	slots          map[string]*SlotState
	order          []string
}

type persistedState struct {
	Order []string              `json:"order"`
	Slots map[string]*SlotState `json:"slots"`
}

// Open opens or resumes a Scheduler from StateDir/slots_state.json.
// Slots interrupted in RUNNING during a previous crash are safely returned to PENDING for clean worktree retry
// (while any already-reserved LLM calls remain conservatively frozen in store.Store).
func Open(cfg Config) (*Scheduler, error) {
	if cfg.StateDir == "" {
		return nil, fmt.Errorf("StateDir is required")
	}
	if err := os.MkdirAll(cfg.StateDir, 0o755); err != nil {
		return nil, err
	}
	conc := cfg.MaxConcurrency
	if conc < 1 {
		conc = 2
	}
	nowFn := cfg.NowFn
	if nowFn == nil {
		nowFn = func() time.Time { return time.Now().UTC() }
	}
	s := &Scheduler{
		statePath:      filepath.Join(cfg.StateDir, "slots_state.json"),
		maxConcurrency: conc,
		pool:           cfg.Pool,
		repoPools:      make(map[string]*WorktreePool),
		store:          cfg.Store,
		nowFn:          nowFn,
		slots:          make(map[string]*SlotState),
	}
	if raw, err := os.ReadFile(s.statePath); err == nil {
		var ps persistedState
		if err := json.Unmarshal(raw, &ps); err != nil {
			return nil, fmt.Errorf("parse slots_state.json: %w", err)
		}
		s.order = ps.Order
		if ps.Slots != nil {
			s.slots = ps.Slots
		}
		for _, st := range s.slots {
			if st.Status == SlotRunning {
				st.Status = SlotPending
				st.UpdatedAt = s.nowFn().Format(time.RFC3339Nano)
			}
		}
		if err := s.persistLocked(); err != nil {
			return nil, err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	return s, nil
}

// RegisterSlots idempotently registers a batch of (Task x Config x Repeat) slots without overwriting existing progress.
func (s *Scheduler) RegisterSlots(specs []SlotSpec) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.nowFn().Format(time.RFC3339Nano)
	for _, spec := range specs {
		id := spec.SlotID()
		if _, exists := s.slots[id]; exists {
			continue
		}
		s.slots[id] = &SlotState{
			SlotID:    id,
			Spec:      spec,
			Status:    SlotPending,
			UpdatedAt: now,
		}
		s.order = append(s.order, id)
	}
	return s.persistLocked()
}

// Snapshot returns a deterministic ordered copy of all slot states.
func (s *Scheduler) Snapshot() []SlotState {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]SlotState, 0, len(s.order))
	for _, id := range s.order {
		if st, ok := s.slots[id]; ok {
			out = append(out, *st)
		}
	}
	return out
}

// ResetFailedSlots moves FAILED slots back to PENDING for clean retry (leaving COMPLETED slots untouched).
func (s *Scheduler) ResetFailedSlots() (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.nowFn().Format(time.RFC3339Nano)
	resetCount := 0
	for _, id := range s.order {
		if st := s.slots[id]; st != nil && st.Status == SlotFailed {
			st.Status = SlotPending
			st.LastError = ""
			st.UpdatedAt = now
			resetCount++
		}
	}
	if resetCount == 0 {
		return 0, nil
	}
	return resetCount, s.persistLocked()
}

func (s *Scheduler) resolvePoolForSlot(spec SlotSpec) (*WorktreePool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if spec.RepoPath != "" {
		absRepo, err := filepath.Abs(spec.RepoPath)
		if err != nil {
			return nil, err
		}
		if s.pool != nil && filepath.Clean(s.pool.baseRepo) == filepath.Clean(absRepo) {
			return s.pool, nil
		}
		if cached, ok := s.repoPools[absRepo]; ok {
			return cached, nil
		}
		poolRoot := filepath.Join(filepath.Dir(s.statePath), ".worktrees", sanitizeNodeID(spec.TaskID))
		p, err := NewWorktreePool(absRepo, poolRoot)
		if err != nil {
			return nil, err
		}
		s.repoPools[absRepo] = p
		return p, nil
	}
	if s.pool != nil {
		return s.pool, nil
	}
	return nil, fmt.Errorf("WorktreePool or SlotSpec.RepoPath is required for slot %s", spec.SlotID())
}

// RunPending executes all PENDING slots concurrently across isolated Git worktrees,
// skipping COMPLETED, AWAITING_SIGNAL, and AWAITING_JOB slots on resume.
func (s *Scheduler) RunPending(ctx context.Context, runner SlotRunner) error {
	return s.RunPendingLimit(ctx, 0, runner)
}

// RunPendingLimit executes up to maxSlots PENDING slots (0 = all PENDING slots) across isolated Git worktrees.
func (s *Scheduler) RunPendingLimit(ctx context.Context, maxSlots int, runner SlotRunner) error {
	s.mu.Lock()
	var pendingIDs []string
	for _, id := range s.order {
		if st := s.slots[id]; st != nil && st.Status == SlotPending {
			st.Status = SlotRunning
			st.Attempts++
			st.UpdatedAt = s.nowFn().Format(time.RFC3339Nano)
			pendingIDs = append(pendingIDs, id)
			if maxSlots > 0 && len(pendingIDs) >= maxSlots {
				break
			}
		}
	}
	if err := s.persistLocked(); err != nil {
		s.mu.Unlock()
		return err
	}
	s.mu.Unlock()

	sem := make(chan struct{}, s.maxConcurrency)
	var wg sync.WaitGroup
	var firstErr error
	var errMu sync.Mutex

	for _, slotID := range pendingIDs {
		wg.Add(1)
		go func(id string) {
			defer wg.Done()
			sem <- struct{}{}
			defer func() { <-sem }()

			s.mu.Lock()
			slotCopy := *s.slots[id]
			s.mu.Unlock()

			pool, poolErr := s.resolvePoolForSlot(slotCopy.Spec)
			if poolErr != nil {
				s.finishSlot(id, SlotFailed, "", poolErr.Error())
				errMu.Lock()
				if firstErr == nil {
					firstErr = poolErr
				}
				errMu.Unlock()
				return
			}

			node, wtErr := pool.AcquireNode(ctx, id, slotCopy.Spec.BaseCommit)
			if wtErr != nil {
				s.finishSlot(id, SlotFailed, "", wtErr.Error())
				errMu.Lock()
				if firstErr == nil {
					firstErr = wtErr
				}
				errMu.Unlock()
				return
			}
			wtDir := node.WorktreeDir
			defer func() { _ = pool.Release(context.Background(), wtDir) }()

			slotCtx := WithNodeBuildCache(ctx, node.BuildCacheDir)
			patchSHA, runErr := runner(slotCtx, slotCopy, wtDir)
			if runErr != nil {
				// Preserve AWAITING_SIGNAL / AWAITING_JOB if the runner parked the slot mid-execution.
				s.mu.Lock()
				curStatus := s.slots[id].Status
				s.mu.Unlock()
				if curStatus == SlotAwaitingSignal || curStatus == SlotAwaitingJob {
					return
				}
				s.finishSlot(id, SlotFailed, "", runErr.Error())
				errMu.Lock()
				if firstErr == nil {
					firstErr = runErr
				}
				errMu.Unlock()
				return
			}
			s.finishSlot(id, SlotCompleted, patchSHA, "")
		}(slotID)
	}
	wg.Wait()
	return firstErr
}

func (s *Scheduler) finishSlot(id string, status SlotStatus, patchSHA, errMsg string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.slots[id]
	if !ok {
		return
	}
	st.Status = status
	st.ResultPatchSHA256 = patchSHA
	st.LastError = errMsg
	st.UpdatedAt = s.nowFn().Format(time.RFC3339Nano)
	_ = s.persistLocked()
	if s.store != nil {
		_, _ = s.store.AppendEvent(id, "slot_finished", map[string]any{
			"slot_id":      id,
			"status":       status,
			"attempts":     st.Attempts,
			"patch_sha256": patchSHA,
			"error":        errMsg,
		})
	}
}

// ParkAwaitingSignal suspends a slot waiting on a Mode B human decision (zero compute cost while parked).
func (s *Scheduler) ParkAwaitingSignal(slotID, reason string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.slots[slotID]
	if !ok {
		return fmt.Errorf("unknown slot %q", slotID)
	}
	st.Status = SlotAwaitingSignal
	st.PendingSignalWhy = reason
	st.UpdatedAt = s.nowFn().Format(time.RFC3339Nano)
	if s.store != nil {
		_, _ = s.store.AppendEvent(slotID, "slot_awaiting_signal", map[string]any{
			"slot_id": slotID,
			"reason":  reason,
		})
	}
	return s.persistLocked()
}

// DeliverHumanSignal records a Mode B human approval/resolution and wakes the slot back to PENDING.
func (s *Scheduler) DeliverHumanSignal(slotID, resolution string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.slots[slotID]
	if !ok {
		return fmt.Errorf("unknown slot %q", slotID)
	}
	if st.Status != SlotAwaitingSignal {
		return fmt.Errorf("slot %q is in status %s, not AWAITING_SIGNAL", slotID, st.Status)
	}
	st.HumanResolution = resolution
	st.PendingSignalWhy = ""
	st.Status = SlotPending
	st.UpdatedAt = s.nowFn().Format(time.RFC3339Nano)
	if s.store != nil {
		_, _ = s.store.AppendEvent(slotID, "human_signal_delivered", map[string]any{
			"slot_id":    slotID,
			"resolution": resolution,
		})
	}
	return s.persistLocked()
}

// ParkAwaitingJob transitions a slot into async long-running job tracking (e.g. Colab RFT LoRA training).
func (s *Scheduler) ParkAwaitingJob(slotID, jobID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.slots[slotID]
	if !ok {
		return fmt.Errorf("unknown slot %q", slotID)
	}
	now := s.nowFn().Format(time.RFC3339Nano)
	st.Status = SlotAwaitingJob
	st.ActiveJobID = jobID
	st.LastHeartbeatAt = now
	st.UpdatedAt = now
	if s.store != nil {
		_, _ = s.store.AppendEvent(slotID, "slot_awaiting_job", map[string]any{
			"slot_id": slotID,
			"job_id":  jobID,
		})
	}
	return s.persistLocked()
}

// RecordJobHeartbeat updates the heartbeat timestamp for an active async job.
func (s *Scheduler) RecordJobHeartbeat(slotID, jobID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.slots[slotID]
	if !ok {
		return fmt.Errorf("unknown slot %q", slotID)
	}
	if st.Status != SlotAwaitingJob || st.ActiveJobID != jobID {
		return fmt.Errorf("slot %q is not awaiting job %q", slotID, jobID)
	}
	now := s.nowFn().Format(time.RFC3339Nano)
	st.LastHeartbeatAt = now
	st.UpdatedAt = now
	return s.persistLocked()
}

// DetectStalledJobs identifies AWAITING_JOB slots whose last heartbeat exceeded stallTimeout (Stall Monitor).
func (s *Scheduler) DetectStalledJobs(stallTimeout time.Duration) []SlotState {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.nowFn()
	var stalled []SlotState
	for _, id := range s.order {
		st := s.slots[id]
		if st == nil || st.Status != SlotAwaitingJob || st.LastHeartbeatAt == "" {
			continue
		}
		hb, err := time.Parse(time.RFC3339Nano, st.LastHeartbeatAt)
		if err != nil {
			continue
		}
		if now.Sub(hb) > stallTimeout {
			stalled = append(stalled, *st)
		}
	}
	sort.Slice(stalled, func(i, j int) bool { return stalled[i].SlotID < stalled[j].SlotID })
	return stalled
}

func (s *Scheduler) persistLocked() error {
	ps := persistedState{
		Order: s.order,
		Slots: s.slots,
	}
	raw, err := json.MarshalIndent(ps, "", "  ")
	if err != nil {
		return err
	}
	tmp := s.statePath + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, s.statePath)
}
