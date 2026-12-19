"""Opt-in PostgreSQL integration test: all inserted rows are rolled back.

Run explicitly inside the backend container after applying migration 004.
No embedding downloads, OpenAI calls, or real user data are needed.
"""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

# Ordinary unittest discovery should not require a running database.
if os.getenv("RUN_HYBRID_DB_TEST") == "1":
    from sqlalchemy import insert, text
    from sqlalchemy.orm import Session
    from models import Document, Chunk, engine
    from retrieval_service import retrieve_sources


@unittest.skipUnless(os.getenv("RUN_HYBRID_DB_TEST") == "1", "Opt-in PostgreSQL integration test")
class HybridRetrievalDatabaseTests(unittest.TestCase):
    def test_keyword_only_recall_and_owner_scope(self):
        owner = f"hybrid-test-{uuid4()}"
        other = f"hybrid-test-{uuid4()}"
        e1, e2 = [1.0] + [0.0] * 383, [0.0, 1.0] + [0.0] * 382
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                exists = connection.execute(text("SELECT to_regclass('ix_chunks_content_fts')")).scalar()
                self.assertIsNotNone(exists, "Apply migration 004 before this test")

                def doc(filename, sub):
                    return connection.execute(insert(Document).values(
                        filename=filename, owner_sub=sub
                    ).returning(Document.id)).scalar_one()

                decoy = doc("semantic-decoys.txt", owner)
                exact = doc("keyword-match.txt", owner)
                foreign = doc("other-user.txt", other)
                connection.execute(insert(Chunk), [
                    {"document_id": decoy, "chunk_index": i, "content": f"Garden pond vegetation {i}", "embedding": e1}
                    for i in range(25)
                ] + [
                    {"document_id": exact, "chunk_index": 0, "content": "The identifier ZXQ914 is approved.", "embedding": e2},
                    {"document_id": foreign, "chunk_index": 0, "content": "ZXQ914 confidential", "embedding": e1},
                ])

                with patch.dict(os.environ, {"RAG_RERANKER_ENABLED": "false"}):
                    # Session rollback only rolls back its savepoint, not the
                    # outer transaction containing the test fixtures.
                    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
                        sources, method = retrieve_sources(db, owner, None, "ZXQ914", "ZXQ914", e1, 2)
                        self.assertEqual(method, "hybrid_rrf")
                        self.assertIn(exact, [s.document_id for s in sources])
                        self.assertNotIn(foreign, [s.document_id for s in sources])
                        keyword = next(s for s in sources if s.document_id == exact)
                        self.assertEqual(keyword.match_type, "keyword")
                        self.assertIsNone(keyword.semantic_rank)
                        scoped, method = retrieve_sources(db, owner, [decoy], "ZXQ914", "ZXQ914", e1, 2)
                        self.assertEqual(method, "semantic")
                        self.assertTrue(scoped)
                        self.assertTrue(all(s.document_id == decoy for s in scoped))
                        inaccessible, _ = retrieve_sources(db, owner, [foreign], "ZXQ914", "ZXQ914", e1, 2)
                        self.assertEqual(inaccessible, [])
            finally:
                transaction.rollback()
