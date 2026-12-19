"""Scope schema regression tests (no database nor model downloads needed)."""
import unittest

from pydantic import ValidationError

from schemas import AskRequest, AskResponse, SourceOut


class DocumentScopeTests(unittest.TestCase):
    def test_omitted_scope_defaults_to_all(self):
        self.assertIsNone(AskRequest(question="Test").document_ids)

    def test_explicit_null_defaults_to_all(self):
        self.assertIsNone(AskRequest(question="Test", document_ids=None).document_ids)

    def test_valid_selected_scope(self):
        self.assertEqual(AskRequest(question="Test", document_ids=[1, 3]).document_ids, [1, 3])

    def test_invalid_scopes_are_rejected(self):
        for ids in ([], [0], [-1], [1, 1], ["1"], [True], list(range(1, 52))):
            with self.subTest(ids=ids):
                with self.assertRaises(ValidationError):
                    AskRequest(question="Test", document_ids=ids)

    def test_saved_scope_round_trip(self):
        result = AskResponse(answer="A", sources=[], used_llm=False, document_ids=[4, 9])
        loaded = AskResponse.model_validate(result.model_dump(mode="json"))
        self.assertEqual(loaded.document_ids, [4, 9])

    def test_legacy_history_without_scope_loads(self):
        result = AskResponse.model_validate({
            "answer": "A", "used_llm": True,
            "sources": [{"document": "file.txt", "chunk_index": 0, "excerpt": "A", "similarity": 0.5}],
        })
        self.assertIsNone(result.document_ids)
        self.assertIsNone(result.sources[0].document_id)


if __name__ == "__main__":
    unittest.main()
