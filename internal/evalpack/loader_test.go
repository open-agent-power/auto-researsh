package evalpack

import (
	"errors"
	"path/filepath"
	"testing"
)

func TestLoadRealCatalogAndThreeGoldenCanaries(t *testing.T) {
	catPath := filepath.Join("..", "..", "eval_packs", "catalog.yaml")
	tasks, err := LoadCatalog(catPath)
	if err != nil {
		t.Fatalf("LoadCatalog failed: %v", err)
	}
	smoke, err := FilterBySplit(tasks, "smoke")
	if err != nil {
		t.Fatalf("FilterBySplit(smoke) failed: %v", err)
	}
	if len(smoke) < 3 {
		t.Fatalf("expected at least 3 golden canary smoke tasks, got %d", len(smoke))
	}
	for _, wantID := range []string{
		"more_itertools_exactly_n_negative",
		"go_bounded_queue_race_edge",
		"js_semver_range_matcher",
	} {
		spec, err := GetTask(smoke, wantID)
		if err != nil {
			t.Fatalf("missing smoke canary %s: %v", wantID, err)
		}
		if len(spec.PublicTestCmd) == 0 || spec.GroupID == "" {
			t.Fatalf("incomplete canary spec %+v", spec)
		}
	}
}

func TestCatalogGroupSplitLeakageAndValidation(t *testing.T) {
	leakedYAML := `
tasks:
  - task_id: t1
    domain: software-engineering
    language: python
    split: dev
    group_id: shared_repo
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    public_test_cmd: pytest -q
  - task_id: t2
    domain: software-engineering
    language: python
    split: sealed_holdout
    group_id: shared_repo
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    public_test_cmd: pytest -q
`
	if _, err := ParseCatalog([]byte(leakedYAML)); !errors.Is(err, ErrGroupSplitLeakage) {
		t.Fatalf("expected ErrGroupSplitLeakage, got %v", err)
	}

	dupYAML := `
tasks:
  - task_id: dup
    domain: software-engineering
    language: go
    split: smoke
    group_id: g1
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    public_test_cmd: go test ./...
  - task_id: dup
    domain: software-engineering
    language: go
    split: smoke
    group_id: g2
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    public_test_cmd: go test ./...
`
	if _, err := ParseCatalog([]byte(dupYAML)); !errors.Is(err, ErrInvalidCatalog) {
		t.Fatalf("expected ErrInvalidCatalog on duplicate task_id, got %v", err)
	}
}
