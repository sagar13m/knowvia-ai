-- Applied after migration 004. Additive only: existing page provenance is unknown.
BEGIN;
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS page_count INTEGER,
    ADD COLUMN IF NOT EXISTS ocr_page_count INTEGER,
    ADD COLUMN IF NOT EXISTS unindexed_page_count INTEGER;
ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS page_number INTEGER,
    ADD COLUMN IF NOT EXISTS extraction_method VARCHAR(16);
COMMIT;
