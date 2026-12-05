package contracts

import (
	"context"
	"encoding/json"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
	"time"
)

type stubExecutor struct{ root string }

func (s stubExecutor) WorkspaceRoot() string                                     { return s.root }
func (s stubExecutor) ReadFile(context.Context, string) ([]byte, error)          { return nil, nil }
func (s stubExecutor) WriteFile(context.Context, string, []byte, fs.FileMode) error { return nil }
func (s stubExecutor) ListFiles(context.Context, string) ([]string, error)       { return nil, nil }
func (s stubExecutor) Exec(context.Context, ExecRequest) (ExecResult, error) {
	return ExecResult{Argv: []string{"true"}}, nil
}

func TestWorkspaceExecutorContract(t *testing.T) {
	var ex WorkspaceExecutor = stubExecutor{root: t.TempDir()}
	res, err := ex.Exec(context.Background(), ExecRequest{
		Argv:          []string{"go", "test"},
		BuildCacheDir: "/tmp/node-1-cache",
		Timeout:       5 * time.Second,
	})
	if err != nil || len(res.Argv) == 0 || ex.WorkspaceRoot() == "" {
		t.Fatalf("unexpected executor stub result: res=%+v err=%v", res, err)
	}
}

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

func TestVerifyRunDirPatchHashFromTraceAndBOM(t *testing.T) {
	tmp := t.TempDir()
	runID := "cp0-trace-patch"
	runDir := filepath.Join(tmp, runID)
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		t.Fatal(err)
	}

	resolvedBytes := []byte(`{"recipe_content_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","schema_version":"auto-research.resolved-recipe/v0.4"}`)
	if err := os.WriteFile(filepath.Join(runDir, "resolved_recipe.json"), resolvedBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	resolvedHash := SHA256Bytes(resolvedBytes)

	patchBytes := []byte("diff --git a/bar.py b/bar.py\n")
	if err := os.WriteFile(filepath.Join(runDir, "solution.patch"), patchBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	patchHash := SHA256Bytes(patchBytes)

	bom := []byte{0xef, 0xbb, 0xbf}
	taskInput := append(bom, []byte(`{"run_id":"cp0-trace-patch","base_commit":"9c5c8676c4a16238af48c494cf66a6a4e4fc5286"}`)...)
	if err := os.WriteFile(filepath.Join(runDir, "task_input.json"), taskInput, 0o644); err != nil {
		t.Fatal(err)
	}
	trace := append(bom, []byte(`{"event":"recipe_frozen","resolved_recipe_sha256":"`+resolvedHash+`"}`+"\n"+`{"event":"patch_exported","patch_sha256":"`+patchHash+`"}`+"\n")...)
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), trace, 0o644); err != nil {
		t.Fatal(err)
	}
	// Lineage receipt omits patch_sha256 (optional in schema); trace.jsonl carries it.
	lineage := `{"run_id":"cp0-trace-patch","recipe_content_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","repo_commit_sha":"73e848e71bcfab9e3eb02dc66364498c3ba578ed"}`
	if err := os.WriteFile(filepath.Join(runDir, "lineage_receipt.json"), []byte(lineage), 0o644); err != nil {
		t.Fatal(err)
	}

	rep, err := VerifyRunDir(runDir)
	if err != nil {
		t.Fatalf("VerifyRunDir error: %v", err)
	}
	if !rep.OK {
		t.Fatalf("expected trace-based patch_sha256 with BOM to pass, got checks=%+v", rep.Checks)
	}

	// Mismatching trace patch_sha256 must fail I5.
	badTrace := `{"event":"recipe_frozen","resolved_recipe_sha256":"` + resolvedHash + `"}` + "\n" + `{"event":"patch_exported","patch_sha256":"` + SHA256Bytes([]byte("other")) + `"}` + "\n"
	if err := os.WriteFile(filepath.Join(runDir, "trace.jsonl"), []byte(badTrace), 0o644); err != nil {
		t.Fatal(err)
	}
	repBad, err := VerifyRunDir(runDir)
	if err != nil {
		t.Fatalf("VerifyRunDir bad trace error: %v", err)
	}
	if repBad.OK {
		t.Fatalf("expected mismatching trace patch_sha256 to fail")
	}
}

func TestAbsorbedContractsSchemasParse(t *testing.T) {
	matches, err := filepath.Glob(filepath.Join("..", "..", "contracts", "*.schema.json"))
	if err != nil {
		t.Fatal(err)
	}
	if len(matches) != 8 {
		t.Fatalf("expected 8 absorbed schemas in contracts/, got %d: %v", len(matches), matches)
	}
	for _, path := range matches {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatalf("read %s: %v", path, err)
		}
		var doc map[string]any
		if err := json.Unmarshal(stripUTF8BOM(raw), &doc); err != nil {
			t.Fatalf("unmarshal %s: %v", path, err)
		}
		if id, _ := doc["$id"].(string); id == "" {
			t.Fatalf("%s missing $id", path)
		}
		if _, ok := doc["properties"].(map[string]any); !ok {
			t.Fatalf("%s missing properties object", path)
		}
		base := filepath.Base(path)
		if base == "recipe.schema.json" || base == "resolved-recipe.schema.json" {
			props := doc["properties"].(map[string]any)
			if _, ok := props["experimental_params"]; !ok {
				t.Fatalf("%s missing experimental_params extension slot", base)
			}
		}
	}
}
