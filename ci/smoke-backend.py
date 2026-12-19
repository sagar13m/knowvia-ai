"""Run from inside the isolated test backend. No actual login or paid calls."""
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8000"


def request(path, method="GET", data=None, headers=None):
    req = Request(BASE + path, data=data, headers=headers or {}, method=method)
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        with error:
            return error.code, error.headers, error.read()


deadline = time.monotonic() + 120
while True:
    try:
        status, headers, raw = request("/health")
        if status == 200:
            break
    except (URLError, TimeoutError, OSError):
        pass
    if time.monotonic() >= deadline:
        raise RuntimeError("Backend did not become healthy within 120 seconds")
    time.sleep(2)

health = json.loads(raw)
assert health["status"] == "ok", health
assert health["service"] == "Knowvia AI", health
assert health.get("version"), health
assert "no-store" in headers.get("Cache-Control", "")
assert headers.get("X-Content-Type-Options") == "nosniff"
assert re.fullmatch(r"[a-f0-9]{32}", headers.get("X-Request-ID", ""))
print("Backend health, request ID and security headers passed:", health["version"])
status, headers, raw = request("/ready")
assert status == 200 and json.loads(raw)["status"] == "ready"
assert re.fullmatch(r"[a-f0-9]{32}", headers.get("X-Request-ID", ""))
status, _, _ = request("/metrics")
assert status == 404, f"Operator metrics unexpectedly enabled in CI: {status}"
print("Database readiness and disabled-by-default metrics passed.")

for path in ("/documents", "/conversations", "/usage", "/auth/me"):
    status, _, _ = request(path)
    assert status in (401, 403), f"{path} unexpectedly returned {status}"
print("Unauthenticated document, conversation and usage endpoints denied.")

status, _, _ = request("/ask", "POST", b'{"question":"test"}', {"Content-Type": "application/json"})
assert status in (401, 403), f"Unauthenticated /ask returned {status}"

status, _, _ = request("/ask", "POST", json.dumps({"question": "x" * 70000}).encode(), {"Content-Type": "application/json"})
assert status == 413, f"Oversized request returned {status}"
print("Oversized request rejection passed.")

for origin, allowed in (("http://localhost:3000", True), ("https://untrusted.invalid", False)):
    status, headers, _ = request("/ask", "OPTIONS", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    if allowed:
        assert status == 200 and headers.get("Access-Control-Allow-Origin") == origin
        assert re.fullmatch(r"[a-f0-9]{32}", headers.get("X-Request-ID", ""))
    else:
        assert headers.get("Access-Control-Allow-Origin") is None
print("CORS preflight checks passed.")
