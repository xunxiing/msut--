import os
import logging
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException


BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_from_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        with path.open("r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if not key:
                    continue
                os.environ.setdefault(key, value)
    except Exception:
        # 环境变量加载失败时静默忽略，避免影响主流程
        pass


# 在导入其余模块前优先加载根目录和 server 目录下的 .env，
# 以便 JWT / RAG 等配置在模块级读取时已生效。
_load_env_from_file(BASE_DIR / ".env")
_load_env_from_file(BASE_DIR / "server" / ".env")


from .agent_api import router as agent_router
from .auth import router as auth_router, get_current_user, is_https_enabled
from .db import run_migrations, DB_FILE
from .files import router as files_router
from .melsave import router as melsave_router
from .tutorials import router as tutorials_router
from .comments import router as comments_router
from .notifications_api import router as notifications_router
from .lua_sandbox import router as lua_router
from .admin_api import router as admin_router
from .skin_api import router as skin_router


app = FastAPI()


# Run DB migrations at startup
@app.on_event("startup")
def _startup():
    # Basic logging config; adjustable via LOG_LEVEL env (default INFO)
    lvl = os.getenv("LOG_LEVEL", "INFO").upper()
    try:
        logging.basicConfig(level=getattr(logging, lvl, logging.INFO))
    except Exception:
        logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("msut.app")
    run_migrations()
    try:
        logger.info(
            "startup complete: DATA_DIR=%s DB=%s HTTPS_ENABLED=%s",
            os.getenv("DATA_DIR"),
            str(DB_FILE),
            os.getenv("HTTPS_ENABLED"),
        )
    except Exception:
        pass


# Security headers / HSTS + lightweight visit analytics
@app.middleware("http")
async def analytics_and_security_middleware(request: Request, call_next: Callable):
    response: Response = await call_next(request)
    if is_https_enabled():
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=15552000; includeSubDomains"
        )
    try:
        if response.status_code < 500:
            from .analytics import record_visit
            uid = None
            try:
                u = get_current_user(request)
                if u and u.get("id"):
                    uid = int(u["id"])
            except Exception:
                uid = None
            record_visit(request, user_id=uid)
    except Exception:
        pass
    return response


# Static files for uploads (legacy local files — kept for backward compat during R2 migration)
uploads_path = Path(__file__).resolve().parent / "uploads"
if uploads_path.exists():
    app.mount(
        "/uploads",
        StaticFiles(directory=str(uploads_path), html=False, check_dir=False),
        name="uploads",
    )


# Routers
app.include_router(auth_router)
app.include_router(files_router)
app.include_router(melsave_router)
app.include_router(agent_router)
app.include_router(tutorials_router)
app.include_router(comments_router)
app.include_router(notifications_router)
app.include_router(lua_router)
app.include_router(admin_router)
app.include_router(skin_router)


@app.get("/api/private/ping")
def private_ping(request: Request):
    payload = get_current_user(request)
    if not payload:
        return JSONResponse(status_code=401, content={"error": "未登录"})
    return {"pong": True}


@app.get("/robots.txt")
def get_robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /dashboard\n"
        "Disallow: /my/\n"
        "Disallow: /m/my/\n"
        "Disallow: /upload\n"
        "Disallow: /api/\n\n"
        "Sitemap: https://web.msut.top/sitemap.xml\n"
    )
    return Response(content=body, media_type="text/plain; charset=utf-8")


@app.get("/sitemap.xml")
def get_sitemap_xml():
    base_url = "https://web.msut.top"
    urls = [
        {"loc": f"{base_url}/", "changefreq": "daily", "priority": "1.0"},
        {"loc": f"{base_url}/resources", "changefreq": "daily", "priority": "0.9"},
        {"loc": f"{base_url}/tutorials", "changefreq": "weekly", "priority": "0.8"},
        {"loc": f"{base_url}/tutorials/library", "changefreq": "weekly", "priority": "0.8"},
        {"loc": f"{base_url}/dsl", "changefreq": "monthly", "priority": "0.7"},
        {"loc": f"{base_url}/skin", "changefreq": "monthly", "priority": "0.8"},
        {"loc": f"{base_url}/watermark", "changefreq": "monthly", "priority": "0.7"},
        {"loc": f"{base_url}/about", "changefreq": "monthly", "priority": "0.5"},
    ]
    try:
        from .db import get_connection
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT slug, created_at FROM resources ORDER BY id DESC LIMIT 5000")
        for row in cur.fetchall():
            slug = row["slug"]
            created = row["created_at"]
            lastmod = created.split(" ")[0] if created else None
            item = {"loc": f"{base_url}/share/{slug}", "changefreq": "weekly", "priority": "0.8"}
            if lastmod:
                item["lastmod"] = lastmod
            urls.append(item)
    except Exception as e:
        logging.getLogger("msut.app").warning("Failed to load resources for sitemap: %s", e)

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    ]
    for u in urls:
        xml_lines.append("  <url>")
        xml_lines.append(f"    <loc>{u['loc']}</loc>")
        if "lastmod" in u:
            xml_lines.append(f"    <lastmod>{u['lastmod']}</lastmod>")
        xml_lines.append(f"    <changefreq>{u['changefreq']}</changefreq>")
        xml_lines.append(f"    <priority>{u['priority']}</priority>")
        xml_lines.append("  </url>")
    xml_lines.append("</urlset>")
    return Response(content="\n".join(xml_lines), media_type="application/xml; charset=utf-8")


frontend_dist = BASE_DIR / "melon-tech-web" / "dist"
if not frontend_dist.exists():
    frontend_dist = BASE_DIR / "web" / "dist"


def _render_index_html(extra_head: str = "") -> Response:
    index_file = frontend_dist / "index.html"
    if not index_file.exists():
        index_file = BASE_DIR / "melon-tech-web" / "index.html"
    if not index_file.exists():
        return Response("index.html not found", status_code=404)
    content = index_file.read_text(encoding="utf-8")

    admin_path = os.getenv("ADMIN_PATH", os.getenv("VITE_ADMIN_PATH", "/7f4c9a12")).strip()
    script_tag = f'<script>window.__MSUT_ADMIN_PATH__ = "{admin_path}";</script>'

    if "</head>" in content:
        content = content.replace("</head>", f"    {script_tag}\n{extra_head}\n  </head>")
    else:
        content = f"{script_tag}\n" + content

    return Response(
        content=content,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/api/admin/config/path")
def get_admin_config_path():
    admin_path = os.getenv("ADMIN_PATH", os.getenv("VITE_ADMIN_PATH", "/7f4c9a12")).strip()
    return {"adminPath": admin_path}


class SPAStaticFiles(StaticFiles):
    """StaticFiles subclass that falls back to index.html with dynamic runtime config injection."""

    def file_response(self, full_path: str, stat_result: os.stat_result, scope) -> Response:
        norm = full_path.replace("\\", "/")
        if norm.endswith("/index.html"):
            return _render_index_html()
        return super().file_response(full_path, stat_result, scope)

    async def get_response(self, path: str, scope):
        norm_path = path.replace("\\", "/").strip("/")
        if norm_path == "index.html" or not norm_path:
            return _render_index_html()
        try:
            response = await super().get_response(path, scope)
        except (StarletteHTTPException, Exception):
            response = _render_index_html()

        if norm_path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response


if frontend_dist.exists():
    app.mount(
        "/",
        SPAStaticFiles(directory=str(frontend_dist), html=True),
        name="spa",
    )
