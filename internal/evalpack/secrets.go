package evalpack

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

const SchemaVersionHiddenManifest = "auto-research.hidden-eval/v0.4"

var (
	ErrSecretsInsideRepo = errors.New("secrets directory must be outside repository root")
	ErrInvalidSecrets    = errors.New("invalid off-repo secrets directory")
)

// HiddenManifest captures optional off-repo hidden evaluation metadata
// stored at $AR_EVAL_SECRETS_DIR/<split>/<task_id>/hidden_manifest.json (never in Git).
type HiddenManifest struct {
	SchemaVersion   string            `json:"schema_version"`
	TaskID          string            `json:"task_id"`
	Split           string            `json:"split"`
	Language        string            `json:"language"`
	HiddenTestCmd   []string          `json:"hidden_test_cmd,omitempty"`
	HiddenFiles     map[string]string `json:"hidden_files,omitempty"`
	VerifyBaseFails bool              `json:"verify_base_fails"`
}

// SecretsReport summarizes off-repo $AR_EVAL_SECRETS_DIR validation.
type SecretsReport struct {
	OK                bool   `json:"ok"`
	SecretsDir        string `json:"secrets_dir"`
	SplitFilter       string `json:"split_filter,omitempty"`
	CheckedTasks      int    `json:"checked_tasks"`
	TasksWithManifest int    `json:"tasks_with_manifest"`
}

// ValidateSecretsDir verifies that secretsDir resolves strictly outside repoRoot
// and contains valid language-matched hidden test files (plus optional hidden_manifest.json
// digest verification) for every matching task.
func ValidateSecretsDir(tasks []TaskSpec, secretsDir, repoRoot, splitFilter string) (*SecretsReport, error) {
	if strings.TrimSpace(secretsDir) == "" {
		return nil, fmt.Errorf("%w: secretsDir is empty", ErrInvalidSecrets)
	}
	if strings.TrimSpace(repoRoot) == "" {
		repoRoot = "."
	}

	canonSecrets, err := resolveCanonicalPath(secretsDir)
	if err != nil {
		return nil, fmt.Errorf("%w: resolve secrets dir %s: %v", ErrInvalidSecrets, secretsDir, err)
	}
	canonRepo, err := resolveCanonicalPath(repoRoot)
	if err != nil {
		return nil, fmt.Errorf("%w: resolve repo root %s: %v", ErrInvalidSecrets, repoRoot, err)
	}

	if isSameOrSubpath(canonRepo, canonSecrets) {
		return nil, fmt.Errorf("%w: %s resolves inside repository root %s", ErrSecretsInsideRepo, canonSecrets, canonRepo)
	}

	st, err := os.Stat(canonSecrets)
	if err != nil || !st.IsDir() {
		return nil, fmt.Errorf("%w: secrets directory not found: %s", ErrInvalidSecrets, canonSecrets)
	}

	var matched []TaskSpec
	if splitFilter != "" {
		matched, err = FilterBySplit(tasks, splitFilter)
		if err != nil {
			return nil, err
		}
	} else {
		matched = tasks
	}
	if len(matched) == 0 {
		return nil, fmt.Errorf("%w: no catalog tasks match split %q", ErrInvalidSecrets, splitFilter)
	}

	manifestCount := 0
	for _, task := range matched {
		taskDir := filepath.Join(canonSecrets, task.Split, task.TaskID)
		tst, statErr := os.Stat(taskDir)
		if statErr != nil || !tst.IsDir() {
			return nil, fmt.Errorf("%w: missing hidden eval directory %s", ErrInvalidSecrets, taskDir)
		}

		langMatches := 0
		walkErr := filepath.WalkDir(taskDir, func(path string, d fs.DirEntry, wErr error) error {
			if wErr != nil {
				return wErr
			}
			if d.IsDir() {
				return nil
			}
			if matchesHiddenTestFile(task.Language, d.Name()) {
				langMatches++
			}
			return nil
		})
		if walkErr != nil {
			return nil, fmt.Errorf("%w: walk %s: %v", ErrInvalidSecrets, taskDir, walkErr)
		}
		if langMatches == 0 {
			return nil, fmt.Errorf("%w: task %q (%s) in %s has no language-matched hidden test files",
				ErrInvalidSecrets, task.TaskID, task.Language, taskDir)
		}

		manifestPath := filepath.Join(taskDir, "hidden_manifest.json")
		if rawManifest, readErr := os.ReadFile(manifestPath); readErr == nil {
			if err := validateHiddenManifest(rawManifest, task, taskDir); err != nil {
				return nil, err
			}
			manifestCount++
		} else if !errors.Is(readErr, os.ErrNotExist) {
			return nil, fmt.Errorf("%w: read %s: %v", ErrInvalidSecrets, manifestPath, readErr)
		}
	}

	return &SecretsReport{
		OK:                true,
		SecretsDir:        canonSecrets,
		SplitFilter:       splitFilter,
		CheckedTasks:      len(matched),
		TasksWithManifest: manifestCount,
	}, nil
}

func validateHiddenManifest(raw []byte, task TaskSpec, taskDir string) error {
	var m HiddenManifest
	if err := json.Unmarshal(raw, &m); err != nil {
		return fmt.Errorf("%w: parse hidden_manifest.json for %s: %v", ErrInvalidSecrets, task.TaskID, err)
	}
	if m.SchemaVersion != SchemaVersionHiddenManifest {
		return fmt.Errorf("%w: task %q hidden_manifest schema_version %q != %q",
			ErrInvalidSecrets, task.TaskID, m.SchemaVersion, SchemaVersionHiddenManifest)
	}
	if m.TaskID != task.TaskID {
		return fmt.Errorf("%w: hidden_manifest task_id %q != %q", ErrInvalidSecrets, m.TaskID, task.TaskID)
	}
	if m.Split != task.Split {
		return fmt.Errorf("%w: task %q hidden_manifest split %q != %q", ErrInvalidSecrets, task.TaskID, m.Split, task.Split)
	}
	if m.Language != task.Language {
		return fmt.Errorf("%w: task %q hidden_manifest language %q != %q", ErrInvalidSecrets, task.TaskID, m.Language, task.Language)
	}
	for relPath, wantSHA := range m.HiddenFiles {
		cleanRel := filepath.Clean(filepath.FromSlash(relPath))
		if relPath == "" || filepath.IsAbs(cleanRel) || cleanRel == ".." || strings.HasPrefix(cleanRel, ".."+string(filepath.Separator)) {
			return fmt.Errorf("%w: task %q invalid hidden_files path %q", ErrInvalidSecrets, task.TaskID, relPath)
		}
		if !sha256Hex64Re.MatchString(wantSHA) {
			return fmt.Errorf("%w: task %q hidden_files[%q] invalid sha256 %q", ErrInvalidSecrets, task.TaskID, relPath, wantSHA)
		}
		data, err := os.ReadFile(filepath.Join(taskDir, cleanRel))
		if err != nil {
			return fmt.Errorf("%w: task %q hidden_files[%q] read error: %v", ErrInvalidSecrets, task.TaskID, relPath, err)
		}
		sum := sha256.Sum256(data)
		gotSHA := hex.EncodeToString(sum[:])
		if gotSHA != wantSHA {
			return fmt.Errorf("%w: task %q hidden_files[%q] sha256 mismatch: got %s want %s",
				ErrInvalidSecrets, task.TaskID, relPath, gotSHA, wantSHA)
		}
	}
	return nil
}

func matchesHiddenTestFile(language, filename string) bool {
	lower := strings.ToLower(filename)
	switch language {
	case "python":
		return strings.HasSuffix(lower, ".py")
	case "go":
		return strings.HasSuffix(lower, "_test.go")
	case "javascript", "typescript":
		return strings.HasSuffix(lower, ".test.mjs") || strings.HasSuffix(lower, ".test.js") || strings.HasSuffix(lower, ".test.ts")
	default:
		return false
	}
}

func resolveCanonicalPath(p string) (string, error) {
	abs, err := filepath.Abs(p)
	if err != nil {
		return "", err
	}
	abs = filepath.Clean(abs)
	if real, err := filepath.EvalSymlinks(abs); err == nil {
		return filepath.Clean(real), nil
	}
	// If target does not exist yet, resolve the nearest existing ancestor to handle symlinked parents (e.g. /tmp).
	var tail []string
	cur := abs
	for {
		parent := filepath.Dir(cur)
		tail = append([]string{filepath.Base(cur)}, tail...)
		if parent == cur {
			return abs, nil
		}
		if realParent, err := filepath.EvalSymlinks(parent); err == nil {
			parts := append([]string{realParent}, tail...)
			return filepath.Clean(filepath.Join(parts...)), nil
		}
		cur = parent
	}
}

func isSameOrSubpath(parent, target string) bool {
	rel, err := filepath.Rel(parent, target)
	if err != nil {
		return false
	}
	return rel == "." || (rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)))
}
