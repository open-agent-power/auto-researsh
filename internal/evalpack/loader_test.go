package evalpack

import (
	"errors"
	"fmt"
	"path/filepath"
	"strings"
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
	validSHA := strings.Repeat("a", 64)
	leakedYAML := fmt.Sprintf(`
tasks:
  - task_id: t1
    domain: software-engineering
    language: python
    split: dev
    group_id: shared_repo
    repo_url: https://github.com/example/shared_repo.git
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    owned_paths: [src/mod.py]
    public_test_cmd: python3 -m unittest -q
  - task_id: t2
    domain: software-engineering
    language: python
    split: sealed_holdout
    group_id: shared_repo
    repo_url: https://github.com/example/shared_repo.git
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    owned_paths: [src/mod.py]
    public_test_cmd: python3 -m unittest -q
`, validSHA, validSHA)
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

func TestCatalogValidationNegativeCasesAndOptionalFields(t *testing.T) {
	validSHA := strings.Repeat("b", 64)

	cases := []struct {
		name string
		yaml string
	}{
		{
			name: "missing_repo_url_in_dev",
			yaml: fmt.Sprintf(`
tasks:
  - task_id: t_no_url
    domain: software-engineering
    language: python
    split: dev
    group_id: g_no_url
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    owned_paths: [a.py]
    public_test_cmd: python3 -m unittest -q
`, validSHA),
		},
		{
			name: "bare_repo_url_in_dev",
			yaml: fmt.Sprintf(`
tasks:
  - task_id: t_bad_url
    domain: software-engineering
    language: python
    split: dev
    group_id: g_bad_url
    repo_url: github.com/org/repo
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    owned_paths: [a.py]
    public_test_cmd: python3 -m unittest -q
`, validSHA),
		},
		{
			name: "missing_upstream_sha_in_dev",
			yaml: `
tasks:
  - task_id: t_no_sha
    domain: software-engineering
    language: go
    split: dev
    group_id: g_no_sha
    repo_url: https://github.com/org/repo.git
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    owned_paths: [a.go]
    public_test_cmd: go test ./...
`,
		},
		{
			name: "bad_upstream_sha_even_in_smoke",
			yaml: `
tasks:
  - task_id: t_bad_sha
    domain: software-engineering
    language: go
    split: smoke
    group_id: g_bad_sha
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: not-a-64-hex-digest
    public_test_cmd: go test ./...
`,
		},
		{
			name: "missing_owned_paths_in_dev",
			yaml: fmt.Sprintf(`
tasks:
  - task_id: t_no_owned
    domain: software-engineering
    language: go
    split: dev
    group_id: g_no_owned
    repo_url: https://github.com/org/repo.git
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    public_test_cmd: go test ./...
`, validSHA),
		},
		{
			name: "invalid_language",
			yaml: `
tasks:
  - task_id: t_bad_lang
    domain: software-engineering
    language: ruby
    split: smoke
    group_id: g_bad_lang
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    public_test_cmd: rspec
`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ParseCatalog([]byte(tc.yaml)); !errors.Is(err, ErrInvalidCatalog) {
				t.Fatalf("expected ErrInvalidCatalog for %s, got %v", tc.name, err)
			}
		})
	}

	// Verify optional problem_statement and allowed_commands fields parse cleanly.
	withOptional := fmt.Sprintf(`
tasks:
  - task_id: t_opt
    domain: software-engineering
    language: python
    split: dev
    group_id: g_opt
    repo_url: https://github.com/org/repo.git
    base_commit: 9c5c8676c4a16238af48c494cf66a6a4e4fc5286
    upstream_source_sha256: %s
    owned_paths: [pkg/mod.py]
    public_test_cmd: [python3, -m, unittest, -q]
    problem_statement: Fix edge case on empty input
    allowed_commands: [python3, git]
`, validSHA)
	specs, err := ParseCatalog([]byte(withOptional))
	if err != nil {
		t.Fatalf("ParseCatalog with optional fields failed: %v", err)
	}
	if specs[0].ProblemStatement != "Fix edge case on empty input" {
		t.Fatalf("unexpected ProblemStatement: %q", specs[0].ProblemStatement)
	}
	if len(specs[0].AllowedCommands) != 2 || specs[0].AllowedCommands[0] != "python3" {
		t.Fatalf("unexpected AllowedCommands: %v", specs[0].AllowedCommands)
	}
}

func TestValidateVertical1(t *testing.T) {
	validSHA := strings.Repeat("c", 64)
	makeDev := func(i int, lang, group string) TaskSpec {
		return TaskSpec{
			TaskID:               fmt.Sprintf("dev_%02d", i),
			Domain:               "software-engineering",
			Language:             lang,
			Split:                "dev",
			GroupID:              group,
			RepoURL:              fmt.Sprintf("https://github.com/example/%s.git", group),
			BaseCommit:           strings.Repeat("1", 40),
			UpstreamSourceSHA256: validSHA,
			OwnedPaths:           []string{"src/file.txt"},
			PublicTestCmd:        []string{"true"},
		}
	}

	var specs []TaskSpec
	specs = append(specs, TaskSpec{
		TaskID:        "more_itertools_exactly_n_negative",
		Domain:        "software-engineering",
		Language:      "python",
		Split:         "smoke",
		GroupID:       "more_itertools",
		BaseCommit:    strings.Repeat("9", 40),
		PublicTestCmd: []string{"python3", "-m", "unittest"},
	})
	for i := 0; i < 8; i++ {
		specs = append(specs, makeDev(i, "python", fmt.Sprintf("py_repo_%02d", i)))
	}
	for i := 8; i < 15; i++ {
		specs = append(specs, makeDev(i, "go", fmt.Sprintf("go_repo_%02d", i)))
	}
	if err := ValidateVertical1(specs, 15); err != nil {
		t.Fatalf("ValidateVertical1 failed on valid 15-task pack: %v", err)
	}

	// Fewer than minDevTasks fails.
	if err := ValidateVertical1(specs[:14], 15); !errors.Is(err, ErrInvalidCatalog) {
		t.Fatalf("expected ErrInvalidCatalog for <15 dev tasks, got %v", err)
	}

	// Smoke group overlap into dev fails with ErrGroupSplitLeakage.
	leakedSmoke := append([]TaskSpec(nil), specs...)
	leakedSmoke[1] = makeDev(0, "python", "more_itertools")
	if err := ValidateVertical1(leakedSmoke, 15); !errors.Is(err, ErrGroupSplitLeakage) {
		t.Fatalf("expected ErrGroupSplitLeakage for smoke/dev overlap, got %v", err)
	}

	// Duplicate group_id within dev fails with ErrGroupSplitLeakage.
	dupDev := append([]TaskSpec(nil), specs...)
	dupDev[2] = makeDev(1, "python", "py_repo_00")
	if err := ValidateVertical1(dupDev, 15); !errors.Is(err, ErrGroupSplitLeakage) {
		t.Fatalf("expected ErrGroupSplitLeakage for duplicate dev group_id, got %v", err)
	}

	// Python-only dev split fails.
	var pyOnly []TaskSpec
	for i := 0; i < 15; i++ {
		pyOnly = append(pyOnly, makeDev(i, "python", fmt.Sprintf("py_only_%02d", i)))
	}
	if err := ValidateVertical1(pyOnly, 15); !errors.Is(err, ErrInvalidCatalog) {
		t.Fatalf("expected ErrInvalidCatalog for missing go tasks, got %v", err)
	}
}
