"""Tests for scope boundaries, history limits, query rewriting and saved metadata."""
import json
import unittest
from unittest.mock import Mock

from conversation_context import (
    HistoryTurn, MAX_HISTORY_TURNS, MAX_HISTORY_QUESTION_CHARS,
    MAX_HISTORY_ANSWER_CHARS, MAX_REWRITE_CHARS, RetrievalQuery,
    build_retrieval_query, grounded_answer_messages, select_recent_history,
)
from schemas import AskResponse


def response(scope, source_ids, answer="Past answer"):
    return {
        "document_ids": scope,
        "sources": [{"document_id": doc_id} for doc_id in source_ids],
        "answer": answer,
    }


class ConversationContextTests(unittest.TestCase):
    def test_new_conversation_does_not_call_rewriter(self):
        rewrite = Mock(side_effect=AssertionError("Unnecessary model call"))
        self.assertEqual(build_retrieval_query("Which city?", [], rewrite), RetrievalQuery("Which city?"))
        rewrite.assert_not_called()

    def test_same_scope_order_is_irrelevant(self):
        rows = [("Previous question", response([2, 1], [1]))]
        self.assertEqual(select_recent_history(rows, [1, 2], {1, 2}), [HistoryTurn("Previous question", "Past answer")])

    def test_scope_switch_resets_even_if_older_turns_match(self):
        rows = [("Newest", response([2], [2])), ("Earlier", response([1], [1]))]
        self.assertEqual(select_recent_history(rows, [1], {1}), [])

    def test_history_stops_at_scope_boundary(self):
        rows = [("Third", response([1], [1])), ("Second", response([2], [2])), ("First", response([1], [1]))]
        self.assertEqual(select_recent_history(rows, [1], {1}), [HistoryTurn("Third", "Past answer")])

    def test_all_and_explicit_scopes_are_distinct(self):
        self.assertEqual(select_recent_history([("Q", response(None, [1]))], [1], {1}), [])

    def test_deleted_or_out_of_scope_source_excludes_prior_answer(self):
        history = select_recent_history([("Q", response(None, [1, 2], "Do not reuse"))], None, {1})
        self.assertEqual(history, [HistoryTurn("Q", "")])
        history = select_recent_history([("Q", response([1], [2], "Outside scope"))], [1], {1, 2})
        self.assertEqual(history, [HistoryTurn("Q", "")])

    def test_legacy_answer_without_source_id_is_not_reused(self):
        history = select_recent_history([("Q", {"answer": "Old answer", "sources": [{"document": "old.txt"}]})], None, {1})
        self.assertEqual(history, [HistoryTurn("Q", "")])

    def test_history_limits_and_chronological_order(self):
        rows = [(str(i) + "x" * 1000, response(None, [1], "a" * 2000)) for i in range(8)]
        history = select_recent_history(rows, None, {1})
        self.assertEqual(len(history), MAX_HISTORY_TURNS)
        self.assertEqual([t.question[0] for t in history], ["3", "2", "1", "0"])
        self.assertTrue(all(len(t.question) <= MAX_HISTORY_QUESTION_CHARS for t in history))
        self.assertTrue(all(len(t.answer) <= MAX_HISTORY_ANSWER_CHARS for t in history))

    def test_llm_rewrite_receives_bounded_history_and_current_question(self):
        def mock_rewrite(messages):
            data = json.loads(messages[1]["content"])
            self.assertEqual(data["current_question"], "Where is it?")
            self.assertEqual(data["previous_turns"][0]["question"], "What is Alpha?")
            return "Where is Project Alpha located?"
        result = build_retrieval_query("Where is it?", [HistoryTurn("What is Alpha?", "Alpha is a project.")], mock_rewrite)
        self.assertEqual(result, RetrievalQuery("Where is Project Alpha located?", "llm"))

    def test_llm_keeps_independent_question_direct(self):
        result = build_retrieval_query("What is Beta?", [HistoryTurn("What is Alpha?")], lambda _: "What is Beta?")
        self.assertEqual(result, RetrievalQuery("What is Beta?"))

    def test_invalid_model_output_uses_heuristic_for_follow_up(self):
        for invalid in (None, "", "x" * (MAX_REWRITE_CHARS + 1)):
            with self.subTest(invalid_length=len(invalid) if invalid is not None else None):
                result = build_retrieval_query("Where is it?", [HistoryTurn("What is Alpha?")], lambda _: invalid)
                self.assertEqual(result.method, "heuristic")
                self.assertIn("What is Alpha?", result.text)

    def test_no_key_independent_question_remains_direct(self):
        result = build_retrieval_query("What is the capital of France?", [HistoryTurn("What is Alpha?")])
        self.assertEqual(result, RetrievalQuery("What is the capital of France?"))

    def test_answer_prompt_contains_only_current_query_and_new_sources(self):
        messages = grounded_answer_messages("Where is it?", RetrievalQuery("Where is Alpha?", "llm"), ["Alpha is located in Mumbai."])
        payload = json.loads(messages[1]["content"])
        self.assertEqual(set(payload), {"current_question", "search_query_for_disambiguation_only", "retrieved_sources"})
        self.assertEqual(payload["retrieved_sources"], [{"source_number": 1, "excerpt": "Alpha is located in Mumbai."}])
        self.assertIn("not factual evidence", messages[0]["content"])

    def test_saved_metadata_is_backward_compatible(self):
        old = AskResponse(answer="A", sources=[], used_llm=False)
        self.assertEqual(old.query_rewrite_method, "direct")
        self.assertIsNone(old.retrieval_query)
        new = AskResponse(answer="A", sources=[], used_llm=True, retrieval_query="Where is Alpha?", query_rewrite_method="llm")
        restored = AskResponse.model_validate(new.model_dump(mode="json"))
        self.assertEqual(restored.retrieval_query, "Where is Alpha?")
        self.assertEqual(restored.query_rewrite_method, "llm")


if __name__ == "__main__":
    unittest.main()
