# -*- coding: utf-8 -*-
"""个人高频真迹多变体字库管理与标准 180 格采集模板处理（V1.3 支持每字多变体与绑定风格 DNA）。"""

from __future__ import annotations

import io
import json
import os
import random
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import CUSTOM_GLYPH_DIR, FONT_PRESETS, PAGE_HEIGHT, PAGE_WIDTH

# 精选 180 个工科作业高频字符（90 格/页 × 2 页）
HIGH_FREQ_CHARS_PAGE1 = list(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因"
)
PAGE1_CHARS = HIGH_FREQ_CHARS_PAGE1[:90]

PAGE2_CHARS = list(
    "0123456789"
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "+-=×÷()[]<>≤≥≈≠→°%.,，。；：、？！"
)[:90]

TEMPLATE_PAGES = {
    1: PAGE1_CHARS,
    2: PAGE2_CHARS,
}

GRID_COLS = 9
GRID_ROWS = 10
GRID_LEFT = 122
GRID_TOP = 240
CELL_W = 156
CELL_H = 192
MARKER_SIZE = 34
MAX_VARIANTS_PER_CHAR = 4


def _grid_corner_centers() -> List[Tuple[float, float]]:
    grid_w = GRID_COLS * CELL_W
    grid_h = GRID_ROWS * CELL_H
    pad = 44
    return [
        (GRID_LEFT - pad, GRID_TOP - pad),
        (GRID_LEFT + grid_w + pad, GRID_TOP - pad),
        (GRID_LEFT + grid_w + pad, GRID_TOP + grid_h + pad),
        (GRID_LEFT - pad, GRID_TOP + grid_h + pad),
    ]


def sanitize_pack_name(pack_name: str) -> str:
    safe = "".join(
        c for c in (pack_name or "").strip() if c.isalnum() or c in ("_", "-", " ") or "\u4e00" <= c <= "\u9fff"
    ).strip()
    return safe or "我的真迹"


def _normalize_manifest_chars(raw_chars: Dict[str, Union[str, List[str]]]) -> Dict[str, List[str]]:
    norm: Dict[str, List[str]] = {}
    for ch, val in (raw_chars or {}).items():
        if isinstance(val, list):
            clean = [str(x) for x in val if x]
            if clean:
                norm[ch] = clean
        elif isinstance(val, str) and val:
            norm[ch] = [val]
    return norm


def load_pack_manifest(pack_dir: str) -> Dict[str, Any]:
    mp = os.path.join(pack_dir, "manifest.json")
    if os.path.exists(mp):
        try:
            with open(mp, "r", encoding="utf-8") as f:
                data = json.load(f)
            data["chars"] = _normalize_manifest_chars(data.get("chars", {}))
            return data
        except Exception:
            pass
    return {"name": os.path.basename(pack_dir), "count": 0, "variants_total": 0, "chars": {}, "style_profile": {}}


def save_pack_manifest(pack_dir: str, pack_name: str, chars: Dict[str, List[str]], style_profile: Optional[Dict[str, Any]] = None):
    os.makedirs(pack_dir, exist_ok=True)
    variants_total = sum(len(v) for v in chars.values())
    payload = {
        "name": pack_name,
        "count": len(chars),
        "variants_total": variants_total,
        "chars": chars,
        "style_profile": style_profile or {},
    }
    with open(os.path.join(pack_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    _CUSTOM_BANK_CACHE.pop(pack_name, None)


def generate_collection_template_images() -> List[Image.Image]:
    """生成 2 页 A4 个人高频字真迹采集模板图。"""
    guide_font_path = FONT_PRESETS["wenkai"] if os.path.exists(FONT_PRESETS["wenkai"]) else FONT_PRESETS["yozai"]
    title_font = ImageFont.truetype(guide_font_path, 38)
    sub_font = ImageFont.truetype(guide_font_path, 22)
    hint_font = ImageFont.truetype(guide_font_path, 28)

    pages: List[Image.Image] = []
    corners = _grid_corner_centers()

    for page_no, chars in TEMPLATE_PAGES.items():
        img = Image.new("RGB", (PAGE_WIDTH, PAGE_HEIGHT), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        title = f"Handify 个人真迹高频字采集表（第 {page_no} / 2 页）"
        sub = "请用 0.5mm 黑色中性笔在每个格子中间区域自然书写（避开左上角浅灰提示字），写完拍照或扫描上传即可融合。"
        draw.text((120, 74), title, font=title_font, fill=(20, 24, 30))
        draw.text((120, 128), sub, font=sub_font, fill=(100, 106, 118))

        half = MARKER_SIZE // 2
        for cx, cy in corners:
            draw.rectangle([cx - half, cy - half, cx + half, cy + half], fill=(15, 15, 15))

        grid_w = GRID_COLS * CELL_W
        grid_h = GRID_ROWS * CELL_H
        for r in range(GRID_ROWS + 1):
            y = GRID_TOP + r * CELL_H
            draw.line([(GRID_LEFT, y), (GRID_LEFT + grid_w, y)], fill=(150, 188, 232), width=2)
        for c in range(GRID_COLS + 1):
            x = GRID_LEFT + c * CELL_W
            draw.line([(x, GRID_TOP), (x, GRID_TOP + grid_h)], fill=(150, 188, 232), width=2)

        for idx, ch in enumerate(chars):
            r, c = divmod(idx, GRID_COLS)
            x0 = GRID_LEFT + c * CELL_W
            y0 = GRID_TOP + r * CELL_H
            draw.line([(x0 + 18, y0 + CELL_H // 2 + 12), (x0 + CELL_W - 18, y0 + CELL_H // 2 + 12)], fill=(235, 240, 246), width=1)
            draw.line([(x0 + CELL_W // 2, y0 + 36), (x0 + CELL_W // 2, y0 + CELL_H - 14)], fill=(235, 240, 246), width=1)
            draw.text((x0 + 8, y0 + 5), ch, font=hint_font, fill=(176, 184, 196))

        pages.append(img)
    return pages


def generate_collection_template_pdf_bytes() -> bytes:
    pages = generate_collection_template_images()
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=200.0)
    return buf.getvalue()


def _warp_template_if_needed(img: Image.Image) -> Image.Image:
    resized_fallback = img.convert("RGB").resize((PAGE_WIDTH, PAGE_HEIGHT), Image.Resampling.LANCZOS)
    try:
        import cv2
    except ImportError:
        return resized_fallback

    arr = np.asarray(img.convert("RGB"))
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    _, bw = cv2.threshold(gray, 95, 255, cv2.THRESH_BINARY_INV)
    contours, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    quad_targets = [(0, 0), (w, 0), (w, h), (0, h)]
    found_pts: List[Optional[Tuple[float, float]]] = [None, None, None, None]
    min_area = (w * h) * 0.00012
    max_area = (w * h) * 0.0045

    candidates = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if not (min_area <= area <= max_area):
            continue
        x, y, cw, ch = cv2.boundingRect(cnt)
        ratio = cw / max(1, ch)
        if 0.65 <= ratio <= 1.45 and (area / max(1, cw * ch)) >= 0.68:
            candidates.append((x + cw * 0.5, y + ch * 0.5))

    if len(candidates) < 4:
        return resized_fallback

    for qi, (qx, qy) in enumerate(quad_targets):
        found_pts[qi] = min(candidates, key=lambda p: (p[0] - qx) ** 2 + (p[1] - qy) ** 2)

    if any(p is None for p in found_pts):
        return resized_fallback

    src_pts = np.array(found_pts, dtype=np.float32)
    dst_pts = np.array(_grid_corner_centers(), dtype=np.float32)
    M = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(arr, M, (PAGE_WIDTH, PAGE_HEIGHT), borderValue=(255, 255, 255))
    return Image.fromarray(warped, mode="RGB")


def ingest_filled_template(
    image_bytes: bytes, pack_name: str, page_no: int = 1
) -> Dict[str, object]:
    """解析用户填写的标准 180 格采集表图片并入库。"""
    safe_pack = sanitize_pack_name(pack_name)
    chars = TEMPLATE_PAGES.get(page_no, PAGE1_CHARS)

    with Image.open(io.BytesIO(image_bytes)) as src_im:
        aligned = _warp_template_if_needed(src_im)

    rgb = np.asarray(aligned, dtype=np.float32)
    out_dir = os.path.join(CUSTOM_GLYPH_DIR, safe_pack)
    os.makedirs(out_dir, exist_ok=True)

    manifest = load_pack_manifest(out_dir)
    char_map: Dict[str, List[str]] = manifest["chars"]

    extracted = 0
    for idx, ch in enumerate(chars):
        r, c = divmod(idx, GRID_COLS)
        x0 = GRID_LEFT + c * CELL_W + 14
        x1 = GRID_LEFT + (c + 1) * CELL_W - 14
        y0 = GRID_TOP + r * CELL_H + 40
        y1 = GRID_TOP + (r + 1) * CELL_H - 12
        cell = rgb[y0:y1, x0:x1]
        if cell.size == 0:
            continue

        gray = 0.299 * cell[:, :, 0] + 0.587 * cell[:, :, 1] + 0.114 * cell[:, :, 2]
        bg_level = float(np.percentile(gray, 90))
        norm = gray / max(120.0, bg_level)
        ink_alpha = np.clip((0.82 - norm) / 0.45, 0.0, 1.0)
        ink_alpha[ink_alpha < 0.12] = 0.0

        ys, xs = np.where(ink_alpha > 0.22)
        if len(xs) < 18:
            continue

        pad = 6
        bx0 = max(0, int(xs.min()) - pad)
        bx1 = min(cell.shape[1], int(xs.max()) + pad + 1)
        by0 = max(0, int(ys.min()) - pad)
        by1 = min(cell.shape[0], int(ys.max()) + pad + 1)
        cropped = (ink_alpha[by0:by1, bx0:bx1] * 255.0).astype(np.uint8)

        fname = f"u{ord(ch):04x}_tpl.png"
        Image.fromarray(cropped, mode="L").save(os.path.join(out_dir, fname))
        variants = char_map.get(ch, [])
        if fname not in variants:
            variants.insert(0, fname)
        char_map[ch] = variants[:MAX_VARIANTS_PER_CHAR]
        extracted += 1

    save_pack_manifest(out_dir, safe_pack, char_map, manifest.get("style_profile"))
    return {
        "ok": True,
        "pack_name": safe_pack,
        "page_no": page_no,
        "extracted_this_page": extracted,
        "total_chars": len(char_map),
        "variants_total": sum(len(v) for v in char_map.values()),
    }


class CustomGlyphBank:
    """个人高频真迹多变体字形掩码库（同字随机轮换变体，支持任意墨色与微扰）。"""

    def __init__(self, pack_name: str):
        self.pack_name = pack_name
        self.pack_dir = os.path.join(CUSTOM_GLYPH_DIR, pack_name)
        manifest = load_pack_manifest(self.pack_dir)
        self._files: Dict[str, List[str]] = manifest.get("chars", {})
        self.style_profile: Dict[str, Any] = manifest.get("style_profile", {})
        self._masks: Dict[str, Image.Image] = {}

    def has_char(self, ch: str) -> bool:
        return ch in self._files and len(self._files[ch]) > 0

    def get_mask(self, ch: str, py_rng: Optional[random.Random] = None) -> Optional[Image.Image]:
        variants = self._files.get(ch)
        if not variants:
            return None
        fname = variants[0] if (len(variants) == 1 or py_rng is None) else py_rng.choice(variants)
        if fname not in self._masks:
            p = os.path.join(self.pack_dir, fname)
            if not os.path.exists(p):
                return None
            with Image.open(p) as im:
                self._masks[fname] = im.convert("L").copy()
        return self._masks[fname]


_CUSTOM_BANK_CACHE: Dict[str, CustomGlyphBank] = {}


def get_custom_glyph_bank(pack_name: str) -> Optional[CustomGlyphBank]:
    key = (pack_name or "").strip()
    if not key:
        return None
    if key not in _CUSTOM_BANK_CACHE:
        bank = CustomGlyphBank(key)
        if not bank._files:
            return None
        _CUSTOM_BANK_CACHE[key] = bank
    return _CUSTOM_BANK_CACHE[key]


def list_custom_glyph_sets() -> List[Dict[str, object]]:
    """列出 assets/custom_glyphs/ 下全部已入库的个人真迹字形包及绑定风格。"""
    if not os.path.isdir(CUSTOM_GLYPH_DIR):
        return []
    result: List[Dict[str, object]] = []
    for name in sorted(os.listdir(CUSTOM_GLYPH_DIR)):
        pack_dir = os.path.join(CUSTOM_GLYPH_DIR, name)
        if not os.path.isfile(os.path.join(pack_dir, "manifest.json")):
            continue
        data = load_pack_manifest(pack_dir)
        chars = data.get("chars", {})
        result.append(
            {
                "name": name,
                "count": len(chars),
                "variants_total": sum(len(v) for v in chars.values()),
                "style_profile": data.get("style_profile", {}),
            }
        )
    return result
