// Package evalpack parses and validates `eval_packs/catalog.yaml` with strict
// Group Split leakage prevention across dev, validation, and sealed_holdout splits.
package evalpack

import (
	"bytes"
	"errors"
	"fmt"
	"net/url"
	"os"
	"regexp"
	"strings"
)

var (
	ErrInvalidCatalog    = errors.New("invalid eval_packs catalog")
	ErrGroupSplitLeakage = errors.New("group_id leakage across non-overlapping splits")
	ErrTaskNotFound      = errors.New("task_id not found in catalog")
	commitSHA40Re        = regexp.MustCompile(`^[0-9a-f]{40}$`)
	sha256Hex64Re        = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

var validLanguages = map[string]bool{
	"python":     true,
	"go":         true,
	"javascript": true,
	"typescript": true,
}

var validSplits = map[string]bool{
	"smoke":          true,
	"dev":            true,
	"validation":     true,
	"sealed_holdout": true,
}

var nonOverlappingSplits = map[string]bool{
	"dev":            true,
	"validation":     true,
	"sealed_holdout": true,
}

// TaskSpec captures public task metadata loaded from eval_packs/catalog.yaml.
type TaskSpec struct {
	TaskID               string   `json:"task_id"`
	Domain               string   `json:"domain"`
	Language             string   `json:"language"`
	Split                string   `json:"split"`
	GroupID              string   `json:"group_id"`
	BaseCommit           string   `json:"base_commit"`
	PublicTestCmd        []string `json:"public_test_cmd"`
	RepoURL              string   `json:"repo_url,omitempty"`
	UpstreamVersion      string   `json:"upstream_version,omitempty"`
	UpstreamSourceSHA256 string   `json:"upstream_source_sha256,omitempty"`
	PrepareScript        string   `json:"prepare_script,omitempty"`
	OwnedPaths           []string `json:"owned_paths,omitempty"`
	ProblemStatement     string   `json:"problem_statement,omitempty"`
	AllowedCommands      []string `json:"allowed_commands,omitempty"`
}

// LoadCatalog parses eval_packs/catalog.yaml and enforces uniqueness, schema fields, and Group Split isolation.
func LoadCatalog(path string) ([]TaskSpec, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read catalog %s: %w", path, err)
	}
	return ParseCatalog(raw)
}

// ParseCatalog parses YAML bytes matching the eval_packs/catalog.yaml format.
func ParseCatalog(raw []byte) ([]TaskSpec, error) {
	content := string(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}))
	lines := strings.Split(strings.ReplaceAll(content, "\r\n", "\n"), "\n")

	var rawItems []map[string]string
	var cur map[string]string
	inTasks := false

	for _, rawLine := range lines {
		clean := strings.TrimRight(stripComment(rawLine), " \t")
		trimmed := strings.TrimSpace(clean)
		if trimmed == "" {
			continue
		}
		if trimmed == "tasks:" {
			inTasks = true
			continue
		}
		if !inTasks {
			continue
		}
		if strings.HasPrefix(trimmed, "- ") {
			cur = make(map[string]string)
			rawItems = append(rawItems, cur)
			rest := strings.TrimSpace(strings.TrimPrefix(trimmed, "- "))
			if rest != "" {
				if err := assignKV(cur, rest); err != nil {
					return nil, err
				}
			}
			continue
		}
		if cur == nil {
			return nil, fmt.Errorf("%w: unexpected line before first task entry: %q", ErrInvalidCatalog, trimmed)
		}
		if err := assignKV(cur, trimmed); err != nil {
			return nil, err
		}
	}

	if len(rawItems) == 0 {
		return nil, fmt.Errorf("%w: no tasks found", ErrInvalidCatalog)
	}

	seenIDs := make(map[string]bool, len(rawItems))
	groupSplits := make(map[string]map[string]bool)
	specs := make([]TaskSpec, 0, len(rawItems))

	for i, m := range rawItems {
		for _, req := range []string{"task_id", "domain", "language", "split", "group_id", "base_commit", "public_test_cmd"} {
			if strings.TrimSpace(m[req]) == "" {
				return nil, fmt.Errorf("%w: task #%d missing required field %q", ErrInvalidCatalog, i, req)
			}
		}

		taskID := strings.TrimSpace(m["task_id"])
		if seenIDs[taskID] {
			return nil, fmt.Errorf("%w: duplicate task_id %q", ErrInvalidCatalog, taskID)
		}
		seenIDs[taskID] = true

		split := strings.TrimSpace(m["split"])
		if !validSplits[split] {
			return nil, fmt.Errorf("%w: task %q has invalid split %q", ErrInvalidCatalog, taskID, split)
		}

		lang := strings.TrimSpace(m["language"])
		if !validLanguages[lang] {
			return nil, fmt.Errorf("%w: task %q has invalid language %q", ErrInvalidCatalog, taskID, lang)
		}

		baseCommit := strings.TrimSpace(m["base_commit"])
		if !commitSHA40Re.MatchString(baseCommit) {
			return nil, fmt.Errorf("%w: task %q base_commit %q must be 40-char lowercase hex SHA", ErrInvalidCatalog, taskID, baseCommit)
		}

		groupID := strings.TrimSpace(m["group_id"])
		if nonOverlappingSplits[split] {
			gs := groupSplits[groupID]
			if gs == nil {
				gs = make(map[string]bool)
				groupSplits[groupID] = gs
			}
			gs[split] = true
			if len(gs) > 1 {
				return nil, fmt.Errorf("%w: group_id %q spans multiple protected splits", ErrGroupSplitLeakage, groupID)
			}
		}

		pubCmd := parseListOrWords(m["public_test_cmd"])
		if len(pubCmd) == 0 {
			return nil, fmt.Errorf("%w: task %q has empty public_test_cmd", ErrInvalidCatalog, taskID)
		}

		var owned []string
		if rawOwned := strings.TrimSpace(m["owned_paths"]); rawOwned != "" {
			owned = parseListOrWords(rawOwned)
		}

		var allowedCmds []string
		if rawAllowed := strings.TrimSpace(m["allowed_commands"]); rawAllowed != "" {
			allowedCmds = parseListOrWords(rawAllowed)
		}

		repoURL := strings.TrimSpace(m["repo_url"])
		if repoURL != "" && !isValidRepoURL(repoURL) {
			return nil, fmt.Errorf("%w: task %q has invalid repo_url %q", ErrInvalidCatalog, taskID, repoURL)
		}

		upstreamSHA := strings.TrimSpace(m["upstream_source_sha256"])
		if upstreamSHA != "" && !sha256Hex64Re.MatchString(upstreamSHA) {
			return nil, fmt.Errorf("%w: task %q upstream_source_sha256 %q must be 64-char lowercase hex SHA-256", ErrInvalidCatalog, taskID, upstreamSHA)
		}

		if nonOverlappingSplits[split] {
			if repoURL == "" {
				return nil, fmt.Errorf("%w: task %q in protected split %q missing required field \"repo_url\"", ErrInvalidCatalog, taskID, split)
			}
			if upstreamSHA == "" {
				return nil, fmt.Errorf("%w: task %q in protected split %q missing required field \"upstream_source_sha256\"", ErrInvalidCatalog, taskID, split)
			}
			if len(owned) == 0 {
				return nil, fmt.Errorf("%w: task %q in protected split %q missing required field \"owned_paths\"", ErrInvalidCatalog, taskID, split)
			}
		}

		specs = append(specs, TaskSpec{
			TaskID:               taskID,
			Domain:               strings.TrimSpace(m["domain"]),
			Language:             lang,
			Split:                split,
			GroupID:              groupID,
			BaseCommit:           baseCommit,
			PublicTestCmd:        pubCmd,
			RepoURL:              repoURL,
			UpstreamVersion:      strings.TrimSpace(m["upstream_version"]),
			UpstreamSourceSHA256: upstreamSHA,
			PrepareScript:        strings.TrimSpace(m["prepare_script"]),
			OwnedPaths:           owned,
			ProblemStatement:     strings.TrimSpace(m["problem_statement"]),
			AllowedCommands:      allowedCmds,
		})
	}
	return specs, nil
}

// ValidateVertical1 enforces Vertical 1 dev-split completeness and strict Group Split isolation:
// - at least minDevTasks tasks in the `dev` split (defaulting to >= 1 if minDevTasks <= 0)
// - distinct group_id per dev task
// - both `python` and `go` tasks present in `dev`
// - zero group_id overlap across {dev, validation, sealed_holdout} and between smoke and {dev, validation, sealed_holdout}
func ValidateVertical1(specs []TaskSpec, minDevTasks int) error {
	if minDevTasks <= 0 {
		minDevTasks = 1
	}
	smokeGroups := make(map[string]bool)
	protectedGroupSplits := make(map[string]map[string]bool)
	devGroups := make(map[string]bool)

	devCount := 0
	hasPython := false
	hasGo := false

	for _, t := range specs {
		if !validLanguages[t.Language] {
			return fmt.Errorf("%w: task %q has invalid language %q", ErrInvalidCatalog, t.TaskID, t.Language)
		}
		if t.Split == "smoke" {
			smokeGroups[t.GroupID] = true
			continue
		}
		if nonOverlappingSplits[t.Split] {
			if !isValidRepoURL(t.RepoURL) {
				return fmt.Errorf("%w: task %q in split %q has invalid/missing repo_url %q", ErrInvalidCatalog, t.TaskID, t.Split, t.RepoURL)
			}
			if !sha256Hex64Re.MatchString(t.UpstreamSourceSHA256) {
				return fmt.Errorf("%w: task %q in split %q has invalid/missing upstream_source_sha256", ErrInvalidCatalog, t.TaskID, t.Split)
			}
			if len(t.OwnedPaths) == 0 {
				return fmt.Errorf("%w: task %q in split %q missing owned_paths", ErrInvalidCatalog, t.TaskID, t.Split)
			}
			gs := protectedGroupSplits[t.GroupID]
			if gs == nil {
				gs = make(map[string]bool)
				protectedGroupSplits[t.GroupID] = gs
			}
			gs[t.Split] = true
			if len(gs) > 1 {
				return fmt.Errorf("%w: group_id %q spans multiple protected splits", ErrGroupSplitLeakage, t.GroupID)
			}
		}
		if t.Split == "dev" {
			devCount++
			if devGroups[t.GroupID] {
				return fmt.Errorf("%w: duplicate group_id %q within dev split", ErrGroupSplitLeakage, t.GroupID)
			}
			devGroups[t.GroupID] = true
			switch t.Language {
			case "python":
				hasPython = true
			case "go":
				hasGo = true
			}
		}
	}

	for g := range protectedGroupSplits {
		if smokeGroups[g] {
			return fmt.Errorf("%w: group_id %q overlaps between smoke and protected splits", ErrGroupSplitLeakage, g)
		}
	}

	if devCount < minDevTasks {
		return fmt.Errorf("%w: dev split has %d tasks, require at least %d", ErrInvalidCatalog, devCount, minDevTasks)
	}
	if !hasPython || !hasGo {
		return fmt.Errorf("%w: dev split must include both python and go tasks (python=%v go=%v)", ErrInvalidCatalog, hasPython, hasGo)
	}
	return nil
}

func isValidRepoURL(raw string) bool {
	if raw == "" || strings.ContainsAny(raw, " \t\r\n") {
		return false
	}
	u, err := url.Parse(raw)
	if err != nil {
		return false
	}
	switch u.Scheme {
	case "https", "http", "git", "ssh":
		return u.Host != "" && strings.Trim(u.Path, "/") != ""
	case "file":
		return u.Path != ""
	default:
		return false
	}
}

// FilterBySplit returns tasks matching split (smoke|dev|validation|sealed_holdout).
func FilterBySplit(tasks []TaskSpec, split string) ([]TaskSpec, error) {
	if !validSplits[split] {
		return nil, fmt.Errorf("%w: invalid split %q", ErrInvalidCatalog, split)
	}
	var out []TaskSpec
	for _, t := range tasks {
		if t.Split == split {
			out = append(out, t)
		}
	}
	return out, nil
}

// GetTask looks up a TaskSpec by task_id.
func GetTask(tasks []TaskSpec, taskID string) (TaskSpec, error) {
	for _, t := range tasks {
		if t.TaskID == taskID {
			return t, nil
		}
	}
	return TaskSpec{}, fmt.Errorf("%w: %s", ErrTaskNotFound, taskID)
}

func assignKV(m map[string]string, line string) error {
	colon := strings.IndexByte(line, ':')
	if colon < 0 {
		return fmt.Errorf("%w: malformed field %q", ErrInvalidCatalog, line)
	}
	k := strings.TrimSpace(line[:colon])
	v := strings.TrimSpace(line[colon+1:])
	v = unquoteScalar(v)
	m[k] = v
	return nil
}

func unquoteScalar(v string) string {
	if len(v) >= 2 && ((v[0] == '"' && v[len(v)-1] == '"') || (v[0] == '\'' && v[len(v)-1] == '\'')) {
		return v[1 : len(v)-1]
	}
	return v
}

func parseListOrWords(v string) []string {
	v = strings.TrimSpace(v)
	if strings.HasPrefix(v, "[") && strings.HasSuffix(v, "]") {
		inner := strings.TrimSpace(v[1 : len(v)-1])
		if inner == "" {
			return nil
		}
		parts := strings.Split(inner, ",")
		out := make([]string, 0, len(parts))
		for _, p := range parts {
			item := strings.TrimSpace(unquoteScalar(strings.TrimSpace(p)))
			if item != "" {
				out = append(out, item)
			}
		}
		return out
	}
	return strings.Fields(v)
}

func stripComment(line string) string {
	inSingle := false
	inDouble := false
	for i := 0; i < len(line); i++ {
		ch := line[i]
		if ch == '\'' && !inDouble {
			inSingle = !inSingle
		} else if ch == '"' && !inSingle {
			inDouble = !inDouble
		} else if ch == '#' && !inSingle && !inDouble {
			if i == 0 || line[i-1] == ' ' || line[i-1] == '\t' {
				return line[:i]
			}
		}
	}
	return line
}
