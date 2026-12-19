"""Opt-in integration tests for the actual DB atomic reservation path."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

if os.getenv("RUN_QUOTA_DB_TEST") == "1":
    from sqlalchemy import text, insert
    from sqlalchemy.orm import Session
    from unittest.mock import patch
    from fastapi import HTTPException
    from models import engine, Document
    from quota_policy import DAY, Rule, subject_for
    from usage_service import QuotaExceeded, reserve, ensure_storage_capacity


@unittest.skipUnless(os.getenv("RUN_QUOTA_DB_TEST") == "1", "Opt-in PostgreSQL test")
class QuotaDBTests(unittest.TestCase):
    def setUp(self):
        self.subject = subject_for("quota-test-" + uuid4().hex)

    def tearDown(self):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM knowvia_usage_counters WHERE subject=:subject"), {"subject": self.subject})

    def counts(self):
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT bucket, used FROM knowvia_usage_counters WHERE subject=:subject"), {"subject": self.subject}).all()
            return {row.bucket: row.used for row in rows}

    def test_concurrent_never_exceeds_limit(self):
        rule = Rule("concurrent_test", 4, DAY, "Test")
        def attempt(_):
            try:
                reserve(self.subject, [rule])
                return True
            except QuotaExceeded:
                return False
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(attempt, range(16)))
        self.assertEqual(sum(results), 4)
        self.assertEqual(self.counts()["concurrent_test"], 4)

    def test_compound_denial_rolls_back_other_counter(self):
        a = Rule("a_test", 4, DAY, "A")
        b = Rule("b_test", 1, DAY, "B")
        reserve(self.subject, [b])
        with self.assertRaises(QuotaExceeded):
            reserve(self.subject, [a, b])
        self.assertEqual(self.counts(), {"b_test": 1})

    def test_zero_limit_never_inserts(self):
        with self.assertRaises(QuotaExceeded):
            reserve(self.subject, [Rule("zero_test", 0, DAY, "Zero")])
        self.assertEqual(self.counts(), {})

    def test_storage_limit_owner_scoped(self):
        owner = "quota-storage-" + uuid4().hex
        other = "quota-storage-" + uuid4().hex
        with engine.connect() as conn:
            trx = conn.begin()
            try:
                conn.execute(insert(Document).values(filename="synthetic.txt", owner_sub=other))
                with patch("usage_service.MAX_DOCUMENTS", 1):
                    with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
                        ensure_storage_capacity(db, owner, 1, lock=True)
                        db.execute(insert(Document).values(filename="synthetic.txt", owner_sub=owner))
                        with self.assertRaises(HTTPException) as error:
                            ensure_storage_capacity(db, owner, 1, lock=True)
                        self.assertEqual(error.exception.status_code, 409)
            finally:
                trx.rollback()


if __name__ == "__main__":
    unittest.main()
