// Package recipe validates, deterministically freezes, and compiles v0.4 Research Recipes
// into the 6 concrete Harness control primitives consumed by Track A execution packages.
package recipe

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/aci"
	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/stopgates"
)

const (
	SchemaVersionRecipe         = "auto-research.recipe/v0.4"
	SchemaVersionResolvedRecipe = "auto-research.resolved-recipe/v0.4"
)

var (
	ErrForbiddenPromotionThresholds = errors.New("promotion_thresholds is forbidden inside a Recipe")
	ErrInvalidRecipe                = errors.New("invalid research recipe")
	ErrMissingStageModel            = errors.New("missing model mapping for stage")
	ErrUnknownParamOverride         = errors.New("unknown tunable_params override")
)

var (
	validGranularities = map[string]bool{"coarse": true, "medium": true, "fine": true}
	validOperators     = map[string]bool{"eq": true, "ne": true, "neq": true, "lt": true, "lte": true, "gt": true, "gte": true}
	requiredModelStage = []string{"plan", "build", "verify_repair", "review"}
)

// Guardrails captures hard safety and resource ceilings declared in a recipe.
type Guardrails struct {
	MaxBudgetUSD           float64 `json:"max_budget_usd"`
	MaxTotalSteps          int     `json:"max_total_steps"`
	MaxUnverifiedDiffLines int     `json:"max_unverified_diff_lines"`
	ForbidTestWeakening    *bool   `json:"forbid_test_weakening,omitempty"`
	HideEvalTests          *bool   `json:"hide_eval_tests,omitempty"`
}

// TunableParams captures bounded adaptive execution parameters inside a recipe.
type TunableParams struct {
	TaskGranularity         string `json:"task_granularity"`
	OKSRecallTopK           int    `json:"oks_recall_top_k"`
	ResetAfterFailedRepairs int    `json:"reset_after_failed_repairs"`
}

// FeedbackCondition defines a single metric comparison in a feedback branch.
type FeedbackCondition struct {
	Metric         string `json:"metric"`
	Operator       string `json:"operator"`
	ThresholdRef   string `json:"threshold_ref,omitempty"`
	ThresholdValue any    `json:"threshold_value,omitempty"`
}

// FeedbackBranch defines an explicit stage transition / recovery trigger.
type FeedbackBranch struct {
	BranchID  string            `json:"branch_id"`
	Condition FeedbackCondition `json:"condition"`
	Action    string            `json:"action"`
}

// Maturity records evidence and adaptation levels of a recipe.
type Maturity struct {
	Evidence   string `json:"evidence"`
	Adaptation string `json:"adaptation"`
}

// AssetRef identifies a content-addressed method or capability asset.
type AssetRef struct {
	AssetID       string `json:"asset_id"`
	Version       string `json:"version"`
	ContentSHA256 string `json:"content_sha256"`
}

// SourceRecipe is a validated v0.4 recipe paired with its raw JSON map for canonical hashing.
type SourceRecipe struct {
	SchemaVersion    string              `json:"schema_version"`
	RecipeID         string              `json:"recipe_id"`
	Version          string              `json:"version"`
	Domain           string              `json:"domain"`
	Stages           []string            `json:"stages"`
	Guardrails       Guardrails          `json:"guardrails"`
	TunableParams    TunableParams       `json:"tunable_params"`
	StageSkills      map[string][]string `json:"stage_skills"`
	FeedbackBranches []FeedbackBranch    `json:"feedback_branches"`
	Maturity           *Maturity           `json:"maturity,omitempty"`
	MethodReferences   []AssetRef          `json:"method_references,omitempty"`
	ExperimentalParams map[string]any      `json:"experimental_params,omitempty"`
	Raw                map[string]any      `json:"-"`
}

// ResolvedRecipe is the deterministic, content-addressed freeze of a recipe bound to models and overrides.
type ResolvedRecipe struct {
	SchemaVersion         string              `json:"schema_version"`
	RecipeID              string              `json:"recipe_id"`
	RecipeVersion         string              `json:"recipe_version"`
	RecipeContentSHA256   string              `json:"recipe_content_sha256"`
	RouterMode            string              `json:"router_mode"`
	StageModelMap         map[string]string   `json:"stage_model_map"`
	ResolvedParams        TunableParams       `json:"resolved_params"`
	Guardrails            Guardrails          `json:"guardrails"`
	StageSkills           map[string][]string `json:"stage_skills"`
	RouterRuleIDs         []string            `json:"router_rule_ids,omitempty"`
	CapabilityProfileRefs []AssetRef          `json:"capability_profile_refs,omitempty"`
	ExperimentalParams    map[string]any      `json:"experimental_params,omitempty"`
}

// ResolveOptions parameterizes deterministic freezing of a SourceRecipe.
type ResolveOptions struct {
	StageModelMap         map[string]string
	DefaultModel          string
	RouterMode            string
	ParamOverrides        map[string]any
	ExperimentalOverrides map[string]any
	RouterRuleIDs         []string
	CapabilityProfileRefs []AssetRef
}

// ContextCompilerControls governs context window construction, intent clarification tightness, and prefix caching.
type ContextCompilerControls struct {
	TaskGranularity         string `json:"task_granularity"`
	MaxReadLines            int    `json:"max_read_lines"`
	MaxHistoryMessages      int    `json:"max_history_messages"`
	EnableStaticRepoMap     bool   `json:"enable_static_repo_map"`
	PrefixCacheStaticPrefix bool   `json:"prefix_cache_static_prefix"`
	IncludeResetSummary     bool   `json:"include_reset_summary"`
	IntentClarifyMode       string `json:"intent_clarify_mode"`
	MaxCounterExamples      int    `json:"max_counter_examples"`
	MaxClarifyRounds        int    `json:"max_clarify_rounds"`
	ClarifyHaltSeverity     string `json:"clarify_halt_severity"`
}

// MemoryHookControls governs OKS/SIM recall per stage.
type MemoryHookControls struct {
	OKSRecallTopK int      `json:"oks_recall_top_k"`
	StageSkills   []string `json:"stage_skills"`
}

// LoopControlParams governs budget, step caps, tree search, and HARD_RESET trigger counts.
type LoopControlParams struct {
	MaxTotalSteps                 int     `json:"max_total_steps"`
	MaxBudgetUSD                  float64 `json:"max_budget_usd"`
	TaskGranularity               string  `json:"task_granularity"`
	ResetAfterFailedRepairs       int     `json:"reset_after_failed_repairs"`
	StopImmediatelyAfterGreenTest bool    `json:"stop_immediately_after_green_public_test"`
	RecommendedBranchesK          int     `json:"recommended_branches_k"`
	BranchTemperatureStep         float64 `json:"branch_temperature_step"`
}

// ModelRouterControls specifies the resolved model for a stage.
type ModelRouterControls struct {
	Stage      string `json:"stage"`
	Model      string `json:"model"`
	RouterMode string `json:"router_mode"`
}

// HarnessControls aggregates all 6 runtime control primitives compiled from a frozen ResolvedRecipe.
type HarnessControls struct {
	ContextCompiler    ContextCompilerControls `json:"context_compiler"`
	ToolPolicy         aci.Policy              `json:"tool_policy"`
	MemoryHook         MemoryHookControls      `json:"memory_hook"`
	LoopControl        LoopControlParams       `json:"loop_control"`
	StopGates          stopgates.Config        `json:"stop_gates"`
	ModelRouter        ModelRouterControls     `json:"model_router"`
	ExperimentalParams map[string]any          `json:"experimental_params,omitempty"`
}

func stripUTF8BOM(data []byte) []byte {
	return bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})
}

// LoadRecipe reads and validates a v0.4 source recipe file from disk.
func LoadRecipe(path string) (*SourceRecipe, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read recipe %s: %w", path, err)
	}
	src, err := ParseRecipe(data)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return src, nil
}

// ParseRecipe validates raw JSON bytes against the v0.4 Research Recipe contract.
func ParseRecipe(data []byte) (*SourceRecipe, error) {
	trimmed := stripUTF8BOM(data)

	dec := json.NewDecoder(bytes.NewReader(trimmed))
	dec.UseNumber()
	var raw map[string]any
	if err := dec.Decode(&raw); err != nil {
		return nil, fmt.Errorf("%w: invalid JSON object: %v", ErrInvalidRecipe, err)
	}
	if raw == nil {
		return nil, fmt.Errorf("%w: recipe root must be a JSON object", ErrInvalidRecipe)
	}
	if _, forbidden := raw["promotion_thresholds"]; forbidden {
		return nil, ErrForbiddenPromotionThresholds
	}

	var src SourceRecipe
	if err := json.Unmarshal(trimmed, &src); err != nil {
		return nil, fmt.Errorf("%w: decode recipe: %v", ErrInvalidRecipe, err)
	}
	src.Raw = raw

	if err := validateSourceRecipe(raw, &src); err != nil {
		return nil, err
	}
	return &src, nil
}

func validateSourceRecipe(raw map[string]any, src *SourceRecipe) error {
	for _, req := range []string{"schema_version", "recipe_id", "version", "domain", "stages", "guardrails", "tunable_params", "stage_skills", "feedback_branches"} {
		if _, ok := raw[req]; !ok {
			return fmt.Errorf("%w: missing required field %q", ErrInvalidRecipe, req)
		}
	}
	if src.SchemaVersion != SchemaVersionRecipe {
		return fmt.Errorf("%w: schema_version must be %q, got %q", ErrInvalidRecipe, SchemaVersionRecipe, src.SchemaVersion)
	}
	if strings.TrimSpace(src.RecipeID) == "" || strings.TrimSpace(src.Version) == "" || strings.TrimSpace(src.Domain) == "" {
		return fmt.Errorf("%w: recipe_id, version, and domain must be non-empty", ErrInvalidRecipe)
	}
	if len(src.Stages) == 0 {
		return fmt.Errorf("%w: stages must contain at least 1 item", ErrInvalidRecipe)
	}
	seenStages := make(map[string]bool, len(src.Stages))
	for _, s := range src.Stages {
		if strings.TrimSpace(s) == "" {
			return fmt.Errorf("%w: stage name must be non-empty", ErrInvalidRecipe)
		}
		if seenStages[s] {
			return fmt.Errorf("%w: duplicate stage %q", ErrInvalidRecipe, s)
		}
		seenStages[s] = true
	}

	rawGuardrails, ok := raw["guardrails"].(map[string]any)
	if !ok {
		return fmt.Errorf("%w: guardrails must be an object", ErrInvalidRecipe)
	}
	for _, req := range []string{"max_budget_usd", "max_total_steps", "max_unverified_diff_lines"} {
		if _, exists := rawGuardrails[req]; !exists {
			return fmt.Errorf("%w: guardrails missing required field %q", ErrInvalidRecipe, req)
		}
	}
	if src.Guardrails.MaxBudgetUSD < 0 {
		return fmt.Errorf("%w: guardrails.max_budget_usd must be >= 0", ErrInvalidRecipe)
	}
	if src.Guardrails.MaxTotalSteps < 1 {
		return fmt.Errorf("%w: guardrails.max_total_steps must be >= 1", ErrInvalidRecipe)
	}
	if src.Guardrails.MaxUnverifiedDiffLines < 0 {
		return fmt.Errorf("%w: guardrails.max_unverified_diff_lines must be >= 0", ErrInvalidRecipe)
	}

	rawParams, ok := raw["tunable_params"].(map[string]any)
	if !ok {
		return fmt.Errorf("%w: tunable_params must be an object", ErrInvalidRecipe)
	}
	for _, req := range []string{"task_granularity", "oks_recall_top_k", "reset_after_failed_repairs"} {
		if _, exists := rawParams[req]; !exists {
			return fmt.Errorf("%w: tunable_params missing required field %q", ErrInvalidRecipe, req)
		}
	}
	if err := validateTunableParams(src.TunableParams); err != nil {
		return err
	}

	if src.StageSkills == nil {
		return fmt.Errorf("%w: stage_skills must be an object", ErrInvalidRecipe)
	}
	for stage, skills := range src.StageSkills {
		if len(skills) > 2 {
			return fmt.Errorf("%w: stage_skills[%q] exceeds max 2 items (%d)", ErrInvalidRecipe, stage, len(skills))
		}
		seen := make(map[string]bool, len(skills))
		for _, sk := range skills {
			if strings.TrimSpace(sk) == "" {
				return fmt.Errorf("%w: empty skill name in stage_skills[%q]", ErrInvalidRecipe, stage)
			}
			if seen[sk] {
				return fmt.Errorf("%w: duplicate skill %q in stage_skills[%q]", ErrInvalidRecipe, sk, stage)
			}
			seen[sk] = true
		}
	}

	for _, fb := range src.FeedbackBranches {
		if strings.TrimSpace(fb.BranchID) == "" || strings.TrimSpace(fb.Action) == "" {
			return fmt.Errorf("%w: feedback branch requires branch_id and action", ErrInvalidRecipe)
		}
		if strings.TrimSpace(fb.Condition.Metric) == "" || !validOperators[fb.Condition.Operator] {
			return fmt.Errorf("%w: feedback branch %q has invalid metric or operator %q", ErrInvalidRecipe, fb.BranchID, fb.Condition.Operator)
		}
		hasRef := strings.TrimSpace(fb.Condition.ThresholdRef) != ""
		hasVal := fb.Condition.ThresholdValue != nil
		if hasRef == hasVal {
			return fmt.Errorf("%w: feedback branch %q condition must set exactly one of threshold_ref or threshold_value", ErrInvalidRecipe, fb.BranchID)
		}
	}
	return nil
}

func validateTunableParams(p TunableParams) error {
	if !validGranularities[p.TaskGranularity] {
		return fmt.Errorf("%w: invalid task_granularity %q (expected coarse|medium|fine)", ErrInvalidRecipe, p.TaskGranularity)
	}
	if p.OKSRecallTopK < 0 {
		return fmt.Errorf("%w: oks_recall_top_k must be >= 0", ErrInvalidRecipe)
	}
	if p.ResetAfterFailedRepairs < 1 {
		return fmt.Errorf("%w: reset_after_failed_repairs must be >= 1", ErrInvalidRecipe)
	}
	return nil
}

// RecipeContentSHA256 returns the canonical SHA-256 hex digest of a validated SourceRecipe,
// matching Python's canonical_json_bytes hash bit-for-bit.
func RecipeContentSHA256(src *SourceRecipe) (string, error) {
	if src == nil || src.Raw == nil {
		return "", fmt.Errorf("%w: nil source recipe", ErrInvalidRecipe)
	}
	return contracts.CanonicalSHA256(src.Raw)
}

// Resolve freezes a validated SourceRecipe into a deterministic ResolvedRecipe.
func Resolve(src *SourceRecipe, opts ResolveOptions) (*ResolvedRecipe, error) {
	if src == nil {
		return nil, fmt.Errorf("%w: nil source recipe", ErrInvalidRecipe)
	}
	contentSHA, err := RecipeContentSHA256(src)
	if err != nil {
		return nil, err
	}

	routerMode := strings.TrimSpace(opts.RouterMode)
	if routerMode == "" {
		routerMode = "passthrough"
	}

	resolvedModels := make(map[string]string, len(src.Stages))
	if opts.StageModelMap != nil {
		for _, stage := range src.Stages {
			model := strings.TrimSpace(opts.StageModelMap[stage])
			if model == "" {
				return nil, fmt.Errorf("%w: %s", ErrMissingStageModel, stage)
			}
			resolvedModels[stage] = model
		}
	} else if def := strings.TrimSpace(opts.DefaultModel); def != "" {
		for _, stage := range src.Stages {
			resolvedModels[stage] = def
		}
	} else {
		return nil, fmt.Errorf("%w: either StageModelMap or DefaultModel must be provided", ErrMissingStageModel)
	}

	for _, reqStage := range requiredModelStage {
		if strings.TrimSpace(resolvedModels[reqStage]) == "" {
			return nil, fmt.Errorf("%w: resolved stage_model_map requires %s", ErrMissingStageModel, reqStage)
		}
	}

	params := src.TunableParams
	for k, v := range opts.ParamOverrides {
		switch k {
		case "task_granularity":
			s, ok := v.(string)
			if !ok {
				return nil, fmt.Errorf("%w: task_granularity must be a string", ErrInvalidRecipe)
			}
			params.TaskGranularity = s
		case "oks_recall_top_k":
			iv, ok := toInt(v)
			if !ok {
				return nil, fmt.Errorf("%w: oks_recall_top_k must be an integer", ErrInvalidRecipe)
			}
			params.OKSRecallTopK = iv
		case "reset_after_failed_repairs":
			iv, ok := toInt(v)
			if !ok {
				return nil, fmt.Errorf("%w: reset_after_failed_repairs must be an integer", ErrInvalidRecipe)
			}
			params.ResetAfterFailedRepairs = iv
		default:
			return nil, fmt.Errorf("%w: %s", ErrUnknownParamOverride, k)
		}
	}
	if err := validateTunableParams(params); err != nil {
		return nil, err
	}

	stageSkills := make(map[string][]string, len(src.StageSkills))
	for st, sks := range src.StageSkills {
		cp := make([]string, len(sks))
		copy(cp, sks)
		stageSkills[st] = cp
	}

	expParams := cloneAnyMap(src.ExperimentalParams)
	if len(opts.ExperimentalOverrides) > 0 {
		if expParams == nil {
			expParams = make(map[string]any, len(opts.ExperimentalOverrides))
		}
		for k, v := range opts.ExperimentalOverrides {
			expParams[k] = v
		}
	}

	resolved := &ResolvedRecipe{
		SchemaVersion:         SchemaVersionResolvedRecipe,
		RecipeID:              src.RecipeID,
		RecipeVersion:         src.Version,
		RecipeContentSHA256:   contentSHA,
		RouterMode:            routerMode,
		StageModelMap:         resolvedModels,
		ResolvedParams:        params,
		Guardrails:            src.Guardrails,
		StageSkills:           stageSkills,
		RouterRuleIDs:         append([]string(nil), opts.RouterRuleIDs...),
		CapabilityProfileRefs: append([]AssetRef(nil), opts.CapabilityProfileRefs...),
		ExperimentalParams:    expParams,
	}
	return resolved, nil
}

func cloneAnyMap(m map[string]any) map[string]any {
	if len(m) == 0 {
		return nil
	}
	out := make(map[string]any, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func toInt(v any) (int, bool) {
	switch x := v.(type) {
	case int:
		return x, true
	case int64:
		return x_int(x), true
	case int32:
		return int(x), true
	case float64:
		if float64(int(x)) == x {
			return int(x), true
		}
	case json.Number:
		if iv, err := x.Int64(); err == nil {
			return int(iv), true
		}
	}
	return 0, false
}

func x_int(x int64) int { return int(x) }

func toFloat(v any) (float64, bool) {
	switch x := v.(type) {
	case float64:
		return x, true
	case float32:
		return float64(x), true
	case int:
		return float64(x), true
	case int64:
		return float64(x), true
	case json.Number:
		if fv, err := x.Float64(); err == nil {
			return fv, true
		}
	}
	return 0, false
}

// ExpBool reads a boolean switch from ResolvedRecipe.ExperimentalParams with a safe fallback default.
func (r *ResolvedRecipe) ExpBool(key string, def bool) bool {
	if r == nil || len(r.ExperimentalParams) == 0 {
		return def
	}
	v, exists := r.ExperimentalParams[key]
	if !exists {
		return def
	}
	if b, ok := v.(bool); ok {
		return b
	}
	return def
}

// ExpInt reads an integer parameter from ResolvedRecipe.ExperimentalParams with a safe fallback default.
func (r *ResolvedRecipe) ExpInt(key string, def int) int {
	if r == nil || len(r.ExperimentalParams) == 0 {
		return def
	}
	v, exists := r.ExperimentalParams[key]
	if !exists {
		return def
	}
	if iv, ok := toInt(v); ok {
		return iv
	}
	return def
}

// ExpFloat reads a float parameter from ResolvedRecipe.ExperimentalParams with a safe fallback default.
func (r *ResolvedRecipe) ExpFloat(key string, def float64) float64 {
	if r == nil || len(r.ExperimentalParams) == 0 {
		return def
	}
	v, exists := r.ExperimentalParams[key]
	if !exists {
		return def
	}
	if fv, ok := toFloat(v); ok {
		return fv
	}
	return def
}

// ExpString reads a string parameter from ResolvedRecipe.ExperimentalParams with a safe fallback default.
func (r *ResolvedRecipe) ExpString(key, def string) string {
	if r == nil || len(r.ExperimentalParams) == 0 {
		return def
	}
	v, exists := r.ExperimentalParams[key]
	if !exists {
		return def
	}
	if s, ok := v.(string); ok && strings.TrimSpace(s) != "" {
		return strings.TrimSpace(s)
	}
	return def
}

// WriteResolved deterministically serializes resolved_recipe.json (sorted keys, 2-space indent, LF)
// inside runDir and returns (path, rawFileSHA256, error). Refuses overwrite unless overwrite=true.
func WriteResolved(runDir string, resolved *ResolvedRecipe, overwrite bool) (string, string, error) {
	if resolved == nil {
		return "", "", fmt.Errorf("%w: nil resolved recipe", ErrInvalidRecipe)
	}
	if err := os.MkdirAll(runDir, 0o755); err != nil {
		return "", "", err
	}

	compact, err := json.Marshal(resolved)
	if err != nil {
		return "", "", err
	}
	dec := json.NewDecoder(bytes.NewReader(compact))
	dec.UseNumber()
	var asMap map[string]any
	if err := dec.Decode(&asMap); err != nil {
		return "", "", err
	}

	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(asMap); err != nil {
		return "", "", err
	}
	payload := buf.Bytes()

	target := filepath.Join(runDir, "resolved_recipe.json")
	flags := os.O_CREATE | os.O_WRONLY
	if overwrite {
		flags |= os.O_TRUNC
	} else {
		flags |= os.O_EXCL
	}
	f, err := os.OpenFile(target, flags, 0o644)
	if err != nil {
		return "", "", err
	}
	if _, err := f.Write(payload); err != nil {
		_ = f.Close()
		return "", "", err
	}
	if err := f.Close(); err != nil {
		return "", "", err
	}
	return target, contracts.SHA256Bytes(payload), nil
}

// CompileHarnessControls maps a frozen ResolvedRecipe onto the 6 concrete Harness control primitives
// for a given execution stage.
func CompileHarnessControls(resolved *ResolvedRecipe, stage, workspaceRoot, runID string, ownedPaths, allowedCommands []string) (HarnessControls, error) {
	if resolved == nil {
		return HarnessControls{}, fmt.Errorf("%w: nil resolved recipe", ErrInvalidRecipe)
	}
	model, ok := resolved.StageModelMap[stage]
	if !ok || strings.TrimSpace(model) == "" {
		return HarnessControls{}, fmt.Errorf("%w: %s", ErrMissingStageModel, stage)
	}

	maxReadLines := 200
	switch resolved.ResolvedParams.TaskGranularity {
	case "fine":
		maxReadLines = 120
	case "medium":
		maxReadLines = 200
	case "coarse":
		maxReadLines = 320
	}

	allowedTools := map[string]bool{
		aci.ToolReadFile:   true,
		aci.ToolSearchCode: true,
	}
	switch stage {
	case "build":
		allowedTools[aci.ToolApplyEdit] = true
		if len(allowedCommands) > 0 {
			allowedTools[aci.ToolRunShell] = true
		}
	case "verify_repair":
		allowedTools[aci.ToolApplyEdit] = true
		allowedTools[aci.ToolRunShell] = true
	case "plan", "review":
		// Strictly read-only: editing and shell execution disabled.
	default:
		return HarnessControls{}, fmt.Errorf("%w: unsupported stage %q", ErrInvalidRecipe, stage)
	}

	forbidTestWeakening := true
	if resolved.Guardrails.ForbidTestWeakening != nil {
		forbidTestWeakening = *resolved.Guardrails.ForbidTestWeakening
	}

	var skills []string
	if sk, exists := resolved.StageSkills[stage]; exists {
		skills = append(skills, sk...)
	}

	maxHist := resolved.ExpInt("max_history_messages", 64)
	if maxHist < 8 {
		maxHist = 8
	}
	branchesK := resolved.ExpInt("recommended_branches_k", 1)
	if branchesK < 1 {
		branchesK = 1
	}
	tempStep := resolved.ExpFloat("branch_temperature_step", 0.2)
	if tempStep <= 0 {
		tempStep = 0.2
	}

	clarifyMode := strings.ToLower(resolved.ExpString("intent_clarify_mode", "auto"))
	switch clarifyMode {
	case "off", "auto", "enforce":
	default:
		clarifyMode = "auto"
	}
	maxCE := resolved.ExpInt("max_counter_examples", 3)
	if maxCE < 1 {
		maxCE = 1
	} else if maxCE > 3 {
		maxCE = 3
	}
	maxClarifyRounds := resolved.ExpInt("max_clarify_rounds", 1)
	if maxClarifyRounds < 0 {
		maxClarifyRounds = 0
	} else if maxClarifyRounds > 5 {
		maxClarifyRounds = 5
	}
	haltSeverity := strings.ToLower(resolved.ExpString("clarify_halt_severity", "high"))
	switch haltSeverity {
	case "high", "medium", "low", "none":
	default:
		haltSeverity = "high"
	}

	return HarnessControls{
		ContextCompiler: ContextCompilerControls{
			TaskGranularity:         resolved.ResolvedParams.TaskGranularity,
			MaxReadLines:            maxReadLines,
			MaxHistoryMessages:      maxHist,
			EnableStaticRepoMap:     resolved.ExpBool("enable_static_repo_map", true),
			PrefixCacheStaticPrefix: true,
			IncludeResetSummary:     true,
			IntentClarifyMode:       clarifyMode,
			MaxCounterExamples:      maxCE,
			MaxClarifyRounds:        maxClarifyRounds,
			ClarifyHaltSeverity:     haltSeverity,
		},
		ToolPolicy: aci.Policy{
			WorkspaceRoot:   workspaceRoot,
			RunID:           runID,
			AllowedTools:    allowedTools,
			OwnedPaths:      append([]string(nil), ownedPaths...),
			AllowedCommands: append([]string(nil), allowedCommands...),
			CommandTimeout:  30 * time.Second,
			MaxReadLines:    maxReadLines,
		},
		MemoryHook: MemoryHookControls{
			OKSRecallTopK: resolved.ResolvedParams.OKSRecallTopK,
			StageSkills:   skills,
		},
		LoopControl: LoopControlParams{
			MaxTotalSteps:                 resolved.Guardrails.MaxTotalSteps,
			MaxBudgetUSD:                  resolved.Guardrails.MaxBudgetUSD,
			TaskGranularity:               resolved.ResolvedParams.TaskGranularity,
			ResetAfterFailedRepairs:       resolved.ResolvedParams.ResetAfterFailedRepairs,
			StopImmediatelyAfterGreenTest: resolved.ExpBool("stop_immediately_after_green_public_test", false),
			RecommendedBranchesK:          branchesK,
			BranchTemperatureStep:         tempStep,
		},
		StopGates: stopgates.Config{
			OwnedPaths:             append([]string(nil), ownedPaths...),
			MaxUnverifiedLines:     resolved.Guardrails.MaxUnverifiedDiffLines,
			AllowTestModifications: !forbidTestWeakening,
		},
		ModelRouter: ModelRouterControls{
			Stage:      stage,
			Model:      model,
			RouterMode: resolved.RouterMode,
		},
		ExperimentalParams: cloneAnyMap(resolved.ExperimentalParams),
	}, nil
}
