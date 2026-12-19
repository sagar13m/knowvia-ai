"""Fixed-window limits shared by API and billing-attempt admission."""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import os

MINUTE = 60
DAY = 86400
GLOBAL_SUBJECT = "global"


@dataclass(frozen=True)
class Rule:
    bucket: str
    limit: int
    window_seconds: int
    label: str
    global_rule: bool = False


def int_env(name: str, default: int, minimum: int = 1, maximum: int = 100000) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise RuntimeError(f"{name} must be an integer") from None
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name, "true" if default else "false").strip().lower()
    if value in {"true", "1", "yes"}:
        return True
    if value in {"false", "0", "no"}:
        return False
    raise RuntimeError(f"{name} must be true or false")


def subject_for(user_sub: str) -> str:
    # Scope counters to the verified Cognito sub, not an email, header or IP.
    return "user:" + hashlib.sha256(user_sub.encode("utf-8")).hexdigest()


def window_start(epoch_seconds: int, window_seconds: int) -> int:
    if window_seconds <= 0:
        raise ValueError("window must be positive")
    return epoch_seconds - epoch_seconds % window_seconds


def reset_at(epoch_seconds: int, window_seconds: int) -> str:
    return datetime.fromtimestamp(window_start(epoch_seconds, window_seconds) + window_seconds, timezone.utc).isoformat()


def quota_rules() -> dict[str, Rule]:
    specs = [
        ("requests_minute", "KNOWVIA_REQUESTS_PER_MINUTE", 60, MINUTE, "API requests", False, 1),
        ("asks_minute", "KNOWVIA_ASKS_PER_MINUTE", 8, MINUTE, "Questions", False, 1),
        ("asks_day", "KNOWVIA_ASKS_PER_DAY", 40, DAY, "Questions", False, 1),
        ("uploads_minute", "KNOWVIA_UPLOADS_PER_MINUTE", 3, MINUTE, "Upload attempts", False, 1),
        ("uploads_day", "KNOWVIA_UPLOADS_PER_DAY", 10, DAY, "Upload attempts", False, 1),
        ("llm_day", "KNOWVIA_LLM_CALLS_PER_USER_DAY", 60, DAY, "AI call attempts", False, 0),
        ("global_asks_minute", "KNOWVIA_GLOBAL_ASKS_PER_MINUTE", 30, MINUTE, "Service question capacity", True, 1),
        ("global_uploads_minute", "KNOWVIA_GLOBAL_UPLOADS_PER_MINUTE", 10, MINUTE, "Service upload capacity", True, 1),
        ("global_llm_day", "KNOWVIA_GLOBAL_LLM_CALLS_PER_DAY", 200, DAY, "Service AI capacity", True, 0),
    ]
    return {key: Rule(key, int_env(name, default, minimum), seconds, label, global_rule)
            for key, name, default, seconds, label, global_rule, minimum in specs}


def request_buckets(operation: str) -> tuple[str, ...]:
    base = ("requests_minute",)
    if operation == "ask":
        return base + ("asks_minute", "asks_day", "global_asks_minute")
    if operation == "upload":
        return base + ("uploads_minute", "uploads_day", "global_uploads_minute")
    if operation == "general":
        return base
    raise ValueError("Unknown quota operation")


def usage_row(rule: Rule, now: int, used: int) -> dict:
    return {"key": rule.bucket, "label": rule.label, "limit": rule.limit, "used": used,
            "remaining": max(0, rule.limit - used), "reset_at": reset_at(now, rule.window_seconds)}
