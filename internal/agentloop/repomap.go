package agentloop

import (
	"bytes"
	"context"
	"fmt"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

const (
	maxRepoMapFiles = 60
	maxRepoMapBytes = 3600
	maxSymbolsFile  = 12
)

var symbolDeclRe = regexp.MustCompile(`^\s*(?:export\s+)?(?:async\s+)?(?:def|class|func|type|interface|function)\s+[A-Za-z_][A-Za-z0-9_]*`)

// BuildRepoMapSummary scans the workspace via contracts.WorkspaceExecutor to produce a compact,
// deterministic directory & line-numbered symbol map for messages[1] (100% Prefix-Cache invariant).
// Having this map on Turn 1 eliminates blind `search_code(".*")` / directory-guessing turns.
func BuildRepoMapSummary(ctx context.Context, execBackend contracts.WorkspaceExecutor, ownedPaths []string) string {
	if execBackend == nil {
		return ""
	}
	files, err := execBackend.ListFiles(ctx, ".")
	if err != nil || len(files) == 0 {
		return ""
	}

	isOwned := func(slashRel string) bool {
		for _, raw := range ownedPaths {
			o := strings.TrimSuffix(filepath.ToSlash(filepath.Clean(raw)), "/")
			if o == "." || o == "" || slashRel == o || strings.HasPrefix(slashRel, o+"/") {
				return true
			}
		}
		return false
	}

	var ownedFiles, otherFiles []string
	for _, f := range files {
		if isOwned(f) {
			ownedFiles = append(ownedFiles, f)
		} else {
			otherFiles = append(otherFiles, f)
		}
	}
	sort.Strings(ownedFiles)
	sort.Strings(otherFiles)
	ordered := append(ownedFiles, otherFiles...)
	if len(ordered) > maxRepoMapFiles {
		ordered = ordered[:maxRepoMapFiles]
	}

	var b strings.Builder
	fmt.Fprintf(&b, "total_files=%d\n", len(files))
	for _, rel := range ordered {
		if b.Len() >= maxRepoMapBytes {
			b.WriteString("... [repo_map truncated]\n")
			break
		}
		tag := "[READONLY]"
		if isOwned(rel) {
			tag = "[OWNED]"
		}
		raw, readErr := execBackend.ReadFile(ctx, rel)
		if readErr != nil || bytes.IndexByte(raw, 0) >= 0 {
			fmt.Fprintf(&b, "%s %s\n", tag, rel)
			continue
		}
		lines := strings.Split(strings.ReplaceAll(string(raw), "\r\n", "\n"), "\n")
		fmt.Fprintf(&b, "%s %s (%d lines)\n", tag, rel, len(lines))

		// Extract compact 1-indexed symbol signatures for source files.
		ext := strings.ToLower(filepath.Ext(rel))
		if ext == ".py" || ext == ".go" || ext == ".ts" || ext == ".tsx" || ext == ".js" || ext == ".mjs" {
			symCount := 0
			for idx, line := range lines {
				if symbolDeclRe.MatchString(line) {
					sig := strings.TrimSpace(line)
					if len(sig) > 96 {
						sig = sig[:96] + "..."
					}
					fmt.Fprintf(&b, "  L%d: %s\n", idx+1, sig)
					symCount++
					if symCount >= maxSymbolsFile || b.Len() >= maxRepoMapBytes {
						break
					}
				}
			}
		}
	}
	return strings.TrimSpace(b.String())
}
