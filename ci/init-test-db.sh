#!/usr/bin/env bash
set -euo pipefail

# Safety: this script is for GitHub-hosted CI only, not a developer database.
[[ "${GITHUB_ACTIONS:-}" == "true" && "${COMPOSE_PROJECT_NAME:-}" == knowvia-ci-* ]] || {
  echo "Refusing to initialize outside the isolated GitHub Actions project."
  exit 1
}
compose=(docker compose --env-file ci/test.env -f docker-compose.ci.yml)
"${compose[@]}" up -d --wait --wait-timeout 150 db

# Current ORM creates documents/chunks/conversations and the vector extension
# in the empty test DB. Apply the delivered additive migrations on top,
# including the indexes and usage counter table not created by the ORM.
"${compose[@]}" run --rm -T --no-deps backend python -c 'from models import init_db; init_db()'
for sql in \
  backend/migrations/002_create_conversations.sql \
  backend/migrations/003_add_document_fingerprint.sql \
  backend/migrations/004_add_chunk_fts_index.sql \
  backend/migrations/005_add_page_provenance.sql \
  backend/migrations/006_add_usage_counters.sql
do
  echo "Applying $sql"
  "${compose[@]}" exec -T db psql -U knowvia_ci -d knowvia_ci -v ON_ERROR_STOP=1 < "$sql"
done
"${compose[@]}" run --rm -T --no-deps backend python -c 'from usage_service import validate_usage_schema; validate_usage_schema()'
