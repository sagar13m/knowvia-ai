-- Additive, persistent fixed-window quota counters. No documents changed.
BEGIN;
CREATE TABLE IF NOT EXISTS knowvia_usage_counters (
    subject VARCHAR(80) NOT NULL,
    bucket VARCHAR(64) NOT NULL,
    window_start BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used INTEGER NOT NULL CHECK (used >= 0),
    PRIMARY KEY (subject, bucket, window_start),
    CHECK (expires_at > window_start)
);
CREATE INDEX IF NOT EXISTS ix_knowvia_usage_expires ON knowvia_usage_counters(expires_at);
CREATE INDEX IF NOT EXISTS ix_chunks_document_id ON chunks(document_id);
COMMIT;
