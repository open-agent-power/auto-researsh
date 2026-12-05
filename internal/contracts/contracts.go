package contracts

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

var hex40Re = regexp.MustCompile(`^[0-9a-f]{40}$`)

// CheckResult captures a single contract invariant check.
type CheckResult struct {
	Name   string `json:"name"`
	Passed bool   `json:"passed"`
	Detail string `json:"detail"`
}

// RunVerificationReport summarizes all cross-file SHA-256 and identity checks for a run directory.
type RunVerificationReport struct {
	RunDir string        `json:"run_dir"`
	RunID  string        `json:"run_id"`
	OK     bool          `json:"ok"`
	Checks []CheckResult `json:"checks"`
}

// SHA256Bytes returns the lowercase hex SHA-256 digest of raw bytes.
func SHA256Bytes(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// SHA256File returns the lowercase hex SHA-256 digest of a file's raw bytes.
func SHA256File(path string) (string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	return SHA256Bytes(data), nil
}

// CanonicalJSON serializes a JSON value with sorted object keys and compact separators
// (no HTML escaping), matching Python's json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).
func CanonicalJSON(v any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	return bytes.TrimSuffix(buf.Bytes(), []byte("\n")), nil
}

// CanonicalSHA256 computes the SHA-256 digest of a value's canonical JSON encoding.
func CanonicalSHA256(v any) (string, error) {
	b, err := CanonicalJSON(v)
	if err != nil {
		return "", err
	}
	return SHA256Bytes(b), nil
}

func stripUTF8BOM(data []byte) []byte {
	return bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})
}

func readJSONMap(path string) (map[string]any, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var out map[string]any
	if err := json.Unmarshal(stripUTF8BOM(raw), &out); err != nil {
		return nil, fmt.Errorf("parse %s: %w", filepath.Base(path), err)
	}
	return out, nil
}

func stringField(m map[string]any, key string) string {
	if m == nil {
		return ""
	}
	v, ok := m[key]
	if !ok || v == nil {
		return ""
	}
	s, _ := v.(string)
	return s
}

// VerifyRunDir enforces the 5 cross-file consistency invariants from the v0.4+ contract spec:
//  1. recipe_content_sha256 matches between resolved_recipe.json and lineage_receipt.json
//  2. resolved_recipe_sha256 matches the actual SHA-256 of resolved_recipe.json (and trace freeze event if present)
//  3. dual-repo commit separation: lineage_receipt.repo_commit_sha & task_input.base_commit are 40-char hex SHAs
//  4. run_id matches across directory name, task_input.json, and lineage_receipt.json
//  5. solution.patch SHA-256 matches lineage_receipt.patch_sha256 when solution.patch exists
func VerifyRunDir(runDir string) (*RunVerificationReport, error) {
	absDir, err := filepath.Abs(runDir)
	if err != nil {
		return nil, err
	}
	info, err := os.Stat(absDir)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() {
		return nil, fmt.Errorf("%s is not a directory", absDir)
	}

	dirRunID := filepath.Base(absDir)
	report := &RunVerificationReport{
		RunDir: absDir,
		RunID:  dirRunID,
		OK:     true,
	}
	add := func(name string, passed bool, detail string) {
		if !passed {
			report.OK = false
		}
		report.Checks = append(report.Checks, CheckResult{
			Name:   name,
			Passed: passed,
			Detail: detail,
		})
	}

	taskInput, errTI := readJSONMap(filepath.Join(absDir, "task_input.json"))
	resolvedRecipe, errRR := readJSONMap(filepath.Join(absDir, "resolved_recipe.json"))
	lineage, errLR := readJSONMap(filepath.Join(absDir, "lineage_receipt.json"))

	// Invariant 4: run_id consistency
	if errTI != nil || errLR != nil {
		add("I4_run_id_consistency", false, fmt.Sprintf("missing required json: task_input=%v lineage_receipt=%v", errTI, errLR))
	} else {
		tiID := stringField(taskInput, "run_id")
		lrID := stringField(lineage, "run_id")
		ok := tiID == dirRunID && lrID == dirRunID && dirRunID != ""
		add("I4_run_id_consistency", ok, fmt.Sprintf("dir=%q task_input=%q lineage=%q", dirRunID, tiID, lrID))
	}

	// Invariant 1: recipe_content_sha256 consistency
	if errRR != nil || errLR != nil {
		add("I1_recipe_content_sha256", false, fmt.Sprintf("missing required json: resolved_recipe=%v lineage_receipt=%v", errRR, errLR))
	} else {
		rrHash := stringField(resolvedRecipe, "recipe_content_sha256")
		lrHash := stringField(lineage, "recipe_content_sha256")
		ok := rrHash != "" && rrHash == lrHash
		add("I1_recipe_content_sha256", ok, fmt.Sprintf("resolved_recipe=%q lineage=%q", rrHash, lrHash))
	}

	// Invariant 2: resolved_recipe.json raw file SHA-256 vs lineage / trace.jsonl
	resolvedPath := filepath.Join(absDir, "resolved_recipe.json")
	actualResolvedHash, errHash := SHA256File(resolvedPath)
	if errHash != nil {
		add("I2_resolved_recipe_sha256", false, fmt.Sprintf("cannot hash resolved_recipe.json: %v", errHash))
	} else {
		expectedLineage := stringField(lineage, "resolved_recipe_sha256")
		traceHash, traceFound, errTrace := findTraceField(filepath.Join(absDir, "trace.jsonl"), "resolved_recipe_sha256")
		ok := true
		var notes []string
		notes = append(notes, fmt.Sprintf("file=%s", actualResolvedHash[:12]))
		if expectedLineage != "" {
			if expectedLineage != actualResolvedHash {
				ok = false
			}
			notes = append(notes, fmt.Sprintf("lineage=%s", shortHash(expectedLineage)))
		}
		if errTrace != nil && !errors.Is(errTrace, os.ErrNotExist) {
			ok = false
			notes = append(notes, fmt.Sprintf("trace_err=%v", errTrace))
		} else if traceFound {
			if traceHash != actualResolvedHash {
				ok = false
			}
			notes = append(notes, fmt.Sprintf("trace=%s", shortHash(traceHash)))
		} else if expectedLineage == "" {
			ok = false
			notes = append(notes, "neither lineage_receipt nor trace.jsonl recorded resolved_recipe_sha256")
		}
		add("I2_resolved_recipe_sha256", ok, strings.Join(notes, " "))
	}

	// Invariant 3: dual-repo commit separation (40-char hex SHAs)
	if errTI != nil || errLR != nil {
		add("I3_dual_repo_commits", false, "missing task_input.json or lineage_receipt.json")
	} else {
		repoSHA := stringField(lineage, "repo_commit_sha")
		baseSHA := stringField(taskInput, "base_commit")
		ok := hex40Re.MatchString(repoSHA) && hex40Re.MatchString(baseSHA)
		add("I3_dual_repo_commits", ok, fmt.Sprintf("repo_commit_sha=%q base_commit=%q", repoSHA, baseSHA))
	}

	// Invariant 5: solution.patch SHA-256 consistency when patch exists
	patchPath := filepath.Join(absDir, "solution.patch")
	if _, statErr := os.Stat(patchPath); errors.Is(statErr, os.ErrNotExist) {
		add("I5_patch_sha256", true, "solution.patch absent (not required for non-patch terminal states)")
	} else if statErr != nil {
		add("I5_patch_sha256", false, fmt.Sprintf("stat solution.patch: %v", statErr))
	} else {
		actualPatchHash, errPH := SHA256File(patchPath)
		if errPH != nil {
			add("I5_patch_sha256", false, fmt.Sprintf("cannot hash solution.patch: %v", errPH))
		} else {
			expectedLineage := stringField(lineage, "patch_sha256")
			tracePatchHash, traceFound, errTrace := findTraceField(filepath.Join(absDir, "trace.jsonl"), "patch_sha256")
			ok := true
			var notes []string
			notes = append(notes, fmt.Sprintf("file=%s", shortHash(actualPatchHash)))
			if expectedLineage != "" {
				if expectedLineage != actualPatchHash {
					ok = false
				}
				notes = append(notes, fmt.Sprintf("lineage=%s", shortHash(expectedLineage)))
			}
			if errTrace != nil && !errors.Is(errTrace, os.ErrNotExist) {
				ok = false
				notes = append(notes, fmt.Sprintf("trace_err=%v", errTrace))
			} else if traceFound {
				if tracePatchHash != actualPatchHash {
					ok = false
				}
				notes = append(notes, fmt.Sprintf("trace=%s", shortHash(tracePatchHash)))
			} else if expectedLineage == "" {
				ok = false
				notes = append(notes, "neither lineage_receipt nor trace.jsonl recorded patch_sha256")
			}
			add("I5_patch_sha256", ok, strings.Join(notes, " "))
		}
	}

	return report, nil
}

func findTraceField(tracePath, key string) (string, bool, error) {
	f, err := os.Open(tracePath)
	if err != nil {
		return "", false, err
	}
	defer f.Close()

	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	firstLine := true
	for scanner.Scan() {
		rawLine := scanner.Bytes()
		if firstLine {
			rawLine = stripUTF8BOM(rawLine)
			firstLine = false
		}
		line := strings.TrimSpace(string(rawLine))
		if line == "" {
			continue
		}
		var ev map[string]any
		if err := json.Unmarshal([]byte(line), &ev); err != nil {
			return "", false, fmt.Errorf("invalid trace.jsonl line: %w", err)
		}
		if v := stringField(ev, key); v != "" {
			return v, true, nil
		}
	}
	if err := scanner.Err(); err != nil {
		return "", false, err
	}
	return "", false, nil
}

func shortHash(h string) string {
	if len(h) > 12 {
		return h[:12]
	}
	return h
}
