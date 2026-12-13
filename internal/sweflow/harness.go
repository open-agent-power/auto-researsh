package sweflow

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

const (
	ProjectHarnessSchemaVersion = "auto-research.project-harness/v0.1"
	PricingCatalogSchemaVersion = "auto-research.pricing-catalog/v0.1"

	PricingStatusSettled = "settled"
	PricingStatusPending = "pending"
)

var tzPlus8 = time.FixedZone("UTC+8", 8*60*60)

// HarnessCommands defines explicit argv commands for repo lifecycle hooks (no shell interpolation).
type HarnessCommands struct {
	Setup        []string `json:"setup,omitempty"`
	Migrate      []string `json:"migrate,omitempty"`
	Test         []string `json:"test"`
	PreviewStart []string `json:"preview_start,omitempty"`
	HealthURL    string   `json:"health_url,omitempty"`
}

// HarnessGate defines one declarative L1/L2/L3 verification gate in project-harness.json.
type HarnessGate struct {
	Level      string   `json:"level"`
	Name       string   `json:"name"`
	Argv       []string `json:"argv"`
	TimeoutSec int      `json:"timeout_sec,omitempty"`
}

// HarnessBudget bounds cost and anti-thrash retries for autonomous runs.
type HarnessBudget struct {
	MaxRunUSD               float64 `json:"max_run_usd"`
	DailyCapUSD             float64 `json:"daily_cap_usd"`
	MaxConsecutiveSameError int     `json:"max_consecutive_same_error"`
}

// ProjectHarness is the repo-root multi-project decoupling contract.
type ProjectHarness struct {
	SchemaVersion          string          `json:"schema_version"`
	ProjectID              string          `json:"project_id"`
	DomainPack             string          `json:"domain_pack"`
	UIPreset               string          `json:"ui_preset,omitempty"`
	EnabledBusinessModules []string        `json:"enabled_business_modules,omitempty"`
	MountedVerticals       []string        `json:"mounted_verticals,omitempty"`
	NonGoalKeywords        []string        `json:"non_goal_keywords,omitempty"`
	ImmutableJudgePaths    []string        `json:"immutable_judge_paths,omitempty"`
	Commands               HarnessCommands `json:"commands"`
	Gates                  []HarnessGate   `json:"gates,omitempty"`
	Budget                 HarnessBudget   `json:"budget"`
}

// LoadProjectHarness reads, parses, and validates project-harness.json.
func LoadProjectHarness(path string) (ProjectHarness, error) {
	if strings.TrimSpace(path) == "" {
		return ProjectHarness{}, errors.New("project harness path is required")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return ProjectHarness{}, fmt.Errorf("read project harness: %w", err)
	}
	var h ProjectHarness
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &h); err != nil {
		return ProjectHarness{}, fmt.Errorf("parse project harness: %w", err)
	}
	if err := h.Validate(); err != nil {
		return ProjectHarness{}, err
	}
	return h, nil
}

// Validate checks schema version, immutable path safety, non-empty commands, and budget bounds.
func (h ProjectHarness) Validate() error {
	if strings.TrimSpace(h.SchemaVersion) != ProjectHarnessSchemaVersion {
		return fmt.Errorf("invalid project harness schema_version %q (want %q)", h.SchemaVersion, ProjectHarnessSchemaVersion)
	}
	if strings.TrimSpace(h.ProjectID) == "" {
		return errors.New("project harness project_id is required")
	}
	for _, p := range h.ImmutableJudgePaths {
		if _, err := validateRelativeRepoPath(p); err != nil {
			return fmt.Errorf("invalid immutable_judge_paths entry %q: %w", p, err)
		}
	}
	if err := validateCommandArgv("commands.test", h.Commands.Test, true); err != nil {
		return err
	}
	if err := validateCommandArgv("commands.setup", h.Commands.Setup, false); err != nil {
		return err
	}
	if err := validateCommandArgv("commands.migrate", h.Commands.Migrate, false); err != nil {
		return err
	}
	if err := validateCommandArgv("commands.preview_start", h.Commands.PreviewStart, false); err != nil {
		return err
	}
	for i, g := range h.Gates {
		if strings.TrimSpace(g.Name) == "" {
			return fmt.Errorf("gates[%d] name is required", i)
		}
		if err := validateCommandArgv(fmt.Sprintf("gates[%d].argv", i), g.Argv, true); err != nil {
			return err
		}
		if g.TimeoutSec < 0 {
			return fmt.Errorf("gates[%d] timeout_sec must be >= 0", i)
		}
	}
	if h.Budget.MaxRunUSD < 0 {
		return errors.New("budget.max_run_usd must be >= 0")
	}
	if h.Budget.DailyCapUSD < 0 {
		return errors.New("budget.daily_cap_usd must be >= 0")
	}
	if h.Budget.MaxConsecutiveSameError < 0 {
		return errors.New("budget.max_consecutive_same_error must be >= 0")
	}
	return nil
}

// GateCommands converts declarative harness gates into executable GateCommand entries.
func (h ProjectHarness) GateCommands() []GateCommand {
	out := make([]GateCommand, 0, len(h.Gates))
	for _, g := range h.Gates {
		var timeout time.Duration
		if g.TimeoutSec > 0 {
			timeout = time.Duration(g.TimeoutSec) * time.Second
		}
		out = append(out, GateCommand{
			Level:   g.Level,
			Name:    g.Name,
			Argv:    append([]string(nil), g.Argv...),
			Timeout: timeout,
		})
	}
	return out
}

func validateCommandArgv(field string, argv []string, required bool) error {
	if len(argv) == 0 {
		if required {
			return fmt.Errorf("%s must not be empty", field)
		}
		return nil
	}
	if strings.TrimSpace(argv[0]) == "" {
		return fmt.Errorf("%s executable must not be empty", field)
	}
	for i, tok := range argv {
		if strings.TrimSpace(tok) == "" {
			return fmt.Errorf("%s[%d] must not be empty", field, i)
		}
	}
	return nil
}

func validateRelativeRepoPath(raw string) (string, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return "", errors.New("path is empty")
	}
	if filepath.IsAbs(trimmed) || strings.HasPrefix(trimmed, "/") || strings.HasPrefix(trimmed, `\`) {
		return "", errors.New("absolute paths are forbidden")
	}
	slashed := strings.ReplaceAll(trimmed, `\`, "/")
	for _, seg := range strings.Split(slashed, "/") {
		if seg == ".." {
			return "", errors.New("parent traversal '..' is forbidden")
		}
	}
	clean := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(slashed)), "./")
	if clean == "" || clean == "." || clean == ".." || strings.HasPrefix(clean, "../") {
		return "", errors.New("path escapes repository root")
	}
	return clean, nil
}

// TamperError indicates an immutable judge/enforcer path was modified, deleted, or added.
type TamperError struct {
	Reason string
}

func (e *TamperError) Error() string {
	return e.Reason
}

// ImmutableSnapshot records SHA-256 hashes of all files under protected judge/enforcer paths.
type ImmutableSnapshot struct {
	Paths      []string          `json:"paths"`
	FileHashes map[string]string `json:"file_hashes"`
}

// CaptureImmutableSnapshot hashes every file under relPaths inside repoRoot with SHA-256.
func CaptureImmutableSnapshot(repoRoot string, relPaths []string) (ImmutableSnapshot, error) {
	if strings.TrimSpace(repoRoot) == "" {
		return ImmutableSnapshot{}, errors.New("repoRoot is required")
	}
	seen := make(map[string]bool, len(relPaths))
	var normPaths []string
	for _, raw := range relPaths {
		norm, err := validateRelativeRepoPath(raw)
		if err != nil {
			return ImmutableSnapshot{}, fmt.Errorf("invalid immutable path %q: %w", raw, err)
		}
		if !seen[norm] {
			seen[norm] = true
			normPaths = append(normPaths, norm)
		}
	}
	sort.Strings(normPaths)

	hashes, err := hashImmutablePaths(repoRoot, normPaths)
	if err != nil {
		return ImmutableSnapshot{}, err
	}
	return ImmutableSnapshot{
		Paths:      normPaths,
		FileHashes: hashes,
	}, nil
}

// VerifyImmutableSnapshot verifies ZERO files were modified, deleted, or added inside snap.Paths.
func VerifyImmutableSnapshot(workDir string, snap ImmutableSnapshot) error {
	if strings.TrimSpace(workDir) == "" {
		return errors.New("workDir is required")
	}
	current, err := hashImmutablePaths(workDir, snap.Paths)
	if err != nil {
		return &TamperError{Reason: fmt.Sprintf("immutable snapshot scan failed: %v", err)}
	}

	var violations []string
	for path, wantHash := range snap.FileHashes {
		gotHash, ok := current[path]
		if !ok {
			violations = append(violations, fmt.Sprintf("deleted %s", path))
			continue
		}
		if gotHash != wantHash {
			violations = append(violations, fmt.Sprintf("modified %s", path))
		}
	}
	for path := range current {
		if _, ok := snap.FileHashes[path]; !ok {
			violations = append(violations, fmt.Sprintf("added %s", path))
		}
	}
	if len(violations) > 0 {
		sort.Strings(violations)
		return &TamperError{
			Reason: fmt.Sprintf("tamper detected in immutable paths: %s", strings.Join(violations, "; ")),
		}
	}
	return nil
}

// VerifyModifiedFilesAgainstImmutable checks a worker's reported modified files against protected paths.
func VerifyModifiedFilesAgainstImmutable(modifiedFiles []string, immutablePaths []string) error {
	var hits []string
	for _, mf := range modifiedFiles {
		normFile := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(mf))), "./")
		for _, imp := range immutablePaths {
			normImp := strings.TrimSuffix(strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(imp))), "./"), "/")
			if normImp == "" {
				continue
			}
			if normFile == normImp || strings.HasPrefix(normFile, normImp+"/") {
				hits = append(hits, normFile)
				break
			}
		}
	}
	if len(hits) > 0 {
		sort.Strings(hits)
		return &TamperError{
			Reason: fmt.Sprintf("worker modified immutable path(s): %s", strings.Join(hits, ", ")),
		}
	}
	return nil
}

func hashImmutablePaths(root string, normPaths []string) (map[string]string, error) {
	hashes := make(map[string]string)
	for _, rel := range normPaths {
		full := filepath.Join(root, filepath.FromSlash(rel))
		info, err := os.Stat(full)
		if err != nil {
			return nil, fmt.Errorf("stat immutable path %q: %w", rel, err)
		}
		if !info.IsDir() {
			sum, err := sha256File(full)
			if err != nil {
				return nil, fmt.Errorf("hash immutable file %q: %w", rel, err)
			}
			hashes[rel] = sum
			continue
		}
		err = filepath.WalkDir(full, func(path string, d fs.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if d.IsDir() {
				return nil
			}
			relFile, err := filepath.Rel(root, path)
			if err != nil {
				return err
			}
			sum, err := sha256File(path)
			if err != nil {
				return err
			}
			hashes[filepath.ToSlash(relFile)] = sum
			return nil
		})
		if err != nil {
			return nil, fmt.Errorf("walk immutable dir %q: %w", rel, err)
		}
	}
	return hashes, nil
}

func sha256File(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// ModelPricing defines per-1M-token USD pricing for a model prefix.
type ModelPricing struct {
	InputPer1MUSD       float64 `json:"input_per_1m_usd"`
	CachedInputPer1MUSD float64 `json:"cached_input_per_1m_usd"`
	OutputPer1MUSD      float64 `json:"output_per_1m_usd"`
}

// PricingCatalog maps model ID prefixes to transparent token pricing.
type PricingCatalog struct {
	SchemaVersion string                  `json:"schema_version"`
	Models        map[string]ModelPricing `json:"models"`
}

// BudgetEstimate is the cost settlement result for one model invocation.
type BudgetEstimate struct {
	ModelID           string   `json:"model_id,omitempty"`
	InputTokens       int      `json:"input_tokens"`
	CachedInputTokens int      `json:"cached_input_tokens"`
	OutputTokens      int      `json:"output_tokens"`
	SettledUSD        *float64 `json:"settled_usd"`
	CacheSavedUSD     float64  `json:"cache_saved_usd"`
	PricingStatus     string   `json:"pricing_status"` // "settled" | "pending"
}

// BudgetSummary aggregates run-level cost accounting for ProofBundle and EvolutionEntry.
type BudgetSummary struct {
	ModelID           string   `json:"model_id,omitempty"`
	InputTokens       int      `json:"input_tokens,omitempty"`
	CachedInputTokens int      `json:"cached_input_tokens,omitempty"`
	OutputTokens      int      `json:"output_tokens,omitempty"`
	SettledUSD        *float64 `json:"settled_usd"`
	CacheSavedUSD     float64  `json:"cache_saved_usd"`
	PricingStatus     string   `json:"pricing_status"` // "settled" | "pending"
	DailyCapUSD       float64  `json:"daily_cap_usd,omitempty"`
	MaxRunUSD         float64  `json:"max_run_usd,omitempty"`
}

// LoadPricingCatalog reads and validates config/pricing-catalog.json.
func LoadPricingCatalog(path string) (PricingCatalog, error) {
	if strings.TrimSpace(path) == "" {
		return PricingCatalog{}, errors.New("pricing catalog path is required")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return PricingCatalog{}, fmt.Errorf("read pricing catalog: %w", err)
	}
	var cat PricingCatalog
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &cat); err != nil {
		return PricingCatalog{}, fmt.Errorf("parse pricing catalog: %w", err)
	}
	if strings.TrimSpace(cat.SchemaVersion) != PricingCatalogSchemaVersion {
		return PricingCatalog{}, fmt.Errorf("invalid pricing catalog schema_version %q (want %q)", cat.SchemaVersion, PricingCatalogSchemaVersion)
	}
	for model, p := range cat.Models {
		if p.InputPer1MUSD < 0 || p.CachedInputPer1MUSD < 0 || p.OutputPer1MUSD < 0 {
			return PricingCatalog{}, fmt.Errorf("pricing for model %q must not be negative", model)
		}
	}
	return cat, nil
}

// Lookup finds the longest matching model prefix in the catalog (case-insensitive).
func (c PricingCatalog) Lookup(modelID string) (ModelPricing, bool) {
	norm := strings.ToLower(strings.TrimSpace(modelID))
	if norm == "" || len(c.Models) == 0 {
		return ModelPricing{}, false
	}
	var (
		bestPrefix string
		bestPrice  ModelPricing
		found      bool
	)
	for prefix, price := range c.Models {
		normPrefix := strings.ToLower(strings.TrimSpace(prefix))
		if normPrefix == "" {
			continue
		}
		if strings.HasPrefix(norm, normPrefix) && len(normPrefix) > len(bestPrefix) {
			bestPrefix = normPrefix
			bestPrice = price
			found = true
		}
	}
	return bestPrice, found
}

// Estimate computes settled USD cost for known models or marks unknown models as "pending" with nil SettledUSD.
func (c PricingCatalog) Estimate(modelID string, inputTokens, cachedInputTokens, outputTokens int) BudgetEstimate {
	if inputTokens < 0 {
		inputTokens = 0
	}
	if cachedInputTokens < 0 {
		cachedInputTokens = 0
	}
	if outputTokens < 0 {
		outputTokens = 0
	}
	est := BudgetEstimate{
		ModelID:           strings.TrimSpace(modelID),
		InputTokens:       inputTokens,
		CachedInputTokens: cachedInputTokens,
		OutputTokens:      outputTokens,
		SettledUSD:        nil,
		CacheSavedUSD:     0,
		PricingStatus:     PricingStatusPending,
	}
	price, ok := c.Lookup(modelID)
	if !ok {
		return est
	}

	uncachedInput := inputTokens - cachedInputTokens
	if uncachedInput < 0 {
		uncachedInput = 0
	}
	settled := (float64(uncachedInput)*price.InputPer1MUSD +
		float64(cachedInputTokens)*price.CachedInputPer1MUSD +
		float64(outputTokens)*price.OutputPer1MUSD) / 1_000_000.0
	settled = roundUSD(settled)

	saved := 0.0
	if price.InputPer1MUSD > price.CachedInputPer1MUSD && cachedInputTokens > 0 {
		saved = roundUSD(float64(cachedInputTokens) * (price.InputPer1MUSD - price.CachedInputPer1MUSD) / 1_000_000.0)
	}

	est.SettledUSD = &settled
	est.CacheSavedUSD = saved
	est.PricingStatus = PricingStatusSettled
	return est
}

func roundUSD(v float64) float64 {
	return math.Round(v*1e8) / 1e8
}

// NotifyLatest is the lightweight pointer contract stored at notify/latest.json.
type NotifyLatest struct {
	Date      string `json:"date"`
	Path      string `json:"path"`
	Title     string `json:"title"`
	Items     int    `json:"items"`
	UpdatedAt string `json:"updated_at"`
}

// WriteNotifyReport appends to notify/inbox/YYYY-MM-DD.md (+08:00) and atomically updates notify/latest.json.
func WriteNotifyReport(notifyDir, title string, items int, body string, now time.Time) (string, error) {
	if strings.TrimSpace(notifyDir) == "" {
		return "", errors.New("notifyDir is required")
	}
	if now.IsZero() {
		now = time.Now()
	}
	localNow := now.In(tzPlus8)
	dateStr := localNow.Format("2006-01-02")
	timeStr := localNow.Format("15:04:05 -07:00")
	updatedAt := localNow.Format(time.RFC3339)

	inboxDir := filepath.Join(notifyDir, "inbox")
	if err := os.MkdirAll(inboxDir, 0o755); err != nil {
		return "", fmt.Errorf("create notify inbox dir: %w", err)
	}

	reportAbs := filepath.Join(inboxDir, dateStr+".md")
	reportRel := filepath.ToSlash(filepath.Join("inbox", dateStr+".md"))

	entry := fmt.Sprintf("## [%s] %s\n\n%s\n\n", timeStr, strings.TrimSpace(title), strings.TrimSpace(body))
	f, err := os.OpenFile(reportAbs, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return "", fmt.Errorf("open notify report: %w", err)
	}
	if _, err := f.WriteString(entry); err != nil {
		_ = f.Close()
		return "", fmt.Errorf("append notify report: %w", err)
	}
	if err := f.Close(); err != nil {
		return "", fmt.Errorf("close notify report: %w", err)
	}

	latest := NotifyLatest{
		Date:      dateStr,
		Path:      reportRel,
		Title:     strings.TrimSpace(title),
		Items:     items,
		UpdatedAt: updatedAt,
	}
	if err := writeJSONAtomic(filepath.Join(notifyDir, "latest.json"), latest); err != nil {
		return "", fmt.Errorf("write notify latest.json: %w", err)
	}
	return reportAbs, nil
}

func writeJSONAtomic(path string, v any) error {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".tmp-json-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	if _, err := tmp.Write(raw); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpName)
		return err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpName)
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		_ = os.Remove(tmpName)
		return err
	}
	return nil
}
