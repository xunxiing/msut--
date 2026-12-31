"""img2melmod_core: AI / Sprite Image -> Melon Playground Living Mod (.melmod) Converter.

Pure Pillow implementation for in-memory conversion:
- Auto layout detection: 6/5/4-column disassembled sprite sheets & single standing figures
- Exterior BFS flood-fill background removal (preserves dark & light clothing interiors)
- Pure-white halo cleanup & binary alpha edge sharpening for Unity pixel shaders
- Shared horizontal torso coordinate frame (seamless chest/waist/hem alignment)
- Color-agnostic neck/collar seam bridging & split-hem lower-body underfill
- Procedural Flesh (secondTextures) & Bone (thirdTextures) anatomy layers
- 37x32 mod card icon & hand weapon grab points (ScriptsData)
- Standalone Pillow assembled & 3-layer anatomy preview rendering
- V2 1024x576 side-profile silhouette template generator
"""
from __future__ import annotations

import base64
import io
import json
import math
import uuid
from collections import Counter, deque
from typing import Any

from PIL import Image, ImageDraw


# --- Melon Playground Living Character Constants ---

LIVING_PART_NAMES: list[str] = [
    "Head",
    "UpperBody",
    "MiddleBody",
    "LowerBody",
    "LegF",
    "LowerLegF",
    "FootF",
    "LegB",
    "LowerLegB",
    "FootB",
    "ArmF",
    "HandF",
    "ArmB",
    "HandB",
]

PART_LABELS_ZH: dict[str, str] = {
    "Head": "头部",
    "UpperBody": "上躯干",
    "MiddleBody": "中躯干",
    "LowerBody": "下躯干",
    "LegF": "前大腿",
    "LowerLegF": "前小腿",
    "FootF": "前脚",
    "LegB": "后大腿",
    "LowerLegB": "后小腿",
    "FootB": "后脚",
    "ArmF": "前上臂",
    "HandF": "前手臂",
    "ArmB": "后上臂",
    "HandB": "后手臂",
}

TARGET_PHYS_HEIGHTS: dict[str, float] = {
    "Head": 0.185,
    "UpperBody": 0.215,
    "MiddleBody": 0.215,
    "LowerBody": 0.190,
    "LegF": 0.265,
    "LowerLegF": 0.265,
    "FootF": 0.075,
    "LegB": 0.265,
    "LowerLegB": 0.265,
    "FootB": 0.075,
    "ArmF": 0.265,
    "HandF": 0.265,
    "ArmB": 0.265,
    "HandB": 0.265,
}

STD_DIMS: dict[str, tuple[int, int]] = {
    "Head": (19, 19),
    "UpperBody": (20, 21),
    "MiddleBody": (20, 21),
    "LowerBody": (20, 19),
    "LegF": (5, 15),
    "LowerLegF": (5, 15),
    "FootF": (8, 4),
    "LegB": (5, 15),
    "LowerLegB": (5, 15),
    "FootB": (8, 4),
    "ArmF": (4, 15),
    "HandF": (5, 15),
    "ArmB": (4, 15),
    "HandB": (5, 15),
}

# Sweet-spot Melon Playground pixel style (~1.3x vanilla: chunky retro pixels)
MELON_DIMS: dict[str, tuple[int, int]] = {
    "Head": (24, 24),
    "UpperBody": (26, 27),
    "MiddleBody": (26, 27),
    "LowerBody": (26, 24),
    "LegF": (7, 19),
    "LowerLegF": (6, 19),
    "FootF": (11, 6),
    "LegB": (7, 19),
    "LowerLegB": (6, 19),
    "FootB": (11, 6),
    "ArmF": (6, 19),
    "HandF": (7, 19),
    "ArmB": (6, 19),
    "HandB": (7, 19),
}

HD_DIMS: dict[str, tuple[int, int]] = {
    "Head": (56, 56),
    "UpperBody": (60, 64),
    "MiddleBody": (60, 64),
    "LowerBody": (60, 57),
    "LegF": (16, 45),
    "LowerLegF": (14, 45),
    "FootF": (24, 13),
    "LegB": (16, 45),
    "LowerLegB": (14, 45),
    "FootB": (24, 13),
    "ArmF": (13, 45),
    "HandF": (15, 45),
    "ArmB": (13, 45),
    "HandB": (15, 45),
}

BLOOD_PRESETS: dict[str, tuple[float, float, float, float]] = {
    "red": (0.85, 0.12, 0.12, 1.0),
    "green": (0.35, 0.80, 0.22, 1.0),
    "blue": (0.18, 0.55, 0.95, 1.0),
    "gold": (0.95, 0.78, 0.25, 1.0),
    "purple": (0.62, 0.22, 0.85, 1.0),
    "black": (0.10, 0.10, 0.12, 1.0),
    "white": (0.94, 0.94, 0.96, 1.0),
}

MAX_PROCESS_DIM = 2048


# --- A-P Nibble Hex Codec ---

def encode_ap_hex(raw: bytes) -> str:
    """Encode bytes into Melon Playground uppercase A-P nibbles ('A'..'P' = 0..15)."""
    if not raw:
        return ""
    out = bytearray(len(raw) * 2)
    for i, b in enumerate(raw):
        out[i * 2] = 65 + ((b >> 4) & 0x0F)
        out[i * 2 + 1] = 65 + (b & 0x0F)
    return out.decode("ascii")


def decode_ap_hex(s: str) -> bytes:
    """Decode Melon Playground uppercase A-P nibbles into bytes."""
    if not s:
        return b""
    data = s.encode("ascii")
    n = len(data)
    if n % 2 != 0:
        data = data[: n - 1]
        n -= 1
    return bytes(((data[i] - 65) << 4) | (data[i + 1] - 65) for i in range(0, n, 2))


def parse_color(c_str: str) -> tuple[float, float, float, float]:
    """Parse blood color from preset name, #RRGGBB, or r,g,b[,a] floats."""
    s = (c_str or "").strip().lower()
    if s in BLOOD_PRESETS:
        return BLOOD_PRESETS[s]
    if s.startswith("#"):
        h = s.lstrip("#")
        if len(h) == 6:
            return (
                int(h[0:2], 16) / 255.0,
                int(h[2:4], 16) / 255.0,
                int(h[4:6], 16) / 255.0,
                1.0,
            )
        if len(h) == 8:
            return (
                int(h[0:2], 16) / 255.0,
                int(h[2:4], 16) / 255.0,
                int(h[4:6], 16) / 255.0,
                int(h[6:8], 16) / 255.0,
            )
    try:
        vals = [float(x.strip()) for x in s.split(",")]
        if len(vals) == 3:
            return (vals[0], vals[1], vals[2], 1.0)
        if len(vals) == 4:
            return (vals[0], vals[1], vals[2], vals[3])
    except Exception:
        pass
    return BLOOD_PRESETS["red"]


def _png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


# --- General Image Utilities & Background Removal ---

def remove_background(
    im: Image.Image,
    *,
    bg_hint: str = "auto",
    tolerance: int = 28,
    border_trim: int = 2,
) -> Image.Image:
    """Remove solid background using exterior BFS flood-fill.

    Flood-filling strictly from image borders protects dark or white clothing
    inside the character silhouette from being hollowed out.
    """
    if im.mode == "RGBA" and bg_hint == "auto":
        alpha_min, _ = im.getchannel("A").getextrema()
        if alpha_min < 30:
            return im

    im = im.convert("RGBA")
    w, h = im.size
    out = im.copy()
    pix = out.load()

    inset = min(max(border_trim, 1), max(1, min(w, h) // 20))

    if bg_hint == "black":
        target_bg = (0, 0, 0)
        is_dark, is_bright = True, False
    elif bg_hint == "white":
        target_bg = (255, 255, 255)
        is_dark, is_bright = False, True
    elif bg_hint == "green":
        target_bg = (0, 255, 0)
        is_dark, is_bright = False, False
    elif bg_hint.startswith("#") and len(bg_hint.lstrip("#")) == 6:
        c_hex = bg_hint.lstrip("#")
        target_bg = (
            int(c_hex[0:2], 16),
            int(c_hex[2:4], 16),
            int(c_hex[4:6], 16),
        )
        is_dark = max(target_bg) <= 35
        is_bright = min(target_bg) >= 220
    else:
        border_pix: list[tuple[int, int, int]] = []
        step_x = max(1, w // 80)
        step_y = max(1, h // 80)
        for bx in range(inset, w - inset, step_x):
            border_pix.append(pix[bx, inset][:3])
            border_pix.append(pix[bx, h - 1 - inset][:3])
        for by in range(inset, h - inset, step_y):
            border_pix.append(pix[inset, by][:3])
            border_pix.append(pix[w - 1 - inset, by][:3])

        q_colors = [tuple((c // 8) * 8 for c in p) for p in border_pix]
        target_bg = Counter(q_colors).most_common(1)[0][0]
        is_dark = max(target_bg) <= 35
        is_bright = min(target_bg) >= 220

    br, bg, bb = target_bg
    tol_sq = tolerance * tolerance * 3

    if border_trim > 0 and w > border_trim * 4 and h > border_trim * 4:
        for y in range(h):
            for x in range(border_trim):
                pix[x, y] = (br, bg, bb, 255)
            for x in range(w - border_trim, w):
                pix[x, y] = (br, bg, bb, 255)
        for x in range(w):
            for y in range(border_trim):
                pix[x, y] = (br, bg, bb, 255)
            for y in range(h - border_trim, h):
                pix[x, y] = (br, bg, bb, 255)

    bright_thresh = 247 if (is_bright and min(br, bg, bb) >= 245) else (255 - tolerance)

    def _is_bg(r: int, g: int, b: int, a: int) -> bool:
        if a == 0:
            return True
        if is_dark:
            return max(r, g, b) <= tolerance
        if is_bright:
            return min(r, g, b) >= bright_thresh
        return (r - br) ** 2 + (g - bg) ** 2 + (b - bb) ** 2 <= tol_sq

    visited = [[False] * w for _ in range(h)]
    queue: deque[tuple[int, int]] = deque()
    for x in range(w):
        queue.append((x, 0))
        queue.append((x, h - 1))
    for y in range(h):
        queue.append((0, y))
        queue.append((w - 1, y))

    while queue:
        x, y = queue.popleft()
        if visited[y][x]:
            continue
        visited[y][x] = True

        r, g, b, a = pix[x, y]
        if _is_bg(r, g, b, a):
            pix[x, y] = (0, 0, 0, 0)
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx]:
                    nr, ng, nb, na = pix[nx, ny]
                    if _is_bg(nr, ng, nb, na):
                        queue.append((nx, ny))

    # 1-pass neutral JPEG halo cleaner on bright backgrounds
    if is_bright:
        to_clear: list[tuple[int, int]] = []
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                r, g, b, a = pix[x, y]
                if a == 0:
                    continue
                if (
                    pix[x - 1, y][3] == 0
                    or pix[x + 1, y][3] == 0
                    or pix[x, y - 1][3] == 0
                    or pix[x, y + 1][3] == 0
                ):
                    if min(r, g, b) >= 215 and (max(r, g, b) - min(r, g, b)) <= 15:
                        to_clear.append((x, y))
        for cx, cy in to_clear:
            pix[cx, cy] = (0, 0, 0, 0)

    # Green-screen chroma fringe removal + edge despill (eliminates neon-green JPEG halos)
    is_green = (bg >= 140 and (bg - max(br, bb)) >= 55)
    if is_green:
        for _ in range(2):
            to_clear_g: list[tuple[int, int]] = []
            for y in range(1, h - 1):
                for x in range(1, w - 1):
                    r, g, b, a = pix[x, y]
                    if a == 0:
                        continue
                    if (
                        pix[x - 1, y][3] == 0
                        or pix[x + 1, y][3] == 0
                        or pix[x, y - 1][3] == 0
                        or pix[x, y + 1][3] == 0
                    ):
                        if g >= 90 and (g - max(r, b)) >= 26:
                            to_clear_g.append((x, y))
            if not to_clear_g:
                break
            for cx, cy in to_clear_g:
                pix[cx, cy] = (0, 0, 0, 0)

        # Despill remaining 1px green tint on silhouette boundary pixels
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                r, g, b, a = pix[x, y]
                if a == 0:
                    continue
                if (
                    pix[x - 1, y][3] == 0
                    or pix[x + 1, y][3] == 0
                    or pix[x, y - 1][3] == 0
                    or pix[x, y + 1][3] == 0
                ):
                    if g > max(r, b) + 12:
                        pix[x, y] = (r, max(r, b), b, a)

    return out


def _solid_bbox(im: Image.Image, alpha_thresh: int = 80) -> tuple[int, int, int, int] | None:
    alpha = im.getchannel("A").point(lambda a: 255 if a >= alpha_thresh else 0)
    return alpha.getbbox()


def binarize_alpha(im: Image.Image, cutoff: int = 128) -> Image.Image:
    """Convert semi-transparent resized edges into crisp 0/255 alpha for Unity pixel shaders."""
    out = im.copy()
    pix = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = pix[x, y]
            if a < cutoff:
                pix[x, y] = (0, 0, 0, 0)
            else:
                pix[x, y] = (r, g, b, 255)
    return out


def _find_connected_components(
    im: Image.Image,
    alpha_thresh: int = 20,
) -> tuple[list[list[int]], list[dict[str, Any]]]:
    """8-connected component labeling on opaque pixels.

    Returns (label_grid, components), where label_grid[y][x] is 0 for transparent
    or 1..N for component id, and components[cid - 1] stores area & bounding box.
    """
    w, h = im.size
    pix = im.load()
    labels = [[0] * w for _ in range(h)]
    components: list[dict[str, Any]] = []
    cid = 0

    for y in range(h):
        row_lbl = labels[y]
        for x in range(w):
            if row_lbl[x] != 0 or pix[x, y][3] <= alpha_thresh:
                continue
            cid += 1
            q: deque[tuple[int, int]] = deque([(x, y)])
            row_lbl[x] = cid
            area = 0
            x0 = x1 = x
            y0 = y1 = y
            sum_x = 0
            while q:
                cx, cy = q.popleft()
                area += 1
                sum_x += cx
                if cx < x0:
                    x0 = cx
                elif cx > x1:
                    x1 = cx
                if cy < y0:
                    y0 = cy
                elif cy > y1:
                    y1 = cy
                for dy in (-1, 0, 1):
                    ny = cy + dy
                    if ny < 0 or ny >= h:
                        continue
                    nrow = labels[ny]
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = cx + dx
                        if 0 <= nx < w and nrow[nx] == 0 and pix[nx, ny][3] > alpha_thresh:
                            nrow[nx] = cid
                            q.append((nx, ny))
            components.append({
                "id": cid,
                "area": area,
                "bbox": (x0, y0, x1 + 1, y1 + 1),
                "cx": sum_x / max(1, area),
            })

    return labels, components


def remove_stray_components(
    im: Image.Image,
    *,
    min_area: int | None = None,
    alpha_thresh: int = 20,
) -> Image.Image:
    """Remove isolated tiny pixel specks / JPEG dust islands using 8-connected components.

    Prevents stray 1~few pixel artifacts near a foot or limb from stretching its bounding box
    or being merged with an adjacent body part.
    """
    w, h = im.size
    if w < 8 or h < 8:
        return im
    if min_area is None:
        min_area = max(16, min(80, int(w * h * 0.00008)))

    labels, comps = _find_connected_components(im, alpha_thresh=alpha_thresh)
    if not comps:
        return im

    max_area = max(c["area"] for c in comps)
    # Never delete everything on tiny sprites
    eff_min = min(min_area, max(1, int(max_area * 0.02)))
    bad_ids = {c["id"] for c in comps if c["area"] < eff_min}
    if not bad_ids:
        return im

    out = im.copy()
    pix = out.load()
    for y in range(h):
        row_lbl = labels[y]
        for x in range(w):
            if row_lbl[x] in bad_ids:
                pix[x, y] = (0, 0, 0, 0)
    return out


def sample_median_color(
    im: Image.Image,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    percentile: float = 0.5,
    fallback: tuple[int, int, int, int] = (128, 128, 128, 255),
) -> tuple[int, int, int, int]:
    """Sample a representative opaque color from a region."""
    pix = im.load()
    samples: list[tuple[int, int, int]] = []
    for y in range(max(0, y0), min(im.height, y1)):
        for x in range(max(0, x0), min(im.width, x1)):
            r, g, b, a = pix[x, y]
            if a > 180:
                samples.append((r, g, b))
    if not samples:
        return fallback
    samples.sort(key=lambda c: c[0] + c[1] + c[2])
    idx = min(len(samples) - 1, max(0, int(len(samples) * percentile)))
    r, g, b = samples[idx]
    return (r, g, b, 255)


# --- Resolution-Independent Column & Joint Segmentation ---

def _detect_horizontal_spans(clean_im: Image.Image, eval_ratio: float = 0.75) -> list[tuple[int, int]]:
    """Detect separated vertical part columns using resolution-proportional thresholds."""
    w, h = clean_im.size
    pix = clean_im.load()
    eval_h = max(1, int(h * eval_ratio))

    proj_thresh = max(2, int(h * 0.006))
    merge_gap = max(4, int(w * 0.015))
    min_col_w = max(4, int(w * 0.012))

    proj = [sum(1 for y in range(eval_h) if pix[x, y][3] > 20) for x in range(w)]
    raw_spans: list[tuple[int, int]] = []
    in_span = False
    start_x = 0
    for x in range(w):
        if proj[x] > proj_thresh and not in_span:
            in_span = True
            start_x = x
        elif proj[x] <= proj_thresh and in_span:
            in_span = False
            raw_spans.append((start_x, x))
    if in_span:
        raw_spans.append((start_x, w))

    merged: list[tuple[int, int]] = []
    for s0, s1 in raw_spans:
        if merged and (s0 - merged[-1][1]) <= merge_gap:
            merged[-1] = (merged[-1][0], s1)
        else:
            merged.append((s0, s1))

    return [(s0, s1) for (s0, s1) in merged if (s1 - s0) >= min_col_w]


def _detect_vertical_blocks(crop_im: Image.Image) -> list[tuple[int, int]]:
    """Detect vertically separated sub-parts (e.g. upper/lower limb across joint gap)."""
    cw, ch = crop_im.size
    pix = crop_im.load()
    row_thresh = max(1, int(cw * 0.03))
    min_block_h = max(4, int(ch * 0.08))

    row_proj = [sum(1 for x in range(cw) if pix[x, y][3] > 20) for y in range(ch)]
    blocks: list[tuple[int, int]] = []
    in_b = False
    sy = 0
    for y in range(ch):
        if row_proj[y] > row_thresh and not in_b:
            in_b = True
            sy = y
        elif row_proj[y] <= row_thresh and in_b:
            in_b = False
            if (y - sy) >= min_block_h:
                blocks.append((sy, y))
    if in_b and (ch - sy) >= min_block_h:
        blocks.append((sy, ch))
    return blocks


def _find_valley_x(clean_im: Image.Image, x_left: int, x_right: int) -> int:
    """Find the safest vertical cut x between x_left and x_right using full-height projection.

    Picks the midpoint of the widest zero-pixel gap (or the lowest-density column if no full gap exists),
    so right-facing boots/sleeves extending past the calf midpoint never get clipped or leak into the next column.
    """
    if x_right <= x_left + 1:
        return (x_left + x_right) // 2
    w, h = clean_im.size
    x0 = max(0, min(w - 1, x_left))
    x1 = max(x0 + 1, min(w, x_right))
    pix = clean_im.load()
    counts = [sum(1 for y in range(h) if pix[x, y][3] > 20) for x in range(x0, x1)]

    # Find widest contiguous zero-count gap
    best_start, best_len = -1, 0
    cur_start, cur_len = -1, 0
    for i, c in enumerate(counts):
        if c == 0:
            if cur_start < 0:
                cur_start = i
            cur_len += 1
            if cur_len > best_len:
                best_start, best_len = cur_start, cur_len
        else:
            cur_start, cur_len = -1, 0
    if best_len > 0:
        return x0 + best_start + best_len // 2

    # Fallback: column with minimum opaque pixels
    min_c = min(counts)
    min_indices = [i for i, c in enumerate(counts) if c == min_c]
    return x0 + min_indices[len(min_indices) // 2]


def _column_bounds(
    spans: list[tuple[int, int]],
    idx: int,
    img_w: int,
    clean_im: Image.Image | None = None,
) -> tuple[int, int]:
    """Compute safe, non-overlapping [x0, x1] bounds for column `idx` using full-height valleys."""
    if idx == 0:
        x0 = 0
    elif clean_im is not None:
        x0 = _find_valley_x(clean_im, spans[idx - 1][1], spans[idx][0])
    else:
        x0 = (spans[idx - 1][1] + spans[idx][0]) // 2

    if idx == len(spans) - 1:
        # Cap right edge of last column so bottom-right AI watermarks are excluded
        col_w = max(1, spans[idx][1] - spans[idx][0])
        x1 = min(img_w, spans[idx][1] + int(col_w * 0.80))
    elif clean_im is not None:
        x1 = _find_valley_x(clean_im, spans[idx][1], spans[idx + 1][0])
    else:
        x1 = (spans[idx][1] + spans[idx + 1][0]) // 2
    return x0, x1


def _build_column_extractor(
    clean_im: Image.Image,
    spans: list[tuple[int, int]],
):
    """Build a connected-component-aware column extractor for disassembled sheets.

    Assigns each 8-connected contour island to its owning column based on horizontal
    overlap with column spans, preventing neighboring toes/sleeves or stray edge pixels
    from leaking across column boundaries. If a single contour physically bridges 2+
    columns, falls back to the full-height valley cut only for that bridging contour.
    """
    w, h = clean_im.size
    n_cols = len(spans)
    labels, comps = _find_connected_components(clean_im, alpha_thresh=20)
    col_bounds = [_column_bounds(spans, i, w, clean_im) for i in range(n_cols)]

    # Classify each connected component: owned by a single column index, or -1 (bridging)
    comp_owner: dict[int, int] = {}
    for c in comps:
        cid = c["id"]
        cx0, _, cx1, _ = c["bbox"]
        cw = max(1, cx1 - cx0)

        overlaps: list[tuple[int, int]] = []
        for idx, (s0, s1) in enumerate(spans):
            ov = max(0, min(cx1, s1) - max(cx0, s0))
            overlaps.append((ov, idx))

        # Check if this single contour significantly spans across >= 2 distinct columns
        strong_cols = [
            idx for ov, idx in overlaps
            if ov >= max(6, int((spans[idx][1] - spans[idx][0]) * 0.25))
            and ov >= max(6, int(cw * 0.15))
        ]
        if len(strong_cols) >= 2:
            comp_owner[cid] = -1  # bridging contour -> clip by valley bounds
            continue

        best_ov, best_idx = max(overlaps, key=lambda t: t[0])
        if best_ov > 0:
            comp_owner[cid] = best_idx
        else:
            # Component lies in a gap between spans -> assign to nearest span center
            ccx = c["cx"]
            best_idx = min(
                range(n_cols),
                key=lambda i: abs(ccx - 0.5 * (spans[i][0] + spans[i][1])),
            )
            comp_owner[cid] = best_idx

    src_pix = clean_im.load()

    def _extract_col(col_idx: int) -> Image.Image:
        bx0, bx1 = col_bounds[col_idx]
        # Compute tight horizontal span covering both valley bounds and any owned component
        ex0, ex1 = bx0, bx1
        owned_ids: set[int] = set()
        for c in comps:
            cid = c["id"]
            if comp_owner.get(cid) == col_idx:
                owned_ids.add(cid)
                cx0, _, cx1, _ = c["bbox"]
                if cx0 < ex0:
                    ex0 = cx0
                if cx1 > ex1:
                    ex1 = cx1

        ex0 = max(0, ex0)
        ex1 = min(w, max(ex0 + 1, ex1))
        out = Image.new("RGBA", (ex1 - ex0, h), (0, 0, 0, 0))
        dst_pix = out.load()

        for y in range(h):
            row_lbl = labels[y]
            for x in range(ex0, ex1):
                lbl = row_lbl[x]
                if lbl == 0:
                    continue
                owner = comp_owner.get(lbl, -1)
                if owner == col_idx or (owner == -1 and bx0 <= x < bx1):
                    dst_pix[x - ex0, y] = src_pix[x, y]
        return out

    return _extract_col


def segment_disassembled_sheet(
    clean_im: Image.Image,
    spans: list[tuple[int, int]] | None = None,
) -> dict[str, Image.Image]:
    """Segment a horizontally disassembled sprite sheet (4, 5, or 6 columns)."""
    w, h = clean_im.size
    if spans is None:
        spans = _detect_horizontal_spans(clean_im)

    if len(spans) < 4:
        return segment_standing_character(clean_im)

    if len(spans) >= 6:
        idx_map = {"head": 0, "arm_l": 1, "torso": 2, "arm_r": 3, "leg_l": 4, "leg_r": 5}
    elif len(spans) == 5:
        idx_map = {"head": 0, "arm_l": 1, "torso": 2, "arm_r": 1, "leg_l": 3, "leg_r": 4}
    else:
        idx_map = {"head": 0, "arm_l": 1, "torso": 2, "arm_r": 1, "leg_l": 3, "leg_r": 3}

    extract_col = _build_column_extractor(clean_im, spans)

    # 1. Head
    head_col = extract_col(idx_map["head"])
    head_bb = head_col.getchannel("A").getbbox()
    if head_bb:
        head_col = head_col.crop(head_bb)
    # Trim abnormally tall vertical appendages below the head silhouette
    if head_col.height > head_col.width * 1.6:
        raw_head = head_col.crop((0, 0, head_col.width, min(head_col.height, int(head_col.width * 1.15))))
    else:
        raw_head = head_col

    # 2. Torso (shared horizontal coordinate frame for Upper/Middle/LowerBody)
    torso_col = extract_col(idx_map["torso"])
    t_bb = _solid_bbox(torso_col)
    if t_bb:
        torso_col = torso_col.crop(t_bb)
    t_blocks = _detect_vertical_blocks(torso_col)
    if t_blocks:
        torso_col = torso_col.crop((0, t_blocks[0][0], torso_col.width, t_blocks[-1][1]))
    th = max(3, torso_col.height)
    ty1 = max(1, int(th * 0.345))
    ty2 = max(ty1 + 1, int(th * 0.690))
    raw_ub = torso_col.crop((0, 0, torso_col.width, ty1))
    raw_mb = torso_col.crop((0, ty1, torso_col.width, ty2))
    raw_lb = torso_col.crop((0, ty2, torso_col.width, torso_col.height))

    # 3. Arms
    def _slice_arm(col_idx: int) -> tuple[Image.Image, Image.Image]:
        arm_crop = extract_col(col_idx)
        abb = arm_crop.getchannel("A").getbbox()
        if abb:
            arm_crop = arm_crop.crop(abb)
        v_blocks = _detect_vertical_blocks(arm_crop)
        if len(v_blocks) >= 2:
            u_arm = arm_crop.crop((0, v_blocks[0][0], arm_crop.width, v_blocks[0][1]))
            l_arm = arm_crop.crop((0, v_blocks[1][0], arm_crop.width, v_blocks[1][1]))
        else:
            ah = max(2, arm_crop.height)
            mid = max(1, int(ah * 0.50))
            u_arm = arm_crop.crop((0, 0, arm_crop.width, mid))
            l_arm = arm_crop.crop((0, mid, arm_crop.width, arm_crop.height))
        return u_arm, l_arm

    raw_arm_b, raw_hand_b = _slice_arm(idx_map["arm_l"])
    raw_arm_f, raw_hand_f = _slice_arm(idx_map["arm_r"])

    # 4. Legs
    def _slice_leg(col_idx: int) -> tuple[Image.Image, Image.Image, Image.Image]:
        leg_crop = extract_col(col_idx)
        lbb = leg_crop.getchannel("A").getbbox()
        if lbb:
            leg_crop = leg_crop.crop(lbb)
        v_blocks = _detect_vertical_blocks(leg_crop)
        if len(v_blocks) >= 3:
            thigh = leg_crop.crop((0, v_blocks[0][0], leg_crop.width, v_blocks[0][1]))
            calf = leg_crop.crop((0, v_blocks[1][0], leg_crop.width, v_blocks[1][1]))
            foot = leg_crop.crop((0, v_blocks[2][0], leg_crop.width, v_blocks[2][1]))
        elif len(v_blocks) == 2:
            thigh = leg_crop.crop((0, v_blocks[0][0], leg_crop.width, v_blocks[0][1]))
            lower = leg_crop.crop((0, v_blocks[1][0], leg_crop.width, v_blocks[1][1]))
            lph = max(2, lower.height)
            calf = lower.crop((0, 0, lower.width, max(1, int(lph * 0.76))))
            foot = lower.crop((0, min(lph - 1, int(lph * 0.74)), lower.width, lower.height))
        else:
            lh = max(3, leg_crop.height)
            thigh = leg_crop.crop((0, 0, leg_crop.width, max(1, int(lh * 0.45))))
            calf = leg_crop.crop((0, max(1, int(lh * 0.45)), leg_crop.width, max(2, int(lh * 0.84))))
            foot = leg_crop.crop((0, min(lh - 1, int(lh * 0.82)), leg_crop.width, leg_crop.height))
        return thigh, calf, foot

    raw_leg_f, raw_lleg_f, raw_foot_f = _slice_leg(idx_map["leg_l"])
    raw_leg_b, raw_lleg_b, raw_foot_b = _slice_leg(idx_map["leg_r"])

    return {
        "Head": raw_head,
        "UpperBody": raw_ub,
        "MiddleBody": raw_mb,
        "LowerBody": raw_lb,
        "LegF": raw_leg_f,
        "LowerLegF": raw_lleg_f,
        "FootF": raw_foot_f,
        "LegB": raw_leg_b,
        "LowerLegB": raw_lleg_b,
        "FootB": raw_foot_b,
        "ArmF": raw_arm_f,
        "HandF": raw_hand_f,
        "ArmB": raw_arm_b,
        "HandB": raw_hand_b,
    }


def segment_standing_character(char_im: Image.Image) -> dict[str, Image.Image]:
    """Segment a single standing full-body character into the 14 Melon Playground parts."""
    bbox = char_im.getchannel("A").getbbox() or (0, 0, char_im.width, char_im.height)
    cropped = char_im.crop(bbox)
    cw, ch = max(4, cropped.width), max(6, cropped.height)
    if cropped.size != (cw, ch):
        cropped = cropped.resize((cw, ch), Image.Resampling.NEAREST)

    head_h = max(1, int(ch * 0.22))
    raw_head = cropped.crop((int(cw * 0.15), 0, max(int(cw * 0.15) + 1, int(cw * 0.85)), head_h))

    torso_x0 = int(cw * 0.20)
    torso_x1 = max(torso_x0 + 1, int(cw * 0.80))
    ub_y1 = max(head_h + 1, int(ch * 0.43))
    mb_y1 = max(ub_y1 + 1, int(ch * 0.62))
    lb_y1 = max(mb_y1 + 1, int(ch * 0.75))

    raw_ub = cropped.crop((torso_x0, head_h, torso_x1, ub_y1))
    raw_mb = cropped.crop((torso_x0, ub_y1, torso_x1, mb_y1))
    raw_lb = cropped.crop((torso_x0, mb_y1, torso_x1, lb_y1))

    left_arm_region = cropped.crop((0, head_h, max(1, int(cw * 0.35)), lb_y1))
    has_left_arm = left_arm_region.getchannel("A").getextrema()[1] > 20
    arm_crop = left_arm_region if has_left_arm else cropped.crop((int(cw * 0.05), head_h, max(int(cw * 0.05) + 1, int(cw * 0.40)), lb_y1))
    ah = max(2, arm_crop.height)
    raw_arm = arm_crop.crop((0, 0, arm_crop.width, max(1, int(ah * 0.50))))
    raw_hand = arm_crop.crop((0, max(1, int(ah * 0.50)), arm_crop.width, arm_crop.height))

    leg_region = cropped.crop((0, mb_y1, cw, ch))
    lh = max(3, leg_region.height)
    raw_thigh = leg_region.crop((0, 0, cw, max(1, int(lh * 0.48))))
    raw_calf = leg_region.crop((0, max(1, int(lh * 0.48)), cw, max(2, int(lh * 0.84))))
    raw_foot = leg_region.crop((0, min(lh - 1, int(lh * 0.82)), cw, leg_region.height))

    return {
        "Head": raw_head,
        "UpperBody": raw_ub,
        "MiddleBody": raw_mb,
        "LowerBody": raw_lb,
        "LegF": raw_thigh,
        "LowerLegF": raw_calf,
        "FootF": raw_foot,
        "LegB": raw_thigh,
        "LowerLegB": raw_calf,
        "FootB": raw_foot,
        "ArmF": raw_arm,
        "HandF": raw_hand,
        "ArmB": raw_arm,
        "HandB": raw_hand,
    }


def segment_character(im: Image.Image, mode: str = "auto") -> tuple[dict[str, Image.Image], str, int]:
    """Segment character image and return (parts, detected_mode, detected_columns)."""
    spans = _detect_horizontal_spans(im)
    if mode == "sheet":
        return segment_disassembled_sheet(im, spans=spans), "sheet", len(spans)
    if mode == "standing":
        return segment_standing_character(im), "standing", len(spans)

    if len(spans) >= 4:
        return segment_disassembled_sheet(im, spans=spans), "sheet", len(spans)
    return segment_standing_character(im), "standing", len(spans)


# --- General Joint Seam Optimizations ---

def apply_seamless_neck_bridge(parts: dict[str, Image.Image]) -> None:
    """Color-agnostic neck & collar seam flattening for clean ragdoll head rotation."""
    head_im = parts["Head"].copy()
    hw, hh = head_im.size
    hpix = head_im.load()
    x_min, x_max = int(hw * 0.32), int(hw * 0.68)

    fallback_neck = sample_median_color(head_im, x_min, int(hh * 0.72), x_max, hh, percentile=0.5)
    for x in range(x_min, x_max):
        lowest_y = -1
        for y in range(hh - 1, -1, -1):
            if hpix[x, y][3] > 80:
                lowest_y = y
                break
        if int(hh * 0.55) <= lowest_y < hh - 1:
            col = hpix[x, lowest_y] if hpix[x, lowest_y][3] > 180 else fallback_neck
            shade = (int(col[0] * 0.88), int(col[1] * 0.88), int(col[2] * 0.88), 255)
            for y in range(lowest_y + 1, hh):
                hpix[x, y] = shade if x in (x_min, x_max - 1) else (col[0], col[1], col[2], 255)
    parts["Head"] = head_im

    ub_im = parts["UpperBody"].copy()
    uw, uh = ub_im.size
    upix = ub_im.load()
    ux_min, ux_max = int(uw * 0.24), int(uw * 0.72)
    max_dip = max(3, int(uh * 0.16))
    for x in range(ux_min, ux_max):
        highest_y = -1
        for y in range(uh):
            if upix[x, y][3] > 80:
                highest_y = y
                break
        if 0 < highest_y <= max_dip:
            fill_col = upix[x, highest_y]
            for y in range(0, highest_y):
                upix[x, y] = fill_col
    parts["UpperBody"] = ub_im


def apply_smart_hip_underfill(parts: dict[str, Image.Image]) -> None:
    """Fill hollow bottom-center gaps in LowerBody (e.g. split hems) using upper-leg tone."""
    lb_im = parts["LowerBody"].copy()
    leg_im = parts["LegF"]
    lw, lh = lb_im.size
    lpix = lb_im.load()

    lx_min, lx_max = int(lw * 0.24), int(lw * 0.76)
    top_solid = sum(1 for x in range(lx_min, lx_max) if lpix[x, int(lh * 0.25)][3] > 120)
    bot_empty = sum(1 for x in range(lx_min, lx_max) if lpix[x, lh - 1][3] < 120)
    span_w = max(1, lx_max - lx_min)
    if top_solid < span_w * 0.5 or bot_empty < span_w * 0.25:
        return

    base_col = sample_median_color(leg_im, 0, 0, leg_im.width, max(1, leg_im.height // 2), percentile=0.35)
    base_shade = (int(base_col[0] * 0.80), int(base_col[1] * 0.80), int(base_col[2] * 0.80), 255)

    for x in range(lx_min, lx_max):
        for y in range(int(lh * 0.40), lh):
            if lpix[x, y][3] < 120:
                lpix[x, y] = base_shade if x in (lx_min, lx_max - 1) else base_col
    parts["LowerBody"] = lb_im


def _sample_interior_column_color(
    pix: Any,
    x: int,
    edge_y: int,
    step_y: int,
    height: int,
    fallback: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Walk inward from a silhouette boundary pixel, skipping 1-3px dark outline pixels
    so joint bridges fill with actual skin/cloth color instead of extruding a grey/black border."""
    best = pix[x, edge_y]
    for d in range(1, 7):
        sy = edge_y + step_y * d
        if sy < 0 or sy >= height:
            break
        r, g, b, a = pix[x, sy]
        if a <= 180:
            break
        best = (r, g, b, 255)
        # Stop as soon as we pass a dark/neutral outline pixel (luma > 105) or reach depth 3+
        luma = (r * 299 + g * 587 + b * 114) // 1000
        if d >= 2 and luma > 105:
            return (r, g, b, 255)
    if best[3] > 180:
        luma = (best[0] * 299 + best[1] * 587 + best[2] * 114) // 1000
        if luma <= 95:
            return fallback
        return (best[0], best[1], best[2], 255)
    return fallback


def apply_limb_joint_bridge(parts: dict[str, Image.Image]) -> None:
    """Extend upper/lower limb joint faces across elbow, knee, and ankle gaps using interior tones."""
    pairs = [
        ("ArmF", "HandF", 0.08, 0.08),
        ("ArmB", "HandB", 0.08, 0.08),
        ("LegF", "LowerLegF", 0.08, 0.08),
        ("LegB", "LowerLegB", 0.08, 0.08),
        ("LowerLegF", "FootF", 0.06, 0.08),
        ("LowerLegB", "FootB", 0.06, 0.08),
    ]
    for upper_k, lower_k, u_ratio, l_ratio in pairs:
        # 1. Extend bottom of upper limb (Arm / Leg / LowerLeg)
        u_im = parts[upper_k]
        uw, uh = u_im.size
        u_pad = max(2, round(uh * u_ratio))
        u_fallback = sample_median_color(u_im, 0, max(0, int(uh * 0.65)), uw, max(1, uh - 2), percentile=0.65)
        u_new = Image.new("RGBA", (uw, uh + u_pad), (0, 0, 0, 0))
        u_new.paste(u_im, (0, 0))
        upix = u_new.load()
        scan_lim = max(3, int(uh * 0.18))
        # Find opaque horizontal span near bottom so outer 1px black side outlines stay crisp
        u_xs = [
            x for x in range(uw)
            if any(upix[x, y][3] > 80 for y in range(max(0, uh - scan_lim), uh))
        ]
        u_xmin, u_xmax = (u_xs[0], u_xs[-1]) if u_xs else (0, uw - 1)
        for x in range(uw):
            lowest_y = -1
            for y in range(uh - 1, -1, -1):
                if upix[x, y][3] > 80:
                    lowest_y = y
                    break
            if lowest_y >= uh - scan_lim:
                is_side_edge = (x == u_xmin or x == u_xmax) and (u_xmax - u_xmin >= 4)
                if is_side_edge:
                    col = upix[x, lowest_y]
                else:
                    col = _sample_interior_column_color(upix, x, lowest_y, -1, uh, u_fallback)
                # Overwrite bottom-edge horizontal outline row too so no grey seam line splits the limb
                start_fill = max(0, lowest_y - 1) if not is_side_edge else lowest_y
                for y in range(start_fill, uh + u_pad):
                    upix[x, y] = (col[0], col[1], col[2], 255)
        parts[upper_k] = u_new

        # 2. Extend top of lower limb (Hand / LowerLeg / Foot)
        l_im = parts[lower_k]
        lw, lh = l_im.size
        l_pad = max(1, round(lh * l_ratio))
        l_fallback = sample_median_color(l_im, 0, min(lh - 1, 2), lw, max(2, int(lh * 0.35)), percentile=0.65)
        l_new = Image.new("RGBA", (lw, lh + l_pad), (0, 0, 0, 0))
        l_new.paste(l_im, (0, l_pad))
        lpix = l_new.load()
        scan_lim_l = max(3, int(lh * 0.18))
        l_xs = [
            x for x in range(lw)
            if any(lpix[x, y][3] > 80 for y in range(l_pad, min(lh + l_pad, l_pad + scan_lim_l)))
        ]
        l_xmin, l_xmax = (l_xs[0], l_xs[-1]) if l_xs else (0, lw - 1)
        for x in range(lw):
            highest_y = -1
            for y in range(l_pad, lh + l_pad):
                if lpix[x, y][3] > 80:
                    highest_y = y
                    break
            if 0 <= highest_y <= l_pad + scan_lim_l:
                is_side_edge = (x == l_xmin or x == l_xmax) and (l_xmax - l_xmin >= 4)
                if is_side_edge:
                    col = lpix[x, highest_y]
                else:
                    col = _sample_interior_column_color(lpix, x, highest_y, +1, lh + l_pad, l_fallback)
                end_fill = min(lh + l_pad - 1, highest_y + 1) if not is_side_edge else highest_y
                for y in range(0, end_fill + 1):
                    lpix[x, y] = (col[0], col[1], col[2], 255)
        parts[lower_k] = l_new


# --- Flesh & Bone Anatomy Generator ---

def generate_anatomy_layers(
    parts: dict[str, Image.Image],
) -> tuple[dict[str, Image.Image], dict[str, Image.Image]]:
    """Procedurally generate silhouette-matched Flesh (secondTextures) and Bone (thirdTextures)."""
    flesh_parts: dict[str, Image.Image] = {}
    bone_parts: dict[str, Image.Image] = {}

    c_meat = (212, 146, 134, 255)
    c_meat_shade = (186, 122, 112, 255)
    c_bone = (244, 242, 236, 255)
    c_bone_shade = (212, 208, 200, 255)
    c_socket = (52, 48, 46, 255)

    for name in LIVING_PART_NAMES:
        base_im = parts[name]
        bw, bh = base_im.size
        bpix = base_im.load()

        flesh_im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        bone_im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        fpix = flesh_im.load()
        bopix = bone_im.load()
        cx = bw // 2
        rib_step = max(3, bh // 12)

        for y in range(bh):
            for x in range(bw):
                if bpix[x, y][3] <= 40:
                    continue
                fpix[x, y] = c_meat_shade if (x + y) % 3 == 0 else c_meat

                if name == "Head":
                    if abs(x - int(bw * 0.62)) <= max(1, bw // 24) and abs(y - int(bh * 0.46)) <= max(1, bh // 24):
                        bopix[x, y] = c_socket
                    elif y >= bh - max(2, bh // 12) and abs(x - cx) <= max(2, bw // 8):
                        bopix[x, y] = c_bone_shade
                    else:
                        bopix[x, y] = c_bone
                elif "Body" in name:
                    if abs(x - cx) <= max(1, bw // 16):
                        bopix[x, y] = c_bone
                    elif y % rib_step == 0 and int(bw * 0.15) <= x <= int(bw * 0.85):
                        bopix[x, y] = c_bone_shade
                else:
                    if abs(x - cx) <= max(1, bw // 12) or y in (0, 1, bh - 2, bh - 1):
                        bopix[x, y] = c_bone

        flesh_parts[name] = flesh_im
        bone_parts[name] = bone_im

    return flesh_parts, bone_parts


# --- Icon Generator ---

def generate_mod_icon(head_im: Image.Image) -> bytes:
    """Generate a crisp 37x32 Melon Playground mod card icon."""
    icon = Image.new("RGBA", (37, 32), (0, 0, 0, 0))
    pix = icon.load()
    for y in range(32):
        for x in range(37):
            if (x in (0, 36)) and (y in (0, 31)):
                continue
            is_edge = x in (0, 36) or y in (0, 31)
            pix[x, y] = (78, 84, 96, 255) if is_edge else (36, 40, 48, 255)

    scaled_head = head_im.resize((20, 20), Image.Resampling.LANCZOS)
    icon.paste(scaled_head, (8, 6), scaled_head)
    return _png_bytes(icon)


# --- Standalone Built-in Preview Renderer ---

def _paste_rotated_pivot(
    canvas: Image.Image,
    im: Image.Image,
    pivot_local: tuple[float, float],
    pivot_world: tuple[float, float],
    angle_deg: float,
) -> None:
    """Rotate `im` CCW by `angle_deg` and paste so `pivot_local` lands on `pivot_world`."""
    if abs(angle_deg) < 1e-3:
        px = round(pivot_world[0] - pivot_local[0])
        py = round(pivot_world[1] - pivot_local[1])
        canvas.paste(im, (px, py), im)
        return

    rot = im.rotate(angle_deg, resample=Image.Resampling.NEAREST, expand=True)
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    vx = pivot_local[0] - im.width / 2.0
    vy = pivot_local[1] - im.height / 2.0
    rvx = vx * cos_a + vy * sin_a
    rvy = -vx * sin_a + vy * cos_a

    px = round(pivot_world[0] - (rot.width / 2.0 + rvx))
    py = round(pivot_world[1] - (rot.height / 2.0 + rvy))
    canvas.paste(rot, (px, py), rot)


def _draw_figure_on_canvas(
    canvas: Image.Image,
    parts: dict[str, Image.Image],
    cx: int,
    top_y: int,
    ppm: float,
    global_ppu: float | None = None,
    part_ppus: dict[str, float] | None = None,
) -> None:
    """Draw the assembled character in a clear spread-out 大-shape pose so all 4 limbs are unobstructed."""
    def _scale(name: str) -> Image.Image:
        im = parts[name]
        if part_ppus and name in part_ppus and part_ppus[name] > 0:
            ppu = part_ppus[name]
        elif global_ppu and global_ppu > 0:
            ppu = global_ppu
        else:
            ppu = im.height / TARGET_PHYS_HEIGHTS[name]
        tw = max(1, round((im.width / ppu) * ppm))
        th = max(1, round((im.height / ppu) * ppm))
        return im.resize((tw, th), Image.Resampling.NEAREST)

    s = {k: _scale(k) for k in LIVING_PART_NAMES}

    y_head = top_y
    y_ub = y_head + s["Head"].height
    y_mb = y_ub + s["UpperBody"].height
    y_lb = y_mb + s["MiddleBody"].height

    # Compute shoulder & hip anchor offsets from actual opaque torso width (not flared skirt padding)
    ub_bb = s["UpperBody"].getchannel("A").getbbox()
    ub_opaque_w = (ub_bb[2] - ub_bb[0]) if ub_bb else s["UpperBody"].width
    y_shoulder = y_ub + max(4, int(s["UpperBody"].height * 0.22))
    sh_dx = max(6, int(ub_opaque_w * 0.42))
    y_hip = y_lb + s["LowerBody"].height - max(2, int(s["LowerBody"].height * 0.14))
    hip_dx = max(4, int(min(s["LowerBody"].width, ub_opaque_w) * 0.26))

    def _draw_arm(arm_k: str, hand_k: str, root_x: float, root_y: float, angle_deg: float) -> None:
        arm_im = s[arm_k]
        hand_im = s[hand_k]
        rad = math.radians(angle_deg)
        # Pivot slightly inside upper arm top so shoulder joins cleanly
        arm_piv = (arm_im.width / 2.0, max(2.0, arm_im.height * 0.10))
        _paste_rotated_pivot(canvas, arm_im, arm_piv, (root_x, root_y), angle_deg)
        seg_len = arm_im.height * 0.80
        elbow_x = root_x + seg_len * math.sin(rad)
        elbow_y = root_y + seg_len * math.cos(rad)
        hand_piv = (hand_im.width / 2.0, max(2.0, hand_im.height * 0.08))
        _paste_rotated_pivot(canvas, hand_im, hand_piv, (elbow_x, elbow_y), angle_deg)

    def _draw_leg(leg_k: str, lleg_k: str, foot_k: str, root_x: float, root_y: float, angle_deg: float) -> None:
        leg_im = s[leg_k]
        lleg_im = s[lleg_k]
        foot_im = s[foot_k]
        rad = math.radians(angle_deg)
        thigh_piv = (leg_im.width / 2.0, max(2.0, leg_im.height * 0.08))
        _paste_rotated_pivot(canvas, leg_im, thigh_piv, (root_x, root_y), angle_deg)

        thigh_len = leg_im.height * 0.84
        knee_x = root_x + thigh_len * math.sin(rad)
        knee_y = root_y + thigh_len * math.cos(rad)
        shin_piv = (lleg_im.width / 2.0, max(2.0, lleg_im.height * 0.08))
        _paste_rotated_pivot(canvas, lleg_im, shin_piv, (knee_x, knee_y), angle_deg)

        shin_len = lleg_im.height * 0.86
        ankle_x = knee_x + shin_len * math.sin(rad)
        ankle_y = knee_y + shin_len * math.cos(rad)
        # Align foot heel under shin axis
        foot_piv = (min(foot_im.width * 0.38, lleg_im.width * 0.50), max(2.0, foot_im.height * 0.14))
        _paste_rotated_pivot(canvas, foot_im, foot_piv, (ankle_x, ankle_y), angle_deg)

    # Back limbs (spread left)
    _draw_arm("ArmB", "HandB", cx - sh_dx, y_shoulder, angle_deg=-52.0)
    _draw_leg("LegB", "LowerLegB", "FootB", cx - hip_dx, y_hip, angle_deg=-20.0)

    # Core torso + head (upright center)
    for name, py in (("LowerBody", y_lb), ("MiddleBody", y_mb), ("UpperBody", y_ub), ("Head", y_head)):
        canvas.paste(s[name], (cx - s[name].width // 2, py), s[name])

    # Front limbs (spread right)
    _draw_leg("LegF", "LowerLegF", "FootF", cx + hip_dx, y_hip, angle_deg=20.0)
    _draw_arm("ArmF", "HandF", cx + sh_dx, y_shoulder, angle_deg=52.0)


def render_previews_bytes(
    parts: dict[str, Image.Image],
    flesh_parts: dict[str, Image.Image],
    bone_parts: dict[str, Image.Image],
    icon_bytes: bytes,
    global_ppu: float | None = None,
    part_ppus: dict[str, float] | None = None,
) -> tuple[bytes, bytes]:
    """Render assembled preview and 3-layer anatomy preview PNG bytes."""

    def _make_bg(w: int, h: int) -> Image.Image:
        bg = Image.new("RGBA", (w, h), (30, 33, 42, 255))
        draw = ImageDraw.Draw(bg)
        for gx in range(0, w, 40):
            draw.line([(gx, 0), (gx, h)], fill=(44, 48, 60, 255), width=1)
        for gy in range(0, h, 40):
            draw.line([(0, gy), (w, gy)], fill=(44, 48, 60, 255), width=1)
        return bg

    icon_im = Image.open(io.BytesIO(icon_bytes)).resize((74, 64), Image.Resampling.NEAREST)

    c1 = _make_bg(520, 620)
    _draw_figure_on_canvas(c1, parts, cx=260, top_y=95, ppm=240.0, global_ppu=global_ppu, part_ppus=part_ppus)
    c1.paste(icon_im, (16, 16), icon_im)
    prev_bytes = _png_bytes(c1.convert("RGB"))

    c2 = _make_bg(920, 620)
    _draw_figure_on_canvas(c2, parts, cx=175, top_y=105, ppm=215.0, global_ppu=global_ppu, part_ppus=part_ppus)
    _draw_figure_on_canvas(c2, flesh_parts, cx=460, top_y=105, ppm=215.0, global_ppu=global_ppu, part_ppus=part_ppus)
    _draw_figure_on_canvas(c2, bone_parts, cx=745, top_y=105, ppm=215.0, global_ppu=global_ppu, part_ppus=part_ppus)
    c2.paste(icon_im, (16, 16), icon_im)
    anat_bytes = _png_bytes(c2.convert("RGB"))

    return prev_bytes, anat_bytes


# --- Melmod File Builder ---

def build_melmod_bytes(
    *,
    name: str,
    unique_id: str | None = None,
    icon_png_bytes: bytes,
    parts: dict[str, Image.Image],
    flesh_parts: dict[str, Image.Image] | None = None,
    bone_parts: dict[str, Image.Image] | None = None,
    blood_color: tuple[float, float, float, float] = (0.85, 0.12, 0.12, 1.0),
    global_ppu: float | None = None,
    part_ppus: dict[str, float] | None = None,
) -> bytes:
    """Build a valid Melon Playground convertVersion: 2 .melmod JSON payload as UTF-8 bytes."""
    safe_uid_base = "".join(c if c.isalnum() or c == "_" else "_" for c in name.lower().replace(" ", "_")).strip("_") or "skin"
    uid = unique_id or f"{safe_uid_base}_{uuid.uuid4().hex[:8]}"
    manifest_id = str(uuid.uuid4())

    parts_list: list[dict[str, Any]] = []
    second_textures: list[str] = []
    third_textures: list[str] = []

    for name_key in LIVING_PART_NAMES:
        img = parts[name_key]
        raw_png = _png_bytes(img)
        if part_ppus and name_key in part_ppus and part_ppus[name_key] > 0:
            ppu = round(part_ppus[name_key], 1)
            phys_h = img.height / ppu
        elif global_ppu and global_ppu > 0:
            ppu = round(global_ppu, 1)
            phys_h = img.height / ppu
        else:
            phys_h = TARGET_PHYS_HEIGHTS.get(name_key, 0.20)
            ppu = round(img.height / phys_h, 1)

        col_dict = {
            "colliderIndex": 0,
            "materialIndex": 2,
            "position": {"x": 0.0, "y": 0.0},
            "size": {"x": round(img.width / ppu, 3), "y": round(phys_h, 3)},
            "IsTrigger": False,
            "points": [],
            "Id": {"Value": str(uuid.uuid4())},
        }

        parts_list.append(
            {
                "mainTexture": encode_ap_hex(raw_png),
                "pixelsPerUnit": ppu,
                "mainTextureWidth": img.width,
                "mainTextureHeight": img.height,
                "collidersJson": [json.dumps(col_dict, ensure_ascii=False)],
                "glowMap": [],
                "grabPosition": {"x": 0.0, "y": 0.0, "z": 0.0},
                "canBeTaken": False,
                "canGlow": False,
                "canBurn": True,
                "canFloat": True,
                "RotateViaPointer": False,
            }
        )

        second_textures.append(
            encode_ap_hex(_png_bytes(flesh_parts[name_key])) if (flesh_parts and name_key in flesh_parts) else ""
        )
        third_textures.append(
            encode_ap_hex(_png_bytes(bone_parts[name_key])) if (bone_parts and name_key in bone_parts) else ""
        )

    scripts_data = [
        {
            "ExplosiveModels": [],
            "BladeModels": [],
            "SprayModels": [],
            "ItemThrowerModels": [],
            "GrabModels": [
                {
                    "Id": {"Value": ""},
                    "IsNull": False,
                    "IsCustomModel": True,
                    "UiOrderIndex": 0,
                    "GrabLocalPoint": {"SpawnPosition": {"x": 0.0, "y": -0.08}, "Path": ""},
                }
            ],
            "EmptyBlocks": [],
            "Path": path,
        }
        for path in ("Head/UpperBody/ArmB/HandB", "Head/UpperBody/ArmF/HandF")
    ]

    mod_data = {
        "convertVersion": 2,
        "isActivated": True,
        "uniqueId": uid,
        "category": "Living",
        "customCategory": "",
        "modType": 1,
        "type": "Living",
        "icon": list(icon_png_bytes),
        "iconWidth": 37,
        "iconHeight": 32,
        "parts": parts_list,
        "modHuman": [
            {
                "canBlink": True,
                "eyeLid": {"r": 0.85, "g": 0.85, "b": 0.85, "a": 1.0},
                "bloodColor": {
                    "r": blood_color[0],
                    "g": blood_color[1],
                    "b": blood_color[2],
                    "a": blood_color[3],
                },
                "eyePos": [],
                "secondTextures": second_textures,
                "thirdTextures": third_textures,
            }
        ],
        "modFirearms": [],
        "metadata": {"ManifestId": manifest_id, "Name": name},
        "colorData": [],
        "ScriptsData": scripts_data,
    }

    return json.dumps(mod_data, indent=2, ensure_ascii=False).encode("utf-8")


# --- In-Memory Conversion Entry Point ---

def convert_image_bytes(
    image_bytes: bytes,
    *,
    name: str = "Custom Character",
    mode: str = "auto",
    res_mode: str = "hd",
    bg_hint: str = "auto",
    tolerance: int = 28,
    blood_color: tuple[float, float, float, float] = (0.85, 0.12, 0.12, 1.0),
    flip_horizontal: bool = False,
    pixel_art_nearest: bool = False,
    crisp_alpha: bool = True,
    neck_bridge: bool = True,
    hip_fill: bool = True,
    width_scale: float = 1.0,
    part_scales: dict[str, Any] | None = None,
    include_previews: bool = True,
    include_parts: bool = True,
) -> dict[str, Any]:
    """Convert raw uploaded image bytes into .melmod bytes + optional previews & 14 parts."""
    raw_im = Image.open(io.BytesIO(image_bytes))
    raw_im.load()

    # Cap extremely large inputs to keep BFS & memory fast on lightweight servers
    if max(raw_im.width, raw_im.height) > MAX_PROCESS_DIM:
        scale = MAX_PROCESS_DIM / max(raw_im.width, raw_im.height)
        new_size = (max(1, int(raw_im.width * scale)), max(1, int(raw_im.height * scale)))
        raw_im = raw_im.resize(new_size, Image.Resampling.LANCZOS)

    clean_im = remove_background(raw_im, bg_hint=bg_hint, tolerance=tolerance)
    clean_im = remove_stray_components(clean_im)
    raw_parts, detected_mode, detected_columns = segment_character(clean_im, mode=mode)

    if flip_horizontal:
        raw_parts = {k: v.transpose(Image.Transpose.FLIP_LEFT_RIGHT) for k, v in raw_parts.items()}

    # Unified Global-Scale Resample (true to real relative sizes & horizontal alignment)
    res_filter = Image.Resampling.NEAREST if pixel_art_nearest else Image.Resampling.LANCZOS

    # Keep each vertical chain in its own shared horizontal coordinate frame (union X-bounds),
    # while cropping FootF/FootB independently on X. Melon Playground's ragdoll rig offsets Foot
    # forward (+X) relative to LowerLeg so the heel aligns with the back of the calf; keeping the
    # toe's empty overhang inside Leg/LowerLeg would shift the shin left and push the foot right.
    horizontal_chains = [
        ("Head",),
        ("UpperBody", "MiddleBody", "LowerBody"),
        ("ArmF", "HandF"),
        ("ArmB", "HandB"),
        ("LegF", "LowerLegF"),
        ("LegB", "LowerLegB"),
        ("FootF",),
        ("FootB",),
    ]
    cropped_parts: dict[str, Image.Image] = {}
    chain_x_centers: dict[str, float] = {}
    for chain in horizontal_chains:
        chain_bbs: dict[str, tuple[int, int, int, int] | None] = {
            k: _solid_bbox(raw_parts[k], 20) for k in chain
        }
        valid_bbs = [bb for bb in chain_bbs.values() if bb is not None]
        if valid_bbs:
            union_x0 = min(bb[0] for bb in valid_bbs)
            union_x1 = max(bb[2] for bb in valid_bbs)
        else:
            union_x0, union_x1 = 0, 0

        for k in chain:
            p_img = raw_parts[k]
            bb = chain_bbs[k]
            if bb and union_x1 > union_x0:
                x0 = max(0, min(union_x0, p_img.width - 1))
                x1 = min(p_img.width, max(union_x1, x0 + 1))
                p_img = p_img.crop((x0, bb[1], x1, bb[3]))
                chain_x_centers[k] = (x0 + x1) / 2.0
            elif bb:
                p_img = p_img.crop(bb)
                chain_x_centers[k] = (bb[0] + bb[2]) / 2.0
            else:
                chain_x_centers[k] = p_img.width / 2.0
            cropped_parts[k] = p_img

    raw_head_h = cropped_parts["Head"].height
    raw_torso_h = (
        cropped_parts["UpperBody"].height
        + cropped_parts["MiddleBody"].height
        + cropped_parts["LowerBody"].height
    )
    raw_leg_h = (
        cropped_parts["LegF"].height
        + cropped_parts["LowerLegF"].height
        + cropped_parts["FootF"].height
    )
    raw_total_h = max(1, raw_head_h + raw_torso_h + raw_leg_h)

    total_char_height_m = 1.42
    if res_mode == "std":
        target_total_px = 114.0
    elif res_mode == "melon":
        target_total_px = 152.0
    elif res_mode == "hd":
        target_total_px = 340.0
    else:  # native
        target_total_px = float(raw_total_h)

    global_scale = target_total_px / raw_total_h
    global_ppu = target_total_px / total_char_height_m

    final_parts: dict[str, Image.Image] = {}
    for k in LIVING_PART_NAMES:
        p_img = cropped_parts[k]
        pw_mul, ph_mul = 1.0, 1.0
        if part_scales and k in part_scales:
            ps = part_scales[k]
            if isinstance(ps, (int, float)):
                pw_mul = ph_mul = float(ps)
            elif isinstance(ps, dict):
                try:
                    pw_mul = float(ps.get("w", 1.0))
                except Exception:
                    pw_mul = 1.0
                try:
                    ph_mul = float(ps.get("h", 1.0))
                except Exception:
                    ph_mul = 1.0
        pw_mul = max(0.5, min(2.0, pw_mul))
        ph_mul = max(0.5, min(2.0, ph_mul))

        tw = max(4, round(p_img.width * global_scale * width_scale * pw_mul))
        th = max(4, round(p_img.height * global_scale * ph_mul))
        if (
            res_mode != "native"
            or abs(width_scale - 1.0) > 1e-3
            or abs(pw_mul - 1.0) > 1e-3
            or abs(ph_mul - 1.0) > 1e-3
        ):
            p_img = p_img.resize((tw, th), res_filter)
        if crisp_alpha:
            p_img = binarize_alpha(p_img)
        final_parts[k] = p_img

    if neck_bridge:
        apply_seamless_neck_bridge(final_parts)
    if hip_fill:
        apply_smart_hip_underfill(final_parts)
    apply_limb_joint_bridge(final_parts)

    # Center torso chain horizontally around UpperBody's opaque chest/neck axis so flared dresses
    # or capes never shift Head, Arms, or Legs off the character's actual spine in Unity.
    ub_bb = final_parts["UpperBody"].getchannel("A").getbbox()
    if ub_bb:
        ub_w = final_parts["UpperBody"].width
        ub_cx = (ub_bb[0] + ub_bb[2]) / 2.0
        spine_shift = round(ub_cx - ub_w / 2.0)
        if abs(spine_shift) >= 2:
            pad_x = abs(spine_shift) * 2
            paste_x = 0 if spine_shift > 0 else pad_x
            for tk in ("UpperBody", "MiddleBody", "LowerBody"):
                t_im = final_parts[tk]
                t_pad = Image.new("RGBA", (t_im.width + pad_x, t_im.height), (0, 0, 0, 0))
                t_pad.paste(t_im, (paste_x, 0))
                final_parts[tk] = t_pad

    # Add 2px vertical seam bleed on torso cut boundaries so Unity ragdoll bending never opens hairline cracks
    def _extend_vertical_edge(im: Image.Image, top_px: int = 0, bot_px: int = 0) -> Image.Image:
        if top_px <= 0 and bot_px <= 0:
            return im
        nw, nh = im.width, im.height + top_px + bot_px
        out = Image.new("RGBA", (nw, nh), (0, 0, 0, 0))
        out.paste(im, (0, top_px))
        pix = out.load()
        if top_px > 0:
            for x in range(nw):
                c = pix[x, top_px]
                if c[3] > 80:
                    for y in range(0, top_px):
                        pix[x, y] = (c[0], c[1], c[2], 255)
        if bot_px > 0:
            src_y = top_px + im.height - 1
            for x in range(nw):
                c = pix[x, src_y]
                if c[3] > 80:
                    for y in range(src_y + 1, nh):
                        pix[x, y] = (c[0], c[1], c[2], 255)
        return out

    final_parts["UpperBody"] = _extend_vertical_edge(final_parts["UpperBody"], top_px=0, bot_px=1)
    final_parts["MiddleBody"] = _extend_vertical_edge(final_parts["MiddleBody"], top_px=1, bot_px=1)
    final_parts["LowerBody"] = _extend_vertical_edge(final_parts["LowerBody"], top_px=1, bot_px=0)

    # Compute per-part PPU map: default to unified global_ppu, but guarantee Torso chain
    # fills Melon Playground's actual ~0.55m torso bone span (no gap and no heavy overlap),
    # and guarantee upper limbs fill >= 0.255m.
    part_ppus: dict[str, float] = {k: global_ppu for k in LIVING_PART_NAMES}
    torso_total_px = (
        final_parts["UpperBody"].height
        + final_parts["MiddleBody"].height
        + final_parts["LowerBody"].height
    )
    if torso_total_px / global_ppu < 0.550:
        torso_ppu = torso_total_px / 0.555
        for tk in ("UpperBody", "MiddleBody", "LowerBody"):
            part_ppus[tk] = torso_ppu

    for upper_k, lower_k in (("ArmF", "HandF"), ("ArmB", "HandB"), ("LegF", "LowerLegF"), ("LegB", "LowerLegB")):
        uh_m = final_parts[upper_k].height / global_ppu
        if uh_m < 0.255:
            limb_ppu = final_parts[upper_k].height / 0.260
            part_ppus[upper_k] = limb_ppu
            part_ppus[lower_k] = min(part_ppus[lower_k], limb_ppu)

    # Compensate Melon Playground's built-in forward ankle offset (+0.03m) on BOTH FootF and FootB
    # so both feet land at their exact original horizontal position under LowerLegF / LowerLegB.
    unity_ankle_dx = 0.03 * global_ppu
    for shin_k, foot_k in (("LowerLegF", "FootF"), ("LowerLegB", "FootB")):
        if shin_k in chain_x_centers and foot_k in chain_x_centers:
            orig_dx = (chain_x_centers[foot_k] - chain_x_centers[shin_k]) * global_scale * width_scale
            err_px = round(unity_ankle_dx - orig_dx)
            err_px = max(-14, min(14, err_px))
            if err_px != 0:
                f_im = final_parts[foot_k]
                pad = abs(err_px) * 2
                padded = Image.new("RGBA", (f_im.width + pad, f_im.height), (0, 0, 0, 0))
                # err_px > 0: Unity shifts foot too far right -> pad RIGHT to pull shoe pixels left
                # err_px < 0: Unity shifts foot too far left  -> pad LEFT to push shoe pixels right
                paste_x = 0 if err_px > 0 else pad
                padded.paste(f_im, (paste_x, 0))
                final_parts[foot_k] = padded

    flesh_parts, bone_parts = generate_anatomy_layers(final_parts)
    icon_bytes = generate_mod_icon(final_parts["Head"])

    melmod_bytes = build_melmod_bytes(
        name=name,
        icon_png_bytes=icon_bytes,
        parts=final_parts,
        flesh_parts=flesh_parts,
        bone_parts=bone_parts,
        blood_color=blood_color,
        global_ppu=global_ppu,
        part_ppus=part_ppus,
    )

    result: dict[str, Any] = {
        "melmod_bytes": melmod_bytes,
        "icon_bytes": icon_bytes,
        "detected_mode": detected_mode,
        "detected_columns": detected_columns,
        "global_ppu": round(global_ppu, 1),
    }

    if include_previews:
        prev_bytes, anat_bytes = render_previews_bytes(
            final_parts, flesh_parts, bone_parts, icon_bytes, global_ppu=global_ppu, part_ppus=part_ppus
        )
        result["preview_bytes"] = prev_bytes
        result["anatomy_bytes"] = anat_bytes

    if include_parts:
        parts_out = []
        for k in LIVING_PART_NAMES:
            im = final_parts[k]
            parts_out.append(
                {
                    "name": k,
                    "label": PART_LABELS_ZH.get(k, k),
                    "width": im.width,
                    "height": im.height,
                    "png_bytes": _png_bytes(im),
                }
            )
        result["parts"] = parts_out

    return result


# --- V2 Side-Profile Silhouette Template Generator ---

def build_v2_template_bytes(labeled: bool = False) -> bytes:
    """Generate the V2 1024x576 side-profile silhouette AI template as PNG bytes."""
    w, h = 1024, 576
    bg = (255, 255, 255)
    c_line = (110, 118, 130)
    c_fill = (205, 212, 222)
    c_shade = (176, 185, 198)
    c_accent = (148, 158, 174)
    c_skin = (232, 216, 204)
    c_eye = (100, 108, 120)

    im = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(im)

    def _rounded(box: tuple[int, int, int, int], r: int, fill: tuple[int, int, int]) -> None:
        draw.rounded_rectangle(box, radius=r, fill=fill, outline=c_line, width=2)

    # Column 1: HEAD (Compact side profile facing RIGHT + solid neck)
    _rounded((48, 72, 168, 188), 22, c_skin)
    draw.polygon([(166, 126), (178, 140), (166, 148)], fill=c_skin, outline=c_line)
    draw.line([(166, 128), (166, 146)], fill=c_skin, width=3)
    draw.pieslice([46, 68, 170, 176], start=175, end=355, fill=c_shade, outline=c_line, width=2)
    draw.rounded_rectangle((46, 98, 92, 176), radius=12, fill=c_shade, outline=c_line, width=2)
    draw.ellipse((136, 122, 150, 134), fill=c_eye)
    _rounded((86, 182, 132, 224), 6, c_skin)

    # Column 2: LEFT ARM (V2.2 balanced arm width)
    _rounded((238, 68, 304, 232), 14, c_fill)
    draw.rounded_rectangle((240, 70, 302, 104), radius=10, fill=c_accent)
    _rounded((238, 258, 304, 428), 14, c_fill)
    draw.rounded_rectangle((240, 356, 302, 426), radius=10, fill=c_accent)
    _rounded((296, 384, 314, 412), 6, c_accent)

    # Column 3: TORSO (Side profile facing RIGHT)
    torso_poly = [
        (408, 60),
        (468, 60),
        (502, 118),
        (494, 240),
        (508, 456),
        (388, 468),
        (396, 240),
        (392, 112),
    ]
    draw.polygon(torso_poly, fill=c_fill, outline=c_line)
    back_shade = [
        (408, 62), (432, 62), (424, 240), (422, 464), (390, 466), (398, 240), (394, 112)
    ]
    draw.polygon(back_shade, fill=c_shade)
    draw.polygon([(446, 62), (470, 62), (490, 106), (464, 106)], fill=c_accent)
    draw.polygon([(396, 260), (496, 260), (498, 282), (395, 282)], fill=c_accent)
    draw.line(torso_poly + [torso_poly[0]], fill=c_line, width=2)

    # Column 4: RIGHT ARM (V2.2 balanced arm width)
    _rounded((578, 68, 644, 232), 14, c_fill)
    draw.rounded_rectangle((580, 70, 642, 104), radius=10, fill=c_accent)
    _rounded((578, 258, 644, 428), 14, c_fill)
    draw.rounded_rectangle((580, 356, 642, 426), radius=10, fill=c_accent)
    _rounded((636, 384, 654, 412), 6, c_accent)

    # Column 5 & 6: LEFT & RIGHT LEGS
    for lx in (720, 864):
        _rounded((lx, 74, lx + 68, 264), 14, c_shade)
        _rounded((lx, 290, lx + 68, 468), 14, c_shade)
        _rounded((lx - 2, 456, lx + 106, 512), 14, c_accent)

    if labeled:
        boxes = {
            "1. HEAD (Side Right + Neck)": (32, 48, 192, 236),
            "2. LEFT ARM": (222, 48, 326, 444),
            "3. TORSO (Side Profile Right!)": (368, 40, 528, 486),
            "4. RIGHT ARM": (562, 48, 666, 444),
            "5. LEFT LEG": (704, 56, 840, 528),
            "6. RIGHT LEG": (848, 56, 984, 528),
        }
        colors = [
            (220, 68, 60),
            (230, 126, 34),
            (41, 128, 185),
            (142, 68, 173),
            (39, 174, 96),
            (22, 160, 133),
        ]
        for (label, (x0, y0, x1, y1)), col in zip(boxes.items(), colors):
            draw.rectangle([x0, y0, x1, y1], outline=col, width=2)
            draw.rectangle([x0, y0 - 18, x0 + len(label) * 6 + 12, y0], fill=col)
            draw.text((x0 + 6, y0 - 15), label, fill=(255, 255, 255))

        draw.line([(28, 230), (196, 230)], fill=(220, 40, 40), width=3)
        draw.rectangle([28, 236, 200, 256], fill=(220, 40, 40))
        draw.text((34, 240), "NO HAIR/CLOTH BELOW LINE", fill=(255, 255, 255))

        draw.rectangle([368, 492, 536, 514], fill=(41, 128, 185))
        draw.text((374, 497), "SIDE PROFILE FACING RIGHT ->", fill=(255, 255, 255))

    return _png_bytes(im)


# --- V3 Official Melon Playground Chunky Pixel Template Generator ---

_OFFICIAL_HEAD_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAwAAAAMCAYAAABWdVznAAAAsklEQVR4nGN0CBJiIAWwILH/"
    "E1DLiKwBrFjThBvMeXD9O4OCJicDOycTw8/v/xiun/kKU8PIBNMOUswnxALG6kYQNgjwCbHAD"
    "QIBuAYYEBRlYXj/6jeYlpBjw3AXhgZkp4FAZ8Z9whqQQfkMRRQ+cijBAdSTYPDl41+Gb5//4t"
    "bw/vUfBgl5djAbFEKCYqwMn9//Ybh75TuqBpCpyG5HBjDFyBpAkfIf2SlYAErEwQUIAQCSyjK"
    "v6WxfKwAAAABJRU5ErkJggg=="
)


def build_v3_template_bytes(labeled: bool = False) -> bytes:
    """Generate V3 Official Melon Playground chunky-pixel reference template (1024x576)."""
    w, h = 1024, 576
    px = 10
    bg = (255, 255, 255)

    c_out = (64, 82, 18)
    c_out2 = (73, 93, 20)
    c_shade = (95, 121, 26)
    c_mottle = (105, 134, 29)
    c_base = (119, 152, 33)
    c_light = (136, 173, 37)

    im = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(im)

    def _draw_part(
        x0: int,
        y0: int,
        cols: int,
        rows: int,
        *,
        round_corners: bool = True,
        seed: int = 0,
    ) -> None:
        for r in range(rows):
            for c in range(cols):
                if round_corners and (
                    (r == 0 and c == 0)
                    or (r == 0 and c == cols - 1)
                    or (r == rows - 1 and c == 0)
                    or (r == rows - 1 and c == cols - 1)
                ):
                    continue
                is_border = (
                    r == 0
                    or r == rows - 1
                    or c == 0
                    or c == cols - 1
                    or (round_corners and cols >= 8 and r in (1, rows - 2) and c in (1, cols - 2))
                )
                if is_border:
                    col = c_out
                elif c == 1 or r == rows - 2:
                    col = c_shade
                elif c == cols - 2 and r <= rows - 3:
                    col = c_light
                else:
                    hv = (c * 37 + r * 17 + seed * 13) % 19
                    if hv == 0:
                        col = c_shade
                    elif hv in (1, 2):
                        col = c_mottle
                    elif hv in (3, 4):
                        col = c_light
                    else:
                        col = c_base
                rx = x0 + c * px
                ry = y0 + r * px
                draw.rectangle([rx, ry, rx + px - 1, ry + px - 1], fill=col)

    # Column 1: Official 12x12 Melon Head + flat 4x3 neck
    hx, hy = 48, 72
    _draw_part(hx + 4 * px, hy + 11 * px, 4, 3, round_corners=False, seed=2)
    try:
        head_raw = Image.open(io.BytesIO(base64.b64decode(_OFFICIAL_HEAD_B64))).convert("RGBA")
        head_scaled = head_raw.resize((head_raw.width * px, head_raw.height * px), Image.Resampling.NEAREST)
        im.paste(head_scaled, (hx, hy), head_scaled)
    except Exception:
        _draw_part(hx, hy, 12, 12, round_corners=True, seed=1)

    # Column 2 & 4: Left & Right Arms
    for idx, ax in enumerate((236, 592)):
        _draw_part(ax, 72, 5, 16, round_corners=True, seed=10 + idx)
        _draw_part(ax, 252, 5, 17, round_corners=True, seed=20 + idx)
        draw.rectangle([ax + 5 * px, 252 + 12 * px, ax + 6 * px - 1, 252 + 15 * px - 1], fill=c_out)

    # Column 3: Torso (14x41)
    tx, ty = 372, 56
    _draw_part(tx, ty, 14, 41, round_corners=True, seed=30)
    for r in range(1, 4):
        for c in range(9, 13):
            draw.rectangle([tx + c * px, ty + r * px, tx + (c + 1) * px - 1, ty + (r + 1) * px - 1], fill=c_out2)
    for c in range(1, 13):
        draw.rectangle([tx + c * px, ty + 21 * px, tx + (c + 1) * px - 1, ty + 22 * px - 1], fill=c_out2)

    # Column 5 & 6: Left & Right Legs
    for idx, lx in enumerate((720, 864)):
        _draw_part(lx, 80, 6, 18, round_corners=True, seed=40 + idx)
        _draw_part(lx, 280, 5, 18, round_corners=True, seed=50 + idx)
        _draw_part(lx, 450, 9, 5, round_corners=True, seed=60 + idx)

    if labeled:
        boxes = {
            "1. OFFICIAL MELON HEAD (12x12)": (36, 52, 180, 220),
            "2. LEFT ARM": (224, 52, 304, 434),
            "3. TORSO (Side Right ->)": (360, 38, 524, 478),
            "4. RIGHT ARM": (580, 52, 660, 434),
            "5. LEFT LEG": (708, 60, 822, 512),
            "6. RIGHT LEG": (852, 60, 966, 512),
        }
        colors = [
            (220, 68, 60),
            (230, 126, 34),
            (41, 128, 185),
            (142, 68, 173),
            (39, 174, 96),
            (22, 160, 133),
        ]
        for (label, (x0, y0, x1, y1)), col in zip(boxes.items(), colors):
            draw.rectangle([x0, y0, x1, y1], outline=col, width=2)
            draw.rectangle([x0, y0 - 18, x0 + len(label) * 6 + 12, y0], fill=col)
            draw.text((x0 + 6, y0 - 15), label, fill=(255, 255, 255))

        draw.line([(32, 216), (184, 216)], fill=(220, 40, 40), width=3)
        draw.rectangle([32, 222, 198, 242], fill=(220, 40, 40))
        draw.text((38, 226), "NO HAIR/CLOTH BELOW LINE", fill=(255, 255, 255))

    return _png_bytes(im)
