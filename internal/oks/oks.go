// Package oks implements the lightweight local Observed Knowledge Store (OKS).
// It separates unvetted drafts (`drafts/`) from human-promoted anti-patterns (`wiki/`),
// enforces Mode-B overfit+signoff promotion, computes deterministic `dir_sha256:` snapshots,
// and performs token+bigram ranked recall with strict public/private isolation.
package oks

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"unicode"

	"github.com/open-agent-power/auto-research-agentarts/internal/contracts"
)

const (
	SchemaVersionCandidate = "auto-research.oks-candidate/v0.4"
	SchemaVersionRecall    = "auto-research.oks-recall/v0.4"
)

var (
	ErrInvalidCandidate   = errors.New("invalid OKS candidate")
	ErrOverfitCheckFailed = errors.New("cannot promote OKS draft: overfit_check_passed must be true")
	ErrSignoffRequired    = errors.New("cannot promote OKS draft: reviewer_signoff is required")
	ErrCandidateNotFound  = errors.New("OKS draft candidate not found")
)

// Candidate mirrors contracts/oks-candidate.schema.json.
type Candidate struct {
	SchemaVersion       string   `json:"schema_version"`
	CandidateID         string   `json:"candidate_id"`
	DraftPath           string   `json:"draft_path"`
	FailurePattern      string   `json:"failure_pattern"`
	EvidenceRunIDs      []string `json:"evidence_run_ids"`
	ProposedAntiPattern string   `json:"proposed_anti_pattern"`
	OverfitCheckPassed  bool     `json:"overfit_check_passed"`
	ApplicabilityScope  any      `json:"applicability_scope,omitempty"`
	ReviewerSignoff     any      `json:"reviewer_signoff"`
	Tags                []string `json:"tags,omitempty"`
}

// RecalledItem is one ranked knowledge card returned by Recall.
type RecalledItem struct {
	CandidateID         string   `json:"candidate_id"`
	Source              string   `json:"source"`
	FailurePattern      string   `json:"failure_pattern"`
	ProposedAntiPattern string   `json:"proposed_anti_pattern"`
	Score               float64  `json:"score"`
	MatchedTerms        []string `json:"matched_terms"`
}

// RecallResult mirrors contracts/oks-recall.schema.json.
type RecallResult struct {
	SchemaVersion         string         `json:"schema_version"`
	RunID                 string         `json:"run_id"`
	Stage                 string         `json:"stage"`
	OKSSnapshotRef        string         `json:"oks_snapshot_ref"`
	AllowPrivate          bool           `json:"allow_private"`
	RecalledItems         []RecalledItem `json:"recalled_items"`
	ExplainScoreBreakdown map[string]any `json:"explain_score_breakdown,omitempty"`
	KBPrivateSnapshotRef  *string        `json:"kb_private_snapshot_ref"`
}

func validateCandidateID(id string) error {
	if strings.TrimSpace(id) == "" || id == "." || id == ".." {
		return fmt.Errorf("%w: empty or invalid candidate_id", ErrInvalidCandidate)
	}
	if strings.ContainsAny(id, `/\`) || strings.Contains(id, "..") {
		return fmt.Errorf("%w: candidate_id %q must not contain path separators", ErrInvalidCandidate, id)
	}
	return nil
}

// SnapshotDir returns a deterministic `dir_sha256:<64-hex>` over regular `.json`/`.md` files under dir.
// If dir does not exist or has no files, it still returns a deterministic empty-dir digest.
func SnapshotDir(dir string) (string, error) {
	info, err := os.Stat(dir)
	if errors.Is(err, os.ErrNotExist) {
		sum := sha256.Sum256(nil)
		return "dir_sha256:" + hex.EncodeToString(sum[:]), nil
	}
	if err != nil {
		return "", err
	}
	if !info.IsDir() {
		return "", fmt.Errorf("%s is not a directory", dir)
	}

	var relFiles []string
	err = filepath.WalkDir(dir, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if d.IsDir() {
			return nil
		}
		ext := strings.ToLower(filepath.Ext(d.Name()))
		if ext != ".json" && ext != ".md" {
			return nil
		}
		rel, _ := filepath.Rel(dir, path)
		relFiles = append(relFiles, filepath.ToSlash(rel))
		return nil
	})
	if err != nil {
		return "", err
	}
	sort.Strings(relFiles)

	h := sha256.New()
	for _, rel := range relFiles {
		raw, err := os.ReadFile(filepath.Join(dir, filepath.FromSlash(rel)))
		if err != nil {
			return "", err
		}
		h.Write([]byte(rel))
		h.Write([]byte{0})
		h.Write(raw)
		h.Write([]byte{'\n'})
	}
	return "dir_sha256:" + hex.EncodeToString(h.Sum(nil)), nil
}

// SaveDraft validates a Candidate and stores it under `<kbRoot>/drafts/<candidate_id>.json`.
// Drafts remain invisible to Recall until promoted via PromoteDraft.
func SaveDraft(kbRoot string, cand Candidate) (string, error) {
	if err := validateCandidateID(cand.CandidateID); err != nil {
		return "", err
	}
	if cand.SchemaVersion == "" {
		cand.SchemaVersion = SchemaVersionCandidate
	}
	if cand.SchemaVersion != SchemaVersionCandidate {
		return "", fmt.Errorf("%w: unsupported schema_version %q", ErrInvalidCandidate, cand.SchemaVersion)
	}
	if strings.TrimSpace(cand.FailurePattern) == "" || strings.TrimSpace(cand.ProposedAntiPattern) == "" {
		return "", fmt.Errorf("%w: failure_pattern and proposed_anti_pattern are required", ErrInvalidCandidate)
	}
	if len(cand.EvidenceRunIDs) == 0 {
		return "", fmt.Errorf("%w: at least one evidence_run_id is required", ErrInvalidCandidate)
	}

	draftsDir := filepath.Join(kbRoot, "drafts")
	if err := os.MkdirAll(draftsDir, 0o755); err != nil {
		return "", err
	}
	if strings.TrimSpace(cand.DraftPath) == "" {
		cand.DraftPath = filepath.ToSlash(filepath.Join("drafts", cand.CandidateID+".json"))
	}

	target := filepath.Join(draftsDir, cand.CandidateID+".json")
	if err := writePrettyJSON(target, cand); err != nil {
		return "", err
	}
	return target, nil
}

// PromoteDraft enforces Mode-B gates (OverfitCheckPassed && non-empty reviewerSignoff),
// moves the card from `drafts/` to `wiki/`, and returns the promoted wiki file path.
func PromoteDraft(kbRoot, candidateID, reviewerSignoff string) (string, error) {
	if err := validateCandidateID(candidateID); err != nil {
		return "", err
	}
	draftPath := filepath.Join(kbRoot, "drafts", candidateID+".json")
	raw, err := os.ReadFile(draftPath)
	if errors.Is(err, os.ErrNotExist) {
		return "", fmt.Errorf("%w: %s", ErrCandidateNotFound, candidateID)
	}
	if err != nil {
		return "", err
	}

	var cand Candidate
	if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &cand); err != nil {
		return "", fmt.Errorf("%w: parse draft %s: %v", ErrInvalidCandidate, candidateID, err)
	}
	if !cand.OverfitCheckPassed {
		return "", ErrOverfitCheckFailed
	}
	if strings.TrimSpace(reviewerSignoff) == "" {
		return "", ErrSignoffRequired
	}
	cand.ReviewerSignoff = strings.TrimSpace(reviewerSignoff)
	if cand.SchemaVersion == "" {
		cand.SchemaVersion = SchemaVersionCandidate
	}

	wikiDir := filepath.Join(kbRoot, "wiki")
	if err := os.MkdirAll(wikiDir, 0o755); err != nil {
		return "", err
	}
	wikiPath := filepath.Join(wikiDir, candidateID+".json")
	if err := writePrettyJSON(wikiPath, cand); err != nil {
		return "", err
	}
	if err := os.Remove(draftPath); err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	return wikiPath, nil
}

// Recall searches ONLY promoted `wiki/` cards (never `drafts/`) and optionally `privateRoot/wiki/`.
func Recall(kbRoot, runID, stage, query string, topK int, allowPrivate bool, privateRoot string) (*RecallResult, error) {
	if topK <= 0 {
		topK = 3
	}
	if strings.TrimSpace(runID) == "" {
		runID = "adhoc-recall"
	}
	if strings.TrimSpace(stage) == "" {
		stage = "plan"
	}

	publicWiki := filepath.Join(kbRoot, "wiki")
	pubSnap, err := SnapshotDir(publicWiki)
	if err != nil {
		return nil, err
	}
	pubCards, err := loadWikiCards(publicWiki)
	if err != nil {
		return nil, err
	}

	type sourcedCard struct {
		source string
		card   Candidate
	}
	allCards := make([]sourcedCard, 0, len(pubCards))
	for _, c := range pubCards {
		allCards = append(allCards, sourcedCard{source: "public", card: c})
	}

	var privSnapPtr *string
	if allowPrivate && strings.TrimSpace(privateRoot) != "" {
		privWiki := filepath.Join(privateRoot, "wiki")
		privSnap, err := SnapshotDir(privWiki)
		if err != nil {
			return nil, err
		}
		privSnapPtr = &privSnap
		privCards, err := loadWikiCards(privWiki)
		if err != nil {
			return nil, err
		}
		for _, c := range privCards {
			allCards = append(allCards, sourcedCard{source: "private", card: c})
		}
	}

	qTokens := tokenize(query)
	var scored []RecalledItem
	for _, sc := range allCards {
		cardText := strings.Join([]string{
			sc.card.CandidateID,
			sc.card.FailurePattern,
			sc.card.ProposedAntiPattern,
			strings.Join(sc.card.Tags, " "),
		}, " ")
		cTokens := tokenize(cardText)
		var matched []string
		for qt := range qTokens {
			if cTokens[qt] {
				matched = append(matched, qt)
			}
		}
		if len(qTokens) > 0 && len(matched) == 0 {
			continue
		}
		sort.Strings(matched)
		score := 0.0
		if len(qTokens) > 0 {
			score = float64(len(matched)) / float64(len(qTokens))
		}
		scored = append(scored, RecalledItem{
			CandidateID:         sc.card.CandidateID,
			Source:              sc.source,
			FailurePattern:      sc.card.FailurePattern,
			ProposedAntiPattern: sc.card.ProposedAntiPattern,
			Score:               score,
			MatchedTerms:        matched,
		})
	}

	sort.Slice(scored, func(i, j int) bool {
		if scored[i].Score != scored[j].Score {
			return scored[i].Score > scored[j].Score
		}
		return scored[i].CandidateID < scored[j].CandidateID
	})
	if len(scored) > topK {
		scored = scored[:topK]
	}
	if scored == nil {
		scored = []RecalledItem{}
	}

	return &RecallResult{
		SchemaVersion:  SchemaVersionRecall,
		RunID:          runID,
		Stage:          stage,
		OKSSnapshotRef: pubSnap,
		AllowPrivate:   allowPrivate,
		RecalledItems:  scored,
		ExplainScoreBreakdown: map[string]any{
			"query":             query,
			"query_token_count": len(qTokens),
			"candidates_scanned": len(allCards),
			"top_k":             topK,
		},
		KBPrivateSnapshotRef: privSnapPtr,
	}, nil
}

func loadWikiCards(wikiDir string) ([]Candidate, error) {
	entries, err := os.ReadDir(wikiDir)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []Candidate
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(strings.ToLower(e.Name()), ".json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(wikiDir, e.Name()))
		if err != nil {
			return nil, err
		}
		var c Candidate
		if err := json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &c); err != nil {
			return nil, fmt.Errorf("parse wiki card %s: %w", e.Name(), err)
		}
		out = append(out, c)
	}
	return out, nil
}

// tokenize splits Latin/ASCII words and emits both CJK characters and 2-char CJK bigrams
// so both English and Chinese queries match accurately with zero external dependencies.
func tokenize(text string) map[string]bool {
	tokens := make(map[string]bool)
	var asciiBuf strings.Builder
	var cjkRun []rune

	flushASCII := func() {
		if asciiBuf.Len() > 0 {
			tokens[asciiBuf.String()] = true
			asciiBuf.Reset()
		}
	}
	flushCJK := func() {
		if len(cjkRun) == 0 {
			return
		}
		for _, r := range cjkRun {
			tokens[string(r)] = true
		}
		for i := 0; i+1 < len(cjkRun); i++ {
			tokens[string(cjkRun[i:i+2])] = true
		}
		cjkRun = cjkRun[:0]
	}

	for _, r := range strings.ToLower(text) {
		switch {
		case unicode.In(r, unicode.Han):
			flushASCII()
			cjkRun = append(cjkRun, r)
		case unicode.IsLetter(r) || unicode.IsDigit(r) || r == '_' || r == '-':
			flushCJK()
			asciiBuf.WriteRune(r)
		default:
			flushASCII()
			flushCJK()
		}
	}
	flushASCII()
	flushCJK()
	return tokens
}

func writePrettyJSON(path string, v any) error {
	canon, err := contracts.CanonicalJSON(v)
	if err != nil {
		return err
	}
	var pretty bytes.Buffer
	if err := json.Indent(&pretty, canon, "", "  "); err != nil {
		return err
	}
	pretty.WriteByte('\n')
	return os.WriteFile(path, pretty.Bytes(), 0o644)
}
