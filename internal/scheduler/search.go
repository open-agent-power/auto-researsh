package scheduler

import (
	"context"
	"fmt"
	"math"
	"os/exec"
	"sort"
	"strings"
	"sync"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
	"github.com/open-agent-power/auto-research-agentarts/internal/store"
)

// BranchEvalMetrics is returned by a branch worker after attempting a candidate repair inside its isolated worktree.
type BranchEvalMetrics struct {
	CompilePassed    bool
	PublicTestPassed bool
	CriticAlignment  float64 // [0.0, 1.0] soft root-cause alignment score
	Summary          string
}

// BranchFunc executes one candidate exploration branch inside an isolated Git worktree.
type BranchFunc func(ctx context.Context, branchIdx int, worktreeDir string) (BranchEvalMetrics, error)

// HybridScore decomposes the SWE-Search candidate value function into hard verification + soft critic - diff penalty.
type HybridScore struct {
	HardScore   float64 `json:"hard_score"`
	SoftScore   float64 `json:"soft_score"`
	DiffLines   int     `json:"diff_lines"`
	DiffPenalty float64 `json:"diff_penalty"`
	TotalScore  float64 `json:"total_score"`
}

// BranchOutcome records the full audit trail and patch digest for one K-branch tree search arm.
type BranchOutcome struct {
	BranchID      string                `json:"branch_id"`
	BranchIndex   int                   `json:"branch_index"`
	BuildCacheDir string                `json:"build_cache_dir,omitempty"`
	Pruned        bool                  `json:"pruned"`
	PruneReason   string                `json:"prune_reason,omitempty"`
	Violations    []stopgates.Violation `json:"violations,omitempty"`
	Patch         []byte                `json:"-"`
	PatchSHA256   string                `json:"patch_sha256,omitempty"`
	Score         HybridScore           `json:"score"`
	Summary       string                `json:"summary,omitempty"`
}

// TreeSearchConfig configures K-branch parallel exploration for a single task.
type TreeSearchConfig struct {
	RunID          string
	BaseCommit     string
	BranchesK      int
	MaxConcurrency int
	StopGates      stopgates.Config
	Pool           *WorktreePool
	Store          store.Store
}

// TreeSearchResult contains all explored branches and the winning unpruned candidate (if any).
type TreeSearchResult struct {
	Branches []BranchOutcome `json:"branches"`
	Winner   *BranchOutcome  `json:"winner,omitempty"`
}

// ComputeHybridScore evaluates HardScore (0 or 1), clamps SoftScore to [0, 1], and applies a mild size penalty.
func ComputeHybridScore(compileOK, testsOK bool, violations int, criticAlignment float64, diffLines int) HybridScore {
	if violations > 0 || !compileOK || !testsOK {
		return HybridScore{
			HardScore:  0,
			SoftScore:  clamp01(criticAlignment),
			DiffLines:  diffLines,
			TotalScore: 0,
		}
	}
	soft := clamp01(criticAlignment)
	penalty := math.Min(0.15, float64(maxInt(0, diffLines))*0.002)
	total := 0.70*1.0 + 0.30*soft - penalty
	return HybridScore{
		HardScore:   1.0,
		SoftScore:   soft,
		DiffLines:   diffLines,
		DiffPenalty: penalty,
		TotalScore:  math.Round(total*1e6) / 1e6,
	}
}

func clamp01(v float64) float64 {
	if v < 0 {
		return 0
	}
	if v > 1 {
		return 1
	}
	return v
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// RunTreeSearch fans out K isolated Git worktree branches in parallel, prunes stop-gate or test failures,
// and selects the highest-scoring verified candidate patch.
func RunTreeSearch(ctx context.Context, cfg TreeSearchConfig, fn BranchFunc) (TreeSearchResult, error) {
	if cfg.Pool == nil {
		return TreeSearchResult{}, fmt.Errorf("WorktreePool is required")
	}
	k := cfg.BranchesK
	if k < 1 {
		k = 1
	}
	conc := cfg.MaxConcurrency
	if conc < 1 {
		conc = k
	}

	outcomes := make([]BranchOutcome, k)
	sem := make(chan struct{}, conc)
	var wg sync.WaitGroup

	for idx := 0; idx < k; idx++ {
		wg.Add(1)
		go func(bIdx int) {
			defer wg.Done()
			sem <- struct{}{}
			defer func() { <-sem }()

			branchID := fmt.Sprintf("%s-b%d", cfg.RunID, bIdx)
			node, err := cfg.Pool.AcquireNode(ctx, branchID, cfg.BaseCommit)
			if err != nil {
				outcomes[bIdx] = BranchOutcome{
					BranchID:    branchID,
					BranchIndex: bIdx,
					Pruned:      true,
					PruneReason: fmt.Sprintf("worktree_acquire_error: %v", err),
				}
				return
			}
			wtDir := node.WorktreeDir
			defer func() { _ = cfg.Pool.Release(context.Background(), wtDir) }()

			branchCtx := WithNodeBuildCache(ctx, node.BuildCacheDir)
			metrics, runErr := fn(branchCtx, bIdx, wtDir)
			if runErr != nil {
				outcomes[bIdx] = BranchOutcome{
					BranchID:      branchID,
					BranchIndex:   bIdx,
					BuildCacheDir: node.BuildCacheDir,
					Pruned:        true,
					PruneReason:   fmt.Sprintf("branch_error: %v", runErr),
					Summary:       metrics.Summary,
				}
				return
			}

			changes, diffErr := stopgates.InspectWorkspaceChanges(ctx, wtDir, cfg.BaseCommit)
			if diffErr != nil {
				outcomes[bIdx] = BranchOutcome{
					BranchID:    branchID,
					BranchIndex: bIdx,
					Pruned:      true,
					PruneReason: fmt.Sprintf("inspect_diff_error: %v", diffErr),
				}
				return
			}
			violations := stopgates.Evaluate(cfg.StopGates, changes, cfg.Store, cfg.RunID)
			diffLines := 0
			for _, ch := range changes {
				if strings.TrimSpace(ch.AddedText) != "" {
					diffLines += len(strings.Split(strings.TrimSpace(ch.AddedText), "\n"))
				}
				if strings.TrimSpace(ch.RemovedText) != "" {
					diffLines += len(strings.Split(strings.TrimSpace(ch.RemovedText), "\n"))
				}
			}

			patchCmd := exec.CommandContext(ctx, "git", "-c", "core.autocrlf=false", "diff", "--binary", cfg.BaseCommit, "--")
			patchCmd.Dir = wtDir
			patchBytes, _ := patchCmd.Output()

			score := ComputeHybridScore(metrics.CompilePassed, metrics.PublicTestPassed, len(violations), metrics.CriticAlignment, diffLines)
			pruned := false
			reason := ""
			switch {
			case len(violations) > 0:
				pruned = true
				reason = fmt.Sprintf("stop_gate_blocked:%s", violations[0].Gate)
			case len(patchBytes) == 0:
				pruned = true
				reason = "empty_patch"
			case !metrics.CompilePassed:
				pruned = true
				reason = "compile_failed"
			case !metrics.PublicTestPassed:
				pruned = true
				reason = "public_test_failed"
			}

			out := BranchOutcome{
				BranchID:      branchID,
				BranchIndex:   bIdx,
				BuildCacheDir: node.BuildCacheDir,
				Pruned:        pruned,
				PruneReason:   reason,
				Violations:    violations,
				Score:         score,
				Summary:       metrics.Summary,
			}
			if !pruned {
				out.Patch = patchBytes
				out.PatchSHA256 = contracts.SHA256Bytes(patchBytes)
			}
			outcomes[bIdx] = out
		}(idx)
	}
	wg.Wait()

	var valid []BranchOutcome
	for _, o := range outcomes {
		if !o.Pruned {
			valid = append(valid, o)
		}
	}
	sort.SliceStable(valid, func(i, j int) bool {
		if valid[i].Score.TotalScore != valid[j].Score.TotalScore {
			return valid[i].Score.TotalScore > valid[j].Score.TotalScore
		}
		return valid[i].BranchIndex < valid[j].BranchIndex
	})

	var winner *BranchOutcome
	if len(valid) > 0 {
		w := valid[0]
		winner = &w
	}
	if cfg.Store != nil {
		winID := ""
		if winner != nil {
			winID = winner.BranchID
		}
		_, _ = cfg.Store.AppendEvent(cfg.RunID, "swe_search_completed", map[string]any{
			"branches_k":   k,
			"valid_count":  len(valid),
			"winner_id":    winID,
		})
	}
	return TreeSearchResult{
		Branches: outcomes,
		Winner:   winner,
	}, nil
}
