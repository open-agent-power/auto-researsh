package iam

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"time"
)

var (
	ErrUnauthenticated = errors.New("iam: unauthenticated principal")
	ErrForbidden       = errors.New("iam: forbidden across tenant or role boundary")
)

type Principal struct {
	TenantID string
	Subject  string
	Role     string
	Scopes   []string
}

// Store wraps SQLite-backed workspace RBAC and hashed API key verification.
type Store struct {
	db *sql.DB
}

func NewStore(db *sql.DB) *Store {
	return &Store{db: db}
}

// IssueAPIKey generates a high-entropy key via crypto/rand and stores only prefix + SHA-256 hash.
func (s *Store) IssueAPIKey(ctx context.Context, tenantID, userID, scopesJSON string, now time.Time) (rawKey string, keyID string, err error) {
	if tenantID == "" || userID == "" {
		return "", "", ErrForbidden
	}
	rawBytes := make([]byte, 24)
	if _, err := rand.Read(rawBytes); err != nil {
		return "", "", fmt.Errorf("iam rand: %w", err)
	}
	rawKey = "ak_live_" + hex.EncodeToString(rawBytes)
	prefix := rawKey[:14]
	sum := sha256.Sum256([]byte(rawKey))
	keyHash := hex.EncodeToString(sum[:])

	idBytes := make([]byte, 8)
	if _, err := rand.Read(idBytes); err != nil {
		return "", "", fmt.Errorf("iam id rand: %w", err)
	}
	keyID = "key_" + hex.EncodeToString(idBytes)

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return "", "", err
	}
	defer func() { _ = tx.Rollback() }()

	_, err = tx.ExecContext(ctx,
		`INSERT INTO iam_api_keys (key_id, tenant_id, created_by_user_id, key_prefix, key_hash, scopes_json, created_at)
		 VALUES (?, ?, ?, ?, ?, ?, ?)`,
		keyID, tenantID, userID, prefix, keyHash, scopesJSON, now.UTC().Format(time.RFC3339),
	)
	if err != nil {
		return "", "", err
	}
	if err := tx.Commit(); err != nil {
		return "", "", err
	}
	return rawKey, keyID, nil
}

// VerifyAPIKey checks prefix/hash using constant-time comparison and enforces revocation/expiry.
func (s *Store) VerifyAPIKey(ctx context.Context, rawKey string, now time.Time) (Principal, error) {
	if !strings.HasPrefix(rawKey, "ak_live_") || len(rawKey) < 16 {
		return Principal{}, ErrUnauthenticated
	}
	prefix := rawKey[:14]
	sum := sha256.Sum256([]byte(rawKey))
	wantHash := hex.EncodeToString(sum[:])

	var tenantID, userID, storedHash string
	var revokedAt, expiresAt sql.NullString
	err := s.db.QueryRowContext(ctx,
		`SELECT tenant_id, created_by_user_id, key_hash, revoked_at, expires_at
		 FROM iam_api_keys WHERE key_prefix = ? LIMIT 1`,
		prefix,
	).Scan(&tenantID, &userID, &storedHash, &revokedAt, &expiresAt)
	if errors.Is(err, sql.ErrNoRows) {
		return Principal{}, ErrUnauthenticated
	}
	if err != nil {
		return Principal{}, err
	}
	if subtle.ConstantTimeCompare([]byte(wantHash), []byte(storedHash)) != 1 {
		return Principal{}, ErrUnauthenticated
	}
	if revokedAt.Valid && revokedAt.String != "" {
		return Principal{}, ErrUnauthenticated
	}
	if expiresAt.Valid && expiresAt.String != "" {
		exp, parseErr := time.Parse(time.RFC3339, expiresAt.String)
		if parseErr != nil || now.UTC().After(exp) {
			return Principal{}, ErrUnauthenticated
		}
	}
	return Principal{TenantID: tenantID, Subject: userID, Role: "member"}, nil
}

// AuthorizeTenantObject enforces tenant isolation and BOLA ownership before serving any resource.
func AuthorizeTenantObject(p Principal, objectTenantID string, allowedRoles ...string) error {
	if p.TenantID == "" || objectTenantID == "" || p.TenantID != objectTenantID {
		return ErrForbidden
	}
	if len(allowedRoles) == 0 {
		return nil
	}
	for _, role := range allowedRoles {
		if p.Role == role {
			return nil
		}
	}
	return ErrForbidden
}
