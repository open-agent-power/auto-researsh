// Package judge implements the physically isolated Tier-1 independent blind evaluator.
// It verifies all 5 cross-file SHA-256 contract invariants before running regression
// and off-repo hidden tests in a clean detached git checkout with stripped env.
package judge

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
	"github.com/open-agent-power/auto-research-agentarts/internal/sandbox"
)

const (
	SchemaVersionTaskTrial = "auto-research.task-trial/v0.4"

	StatusPassed           = "passed"
	StatusFailed           = "failed"
	StatusPatchApplyFailed = "patch_apply_failed"
	StatusStopGateBlocked  = "stop_gate_blocked"
	StatusBudgetExceeded   = "budget_exceeded"
	StatusInfraError       = "infra_error"

	IsolationSubprocessWorktree = "subprocess_worktree"
	IsolationRootlessDocker     = "rootless_docker"
)

var (
	ErrHandoffVerification     = errors.New("run handoff verification failed")
	ErrSilentDowngradeForbidden = errors.New("refusing silent isolation downgrade from rootless_docker")
	ErrTrialExists             = errors.New("task_trial.json already exists")
)

var validSplits = map[string]bool{
	"smoke":          true,
	"dev":            true,
	"validation":     true,
	"sealed_holdout": true,
}

// Options configures an independent JudgeRun invocation.
type Options struct {
	SecretsDir        string
	IsolationMode     string
	DockerImageDigest string
	DockerRunner      sandbox.CommandRunner
	HiddenTestCmd     []string
	PythonBin         string
	GoCacheDir        string
	Timeout           time.Duration
	Overwrite         bool
}

// TokenUsage captures prompt and completion token totals extracted from trace events.
type TokenUsage struct {
	Prompt     int `json:"prompt"`
	Completion int `json:"completion"`
}

// TaskTrial mirrors contracts/task-trial.schema.json.
type TaskTrial struct {
	SchemaVersion         string     `json:"schema_version"`
	TrialID               string     `json:"trial_id"`
	RunID                 string     `json:"run_id"`
	TaskID                string     `json:"task_id"`
	DatasetSplit          string     `json:"dataset_split"`
	RecipeID              string     `json:"recipe_id"`
	RecipeContentSHA256   string     `json:"recipe_content_sha256"`
	Status                string     `json:"status"`
	IsolationMode         string     `json:"isolation_mode"`
	PatchApplied          bool       `json:"patch_applied"`
	PatchSHA256           *string    `json:"patch_sha256"`
	TargetTestsPassed     bool       `json:"target_tests_passed"`
	RegressionTestsPassed bool       `json:"regression_tests_passed"`
	Tokens                TokenUsage `json:"tokens"`
	CostUSD               float64    `json:"cost_usd"`
	WallClockS            float64    `json:"wall_clock_s"`
	RepairRounds          int        `json:"repair_rounds"`
	DockerImageDigest        *string                `json:"docker_image_digest"`
	TargetTestsSummary       *string                `json:"target_tests_summary"`
	FallbackTriggered        bool                   `json:"fallback_triggered,omitempty"`
	FallbackModel            string                 `json:"fallback_model,omitempty"`
	FailureCategory          domain.FailureCategory `json:"failure_category,omitempty"`
	Friction                 *domain.FrictionRecord `json:"friction,omitempty"`
	ValidForFormalComparison bool                   `json:"valid_for_formal_comparison"`
}

type traceMetrics struct {
	promptTokens      int
	completionTok     int
	costUSD           float64
	repairRounds      int
	terminalStatus    string
	terminalReason    string
	fallbackTriggered bool
	fallbackModel     string
	failureCategory   domain.FailureCategory
}

// JudgeRun verifies artifacts in runDir, applies solution.patch on a clean detached
// base_commit checkout, executes public regressions and off-repo hidden tests under
// stripped environment variables, and writes task_trial.json.
func JudgeRun(ctx context.Context, runDir string, opts Options) (*TaskTrial, error) {
	started := time.Now()
	absRunDir, err := filepath.Abs(runDir)
	if err != nil {
		return nil, err
	}

	trialPath := filepath.Join(absRunDir, "task_trial.json")
	if !opts.Overwrite {
		if _, statErr := os.Stat(trialPath); statErr == nil {
			return nil, fmt.Errorf("%w: %s", ErrTrialExists, trialPath)
		}
	}

	isoMode := strings.TrimSpace(opts.IsolationMode)
	if isoMode == "" {
		isoMode = IsolationSubprocessWorktree
	}
	if isoMode != IsolationSubprocessWorktree && isoMode != IsolationRootlessDocker {
		return nil, fmt.Errorf("%w: unsupported isolation_mode %q", ErrHandoffVerification, isoMode)
	}

	timeout := opts.Timeout
	if timeout <= 0 {
		timeout = 180 * time.Second
	}
	pythonBin := strings.TrimSpace(opts.PythonBin)
	if pythonBin == "" {
		pythonBin = "python3"
	}

	// Enforce all 5 cross-file SHA-256 contract invariants before judging.
	report, err := contracts.VerifyRunDir(absRunDir)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrHandoffVerification, err)
	}
	if !report.OK {
		var failed []string
		for _, c := range report.Checks {
			if !c.Passed {
				failed = append(failed, fmt.Sprintf("%s (%s)", c.Name, c.Detail))
			}
		}
		return nil, fmt.Errorf("%w: %s", ErrHandoffVerification, strings.Join(failed, "; "))
	}

	taskInput, err := readJSONObject(filepath.Join(absRunDir, "task_input.json"))
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrHandoffVerification, err)
	}
	resolvedRecipe, err := readJSONObject(filepath.Join(absRunDir, "resolved_recipe.json"))
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrHandoffVerification, err)
	}

	runID := strVal(taskInput, "run_id")
	taskID := strVal(taskInput, "task_id")
	datasetSplit := strVal(taskInput, "dataset_split")
	baseCommit := strVal(taskInput, "base_commit")
	recipeID := strVal(resolvedRecipe, "recipe_id")
	recipeContentSHA := strVal(resolvedRecipe, "recipe_content_sha256")
	if taskID == "" || !validSplits[datasetSplit] || recipeID == "" || len(recipeContentSHA) != 64 {
		return nil, fmt.Errorf("%w: invalid task_input or resolved_recipe metadata", ErrHandoffVerification)
	}

	// Isolation tier policy: sealed_holdout requires rootless_docker; NEVER silently downgrade.
	if datasetSplit == "sealed_holdout" && isoMode != IsolationRootlessDocker {
		return nil, fmt.Errorf("%w: sealed_holdout requires isolation_mode=%s", ErrHandoffVerification, IsolationRootlessDocker)
	}
	var digestPtr *string
	if isoMode == IsolationRootlessDocker {
		d := strings.TrimSpace(opts.DockerImageDigest)
		if d == "" {
			return nil, fmt.Errorf("%w: rootless_docker requires non-empty DockerImageDigest", ErrHandoffVerification)
		}
		digestPtr = &d
		if opts.DockerRunner == nil {
			if _, lookErr := exec.LookPath("docker"); lookErr != nil {
				return nil, fmt.Errorf("%w: docker CLI unavailable in PATH (%v)", ErrSilentDowngradeForbidden, lookErr)
			}
		}
	}

	metrics, err := parseTraceMetrics(filepath.Join(absRunDir, "trace.jsonl"))
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrHandoffVerification, err)
	}

	publicCmd, err := parseCommand(taskInput["public_test_cmd"])
	if err != nil {
		return nil, fmt.Errorf("%w: public_test_cmd: %v", ErrHandoffVerification, err)
	}
	taskHiddenCmd, err := parseCommand(taskInput["hidden_test_cmd"])
	if err != nil {
		return nil, fmt.Errorf("%w: hidden_test_cmd: %v", ErrHandoffVerification, err)
	}
	ownedPaths := strSliceVal(taskInput["owned_paths"])

	patchPath := filepath.Join(absRunDir, "solution.patch")
	var patchPtr *string
	var patchBytes []byte
	if rawPatch, err := os.ReadFile(patchPath); err == nil {
		patchBytes = rawPatch
		h := contracts.SHA256Bytes(rawPatch)
		patchPtr = &h
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}

	status, patchApplied, targetPassed, regPassed, summary := evaluateRun(
		ctx,
		absRunDir,
		baseCommit,
		strVal(taskInput, "repo_path"),
		datasetSplit,
		taskID,
		ownedPaths,
		publicCmd,
		taskHiddenCmd,
		patchPath,
		patchBytes,
		metrics,
		isoMode,
		opts,
		pythonBin,
		timeout,
	)

	wallClock := math.Round(time.Since(started).Seconds()*1000) / 1000
	var summaryPtr *string
	if summary != "" {
		summaryPtr = &summary
	}

	r1 := collectRunR1Signals(absRunDir, metrics, status, targetPassed, regPassed)

	trial := &TaskTrial{
		SchemaVersion:         SchemaVersionTaskTrial,
		TrialID:               "trial-" + runID,
		RunID:                 runID,
		TaskID:                taskID,
		DatasetSplit:          datasetSplit,
		RecipeID:              recipeID,
		RecipeContentSHA256:   recipeContentSHA,
		Status:                status,
		IsolationMode:         isoMode,
		PatchApplied:          patchApplied,
		PatchSHA256:           patchPtr,
		TargetTestsPassed:     targetPassed,
		RegressionTestsPassed: regPassed,
		Tokens: TokenUsage{
			Prompt:     metrics.promptTokens,
			Completion: metrics.completionTok,
		},
		CostUSD:                  math.Round(metrics.costUSD*1_000_000) / 1_000_000,
		WallClockS:               wallClock,
		RepairRounds:             metrics.repairRounds,
		DockerImageDigest:        digestPtr,
		TargetTestsSummary:       summaryPtr,
		FallbackTriggered:        r1.fallbackTriggered,
		FallbackModel:            r1.fallbackModel,
		FailureCategory:          r1.failureCategory,
		Friction:                 r1.friction,
		ValidForFormalComparison: r1.validForFormal,
	}

	if err := writeJSONDeterministic(trialPath, trial, opts.Overwrite); err != nil {
		return nil, err
	}
	return trial, nil
}

func evaluateRun(
	ctx context.Context,
	absRunDir string,
	baseCommit string,
	repoPath string,
	datasetSplit string,
	taskID string,
	ownedPaths []string,
	publicCmd []string,
	taskHiddenCmd []string,
	patchPath string,
	patchBytes []byte,
	metrics traceMetrics,
	isoMode string,
	opts Options,
	pythonBin string,
	timeout time.Duration,
) (status string, patchApplied bool, targetPassed bool, regPassed bool, summary string) {
	if patchBytes == nil {
		if metrics.terminalStatus != "" {
			return metrics.terminalStatus, false, false, false, metrics.terminalReason
		}
		return StatusPatchApplyFailed, false, false, false, "solution.patch not found"
	}
	patchText := string(bytes.TrimPrefix(patchBytes, []byte{0xef, 0xbb, 0xbf}))
	if strings.TrimSpace(patchText) == "" {
		return StatusPatchApplyFailed, false, false, false, "solution.patch is empty"
	}

	touched := extractPatchPaths(patchText)
	if len(ownedPaths) > 0 {
		if unowned := findUnownedPaths(touched, ownedPaths); len(unowned) > 0 {
			return StatusStopGateBlocked, false, false, false, "patch modifies unowned paths: " + strings.Join(unowned, ", ")
		}
	}

	secretsRoot := strings.TrimSpace(opts.SecretsDir)
	if secretsRoot == "" {
		secretsRoot = strings.TrimSpace(os.Getenv("AR_EVAL_SECRETS_DIR"))
	}
	if secretsRoot == "" {
		return StatusInfraError, false, false, false, "AR_EVAL_SECRETS_DIR / SecretsDir not configured"
	}
	hiddenDir := filepath.Join(secretsRoot, datasetSplit, taskID)
	hiddenInfo, err := os.Stat(hiddenDir)
	if err != nil || !hiddenInfo.IsDir() {
		return StatusInfraError, false, false, false, fmt.Sprintf("hidden eval directory not found: %s", hiddenDir)
	}

	if strings.TrimSpace(repoPath) == "" {
		return StatusInfraError, false, false, false, "task_input.repo_path is required"
	}
	sourceRepo := repoPath
	if !filepath.IsAbs(sourceRepo) {
		sourceRepo = filepath.Join(absRunDir, sourceRepo)
	}
	absRepo, err := filepath.Abs(sourceRepo)
	if err != nil {
		return StatusInfraError, false, false, false, fmt.Sprintf("resolve source repo: %v", err)
	}
	if st, statErr := os.Stat(absRepo); statErr != nil || !st.IsDir() {
		return StatusInfraError, false, false, false, fmt.Sprintf("source repo not found: %s", absRepo)
	}

	tempRoot, err := os.MkdirTemp("", "ar-judge-*")
	if err != nil {
		return StatusInfraError, false, false, false, fmt.Sprintf("create temp dir: %v", err)
	}
	defer os.RemoveAll(tempRoot)

	workRepo := filepath.Join(tempRoot, "checkout")
	env := strippedEnv(tempRoot, opts.GoCacheDir)

	if code, out, runErr := runSubprocess(ctx, tempRoot, env, timeout,
		"git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
		"clone", "--no-local", "--no-checkout", "--", absRepo, workRepo,
	); runErr != nil || code != 0 {
		return StatusInfraError, false, false, false, fmt.Sprintf("git clone failed: %s (%v)", trimTail(out, 400), runErr)
	}
	if code, out, runErr := runSubprocess(ctx, workRepo, env, timeout,
		"git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
		"checkout", "--detach", baseCommit,
	); runErr != nil || code != 0 {
		return StatusInfraError, false, false, false, fmt.Sprintf("git checkout %s failed: %s", baseCommit, trimTail(out, 400))
	}

	if code, out, runErr := runSubprocess(ctx, workRepo, env, timeout,
		"git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
		"apply", "--whitespace=nowarn", patchPath,
	); runErr != nil || code != 0 {
		return StatusPatchApplyFailed, false, false, false, trimTail(out, 400)
	}
	patchApplied = true

	var dockerExec *sandbox.DockerWorkspaceExecutor
	if isoMode == IsolationRootlessDocker {
		var dockErr error
		dockerExec, dockErr = sandbox.NewDockerWorkspaceExecutor(sandbox.DockerConfig{
			WorkspaceRoot: workRepo,
			BuildCacheDir: filepath.Join(tempRoot, "docker-cache"),
			ImageDigest:   opts.DockerImageDigest,
			Runner:        opts.DockerRunner,
		})
		if dockErr != nil {
			return StatusInfraError, patchApplied, false, false, fmt.Sprintf("init docker sandbox: %v", dockErr)
		}
	}

	execEvalCmd := func(argv []string) (int, string, error) {
		if dockerExec != nil {
			res, execErr := dockerExec.Exec(ctx, contracts.ExecRequest{
				Argv:    argv,
				Timeout: timeout,
			})
			if execErr != nil {
				return -1, res.Stdout + "\n" + res.Stderr, execErr
			}
			if res.TimedOut {
				return -1, res.Stdout + "\n" + res.Stderr, fmt.Errorf("container timed out after %s", timeout)
			}
			return res.ExitCode, res.Stdout + "\n" + res.Stderr, nil
		}
		return runSubprocess(ctx, workRepo, env, timeout, argv[0], argv[1:]...)
	}

	// Run public regression suite BEFORE staging hidden tests so e.g. `go test ./...`
	// never runs injected hidden assertions during the public regression check.
	var regOut string
	var regInfra bool
	if len(publicCmd) > 0 {
		resolvedPub := resolvePythonToken(publicCmd, pythonBin)
		code, out, runErr := execEvalCmd(resolvedPub)
		regOut = trimTail(out, 400)
		if runErr != nil {
			regInfra = true
			regOut = fmt.Sprintf("infra_error: %v", runErr)
		} else {
			regPassed = code == 0
		}
	} else {
		regPassed = true
		regOut = "no public regression command configured"
	}

	hiddenFiles, detectedLang, err := stageHiddenTests(hiddenDir, workRepo)
	if err != nil {
		return StatusInfraError, patchApplied, false, regPassed, fmt.Sprintf("stage hidden tests: %v", err)
	}
	if len(hiddenFiles) == 0 && len(opts.HiddenTestCmd) == 0 && len(taskHiddenCmd) == 0 {
		return StatusInfraError, patchApplied, false, regPassed, fmt.Sprintf("no hidden test files found in %s", hiddenDir)
	}

	hiddenCmd := opts.HiddenTestCmd
	if len(hiddenCmd) == 0 {
		hiddenCmd = taskHiddenCmd
	}
	if len(hiddenCmd) == 0 {
		switch detectedLang {
		case "go":
			hiddenCmd = []string{"go", "test", "-race", "-v", "./..."}
		case "node":
			hiddenCmd = append([]string{"node", "--test"}, hiddenFiles...)
		default:
			hiddenCmd = []string{pythonBin, "-m", "unittest", "discover", "-s", "_ar_hidden_eval", "-p", "*.py", "-q"}
		}
	} else {
		hiddenCmd = resolvePythonToken(hiddenCmd, pythonBin)
	}
	code, out, runErr := execEvalCmd(hiddenCmd)
	tgtOut := trimTail(out, 400)
	tgtInfra := false
	if runErr != nil {
		tgtInfra = true
		tgtOut = fmt.Sprintf("infra_error: %v", runErr)
	} else {
		targetPassed = code == 0
	}

	summary = fmt.Sprintf("target: %s | regression: %s", tgtOut, regOut)
	switch {
	case regInfra || tgtInfra:
		return StatusInfraError, patchApplied, targetPassed, regPassed, summary
	case targetPassed && regPassed:
		return StatusPassed, patchApplied, targetPassed, regPassed, summary
	default:
		return StatusFailed, patchApplied, targetPassed, regPassed, summary
	}
}

func strippedEnv(homeDir, goCacheDir string) []string {
	goCache := strings.TrimSpace(goCacheDir)
	if goCache == "" {
		goCache = filepath.Join(homeDir, "go-build")
	}
	env := []string{
		"PATH=" + os.Getenv("PATH"),
		"HOME=" + homeDir,
		"TMPDIR=" + homeDir,
		"TEMP=" + homeDir,
		"TMP=" + homeDir,
		"GOCACHE=" + goCache,
		"GOPATH=" + filepath.Join(homeDir, "gopath"),
		"GIT_CONFIG_NOSYSTEM=1",
		"GIT_CONFIG_GLOBAL=/dev/null",
		"PYTHONDONTWRITEBYTECODE=1",
	}
	return env
}

func runSubprocess(ctx context.Context, dir string, env []string, timeout time.Duration, bin string, args ...string) (int, string, error) {
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	cmd := exec.CommandContext(runCtx, bin, args...)
	cmd.Dir = dir
	cmd.Env = env
	out, err := cmd.CombinedOutput()
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		return -1, string(out), fmt.Errorf("timed out after %s", timeout)
	}
	if err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return exitErr.ExitCode(), string(out), nil
		}
		return -1, string(out), err
	}
	return 0, string(out), nil
}

func stageHiddenTests(hiddenDir, workRepo string) ([]string, string, error) {
	var goFiles, nodeFiles, pyFiles []string
	err := filepath.WalkDir(hiddenDir, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if d.IsDir() {
			return nil
		}
		rel, _ := filepath.Rel(hiddenDir, path)
		lower := strings.ToLower(d.Name())
		switch {
		case strings.HasSuffix(lower, ".go"):
			goFiles = append(goFiles, rel)
		case strings.HasSuffix(lower, ".test.mjs") || strings.HasSuffix(lower, ".test.js") || strings.HasSuffix(lower, ".test.ts"):
			nodeFiles = append(nodeFiles, rel)
		case strings.HasSuffix(lower, ".py"):
			pyFiles = append(pyFiles, rel)
		}
		return nil
	})
	if err != nil {
		return nil, "", err
	}

	hasGoTest := false
	for _, rel := range goFiles {
		if strings.HasSuffix(strings.ToLower(rel), "_test.go") {
			hasGoTest = true
			break
		}
	}

	var staged []string
	switch {
	case hasGoTest:
		for _, rel := range goFiles {
			dst := filepath.Join(workRepo, rel)
			if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
				return nil, "", err
			}
			if err := copyFile(filepath.Join(hiddenDir, rel), dst); err != nil {
				return nil, "", err
			}
			staged = append(staged, dst)
		}
		return staged, "go", nil
	case len(nodeFiles) > 0:
		dstDir := filepath.Join(workRepo, "_ar_hidden_eval")
		if err := os.MkdirAll(dstDir, 0o755); err != nil {
			return nil, "", err
		}
		for _, rel := range nodeFiles {
			base := filepath.Base(rel)
			dst := filepath.Join(dstDir, base)
			if err := copyFile(filepath.Join(hiddenDir, rel), dst); err != nil {
				return nil, "", err
			}
			staged = append(staged, "_ar_hidden_eval/"+base)
		}
		return staged, "node", nil
	case len(pyFiles) > 0:
		dstDir := filepath.Join(workRepo, "_ar_hidden_eval")
		if err := os.MkdirAll(dstDir, 0o755); err != nil {
			return nil, "", err
		}
		for _, rel := range pyFiles {
			dst := filepath.Join(dstDir, filepath.Base(rel))
			if err := copyFile(filepath.Join(hiddenDir, rel), dst); err != nil {
				return nil, "", err
			}
			staged = append(staged, dst)
		}
		return staged, "python", nil
	default:
		return nil, "", nil
	}
}

func copyFile(src, dst string) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(dst, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	if _, err := io.Copy(out, in); err != nil {
		_ = out.Close()
		return err
	}
	return out.Close()
}

func extractPatchPaths(patchText string) []string {
	seen := make(map[string]bool)
	var paths []string
	for _, line := range strings.Split(strings.ReplaceAll(patchText, "\r\n", "\n"), "\n") {
		var p string
		switch {
		case strings.HasPrefix(line, "+++ b/"):
			p = strings.TrimSpace(strings.TrimPrefix(line, "+++ b/"))
		case strings.HasPrefix(line, "--- a/"):
			p = strings.TrimSpace(strings.TrimPrefix(line, "--- a/"))
		default:
			continue
		}
		if p == "" || p == "/dev/null" {
			continue
		}
		clean := filepath.ToSlash(filepath.Clean(p))
		if !seen[clean] {
			seen[clean] = true
			paths = append(paths, clean)
		}
	}
	return paths
}

func findUnownedPaths(touched, owned []string) []string {
	var unowned []string
	for _, t := range touched {
		ok := false
		for _, raw := range owned {
			o := strings.TrimSuffix(filepath.ToSlash(filepath.Clean(raw)), "/")
			if o == "." || o == "" || t == o || strings.HasPrefix(t, o+"/") {
				ok = true
				break
			}
		}
		if !ok {
			unowned = append(unowned, t)
		}
	}
	return unowned
}

func parseTraceMetrics(tracePath string) (traceMetrics, error) {
	f, err := os.Open(tracePath)
	if errors.Is(err, os.ErrNotExist) {
		return traceMetrics{}, nil
	}
	if err != nil {
		return traceMetrics{}, err
	}
	defer f.Close()

	var m traceMetrics
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	first := true
	for scanner.Scan() {
		raw := scanner.Bytes()
		if first {
			raw = bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})
			first = false
		}
		line := strings.TrimSpace(string(raw))
		if line == "" {
			continue
		}
		var ev map[string]any
		if err := json.Unmarshal([]byte(line), &ev); err != nil {
			return traceMetrics{}, fmt.Errorf("invalid trace.jsonl line: %w", err)
		}

		kind := strings.ToLower(firstString(ev, "event", "type"))
		payload, _ := ev["payload"].(map[string]any)
		usage, _ := ev["usage"].(map[string]any)
		if usage == nil && payload != nil {
			usage, _ = payload["usage"].(map[string]any)
		}
		if usage == nil {
			if payload != nil && (payload["prompt_tokens"] != nil || payload["completion_tokens"] != nil) {
				usage = payload
			} else {
				usage = ev
			}
		}

		if pt, ok := intVal(usage["prompt_tokens"]); ok && pt > 0 {
			m.promptTokens += pt
		}
		if ct, ok := intVal(usage["completion_tokens"]); ok && ct > 0 {
			m.completionTok += ct
		}

		if cost, ok := floatVal(ev["cost_usd"]); ok && cost > 0 && (kind == "model_reply" || kind != "agent_exit") {
			m.costUSD += cost
		} else if payload != nil {
			if cost, ok := floatVal(payload["cost_usd"]); ok && cost > 0 {
				m.costUSD += cost
			}
		}

		if kind == "repair_round" || kind == "verify_repair_retry" {
			m.repairRounds++
		}

		hint := strings.ToLower(firstString(ev, "terminal_status", "status"))
		if hint == "" && payload != nil {
			hint = strings.ToLower(firstString(payload, "terminal_status", "status"))
		}
		if hint == "" {
			hint = kind
		}
		if hint == StatusStopGateBlocked || hint == StatusBudgetExceeded || hint == StatusInfraError {
			m.terminalStatus = hint
			reason := firstString(ev, "reason", "message")
			if reason == "" && payload != nil {
				reason = firstString(payload, "reason", "message")
			}
			if reason == "" {
				reason = hint
			}
			m.terminalReason = reason
		}

		if boolVal(ev["fallback_triggered"]) || boolVal(ev["used_fallback"]) ||
			(payload != nil && (boolVal(payload["fallback_triggered"]) || boolVal(payload["used_fallback"]))) {
			m.fallbackTriggered = true
			if fm := firstString(ev, "fallback_model"); fm != "" {
				m.fallbackModel = fm
			} else if payload != nil {
				if fm := firstString(payload, "fallback_model"); fm != "" {
					m.fallbackModel = fm
				} else if boolVal(payload["used_fallback"]) {
					if mdl := firstString(payload, "model"); mdl != "" {
						m.fallbackModel = mdl
					}
				}
			}
		}
		if fc := domain.FailureCategory(strings.TrimSpace(firstString(ev, "failure_category"))); fc != "" && fc.IsValid() {
			m.failureCategory = fc
		} else if payload != nil {
			if fc := domain.FailureCategory(strings.TrimSpace(firstString(payload, "failure_category"))); fc != "" && fc.IsValid() {
				m.failureCategory = fc
			}
		}
	}
	return m, scanner.Err()
}

type runR1Signals struct {
	fallbackTriggered bool
	fallbackModel     string
	failureCategory   domain.FailureCategory
	friction          *domain.FrictionRecord
	validForFormal    bool
}

func collectRunR1Signals(absRunDir string, metrics traceMetrics, status string, targetPassed, regPassed bool) runR1Signals {
	sig := runR1Signals{
		fallbackTriggered: metrics.fallbackTriggered,
		fallbackModel:     metrics.fallbackModel,
		failureCategory:   metrics.failureCategory,
	}

	if receipt, err := readJSONObject(filepath.Join(absRunDir, "lineage_receipt.json")); err == nil {
		if boolVal(receipt["fallback_triggered"]) {
			sig.fallbackTriggered = true
		}
		if sig.fallbackModel == "" {
			sig.fallbackModel = firstString(receipt, "fallback_model")
		}
		if sig.failureCategory == "" {
			if fc := domain.FailureCategory(strings.TrimSpace(firstString(receipt, "failure_category"))); fc != "" && fc.IsValid() {
				sig.failureCategory = fc
			}
		}
	}

	if rawAttr, err := os.ReadFile(filepath.Join(absRunDir, "attribution.json")); err == nil {
		var attr domain.TrialAttribution
		if json.Unmarshal(bytes.TrimPrefix(rawAttr, []byte{0xef, 0xbb, 0xbf}), &attr) == nil {
			if attr.FallbackTriggered {
				sig.fallbackTriggered = true
			}
			if sig.fallbackModel == "" && strings.TrimSpace(attr.FallbackModel) != "" {
				sig.fallbackModel = strings.TrimSpace(attr.FallbackModel)
			}
			if attr.FailureCategory != "" && attr.FailureCategory.IsValid() {
				sig.failureCategory = attr.FailureCategory
			}
			if attr.Friction != nil && attr.Friction.Validate() == nil {
				sig.friction = attr.Friction
			}
		}
	}

	if rawFriction, err := os.ReadFile(filepath.Join(absRunDir, "friction.json")); err == nil {
		var fr domain.FrictionRecord
		if json.Unmarshal(bytes.TrimPrefix(rawFriction, []byte{0xef, 0xbb, 0xbf}), &fr) == nil && fr.Validate() == nil {
			sig.friction = &fr
		}
	}

	// Reconcile 4-class attribution against blind judge verdict.
	switch status {
	case StatusPassed:
		sig.failureCategory = domain.FailureNone
	case StatusInfraError:
		sig.failureCategory = domain.FailureInfraNoise
	case StatusStopGateBlocked:
		sig.failureCategory = domain.FailureToolFriction
	default:
		if sig.failureCategory == "" {
			if regPassed && !targetPassed {
				sig.failureCategory = domain.FailureIntentGap
			} else {
				sig.failureCategory = domain.FailureModelReasoning
			}
		}
	}

	sig.validForFormal = !sig.fallbackTriggered && sig.failureCategory != domain.FailureInfraNoise && status != StatusInfraError
	return sig
}

func boolVal(v any) bool {
	b, ok := v.(bool)
	return ok && b
}

func readJSONObject(path string) (map[string]any, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var out map[string]any
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &out); err != nil {
		return nil, fmt.Errorf("parse %s: %w", filepath.Base(path), err)
	}
	if out == nil {
		return nil, fmt.Errorf("%s: expected JSON object", filepath.Base(path))
	}
	return out, nil
}

func writeJSONDeterministic(path string, v any, overwrite bool) error {
	compact, err := json.Marshal(v)
	if err != nil {
		return err
	}
	dec := json.NewDecoder(bytes.NewReader(compact))
	dec.UseNumber()
	var asMap map[string]any
	if err := dec.Decode(&asMap); err != nil {
		return err
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(asMap); err != nil {
		return err
	}
	flags := os.O_CREATE | os.O_WRONLY
	if overwrite {
		flags |= os.O_TRUNC
	} else {
		flags |= os.O_EXCL
	}
	f, err := os.OpenFile(path, flags, 0o644)
	if err != nil {
		return err
	}
	if _, err := f.Write(buf.Bytes()); err != nil {
		_ = f.Close()
		return err
	}
	return f.Close()
}

func parseCommand(raw any) ([]string, error) {
	if raw == nil {
		return nil, nil
	}
	switch v := raw.(type) {
	case string:
		fields := strings.Fields(v)
		if len(fields) == 0 {
			return nil, fmt.Errorf("empty command string")
		}
		return fields, nil
	case []any:
		out := make([]string, 0, len(v))
		for _, item := range v {
			s, ok := item.(string)
			if !ok || strings.TrimSpace(s) == "" {
				return nil, fmt.Errorf("command items must be non-empty strings")
			}
			out = append(out, s)
		}
		return out, nil
	default:
		return nil, fmt.Errorf("unsupported command type %T", raw)
	}
}

func resolvePythonToken(cmd []string, pythonBin string) []string {
	if strings.TrimSpace(pythonBin) == "" {
		pythonBin = "python3"
	}
	out := make([]string, len(cmd))
	for i, part := range cmd {
		switch {
		case part == "{python}":
			out[i] = pythonBin
		case i == 0 && part == "python":
			if _, err := exec.LookPath("python"); err != nil {
				out[i] = pythonBin
			} else {
				out[i] = part
			}
		default:
			out[i] = part
		}
	}
	return out
}

func strSliceVal(raw any) []string {
	items, ok := raw.([]any)
	if !ok {
		return nil
	}
	var out []string
	for _, it := range items {
		if s, ok := it.(string); ok && strings.TrimSpace(s) != "" {
			out = append(out, s)
		}
	}
	return out
}

func strVal(m map[string]any, key string) string {
	s, _ := m[key].(string)
	return s
}

func firstString(m map[string]any, keys ...string) string {
	for _, k := range keys {
		if s, ok := m[k].(string); ok && s != "" {
			return s
		}
	}
	return ""
}

func intVal(v any) (int, bool) {
	switch x := v.(type) {
	case float64:
		return int(x), true
	case int:
		return x, true
	case int64:
		return int(x), true
	case json.Number:
		if iv, err := x.Int64(); err == nil {
			return int(iv), true
		}
	}
	return 0, false
}

func floatVal(v any) (float64, bool) {
	switch x := v.(type) {
	case float64:
		return x, true
	case int:
		return float64(x), true
	case json.Number:
		if fv, err := x.Float64(); err == nil {
			return fv, true
		}
	}
	return 0, false
}

func trimTail(s string, maxLen int) string {
	s = strings.TrimSpace(s)
	if len(s) <= maxLen {
		return s
	}
	return s[len(s)-maxLen:]
}
