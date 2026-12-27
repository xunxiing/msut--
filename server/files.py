import os
import re
import json
import shutil
import tempfile
import logging
from pathlib import Path
from typing import List, Optional, Tuple, Dict, Any
import math
import hashlib
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile, Body
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .auth import get_current_user
from .db import get_connection
from .utils import nanoid, now_ms, slugify_str, parse_bool
from .llm2 import tags_from_json
from .label.watermark_indexer import (
    extract_sequence_from_melsave,
    canonicalize,
    fnv1a64,
)
from .notifications import create_notification
from . import storage as r2


router = APIRouter()
logger = logging.getLogger("msut.files")

PUBLIC_BASE = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:5173")

# Keep for backward compat (temp file staging during uploads)
UPLOAD_DIR = Path(__file__).resolve().parent / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

TEMP_DIR = Path(tempfile.gettempdir()) / "msut_uploads"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB


def _share_url(slug: str) -> str:
    return f"{PUBLIC_BASE}/share/{slug}"


def _safe_ascii_filename(filename: str) -> str:
    if not filename:
        return "file"
    p = Path(filename)
    ext = "".join(p.suffixes)
    stem = p.name[: -len(ext)] if ext else p.name
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_")
    if not safe_stem:
        safe_stem = "file"
    return f"{safe_stem}{ext}" if ext else safe_stem


def _u64_to_i64(u: int) -> int:
    """Map an unsigned 64-bit int to SQLite-compatible signed 64-bit range.
    Keeps two's complement representation so equality works on both sides.
    """
    u &= 0xFFFFFFFFFFFFFFFF
    return u - (1 << 64) if (u & (1 << 63)) else u


def _is_image_file(mime: Optional[str], name: Optional[str]) -> bool:
    """
    判定一个文件是否为图片文件（用于封面/展示图）：
    - MIME 以 image/ 开头，或
    - 文件名后缀为常见图片扩展名
    """
    mime_lc = (mime or "").lower()
    name_lc = (name or "").lower()
    if mime_lc.startswith("image/"):
        return True
    for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"):
        if name_lc.endswith(ext):
            return True
    return False


def _require_user_id(request: Request) -> Optional[int]:
    payload = get_current_user(request)
    if not payload:
        return None
    try:
        return int(payload["uid"])  # type: ignore[index]
    except Exception:
        return None


def _require_owner(
    request: Request, resource_id: int
) -> Tuple[Optional[int], Optional[str]]:
    """
    Ensure the current user is the owner of the given resource.
    Returns (user_id, error_message). When error_message is None, the check passed.
    """
    uid = _require_user_id(request)
    if uid is None:
        return None, "未登录"
    conn = get_connection()
    cur = conn.cursor()
    r = cur.execute(
        "SELECT id, created_by FROM resources WHERE id = ?", (resource_id,)
    ).fetchone()
    if not r:
        return uid, "资源不存在"
    if int(r["created_by"] or 0) != uid:
        return uid, "无法操作其他用户的资源"
    return uid, None


def _insert_resource_file(
    cur,
    resourceId: int,
    original_name: str,
    mime: Optional[str],
    r2_key: str,
    url_path: str,
    file_size: int,
    temp_path: Path,
    do_wm: bool,
) -> Tuple[int, bool]:
    """INSERT a resource_files row and run watermark extraction.

    Returns (file_id, is_image). Never raises for watermark failures —
    only for the INSERT itself.
    """
    info = cur.execute(
        """
        INSERT INTO resource_files (resource_id, original_name, stored_name, mime, size, url_path)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (resourceId, original_name, r2_key, mime, file_size, url_path),
    )
    file_id = int(info.lastrowid)
    is_image = _is_image_file(mime, original_name)
    try:
        suffix = Path(original_name or r2_key).suffix.lower()
        if do_wm and suffix in {".melsave", ".zip"}:
            logger.info(
                "wm: extracting fileId=%s name=%s suffix=%s",
                file_id,
                original_name or r2_key,
                suffix,
            )
            raw_seq, embedded = extract_sequence_from_melsave(str(temp_path))
            seq_canon = canonicalize([str(x) for x in raw_seq])
            wm_u64 = int(fnv1a64(seq_canon))
            wm_i64 = _u64_to_i64(wm_u64)
            emb_i64 = (
                _u64_to_i64(int(embedded)) if embedded is not None else None
            )
            cur.execute(
                """
                INSERT OR REPLACE INTO file_watermarks (file_id, watermark_u64, seq_len, embedded_watermark)
                VALUES (?, ?, ?, ?)
                """,
                (file_id, wm_i64, int(len(seq_canon)), emb_i64),
            )
            logger.info(
                "wm: saved fileId=%s watermark_u64=%s watermark_i64=%s length=%s embedded=%s embedded_i64=%s",
                file_id,
                wm_u64,
                wm_i64,
                int(len(seq_canon)),
                embedded if embedded is not None else None,
                emb_i64,
            )
        else:
            logger.info(
                "wm: skipped (saveWatermark=%s suffix=%s) fileId=%s",
                do_wm,
                suffix,
                file_id,
            )
    except Exception as ex:
        # Do not fail the whole upload if watermark extraction fails
        try:
            logger.exception(
                "wm: extract failed fileId=%s error=%s", file_id, ex
            )
        except Exception:
            pass
    return file_id, is_image


def _auto_set_cover_if_needed(cur, resourceId: int, first_image_id: int) -> None:
    """Set the cover to the first uploaded image if the resource has no cover."""
    current_cover = cur.execute(
        "SELECT cover_file_id FROM resources WHERE id = ?", (resourceId,)
    ).fetchone()
    if current_cover and current_cover["cover_file_id"] is None:
        cur.execute(
            "UPDATE resources SET cover_file_id = ? WHERE id = ?",
            (first_image_id, resourceId),
        )
        logger.info(
            "Auto-set cover for resource %s to file %s", resourceId, first_image_id
        )


def _classify_resource_task(rid: int, title: str, description: str) -> None:
    """Background LLM auto-tagging (runs in a worker thread).

    Only fills tags when the resource has none, so it never clobbers
    tags the user persisted via POST /api/resources/:id/classify.
    """
    try:
        from .llm2 import classify_resource, tags_to_json

        new_tags = classify_resource(title, description)
        if new_tags:
            conn = get_connection()
            try:
                cur = conn.execute(
                    "UPDATE resources SET tags = ? WHERE id = ? "
                    "AND (tags IS NULL OR tags = '' OR tags = '[]')",
                    (tags_to_json(new_tags), rid),
                )
                conn.commit()
                if cur.rowcount:
                    logger.info("background classify: rid=%s tags=%s", rid, new_tags)
            finally:
                conn.close()
    except Exception:
        logger.exception("background classify failed: rid=%s", rid)


@router.post("/api/resources")
async def create_resource(
    request: Request,
    background_tasks: BackgroundTasks,
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    usage: Optional[str] = Form(None),
):
    # Accept both JSON and form payloads for compatibility
    if title is None:
        try:
            data = await request.json()
        except Exception:
            data = {}
        if isinstance(data, dict):
            title = data.get("title")
            description = data.get("description")
            usage = data.get("usage")
    if not title or not isinstance(title, str):
        return JSONResponse(status_code=400, content={"error": "标题必填"})
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    base = slugify_str(title) or f"res-{nanoid()}"
    slug = base
    conn = get_connection()
    cur = conn.cursor()
    i = 1
    while cur.execute("SELECT 1 FROM resources WHERE slug = ?", (slug,)).fetchone():
        slug = f"{base}-{i}"
        i += 1
    info = cur.execute(
        "INSERT INTO resources (slug, title, description, usage, created_by) VALUES (?, ?, ?, ?, ?)",
        (slug, title, description or "", usage or "", uid),
    )
    conn.commit()
    conn.close()
    rid = int(info.lastrowid)
    # LLM auto-tagging runs in the background so the create response
    # (and the whole event loop) is not blocked by the slow LLM call.
    background_tasks.add_task(_classify_resource_task, rid, title, description or "")
    # Immediately notify Bing / IndexNow about the newly published resource
    try:
        from .indexnow import submit_indexnow_async
        submit_indexnow_async([
            f"https://web.msut.top/share/{slug}",
            "https://web.msut.top/resources",
            "https://web.msut.top/daily",
        ])
    except Exception:
        pass
    return {
        "id": rid,
        "slug": slug,
        "title": title,
        "description": description or "",
        "usage": usage or "",
        "tags": [],
        "shareUrl": _share_url(slug),
    }


async def _save_upload_to_r2(
    request: Request, file: UploadFile
) -> Optional[Tuple[str, str, int, Path]]:
    """Save an uploaded file to a temp path, upload to R2, and return
    (r2_key, url_path, size, temp_path) on success, or None on failure.
    The temp file is kept for optional watermark extraction and cleaned up by caller.
    Aborts and cleans up if client disconnects or file exceeds MAX_FILE_SIZE.
    """
    ext = Path(file.filename or "").suffix
    stored_name = f"{now_ms()}-{nanoid()}{ext}"
    r2_key = f"uploads/{stored_name}"
    temp_path = TEMP_DIR / stored_name
    size = 0
    try:
        with temp_path.open("wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    logger.warning(
                        "upload aborted: file=%s size>=%s exceeds MAX_FILE_SIZE",
                        file.filename,
                        size,
                    )
                    try:
                        f.flush()
                    except Exception:
                        pass
                    try:
                        f.close()
                    except Exception:
                        pass
                    temp_path.unlink(missing_ok=True)
                    return None
                try:
                    if await request.is_disconnected():
                        logger.warning(
                            "upload aborted: client disconnected while streaming file=%s at size=%s",
                            file.filename,
                            size,
                        )
                        try:
                            f.flush()
                        except Exception:
                            pass
                        try:
                            f.close()
                        except Exception:
                            pass
                        temp_path.unlink(missing_ok=True)
                        return None
                except Exception:
                    pass
        try:
            if await request.is_disconnected():
                logger.warning(
                    "upload aborted: client disconnected before R2 push file=%s size=%s",
                    file.filename,
                    size,
                )
                temp_path.unlink(missing_ok=True)
                return None
        except Exception:
            pass
        # Upload to R2 (retry once — cross-border pushes can fail transiently)
        content_type = file.content_type or ""
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            try:
                r2.upload_file(r2_key, temp_path, content_type)
                last_exc = None
                break
            except Exception as ex:
                last_exc = ex
                logger.warning(
                    "R2 upload attempt %s failed: file=%s size=%s error=%s",
                    attempt + 1,
                    file.filename,
                    size,
                    ex,
                )
        if last_exc is not None:
            logger.error(
                "R2 upload finally failed: file=%s size=%s", file.filename, size
            )
            temp_path.unlink(missing_ok=True)
            return None
        url_path = r2.build_public_url(r2_key)
        return (r2_key, url_path, size, temp_path)
    except Exception as ex:
        logger.exception("save_upload_to_r2 failed: file=%s error=%s", file.filename, ex)
        try:
            temp_path.unlink(missing_ok=True)
        except Exception:
            pass
        return None
    finally:
        try:
            await file.close()
        except Exception:
            pass


@router.post("/api/files/upload")
async def upload_to_resource(
    request: Request,
    resourceId: int = Form(...),
    files: List[UploadFile] = File(default=[]),
    saveWatermark: Optional[str] = Form(None),
):
    # Debug logging for watermark persistence path
    try:
        import logging as _logging

        _logging.getLogger("msut.files").info(
            "upload_to_resource: resourceId=%s saveWatermark_raw=%s files_count=%s",
            resourceId,
            saveWatermark,
            len(files or []),
        )
    except Exception:
        pass
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    res = cur.execute(
        "SELECT id, created_by FROM resources WHERE id = ?", (resourceId,)
    ).fetchone()
    if not res:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    if int(res["created_by"] or 0) != uid:
        return JSONResponse(
            status_code=403, content={"error": "无法操作其他用户的资源"}
        )
    if not files:
        return JSONResponse(status_code=400, content={"error": "没有文件"})
    saved = []
    do_wm = parse_bool(saveWatermark, False)
    # 使用 autocommit，每条语句独立事务，避免长时间持有写锁
    created_r2_keys: List[str] = []
    created_temp_paths: List[Path] = []
    first_uploaded_image_id: Optional[int] = None
    try:
        for uf in files[:10]:
            result = await _save_upload_to_r2(request, uf)
            if result is None:
                raise RuntimeError("upload_failed")
            r2_key, url_path, file_size, temp_path = result
            created_r2_keys.append(r2_key)
            created_temp_paths.append(temp_path)
            file_id, is_image = _insert_resource_file(
                cur,
                resourceId,
                uf.filename or r2_key,
                uf.content_type or None,
                r2_key,
                url_path,
                file_size,
                temp_path,
                do_wm,
            )
            if is_image and first_uploaded_image_id is None:
                first_uploaded_image_id = file_id
            saved.append(
                {
                    "id": file_id,
                    "originalName": uf.filename or r2_key,
                    "size": file_size,
                    "mime": uf.content_type or None,
                    "urlPath": url_path,
                }
            )
        # After all files are uploaded, set the cover if it's the first image and no cover exists
        if first_uploaded_image_id is not None:
            current_cover = cur.execute(
                "SELECT cover_file_id FROM resources WHERE id = ?", (resourceId,)
            ).fetchone()
            if current_cover and current_cover["cover_file_id"] is None:
                cur.execute(
                    "UPDATE resources SET cover_file_id = ? WHERE id = ?",
                    (first_uploaded_image_id, resourceId),
                )
                logger.info(
                    "Auto-set cover for resource %s to file %s",
                    resourceId,
                    first_uploaded_image_id,
                )

        conn.commit()
    except Exception as up_ex:
        # Roll back DB and delete any R2 objects uploaded during this request
        logger.exception(
            "upload_to_resource failed: resourceId=%s files_count=%s saved_count=%s error=%s",
            resourceId,
            len(files or []),
            len(saved),
            up_ex,
        )
        try:
            conn.rollback()
        except Exception:
            pass
        for key in created_r2_keys:
            try:
                r2.delete_object(key)
            except Exception:
                pass
        return JSONResponse(status_code=400, content={"error": "上传失败"})
    finally:
        for p in created_temp_paths:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
    return {"ok": True, "files": saved}


@router.post("/api/resources/{rid}/images/upload")
async def upload_resource_images(
    request: Request,
    rid: int,
    files: List[UploadFile] = File(default=[]),
):
    """
    为指定资源上传图片文件（封面 / 展示图）。
    - 仅资源创建者可用
    - 仅允许图片类型，最多 10 个，单文件 50MB
    - 文件仍然写入 resource_files 表，后续可通过 /api/resources/{rid}/images 查询
    - 如果资源尚无封面，则自动将第一张上传的图片设为封面
    """
    uid, err = _require_owner(request, rid)
    if err is not None:
        if uid is None:
            return JSONResponse(status_code=401, content={"error": err})
        # 对于不存在或无权限统一返回 403，错误文案仍然由 err 提示
        return JSONResponse(status_code=403, content={"error": err})
    if not files:
        return JSONResponse(status_code=400, content={"error": "没有文件"})
    # 先整体校验类型，避免部分文件已落库又整体报错
    for uf in files[:10]:
        if not _is_image_file(uf.content_type, uf.filename or ""):
            return JSONResponse(status_code=400, content={"error": "仅支持图片文件"})
    conn = get_connection()
    cur = conn.cursor()
    saved = []
    created_r2_keys: List[str] = []
    created_temp_paths: List[Path] = []
    first_uploaded_image_id: Optional[int] = None
    try:
        for uf in files[:10]:
            result = await _save_upload_to_r2(request, uf)
            if result is None:
                raise RuntimeError("upload_failed")
            r2_key, url_path, file_size, temp_path = result
            created_r2_keys.append(r2_key)
            created_temp_paths.append(temp_path)
            info = cur.execute(
                """
                INSERT INTO resource_files (resource_id, original_name, stored_name, mime, size, url_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    uf.filename or r2_key,
                    r2_key,
                    uf.content_type or None,
                    file_size,
                    url_path,
                ),
            )
            file_id = int(info.lastrowid)
            if first_uploaded_image_id is None:
                first_uploaded_image_id = file_id
            saved.append(
                {
                    "id": file_id,
                    "original_name": uf.filename or r2_key,
                    "stored_name": r2_key,
                    "size": file_size,
                    "mime": uf.content_type or None,
                    "url_path": url_path,
                }
            )
        # After all files are uploaded, set the cover if it's the first image and no cover exists
        if first_uploaded_image_id is not None:
            current_cover = cur.execute(
                "SELECT cover_file_id FROM resources WHERE id = ?", (rid,)
            ).fetchone()
            if current_cover and current_cover["cover_file_id"] is None:
                cur.execute(
                    "UPDATE resources SET cover_file_id = ? WHERE id = ?",
                    (first_uploaded_image_id, rid),
                )
                logger.info(
                    "Auto-set cover for resource %s to file %s",
                    rid,
                    first_uploaded_image_id,
                )

        conn.commit()
    except Exception as img_up_ex:
        logger.exception(
            "upload_resource_images failed: rid=%s files_count=%s saved_count=%s error=%s",
            rid,
            len(files or []),
            len(saved),
            img_up_ex,
        )
        try:
            conn.rollback()
        except Exception:
            pass
        for key in created_r2_keys:
            try:
                r2.delete_object(key)
            except Exception:
                pass
        return JSONResponse(status_code=400, content={"error": "上传失败"})
    finally:
        for p in created_temp_paths:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
    return {"ok": True, "files": saved}


# ===================== Chunked / resumable uploads =====================
# Upload sessions live on local disk: manifest.json + <index>.part files.
# Sessions expire after 24h; a client can resume by re-initializing with the
# same resumeKey — already-received chunks are skipped.
SESSIONS_DIR = TEMP_DIR / "upload_sessions"
MAX_SESSION_AGE_MS = 24 * 3600 * 1000
MAX_ACTIVE_SESSIONS_PER_USER = 5
CHUNK_SIZE = 4 * 1024 * 1024  # 4MB per chunk request


def _session_dir(upload_id: str) -> Path:
    return SESSIONS_DIR / upload_id


def _read_manifest(sess_dir: Path) -> Optional[dict]:
    try:
        return json.loads((sess_dir / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_manifest(sess_dir: Path, manifest: dict) -> None:
    tmp = sess_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    tmp.replace(sess_dir / "manifest.json")


def _sweep_expired_sessions(now: Optional[int] = None) -> None:
    """Delete expired/invalid session dirs. Returns active manifests by user."""
    now = now if now is not None else now_ms()
    try:
        entries = list(SESSIONS_DIR.iterdir())
    except Exception:
        return
    for d in entries:
        if not d.is_dir():
            continue
        m = _read_manifest(d)
        expired = (
            m is None
            or m.get("completed")
            or int(m.get("created_at") or 0) < now - MAX_SESSION_AGE_MS
        )
        if expired:
            shutil.rmtree(d, ignore_errors=True)


def _load_user_session(upload_id: str, uid: int) -> Tuple[dict, Path]:
    """Load a session owned by uid.

    Returns (manifest, dir). Raises ValueError with a user-facing message
    when the session is missing / expired / owned by someone else.
    """
    if not upload_id or len(upload_id) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", upload_id):
        raise ValueError("无效的上传会话")
    sess_dir = _session_dir(upload_id)
    m = _read_manifest(sess_dir)
    if m is None:
        raise ValueError("上传会话不存在或已过期")
    if int(m.get("user_id") or 0) != uid:
        raise ValueError("无法操作其他用户的上传会话")
    return m, sess_dir


@router.post("/api/uploads/init")
async def uploads_init(request: Request):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "请求格式错误"})
    try:
        resource_id = int(body.get("resourceId") or 0)
        size = int(body.get("size") or 0)
    except Exception:
        return JSONResponse(status_code=400, content={"error": "参数错误"})
    filename = str(body.get("filename") or "").strip()[:255]
    mime = str(body.get("mime") or "") or None
    save_watermark = parse_bool(body.get("saveWatermark"), False)
    resume_key = str(body.get("resumeKey") or "")[:200]

    ouid, err = _require_owner(request, resource_id)
    if err is not None:
        if ouid is None:
            return JSONResponse(status_code=401, content={"error": err})
        return JSONResponse(status_code=403, content={"error": err})
    if not filename:
        return JSONResponse(status_code=400, content={"error": "文件名不能为空"})
    if size <= 0 or size > MAX_FILE_SIZE:
        return JSONResponse(
            status_code=400, content={"error": "文件大小超出限制（最大 50MB）"}
        )

    _sweep_expired_sessions()

    # Resume: reuse an in-flight session for the same file of this user
    if resume_key:
        try:
            for d in SESSIONS_DIR.iterdir():
                if not d.is_dir():
                    continue
                m = _read_manifest(d)
                if not m or m.get("completed"):
                    continue
                if (
                    int(m.get("user_id") or 0) == uid
                    and m.get("resume_key") == resume_key
                    and int(m.get("resource_id") or 0) == resource_id
                    and int(m.get("size") or -1) == size
                    and m.get("filename") == filename
                ):
                    return {
                        "uploadId": m["upload_id"],
                        "chunkSize": int(m["chunk_size"]),
                        "chunkCount": int(m["chunk_count"]),
                        "received": sorted(int(i) for i in m.get("received") or []),
                    }
        except Exception:
            pass

    # Cap active sessions per user to bound disk usage
    active = 0
    try:
        for d in SESSIONS_DIR.iterdir():
            if not d.is_dir():
                continue
            m = _read_manifest(d)
            if m and not m.get("completed") and int(m.get("user_id") or 0) == uid:
                active += 1
    except Exception:
        active = 0
    if active >= MAX_ACTIVE_SESSIONS_PER_USER:
        return JSONResponse(
            status_code=400, content={"error": "同时进行的上传会话过多，请稍后再试"}
        )

    upload_id = nanoid()
    chunk_count = max(1, (size + CHUNK_SIZE - 1) // CHUNK_SIZE)
    sess_dir = _session_dir(upload_id)
    sess_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "upload_id": upload_id,
        "user_id": uid,
        "resource_id": resource_id,
        "filename": filename,
        "mime": mime,
        "size": size,
        "chunk_size": CHUNK_SIZE,
        "chunk_count": chunk_count,
        "received": [],
        "save_watermark": bool(save_watermark),
        "resume_key": resume_key,
        "created_at": now_ms(),
        "completed": False,
    }
    _write_manifest(sess_dir, manifest)
    logger.info(
        "uploads_init: uploadId=%s uid=%s resourceId=%s file=%s size=%s chunks=%s wm=%s resume=%s",
        upload_id, uid, resource_id, filename, size, chunk_count, save_watermark, bool(resume_key),
    )
    return {
        "uploadId": upload_id,
        "chunkSize": CHUNK_SIZE,
        "chunkCount": chunk_count,
        "received": [],
    }


@router.post("/api/uploads/{upload_id}/chunk")
async def uploads_chunk(request: Request, upload_id: str, index: int = Query(0)):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    try:
        m, sess_dir = _load_user_session(upload_id, uid)
    except ValueError as ve:
        msg = str(ve)
        status = 404 if "不存在" in msg else 403
        return JSONResponse(status_code=status, content={"error": msg})
    try:
        index = int(index)
    except Exception:
        return JSONResponse(status_code=400, content={"error": "分块序号无效"})
    chunk_count = int(m["chunk_count"])
    chunk_size = int(m["chunk_size"])
    size = int(m["size"])
    if index < 0 or index >= chunk_count:
        return JSONResponse(status_code=400, content={"error": "分块序号超出范围"})
    if m.get("completed"):
        return JSONResponse(status_code=400, content={"error": "上传会话已完成"})
    expected = min(chunk_size, size - index * chunk_size)
    try:
        declared = int(request.headers.get("content-length") or 0)
    except Exception:
        declared = 0
    if declared and declared != expected:
        return JSONResponse(
            status_code=400,
            content={"error": f"分块大小不正确（应为 {expected} 字节）"},
        )
    try:
        body = await request.body()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "分块读取失败"})
    if len(body) != expected:
        return JSONResponse(
            status_code=400,
            content={"error": f"分块大小不正确（收到 {len(body)}，应为 {expected}）"},
        )
    part_path = sess_dir / f"{index}.part"
    tmp_part = sess_dir / f"{index}.part.tmp"
    tmp_part.write_bytes(body)
    tmp_part.replace(part_path)
    received = set(int(i) for i in m.get("received") or [])
    received.add(index)
    m["received"] = sorted(received)
    _write_manifest(sess_dir, m)
    return {"received": m["received"]}


@router.post("/api/uploads/{upload_id}/complete")
async def uploads_complete(request: Request, upload_id: str):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    try:
        m, sess_dir = _load_user_session(upload_id, uid)
    except ValueError as ve:
        msg = str(ve)
        status = 404 if "不存在" in msg else 403
        return JSONResponse(status_code=status, content={"error": msg})
    if m.get("completed"):
        return JSONResponse(status_code=400, content={"error": "上传会话已完成"})
    resource_id = int(m["resource_id"])
    filename = str(m.get("filename") or "")
    mime = m.get("mime") or None
    size = int(m["size"])
    chunk_size = int(m["chunk_size"])
    chunk_count = int(m["chunk_count"])
    received = set(int(i) for i in m.get("received") or [])
    do_wm = bool(m.get("save_watermark"))
    if len(received) < chunk_count:
        missing = [i for i in range(chunk_count) if i not in received]
        return JSONResponse(
            status_code=400,
            content={
                "error": f"还有 {len(missing)} 个分块未上传（缺少：{missing[:8]}...）"
                if len(missing) > 8
                else f"还有 {len(missing)} 个分块未上传（缺少：{missing}）"
            },
        )

    ext = Path(filename).suffix
    stored_name = f"{now_ms()}-{nanoid()}{ext}"
    r2_key = f"uploads/{stored_name}"
    assembled = TEMP_DIR / stored_name
    conn = get_connection()
    cur = conn.cursor()
    pushed_r2_key: Optional[str] = None
    try:
        # Assemble chunks in order
        total = 0
        with assembled.open("wb") as out:
            for i in range(chunk_count):
                part = sess_dir / f"{i}.part"
                data = part.read_bytes()
                out.write(data)
                total += len(data)
        if total != size:
            raise RuntimeError(f"assembled size mismatch: {total} != {size}")

        # Push to R2 (retry once — cross-border pushes can fail transiently)
        content_type = mime or "application/octet-stream"
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            try:
                r2.upload_file(r2_key, assembled, content_type)
                last_exc = None
                break
            except Exception as ex:
                last_exc = ex
                logger.warning(
                    "chunked complete: R2 attempt %s failed uploadId=%s file=%s error=%s",
                    attempt + 1, upload_id, filename, ex,
                )
        if last_exc is not None:
            raise RuntimeError(f"R2 upload failed: {last_exc}")
        pushed_r2_key = r2_key
        url_path = r2.build_public_url(r2_key)

        file_id, is_image = _insert_resource_file(
            cur, resource_id, filename, mime, r2_key, url_path, size, assembled, do_wm
        )
        if is_image:
            _auto_set_cover_if_needed(cur, resource_id, file_id)
        conn.commit()
        m["completed"] = True
        _write_manifest(sess_dir, m)
        logger.info(
            "chunked complete: uploadId=%s fileId=%s resourceId=%s file=%s size=%s",
            upload_id, file_id, resource_id, filename, size,
        )
        return {
            "ok": True,
            "files": [
                {
                    "id": file_id,
                    "originalName": filename,
                    "size": size,
                    "mime": mime,
                    "urlPath": url_path,
                }
            ],
        }
    except Exception as ex:
        logger.exception(
            "uploads_complete failed: uploadId=%s file=%s size=%s error=%s",
            upload_id, filename, size, ex,
        )
        try:
            conn.rollback()
        except Exception:
            pass
        if pushed_r2_key:
            try:
                r2.delete_object(pushed_r2_key)
            except Exception:
                pass
        return JSONResponse(status_code=400, content={"error": "上传失败"})
    finally:
        try:
            assembled.unlink(missing_ok=True)
        except Exception:
            pass
        shutil.rmtree(sess_dir, ignore_errors=True)


# ================= Presigned direct-to-R2 uploads =================
# Flow: browser asks for a presigned PUT url -> PUTs the file straight to R2
# (single cross-border hop, real progress bar, no tunnel relay) -> then calls
# /commit, where the server verifies the object with head_object and inserts
# the resource_files row. Falls back to the legacy/chunked paths on failure.


@router.post("/api/uploads/presign")
async def uploads_presign(request: Request):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "请先登录"})
    try:
        body = await request.json()
    except Exception:
        body = {}
    filename = str(body.get("filename") or "").strip()
    mime = str(body.get("mime") or "") or "application/octet-stream"
    size = int(body.get("size") or 0)
    if not filename:
        return JSONResponse(status_code=400, content={"error": "文件名不能为空"})
    if size <= 0 or size > MAX_FILE_SIZE:
        return JSONResponse(
            status_code=400, content={"error": "文件大小超出限制（50MB）"}
        )
    ext = Path(filename).suffix.lower() or ""
    stored_name = f"{now_ms()}-{nanoid()}{ext}"
    r2_key = f"uploads/{stored_name}"
    try:
        url = r2.presign_put(r2_key, mime, expires=900)
    except Exception as ex:
        logger.exception("presign failed: name=%s error=%s", filename, ex)
        return JSONResponse(
            status_code=500, content={"error": "获取上传链接失败，请重试"}
        )
    return {
        "key": r2_key,
        "url": url,
        "headers": {
            "Content-Type": mime,
            "Cache-Control": "public, max-age=31536000, immutable",
        },
        "expiresIn": 900,
    }


def _wm_background_task(file_id: int, r2_key: str) -> None:
    """BackgroundTasks job: download an R2 object and backfill its watermark."""
    conn = None
    tmp = None
    try:
        tmp = TEMP_DIR / f"wm_{now_ms()}_{nanoid()}"
        if not r2.download_to_file(r2_key, tmp):
            logger.warning("wm background: download failed fileId=%s", file_id)
            return
        raw_seq, embedded = extract_sequence_from_melsave(str(tmp))
        seq_canon = canonicalize([str(x) for x in raw_seq])
        wm_u64 = int(fnv1a64(seq_canon))
        wm_i64 = _u64_to_i64(wm_u64)
        emb_i64 = _u64_to_i64(int(embedded)) if embedded is not None else None
        conn = get_connection()
        conn.execute(
            """
            INSERT OR REPLACE INTO file_watermarks (file_id, watermark_u64, seq_len, embedded_watermark)
            VALUES (?, ?, ?, ?)
            """,
            (file_id, wm_i64, int(len(seq_canon)), emb_i64),
        )
        conn.commit()
        logger.info(
            "wm background: saved fileId=%s wm=%s len=%s embedded=%s",
            file_id, wm_i64, len(seq_canon), emb_i64,
        )
    except Exception as ex:
        logger.exception("wm background failed: fileId=%s error=%s", file_id, ex)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass


@router.post("/api/uploads/commit")
async def uploads_commit(request: Request, background_tasks: BackgroundTasks):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "请先登录"})
    try:
        body = await request.json()
    except Exception:
        body = {}
    rid = int(body.get("resourceId") or 0)
    uid2, err = _require_owner(request, rid)
    if err is not None:
        if uid2 is None:
            return JSONResponse(status_code=401, content={"error": err})
        return JSONResponse(status_code=403, content={"error": err})
    key = str(body.get("key") or "")
    filename = str(body.get("filename") or "").strip()
    mime = str(body.get("mime") or "") or None
    save_wm = parse_bool(body.get("saveWatermark"), False)
    if not rid or not key or not filename:
        return JSONResponse(status_code=400, content={"error": "参数不完整"})
    if not key.startswith("uploads/") or "/" in key[len("uploads/"):]:
        return JSONResponse(status_code=400, content={"error": "非法的对象路径"})
    stored_name = key[len("uploads/"):]
    # Verify the object actually landed in R2 (and get the real size).
    head = r2.head_object(key)
    if head is None:
        return JSONResponse(
            status_code=400, content={"error": "文件尚未上传完成，请重试"}
        )
    real_size = int(head.get("ContentLength") or 0)
    if real_size <= 0:
        return JSONResponse(status_code=400, content={"error": "上传的文件为空"})
    url_path = r2.build_public_url(key)
    conn = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        file_id, is_image = _insert_resource_file(
            cur,
            rid,
            filename,
            mime,
            key,
            url_path,
            real_size,
            TEMP_DIR / "nonexistent",  # no local temp file for direct uploads
            False,  # watermark handled via background task below
        )
        suffix = Path(filename).suffix.lower()
        if save_wm and suffix in {".melsave", ".zip"}:
            background_tasks.add_task(_wm_background_task, file_id, key)
        if is_image:
            _auto_set_cover_if_needed(cur, rid, file_id)
        conn.commit()
        logger.info(
            "uploads_commit ok: resourceId=%s fileId=%s key=%s size=%s wm=%s",
            rid, file_id, key, real_size, save_wm,
        )
        return {
            "ok": True,
            "files": [
                {
                    "id": file_id,
                    "originalName": filename,
                    "size": real_size,
                    "mime": mime,
                    "urlPath": url_path,
                }
            ],
        }
    except Exception as ex:
        logger.exception(
            "uploads_commit failed: resourceId=%s key=%s error=%s", rid, key, ex
        )
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        return JSONResponse(status_code=400, content={"error": "上传失败"})
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


@router.post("/api/watermark/check")
async def check_watermark(file: UploadFile = File(...)):
    # Accept one .melsave (or .zip) and return computed watermark and DB matches
    try:
        suffix = Path(file.filename or "").suffix.lower()
        try:
            logger.info("wm-check: received name=%s suffix=%s", file.filename, suffix)
        except Exception:
            pass
        if suffix not in {".melsave", ".zip"}:
            return JSONResponse(
                status_code=400, content={"error": "仅支持 .melsave 或 .zip"}
            )
        # Save to a temp file for processing
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)
            tmp_path = Path(tmp.name)
    except Exception:
        try:
            file.file.close()
        except Exception:
            pass
        return JSONResponse(status_code=400, content={"error": "文件读取失败"})
    finally:
        try:
            file.file.close()
        except Exception:
            pass

    try:
        raw_seq, embedded = extract_sequence_from_melsave(str(tmp_path))
        seq_canon = canonicalize([str(x) for x in raw_seq])
        wm_u64 = int(fnv1a64(seq_canon))
        wm_i64 = _u64_to_i64(wm_u64)
        emb_i64 = _u64_to_i64(int(embedded)) if embedded is not None else None
        length = int(len(seq_canon))
        try:
            logger.info(
                "wm-check: computed watermark_u64=%s watermark_i64=%s length=%s embedded=%s embedded_i64=%s",
                wm_u64,
                wm_i64,
                length,
                embedded if embedded is not None else None,
                emb_i64,
            )
        except Exception:
            pass
    except Exception as e:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        return JSONResponse(status_code=400, content={"error": f"提取失败: {e}"})

    # Query DB for matches
    try:
        conn = get_connection()
        cur = conn.cursor()
        rows = cur.execute(
            """
            SELECT rf.id AS file_id, rf.resource_id, rf.original_name, rf.url_path,
                   r.slug AS resource_slug, r.title AS resource_title
            FROM file_watermarks fw
            JOIN resource_files rf ON rf.id = fw.file_id
            LEFT JOIN resources r ON r.id = rf.resource_id
            WHERE fw.watermark_u64 = ?
            ORDER BY rf.id DESC
            """,
            (wm_i64,),
        ).fetchall()
        matches = [
            {
                "fileId": int(r["file_id"]),
                "resourceId": int(r["resource_id"])
                if r["resource_id"] is not None
                else None,
                "resourceSlug": r["resource_slug"],
                "resourceTitle": r["resource_title"],
                "originalName": r["original_name"],
                "urlPath": r["url_path"],
            }
            for r in rows
        ]
        try:
            logger.info(
                "wm-check: matches=%s fileIds=%s",
                len(matches),
                [m.get("fileId") for m in matches],
            )
        except Exception:
            pass
    except Exception:
        matches = []
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass

    return {
        "watermark": wm_u64,
        "length": length,
        "embedded": int(embedded) if embedded is not None else None,
        "matches": matches,
    }


@router.get("/api/my/resources")
def list_my_resources(request: Request):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    resources = cur.execute(
        """
        SELECT id, slug, title, description, usage, created_at, cover_file_id
        FROM resources WHERE created_by = ? ORDER BY id DESC
        """,
        (uid,),
    ).fetchall()
    items = []
    for r in resources:
        files = cur.execute(
            """
            SELECT id, original_name, stored_name, mime, size, url_path, created_at
            FROM resource_files WHERE resource_id = ? ORDER BY id DESC
            """,
            (r["id"],),
        ).fetchall()
        cover_file_id = r["cover_file_id"] if "cover_file_id" in r.keys() else None
        cover_url_path: Optional[str] = None
        if cover_file_id:
            try:
                cover_row = cur.execute(
                    """
                    SELECT url_path FROM resource_files
                    WHERE id = ? AND resource_id = ?
                    """,
                    (cover_file_id, r["id"]),
                ).fetchone()
                if cover_row:
                    cover_url_path = cover_row["url_path"]
            except Exception:
                cover_url_path = None
        files_out = []
        image_files_out = []
        for f in files:
            fd = dict(f)
            if _is_image_file(fd.get("mime"), fd.get("original_name")):
                image_files_out.append(fd)
            else:
                files_out.append(fd)
        items.append(
            {
                "id": int(r["id"]),
                "slug": r["slug"],
                "title": r["title"],
                "description": r["description"],
                "usage": r["usage"],
                "created_at": r["created_at"],
                "files": files_out,
                "imageFiles": image_files_out,
                "coverFileId": int(cover_file_id)
                if cover_file_id is not None
                else None,
                "coverUrlPath": cover_url_path,
                "shareUrl": _share_url(r["slug"]),
            }
        )
    return {"items": items}


@router.get("/api/resources/{rid}/images")
def list_resource_images(request: Request, rid: int):
    """
    列出指定资源下的所有图片文件（封面候选）。
    仅资源创建者可见，用于管理封面与展示图片。
    """
    uid, err = _require_owner(request, rid)
    if err is not None:
        if uid is None:
            return JSONResponse(status_code=401, content={"error": err})
        return JSONResponse(status_code=403, content={"error": err})
    conn = get_connection()
    cur = conn.cursor()
    res = cur.execute(
        "SELECT id, cover_file_id FROM resources WHERE id = ?",
        (rid,),
    ).fetchone()
    if not res:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    cover_file_id = res["cover_file_id"] if "cover_file_id" in res.keys() else None
    rows = cur.execute(
        """
        SELECT id, original_name, stored_name, mime, size, url_path, created_at
        FROM resource_files
        WHERE resource_id = ?
        ORDER BY id DESC
        """,
        (rid,),
    ).fetchall()
    items = []
    for r in rows:
        if not _is_image_file(r["mime"], r["original_name"]):
            continue
        items.append(
            {
                "id": int(r["id"]),
                "original_name": r["original_name"],
                "stored_name": r["stored_name"],
                "size": r["size"],
                "mime": r["mime"],
                "url_path": r["url_path"],
                "created_at": r["created_at"],
            }
        )
    return {
        "items": items,
        "coverFileId": int(cover_file_id) if cover_file_id is not None else None,
    }


@router.patch("/api/resources/{rid}")
async def update_resource(
    request: Request,
    rid: int,
    description: Optional[str] = Form(None),
    usage: Optional[str] = Form(None),
):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    r = cur.execute(
        "SELECT id, slug, created_by FROM resources WHERE id = ?", (rid,)
    ).fetchone()
    if not r:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    if int(r["created_by"] or 0) != uid:
        return JSONResponse(
            status_code=403, content={"error": "无法操作其他用户的资源"}
        )
    # Accept JSON body as well as form fields
    if description is None and usage is None:
        try:
            data = await request.json()
        except Exception:
            data = {}
        if isinstance(data, dict):
            if "description" in data:
                description = data.get("description")
            if "usage" in data:
                usage = data.get("usage")
    updates = []
    params = []
    if isinstance(description, str):
        updates.append("description = ?")
        params.append(description)
    if isinstance(usage, str):
        updates.append("usage = ?")
        params.append(usage)
    if not updates:
        return JSONResponse(status_code=400, content={"error": "没有需要更新的字段"})
    params.append(rid)
    cur.execute(
        f"UPDATE resources SET {', '.join(updates)} WHERE id = ?", tuple(params)
    )
    conn.commit()
    updated = cur.execute(
        "SELECT id, slug, title, description, usage, created_at FROM resources WHERE id = ?",
        (rid,),
    ).fetchone()
    return {
        **{k: updated[k] for k in updated.keys()},
        "shareUrl": _share_url(updated["slug"]),
    }


@router.delete("/api/resources/{rid}")
def delete_resource(request: Request, rid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    r = cur.execute(
        "SELECT id, created_by FROM resources WHERE id = ?", (rid,)
    ).fetchone()
    if not r:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    if int(r["created_by"] or 0) != uid:
        return JSONResponse(
            status_code=403, content={"error": "无法操作其他用户的资源"}
        )
    files = cur.execute(
        "SELECT stored_name FROM resource_files WHERE resource_id = ?", (rid,)
    ).fetchall()
    # Transaction-like operations
    cur.execute("DELETE FROM resource_files WHERE resource_id = ?", (rid,))
    cur.execute("DELETE FROM resources WHERE id = ?", (rid,))
    conn.commit()
    for f in files:
        stored = f["stored_name"]
        try:
            if "/" in stored:
                r2.delete_object(stored)
            else:
                path = UPLOAD_DIR / stored
                if path.exists():
                    path.unlink()
        except Exception:
            pass
    return {"ok": True}


@router.delete("/api/files/{fid}")
def delete_file(request: Request, fid: int):
    """删除作品中的单个文件（仅作品作者）。前端抽屉里的"删除文件"按钮调用。"""
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    f = cur.execute(
        """
        SELECT f.id, f.resource_id, f.stored_name, r.created_by, r.cover_file_id
        FROM resource_files f
        JOIN resources r ON r.id = f.resource_id
        WHERE f.id = ?
        """,
        (fid,),
    ).fetchone()
    if not f:
        return JSONResponse(status_code=404, content={"error": "文件不存在"})
    if int(f["created_by"] or 0) != uid:
        return JSONResponse(
            status_code=403, content={"error": "无法操作其他用户的文件"}
        )
    # 若被删文件是封面，先清空封面引用
    if f["cover_file_id"] is not None and int(f["cover_file_id"]) == fid:
        cur.execute(
            "UPDATE resources SET cover_file_id = NULL WHERE id = ?",
            (f["resource_id"],),
        )
    cur.execute("DELETE FROM resource_files WHERE id = ?", (fid,))
    conn.commit()
    stored = f["stored_name"] or ""
    try:
        if "/" in stored:
            r2.delete_object(stored)
        elif stored:
            path = UPLOAD_DIR / stored
            if path.exists():
                path.unlink()
    except Exception:
        logger.warning("delete_file: cleanup failed for %s", stored)
    logger.info(
        "delete_file: fileId=%s resourceId=%s by uid=%s",
        fid,
        f["resource_id"],
        uid,
    )
    return {"ok": True}


# Early alias to ensure static '/api/resources/likes' matches before dynamic '/api/resources/{slug}'.
# This delegates to the canonical handler defined later in this file.
@router.get("/api/resources/likes")
def _get_resource_likes_alias(request: Request, ids: str = Query(default="")):
    return get_resource_likes(request, ids)


@router.get("/api/files/likes")
def get_file_likes(request: Request, ids: str = Query(default="")):
    ids = (ids or "").strip()
    if not ids:
        return {"items": []}
    try:
        file_ids = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    except Exception:
        return JSONResponse(status_code=400, content={"error": "参数错误"})
    if not file_ids:
        return {"items": []}
    conn = get_connection()
    cur = conn.cursor()
    # Build dynamic placeholders for IN clause
    ph = ",".join(["?"] * len(file_ids))
    counts = cur.execute(
        f"SELECT file_id, COUNT(1) AS c FROM resource_file_likes WHERE file_id IN ({ph}) GROUP BY file_id",
        tuple(file_ids),
    ).fetchall()
    count_map = {int(r["file_id"]): int(r["c"]) for r in counts}
    uid = _require_user_id(request)
    liked_set = set()
    if uid is not None:
        liked_rows = cur.execute(
            f"SELECT file_id FROM resource_file_likes WHERE user_id = ? AND file_id IN ({ph})",
            (uid, *file_ids),
        ).fetchall()
        liked_set = {int(r["file_id"]) for r in liked_rows}
    items = []
    for fid in file_ids:
        items.append(
            {"id": fid, "likes": int(count_map.get(fid, 0)), "liked": fid in liked_set}
        )
    return {"items": items}


@router.post("/api/files/{fid}/like")
def like_file(request: Request, fid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    exists = cur.execute(
        "SELECT id FROM resource_files WHERE id = ?", (fid,)
    ).fetchone()
    if not exists:
        return JSONResponse(status_code=404, content={"error": "文件不存在"})
    # idempotent like
    cur.execute(
        "INSERT OR IGNORE INTO resource_file_likes (file_id, user_id) VALUES (?, ?)",
        (fid, uid),
    )
    conn.commit()
    total = cur.execute(
        "SELECT COUNT(1) as c FROM resource_file_likes WHERE file_id = ?", (fid,)
    ).fetchone()["c"]
    return {"liked": True, "likes": int(total)}


@router.delete("/api/files/{fid}/like")
def unlike_file(request: Request, fid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    exists = cur.execute(
        "SELECT id FROM resource_files WHERE id = ?", (fid,)
    ).fetchone()
    if not exists:
        return JSONResponse(status_code=404, content={"error": "文件不存在"})
    cur.execute(
        "DELETE FROM resource_file_likes WHERE file_id = ? AND user_id = ?", (fid, uid)
    )
    conn.commit()
    total = cur.execute(
        "SELECT COUNT(1) as c FROM resource_file_likes WHERE file_id = ?", (fid,)
    ).fetchone()["c"]
    return {"liked": False, "likes": int(total)}


def _get_daily_admin_password() -> str:
    return os.getenv("DAILY_ADMIN_PASSWORD", "msut-daily-admin-666").strip()


def _calc_daily_score(date_str: str, resource_id: int, has_cover: bool, desc_len: int, files_count: int, likes: int, downloads: int) -> float:
    # 每日伪随机种子轮播（Daily Seeded Shuffle + Quality Filter）
    # DailyScore = Hash(DateString + ResourceID) (mod 1000) * QualityWeight
    raw_key = f"{date_str}:{resource_id}"
    h = int(hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:8], 16) % 1000
    qw = 1.0
    if has_cover:
        qw *= 1.5
    if desc_len > 20:
        qw *= 1.2
    if files_count > 0:
        qw *= 1.3
    pop_bonus = 1.0 + 0.1 * math.log10(1 + likes * 2 + downloads)
    return float((h + 1) * qw * pop_bonus)


@router.get("/api/resources/daily")
def get_daily_recommendations(date: Optional[str] = Query(default=None)):
    now_bj = datetime.now(timezone(timedelta(hours=8)))
    date_str = date.strip() if date and re.match(r"^\d{4}-\d{2}-\d{2}$", date.strip()) else now_bj.strftime("%Y-%m-%d")
    
    conn = get_connection()
    cur = conn.cursor()
    
    override = cur.execute(
        "SELECT hero_resource_id, picked_ids FROM daily_recommendations_override WHERE date = ?",
        (date_str,),
    ).fetchone()
    
    is_manual = False
    override_hero_id = None
    override_picked_ids: List[int] = []
    if override:
        is_manual = True
        override_hero_id = override["hero_resource_id"]
        try:
            override_picked_ids = [int(x) for x in json.loads(override["picked_ids"] or "[]")]
        except Exception:
            override_picked_ids = []

    rows = cur.execute(
        """
        SELECT
          r.id,
          r.slug,
          r.title,
          r.description,
          r.created_at,
          r.cover_file_id,
          r.tags,
          r.download_count,
          u.username AS author_username,
          u.avatar_url AS author_avatar,
          cf.url_path AS cover_url_path,
          (SELECT COUNT(1) FROM resource_likes rl WHERE rl.resource_id = r.id) AS likes_count,
          (SELECT COUNT(1) FROM resource_comments rc WHERE rc.resource_id = r.id) AS comments_count,
          (SELECT COUNT(1) FROM resource_files rf WHERE rf.resource_id = r.id) AS files_count
        FROM resources r
        LEFT JOIN users u ON u.id = r.created_by
        LEFT JOIN resource_files cf ON cf.id = r.cover_file_id
        ORDER BY r.id DESC
        """
    ).fetchall()

    if not rows:
        return {
            "date": date_str,
            "is_manual": False,
            "hero": None,
            "picks": [],
            "total_candidates": 0,
        }

    resources_map: Dict[int, dict] = {}
    scored_items = []
    for row in rows:
        d = dict(row)
        rid = d["id"]
        cover_file_id = d.pop("cover_file_id", None)
        cover_url_path = d.pop("cover_url_path", None)
        d["coverFileId"] = int(cover_file_id) if cover_file_id is not None else None
        d["coverUrlPath"] = cover_url_path
        d["author_avatar"] = d.pop("author_avatar", None) or ""
        d["tags"] = tags_from_json(d.pop("tags", None))
        d["likes"] = int(d.pop("likes_count", 0) or 0)
        d["commentsCount"] = int(d.pop("comments_count", 0) or 0)
        files_count = int(d.pop("files_count", 0) or 0)
        d["filesCount"] = files_count
        d["downloadCount"] = int(d.get("download_count") or 0)
        d["shareUrl"] = _share_url(d["slug"])
        
        has_cover = bool(d["coverUrlPath"])
        desc_len = len(d["description"] or "")
        score = _calc_daily_score(
            date_str,
            rid,
            has_cover=has_cover,
            desc_len=desc_len,
            files_count=files_count,
            likes=d["likes"],
            downloads=d["downloadCount"],
        )
        d["dailyScore"] = round(score, 2)
        resources_map[rid] = d
        scored_items.append((score, rid))

    scored_items.sort(key=lambda x: x[0], reverse=True)
    algo_sorted_ids = [x[1] for x in scored_items]

    hero_item = None
    if override_hero_id and override_hero_id in resources_map:
        hero_item = resources_map[override_hero_id]
    elif algo_sorted_ids:
        hero_item = resources_map[algo_sorted_ids[0]]

    hero_id = hero_item["id"] if hero_item else None
    picks_ids: List[int] = []
    
    for pid in override_picked_ids:
        if pid in resources_map and pid != hero_id and pid not in picks_ids:
            picks_ids.append(pid)

    for aid in algo_sorted_ids:
        if aid != hero_id and aid not in picks_ids:
            picks_ids.append(aid)
        if len(picks_ids) >= 12:
            break

    picks_items = [resources_map[pid] for pid in picks_ids]

    return {
        "date": date_str,
        "is_manual": is_manual,
        "hero": hero_item,
        "picks": picks_items,
        "total_candidates": len(resources_map),
    }


@router.post("/api/resources/daily/admin/verify")
def verify_daily_admin(payload: dict = Body(...)):
    pwd = str(payload.get("password") or "").strip()
    expected = _get_daily_admin_password()
    if not expected or pwd != expected:
        return JSONResponse(status_code=401, content={"error": "管理密码错误"})
    return {"ok": True}


@router.post("/api/resources/daily/admin/override")
def override_daily_recommendation(payload: dict = Body(...)):
    pwd = str(payload.get("password") or "").strip()
    expected = _get_daily_admin_password()
    if not expected or pwd != expected:
        return JSONResponse(status_code=401, content={"error": "管理密码错误"})
    
    date_str = str(payload.get("date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        return JSONResponse(status_code=400, content={"error": "无效的日期格式 (YYYY-MM-DD)"})
    
    hero_id = payload.get("hero_id")
    hero_id = int(hero_id) if hero_id is not None and str(hero_id).isdigit() else None
    
    picked_ids = payload.get("picked_ids") or []
    if not isinstance(picked_ids, list):
        picked_ids = []
    picked_ids_clean = [int(x) for x in picked_ids if str(x).isdigit()]
    
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO daily_recommendations_override (date, hero_resource_id, picked_ids, updated_at)
        VALUES (?, ?, ?, datetime('now'))
        ON CONFLICT(date) DO UPDATE SET
          hero_resource_id = excluded.hero_resource_id,
          picked_ids = excluded.picked_ids,
          updated_at = datetime('now')
        """,
        (date_str, hero_id, json.dumps(picked_ids_clean)),
    )
    conn.commit()
    return {"ok": True, "message": f"已成功更新 {date_str} 的推荐配置"}


@router.delete("/api/resources/daily/admin/override")
def reset_daily_recommendation(date: str = Query(...), password: str = Query(default="")):
    expected = _get_daily_admin_password()
    if not expected or password.strip() != expected:
        return JSONResponse(status_code=401, content={"error": "管理密码错误"})
    
    date_str = date.strip()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM daily_recommendations_override WHERE date = ?", (date_str,))
    conn.commit()
    return {"ok": True, "message": f"已恢复 {date_str} 的算法自动推荐"}


@router.get("/api/resources/{slug}")
def get_resource(slug: str):
    conn = get_connection()
    cur = conn.cursor()
    r = cur.execute(
        """
        SELECT r.*, u.username AS author_username, u.avatar_url AS author_avatar
        FROM resources r
        LEFT JOIN users u ON u.id = r.created_by
        WHERE r.slug = ?
        """,
        (slug,),
    ).fetchone()
    if not r:
        return JSONResponse(status_code=404, content={"error": "未找到资源"})
    files = cur.execute(
        "SELECT id, original_name, stored_name, mime, size, url_path, created_at FROM resource_files WHERE resource_id = ? ORDER BY id DESC",
        (r["id"],),
    ).fetchall()
    cover_file_id = r["cover_file_id"] if "cover_file_id" in r.keys() else None
    cover_url_path = None
    files = list(files)
    files_out = []
    image_files_out = []
    for f in files:
        fd = dict(f)
        if _is_image_file(fd.get("mime"), fd.get("original_name")):
            image_files_out.append(fd)
        else:
            files_out.append(fd)
    if cover_file_id:
        try:
            for f in image_files_out:
                if int(f.get("id")) == int(cover_file_id):
                    cover_url_path = f.get("url_path")
                    break
        except Exception:
            cover_url_path = None
    data = {
        **{k: r[k] for k in r.keys()},
        "files": files_out,
        "imageFiles": image_files_out,
        "shareUrl": _share_url(r["slug"]),
        "coverFileId": int(cover_file_id) if cover_file_id is not None else None,
        "coverUrlPath": cover_url_path,
        "author_avatar": r["author_avatar"] or "",
        "tags": tags_from_json(r["tags"] if "tags" in r.keys() else None),
    }
    return data


@router.get("/api/resources")
def list_resources(
    q: str = Query(default=""),
    page: int = Query(default=1),
    pageSize: int = Query(default=12),
    sort: str = Query(default="latest"),
):
    q = (q or "").strip()
    page = max(1, int(page or 1))
    page_size = min(200, max(1, int(pageSize or 12)))
    offset = (page - 1) * page_size
    conn = get_connection()
    cur = conn.cursor()
    if q:
        where = "WHERE r.title LIKE ? OR r.description LIKE ? OR r.tags LIKE ? OR EXISTS (SELECT 1 FROM resource_files rf WHERE rf.resource_id = r.id AND rf.original_name LIKE ?)"
        args: List = [f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"]
    else:
        where = ""
        args = []
    # Use the same table alias as in the items query to avoid 'no such column: r.title'
    total = cur.execute(
        f"SELECT COUNT(1) as c FROM resources r {where}", tuple(args)
    ).fetchone()["c"]
    sort_mode = (sort or "latest").lower().strip()
    if sort_mode == "likes":
        order_clause = "(SELECT COUNT(1) FROM resource_likes rl WHERE rl.resource_id = r.id) DESC, r.id DESC"
    elif sort_mode == "downloads":
        order_clause = "r.download_count DESC, r.id DESC"
    elif sort_mode == "hot":
        # Time-decay score: (likes*2 + downloads + 1) / (age_in_hours + 2)^1.2
        order_clause = "((SELECT COUNT(1) FROM resource_likes rl WHERE rl.resource_id = r.id) * 2.0 + r.download_count * 1.0 + 1.0) / (MAX(0.1, (julianday('now') - julianday(r.created_at)) * 24.0) + 2.0) DESC, r.id DESC"
    elif sort_mode == "daily":
        now_bj = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        # In SQL, use hash-like pseudo random by day
        order_clause = f"abs(r.id * 31 + cast(strftime('%d', 'now') as integer) * 17) % 1000 DESC, r.id DESC"
    else:
        order_clause = "r.id DESC"

    items = cur.execute(
        f"""
        SELECT
          r.id,
          r.slug,
          r.title,
          r.description,
          r.created_at,
          r.cover_file_id,
          r.tags,
          r.download_count,
          u.username AS author_username,
          u.avatar_url AS author_avatar,
          cf.url_path AS cover_url_path,
          (SELECT COUNT(1) FROM resource_likes rl WHERE rl.resource_id = r.id) AS likes_count
        FROM resources r
        LEFT JOIN users u ON u.id = r.created_by
        LEFT JOIN resource_files cf ON cf.id = r.cover_file_id
        {where}
        ORDER BY {order_clause}
        LIMIT ? OFFSET ?
        """,
        (*args, page_size, offset),
    ).fetchall()
    items_out = []
    for row in items:
        d = dict(row)
        cover_file_id = d.pop("cover_file_id", None)
        cover_url_path = d.pop("cover_url_path", None)
        # Preserve existing fields; add camelCase cover metadata
        d["coverFileId"] = int(cover_file_id) if cover_file_id is not None else None
        d["coverUrlPath"] = cover_url_path
        d["author_avatar"] = d.pop("author_avatar", None) or ""
        d["tags"] = tags_from_json(d.pop("tags", None))
        d["likes"] = int(d.pop("likes_count", 0) or 0)
        items_out.append(d)
    return {"items": items_out, "page": page, "pageSize": page_size, "total": total}


@router.get("/api/creators/{username}/stats")
def get_creator_stats(username: str):
    conn = get_connection()
    cur = conn.cursor()
    user = cur.execute("SELECT id, username, avatar_url, signature FROM users WHERE username = ?", (username,)).fetchone()
    if not user:
        return JSONResponse(status_code=404, content={"error": "用户不存在"})
    row = cur.execute(
        """
        SELECT
          COUNT(r.id) AS resource_count,
          COALESCE(SUM(r.download_count), 0) AS total_downloads
        FROM resources r
        WHERE r.created_by = ?
        """,
        (user["id"],),
    ).fetchone()
    resources = cur.execute(
        """
        SELECT r.id, r.slug, r.title, r.download_count, r.created_at
        FROM resources r
        WHERE r.created_by = ?
        ORDER BY r.download_count DESC
        LIMIT 10
        """,
        (user["id"],),
    ).fetchall()
    return {
        "user": {
            "id": user["id"],
            "username": user["username"],
            "avatar_url": user["avatar_url"] or "",
            "signature": user["signature"] or "",
        },
        "resource_count": row["resource_count"],
        "total_downloads": row["total_downloads"],
        "top_resources": [dict(r) for r in resources],
    }


@router.post("/api/resources/optimize")
async def optimize_resource_content(request: Request):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "无效请求"})
    title = (body or {}).get("title", "").strip()
    description = (body or {}).get("description", "").strip()
    usage = (body or {}).get("usage", "").strip()
    resource_id = (body or {}).get("resourceId")
    if not title:
        return JSONResponse(status_code=400, content={"error": "标题不能为空"})
    from .llm2 import optimize_content, tags_to_json
    from starlette.concurrency import run_in_threadpool
    # Run the blocking LLM call in a worker thread so the event loop
    # (and every other user) keeps working while this request waits.
    result = await run_in_threadpool(optimize_content, title, description, usage)
    if result.get("tags") and resource_id:
        conn = None
        try:
            rid = int(resource_id)
            conn = get_connection()
            conn.execute("UPDATE resources SET tags = ? WHERE id = ?", (tags_to_json(result["tags"]), rid))
            conn.commit()
        except Exception:
            pass
        finally:
            if conn is not None:
                conn.close()
    return result


@router.post("/api/resources/{rid}/classify")
async def classify_resource_endpoint(request: Request, rid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    row = cur.execute(
        "SELECT id, title, description, created_by FROM resources WHERE id = ?", (rid,)
    ).fetchone()
    if not row:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    if int(row["created_by"] or 0) != uid:
        return JSONResponse(status_code=403, content={"error": "无权操作"})
    from .llm2 import classify_resource, tags_to_json
    from starlette.concurrency import run_in_threadpool
    # Do not block the event loop while the LLM call runs.
    tags = await run_in_threadpool(
        classify_resource, row["title"], row["description"] or ""
    )
    conn.execute("UPDATE resources SET tags = ? WHERE id = ?", (tags_to_json(tags), rid))
    conn.commit()
    conn.close()
    return {"tags": tags}


@router.patch("/api/resources/{rid}/cover")
async def set_resource_cover(
    request: Request,
    rid: int,
    fileId: Optional[int] = Body(default=None, embed=True),
):
    """
    设置或清除资源封面图片。
    - 需要登录并且必须是资源创建者。
    - fileId 为 null 或省略时表示清除封面。
    """
    uid, err = _require_owner(request, rid)
    if err is not None:
        if uid is None:
            return JSONResponse(status_code=401, content={"error": err})
        status = 404 if "不存在" in err else 403
        return JSONResponse(status_code=status, content={"error": err})
    conn = get_connection()
    cur = conn.cursor()
    # If a fileId is provided, ensure it belongs to this resource
    if fileId is not None:
        row = cur.execute(
            "SELECT id FROM resource_files WHERE id = ? AND resource_id = ?",
            (fileId, rid),
        ).fetchone()
        if not row:
            return JSONResponse(status_code=400, content={"error": "文件不属于该资源"})
    try:
        cur.execute(
            "UPDATE resources SET cover_file_id = ? WHERE id = ?",
            (fileId, rid),
        )
        conn.commit()
    except Exception:
        return JSONResponse(status_code=500, content={"error": "更新封面失败"})
    # Return simple ack to keep payload small for this update route
    return {"ok": True, "coverFileId": fileId}


# ----- Resource likes (collections) -----


@router.get("/api/resources/likes")
def get_resource_likes(request: Request, ids: str = Query(default="")):
    ids = (ids or "").strip()
    if not ids:
        return {"items": []}
    try:
        resource_ids = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    except Exception:
        return JSONResponse(status_code=400, content={"error": "参数错误"})
    if not resource_ids:
        return {"items": []}
    conn = get_connection()
    cur = conn.cursor()
    ph = ",".join(["?"] * len(resource_ids))
    counts = cur.execute(
        f"SELECT resource_id, COUNT(1) AS c FROM resource_likes WHERE resource_id IN ({ph}) GROUP BY resource_id",
        tuple(resource_ids),
    ).fetchall()
    count_map = {int(r["resource_id"]): int(r["c"]) for r in counts}
    uid = _require_user_id(request)
    liked_set = set()
    if uid is not None:
        liked_rows = cur.execute(
            f"SELECT resource_id FROM resource_likes WHERE user_id = ? AND resource_id IN ({ph})",
            (uid, *resource_ids),
        ).fetchall()
        liked_set = {int(r["resource_id"]) for r in liked_rows}
    items = []
    for rid in resource_ids:
        items.append(
            {"id": rid, "likes": int(count_map.get(rid, 0)), "liked": rid in liked_set}
        )
    return {"items": items}


@router.post("/api/resources/{rid}/like")
def like_resource(request: Request, rid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    exists = cur.execute("SELECT id FROM resources WHERE id = ?", (rid,)).fetchone()
    if not exists:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    already_liked = cur.execute(
        "SELECT 1 FROM resource_likes WHERE resource_id = ? AND user_id = ?",
        (rid, uid),
    ).fetchone()
    if not already_liked:
        cur.execute(
            "INSERT INTO resource_likes (resource_id, user_id) VALUES (?, ?)",
            (rid, uid),
        )
        try:
            owner_row = cur.execute(
                "SELECT created_by, title FROM resources WHERE id = ?",
                (rid,),
            ).fetchone()
            if owner_row and owner_row["created_by"] is not None:
                create_notification(
                    user_id=int(owner_row["created_by"]),
                    actor_id=uid,
                    notif_type="resource_like",
                    resource_id=rid,
                    content=owner_row["title"],
                )
        except Exception:
            pass
        conn.commit()
    total = cur.execute(
        "SELECT COUNT(1) as c FROM resource_likes WHERE resource_id = ?", (rid,)
    ).fetchone()["c"]
    return {"liked": True, "likes": int(total)}


@router.delete("/api/resources/{rid}/like")
def unlike_resource(request: Request, rid: int):
    uid = _require_user_id(request)
    if uid is None:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    conn = get_connection()
    cur = conn.cursor()
    exists = cur.execute("SELECT id FROM resources WHERE id = ?", (rid,)).fetchone()
    if not exists:
        return JSONResponse(status_code=404, content={"error": "资源不存在"})
    cur.execute(
        "DELETE FROM resource_likes WHERE resource_id = ? AND user_id = ?", (rid, uid)
    )
    conn.commit()
    total = cur.execute(
        "SELECT COUNT(1) as c FROM resource_likes WHERE resource_id = ?", (rid,)
    ).fetchone()["c"]
    return {"liked": False, "likes": int(total)}


@router.get("/api/files/{fid}/download")
def download_file(fid: int, request: Request):
    conn = get_connection()
    cur = conn.cursor()
    row = cur.execute(
        "SELECT original_name, stored_name, resource_id FROM resource_files WHERE id = ?", (fid,)
    ).fetchone()
    if not row:
        return JSONResponse(status_code=404, content={"error": "文件不存在"})
    # Increment download count on the parent resource & log detailed download event
    try:
        if row["resource_id"]:
            cur.execute("UPDATE resources SET download_count = download_count + 1 WHERE id = ?", (row["resource_id"],))
            conn.commit()
    except Exception:
        pass
    try:
        from .analytics import record_download
        uid = None
        try:
            u = get_current_user(request)
            if u and u.get("id"):
                uid = int(u["id"])
        except Exception:
            uid = None
        record_download(request, file_id=fid, resource_id=row["resource_id"], user_id=uid)
    except Exception:
        pass
    stored = row["stored_name"]
    filename = row["original_name"]
    # If stored_name looks like an R2 key (contains /), generate presigned URL
    if "/" in stored:
        try:
            presigned = r2.get_presigned_download_url(stored, filename)
            return RedirectResponse(url=presigned, status_code=302)
        except Exception:
            return JSONResponse(status_code=500, content={"error": "下载失败"})
    # Legacy: file still on local disk
    path = UPLOAD_DIR / stored
    if not path.exists():
        return JSONResponse(status_code=404, content={"error": "文件丢了"})
    from urllib.parse import quote

    safe_name = _safe_ascii_filename(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"{safe_name}\"; filename*=UTF-8''{quote(filename)}",
        "X-Content-Type-Options": "nosniff",
    }
    return FileResponse(path, headers=headers, media_type="application/octet-stream")
