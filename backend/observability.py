"""Low-cardinality, process-local telemetry; no request content or user identifiers."""
import asyncio
from collections import Counter, defaultdict
from contextvars import ContextVar
from datetime import datetime, timezone
import hmac
import json
import logging
import math
import os
import re
import sys
from threading import Lock
from time import monotonic, time
from uuid import uuid4

REQUEST_ID = ContextVar("knowvia_request_id", default=None)
BUCKETS = (.05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60, 120)
METHODS = frozenset({"GET", "POST", "DELETE", "OPTIONS", "HEAD", "PUT", "PATCH"})
ROUTES = {
    "/health": "health", "/ready": "ready", "/metrics": "metrics",
    "/auth/me": "auth_me", "/usage": "usage", "/documents": "documents",
    "/documents/upload": "upload", "/ask": "ask", "/ask/stream": "ask_stream",
    "/conversations": "conversations", "/docs": "docs", "/redoc": "docs",
    "/openapi.json": "docs", "/docs/oauth2-redirect": "docs",
}
ROUTE_LABELS = frozenset(ROUTES.values()) | {"document_detail", "conversation_detail", "unknown"}
PROBES = {"health", "ready", "metrics"}
ADMISSIONS = {"reserved", "disabled", "quota_denied", "db_unavailable"}
RETRIEVAL = {"semantic", "hybrid_rrf", "semantic_cross_encoder", "hybrid_rrf_cross_encoder", "no_sources", "other"}
EVENT_NAMES = {
    "request_finished", "db_readiness_changed", "startup_ready", "startup_failed",
    "document_indexed", "document_indexing_failed", "document_indexing_integrity_error",
    "document_deletion_failed", "embedding_model_loading", "rewrite_unavailable",
    "answer_generation_failed", "app_log", "dependency_warning", "server_event",
}
# Existing application logging sites: allowlist exact message templates only.
LEGACY_EVENTS = {
    "Quota database unavailable; request blocked": "quota_database_unavailable",
    "AI quota unavailable; using extractive fallback": "ai_quota_database_unavailable",
    "Usage summary unavailable": "usage_summary_unavailable",
    "Loading local cross-encoder reranker": "reranker_loading",
    "Cross-encoder unavailable until backend restart: %s": "reranker_unavailable",
    "Keyword retrieval unavailable; using semantic search: %s": "keyword_retrieval_unavailable",
    "Invalid reranker result; preserving original ranking: %s": "reranker_invalid_result",
    "Answer stream interrupted: %s": "answer_stream_interrupted",
    "Stream persistence failed: %s": "stream_persistence_failed",
}
SAFE_EXCEPTION = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
TOKEN = re.compile(rb"[a-f0-9]{64}")


def route_label(path):
    path = path.rstrip("/") or "/"
    if path in ROUTES:
        return ROUTES[path]
    if re.fullmatch(r"/documents/[0-9]{1,20}", path):
        return "document_detail"
    if re.fullmatch(r"/conversations/[0-9]{1,20}", path):
        return "conversation_detail"
    return "unknown"


def method_label(method):
    return method if method in METHODS else "OTHER"


def status_label(status):
    return f"{status // 100}xx" if isinstance(status, int) and 100 <= status <= 599 else "none"


class SafeJSONFormatter(logging.Formatter):
    """Do not emit raw log messages, tracebacks, URLs, IDs, prompts or headers."""
    def format(self, record):
        fields = getattr(record, "safe_fields", None)
        event = getattr(record, "safe_event", None)
        if event not in EVENT_NAMES:
            template = record.msg if isinstance(record.msg, str) else ""
            if record.name.startswith("knowvia"):
                event = LEGACY_EVENTS.get(template, "app_log")
            else:
                event = "server_event" if record.name.startswith("uvicorn") else "dependency_warning"
        data = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname if record.levelname in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"} else "INFO",
            "service": "knowvia-api",
            "event": event,
        }
        rid = REQUEST_ID.get()
        if isinstance(rid, str) and re.fullmatch(r"[a-f0-9]{32}", rid):
            data["request_id"] = rid
        if isinstance(fields, dict):
            for key, val in fields.items():
                if key == "route" and isinstance(val, str) and val in ROUTE_LABELS:
                    data[key] = val
                elif key == "method" and isinstance(val, str) and val in METHODS | {"OTHER"}:
                    data[key] = val
                elif key == "outcome" and val in ("completed", "interrupted", "error"):
                    data[key] = val
                elif key == "status" and isinstance(val, int) and 100 <= val <= 599:
                    data[key] = val
                elif key == "duration_ms" and isinstance(val, (int, float)) and math.isfinite(val) and val >= 0:
                    data[key] = round(val, 2)
                elif key == "ready" and isinstance(val, bool):
                    data[key] = val
                elif key == "error_type" and isinstance(val, str) and SAFE_EXCEPTION.fullmatch(val):
                    data[key] = val
        if "error_type" not in data and record.exc_info and record.exc_info[0]:
            name = record.exc_info[0].__name__
            if SAFE_EXCEPTION.fullmatch(name):
                data["error_type"] = name
        return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


def configure_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(SafeJSONFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    # Discard prior library-specific handlers so they cannot emit raw content.
    for name, item in logging.root.manager.loggerDict.copy().items():
        if isinstance(item, logging.Logger):
            item.handlers.clear()
            item.propagate = True
            item.setLevel(logging.NOTSET)
    logging.getLogger("knowvia").setLevel(logging.INFO)
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").disabled = True


def event(name, level=logging.INFO, **fields):
    logging.getLogger("knowvia.telemetry").log(
        level, "telemetry", extra={"safe_event": name, "safe_fields": fields}
    )


def _labels(**labels):
    # Labels used by this module are all bounded fixed values.
    return "{" + ",".join(f'{k}="{v}"' for k, v in labels.items()) + "}"


class Metrics:
    def __init__(self):
        self.lock = Lock()
        self.inflight = 0
        self.requests = Counter()
        self.rejections = Counter({k: 0 for k in ("rate_limit", "body_too_large", "unavailable")})
        self.hist = defaultdict(lambda: [0] * (len(BUCKETS) + 1))
        self.sums = defaultdict(float)
        self.admissions = Counter({k: 0 for k in ADMISSIONS})
        self.retrieval = Counter({k: 0 for k in RETRIEVAL})
        self.db_ready = 0
        self.last_probe = 0.0

    def begin(self):
        with self.lock:
            self.inflight += 1

    def finish(self, route, method, status, outcome, duration):
        with self.lock:
            self.inflight -= 1
            self.requests[(route, method, status_label(status), outcome)] += 1
            if status in (429, 413, 503):
                self.rejections[{429: "rate_limit", 413: "body_too_large", 503: "unavailable"}[status]] += 1
            # Track completed HTTP responses -- full stream time, not first-token latency.
            if outcome == "completed":
                for i, limit in enumerate(BUCKETS):
                    if duration <= limit:
                        self.hist[route][i] += 1
                self.hist[route][-1] += 1
                self.sums[route] += duration

    def admission(self, result):
        if result not in ADMISSIONS:
            raise ValueError("Unknown admission category")
        with self.lock:
            self.admissions[result] += 1

    def retrieved(self, method):
        with self.lock:
            self.retrieval[method if method in RETRIEVAL else "other"] += 1

    def readiness(self, ready):
        with self.lock:
            changed = self.last_probe == 0 or bool(self.db_ready) != ready
            self.db_ready = int(ready)
            self.last_probe = time()
        if changed:
            event("db_readiness_changed", logging.INFO if ready else logging.WARNING, ready=ready)

    def render(self):
        with self.lock:
            lines = []
            def family(name, kind, help_text):
                lines.extend((f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"))
            family("knowvia_http_requests_total", "counter", "Terminal HTTP requests excluding probes.")
            for (route, method, status, outcome), n in sorted(self.requests.items()):
                lines.append("knowvia_http_requests_total" + _labels(route=route, method=method, status_class=status, outcome=outcome) + f" {n}")
            family("knowvia_http_inflight", "gauge", "Active HTTP requests excluding probes.")
            lines.append(f"knowvia_http_inflight {self.inflight}")
            family("knowvia_http_rejections_total", "counter", "HTTP 429, 413 and 503 responses.")
            for reason, n in sorted(self.rejections.items()):
                lines.append("knowvia_http_rejections_total" + _labels(reason=reason) + f" {n}")
            family("knowvia_http_request_duration_seconds", "histogram", "Full duration of completed HTTP responses.")
            for route, counts in sorted(self.hist.items()):
                for lim, n in zip([*BUCKETS, "+Inf"], counts):
                    lines.append("knowvia_http_request_duration_seconds_bucket" + _labels(route=route, le=lim) + f" {n}")
                lines.append("knowvia_http_request_duration_seconds_count" + _labels(route=route) + f" {counts[-1]}")
                lines.append("knowvia_http_request_duration_seconds_sum" + _labels(route=route) + f" {self.sums[route]}")
            family("knowvia_llm_admissions_total", "counter", "LLM attempt admission decisions, not billed tokens or successful model calls.")
            for result, n in sorted(self.admissions.items()):
                lines.append("knowvia_llm_admissions_total" + _labels(result=result) + f" {n}")
            family("knowvia_retrieval_total", "counter", "Actual retrieval modes or no-source results.")
            for method, n in sorted(self.retrieval.items()):
                lines.append("knowvia_retrieval_total" + _labels(method=method) + f" {n}")
            family("knowvia_db_ready", "gauge", "Last readiness probe outcome (zero before first probe).")
            lines.append(f"knowvia_db_ready {self.db_ready}")
            family("knowvia_db_last_probe_timestamp_seconds", "gauge", "Unix time of most recent readiness probe; zero if none.")
            lines.append(f"knowvia_db_last_probe_timestamp_seconds {self.last_probe}")
            return "\n".join(lines) + "\n"


METRICS = Metrics()


def metrics_authorized(authorization):
    """Disabled unless configured with a private, 32-byte random hex secret file."""
    path = os.getenv("KNOWVIA_METRICS_TOKEN_FILE", "")
    if not path or len(authorization or "") > 200:
        return False
    try:
        with open(path, "rb") as file:
            expected = file.read(256).strip()
        provided = (authorization or "").encode("ascii")
    except (OSError, UnicodeEncodeError):
        return False
    if not TOKEN.fullmatch(expected):
        return False
    return hmac.compare_digest(provided, b"Bearer " + expected)


class ObservabilityMiddleware:
    """Pure ASGI wrapper: do not consume, buffer or alter streaming bodies."""
    def __init__(self, app, metrics=METRICS):
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        route = route_label(scope.get("path", ""))
        method = method_label(scope.get("method", ""))
        rid = uuid4().hex  # never trust client-supplied request IDs
        scope.setdefault("state", {})["request_id"] = rid
        token = REQUEST_ID.set(rid)
        counted = route not in PROBES
        start = monotonic()
        status = None
        finished = False
        failure = None
        outcome = "interrupted"
        if counted:
            self.metrics.begin()

        async def observe_send(message):
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                message = {**message, "headers": headers + [(b"x-request-id", rid.encode("ascii"))]}
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                finished = True

        try:
            await self.app(scope, receive, observe_send)
            if finished:
                outcome = "completed"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = type(exc).__name__
            if status is None:
                status = 500
            outcome = "error"
            raise
        finally:
            try:
                if counted:
                    duration = monotonic() - start
                    self.metrics.finish(route, method, status, outcome, duration)
                    level = logging.ERROR if outcome == "error" or status_label(status) == "5xx" else logging.INFO
                    event("request_finished", level, route=route, method=method, status=status,
                          outcome=outcome, duration_ms=duration * 1000, error_type=failure)
            finally:
                REQUEST_ID.reset(token)
