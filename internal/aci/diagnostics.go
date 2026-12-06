package aci

import (
	"context"
	"encoding/json"
	"go/parser"
	"go/scanner"
	"go/token"
	"os/exec"
	"path"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

// Diagnostic reports a sub-second stateless CLI or AST static check finding surfaced immediately after ApplyEdit.
type Diagnostic struct {
	Path     string `json:"path"`
	Line     int    `json:"line,omitempty"`
	Column   int    `json:"column,omitempty"`
	Severity string `json:"severity"`
	Source   string `json:"source"`
	Message  string `json:"message"`
	CodeLine string `json:"code_line,omitempty"`
}

var (
	goVetLineRe = regexp.MustCompile(`^((?:[A-Za-z]:)?[^:\r\n]+):(\d+):(?:(\d+):)?\s*(.+)$`)
	tscLineRe   = regexp.MustCompile(`^([^(]+)\((\d+),(\d+)\):\s*error\s+[A-Z0-9]+:\s*(.+)$`)
)

// runStatelessDiagnostics invokes stateless CLI tools (`go vet`, `pyright --outputjson`, `tsc --noEmit`)
// through contracts.WorkspaceExecutor alongside zero-process AST checks, avoiding resident LSP daemons.
func runStatelessDiagnostics(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string, updated []byte) []Diagnostic {
	ext := strings.ToLower(filepath.Ext(slashRel))
	var diags []Diagnostic
	switch ext {
	case ".go":
		if syntaxDiags := checkGoSyntax(slashRel, updated); len(syntaxDiags) > 0 {
			diags = syntaxDiags
		} else {
			diags = checkGoVetCLI(ctx, execBackend, buildCacheDir, slashRel)
		}
	case ".py":
		if pyrightDiags, ran := checkPyrightCLI(ctx, execBackend, buildCacheDir, slashRel); ran {
			diags = pyrightDiags
		} else {
			diags = checkPythonASTCLI(ctx, execBackend, buildCacheDir, slashRel)
		}
	case ".ts", ".tsx":
		diags = checkTypeScriptCLI(ctx, execBackend, buildCacheDir, slashRel)
	case ".js", ".mjs", ".cjs":
		diags = checkNodeSyntaxCLI(ctx, execBackend, buildCacheDir, slashRel)
	case ".json":
		diags = checkJSONSyntax(slashRel, updated)
	default:
		return nil
	}
	return attachDiagnosticCodeLines(diags, slashRel, updated)
}

func attachDiagnosticCodeLines(diags []Diagnostic, slashRel string, updated []byte) []Diagnostic {
	if len(diags) == 0 {
		return nil
	}
	lines := strings.Split(strings.ReplaceAll(string(updated), "\r\n", "\n"), "\n")
	for i := range diags {
		if diags[i].CodeLine == "" && diags[i].Path == slashRel && diags[i].Line >= 1 && diags[i].Line <= len(lines) {
			diags[i].CodeLine = strings.TrimSpace(lines[diags[i].Line-1])
		}
	}
	return diags
}

func checkGoSyntax(slashRel string, src []byte) []Diagnostic {
	fset := token.NewFileSet()
	_, err := parser.ParseFile(fset, slashRel, src, parser.AllErrors)
	if err == nil {
		return nil
	}
	var out []Diagnostic
	if list, ok := err.(scanner.ErrorList); ok {
		for _, item := range list {
			out = append(out, Diagnostic{
				Path:     slashRel,
				Line:     item.Pos.Line,
				Column:   item.Pos.Column,
				Severity: "error",
				Source:   "go/parser",
				Message:  item.Msg,
			})
			if len(out) >= 5 {
				break
			}
		}
		return out
	}
	return []Diagnostic{{
		Path:     slashRel,
		Severity: "error",
		Source:   "go/parser",
		Message:  err.Error(),
	}}
}

func checkGoVetCLI(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string) []Diagnostic {
	if execBackend == nil {
		return nil
	}
	if _, err := execBackend.ReadFile(ctx, "go.mod"); err != nil {
		return nil
	}
	if _, err := exec.LookPath("go"); err != nil {
		return nil
	}
	pkgDir := path.Dir(slashRel)
	target := "."
	if pkgDir != "." && pkgDir != "" {
		target = "./" + pkgDir
	}
	res, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{"go", "vet", target},
		BuildCacheDir: buildCacheDir,
		Timeout:       12 * time.Second,
	})
	if err != nil || res.ExitCode == 0 {
		return nil
	}
	combined := strings.ReplaceAll(res.Stderr+"\n"+res.Stdout, "\r\n", "\n")
	var out []Diagnostic
	for _, rawLine := range strings.Split(combined, "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		m := goVetLineRe.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		ln, _ := strconv.Atoi(m[2])
		col, _ := strconv.Atoi(m[3])
		out = append(out, Diagnostic{
			Path:     filepath.ToSlash(strings.TrimPrefix(m[1], "./")),
			Line:     ln,
			Column:   col,
			Severity: "error",
			Source:   "go-vet",
			Message:  strings.TrimSpace(m[4]),
		})
		if len(out) >= 5 {
			break
		}
	}
	return out
}

func checkPyrightCLI(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string) ([]Diagnostic, bool) {
	if execBackend == nil {
		return nil, false
	}
	pyrightBin, err := exec.LookPath("pyright")
	if err != nil {
		return nil, false
	}
	res, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{pyrightBin, "--outputjson", slashRel},
		BuildCacheDir: buildCacheDir,
		Timeout:       5 * time.Second,
	})
	if err != nil || strings.TrimSpace(res.Stdout) == "" {
		return nil, false
	}
	var report struct {
		GeneralDiagnostics []struct {
			File     string `json:"file"`
			Severity string `json:"severity"`
			Message  string `json:"message"`
			Range    struct {
				Start struct {
					Line      int `json:"line"`
					Character int `json:"character"`
				} `json:"start"`
			} `json:"range"`
		} `json:"generalDiagnostics"`
	}
	if err := json.Unmarshal([]byte(res.Stdout), &report); err != nil {
		return nil, false
	}
	var out []Diagnostic
	for _, d := range report.GeneralDiagnostics {
		if d.Severity != "error" && d.Severity != "warning" {
			continue
		}
		out = append(out, Diagnostic{
			Path:     slashRel,
			Line:     d.Range.Start.Line + 1,
			Column:   d.Range.Start.Character + 1,
			Severity: d.Severity,
			Source:   "pyright",
			Message:  d.Message,
		})
		if len(out) >= 5 {
			break
		}
	}
	return out, true
}

func checkPythonASTCLI(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string) []Diagnostic {
	if execBackend == nil {
		return nil
	}
	pyBin := ""
	for _, candidate := range []string{"python3", "python"} {
		if resolved, err := exec.LookPath(candidate); err == nil {
			pyBin = resolved
			break
		}
	}
	if pyBin == "" {
		return nil
	}
	const script = `import ast, json, pathlib, sys
p = pathlib.Path(sys.argv[1])
try:
    ast.parse(p.read_text(encoding="utf-8-sig"), filename=sys.argv[1])
except SyntaxError as e:
    print(json.dumps({"line": e.lineno or 0, "col": e.offset or 0, "msg": e.msg or str(e)}))
`
	res, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{pyBin, "-E", "-s", "-B", "-c", script, slashRel},
		BuildCacheDir: buildCacheDir,
		Timeout:       2 * time.Second,
	})
	if err != nil || strings.TrimSpace(res.Stdout) == "" {
		return nil
	}
	var parsed struct {
		Line int    `json:"line"`
		Col  int    `json:"col"`
		Msg  string `json:"msg"`
	}
	if err := json.Unmarshal([]byte(strings.TrimSpace(res.Stdout)), &parsed); err != nil || parsed.Msg == "" {
		return nil
	}
	return []Diagnostic{{
		Path:     slashRel,
		Line:     parsed.Line,
		Column:   parsed.Col,
		Severity: "error",
		Source:   "python/ast",
		Message:  parsed.Msg,
	}}
}

func checkTypeScriptCLI(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string) []Diagnostic {
	if execBackend == nil {
		return nil
	}
	if _, err := execBackend.ReadFile(ctx, "tsconfig.json"); err != nil {
		return nil
	}
	tscBin, err := exec.LookPath("tsc")
	if err != nil {
		return nil
	}
	res, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{tscBin, "--noEmit", "--pretty", "false"},
		BuildCacheDir: buildCacheDir,
		Timeout:       6 * time.Second,
	})
	if err != nil || res.ExitCode == 0 {
		return nil
	}
	var out []Diagnostic
	for _, rawLine := range strings.Split(strings.ReplaceAll(res.Stdout+"\n"+res.Stderr, "\r\n", "\n"), "\n") {
		m := tscLineRe.FindStringSubmatch(strings.TrimSpace(rawLine))
		if m == nil {
			continue
		}
		ln, _ := strconv.Atoi(m[2])
		col, _ := strconv.Atoi(m[3])
		out = append(out, Diagnostic{
			Path:     filepath.ToSlash(m[1]),
			Line:     ln,
			Column:   col,
			Severity: "error",
			Source:   "tsc",
			Message:  strings.TrimSpace(m[4]),
		})
		if len(out) >= 5 {
			break
		}
	}
	return out
}

func checkNodeSyntaxCLI(ctx context.Context, execBackend contracts.WorkspaceExecutor, buildCacheDir, slashRel string) []Diagnostic {
	if execBackend == nil {
		return nil
	}
	nodeBin, err := exec.LookPath("node")
	if err != nil {
		return nil
	}
	res, err := execBackend.Exec(ctx, contracts.ExecRequest{
		Argv:          []string{nodeBin, "--check", slashRel},
		BuildCacheDir: buildCacheDir,
		Timeout:       3 * time.Second,
	})
	if err != nil || res.ExitCode == 0 {
		return nil
	}
	msg := strings.TrimSpace(res.Stderr)
	if msg == "" {
		msg = strings.TrimSpace(res.Stdout)
	}
	if msg == "" {
		return nil
	}
	lines := strings.Split(strings.ReplaceAll(msg, "\r\n", "\n"), "\n")
	summary := lines[0]
	for _, l := range lines {
		if strings.Contains(l, "SyntaxError:") {
			summary = strings.TrimSpace(l)
			break
		}
	}
	return []Diagnostic{{
		Path:     slashRel,
		Severity: "error",
		Source:   "node-check",
		Message:  summary,
	}}
}

func checkJSONSyntax(slashRel string, src []byte) []Diagnostic {
	if json.Valid(src) {
		return nil
	}
	var v any
	err := json.Unmarshal(src, &v)
	if err == nil {
		return nil
	}
	return []Diagnostic{{
		Path:     slashRel,
		Severity: "error",
		Source:   "encoding/json",
		Message:  err.Error(),
	}}
}
