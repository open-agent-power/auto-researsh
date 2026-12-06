package evalpack

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func sha256HexBytes(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

func TestValidateSecretsDirPassAndErrors(t *testing.T) {
	root := t.TempDir()
	repoRoot := filepath.Join(root, "repo")
	secretsDir := filepath.Join(root, "off_repo_secrets")
	if err := os.MkdirAll(repoRoot, 0o755); err != nil {
		t.Fatal(err)
	}

	tasks := []TaskSpec{
		{
			TaskID:   "py_task_1",
			Language: "python",
			Split:    "dev",
		},
		{
			TaskID:   "go_task_1",
			Language: "go",
			Split:    "dev",
		},
		{
			TaskID:   "js_smoke_1",
			Language: "javascript",
			Split:    "smoke",
		},
	}

	pyDir := filepath.Join(secretsDir, "dev", "py_task_1")
	goDir := filepath.Join(secretsDir, "dev", "go_task_1")
	if err := os.MkdirAll(pyDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(goDir, 0o755); err != nil {
		t.Fatal(err)
	}

	pyHidden := []byte("import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n")
	if err := os.WriteFile(filepath.Join(pyDir, "test_hidden.py"), pyHidden, 0o644); err != nil {
		t.Fatal(err)
	}
	goHidden := []byte("package pkg\nimport \"testing\"\nfunc TestHidden(t *testing.T) {}\n")
	if err := os.WriteFile(filepath.Join(goDir, "pkg_hidden_test.go"), goHidden, 0o644); err != nil {
		t.Fatal(err)
	}

	manifest := HiddenManifest{
		SchemaVersion:   SchemaVersionHiddenManifest,
		TaskID:          "py_task_1",
		Split:           "dev",
		Language:        "python",
		HiddenFiles:     map[string]string{"test_hidden.py": sha256HexBytes(pyHidden)},
		VerifyBaseFails: true,
	}
	mBytes, _ := json.Marshal(manifest)
	if err := os.WriteFile(filepath.Join(pyDir, "hidden_manifest.json"), mBytes, 0o644); err != nil {
		t.Fatal(err)
	}

	// Valid off-repo secrets dir filtered to dev passes.
	rep, err := ValidateSecretsDir(tasks, secretsDir, repoRoot, "dev")
	if err != nil {
		t.Fatalf("ValidateSecretsDir(dev) failed: %v", err)
	}
	if !rep.OK || rep.CheckedTasks != 2 || rep.TasksWithManifest != 1 {
		t.Fatalf("unexpected report: %+v", rep)
	}

	// Inside-repo rejection (direct subdirectory, equal path, and symlink escaping into repo).
	insideSecrets := filepath.Join(repoRoot, "eval_secrets")
	if _, err := ValidateSecretsDir(tasks, insideSecrets, repoRoot, "dev"); !errors.Is(err, ErrSecretsInsideRepo) {
		t.Fatalf("expected ErrSecretsInsideRepo for inside dir, got %v", err)
	}
	if _, err := ValidateSecretsDir(tasks, repoRoot, repoRoot, "dev"); !errors.Is(err, ErrSecretsInsideRepo) {
		t.Fatalf("expected ErrSecretsInsideRepo for repoRoot == secretsDir, got %v", err)
	}
	symlinkInside := filepath.Join(root, "symlink_to_repo_secrets")
	if err := os.MkdirAll(insideSecrets, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(insideSecrets, symlinkInside); err == nil {
		if _, err := ValidateSecretsDir(tasks, symlinkInside, repoRoot, "dev"); !errors.Is(err, ErrSecretsInsideRepo) {
			t.Fatalf("expected ErrSecretsInsideRepo for symlink into repo, got %v", err)
		}
	}

	// Missing task dir (smoke task wasn't staged).
	if _, err := ValidateSecretsDir(tasks, secretsDir, repoRoot, ""); !errors.Is(err, ErrInvalidSecrets) {
		t.Fatalf("expected ErrInvalidSecrets when smoke task dir missing, got %v", err)
	}

	// Wrong-language hidden file in go_task_1 (remove *_test.go, leave *.py).
	if err := os.Remove(filepath.Join(goDir, "pkg_hidden_test.go")); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(goDir, "wrong.py"), []byte("pass\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := ValidateSecretsDir(tasks, secretsDir, repoRoot, "dev"); !errors.Is(err, ErrInvalidSecrets) {
		t.Fatalf("expected ErrInvalidSecrets for wrong-language test file, got %v", err)
	}
	// Restore go hidden test.
	if err := os.WriteFile(filepath.Join(goDir, "pkg_hidden_test.go"), goHidden, 0o644); err != nil {
		t.Fatal(err)
	}

	// Corrupted hidden_files sha256 in hidden_manifest.json fails.
	manifest.HiddenFiles["test_hidden.py"] = strings.Repeat("f", 64)
	badBytes, _ := json.Marshal(manifest)
	if err := os.WriteFile(filepath.Join(pyDir, "hidden_manifest.json"), badBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := ValidateSecretsDir(tasks, secretsDir, repoRoot, "dev"); !errors.Is(err, ErrInvalidSecrets) {
		t.Fatalf("expected ErrInvalidSecrets for corrupted hidden_files sha256, got %v", err)
	}
}
