BEGIN;

-- Files uploaded before this migration may have NULL fingerprints. Their
-- original file bytes were not retained, so do not fabricate a backfill.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_sha256 VARCHAR(64);

-- Uniqueness is per owner. Different accounts can upload the same file.
CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_owner_content_sha256
    ON documents (owner_sub, content_sha256);

COMMIT;
