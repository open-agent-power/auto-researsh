package oks

import (
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"testing"
)

var snapshotRefRe = regexp.MustCompile(`^dir_sha256:[0-9a-f]{64}$`)

func TestSnapshotDraftPromotionAndPrivacyIsolation(t *testing.T) {
	kbRoot := filepath.Join(t.TempDir(), "public-kb")
	privRoot := filepath.Join(t.TempDir(), "private-kb")

	// Empty wiki directory still yields deterministic valid dir_sha256 ref.
	emptyRef, err := SnapshotDir(filepath.Join(kbRoot, "wiki"))
	if err != nil || !snapshotRefRe.MatchString(emptyRef) {
		t.Fatalf("unexpected empty SnapshotDir: ref=%q err=%v", emptyRef, err)
	}

	// 1. Save draft that failed overfit check -> PromoteDraft must reject.
	_, err = SaveDraft(kbRoot, Candidate{
		CandidateID:         "OKS-TEST-OVERFIT",
		FailurePattern:      "worktree cache pollution",
		EvidenceRunIDs:      []string{"run-01"},
		ProposedAntiPattern: "isolate GOCACHE and TMPDIR per worktree",
		OverfitCheckPassed:  false,
	})
	if err != nil {
		t.Fatalf("SaveDraft failed: %v", err)
	}

	// Drafts must NEVER appear in Recall.
	preRecall, err := Recall(kbRoot, "run-1", "plan", "worktree cache", 3, false, "")
	if err != nil {
		t.Fatal(err)
	}
	if len(preRecall.RecalledItems) != 0 {
		t.Fatalf("unpromoted draft leaked into Recall: %+v", preRecall.RecalledItems)
	}

	if _, err := PromoteDraft(kbRoot, "OKS-TEST-OVERFIT", "chen"); !errors.Is(err, ErrOverfitCheckFailed) {
		t.Fatalf("expected ErrOverfitCheckFailed, got %v", err)
	}

	// 2. Save valid draft passing overfit check.
	_, err = SaveDraft(kbRoot, Candidate{
		CandidateID:         "OKS-TEST-CACHE",
		FailurePattern:      "并行 Worktree 编译缓存串扰",
		EvidenceRunIDs:      []string{"run-02"},
		ProposedAntiPattern: "isolate GOCACHE and TMPDIR per node and run git clean -fdx",
		OverfitCheckPassed:  true,
		Tags:                []string{"worktree", "cache"},
	})
	if err != nil {
		t.Fatal(err)
	}
	// Empty reviewer signoff must reject.
	if _, err := PromoteDraft(kbRoot, "OKS-TEST-CACHE", "   "); !errors.Is(err, ErrSignoffRequired) {
		t.Fatalf("expected ErrSignoffRequired, got %v", err)
	}

	// Valid Mode-B promotion moves card from drafts/ to wiki/.
	wikiPath, err := PromoteDraft(kbRoot, "OKS-TEST-CACHE", "alice")
	if err != nil {
		t.Fatalf("PromoteDraft failed: %v", err)
	}
	if _, err := os.Stat(wikiPath); err != nil {
		t.Fatalf("promoted wiki file missing: %v", err)
	}
	if _, err := os.Stat(filepath.Join(kbRoot, "drafts", "OKS-TEST-CACHE.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("draft should be removed after promotion")
	}

	// 3. Test English AND Chinese recall on promoted wiki card.
	enRecall, err := Recall(kbRoot, "run-3", "plan", "worktree cache", 3, false, privRoot)
	if err != nil {
		t.Fatal(err)
	}
	if len(enRecall.RecalledItems) != 1 || enRecall.RecalledItems[0].CandidateID != "OKS-TEST-CACHE" || enRecall.RecalledItems[0].Score <= 0 {
		t.Fatalf("unexpected EN recall: %+v", enRecall)
	}
	zhRecall, err := Recall(kbRoot, "run-4", "plan", "编译缓存", 3, false, privRoot)
	if err != nil {
		t.Fatal(err)
	}
	if len(zhRecall.RecalledItems) != 1 || zhRecall.RecalledItems[0].Score <= 0 {
		t.Fatalf("unexpected ZH recall: %+v", zhRecall)
	}

	// 4. Add private promoted card and verify allow_private gate.
	if _, err := SaveDraft(privRoot, Candidate{
		CandidateID:         "OKS-PRIV-01",
		FailurePattern:      "internal secret staging leak",
		EvidenceRunIDs:      []string{"priv-run-1"},
		ProposedAntiPattern: "mount AR_EVAL_SECRETS_DIR read-only outside worktree",
		OverfitCheckPassed:  true,
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := PromoteDraft(privRoot, "OKS-PRIV-01", "chen"); err != nil {
		t.Fatal(err)
	}

	// allowPrivate=false must NOT return private card and KBPrivateSnapshotRef must stay nil.
	noPriv, err := Recall(kbRoot, "run-5", "build", "secrets worktree", 5, false, privRoot)
	if err != nil {
		t.Fatal(err)
	}
	if noPriv.KBPrivateSnapshotRef != nil || len(noPriv.RecalledItems) != 1 || noPriv.RecalledItems[0].Source != "public" {
		t.Fatalf("private leakage when allowPrivate=false: %+v", noPriv)
	}

	// allowPrivate=true returns private card and sets KBPrivateSnapshotRef.
	withPriv, err := Recall(kbRoot, "run-6", "build", "secrets worktree", 5, true, privRoot)
	if err != nil {
		t.Fatal(err)
	}
	if withPriv.KBPrivateSnapshotRef == nil || !snapshotRefRe.MatchString(*withPriv.KBPrivateSnapshotRef) || len(withPriv.RecalledItems) != 2 {
		t.Fatalf("expected both public+private cards and private snapshot ref, got %+v", withPriv)
	}
}

func TestModelTierFilteringDeprecationAndRealDraftAudit(t *testing.T) {
	kbRoot := filepath.Join(t.TempDir(), "kb")

	if _, err := SaveDraft(kbRoot, Candidate{
		CandidateID:         "OKS-TIER-32B",
		FailurePattern:      "prefix cache drift on 32b",
		EvidenceRunIDs:      []string{"run-32b"},
		ProposedAntiPattern: "pin system prefix for local-32b",
		OverfitCheckPassed:  true,
		ApplicabilityScope:  map[string]any{"model_tier": "local-32b", "deprecated": false},
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := PromoteDraft(kbRoot, "OKS-TIER-32B", "chen"); err != nil {
		t.Fatal(err)
	}

	if _, err := SaveDraft(kbRoot, Candidate{
		CandidateID:         "OKS-TIER-ALL",
		FailurePattern:      "prefix cache drift all tiers",
		EvidenceRunIDs:      []string{"run-all"},
		ProposedAntiPattern: "keep static messages immutable",
		OverfitCheckPassed:  true,
		ApplicabilityScope:  map[string]any{"model_tier": "all"},
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := PromoteDraft(kbRoot, "OKS-TIER-ALL", "chen"); err != nil {
		t.Fatal(err)
	}

	// Filtering by "frontier" skips "local-32b" while keeping "all".
	frontierRes, err := RecallWithOptions(kbRoot, RecallOptions{
		Query:     "prefix cache",
		TopK:      5,
		ModelTier: "frontier",
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(frontierRes.RecalledItems) != 1 || frontierRes.RecalledItems[0].CandidateID != "OKS-TIER-ALL" {
		t.Fatalf("expected only OKS-TIER-ALL for frontier tier, got %+v", frontierRes.RecalledItems)
	}

	// Deprecate OKS-TIER-32B and confirm it moves out of wiki/ into deprecated/.
	depPath, err := DeprecateCard(kbRoot, "OKS-TIER-32B", "superseded by built-in prefix compiler", "chen")
	if err != nil {
		t.Fatalf("DeprecateCard failed: %v", err)
	}
	if _, err := os.Stat(depPath); err != nil {
		t.Fatalf("expected deprecated card at %s: %v", depPath, err)
	}
	afterDep, err := RecallWithOptions(kbRoot, RecallOptions{
		Query:     "prefix cache",
		TopK:      5,
		ModelTier: "local-32b",
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(afterDep.RecalledItems) != 1 || afterDep.RecalledItems[0].CandidateID != "OKS-TIER-ALL" {
		t.Fatalf("deprecated card must be excluded from Recall, got %+v", afterDep.RecalledItems)
	}

	// Audit real kb/oks/drafts/*.json in the repository.
	items, err := AuditDrafts(filepath.Join("..", "..", "kb", "oks"))
	if err != nil {
		t.Fatalf("AuditDrafts(kb/oks) failed: %v", err)
	}
	if len(items) < 4 {
		t.Fatalf("expected >=4 unpromoted drafts in kb/oks/drafts, got %d", len(items))
	}
}
