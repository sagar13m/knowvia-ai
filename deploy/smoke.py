"""Run on the new VPS: verifies gateway routes, no real credentials or paid AI."""
import json
import re
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "http://127.0.0.1:8080"
def check(path, method="GET", data=None):
    headers = {"Content-Type": "application/json"} if data else {}
    try:
        with urlopen(Request(BASE + path, headers=headers, method=method, data=data), timeout=8) as res:
            return res.status, res.headers, res.read()
    except HTTPError as err:
        with err:
            return err.code, err.headers, err.read()

deadline = time.monotonic() + 120
while True:
    try:
        status, _, body = check("/api/ready")
        if status == 200 and json.loads(body).get("status") == "ready":
            break
    except (URLError, TimeoutError, OSError):
        pass
    if time.monotonic() >= deadline:
        raise RuntimeError("Gateway/backend not ready. Inspect container logs.")
    time.sleep(3)

status, headers, body = check("/api/health")
assert status == 200 and json.loads(body)["service"] == "Knowvia AI"
assert re.fullmatch("[a-f0-9]{32}", headers.get("X-Request-ID", ""))
print("Backend health and correlation ID OK")
status, _, body = check("/")
assert status == 200 and b"Knowvia" in body
print("Frontend rendered through gateway")
for path in ("/api/documents", "/api/conversations", "/api/usage"):
    status, _, _ = check(path)
    assert status in (401, 403), f"Protected route {path} returned {status}"
status, _, _ = check("/api/ask/stream", "POST", b'{"question":"test"}')
assert status in (401, 403)
for path in ("/api/metrics", "/api/docs", "/api/redoc", "/api/openapi.json"):
    status, _, _ = check(path)
    assert status == 404, f"Operator route {path} returned {status}"
print("Unauthenticated routes denied, operator routes blocked. Private gateway smoke passed.")
