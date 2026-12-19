#!/usr/bin/env bash
set -euo pipefail

# Fail loudly if parts of earlier feature phases were never committed.
required=(
  backend/Dockerfile
  backend/requirements.txt
  backend/auth.py
  backend/main.py
  backend/observability.py
  backend/tests/test_observability.py
  backend/models.py
  backend/document_service.py
  backend/migrations/002_create_conversations.sql
  backend/migrations/003_add_document_fingerprint.sql
  backend/migrations/004_add_chunk_fts_index.sql
  backend/migrations/005_add_page_provenance.sql
  backend/migrations/006_add_usage_counters.sql
  backend/tests/test_rag_core.py
  backend/tests/test_document_scope.py
  backend/tests/test_conversation_context.py
  backend/tests/test_streaming.py
  backend/tests/test_hybrid_rank.py
  backend/tests/test_hybrid_retrieval_db.py
  backend/tests/test_document_processing.py
  backend/tests/fixtures/knowvia_page_demo.pdf
  backend/tests/test_page_retrieval_db.py
  backend/tests/test_evaluation_metrics.py
  backend/tests/test_evaluation_db.py
  backend/tests/test_quota_policy.py
  backend/tests/test_request_safety.py
  backend/tests/test_quota_db.py
  backend/tests/test_paid_gate.py
)
for file in "${required[@]}"; do
  if [[ ! -f "$file" ]]; then
    echo "::error file=$file::Required project file is missing. Commit it from your working local project."
    exit 1
  fi
done
echo "All required backend files found."
