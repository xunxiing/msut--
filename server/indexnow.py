import json
import logging
import os
import secrets
import threading
import urllib.error
import urllib.request
from typing import Any

from .db import DB_FILE, get_connection

logger = logging.getLogger("msut.indexnow")

INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
SITE_HOST = "web.msut.top"
SITE_ORIGIN = f"https://{SITE_HOST}"
_KEY_LOCK = threading.Lock()
_CACHED_KEY: str = ""


def get_indexnow_key() -> str:
    """Return INDEXNOW_KEY from env, or auto-generate and persist one under DATA_DIR."""
    global _CACHED_KEY
    env_key = os.getenv("INDEXNOW_KEY", "").strip()
    if env_key:
        return env_key
    if _CACHED_KEY:
        return _CACHED_KEY
    with _KEY_LOCK:
        if _CACHED_KEY:
            return _CACHED_KEY
        key_file = DB_FILE.parent / "indexnow_key.txt"
        try:
            if key_file.exists():
                saved = key_file.read_text(encoding="utf-8").strip()
                if len(saved) >= 8:
                    _CACHED_KEY = saved
                    return _CACHED_KEY
            new_key = secrets.token_hex(16)
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.write_text(new_key, encoding="utf-8")
            _CACHED_KEY = new_key
            return _CACHED_KEY
        except Exception as e:
            logger.warning("Failed to persist indexnow key file: %s", e)
            _CACHED_KEY = secrets.token_hex(16)
            return _CACHED_KEY


def get_key_location() -> str:
    return f"{SITE_ORIGIN}/{get_indexnow_key()}.txt"


def collect_all_site_urls() -> list[str]:
    """Collect core pages, all resource share URLs, and all tutorial URLs (max 10,000)."""
    urls: list[str] = [
        f"{SITE_ORIGIN}/",
        f"{SITE_ORIGIN}/resources",
        f"{SITE_ORIGIN}/daily",
        f"{SITE_ORIGIN}/skin",
        f"{SITE_ORIGIN}/tutorials",
        f"{SITE_ORIGIN}/tutorials/library",
        f"{SITE_ORIGIN}/dsl",
        f"{SITE_ORIGIN}/watermark",
        f"{SITE_ORIGIN}/about",
    ]
    conn = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        for row in cur.execute("SELECT slug FROM resources ORDER BY id DESC LIMIT 9000").fetchall():
            if row["slug"]:
                urls.append(f"{SITE_ORIGIN}/share/{row['slug']}")
        for row in cur.execute("SELECT slug FROM tutorials ORDER BY id DESC LIMIT 900").fetchall():
            if row["slug"]:
                urls.append(f"{SITE_ORIGIN}/tutorials/{row['slug']}")
    except Exception as e:
        logger.warning("indexnow collect urls failed: %s", e)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    # Deduplicate preserving order
    seen: set[str] = set()
    deduped: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            deduped.append(u)
    return deduped[:10000]


def submit_indexnow_urls(urls: list[str]) -> dict[str, Any]:
    """Synchronously submit a batch of URLs to Bing/IndexNow."""
    clean_urls = [u.strip() for u in urls if u and u.strip().startswith("http")]
    if not clean_urls:
        return {"ok": False, "statusCode": 0, "submittedCount": 0, "error": "没有可推送的 URL"}

    key = get_indexnow_key()
    key_location = get_key_location()
    payload = {
        "host": SITE_HOST,
        "key": key,
        "keyLocation": key_location,
        "urlList": clean_urls[:10000],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        INDEXNOW_ENDPOINT,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = getattr(resp, "status", 200)
            logger.info("IndexNow submitted %d URLs -> HTTP %s", len(clean_urls), status)
            return {
                "ok": status in (200, 202),
                "statusCode": status,
                "submittedCount": len(clean_urls),
                "keyLocation": key_location,
                "message": f"已成功向 Bing / IndexNow 推送 {len(clean_urls)} 条 URL（HTTP {status}）",
            }
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        logger.warning("IndexNow HTTP error %s: %s", e.code, body)
        return {
            "ok": False,
            "statusCode": e.code,
            "submittedCount": len(clean_urls),
            "keyLocation": key_location,
            "error": f"IndexNow 返回 HTTP {e.code}：{body or '请确保线上已部署最新代码使 key 文件可访问'}",
        }
    except Exception as e:
        logger.warning("IndexNow submit failed: %s", e)
        return {
            "ok": False,
            "statusCode": 0,
            "submittedCount": len(clean_urls),
            "keyLocation": key_location,
            "error": f"推送失败：{e}",
        }


def submit_indexnow_async(urls: list[str]) -> None:
    """Fire-and-forget background submission to IndexNow (non-blocking)."""
    if not urls:
        return
    # Skip auto-push during local dev if explicitly disabled
    if os.getenv("INDEXNOW_DISABLE", "").lower() in ("1", "true", "yes"):
        return

    def _worker() -> None:
        try:
            submit_indexnow_urls(urls)
        except Exception:
            pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
