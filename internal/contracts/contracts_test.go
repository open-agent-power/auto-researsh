package contracts

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCanonicalJSONDeterministic(t *testing.T) {
	a := map[string]any{"b": 2, "a": "x<y>", "nested": map[string]any{"z": true, "m": 1}}
	b := map[string]any{"nested": map[string]any{"m": 1, "z": true}, "a": "x<y>", "b": 2}

	ha, err := CanonicalSHA256(a)
	if err != nil {
		t.Fatalf("CanonicalSHA256(a) failed: %v", err)
	}
	hb, err := CanonicalSHA256(b)
	if err != nil {
		t.Fatalf("CanonicalSHA256(b) failed: %v", err)
	}
	if ha != hb {
		t.Fatalf("canonical hashes differ: %s vs %s", ha, hb)
	}
	raw, _ := CanonicalJSON(a)
	want := `{"a":"x<y>","b":2,"nested":{"m":1,"z":true}}`
	if string(raw) != want {
		t.Fatalf("CanonicalJSON got %q want %q", string(raw), want)
	}
}

func TestVerifyRunDirValidAndTampered(t *testing.T) {
	tmp := t.TempDir()
	runID := "cp0-test-01"
	runDir := filepath.Join(tmp, runID)
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}

	resolvedBytes := []byte(`{"recipe_content_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","schema_version":"auto-research.resolved-recipe/v0.4"}`)
	resolvedPath := filepath.Join(runDir, "resolved_recipe.json")
	if err := os.WriteFile(resolvedPath, resolvedBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	resolvedHash := SHA256Bytes(resolvedBytes)

	patchBytes := []byte("diff --git a/foo.py b/foo.py\n")
	if err := os.WriteFile(filepath.Join(runDir, "solution.patch"), patchBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	patchHash := SHA256Bytes(patchBytes)

	taskInput := `{"run_id":"cp0-test-01","base_commit":"9c5c8676c4a16238af48c494cf66a6a4e4fc5286"}`
	if err := os.WriteFile(filepath.Join(runDir, "task_input.json"), []byte(taskInput), 0o644); err != nil {
		t.Fatal(err)
	}
	trace := `{"event":"recipe_frozen","resolved_recipe_sha256":"` + resolvedHash + `"}` + "\n"
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte(trace), 0o644); err != nil {
		t.Fatal(err)
	}
	lineage := `{"run_id":"cp0-test-01","recipe_content_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","resolved_recipe_sha256":"` + resolvedHash + `","repo_commit_sha":"73e848e71bcfab9e3eb02dc66364498c3ba578ed","patch_sha256":"` + patchHash + `"}`
	if err := os.WriteFile(filepath.Join(runDir, "lineage_receipt.json"), []byte(lineage), 0o644); err != nil {
		t.Fatal(err)
	}

	rep, err := VerifyRunDir(runDir)
	if err != nil {
		t.Fatalf("VerifyRunDir error: %v", err)
	}
	if !rep.OK {
		t.Fatalf("expected valid run dir to pass, got checks=%+v", rep.Checks)
	}

	// Tamper with solution.patch and verify I5 fails.
	if err := os.WriteFile(filepath.Join(runDir, "solution.patch"), []byte("tampered\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	rep2, err := VerifyRunDir(runDir)
	if err != nil {
		t.Fatalf("VerifyRunDir tampered error: %v", err)
	}
	if rep2.OK {
		t.Fatalf("expected tampered solution.patch to fail verification")
	}
}
