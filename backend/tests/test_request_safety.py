"""ASGI unit tests for body admission, concurrency and stream forwarding."""
import asyncio
import unittest

from request_safety import JSON_BODY_MAX, UPLOAD_BODY_MAX, RequestSafetyMiddleware


def scope(path="/ask", method="POST", headers=None):
    return {"type": "http", "method": method, "path": path, "headers": headers or []}


async def run(middleware, request_scope, messages):
    emitted = []
    items = iter(messages)
    async def receive():
        return next(items, {"type": "http.disconnect"})
    async def send(message):
        emitted.append(message)
    await middleware(request_scope, receive, send)
    return emitted


class RequestSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_content_length_before_app(self):
        async def app(*args):
            self.fail("oversized request reached app")
        middleware = RequestSafetyMiddleware(app)
        for path, cap in (("/ask", JSON_BODY_MAX), ("/documents/upload", UPLOAD_BODY_MAX)):
            output = await run(middleware, scope(path, headers=[(b"content-length", str(cap + 1).encode())]), [])
            self.assertEqual(output[0]["status"], 413)
            self.assertEqual(dict(output[0]["headers"])[b"cache-control"], b"no-store, no-transform")

    async def test_rejects_chunked_body_without_content_length(self):
        async def app(*args):
            self.fail("oversized chunked request reached app")
        middleware = RequestSafetyMiddleware(app)
        messages = [{"type":"http.request", "body": b"a" * JSON_BODY_MAX, "more_body":True},
                    {"type":"http.request", "body": b"z", "more_body":False}]
        output = await run(middleware, scope(), messages)
        self.assertEqual(output[0]["status"], 413)

    async def test_invalid_and_inconsistent_length(self):
        async def app(*args):
            self.fail("invalid body reached app")
        middleware = RequestSafetyMiddleware(app)
        for headers in [[(b"content-length", b"bad")], [(b"content-length", b"2"), (b"content-length", b"2")], [(b"content-length", b"99")]]:
            output = await run(middleware, scope(headers=headers), [{"type":"http.request","body":b"hi"}])
            self.assertEqual(output[0]["status"], 400)

    async def test_replay_and_disconnect_preserve_stream(self):
        async def app(request, receive, send):
            first = await receive()
            self.assertEqual(first["body"], b"hello")
            self.assertEqual(first["more_body"], False)
            await send({"type":"http.response.start","status":200,"headers":[(b"cache-control", b"no-cache"), (b"x-accel-buffering", b"no")]})
            await send({"type":"http.response.body","body":b"one","more_body":True})
            self.assertEqual((await receive())["type"], "http.disconnect")
            await send({"type":"http.response.body","body":b"two","more_body":False})
        middleware = RequestSafetyMiddleware(app)
        messages = [{"type":"http.request","body":b"he","more_body":True},
                    {"type":"http.request","body":b"llo","more_body":False},
                    {"type":"http.disconnect"}]
        output = await run(middleware, scope("/ask/stream"), messages)
        self.assertEqual([m["body"] for m in output[1:]], [b"one", b"two"])
        headers = dict(output[0]["headers"])
        self.assertEqual(headers[b"x-accel-buffering"], b"no")
        self.assertEqual(headers[b"cache-control"], b"no-store, no-transform")
        self.assertEqual(headers[b"x-content-type-options"], b"nosniff")
        self.assertEqual(middleware.active["ask"], 0)

    async def test_body_timeout_releases_slot(self):
        async def app(*args):
            self.fail("timed out request reached app")
        middleware = RequestSafetyMiddleware(app)
        middleware.body_timeout = .01
        async def receive():
            await asyncio.sleep(.1)
        output = []
        async def send(message):
            output.append(message)
        await middleware(scope(), receive, send)
        self.assertEqual(output[0]["status"], 408)
        self.assertEqual(middleware.active["ask"], 0)

    async def test_concurrency_cap_until_stream_finishes(self):
        entered = asyncio.Event()
        release = asyncio.Event()
        async def app(request, receive, send):
            await receive()
            entered.set()
            await release.wait()
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"ok"})
        middleware = RequestSafetyMiddleware(app)
        middleware.capacity["ask"] = 1
        first = asyncio.create_task(run(middleware, scope("/ask/stream"), [{"type":"http.request","body":b""}]))
        await entered.wait()
        second = await run(middleware, scope("/ask"), [])
        self.assertEqual(second[0]["status"], 503)
        self.assertEqual(dict(second[0]["headers"])[b"retry-after"], b"5")
        release.set()
        self.assertEqual((await first)[0]["status"], 200)
        self.assertEqual(middleware.active["ask"], 0)

    async def test_cancellation_releases_slot(self):
        entered = asyncio.Event()
        async def app(request, receive, send):
            entered.set()
            await asyncio.sleep(30)
        middleware = RequestSafetyMiddleware(app)
        task = asyncio.create_task(run(middleware, scope(), [{"type":"http.request","body":b""}]))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(middleware.active["ask"], 0)

    async def test_get_headers_and_passthrough(self):
        async def app(request, receive, send):
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"health"})
        output = await run(RequestSafetyMiddleware(app), scope("/health", "GET"), [])
        self.assertEqual(output[1]["body"], b"health")
        self.assertEqual(dict(output[0]["headers"])[b"x-frame-options"], b"DENY")


if __name__ == "__main__":
    unittest.main()
