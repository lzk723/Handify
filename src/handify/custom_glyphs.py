# -*- coding: utf-8 -*-
"""个人高频真迹采集模板生成、自动切图入库与混合字迹加载器（V1.2）。"""

from __future__ import annotations

import io
import json
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import CUSTOM_GLYPH_DIR, FONT_PRESETS, PAGE_HEIGHT, PAGE_WIDTH

# 精选 180 个工科作业高频字符（90 格/页 × 2 页）：覆盖 60%+ 日常笔迹出现频率
HIGH_FREQ_CHARS_PAGE1 = list(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因"
)  # 前 100 汉字取前 90 个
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

# 模板几何参数（A4 @ 200 DPI）
GRID_COLS = 9
GRID_ROWS = 10
GRID_LEFT = 122
GRID_TOP = 240
CELL_W = 156
CELL_H = 192
MARKER_SIZE = 34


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


def generate_collection_template_images() -> List[Image.Image]:
    """生成 2 页 A4 个人高频字真迹采集模板图（带四角定位黑块与浅灰提示字）。"""
    guide_font_path = FONT_PRESETS["wenkai"] if os.path.exists(FONT_PRESETS["wenkai"]) else FONT_PRESETS["yozai"]
    title_font = ImageFont.truetype(guide_font_path, 38)
    sub_font = ImageFont.truetype(guide_font_path, 22)
    hint_font = ImageFont.truetype(guide_font_path, 28)

    pages: List[Image.Image] = []
    corners = _grid_corner_centers()

    for page_no, chars in TEMPLATE_PAGES.items():
        img = Image.new("RGB", (PAGE_WIDTH, PAGE_HEIGHT), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        # 页眉说明
        title = f"Handify 个人真迹高频字采集表（第 {page_no} / 2 页）"
        sub = "请用 0.5mm 黑色中性笔在每个格子中间区域自然书写（避开左上角浅灰提示字），写完拍照或扫描上传即可融合。"
        draw.text((120, 74), title, font=title_font, fill=(20, 24, 30))
        draw.text((120, 128), sub, font=sub_font, fill=(100, 106, 118))

        # 四角黑色定位靶标（用于拍照上传时自动透视拉正）
        half = MARKER_SIZE // 2
        for cx, cy in corners:
            draw.rectangle([cx - half, cy - half, cx + half, cy + half], fill=(15, 15, 15))

        # 绘制 9×10 浅蓝色采集网格（浅蓝网格在提取黑笔时易于滤除）
        grid_w = GRID_COLS * CELL_W
        grid_h = GRID_ROWS * CELL_H
        for r in range(GRID_ROWS + 1):
            y = GRID_TOP + r * CELL_H
            draw.line([(GRID_LEFT, y), (GRID_LEFT + grid_w, y)], fill=(150, 188, 232), width=2)
        for c in range(GRID_COLS + 1):
            x = GRID_LEFT + c * CELL_W
            draw.line([(x, GRID_TOP), (x, GRID_TOP + grid_h)], fill=(150, 188, 232), width=2)

        # 填充每格左上角浅灰参考字 + 中心淡十字辅助线
        for idx, ch in enumerate(chars):
            r, c = divmod(idx, GRID_COLS)
            x0 = GRID_LEFT + c * CELL_W
            y0 = GRID_TOP + r * CELL_H
            # 淡灰中心辅助虚线感
            draw.line([(x0 + 18, y0 + CELL_H // 2 + 12), (x0 + CELL_W - 18, y0 + CELL_H // 2 + 12)], fill=(235, 240, 246), width=1)
            draw.line([(x0 + CELL_W // 2, y0 + 36), (x0 + CELL_W // 2, y0 + CELL_H - 14)], fill=(235, 240, 246), width=1)
            # 左上角浅灰提示字符
            draw.text((x0 + 8, y0 + 5), ch, font=hint_font, fill=(176, 184, 196))

        pages.append(img)
    return pages


def generate_collection_template_pdf_bytes() -> bytes:
    """导出 2 页 A4 真迹采集模板 PDF 字节流。"""
    pages = generate_collection_template_images()
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=200.0)
    return buf.getvalue()


def _warp_template_if_needed(img: Image.Image) -> Image.Image:
    """若检测到四角黑色定位靶标则做透视拉正，否则按比例缩放到标准模板尺寸。"""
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

    # 在图像四个象限寻找面积匹配的近似正方形黑块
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
        if 0.65 <= ratio <= 1.45:
            fill = area / max(1, cw * ch)
            if fill >= 0.68:
                candidates.append((x + cw * 0.5, y + ch * 0.5))

    if len(candidates) < 4:
        return resized_fallback

    for qi, (qx, qy) in enumerate(quad_targets):
        best = min(candidates, key=lambda p: (p[0] - qx) ** 2 + (p[1] - qy) ** 2)
        found_pts[qi] = best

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
    """解析用户手写填写后的采集表图片，自动裁切提取每个字的透明墨迹掩码并入库。"""
    safe_pack = "".join(c for c in pack_name.strip() if c.isalnum() or c in ("_", "-", " ") or "\u4e00" <= c <= "\u9fff").strip()
    if not safe_pack:
        safe_pack = "我的真迹"
    chars = TEMPLATE_PAGES.get(page_no, PAGE1_CHARS)

    with Image.open(io.BytesIO(image_bytes)) as src_im:
        aligned = _warp_template_if_needed(src_im)

    rgb = np.asarray(aligned, dtype=np.float32)
    out_dir = os.path.join(CUSTOM_GLYPH_DIR, safe_pack)
    os.makedirs(out_dir, exist_ok=True)

    manifest_path = os.path.join(out_dir, "manifest.json")
    manifest: Dict[str, str] = {}
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f).get("chars", {})
        except Exception:
            manifest = {}

    extracted = 0
    for idx, ch in enumerate(chars):
        r, c = divmod(idx, GRID_COLS)
        # 裁切避开格边框与左上角提示字区域（顶部留出 38px 跳过提示字）
        x0 = GRID_LEFT + c * CELL_W + 14
        x1 = GRID_LEFT + (c + 1) * CELL_W - 14
        y0 = GRID_TOP + r * CELL_H + 40
        y1 = GRID_TOP + (r + 1) * CELL_H - 12
        cell = rgb[y0:y1, x0:x1]
        if cell.size == 0:
            continue

        # 仅保留深色笔迹（抑制浅蓝色网格与浅灰十字线）
        gray = 0.299 * cell[:, :, 0] + 0.587 * cell[:, :, 1] + 0.114 * cell[:, :, 2]
        # 局部自适应阈值：兼容手机拍照轻微阴影
        bg_level = float(np.percentile(gray, 90))
        norm = gray / max(120.0, bg_level)
        ink_alpha = np.clip((0.82 - norm) / 0.45, 0.0, 1.0)
        ink_alpha[ink_alpha < 0.12] = 0.0

        ys, xs = np.where(ink_alpha > 0.22)
        if len(xs) < 18:
            # 空白未填写的格子自动跳过
            continue

        pad = 6
        bx0 = max(0, int(xs.min()) - pad)
        bx1 = min(cell.shape[1], int(xs.max()) + pad + 1)
        by0 = max(0, int(ys.min()) - pad)
        by1 = min(cell.shape[0], int(ys.max()) + pad + 1)
        cropped = (ink_alpha[by0:by1, bx0:bx1] * 255.0).astype(np.uint8)

        fname = f"u{ord(ch):04x}.png"
        Image.fromarray(cropped, mode="L").save(os.path.join(out_dir, fname))
        manifest[ch] = fname
        extracted += 1

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({"name": safe_pack, "count": len(manifest), "chars": manifest}, f, ensure_ascii=False, indent=2)

    # 清除加载缓存，确保下次渲染立即生效
    _CUSTOM_BANK_CACHE.pop(safe_pack, None)

    return {
        "ok": True,
        "pack_name": safe_pack,
        "page_no": page_no,
        "extracted_this_page": extracted,
        "total_chars": len(manifest),
    }


class CustomGlyphBank:
    """个人高频真迹字形掩码库（支持自由换墨色与拟人微扰）。"""

    def __init__(self, pack_name: str):
        self.pack_name = pack_name
        self.pack_dir = os.path.join(CUSTOM_GLYPH_DIR, pack_name)
        self._files: Dict[str, str] = {}
        self._masks: Dict[str, Image.Image] = {}
        manifest_path = os.path.join(self.pack_dir, "manifest.json")
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    self._files = json.load(f).get("chars", {})
            except Exception:
                self._files = {}

    def has_char(self, ch: str) -> bool:
        return ch in self._files

    def get_mask(self, ch: str) -> Optional[Image.Image]:
        if ch not in self._files:
            return None
        if ch not in self._masks:
            p = os.path.join(self.pack_dir, self._files[ch])
            if not os.path.exists(p):
                return None
            with Image.open(p) as im:
                self._masks[ch] = im.convert("L").copy()
        return self._masks[ch]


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
    """列出 assets/custom_glyphs/ 下全部已入库的个人真迹字形包。"""
    if not os.path.isdir(CUSTOM_GLYPH_DIR):
        return []
    result: List[Dict[str, object]] = []
    for name in sorted(os.listdir(CUSTOM_GLYPH_DIR)):
        mp = os.path.join(CUSTOM_GLYPH_DIR, name, "manifest.json")
        if not os.path.isfile(mp):
            continue
        try:
            with open(mp, "r", encoding="utf-8") as f:
                data = json.load(f)
            result.append({"name": name, "count": int(data.get("count", len(data.get("chars", {}))))})
        except Exception:
            continue
    return result
