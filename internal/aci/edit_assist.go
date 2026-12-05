package aci

import (
	"fmt"
	"strings"
)

const (
	defaultMaxShellOutputBytes = 12 * 1024
	shellHeadKeepBytes         = 4 * 1024
	shellTailKeepBytes         = 8 * 1024
)

// matchAndReplaceEdit handles exact matching first, then CRLF/LF-normalized matching while preserving
// the file's dominant line-ending style. On failure, it returns a rich error with 1-indexed line hints.
func matchAndReplaceEdit(slashRel, content, target, replacement string) (string, error) {
	if target == "" {
		return "", fmt.Errorf("%w: empty target in %s", ErrTargetNotFound, slashRel)
	}

	// Fast path: exact byte match.
	if exactCount := strings.Count(content, target); exactCount == 1 {
		return strings.Replace(content, target, replacement, 1), nil
	} else if exactCount > 1 {
		lines := findOccurrenceLines(normalizeLF(content), normalizeLF(target))
		return "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
			ErrTargetAmbiguous, exactCount, lines, slashRel)
	}

	// Second path: CRLF <-> LF tolerant exact match preserving file's line ending style.
	useCRLF := strings.Contains(content, "\r\n")
	normContent := normalizeLF(content)
	normTarget := normalizeLF(target)
	normReplacement := normalizeLF(replacement)

	if normCount := strings.Count(normContent, normTarget); normCount == 1 {
		updated := strings.Replace(normContent, normTarget, normReplacement, 1)
		if useCRLF {
			updated = strings.ReplaceAll(updated, "\n", "\r\n")
		}
		return updated, nil
	} else if normCount > 1 {
		lines := findOccurrenceLines(normContent, normTarget)
		return "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
			ErrTargetAmbiguous, normCount, lines, slashRel)
	}

	// Not found: surface a nearby line-numbered window based on the first non-empty anchor line of target.
	hint := buildNearMissSnippet(normContent, normTarget)
	if hint != "" {
		return "", fmt.Errorf("%w in %s. Nearest lines in file:\n%s", ErrTargetNotFound, slashRel, hint)
	}
	return "", fmt.Errorf("%w in %s", ErrTargetNotFound, slashRel)
}

func normalizeLF(s string) string {
	return strings.ReplaceAll(s, "\r\n", "\n")
}

func findOccurrenceLines(normContent, normTarget string) []int {
	var lines []int
	offset := 0
	for {
		idx := strings.Index(normContent[offset:], normTarget)
		if idx < 0 {
			break
		}
		absIdx := offset + idx
		lineNo := strings.Count(normContent[:absIdx], "\n") + 1
		lines = append(lines, lineNo)
		offset = absIdx + max(1, len(normTarget))
	}
	return lines
}

func buildNearMissSnippet(normContent, normTarget string) string {
	fileLines := strings.Split(normContent, "\n")
	if len(fileLines) == 0 {
		return ""
	}
	var anchor string
	for _, tl := range strings.Split(normTarget, "\n") {
		trimmed := strings.TrimSpace(tl)
		if len(trimmed) >= 3 {
			anchor = trimmed
			break
		}
	}

	bestLine := -1
	bestScore := 0
	if anchor != "" {
		anchorLower := strings.ToLower(anchor)
		anchorTokens := strings.Fields(anchorLower)
		for idx, fl := range fileLines {
			flTrim := strings.TrimSpace(fl)
			if flTrim == "" {
				continue
			}
			flLower := strings.ToLower(flTrim)
			score := 0
			if flTrim == anchor {
				score = 100
			} else if strings.Contains(flLower, anchorLower) || strings.Contains(anchorLower, flLower) {
				score = 60
			} else {
				for _, tok := range anchorTokens {
					if len(tok) >= 3 && strings.Contains(flLower, tok) {
						score += 10
					}
				}
			}
			if score > bestScore {
				bestScore = score
				bestLine = idx + 1
			}
		}
	}

	// If file is short (<= 30 lines) and no strong anchor matched, show the first 25 lines directly.
	startLine, endLine := 1, min(len(fileLines), 25)
	if bestLine > 0 {
		startLine = max(1, bestLine-4)
		endLine = min(len(fileLines), bestLine+6)
	} else if len(fileLines) > 30 {
		return ""
	}

	var b strings.Builder
	for i := startLine; i <= endLine; i++ {
		fmt.Fprintf(&b, "%4d | %s\n", i, fileLines[i-1])
	}
	return strings.TrimRight(b.String(), "\n")
}

// boundShellStream caps oversized command output using head+tail preservation so final tracebacks remain visible.
func boundShellStream(s string, maxBytes int) (string, bool) {
	if maxBytes <= 0 {
		maxBytes = defaultMaxShellOutputBytes
	}
	if len(s) <= maxBytes {
		return s, false
	}
	headLen := min(shellHeadKeepBytes, maxBytes/3)
	tailLen := maxBytes - headLen
	omittedBytes := len(s) - headLen - tailLen
	omittedLines := strings.Count(s[headLen:len(s)-tailLen], "\n")
	marker := fmt.Sprintf("\n... [aci truncated %d bytes / ~%d lines; showing head & tail] ...\n", omittedBytes, omittedLines)
	return s[:headLen] + marker + s[len(s)-tailLen:], true
}
