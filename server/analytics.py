import time
import threading
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import Request

from .db import get_connection

logger = logging.getLogger("msut.analytics")

BJ_TZ = timezone(timedelta(hours=8))

# Lightweight in-memory dedup to avoid spamming SQLite when a single page
# fires multiple identical API requests within a short burst window.
_VISIT_CACHE: dict[tuple[str, str], float] = {}
_VISIT_LOCK = threading.Lock()
_VISIT_TTL_SEC = 45.0
_VISIT_CACHE_MAX = 4000


def now_bj() -> datetime:
    return datetime.now(BJ_TZ)


def get_client_ip(request: Request) -> str:
    """Extract real client IP behind Cloudflare / Nginx reverse proxies."""
    for header in ("cf-connecting-ip", "x-real-ip", "x-forwarded-for"):
        val = request.headers.get(header)
        if val:
            ip = val.split(",")[0].strip()
            if ip:
                return ip[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def _normalize_visit_path(path: str) -> str:
    """Group high-cardinality API paths into clean buckets for analytics."""
    p = (path or "/").strip()
    if p.startswith("/api/resources/daily"):
        return "/api/resources/daily"
    if p.startswith("/api/resources"):
        return "/api/resources"
    if p.startswith("/api/skin"):
        return "/api/skin"
    if p.startswith("/api/melsave"):
        return "/api/melsave"
    if p.startswith("/api/watermark"):
        return "/api/watermark"
    if p.startswith("/api/tutorials"):
        return "/api/tutorials"
    if p.startswith("/api/agent"):
        return "/api/agent"
    if p.startswith("/api/lua"):
        return "/api/lua"
    if p.startswith("/api/files"):
        return "/api/files"
    if p.startswith("/api/auth"):
        return "/api/auth"
    return p[:80]


def should_track_visit(method: str, path: str) -> bool:
    if method not in ("GET", "POST"):
        return False
    if not path.startswith("/api/"):
        return False
    # Ignore admin console calls, polling endpoints, health/auth checks
    skip_prefixes = (
        "/api/admin",
        "/api/notifications/unread",
        "/api/auth/me",
        "/api/auth/refresh",
        "/api/private/ping",
        "/api/resources/likes",
    )
    for sp in skip_prefixes:
        if path.startswith(sp):
            return False
    return True


def record_visit(request: Request, user_id: Optional[int] = None) -> None:
    """Record a visit event into visit_logs with lightweight per-(ip, bucket) debounce."""
    path = request.url.path
    if not should_track_visit(request.method, path):
        return

    ip = get_client_ip(request)
    bucket = _normalize_visit_path(path)
    # Never debounce skin conversions so feature usage count is exact
    is_exact_action = path in ("/api/skin/convert", "/api/skin/generate", "/api/melsave/generate", "/api/watermark/check")
    if not is_exact_action:
        now_ts = time.monotonic()
        key = (ip, bucket)
        with _VISIT_LOCK:
            last_ts = _VISIT_CACHE.get(key)
            if last_ts is not None and (now_ts - last_ts) < _VISIT_TTL_SEC:
                return
            if len(_VISIT_CACHE) >= _VISIT_CACHE_MAX:
                cutoff = now_ts - _VISIT_TTL_SEC
                expired = [k for k, v in _VISIT_CACHE.items() if v < cutoff]
                for k in expired:
                    _VISIT_CACHE.pop(k, None)
                if len(_VISIT_CACHE) >= _VISIT_CACHE_MAX:
                    _VISIT_CACHE.clear()
            _VISIT_CACHE[key] = now_ts

    dt = now_bj()
    date_bj = dt.strftime("%Y-%m-%d")
    hour_bj = dt.hour
    created_bj = dt.strftime("%Y-%m-%d %H:%M:%S")
    ua = (request.headers.get("user-agent") or "")[:200]

    conn = None
    try:
        conn = get_connection()
        conn.execute(
            """
            INSERT INTO visit_logs (date_bj, hour_bj, ip, path, user_id, user_agent, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (date_bj, hour_bj, ip, path[:120], user_id, ua, created_bj),
        )
    except Exception as e:
        logger.debug("record_visit skipped: %s", e)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def record_download(
    request: Request,
    *,
    file_id: int,
    resource_id: Optional[int],
    user_id: Optional[int] = None,
) -> None:
    """Record every file download with Beijing date/hour and client IP."""
    ip = get_client_ip(request)
    dt = now_bj()
    date_bj = dt.strftime("%Y-%m-%d")
    hour_bj = dt.hour
    created_bj = dt.strftime("%Y-%m-%d %H:%M:%S")
    ua = (request.headers.get("user-agent") or "")[:200]

    conn = None
    try:
        conn = get_connection()
        conn.execute(
            """
            INSERT INTO download_logs (date_bj, hour_bj, file_id, resource_id, user_id, ip, user_agent, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (date_bj, hour_bj, file_id, resource_id, user_id, ip, ua, created_bj),
        )
    except Exception as e:
        logger.debug("record_download skipped: %s", e)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
