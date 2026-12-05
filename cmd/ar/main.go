package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

const version = "0.1.0-m1-scaffold"

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	switch os.Args[1] {
	case "version":
		out := map[string]string{
			"binary":  "ar",
			"version": version,
			"go":      runtime.Version(),
			"os_arch": runtime.GOOS + "/" + runtime.GOARCH,
		}
		b, _ := json.MarshalIndent(out, "", "  ")
		fmt.Println(string(b))
	case "validate":
		os.Exit(runValidate(os.Args[2:]))
	case "check-boundaries":
		os.Exit(runCheckBoundaries(os.Args[2:]))
	case "-h", "--help", "help":
		usage()
	default:
		fmt.Fprintf(os.Stderr, "unknown subcommand %q\n", os.Args[1])
		usage()
		os.Exit(2)
	}
}

func usage() {
	fmt.Println(`ar — Auto Research Go Control Plane CLI (M1 Foundation)

Usage:
  ar version                          Print binary and runtime metadata
  ar validate --run-dir <path>        Verify the 5 cross-file SHA-256 contract invariants
  ar check-boundaries [--root <dir>]  Verify one-way Go module import firewall`)
}

func runValidate(args []string) int {
	fs := flag.NewFlagSet("validate", flag.ContinueOnError)
	runDir := fs.String("run-dir", "", "path to runs/<run_id> artifact directory")
	if err := fs.Parse(args); err != nil {
		return 2
	}
	if *runDir == "" {
		fmt.Fprintln(os.Stderr, "error: --run-dir is required")
		return 2
	}
	report, err := contracts.VerifyRunDir(*runDir)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	b, _ := json.MarshalIndent(report, "", "  ")
	fmt.Println(string(b))
	if !report.OK {
		return 1
	}
	return 0
}

// runCheckBoundaries enforces the one-way dependency firewall:
// execution packages (aci, stopgates, scheduler) must NEVER import evaluation packages (judge, gate).
func runCheckBoundaries(args []string) int {
	flags := flag.NewFlagSet("check-boundaries", flag.ContinueOnError)
	root := flags.String("root", ".", "repository root")
	if err := flags.Parse(args); err != nil {
		return 2
	}
	internalDir := filepath.Join(*root, "internal")
	fset := token.NewFileSet()
	var violations []string

	err := filepath.WalkDir(internalDir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			if os.IsNotExist(err) {
				return nil
			}
			return err
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") {
			return nil
		}
		rel, _ := filepath.Rel(internalDir, path)
		pkg := strings.Split(filepath.ToSlash(rel), "/")[0]
		if pkg != "aci" && pkg != "stopgates" && pkg != "scheduler" && pkg != "harness" {
			return nil
		}
		fileAST, parseErr := parser.ParseFile(fset, path, nil, parser.ImportsOnly)
		if parseErr != nil {
			return parseErr
		}
		for _, imp := range fileAST.Imports {
			importPath := strings.Trim(imp.Path.Value, `"`)
			if strings.Contains(importPath, "/internal/judge") || strings.Contains(importPath, "/internal/gate") {
				violations = append(violations, fmt.Sprintf("%s imports forbidden %s", filepath.ToSlash(rel), importPath))
			}
		}
		return nil
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		return 1
	}
	out := map[string]any{
		"ok":         len(violations) == 0,
		"violations": violations,
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	if len(violations) > 0 {
		return 1
	}
	return 0
}
