import asyncio
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from observability import (
    METRICS, Metrics, ObservabilityMiddleware, REQUEST_ID, SafeJSONFormatter,
    metrics_authorized, route_label,
)


class MetricTests(unittest.TestCase):
    def test_route_normalization(self):
        self.assertEqual(route_label("/documents/123"), "document_detail")
        self.assertEqual(route_label("/conversations/456/"), "conversation_detail")
        self.assertEqual(route_label("/documents/secret.file"), "unknown")
        self.assertEqual(route_label("/some-private-path"), "unknown")
        self.assertEqual(route_label("/ask/stream"), "ask_stream")

    def test_histogram_and_rejections(self):
        metrics = Metrics()
        metrics.begin()
        metrics.finish("ask", "POST", 429, "completed", .15)
        metrics.begin()
        metrics.finish("ask", "POST", 200, "interrupted", .2)
        text = metrics.render()
        self.assertIn('knowvia_http_inflight 0', text)
        self.assertIn('knowvia_http_rejections_total{reason="rate_limit"} 1', text)
        self.assertIn('knowvia_http_request_duration_seconds_bucket{route="ask",le="0.1"} 0', text)
        self.assertIn('knowvia_http_request_duration_seconds_bucket{route="ask",le="0.25"} 1', text)
        self.assertIn('knowvia_http_request_duration_seconds_count{route="ask"} 1', text)

    def test_admission_and_retrieval(self):
        metrics = Metrics()
        metrics.admission("reserved")
        metrics.admission("quota_denied")
        metrics.retrieved("hybrid_rrf")
        metrics.retrieved("private-query")
        text = metrics.render()
        self.assertIn('knowvia_llm_admissions_total{result="reserved"} 1', text)
        self.assertIn('knowvia_llm_admissions_total{result="quota_denied"} 1', text)
        self.assertIn('knowvia_retrieval_total{method="hybrid_rrf"} 1', text)
        self.assertNotIn("private-query", text)

    def test_readiness(self):
        metrics = Metrics()
        self.assertIn("knowvia_db_ready 0", metrics.render())
        metrics.readiness(True)
        self.assertIn("knowvia_db_ready 1", metrics.render())
        self.assertGreater(metrics.last_probe, 0)
        metrics.readiness(False)
        self.assertIn("knowvia_db_ready 0", metrics.render())

    def test_no_metrics_without_file_or_with_bad_secret(self):
        with patch.dict(os.environ, {"KNOWVIA_METRICS_TOKEN_FILE": ""}):
            self.assertFalse(metrics_authorized("Bearer anything"))
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "token"
            with patch.dict(os.environ, {"KNOWVIA_METRICS_TOKEN_FILE": str(p)}):
                self.assertFalse(metrics_authorized("Bearer " + "a" * 64))
                p.write_text("a" * 64, encoding="ascii")
                self.assertTrue(metrics_authorized("Bearer " + "a" * 64))
                self.assertFalse(metrics_authorized("Bearer " + "b" * 64))
                self.assertFalse(metrics_authorized("Bearer " + "é" * 64))
                p.write_text("invalid", encoding="ascii")
                self.assertFalse(metrics_authorized("Bearer invalid"))

    def test_formatter_never_serializes_raw_data(self):
        record = logging.LogRecord("uvicorn.error", logging.ERROR, "", 1,
                                   "authorization=%s", ("private-token",), None)
        record.safe_fields = {"raw_path": "/medical/secret", "route": "unknown",
                              "headers": "secret", "error_type": "RuntimeError"}
        result = json.loads(SafeJSONFormatter().format(record))
        self.assertEqual(result["route"], "unknown")
        self.assertNotIn("private-token", json.dumps(result))
        self.assertNotIn("medical", json.dumps(result))
        self.assertNotIn("headers", result)
        self.assertEqual(result["error_type"], "RuntimeError")


class MiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, app, path="/ask/stream", method="POST", sent=None, metrics=None):
        sent = [] if sent is None else sent
        metrics = Metrics() if metrics is None else metrics
        async def send(message):
            sent.append(message)
        async def receive():
            return {"type": "http.request", "body": b"secret content", "more_body": False}
        scope = {"type": "http", "method": method, "path": path,
                 "headers": [(b"x-request-id", b"attacker-id")], "query_string": b"secret=123"}
        await ObservabilityMiddleware(app, metrics)(scope, receive, send)
        return sent, metrics, scope

    async def test_stream_preserved_and_id_generated(self):
        async def app(scope, receive, send):
            self.assertEqual(REQUEST_ID.get(), scope["state"]["request_id"])
            await send({"type": "http.response.start", "status": 200, "headers": [(b"x-request-id", b"bad")]})
            await send({"type": "http.response.body", "body": b"one", "more_body": True})
            await send({"type": "http.response.body", "body": b"two", "more_body": False})
        messages, metrics, scope = await self.invoke(app)
        self.assertEqual([m["body"] for m in messages[1:]], [b"one", b"two"])
        self.assertEqual(dict(messages[0]["headers"])[b"x-request-id"].decode(), scope["state"]["request_id"])
        self.assertEqual(len(scope["state"]["request_id"]), 32)
        self.assertIsNone(REQUEST_ID.get())
        self.assertIn('outcome="completed"} 1', metrics.render())

    async def test_abort_clears_inflight(self):
        async def app(scope, receive, send):
            raise asyncio.CancelledError()
        metrics = Metrics()
        with self.assertRaises(asyncio.CancelledError):
            await self.invoke(app, metrics=metrics)
        self.assertIn('outcome="interrupted"} 1', metrics.render())
        self.assertIn("knowvia_http_inflight 0", metrics.render())
        self.assertIsNone(REQUEST_ID.get())

    async def test_failure_not_leaked_to_metrics(self):
        async def app(scope, receive, send):
            raise RuntimeError("private content")
        metrics = Metrics()
        with self.assertRaises(RuntimeError):
            await self.invoke(app, path="/sensitive/secret", metrics=metrics)
        rendered = metrics.render()
        self.assertIn('route="unknown"', rendered)
        self.assertIn('status_class="5xx",outcome="error"', rendered)
        self.assertNotIn("secret", rendered)

    async def test_scrapes_not_counted(self):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        _, metrics, _ = await self.invoke(app, path="/metrics", method="GET")
        self.assertFalse(metrics.requests)
        self.assertEqual(metrics.inflight, 0)


if __name__ == "__main__":
    unittest.main()
