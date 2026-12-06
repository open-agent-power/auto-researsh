package evalpack

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

var ErrSourceVerification = errors.New("upstream source verification failed")

type treeEntry struct {
	mode    string
	objType string
	oid     string
	path    string
}

// ComputeSourceTreeSHA256 computes a deterministic SHA-256 digest over the tracked
// Git tree at baseCommit using `git ls-tree -r -z --full-tree` and `git cat-file --batch`.
// Each sorted entry is hashed in canonical format:
//   `<mode> <path>\x00<size>\x00<blob_bytes>\x00`
// making the digest invariant across OS, filesystem mtimes, tar versions, and re-clones.
func ComputeSourceTreeSHA256(repoDir, baseCommit string) (string, error) {
	absRepo, err := filepath.Abs(repoDir)
	if err != nil {
		return "", fmt.Errorf("%w: resolve repo dir %s: %v", ErrSourceVerification, repoDir, err)
	}
	st, err := os.Stat(absRepo)
	if err != nil || !st.IsDir() {
		return "", fmt.Errorf("%w: repo dir not found: %s", ErrSourceVerification, absRepo)
	}
	baseCommit = strings.TrimSpace(baseCommit)
	if !commitSHA40Re.MatchString(baseCommit) {
		return "", fmt.Errorf("%w: invalid 40-char base_commit %q", ErrSourceVerification, baseCommit)
	}

	if err := runGitSimple(absRepo, "cat-file", "-e", baseCommit+"^{commit}"); err != nil {
		return "", fmt.Errorf("%w: base_commit %s missing in %s: %v", ErrSourceVerification, baseCommit, absRepo, err)
	}

	lsOut, err := runGitOutput(absRepo, "ls-tree", "-r", "-z", "--full-tree", baseCommit)
	if err != nil {
		return "", fmt.Errorf("%w: git ls-tree %s: %v", ErrSourceVerification, baseCommit, err)
	}

	entries, err := parseLSTreeZ(lsOut)
	if err != nil {
		return "", fmt.Errorf("%w: parse ls-tree output: %v", ErrSourceVerification, err)
	}
	sort.Slice(entries, func(i, j int) bool {
		return entries[i].path < entries[j].path
	})

	var oidInput bytes.Buffer
	blobCount := 0
	for _, e := range entries {
		if e.objType == "blob" {
			oidInput.WriteString(e.oid)
			oidInput.WriteByte('\n')
			blobCount++
		}
	}

	h := sha256.New()
	if blobCount == 0 {
		for _, e := range entries {
			fmt.Fprintf(h, "%s %s\x00%s:%s\x00", e.mode, e.path, e.objType, e.oid)
		}
		return hex.EncodeToString(h.Sum(nil)), nil
	}

	cmd := exec.Command("git", "-C", absRepo, "cat-file", "--batch")
	cmd.Stdin = bytes.NewReader(oidInput.Bytes())
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return "", fmt.Errorf("%w: cat-file stdout pipe: %v", ErrSourceVerification, err)
	}
	var stderrBuf bytes.Buffer
	cmd.Stderr = &stderrBuf
	if err := cmd.Start(); err != nil {
		return "", fmt.Errorf("%w: start git cat-file --batch: %v", ErrSourceVerification, err)
	}

	br := bufio.NewReaderSize(stdout, 64*1024)
	for _, e := range entries {
		if e.objType != "blob" {
			fmt.Fprintf(h, "%s %s\x00%s:%s\x00", e.mode, e.path, e.objType, e.oid)
			continue
		}
		headerLine, readErr := br.ReadString('\n')
		if readErr != nil {
			_ = cmd.Wait()
			return "", fmt.Errorf("%w: read cat-file header for %s: %v", ErrSourceVerification, e.path, readErr)
		}
		headerLine = strings.TrimRight(headerLine, "\r\n")
		parts := strings.Split(headerLine, " ")
		if len(parts) == 2 && parts[1] == "missing" {
			_ = cmd.Wait()
			return "", fmt.Errorf("%w: missing git blob %s for %s", ErrSourceVerification, e.oid, e.path)
		}
		if len(parts) != 3 || parts[0] != e.oid {
			_ = cmd.Wait()
			return "", fmt.Errorf("%w: unexpected cat-file header %q for %s (%s)", ErrSourceVerification, headerLine, e.path, e.oid)
		}
		size, parseErr := strconv.ParseInt(parts[2], 10, 64)
		if parseErr != nil || size < 0 {
			_ = cmd.Wait()
			return "", fmt.Errorf("%w: invalid blob size in %q", ErrSourceVerification, headerLine)
		}

		fmt.Fprintf(h, "%s %s\x00%d\x00", e.mode, e.path, size)
		if size > 0 {
			if _, copyErr := io.CopyN(h, br, size); copyErr != nil {
				_ = cmd.Wait()
				return "", fmt.Errorf("%w: read blob %s (%s): %v", ErrSourceVerification, e.oid, e.path, copyErr)
			}
		}
		trail, trailErr := br.ReadByte()
		if trailErr != nil || trail != '\n' {
			_ = cmd.Wait()
			return "", fmt.Errorf("%w: expected trailing newline after blob %s (%v)", ErrSourceVerification, e.oid, trailErr)
		}
		h.Write([]byte{0})
	}

	if err := cmd.Wait(); err != nil {
		return "", fmt.Errorf("%w: git cat-file --batch failed: %v (%s)", ErrSourceVerification, err, strings.TrimSpace(stderrBuf.String()))
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// VerifyTaskSource verifies that repoDir contains spec.BaseCommit, matches
// spec.UpstreamSourceSHA256 deterministically, and (when remote.origin.url is
// configured) is compatible with spec.RepoURL.
func VerifyTaskSource(spec TaskSpec, repoDir string) error {
	if !commitSHA40Re.MatchString(strings.TrimSpace(spec.BaseCommit)) {
		return fmt.Errorf("%w: task %q invalid base_commit %q", ErrSourceVerification, spec.TaskID, spec.BaseCommit)
	}
	if !sha256Hex64Re.MatchString(strings.TrimSpace(spec.UpstreamSourceSHA256)) {
		return fmt.Errorf("%w: task %q missing or invalid 64-hex upstream_source_sha256", ErrSourceVerification, spec.TaskID)
	}

	gotSHA, err := ComputeSourceTreeSHA256(repoDir, spec.BaseCommit)
	if err != nil {
		return err
	}
	if gotSHA != spec.UpstreamSourceSHA256 {
		return fmt.Errorf("%w: task %q base_commit %s source sha256 mismatch: got %s, want %s",
			ErrSourceVerification, spec.TaskID, spec.BaseCommit, gotSHA, spec.UpstreamSourceSHA256)
	}

	if strings.TrimSpace(spec.RepoURL) != "" {
		originOut, err := runGitOutput(repoDir, "config", "--get", "remote.origin.url")
		if err == nil {
			originURL := strings.TrimSpace(string(originOut))
			if originURL != "" && !repoURLsCompatible(spec.RepoURL, originURL) {
				return fmt.Errorf("%w: task %q remote.origin.url %q incompatible with repo_url %q",
					ErrSourceVerification, spec.TaskID, originURL, spec.RepoURL)
			}
		}
	}
	return nil
}

func parseLSTreeZ(raw []byte) ([]treeEntry, error) {
	if len(raw) == 0 {
		return nil, nil
	}
	records := bytes.Split(raw, []byte{0})
	entries := make([]treeEntry, 0, len(records))
	for _, rec := range records {
		if len(rec) == 0 {
			continue
		}
		tabIdx := bytes.IndexByte(rec, '\t')
		if tabIdx < 0 {
			return nil, fmt.Errorf("malformed ls-tree record %q", string(rec))
		}
		meta := strings.Fields(string(rec[:tabIdx]))
		if len(meta) != 3 {
			return nil, fmt.Errorf("malformed ls-tree metadata %q", string(rec[:tabIdx]))
		}
		entries = append(entries, treeEntry{
			mode:    meta[0],
			objType: meta[1],
			oid:     meta[2],
			path:    string(rec[tabIdx+1:]),
		})
	}
	return entries, nil
}

func runGitSimple(repoDir string, args ...string) error {
	_, err := runGitOutput(repoDir, args...)
	return err
}

func runGitOutput(repoDir string, args ...string) ([]byte, error) {
	fullArgs := append([]string{"-C", repoDir}, args...)
	cmd := exec.Command("git", fullArgs...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(stderr.String())
		if msg == "" {
			msg = err.Error()
		}
		return nil, fmt.Errorf("%s", msg)
	}
	return stdout.Bytes(), nil
}

func repoURLsCompatible(specURL, originURL string) bool {
	specNorm, specLocal := normalizeRepoIdentity(specURL)
	origNorm, origLocal := normalizeRepoIdentity(originURL)
	// Allow local filesystem mirror clones when specURL is a remote URL.
	if origLocal && !specLocal {
		return true
	}
	return specNorm != "" && specNorm == origNorm
}

func normalizeRepoIdentity(raw string) (norm string, isLocal bool) {
	s := strings.TrimSpace(raw)
	s = strings.TrimRight(s, "/")
	if s == "" {
		return "", false
	}
	if strings.HasPrefix(s, "git@") {
		rest := strings.TrimPrefix(s, "git@")
		if colon := strings.IndexByte(rest, ':'); colon > 0 {
			host := strings.ToLower(rest[:colon])
			p := strings.TrimSuffix(strings.Trim(rest[colon+1:], "/"), ".git")
			return host + "/" + p, false
		}
	}
	u, err := url.Parse(s)
	if err != nil || u.Scheme == "" {
		p := strings.TrimSuffix(filepath.Clean(s), ".git")
		return p, true
	}
	if u.Scheme == "file" {
		p := strings.TrimSuffix(filepath.Clean(u.Path), ".git")
		return "file://" + p, true
	}
	host := strings.ToLower(u.Host)
	p := strings.TrimSuffix(strings.Trim(u.Path, "/"), ".git")
	return host + "/" + p, false
}
