package kb

import (
	"context"
	"database/sql"
	"strings"
)

type ChunkHit struct {
	ChunkID         string
	DocID           string
	Title           string
	DisclosureLevel string
	Snippet         string
	Score           float64
}

type FTSRetriever struct {
	db *sql.DB
}

func NewFTSRetriever(db *sql.DB) *FTSRetriever {
	return &FTSRetriever{db: db}
}

// RecallScoped queries kb_chunks_fts with explicit vertical filter, suppression check, and hard LIMIT.
func (r *FTSRetriever) RecallScoped(
	ctx context.Context,
	query string,
	vertical string,
	limit int,
) ([]ChunkHit, error) {
	clean := strings.TrimSpace(query)
	if clean == "" {
		return nil, nil
	}
	if limit <= 0 || limit > 20 {
		limit = 5
	}

	rows, err := r.db.QueryContext(ctx,
		`SELECT f.chunk_id, f.doc_id, f.title, c.disclosure_level,
		        substr(c.chunk_text, 1, 320) AS snippet,
		        (-bm25(kb_chunks_fts) + COALESCE(w.weight_delta, 0.0)) AS adj_score
		 FROM kb_chunks_fts f
		 JOIN kb_chunks c ON c.chunk_id = f.chunk_id
		 JOIN kb_documents d ON d.doc_id = f.doc_id
		 LEFT JOIN kb_feedback_weights w ON w.doc_id = d.doc_id
		 WHERE kb_chunks_fts MATCH ?
		   AND d.status = 'verified'
		   AND (? = '' OR d.vertical = ?)
		   AND COALESCE(w.suppressed, 0) = 0
		 ORDER BY adj_score DESC
		 LIMIT ?`,
		clean, vertical, vertical, limit,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var hits []ChunkHit
	for rows.Next() {
		var h ChunkHit
		if err := rows.Scan(&h.ChunkID, &h.DocID, &h.Title, &h.DisclosureLevel, &h.Snippet, &h.Score); err != nil {
			return nil, err
		}
		hits = append(hits, h)
	}
	return hits, rows.Err()
}
