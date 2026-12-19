BEGIN;

ALTER TABLE documents
ADD COLUMN IF NOT EXISTS owner_sub VARCHAR(255);

CREATE INDEX IF NOT EXISTS ix_documents_owner_sub
ON documents(owner_sub);

COMMIT;