"""Opt-in regression test for isolated fixture rollback and forced modes."""
import os
import unittest
from uuid import uuid4
from unittest.mock import patch

if os.getenv("RUN_EVAL_DB_TEST") == "1":
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from models import Document, engine
    from evaluation.run import seed_fixture
    from retrieval_service import retrieve_sources


@unittest.skipUnless(os.getenv("RUN_EVAL_DB_TEST") == "1", "Opt-in PostgreSQL test")
class EvaluationDBTests(unittest.TestCase):
    def test_modes_and_no_persisted_fixtures(self):
        owner = "eval-test-" + uuid4().hex
        vector = [1.0] + [0.0] * 383

        class Vector:
            def tolist(self):
                return vector

        passages = [
            {"id": "target", "document": "synthetic.pdf", "page": 1, "text": "Foxtrot 778 code"},
            {"id": "other", "document": "synthetic.pdf", "page": 2, "text": "Banana storage"},
        ]
        with engine.connect() as connection:
            outer = connection.begin()
            try:
                docs, identities = seed_fixture(connection, passages, [Vector(), Vector()], owner)
                with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
                    with patch.dict(os.environ, {"RAG_RERANKER_ENABLED": "true"}):
                        calls = []
                        def fake_scores(query, excerpts, enabled=None):
                            calls.append(enabled)
                            return [0.1 for _ in excerpts] if enabled else None
                        with patch("retrieval_service._score_pairs", side_effect=fake_scores):
                            for requested, expected in [
                                ("semantic", "semantic"),
                                ("hybrid_rrf", "hybrid_rrf"),
                                ("hybrid_rrf_cross_encoder", "hybrid_rrf_cross_encoder"),
                            ]:
                                sources, actual = retrieve_sources(
                                    db, owner, docs, "Foxtrot 778", "Foxtrot 778", vector, 2, mode=requested
                                )
                                self.assertEqual(actual, expected)
                                self.assertTrue(sources)
                                self.assertTrue(all((s.document_id, s.chunk_index) in identities for s in sources))
                                self.assertTrue(outer.is_active)
                        self.assertEqual(calls, [False, False, True])
            finally:
                if outer.is_active:
                    outer.rollback()
            # Confirm the outer transaction actually cleaned the synthetic owner.
            self.assertIsNone(connection.execute(select(Document.id).where(Document.owner_sub == owner)).scalar_one_or_none())


if __name__ == "__main__":
    unittest.main()
