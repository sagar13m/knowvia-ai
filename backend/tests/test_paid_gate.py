"""Opt-in tests of paid-call admission using the actual app and mocked SDK.

No Cognito login, network request, database access or inference is performed.
Requires the original backend dependencies (inside the Docker container).
"""
import os
import unittest
from unittest.mock import patch

if os.getenv("RUN_PAID_GATE_TEST") == "1":
    from main import generate_answer, rewrite_with_openai, ask_question_stream
    from conversation_context import RetrievalQuery
    from schemas import AskRequest, SourceOut
    from usage_service import authorize_llm, QuotaExceeded, RULES
    from sqlalchemy.exc import SQLAlchemyError


@unittest.skipUnless(os.getenv("RUN_PAID_GATE_TEST") == "1", "Opt-in paid admission test")
class PaidGateTests(unittest.TestCase):
    def test_both_counters_reserved(self):
        with patch("usage_service.llm_configured", return_value=True), patch("usage_service.reserve") as reserve:
            self.assertTrue(authorize_llm("test-sub"))
            self.assertEqual({rule.bucket for rule in reserve.call_args.args[1]}, {"llm_day", "global_llm_day"})

    def test_disabled_does_not_reserve(self):
        with patch("usage_service.llm_configured", return_value=False), patch("usage_service.reserve") as reserve:
            self.assertFalse(authorize_llm("test-sub"))
            reserve.assert_not_called()

    def test_global_denial_and_database_failure(self):
        for error in (QuotaExceeded(RULES["global_llm_day"], 10), SQLAlchemyError("test")):
            with patch("usage_service.llm_configured", return_value=True), patch("usage_service.reserve", side_effect=error):
                self.assertFalse(authorize_llm("test-sub"))

    def test_rewrite_denial_never_constructs_provider(self):
        with patch("main.authorize_llm", return_value=False), patch("openai.OpenAI") as client:
            self.assertIsNone(rewrite_with_openai([], "test-sub"))
            client.assert_not_called()

    def test_nonstream_denial_returns_excerpt(self):
        with patch("main.authorize_llm", return_value=False), patch("openai.OpenAI") as client:
            result = generate_answer("Question", RetrievalQuery("Question"), ["First", "Second"], "test-sub")
            self.assertEqual(result, ("First\n\nSecond", False))
            client.assert_not_called()

    def test_stream_denial_passes_no_paid_generator(self):
        source = SourceOut(document="sample.txt", chunk_index=0, excerpt="test", similarity=.5)
        query = RetrievalQuery("Question")
        async def dummy():
            if False:
                yield b""
        with patch("main.prepare_question", return_value=(query, [source], "semantic")), \
             patch("main.authorize_llm", return_value=False), \
             patch("main.stream_answer_events", return_value=dummy()) as stream, \
             patch("openai.AsyncOpenAI") as client:
            response = ask_question_stream(AskRequest(question="Question"), db=None, user_sub="test-sub")
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(stream.call_args.args[1])
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
