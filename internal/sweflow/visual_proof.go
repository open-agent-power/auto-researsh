package sweflow

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

const (
	VisualHealthSchemaVersion = "auto-research.visual-health/v0.1"

	VisualStatusPassed             = "passed"
	VisualStatusDegradedStatic     = "degraded_static_audit"
	VisualStatusFailed             = "failed"
	VisualCaptureModePlaywright    = "playwright"
	VisualCaptureModeChromium      = "headless_chromium"
	VisualCaptureModeStaticAudit   = "static_audit"
)

var (
	htmlTitleRe      = regexp.MustCompile(`(?is)<title[^>]*>(.*?)</title>`)
	htmlBodyRe       = regexp.MustCompile(`(?is)<body[^>]*>(.*?)</body>`)
	htmlTagStripRe   = regexp.MustCompile(`(?is)<[^>]+>`)
	htmlAssetRefRe   = regexp.MustCompile(`(?is)<(?:link|script)\b[^>]*?\b(?:href|src)\s*=\s*["']([^"']+)["']`)
	rootMountRe      = regexp.MustCompile(`(?is)\bid\s*=\s*["'](?:app|root|ar-shell|page-content|main)["']|<main\b`)
	slopHexRe        = regexp.MustCompile(`#7[cC]3[aA][eE][dD]`)
	transitionAllRe  = regexp.MustCompile(`(?i)transition\s*:\s*all\b`)
	frontendExtSet   = map[string]bool{
		".css": true, ".scss": true, ".sass": true, ".less": true,
		".html": true, ".htm": true,
		".ts": true, ".tsx": true, ".js": true, ".jsx": true, ".mjs": true,
		".vue": true, ".svelte": true,
	}
)

// VisualProofRequest provides repository, dispatch, and modified-file context to VisualProofCapturer.
type VisualProofRequest struct {
	RepoRoot      string   `json:"repo_root"`
	DispatchDir   string   `json:"dispatch_dir"`
	RunID         string   `json:"run_id"`
	ModifiedFiles []string `json:"modified_files,omitempty"`
	HealthURL     string   `json:"health_url,omitempty"`
	WebDir        string   `json:"web_dir,omitempty"`
}

// DOMHealthMetrics captures structural, bundle-reference, and runtime DOM indicators.
type DOMHealthMetrics struct {
	HTMLExists           bool     `json:"html_exists"`
	CSSExists            bool     `json:"css_exists"`
	JSExists             bool     `json:"js_exists"`
	RootMountPresent     bool     `json:"root_mount_present"`
	NonEmptyBody         bool     `json:"non_empty_body"`
	TitlePresent         bool     `json:"title_present"`
	AssetRefsValid       bool     `json:"asset_refs_valid"`
	MissingAssetRefs     []string `json:"missing_asset_refs,omitempty"`
	CheckedAssetRefs     []string `json:"checked_asset_refs,omitempty"`
	HTMLBytes            int      `json:"html_bytes"`
	CSSBytes             int      `json:"css_bytes"`
	JSBytes              int      `json:"js_bytes"`
	DOMTextLength        int      `json:"dom_text_length,omitempty"`
	ConsoleErrorCount    int      `json:"console_error_count,omitempty"`
	ZeroHeightRoot       bool     `json:"zero_height_root,omitempty"`
	ForbiddenSlopMatches []string `json:"forbidden_slop_matches,omitempty"`
}

// VisualHealthReport is persisted to <dispatchDir>/visual_health.json and exposed by GET /api/v1/dispatch.
type VisualHealthReport struct {
	SchemaVersion  string           `json:"schema_version"`
	RunID          string           `json:"run_id"`
	Triggered      bool             `json:"triggered"`
	Status         string           `json:"status"`
	CaptureMode    string           `json:"capture_mode"`
	BrowserBinary  string           `json:"browser_binary,omitempty"`
	Reason         string           `json:"reason,omitempty"`
	WebDirRel      string           `json:"web_dir_rel,omitempty"`
	ModifiedFiles  []string         `json:"modified_files,omitempty"`
	BeforeProofRel string           `json:"before_proof_rel,omitempty"`
	AfterProofRel  string           `json:"after_proof_rel,omitempty"`
	DOMMetrics     DOMHealthMetrics `json:"dom_metrics"`
	Checks         []string         `json:"checks,omitempty"`
	Warnings       []string         `json:"warnings,omitempty"`
	Errors         []string         `json:"errors,omitempty"`
	Passed         bool             `json:"passed"`
	RecordedAt     string           `json:"recorded_at"`
}

// VisualProofCapturer captures real browser screenshots/DOM health or degrades honestly to static audit.
type VisualProofCapturer interface {
	Capture(ctx context.Context, req VisualProofRequest) (VisualHealthReport, error)
}

// HasFrontendChanges returns true when any modified file touches frontend/UI paths or extensions.
func HasFrontendChanges(modifiedFiles []string) bool {
	for _, raw := range modifiedFiles {
		norm := strings.TrimPrefix(filepath.ToSlash(filepath.Clean(strings.TrimSpace(raw))), "./")
		if norm == "" || norm == "." {
			continue
		}
		lower := strings.ToLower(norm)
		if strings.HasPrefix(lower, "frontend/") ||
			strings.HasPrefix(lower, "src/autoresearch/web/") ||
			strings.HasPrefix(lower, "web/") {
			return true
		}
		ext := strings.ToLower(filepath.Ext(lower))
		if frontendExtSet[ext] {
			return true
		}
	}
	return false
}

// DefaultVisualProofCapturer probes local headless Chromium/Playwright and degrades to deterministic static audit.
type DefaultVisualProofCapturer struct {
	// BrowserProbe optionally overrides local browser detection (used in deterministic tests).
	BrowserProbe   func() (mode string, binPath string)
	CommandTimeout time.Duration
}

// Capture runs browser visual proof when available, or honest degraded_static_audit on HTML/CSS/JS bundles.
func (c *DefaultVisualProofCapturer) Capture(ctx context.Context, req VisualProofRequest) (VisualHealthReport, error) {
	if err := ctx.Err(); err != nil {
		return VisualHealthReport{}, err
	}
	nowISO := time.Now().UTC().Format(time.RFC3339)
	report := VisualHealthReport{
		SchemaVersion: VisualHealthSchemaVersion,
		RunID:         req.RunID,
		Triggered:     true,
		ModifiedFiles: append([]string(nil), req.ModifiedFiles...),
		RecordedAt:    nowISO,
	}

	webDir, webRel := resolveVisualWebDir(req.RepoRoot, req.WebDir)
	report.WebDirRel = webRel
	metrics, checks, warnings, errs := runStaticBundleAudit(webDir)
	report.DOMMetrics = metrics
	report.Checks = append(report.Checks, checks...)
	report.Warnings = append(report.Warnings, warnings...)
	report.Errors = append(report.Errors, errs...)

	probeFn := c.BrowserProbe
	if probeFn == nil {
		probeFn = detectLocalHeadlessBrowser
	}
	mode, binPath := probeFn()

	if mode == "" || binPath == "" {
		report.Status = VisualStatusDegradedStatic
		report.CaptureMode = VisualCaptureModeStaticAudit
		report.Reason = "no headless Chromium or Playwright binary detected on host; executed deterministic static HTML/CSS/bundle audit without fabricating screenshots"
		report.Passed = len(report.Errors) == 0 && metrics.HTMLExists && metrics.NonEmptyBody && metrics.RootMountPresent && metrics.AssetRefsValid
		if !report.Passed && len(report.Errors) == 0 {
			report.Errors = append(report.Errors, "static HTML/bundle audit failed structural health checks")
		}
		return report, nil
	}

	report.BrowserBinary = binPath
	report.CaptureMode = mode
	timeout := c.CommandTimeout
	if timeout <= 0 {
		timeout = 20 * time.Second
	}
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	afterName := "after_proof.png"
	afterAbs := filepath.Join(req.DispatchDir, afterName)

	targetURL := strings.TrimSpace(req.HealthURL)
	var stopSrv func()
	if targetURL == "" && metrics.HTMLExists {
		srvURL, cleanup, srvErr := startEphemeralWebServer(webDir)
		if srvErr == nil {
			targetURL = srvURL
			stopSrv = cleanup
		} else {
			report.Warnings = append(report.Warnings, fmt.Sprintf("ephemeral static preview server failed: %v", srvErr))
		}
	}
	if stopSrv != nil {
		defer stopSrv()
	}

	if targetURL == "" {
		report.Status = VisualStatusDegradedStatic
		report.CaptureMode = VisualCaptureModeStaticAudit
		report.Reason = "headless browser found but no preview URL or built index.html available; fell back to static audit"
		report.Passed = len(report.Errors) == 0 && metrics.HTMLExists && metrics.NonEmptyBody && metrics.RootMountPresent && metrics.AssetRefsValid
		return report, nil
	}

	domHTML, capErr := captureWithBrowser(runCtx, mode, binPath, targetURL, afterAbs)
	if capErr != nil {
		report.Status = VisualStatusDegradedStatic
		report.CaptureMode = VisualCaptureModeStaticAudit
		report.Reason = fmt.Sprintf("headless capture failed (%v); fell back to deterministic static audit", capErr)
		report.Warnings = append(report.Warnings, report.Reason)
		report.Passed = len(report.Errors) == 0 && metrics.HTMLExists && metrics.NonEmptyBody && metrics.RootMountPresent && metrics.AssetRefsValid
		return report, nil
	}

	if info, statErr := os.Stat(afterAbs); statErr == nil && info.Size() > 0 {
		report.AfterProofRel = afterName
	}
	if domHTML != "" {
		domTextLen := measureDOMTextLength(domHTML)
		report.DOMMetrics.DOMTextLength = domTextLen
		report.Checks = append(report.Checks, fmt.Sprintf("headless_dom_text_chars=%d", domTextLen))
		if domTextLen == 0 && !metrics.NonEmptyBody {
			report.Errors = append(report.Errors, "rendered DOM body is completely empty")
		}
	}
	report.Checks = append(report.Checks, "headless_screenshot_captured")
	report.Passed = len(report.Errors) == 0 && report.AfterProofRel != ""
	if report.Passed {
		report.Status = VisualStatusPassed
	} else {
		report.Status = VisualStatusFailed
	}
	return report, nil
}

func detectLocalHeadlessBrowser() (string, string) {
	for _, bin := range []string{"chromium", "chromium-browser", "google-chrome", "google-chrome-stable"} {
		if path, err := exec.LookPath(bin); err == nil && path != "" {
			return VisualCaptureModeChromium, path
		}
	}
	if path, err := exec.LookPath("playwright"); err == nil && path != "" {
		return VisualCaptureModePlaywright, path
	}
	return "", ""
}

func captureWithBrowser(ctx context.Context, mode, binPath, targetURL, screenshotOut string) (string, error) {
	if mode == VisualCaptureModePlaywright {
		if err := exec.CommandContext(ctx, binPath, "screenshot", targetURL, screenshotOut).Run(); err != nil {
			return "", fmt.Errorf("playwright screenshot: %w", err)
		}
		return "", nil
	}

	// Headless Chromium screenshot + DOM dump without shell interpolation.
	var shotErr bytes.Buffer
	shotCmd := exec.CommandContext(
		ctx,
		binPath,
		"--headless",
		"--disable-gpu",
		"--window-size=1280,800",
		"--screenshot="+screenshotOut,
		targetURL,
	)
	shotCmd.Stderr = &shotErr
	if err := shotCmd.Run(); err != nil {
		return "", fmt.Errorf("chromium screenshot: %w (%s)", err, firstNonEmptyLines(shotErr.String(), 2, 180))
	}

	var domOut, domErr bytes.Buffer
	domCmd := exec.CommandContext(
		ctx,
		binPath,
		"--headless",
		"--disable-gpu",
		"--dump-dom",
		targetURL,
	)
	domCmd.Stdout = &domOut
	domCmd.Stderr = &domErr
	if err := domCmd.Run(); err != nil {
		return "", nil
	}
	return domOut.String(), nil
}

func startEphemeralWebServer(webDir string) (string, func(), error) {
	if strings.TrimSpace(webDir) == "" {
		return "", nil, errors.New("webDir is empty")
	}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return "", nil, err
	}
	srv := &http.Server{
		Handler:           http.FileServer(http.Dir(webDir)),
		ReadHeaderTimeout: 5 * time.Second,
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		_ = srv.Serve(ln)
	}()
	cleanup := func() {
		shutCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutCtx)
		<-done
	}
	return "http://" + ln.Addr().String() + "/index.html", cleanup, nil
}

func resolveVisualWebDir(repoRoot, explicitWebDir string) (string, string) {
	if strings.TrimSpace(explicitWebDir) != "" {
		abs := explicitWebDir
		if !filepath.IsAbs(abs) && strings.TrimSpace(repoRoot) != "" {
			abs = filepath.Join(repoRoot, abs)
		}
		rel := explicitWebDir
		if r, err := filepath.Rel(repoRoot, abs); err == nil {
			rel = filepath.ToSlash(r)
		}
		return abs, rel
	}
	candidates := []string{
		filepath.Join("src", "autoresearch", "web"),
		filepath.Join("frontend", "dist"),
		"frontend",
	}
	for _, rel := range candidates {
		cand := filepath.Join(repoRoot, rel)
		if info, err := os.Stat(filepath.Join(cand, "index.html")); err == nil && info.Mode().IsRegular() {
			return cand, filepath.ToSlash(rel)
		}
	}
	defaultRel := filepath.Join("src", "autoresearch", "web")
	return filepath.Join(repoRoot, defaultRel), filepath.ToSlash(defaultRel)
}

func runStaticBundleAudit(webDir string) (DOMHealthMetrics, []string, []string, []string) {
	var (
		metrics  DOMHealthMetrics
		checks   []string
		warnings []string
		errorsL  []string
	)
	metrics.AssetRefsValid = true

	indexPath := filepath.Join(webDir, "index.html")
	rawHTML, err := os.ReadFile(indexPath)
	if err != nil {
		metrics.AssetRefsValid = false
		errorsL = append(errorsL, fmt.Sprintf("missing or unreadable index.html in %s: %v", webDir, err))
		return metrics, checks, warnings, errorsL
	}
	metrics.HTMLExists = true
	metrics.HTMLBytes = len(rawHTML)
	htmlStr := string(rawHTML)
	checks = append(checks, fmt.Sprintf("index_html_bytes=%d", len(rawHTML)))

	if strings.TrimSpace(htmlStr) == "" {
		errorsL = append(errorsL, "index.html is empty (blank page)")
		return metrics, checks, warnings, errorsL
	}

	if m := htmlTitleRe.FindStringSubmatch(htmlStr); len(m) == 2 && strings.TrimSpace(m[1]) != "" {
		metrics.TitlePresent = true
		checks = append(checks, "title_present=true")
	} else {
		warnings = append(warnings, "index.html missing non-empty <title>")
	}

	if m := htmlBodyRe.FindStringSubmatch(htmlStr); len(m) == 2 && strings.TrimSpace(m[1]) != "" {
		metrics.NonEmptyBody = true
		metrics.DOMTextLength = measureDOMTextLength(m[1])
		checks = append(checks, "non_empty_body=true")
	} else {
		errorsL = append(errorsL, "index.html has empty or missing <body> (fatal blank page)")
	}

	if rootMountRe.MatchString(htmlStr) {
		metrics.RootMountPresent = true
		checks = append(checks, "root_mount_present=true")
	} else {
		errorsL = append(errorsL, "index.html missing root mount element (#app/#root/#ar-shell/#page-content/<main>)")
	}

	refs := extractLocalAssetRefs(htmlStr)
	for _, ref := range refs {
		metrics.CheckedAssetRefs = append(metrics.CheckedAssetRefs, ref)
		cleanRef := strings.TrimPrefix(strings.SplitN(strings.SplitN(ref, "?", 2)[0], "#", 2)[0], "/")
		if cleanRef == "" {
			continue
		}
		target := filepath.Clean(filepath.Join(webDir, filepath.FromSlash(cleanRef)))
		rel, relErr := filepath.Rel(filepath.Clean(webDir), target)
		if relErr != nil || strings.HasPrefix(rel, "..") {
			metrics.MissingAssetRefs = append(metrics.MissingAssetRefs, ref)
			errorsL = append(errorsL, fmt.Sprintf("asset ref %q escapes web bundle root", ref))
			continue
		}
		info, statErr := os.Stat(target)
		if statErr != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			metrics.MissingAssetRefs = append(metrics.MissingAssetRefs, ref)
			errorsL = append(errorsL, fmt.Sprintf("referenced asset %q missing or empty", ref))
		}
	}
	if len(metrics.MissingAssetRefs) > 0 {
		metrics.AssetRefsValid = false
	} else if len(metrics.CheckedAssetRefs) > 0 {
		checks = append(checks, fmt.Sprintf("asset_refs_verified=%d", len(metrics.CheckedAssetRefs)))
	}

	// Inspect CSS & JS bundle sizes and static policy slop checks.
	_ = filepath.WalkDir(webDir, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil || d.IsDir() {
			return nil
		}
		ext := strings.ToLower(filepath.Ext(d.Name()))
		if ext != ".css" && ext != ".js" && ext != ".mjs" {
			return nil
		}
		raw, rErr := os.ReadFile(path)
		if rErr != nil {
			return nil
		}
		if ext == ".css" {
			metrics.CSSExists = true
			metrics.CSSBytes += len(raw)
			if slopHexRe.Match(raw) {
				metrics.ForbiddenSlopMatches = append(metrics.ForbiddenSlopMatches, d.Name()+":#7C3AED")
			}
			if transitionAllRe.Match(raw) {
				metrics.ForbiddenSlopMatches = append(metrics.ForbiddenSlopMatches, d.Name()+":transition-all")
			}
		} else {
			metrics.JSExists = true
			metrics.JSBytes += len(raw)
		}
		return nil
	})
	if len(metrics.ForbiddenSlopMatches) > 0 {
		sort.Strings(metrics.ForbiddenSlopMatches)
		errorsL = append(errorsL, "forbidden UI policy patterns detected: "+strings.Join(metrics.ForbiddenSlopMatches, ", "))
	}
	return metrics, checks, warnings, errorsL
}

func extractLocalAssetRefs(htmlStr string) []string {
	matches := htmlAssetRefRe.FindAllStringSubmatch(htmlStr, -1)
	seen := make(map[string]bool)
	var out []string
	for _, m := range matches {
		if len(m) < 2 {
			continue
		}
		ref := strings.TrimSpace(m[1])
		if ref == "" || strings.HasPrefix(ref, "http://") || strings.HasPrefix(ref, "https://") || strings.HasPrefix(ref, "//") || strings.HasPrefix(ref, "data:") {
			continue
		}
		if !seen[ref] {
			seen[ref] = true
			out = append(out, ref)
		}
	}
	return out
}

func measureDOMTextLength(htmlFragment string) int {
	stripped := htmlTagStripRe.ReplaceAllString(htmlFragment, " ")
	fields := strings.Fields(stripped)
	return len(strings.Join(fields, " "))
}
