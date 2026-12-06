package aci

import (
	"fmt"
	"regexp"
	"strings"
	"unicode"
)

const (
	defaultMaxShellOutputBytes = 12 * 1024
	shellHeadKeepBytes         = 4 * 1024
	shellTailKeepBytes         = 8 * 1024
	postEditSnippetContext     = 4
)

var (
	ErrNoOpEdit      = fmt.Errorf("no changes to apply: target and replacement are identical")
	readGutterLineRe = regexp.MustCompile(`^\s*\d+\s*\|\s?(.*)$`)
)

type lineSpanMatch struct {
	startLine   int // 0-indexed inclusive
	endLine     int // 0-indexed exclusive
	indentDelta string
	stripIndent string
}

// matchAndReplaceEdit implements a multi-tier unique replacement cascade inspired by MIT-licensed
// `anomalyco/opencode` (`packages/core/src/tool/plugin/edit.ts`) and `OpenHands/software-agent-sdk`
// (`openhands/tools/file_editor/editor.py`):
//  1. Exact byte / CRLF-LF match;
//  2. Trailing-whitespace + typographic quote/dash normalized line match;
//  3. Auto-stripped `ReadFile` line-number gutter (`  12 | ...`) match;
//  4. Constant relative-indentation shift match (auto-reindenting replacement);
//  5. Offset-vote near-miss window + "already applied" detection on failure.
func matchAndReplaceEdit(slashRel, content, target, replacement string) (updated string, editStartLine int, editEndLine int, matchTier string, err error) {
	if target == "" {
		return "", 0, 0, "", fmt.Errorf("%w: empty target in %s", ErrTargetNotFound, slashRel)
	}

	// Automatically strip ReadFile gutter prefixes (`   4 | `) if the model copied numbered lines verbatim.
	cleanTarget, strippedTarget := stripReadLinePrefixes(target)
	cleanReplacement := replacement
	if strippedTarget {
		if repStripped, ok := stripReadLinePrefixes(replacement); ok {
			cleanReplacement = repStripped
		}
	}

	if normalizeLF(target) == normalizeLF(replacement) || (strippedTarget && normalizeLF(cleanTarget) == normalizeLF(cleanReplacement)) {
		return "", 0, 0, "", fmt.Errorf("%w in %s", ErrNoOpEdit, slashRel)
	}

	// Tier 1: Exact byte match.
	if exactCount := strings.Count(content, target); exactCount == 1 {
		idx := strings.Index(content, target)
		startLn := strings.Count(content[:idx], "\n") + 1
		updated = strings.Replace(content, target, replacement, 1)
		endLn := startLn + max(0, countLines(replacement)-1)
		return updated, startLn, endLn, "exact", nil
	} else if exactCount > 1 {
		lines := findOccurrenceLines(normalizeLF(content), normalizeLF(target))
		return "", 0, 0, "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
			ErrTargetAmbiguous, exactCount, lines, slashRel)
	}

	useCRLF := dominantCRLF(content)
	normContent := normalizeLF(content)
	normTarget := normalizeLF(target)
	normReplacement := normalizeLF(replacement)

	// Tier 1b: CRLF <-> LF normalized exact match.
	if normCount := strings.Count(normContent, normTarget); normCount == 1 {
		idx := strings.Index(normContent, normTarget)
		startLn := strings.Count(normContent[:idx], "\n") + 1
		outLF := strings.Replace(normContent, normTarget, normReplacement, 1)
		endLn := startLn + max(0, countLines(normReplacement)-1)
		return restoreLineEndings(outLF, useCRLF), startLn, endLn, "exact_eol", nil
	} else if normCount > 1 {
		lines := findOccurrenceLines(normContent, normTarget)
		return "", 0, 0, "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
			ErrTargetAmbiguous, normCount, lines, slashRel)
	}

	// Tier 2: stripped ReadFile gutter prefix (`  12 | code`) exact/line match.
	if strippedTarget {
		normCleanTarget := normalizeLF(cleanTarget)
		normCleanRep := normalizeLF(cleanReplacement)
		if c := strings.Count(normContent, normCleanTarget); c == 1 {
			idx := strings.Index(normContent, normCleanTarget)
			startLn := strings.Count(normContent[:idx], "\n") + 1
			outLF := strings.Replace(normContent, normCleanTarget, normCleanRep, 1)
			endLn := startLn + max(0, countLines(normCleanRep)-1)
			return restoreLineEndings(outLF, useCRLF), startLn, endLn, "stripped_gutter", nil
		} else if c > 1 {
			lines := findOccurrenceLines(normContent, normCleanTarget)
			return "", 0, 0, "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
				ErrTargetAmbiguous, c, lines, slashRel)
		}
		normTarget = normCleanTarget
		normReplacement = normCleanRep
	}

	contentLines := strings.Split(normContent, "\n")
	targetLines := trimTrailingEmptyMarker(strings.Split(normTarget, "\n"), strings.HasSuffix(normTarget, "\n"))
	repLines := trimTrailingEmptyMarker(strings.Split(normReplacement, "\n"), strings.HasSuffix(normReplacement, "\n"))

	// Tier 3: Line-by-line trailing whitespace & typographic punctuation tolerant match (`opencode` findLineOccurrences).
	if len(targetLines) > 0 {
		lineMatches := findTrimmedLineMatches(contentLines, targetLines)
		if len(lineMatches) == 1 {
			m := lineMatches[0]
			outLF, endLn := replaceLineSpan(contentLines, m.startLine, m.endLine, repLines)
			return restoreLineEndings(outLF, useCRLF), m.startLine + 1, endLn, "trimmed_whitespace", nil
		} else if len(lineMatches) > 1 {
			var lnNums []int
			for _, m := range lineMatches {
				lnNums = append(lnNums, m.startLine+1)
			}
			return "", 0, 0, "", fmt.Errorf("%w (%d occurrences at lines %v) in %s; include more surrounding lines in target",
				ErrTargetAmbiguous, len(lineMatches), lnNums, slashRel)
		}
	}

	// Tier 4: Constant relative-indentation shift match for multi-line blocks (32B 2-space vs 4-space drift).
	if len(targetLines) >= 2 {
		indentMatches := findRelativeIndentMatches(contentLines, targetLines)
		if len(indentMatches) == 1 {
			m := indentMatches[0]
			reindented := reindentReplacementLines(repLines, m.stripIndent, m.indentDelta)
			outLF, endLn := replaceLineSpan(contentLines, m.startLine, m.endLine, reindented)
			return restoreLineEndings(outLF, useCRLF), m.startLine + 1, endLn, "relative_indent", nil
		} else if len(indentMatches) > 1 {
			var lnNums []int
			for _, m := range indentMatches {
				lnNums = append(lnNums, m.startLine+1)
			}
			return "", 0, 0, "", fmt.Errorf("%w (%d indentation-shifted occurrences at lines %v) in %s; include more surrounding lines in target",
				ErrTargetAmbiguous, len(indentMatches), lnNums, slashRel)
		}
	}

	// Failure diagnostics: check whether replacement is already present (`opencode` missHint), then offset-vote near-miss window.
	alreadyNote := ""
	if trimmedRep := strings.TrimSpace(normReplacement); len(trimmedRep) >= 16 &&
		strings.Contains(normalizeTypographic(normContent), normalizeTypographic(trimmedRep)) {
		alreadyNote = " (Note: replacement text is already present in file; this edit may already have been applied.)"
	}

	hint := buildNearMissSnippet(normContent, normTarget)
	if hint != "" {
		return "", 0, 0, "", fmt.Errorf("%w in %s%s. Nearest lines in file (copy exact indentation without `<line> | ` prefix):\n%s",
			ErrTargetNotFound, slashRel, alreadyNote, hint)
	}
	return "", 0, 0, "", fmt.Errorf("%w in %s%s", ErrTargetNotFound, slashRel, alreadyNote)
}

func dominantCRLF(s string) bool {
	crlfCount := strings.Count(s, "\r\n")
	lfCount := strings.Count(s, "\n") - crlfCount
	return crlfCount > lfCount
}

func restoreLineEndings(lfText string, useCRLF bool) string {
	if !useCRLF {
		return lfText
	}
	return strings.ReplaceAll(lfText, "\n", "\r\n")
}

func normalizeLF(s string) string {
	return strings.ReplaceAll(s, "\r\n", "\n")
}

func normalizeTypographic(s string) string {
	r := strings.NewReplacer(
		"‘", "'", "’", "'", "‚", "'", "‛", "'",
		"“", `"`, "”", `"`, "„", `"`, "‟", `"`,
		"‐", "-", "‑", "-", "‒", "-", "–", "-", "—", "-", "−", "-",
		"\u00A0", " ", "\u3000", " ",
	)
	return r.Replace(s)
}

func stripReadLinePrefixes(block string) (string, bool) {
	lines := strings.Split(normalizeLF(block), "\n")
	nonEmpty := 0
	out := make([]string, len(lines))
	for i, l := range lines {
		if strings.TrimSpace(l) == "" {
			out[i] = l
			continue
		}
		m := readGutterLineRe.FindStringSubmatch(l)
		if m == nil {
			return block, false
		}
		nonEmpty++
		out[i] = m[1]
	}
	if nonEmpty == 0 {
		return block, false
	}
	return strings.Join(out, "\n"), true
}

func trimTrailingEmptyMarker(lines []string, hadTrailingNL bool) []string {
	if hadTrailingNL && len(lines) > 1 && lines[len(lines)-1] == "" {
		return lines[:len(lines)-1]
	}
	return lines
}

func findTrimmedLineMatches(contentLines, targetLines []string) []lineSpanMatch {
	if len(targetLines) == 0 || len(contentLines) < len(targetLines) {
		return nil
	}
	normLine := func(s string) string {
		return normalizeTypographic(strings.TrimRight(s, " \t"))
	}
	var matches []lineSpanMatch
	for i := 0; i <= len(contentLines)-len(targetLines); i++ {
		ok := true
		for j := 0; j < len(targetLines); j++ {
			if normLine(contentLines[i+j]) != normLine(targetLines[j]) {
				ok = false
				break
			}
		}
		if ok {
			matches = append(matches, lineSpanMatch{startLine: i, endLine: i + len(targetLines)})
			i += len(targetLines) - 1
		}
	}
	return matches
}

func leadingIndent(s string) string {
	idx := 0
	for idx < len(s) && (s[idx] == ' ' || s[idx] == '\t') {
		idx++
	}
	return s[:idx]
}

func commonNonEmptyIndent(lines []string) string {
	first := true
	prefix := ""
	for _, l := range lines {
		if strings.TrimSpace(l) == "" {
			continue
		}
		ind := leadingIndent(l)
		if first {
			prefix = ind
			first = false
			continue
		}
		n := min(len(prefix), len(ind))
		k := 0
		for k < n && prefix[k] == ind[k] {
			k++
		}
		prefix = prefix[:k]
	}
	return prefix
}

func findRelativeIndentMatches(contentLines, targetLines []string) []lineSpanMatch {
	targetBase := commonNonEmptyIndent(targetLines)
	hasNonEmpty := false
	dedentedTarget := make([]string, len(targetLines))
	for i, l := range targetLines {
		if strings.TrimSpace(l) == "" {
			dedentedTarget[i] = ""
			continue
		}
		hasNonEmpty = true
		dedentedTarget[i] = normalizeTypographic(strings.TrimRight(strings.TrimPrefix(l, targetBase), " \t"))
	}
	if !hasNonEmpty {
		return nil
	}

	var matches []lineSpanMatch
	for i := 0; i <= len(contentLines)-len(targetLines); i++ {
		window := contentLines[i : i+len(targetLines)]
		winBase := commonNonEmptyIndent(window)
		ok := true
		for j := 0; j < len(targetLines); j++ {
			if strings.TrimSpace(targetLines[j]) == "" {
				if strings.TrimSpace(window[j]) != "" {
					ok = false
					break
				}
				continue
			}
			got := normalizeTypographic(strings.TrimRight(strings.TrimPrefix(window[j], winBase), " \t"))
			if got != dedentedTarget[j] {
				ok = false
				break
			}
		}
		if ok {
			matches = append(matches, lineSpanMatch{
				startLine:   i,
				endLine:     i + len(targetLines),
				indentDelta: winBase,
				stripIndent: targetBase,
			})
			i += len(targetLines) - 1
		}
	}
	return matches
}

func reindentReplacementLines(repLines []string, stripIndent, addIndent string) []string {
	out := make([]string, len(repLines))
	for i, l := range repLines {
		if strings.TrimSpace(l) == "" {
			out[i] = ""
			continue
		}
		trimmed := l
		if stripIndent != "" && strings.HasPrefix(l, stripIndent) {
			trimmed = strings.TrimPrefix(l, stripIndent)
		}
		out[i] = addIndent + trimmed
	}
	return out
}

func replaceLineSpan(contentLines []string, startIdx, endIdx int, replacementLines []string) (string, int) {
	out := make([]string, 0, len(contentLines)-(endIdx-startIdx)+len(replacementLines))
	out = append(out, contentLines[:startIdx]...)
	out = append(out, replacementLines...)
	out = append(out, contentLines[endIdx:]...)
	endLine := startIdx + max(1, len(replacementLines))
	return strings.Join(out, "\n"), endLine
}

// buildPostEditSnippet renders a numbered context window around the modified span (`OpenHands` editor.py pattern)
// so 32B models inspect their edit immediately without spending an extra ReadFile turn.
func buildPostEditSnippet(content string, startLine, endLine int) string {
	lines := strings.Split(normalizeLF(content), "\n")
	if len(lines) == 0 {
		return ""
	}
	from := max(1, startLine-postEditSnippetContext)
	to := min(len(lines), max(startLine, endLine)+postEditSnippetContext)
	var b strings.Builder
	for i := from; i <= to; i++ {
		fmt.Fprintf(&b, "%4d | %s\n", i, lines[i-1])
	}
	return strings.TrimRight(b.String(), "\n")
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

// buildNearMissSnippet combines `opencode`'s multi-line offset-vote matching with token-overlap fallback
// to surface the closest 1-indexed window in the file when `target` misses.
func buildNearMissSnippet(normContent, normTarget string) string {
	fileLines := strings.Split(normContent, "\n")
	if len(fileLines) == 0 {
		return ""
	}
	targetLines := strings.Split(normTarget, "\n")

	wsKey := func(s string) string {
		return strings.Join(strings.Fields(normalizeTypographic(s)), " ")
	}
	isDistinct := func(s string) bool {
		for _, r := range s {
			if unicode.IsLetter(r) || unicode.IsDigit(r) {
				return true
			}
		}
		return false
	}

	// 1. Offset-vote consensus (`opencode` missHint): each distinct target line votes for candidate start = fileIdx - targetOffset.
	positions := make(map[string][]int)
	for idx, fl := range fileLines {
		k := wsKey(fl)
		if isDistinct(k) {
			positions[k] = append(positions[k], idx)
		}
	}
	votes := make(map[int]int)
	wanted := 0
	for offset, tl := range targetLines {
		k := wsKey(tl)
		if !isDistinct(k) {
			continue
		}
		wanted++
		for _, fileIdx := range positions[k] {
			votes[fileIdx-offset]++
		}
	}
	bestVoteStart, bestVotes := -1, 0
	for candStart, cnt := range votes {
		if cnt > bestVotes || (cnt == bestVotes && (bestVoteStart < 0 || candStart < bestVoteStart)) {
			bestVoteStart = candStart
			bestVotes = cnt
		}
	}
	if wanted > 0 && bestVotes > 0 && bestVotes*2 >= wanted {
		startLine := max(1, bestVoteStart+1-2)
		endLine := min(len(fileLines), bestVoteStart+len(targetLines)+3)
		return formatLineWindow(fileLines, startLine, endLine)
	}

	// 2. Fallback: anchor token overlap scoring for single-line / heavily mutated targets.
	var anchor string
	for _, tl := range targetLines {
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

	startLine, endLine := 1, min(len(fileLines), 25)
	if bestLine > 0 {
		startLine = max(1, bestLine-4)
		endLine = min(len(fileLines), bestLine+6)
	} else if len(fileLines) > 30 {
		return ""
	}
	return formatLineWindow(fileLines, startLine, endLine)
}

func formatLineWindow(fileLines []string, startLine, endLine int) string {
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
