package sweflow

import (
	"encoding/json"
	"errors"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestLoadProjectHarnessRepoRootAndValidation(t *testing.T) {
	repoRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}
	h, err := LoadProjectHarness(filepath.Join(repoRoot, "project-harness.json"))
	if err != nil {
		t.Fatalf("LoadProjectHarness(repo): %v", err)
	}
	if h.SchemaVersion != ProjectHarnessSchemaVersion {
		t.Fatalf("unexpected schema_version: %q", h.SchemaVersion)
	}
	if h.ProjectID != "auto-research-agentarts" || h.DomainPack != "swe" {
		t.Fatalf("unexpected harness identity: %+v", h)
	}
	if len(h.Gates) != 5 {
		t.Fatalf("expected 5 real L1/L2 gates, got %d", len(h.Gates))
	}
	if len(h.ImmutableJudgePaths) != 3 {
		t.Fatalf("expected 3 immutable judge paths, got %v", h.ImmutableJudgePaths)
	}
	if h.Budget.MaxRunUSD != 2.0 || h.Budget.DailyCapUSD != 10.0 || h.Budget.MaxConsecutiveSameError != 2 {
		t.Fatalf("unexpected budget defaults: %+v", h.Budget)
	}

	// Reject unsafe parent traversal, absolute immutable path, and empty test command.
	badCases := []struct {
		name string
		body string
	}{
		{
			name: "parent traversal immutable path",
			body: `{"schema_version":"auto-research.project-harness/v0.1","project_id":"p1","immutable_judge_paths":["../outside.py"],"commands":{"test":["go","test","./..."]}}`,
		},
		{
			name: "absolute immutable path",
			body: `{"schema_version":"auto-research.project-harness/v0.1","project_id":"p1","immutable_judge_paths":["/etc/passwd"],"commands":{"test":["go","test","./..."]}}`,
		},
		{
			name: "empty test command",
			body: `{"schema_version":"auto-research.project-harness/v0.1","project_id":"p1","commands":{"test":[]}}`,
		},
		{
			name: "empty gate argv",
			body: `{"schema_version":"auto-research.project-harness/v0.1","project_id":"p1","commands":{"test":["go","test"]},"gates":[{"level":"L1","name":"g1","argv":[]}]}`,
		},
		{
			name: "wrong schema version",
			body: `{"schema_version":"wrong/v9","project_id":"p1","commands":{"test":["go","test"]}}`,
		},
	}
	for _, tc := range badCases {
		p := filepath.Join(t.TempDir(), "project-harness.json")
		if err := os.WriteFile(p, []byte(tc.body), 0o644); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadProjectHarness(p); err == nil {
			t.Fatalf("case %q: expected validation error, got nil", tc.name)
		}
	}
}

func TestImmutableSnapshotCaptureAndTamperDetection(t *testing.T) {
	root := t.TempDir()
	singleFile := filepath.Join(root, "scripts", "judge.py")
	dirFile := filepath.Join(root, "vault", "enforcers", "rules.json")
	if err := os.MkdirAll(filepath.Dir(singleFile), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(dirFile), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(singleFile, []byte("print('immutable')\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(dirFile, []byte(`{"rules":[]}`), 0o644); err != nil {
		t.Fatal(err)
	}

	snap, err := CaptureImmutableSnapshot(root, []string{"scripts/judge.py", "vault/enforcers"})
	if err != nil {
		t.Fatalf("CaptureImmutableSnapshot: %v", err)
	}
	if len(snap.FileHashes) != 2 {
		t.Fatalf("expected 2 hashed files, got %d: %+v", len(snap.FileHashes), snap.FileHashes)
	}
	if err := VerifyImmutableSnapshot(root, snap); err != nil {
		t.Fatalf("expected clean snapshot verification, got %v", err)
	}

	// 1. Detect modification
	if err := os.WriteFile(singleFile, []byte("print('tampered')\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	err = VerifyImmutableSnapshot(root, snap)
	var tamperErr *TamperError
	if !errors.As(err, &tamperErr) || !strings.Contains(err.Error(), "modified scripts/judge.py") {
		t.Fatalf("expected TamperError for modified file, got %v", err)
	}
	// Restore file
	if err := os.WriteFile(singleFile, []byte("print('immutable')\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	// 2. Detect added file inside immutable directory
	extraFile := filepath.Join(root, "vault", "enforcers", "bypass.json")
	if err := os.WriteFile(extraFile, []byte(`{}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := VerifyImmutableSnapshot(root, snap); err == nil || !strings.Contains(err.Error(), "added vault/enforcers/bypass.json") {
		t.Fatalf("expected TamperError for added file, got %v", err)
	}
	if err := os.Remove(extraFile); err != nil {
		t.Fatal(err)
	}

	// 3. Detect deleted file
	if err := os.Remove(dirFile); err != nil {
		t.Fatal(err)
	}
	if err := VerifyImmutableSnapshot(root, snap); err == nil || !strings.Contains(err.Error(), "deleted vault/enforcers/rules.json") {
		t.Fatalf("expected TamperError for deleted file, got %v", err)
	}

	// 4. Reject unsafe paths on capture
	if _, err := CaptureImmutableSnapshot(root, []string{"../escape"}); err == nil {
		t.Fatal("expected error for parent traversal immutable path")
	}
	if _, err := CaptureImmutableSnapshot(root, []string{"/abs/path"}); err == nil {
		t.Fatal("expected error for absolute immutable path")
	}
}

func TestPricingCatalogRepoConfigAndEstimates(t *testing.T) {
	repoRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}
	cat, err := LoadPricingCatalog(filepath.Join(repoRoot, "config", "pricing-catalog.json"))
	if err != nil {
		t.Fatalf("LoadPricingCatalog: %v", err)
	}

	// Known prefix with cache savings: claude-sonnet-4-20250514 -> input $3/1M, cached $0.30/1M, output $15/1M
	est := cat.Estimate("claude-sonnet-4-20250514", 1_000_000, 600_000, 100_000)
	if est.PricingStatus != PricingStatusSettled || est.SettledUSD == nil {
		t.Fatalf("expected settled estimate for claude-sonnet-4, got %+v", est)
	}
	// uncached 400k * 3/1M = 1.20; cached 600k * 0.30/1M = 0.18; output 100k * 15/1M = 1.50 => 2.88
	if math.Abs(*est.SettledUSD-2.88) > 1e-6 {
		t.Fatalf("expected settled USD 2.88, got %.6f", *est.SettledUSD)
	}
	// cache saved: 600k * (3.00 - 0.30)/1M = 1.62
	if math.Abs(est.CacheSavedUSD-1.62) > 1e-6 {
		t.Fatalf("expected cache saved USD 1.62, got %.6f", est.CacheSavedUSD)
	}

	// local-vllm must settle at exact 0 USD
	localEst := cat.Estimate("local-vllm-qwen3-32b", 500_000, 100_000, 50_000)
	if localEst.PricingStatus != PricingStatusSettled || localEst.SettledUSD == nil || *localEst.SettledUSD != 0 {
		t.Fatalf("expected local-vllm settled at $0, got %+v", localEst)
	}

	// Unknown model MUST remain pending with nil SettledUSD (never fabricate a cost)
	unknownEst := cat.Estimate("custom-unlisted-model-v9", 100_000, 0, 20_000)
	if unknownEst.PricingStatus != PricingStatusPending || unknownEst.SettledUSD != nil || unknownEst.CacheSavedUSD != 0 {
		t.Fatalf("expected pending estimate with nil SettledUSD for unknown model, got %+v", unknownEst)
	}
}

func TestWriteNotifyReportAppendOnlyAndAtomicLatest(t *testing.T) {
	notifyDir := filepath.Join(t.TempDir(), "notify")
	// 2026-06-01T17:30:00Z is 2026-06-02 01:30:00 +08:00
	t1 := time.Date(2026, 6, 1, 17, 30, 0, 0, time.UTC)
	p1, err := WriteNotifyReport(notifyDir, "First run delivered", 1, "All 5 gates green.", t1)
	if err != nil {
		t.Fatalf("WriteNotifyReport #1: %v", err)
	}
	if !strings.HasSuffix(filepath.ToSlash(p1), "inbox/2026-06-02.md") {
		t.Fatalf("expected +08:00 date inbox/2026-06-02.md, got %s", p1)
	}

	t2 := time.Date(2026, 6, 1, 18, 0, 0, 0, time.UTC)
	p2, err := WriteNotifyReport(notifyDir, "Second run tripped", 2, "Anti-thrash fuse triggered.", t2)
	if err != nil {
		t.Fatalf("WriteNotifyReport #2: %v", err)
	}
	if p1 != p2 {
		t.Fatalf("expected same day append-only file, got %s vs %s", p1, p2)
	}

	mdBytes, err := os.ReadFile(p1)
	if err != nil {
		t.Fatalf("read inbox markdown: %v", err)
	}
	md := string(mdBytes)
	if !strings.Contains(md, "First run delivered") || !strings.Contains(md, "Second run tripped") {
		t.Fatalf("expected append-only inbox containing both reports, got:\n%s", md)
	}

	latestRaw, err := os.ReadFile(filepath.Join(notifyDir, "latest.json"))
	if err != nil {
		t.Fatalf("read latest.json: %v", err)
	}
	var latest NotifyLatest
	if err := json.Unmarshal(latestRaw, &latest); err != nil {
		t.Fatalf("unmarshal latest.json: %v", err)
	}
	if latest.Date != "2026-06-02" || latest.Path != "inbox/2026-06-02.md" || latest.Title != "Second run tripped" || latest.Items != 2 {
		t.Fatalf("unexpected latest.json payload: %+v", latest)
	}
	if !strings.HasSuffix(latest.UpdatedAt, "+08:00") {
		t.Fatalf("expected +08:00 offset in updated_at, got %q", latest.UpdatedAt)
	}
}
