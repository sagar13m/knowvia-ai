-- Additive migration: existing chunks and vectors are not modified.
-- Run before deploying the updated API (transactional, safe to rerun).
BEGIN;
CREATE INDEX IF NOT EXISTS ix_chunks_content_fts
    ON chunks USING GIN (to_tsvector('english'::regconfig, content));
COMMIT;
