package evalpack

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func runTestGit(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v failed: %v\n%s", args, err, string(out))
	}
	return strings.TrimSpace(string(out))
}

func initTestSourceRepo(t *testing.T) (repoDir, commitSHA string) {
	t.Helper()
	repoDir = filepath.Join(t.TempDir(), "src-repo")
	if err := os.MkdirAll(filepath.Join(repoDir, "pkg"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repoDir, "README.md"), []byte("# sample\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "mod.py"), []byte("def add(a, b):\n    return a + b\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runTestGit(t, repoDir, "init")
	runTestGit(t, repoDir, "config", "user.email", "test@example.com")
	runTestGit(t, repoDir, "config", "user.name", "Tester")
	runTestGit(t, repoDir, "add", ".")
	runTestGit(t, repoDir, "commit", "-m", "initial")
	commitSHA = runTestGit(t, repoDir, "rev-parse", "HEAD")
	return repoDir, commitSHA
}

func TestComputeSourceTreeSHA256DeterministicAndVerify(t *testing.T) {
	repoDir, baseCommit := initTestSourceRepo(t)
	runTestGit(t, repoDir, "remote", "add", "origin", "https://github.com/example/sample-repo.git")

	digest1, err := ComputeSourceTreeSHA256(repoDir, baseCommit)
	if err != nil {
		t.Fatalf("ComputeSourceTreeSHA256 failed: %v", err)
	}
	if !sha256Hex64Re.MatchString(digest1) {
		t.Fatalf("expected 64-char hex digest, got %q", digest1)
	}

	// Re-clone into a fresh directory and confirm identical hash regardless of mtime/directory.
	cloneDir := filepath.Join(t.TempDir(), "reclone")
	runTestGit(t, filepath.Dir(cloneDir), "clone", repoDir, cloneDir)
	digest2, err := ComputeSourceTreeSHA256(cloneDir, baseCommit)
	if err != nil {
		t.Fatalf("ComputeSourceTreeSHA256 on clone failed: %v", err)
	}
	if digest1 != digest2 {
		t.Fatalf("hash not deterministic across re-clones: %s != %s", digest1, digest2)
	}

	// VerifyTaskSource accepts normalized .git suffix difference.
	spec := TaskSpec{
		TaskID:               "sample_task",
		Domain:               "software-engineering",
		Language:             "python",
		Split:                "dev",
		GroupID:              "example_sample",
		RepoURL:              "https://github.com/example/sample-repo",
		BaseCommit:           baseCommit,
		UpstreamSourceSHA256: digest1,
		OwnedPaths:           []string{"pkg/mod.py"},
		PublicTestCmd:        []string{"python3", "-m", "unittest"},
	}
	if err := VerifyTaskSource(spec, repoDir); err != nil {
		t.Fatalf("VerifyTaskSource failed on matching repo: %v", err)
	}

	// Commit a file modification -> new commit has different tree digest.
	if err := os.WriteFile(filepath.Join(repoDir, "pkg", "mod.py"), []byte("def add(a, b):\n    return a - b\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runTestGit(t, repoDir, "add", "pkg/mod.py")
	runTestGit(t, repoDir, "commit", "-m", "modify file")
	newCommit := runTestGit(t, repoDir, "rev-parse", "HEAD")

	modifiedSpec := spec
	modifiedSpec.BaseCommit = newCommit
	if err := VerifyTaskSource(modifiedSpec, repoDir); !errors.Is(err, ErrSourceVerification) {
		t.Fatalf("expected ErrSourceVerification on modified tree, got %v", err)
	}

	// Mismatched upstream_source_sha256 fails.
	badSHASpec := spec
	badSHASpec.UpstreamSourceSHA256 = strings.Repeat("0", 64)
	if err := VerifyTaskSource(badSHASpec, repoDir); !errors.Is(err, ErrSourceVerification) {
		t.Fatalf("expected ErrSourceVerification on mismatched sha256, got %v", err)
	}

	// Missing commit fails.
	missingCommitSpec := spec
	missingCommitSpec.BaseCommit = strings.Repeat("f", 40)
	if err := VerifyTaskSource(missingCommitSpec, repoDir); !errors.Is(err, ErrSourceVerification) {
		t.Fatalf("expected ErrSourceVerification on missing commit, got %v", err)
	}

	// Mismatched remote.origin.url fails.
	runTestGit(t, repoDir, "remote", "set-url", "origin", "https://github.com/other/wrong-repo.git")
	if err := VerifyTaskSource(spec, repoDir); !errors.Is(err, ErrSourceVerification) {
		t.Fatalf("expected ErrSourceVerification on incompatible remote.origin.url, got %v", err)
	}
}
