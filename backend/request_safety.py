"""Bound body buffering, expensive in-flight requests, and API response headers.

Pure ASGI middleware preserves streaming response delivery (no response buffering).
This is a per-process defense; use reverse-proxy body/time/IP limits at deployment.
"""
import asyncio
import json
from typing import Any
from quota_policy import int_env

JSON_BODY_MAX = 64 * 1024
UPLOAD_BODY_MAX = 10 * 1024 * 1024 + 128 * 1024


class RequestSafetyMiddleware:
    def __init__(self, app: Any):
        self.app = app
        self.active = {"ask": 0, "upload": 0}
        self.capacity = {
            "ask": int_env("KNOWVIA_CONCURRENT_ASKS", 4, 1, 32),
            "upload": int_env("KNOWVIA_CONCURRENT_UPLOADS", 2, 1, 8),
        }
        self.body_timeout = int_env("KNOWVIA_BODY_TIMEOUT_SECONDS", 30, 1, 120)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secure_send(message):
            if message["type"] == "http.response.start":
                protected = {
                    b"x-content-type-options": b"nosniff",
                    b"x-frame-options": b"DENY",
                    b"referrer-policy": b"no-referrer",
                    b"cache-control": b"no-store, no-transform",
                }
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in protected]
                message = {**message, "headers": headers + list(protected.items())}
            await send(message)

        async def reject(status, detail, retry_after=None):
            content = json.dumps({"detail": detail}).encode("utf-8")
            headers = [(b"content-type", b"application/json"), (b"content-length", str(len(content)).encode())]
            if retry_after is not None:
                headers.append((b"retry-after", str(retry_after).encode()))
            await secure_send({"type": "http.response.start", "status": status, "headers": headers})
            await secure_send({"type": "http.response.body", "body": content})

        method = scope["method"]
        path = scope["path"].rstrip("/")
        group = None
        if method == "POST":
            if path in {"/ask", "/ask/stream"}:
                group = "ask"
            elif path == "/documents/upload":
                group = "upload"
        if group is not None:
            # A single event loop serializes this non-awaiting check/increment.
            # Hold until the entire response/stream completes or is cancelled.
            if self.active[group] >= self.capacity[group]:
                await reject(503, "The service is busy. Please retry shortly.", 5)
                return
            self.active[group] += 1
        try:
            if method not in {"POST", "PUT", "PATCH"}:
                await self.app(scope, receive, secure_send)
                return

            cap = UPLOAD_BODY_MAX if group == "upload" else JSON_BODY_MAX
            lengths = [v for k, v in scope.get("headers", []) if k.lower() == b"content-length"]
            if lengths:
                if len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 12:
                    await reject(400, "Invalid Content-Length.")
                    return
                if int(lengths[0]) > cap:
                    await reject(413, "Request body exceeds the allowed size.")
                    return
            # Count actual body bytes, even when Content-Length is absent.
            body = bytearray()
            disconnected = False
            too_large = False

            async def collect():
                nonlocal disconnected, too_large
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        disconnected = True
                        return
                    if message["type"] != "http.request":
                        continue
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > cap:
                        too_large = True
                        return
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        return

            try:
                await asyncio.wait_for(collect(), timeout=self.body_timeout)
            except asyncio.TimeoutError:
                await reject(408, "Request body timed out.")
                return
            if disconnected:
                return
            if too_large:
                await reject(413, "Request body exceeds the allowed size.")
                return
            if lengths and int(lengths[0]) != len(body):
                await reject(400, "Request size does not match Content-Length.")
                return

            replay = bytes(body)
            body.clear()
            delivered = False
            async def replay_receive():
                nonlocal delivered, replay
                if not delivered:
                    delivered = True
                    payload, replay = replay, b""
                    return {"type": "http.request", "body": payload, "more_body": False}
                # Forward real disconnect events after replay so StreamingResponse
                # keeps its cancellation behavior.
                return await receive()
            await self.app(scope, replay_receive, secure_send)
        finally:
            if group is not None:
                self.active[group] -= 1
