import base64
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import JSONResponse, Response

from .img2melmod_core import (
    build_v2_template_bytes,
    build_v3_template_bytes,
    convert_image_bytes,
    parse_color,
)
from .utils import parse_bool


router = APIRouter(prefix="/api/skin", tags=["skin"])
logger = logging.getLogger("msut.skin")

MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB


def _safe_filename(name: str, fallback: str = "custom_skin") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (name or "").strip()).strip(" ._")
    return cleaned or fallback


def _encode_disposition(filename: str) -> str:
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).stem).strip("_") or "skin"
    ext = Path(filename).suffix or ".melmod"
    ascii_name = f"{ascii_stem}{ext}"
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'


def _to_data_url(png_bytes: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def _parse_part_scales(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


@lru_cache(maxsize=4)
def _cached_template_png(version: str, labeled: bool) -> bytes:
    if version == "v2":
        return build_v2_template_bytes(labeled=labeled)
    return build_v3_template_bytes(labeled=labeled)


@router.get("/template")
def get_skin_template(
    version: str = Query(default="v2"),
    type: str = Query(default="clean"),
    download: bool = Query(default=False),
):
    """Return the V2.2 (balanced side-profile silhouette) or V3 (Melon chunky pixel) 1024x576 AI template PNG."""
    ver = "v3" if (version or "").strip().lower() == "v3" else "v2"
    labeled = (type or "").strip().lower() == "labeled"
    data = _cached_template_png(ver, labeled)
    headers = {"Cache-Control": "public, max-age=86400"}
    if download:
        if ver == "v2":
            fname = "ai_template_v2_labeled.png" if labeled else "ai_template_v2_clean.png"
        else:
            fname = "ai_template_v3_melon_labeled.png" if labeled else "ai_template_v3_melon_clean.png"
        headers["Content-Disposition"] = _encode_disposition(fname)
    return Response(content=data, media_type="image/png", headers=headers)


@router.post("/convert")
async def convert_skin(
    file: UploadFile = File(...),
    name: str = Form(default="Custom Character"),
    mode: str = Form(default="auto"),
    res_mode: str = Form(default="hd"),
    bg_hint: str = Form(default="auto"),
    tolerance: int = Form(default=28),
    blood_color: str = Form(default="red"),
    width_scale: float = Form(default=1.0),
    part_scales: str = Form(default=""),
    flip_horizontal: str = Form(default="false"),
    pixel_art_nearest: str = Form(default="false"),
    crisp_alpha: str = Form(default="true"),
    neck_bridge: str = Form(default="true"),
    hip_fill: str = Form(default="true"),
):
    """Convert an uploaded character image into a .melmod + previews + 14 sliced parts."""
    raw = await file.read()
    if not raw:
        return JSONResponse(status_code=400, content={"error": "请上传图片文件"})
    if len(raw) > MAX_IMAGE_BYTES:
        return JSONResponse(status_code=400, content={"error": "图片大小不能超过 20MB"})

    seg_mode = mode.strip().lower() if mode else "auto"
    if seg_mode not in {"auto", "sheet", "standing"}:
        seg_mode = "auto"

    res_preset = res_mode.strip().lower() if res_mode else "hd"
    if res_preset not in {"hd", "melon", "std", "native"}:
        res_preset = "hd"

    tol = max(0, min(100, int(tolerance)))
    w_scale = max(0.5, min(2.0, float(width_scale)))
    mod_name = (name or "").strip() or Path(file.filename or "Custom Character").stem
    blood = parse_color(blood_color)

    try:
        result = convert_image_bytes(
            raw,
            name=mod_name,
            mode=seg_mode,
            res_mode=res_preset,
            bg_hint=(bg_hint or "auto").strip().lower(),
            tolerance=tol,
            blood_color=blood,
            width_scale=w_scale,
            part_scales=_parse_part_scales(part_scales),
            flip_horizontal=parse_bool(flip_horizontal, False),
            pixel_art_nearest=parse_bool(pixel_art_nearest, False),
            crisp_alpha=parse_bool(crisp_alpha, True),
            neck_bridge=parse_bool(neck_bridge, True),
            hip_fill=parse_bool(hip_fill, True),
            include_previews=True,
            include_parts=True,
        )
    except Exception as exc:
        logger.warning("Skin conversion failed: %s", exc)
        return JSONResponse(status_code=400, content={"error": f"图片转换失败：{exc}"})

    melmod_bytes: bytes = result["melmod_bytes"]
    filename = f"{_safe_filename(mod_name)}.melmod"

    return {
        "ok": True,
        "filename": filename,
        "size": len(melmod_bytes),
        "detectedMode": result["detected_mode"],
        "detectedColumns": result["detected_columns"],
        "globalPpu": result.get("global_ppu"),
        "melmodBase64": base64.b64encode(melmod_bytes).decode("ascii"),
        "iconPng": _to_data_url(result["icon_bytes"]),
        "previewPng": _to_data_url(result["preview_bytes"]),
        "anatomyPng": _to_data_url(result["anatomy_bytes"]),
        "parts": [
            {
                "name": p["name"],
                "label": p["label"],
                "width": p["width"],
                "height": p["height"],
                "dataUrl": _to_data_url(p["png_bytes"]),
            }
            for p in result["parts"]
        ],
    }


@router.post("/generate")
async def generate_skin_file(
    file: UploadFile = File(...),
    name: str = Form(default="Custom Character"),
    mode: str = Form(default="auto"),
    res_mode: str = Form(default="hd"),
    bg_hint: str = Form(default="auto"),
    tolerance: int = Form(default=28),
    blood_color: str = Form(default="red"),
    width_scale: float = Form(default=1.0),
    part_scales: str = Form(default=""),
    flip_horizontal: str = Form(default="false"),
    pixel_art_nearest: str = Form(default="false"),
    crisp_alpha: str = Form(default="true"),
    neck_bridge: str = Form(default="true"),
    hip_fill: str = Form(default="true"),
):
    """Direct binary .melmod download endpoint (no preview rendering overhead)."""
    raw = await file.read()
    if not raw:
        return JSONResponse(status_code=400, content={"error": "请上传图片文件"})
    if len(raw) > MAX_IMAGE_BYTES:
        return JSONResponse(status_code=400, content={"error": "图片大小不能超过 20MB"})

    seg_mode = mode.strip().lower() if mode else "auto"
    if seg_mode not in {"auto", "sheet", "standing"}:
        seg_mode = "auto"

    res_preset = res_mode.strip().lower() if res_mode else "hd"
    if res_preset not in {"hd", "melon", "std", "native"}:
        res_preset = "hd"

    tol = max(0, min(100, int(tolerance)))
    w_scale = max(0.5, min(2.0, float(width_scale)))
    mod_name = (name or "").strip() or Path(file.filename or "Custom Character").stem
    blood = parse_color(blood_color)

    try:
        result = convert_image_bytes(
            raw,
            name=mod_name,
            mode=seg_mode,
            res_mode=res_preset,
            bg_hint=(bg_hint or "auto").strip().lower(),
            tolerance=tol,
            blood_color=blood,
            width_scale=w_scale,
            part_scales=_parse_part_scales(part_scales),
            flip_horizontal=parse_bool(flip_horizontal, False),
            pixel_art_nearest=parse_bool(pixel_art_nearest, False),
            crisp_alpha=parse_bool(crisp_alpha, True),
            neck_bridge=parse_bool(neck_bridge, True),
            hip_fill=parse_bool(hip_fill, True),
            include_previews=False,
            include_parts=False,
        )
    except Exception as exc:
        logger.warning("Skin direct generation failed: %s", exc)
        return JSONResponse(status_code=400, content={"error": f"图片转换失败：{exc}"})

    melmod_bytes: bytes = result["melmod_bytes"]
    filename = f"{_safe_filename(mod_name)}.melmod"

    return Response(
        content=melmod_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": _encode_disposition(filename)},
    )
