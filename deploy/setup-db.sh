#!/usr/bin/env bash
# Fresh cloud DB (no local data migration). Never deletes any volume.
set -euo pipefail
cd "$(dirname "$0")/.."
stack=(bash deploy/stack.sh)
"${stack[@]}" up -d --wait --wait-timeout 150 db
"${stack[@]}" run --rm -T --no-deps backend python -c 'from models import init_db; init_db()'
for sql in \
  backend/migrations/002_create_conversations.sql \
  backend/migrations/003_add_document_fingerprint.sql \
  backend/migrations/004_add_chunk_fts_index.sql \
  backend/migrations/005_add_page_provenance.sql \
  backend/migrations/006_add_usage_counters.sql
do
  echo "Applying $sql"
  "${stack[@]}" exec -T db sh -ec 'export PGPASSWORD="$KNOWVIA_DB_PASSWORD"; exec psql -h 127.0.0.1 -U knowvia_app -d knowvia_aws -v ON_ERROR_STOP=1' < "$sql"
done
"${stack[@]}" run --rm -T --no-deps backend python -c 'from usage_service import validate_usage_schema; validate_usage_schema()'
echo "Cloud schema validation passed."
