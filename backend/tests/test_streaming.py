"""Mocked provider and persistence tests; no paid calls or DB required."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from schemas import AskResponse, SourceOut
from streaming_service import event_line, stream_answer_events


def base_response():
    return AskResponse(
        answer="", used_llm=False, document_ids=[1], retrieval_query="Where is Alpha?",
        query_rewrite_method="llm",
        sources=[SourceOut(document="alpha.txt", document_id=1, chunk_index=0, excerpt="Alpha is in Mumbai.", similarity=0.8)],
    )


async def persist_ok(answer):
    return answer.model_copy(update={"conversation_id": 5, "turn_id": 17})


async def normal_tokens():
    for text in ("Alpha ", "is in ", "Mumbai."):
        yield text


async def fails_before_text():
    raise RuntimeError("private provider error")
    yield "unreachable"


async def fails_after_text():
    yield "Partial"
    raise RuntimeError("private provider error")


async def events(base, tokens, persist):
    return [json.loads(line) async for line in stream_answer_events(base, tokens, persist)]


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    def test_ndjson_preserves_unicode_and_newlines(self):
        line = event_line("delta", text="₹450\nMumbai 🌊")
        self.assertEqual(len(line.splitlines()), 1)
        self.assertEqual(json.loads(line)["text"], "₹450\nMumbai 🌊")

    async def test_meta_deltas_done_and_one_save(self):
        save = AsyncMock(side_effect=persist_ok)
        output = await events(base_response(), normal_tokens, save)
        self.assertEqual([e["type"] for e in output], ["meta", "delta", "delta", "delta", "done"])
        self.assertEqual(output[0]["sources"][0]["document_id"], 1)
        self.assertEqual(output[-1]["response"]["answer"], "Alpha is in Mumbai.")
        self.assertEqual(output[-1]["response"]["turn_id"], 17)
        self.assertTrue(output[-1]["response"]["used_llm"])
        save.assert_awaited_once()

    async def test_no_key_returns_extracts(self):
        save = AsyncMock(side_effect=persist_ok)
        output = await events(base_response(), None, save)
        self.assertEqual([e["type"] for e in output], ["meta", "delta", "done"])
        self.assertFalse(output[-1]["response"]["used_llm"])
        self.assertEqual(output[1]["text"], "Alpha is in Mumbai.")

    async def test_before_first_token_failure_falls_back(self):
        output = await events(base_response(), fails_before_text, persist_ok)
        self.assertEqual([e["type"] for e in output], ["meta", "delta", "done"])
        self.assertFalse(output[-1]["response"]["used_llm"])

    async def test_after_token_failure_does_not_save_or_mix_fallback(self):
        save = AsyncMock(side_effect=persist_ok)
        output = await events(base_response(), fails_after_text, save)
        self.assertEqual([e["type"] for e in output], ["meta", "delta", "error"])
        self.assertEqual(output[1]["text"], "Partial")
        self.assertNotIn("private provider error", output[-1]["message"])
        save.assert_not_awaited()

    async def test_persistence_failure_no_done(self):
        save = AsyncMock(side_effect=RuntimeError("private DB failure"))
        output = await events(base_response(), normal_tokens, save)
        self.assertEqual(output[-1]["type"], "error")
        self.assertNotIn("private DB failure", output[-1]["message"])

    async def test_missing_saved_ids_is_not_done(self):
        async def invalid_save(answer):
            return answer
        output = await events(base_response(), normal_tokens, invalid_save)
        self.assertEqual(output[-1]["type"], "error")

    async def test_cancellation_closes_provider_without_save(self):
        closed = asyncio.Event()
        async def tracked():
            try:
                yield "Partial"
                yield "Unprocessed"
            finally:
                closed.set()
        save = AsyncMock(side_effect=persist_ok)
        stream = stream_answer_events(base_response(), tracked, save)
        self.assertEqual(json.loads(await anext(stream))["type"], "meta")
        self.assertEqual(json.loads(await anext(stream))["type"], "delta")
        await stream.aclose()
        self.assertTrue(closed.is_set())
        save.assert_not_awaited()

    async def test_cancellation_during_provider_await_propagates(self):
        entered = asyncio.Event()
        async def blocked():
            entered.set()
            await asyncio.Event().wait()
            yield "unreachable"
        save = AsyncMock(side_effect=persist_ok)
        stream = stream_answer_events(base_response(), blocked, save)
        await anext(stream)
        task = asyncio.create_task(anext(stream))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        save.assert_not_awaited()

    async def test_oversized_partial_answer_not_saved(self):
        async def oversized():
            yield "start"
            yield "x" * 60_001
        save = AsyncMock(side_effect=persist_ok)
        output = await events(base_response(), oversized, save)
        self.assertEqual(output[-1]["type"], "error")
        save.assert_not_awaited()
