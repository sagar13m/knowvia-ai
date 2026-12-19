"""Opt-in database test. Synthetic inserts roll back at test end."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

if os.getenv("RUN_PAGE_DB_TEST") == "1":
    from sqlalchemy import insert
    from sqlalchemy.orm import Session
    from models import Document, Chunk, engine
    from retrieval_service import retrieve_sources


@unittest.skipUnless(os.getenv("RUN_PAGE_DB_TEST") == "1", "Opt-in PostgreSQL test")
class PageRetrievalTests(unittest.TestCase):
    def test_page_provenance_and_owner_scope(self):
        owner = f"page-test-{uuid4()}"
        other = f"page-test-{uuid4()}"
        vector = [1.0] + [0.0] * 383
        with engine.connect() as connection:
            trans = connection.begin()
            try:
                def create_document(name, sub):
                    return connection.execute(insert(Document).values(
                        filename=name, owner_sub=sub, page_count=3,
                        ocr_page_count=1, unindexed_page_count=1,
                    ).returning(Document.id)).scalar_one()
                wanted = create_document("scanned.pdf", owner)
                foreign = create_document("foreign.pdf", other)
                connection.execute(insert(Chunk), [
                    {"document_id": wanted, "chunk_index": 0, "content": "ORANGE 928",
                     "embedding": vector, "page_number": 2, "extraction_method": "ocr"},
                    {"document_id": foreign, "chunk_index": 0, "content": "ORANGE 928 private",
                     "embedding": vector, "page_number": 3, "extraction_method": "pdf_text"},
                ])
                with patch.dict(os.environ, {"RAG_RERANKER_ENABLED": "false"}):
                    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
                        sources, _ = retrieve_sources(db, owner, [wanted], "ORANGE 928", "ORANGE 928", vector, 4)
                        self.assertEqual(len(sources), 1)
                        self.assertEqual(sources[0].document_id, wanted)
                        self.assertEqual(sources[0].page_number, 2)
                        self.assertEqual(sources[0].extraction_method, "ocr")
                        self.assertEqual(sources[0].model_dump()["page_number"], 2)
                        hidden, _ = retrieve_sources(db, owner, [foreign], "ORANGE 928", "ORANGE 928", vector, 4)
                        self.assertEqual(hidden, [])
            finally:
                trans.rollback()
