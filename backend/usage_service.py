"""Transactional PostgreSQL rate limiting, budgets and authenticated usage."""
import hashlib
import logging
import os

from fastapi import Depends, HTTPException
from sqlalchemy import text, select, func
from sqlalchemy.exc import SQLAlchemyError

from observability import METRICS
from auth import require_user
from models import engine, Document, Chunk
from quota_policy import (
    DAY, GLOBAL_SUBJECT, Rule, bool_env, int_env, quota_rules, request_buckets,
    subject_for, usage_row, window_start,
)

logger = logging.getLogger("knowvia.usage")
RULES = quota_rules()
LLM_ENABLED = bool_env("KNOWVIA_LLM_ENABLED", True)
ANSWER_MAX_TOKENS = int_env("KNOWVIA_ANSWER_MAX_TOKENS", 1800, 128, 1800)
MAX_DOCUMENTS = int_env("KNOWVIA_MAX_DOCUMENTS", 50, 1, 10000)
MAX_CHUNKS = int_env("KNOWVIA_MAX_CHUNKS", 12000, 1, 1000000)

_UPSERT = text("""
    INSERT INTO knowvia_usage_counters (subject, bucket, window_start, expires_at, used)
    VALUES (:subject, :bucket, :start, :expires, 1)
    ON CONFLICT (subject, bucket, window_start) DO UPDATE
        SET used = knowvia_usage_counters.used + 1
        WHERE knowvia_usage_counters.used < :limit
    RETURNING used
""")


class QuotaExceeded(Exception):
    def __init__(self, rule: Rule, retry_after: int):
        self.rule = rule
        self.retry_after = max(1, retry_after)
        super().__init__(rule.label)


def validate_usage_schema() -> None:
    # Fail at startup if a migration is missing rather than advertise healthy
    # endpoints whose request and provider admission checks are unavailable.
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT subject, bucket, window_start, expires_at, used FROM knowvia_usage_counters LIMIT 0"))
    except SQLAlchemyError:
        raise RuntimeError("Usage schema is unavailable. Apply migration 006 and verify PostgreSQL connectivity.") from None


def db_clock(connection) -> int:
    return int(connection.execute(text("SELECT floor(extract(epoch FROM clock_timestamp()))::bigint")).scalar_one())


def reserve(subject: str, rules: list[Rule]) -> None:
    """All counters succeed or all roll back; separate transaction from search.

    Stable lock ordering prevents cyclic locking between quota reservations.
    Time comes from PostgreSQL, so API instances share fixed UTC windows.
    """
    keys = [(GLOBAL_SUBJECT if r.global_rule else subject, r) for r in rules]
    if len({(scope, r.bucket) for scope, r in keys}) != len(keys):
        raise ValueError("Repeated quota rule")
    with engine.begin() as conn:
        now = db_clock(conn)
        for scope, rule in sorted(keys, key=lambda item: (item[0], item[1].bucket)):
            start = window_start(now, rule.window_seconds)
            expires = start + rule.window_seconds
            if rule.limit <= 0:
                raise QuotaExceeded(rule, expires - now)
            result = conn.execute(_UPSERT, {
                "subject": scope, "bucket": rule.bucket,
                "start": start, "expires": expires, "limit": rule.limit,
            }).scalar_one_or_none()
            if result is None:
                raise QuotaExceeded(rule, expires - now)


def enforce_request(user_sub: str, operation: str) -> str:
    try:
        reserve(subject_for(user_sub), [RULES[key] for key in request_buckets(operation)])
    except QuotaExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail=f"{exc.rule.label} limit reached. Retry in {exc.retry_after} seconds.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from None
    except SQLAlchemyError:
        logger.error("Quota database unavailable; request blocked")
        raise HTTPException(status_code=503, detail="Usage limits are temporarily unavailable. Please retry later.") from None
    return user_sub


def require_metered_user(user_sub: str = Depends(require_user)) -> str:
    return enforce_request(user_sub, "general")


def require_ask_user(user_sub: str = Depends(require_user)) -> str:
    return enforce_request(user_sub, "ask")


def require_upload_user(user_sub: str = Depends(require_user)) -> str:
    return enforce_request(user_sub, "upload")


def llm_configured() -> bool:
    return LLM_ENABLED and bool(os.getenv("OPENAI_API_KEY", "").strip())


def authorize_llm(user_sub: str) -> bool:
    """Reserve BOTH a per-user and global paid-call attempt before the SDK call.

    No refund, even on provider failure or cancellation. No network call if
    admission fails. The attempt count is not an exact token or dollar bill.
    """
    if not llm_configured():
        METRICS.admission("disabled")
        return False
    try:
        reserve(subject_for(user_sub), [RULES["llm_day"], RULES["global_llm_day"]])
        METRICS.admission("reserved")
        return True
    except QuotaExceeded:
        METRICS.admission("quota_denied")
        return False
    except SQLAlchemyError:
        METRICS.admission("db_unavailable")
        logger.error("AI quota unavailable; using extractive fallback")
        return False


def storage_counts(executor, user_sub: str) -> tuple[int, int]:
    docs = executor.execute(select(func.count(Document.id)).where(Document.owner_sub == user_sub)).scalar_one()
    chunks = executor.execute(
        select(func.count(Chunk.id)).join(Document, Chunk.document_id == Document.id).where(Document.owner_sub == user_sub)
    ).scalar_one()
    return int(docs), int(chunks)


def ensure_storage_capacity(db, user_sub: str, new_chunks: int, lock: bool = False) -> None:
    """Preflight and final owner-serialized storage admission.

    Final check runs in the same transaction as indexing; the lock is released
    by commit/rollback. A concurrent deletion can only reduce storage.
    """
    if new_chunks < 1:
        raise ValueError("Expected non-empty chunks")
    if lock:
        key = int.from_bytes(hashlib.sha256(("knowvia-storage:" + user_sub).encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
    docs, chunks = storage_counts(db, user_sub)
    if docs >= MAX_DOCUMENTS or chunks + new_chunks > MAX_CHUNKS:
        raise HTTPException(status_code=409, detail="Workspace storage quota reached. Delete an indexed document before uploading more.")


def get_usage(user_sub: str) -> dict:
    subject = subject_for(user_sub)
    try:
        with engine.connect() as conn:
            now = db_clock(conn)
            # Only own user counters plus the one global AI budget availability
            # boolean. Never disclose other users or aggregate service counts.
            rows = conn.execute(text("""
                SELECT subject, bucket, window_start, used FROM knowvia_usage_counters
                WHERE (subject = :subject OR (subject = :global_subject AND bucket = 'global_llm_day'))
                  AND expires_at > :now
                  AND window_start >= :oldest
            """), {"subject": subject, "global_subject": GLOBAL_SUBJECT, "now": now, "oldest": now - DAY}).all()
            docs, chunks = storage_counts(conn, user_sub)
        counts = {(row.subject, row.bucket, row.window_start): row.used for row in rows}
        def used(rule: Rule, scope: str):
            return counts.get((scope, rule.bucket, window_start(now, rule.window_seconds)), 0)
        user_rules = [rule for rule in RULES.values() if not rule.global_rule]
        llm = RULES["llm_day"]
        global_llm = RULES["global_llm_day"]
        return {"limits": [usage_row(rule, now, used(rule, subject)) for rule in user_rules],
                "llm_enabled": llm_configured(),
                "llm_budget_available": llm_configured() and used(llm, subject) < llm.limit and used(global_llm, GLOBAL_SUBJECT) < global_llm.limit,
                "answer_max_tokens": ANSWER_MAX_TOKENS,
                "storage": {"documents_used": docs, "documents_limit": MAX_DOCUMENTS, "chunks_used": chunks, "chunks_limit": MAX_CHUNKS},
                "timezone": "UTC"}
    except SQLAlchemyError:
        logger.error("Usage summary unavailable")
        raise HTTPException(status_code=503, detail="Usage information is temporarily unavailable.") from None
