# -*- coding: utf-8 -*-
"""自由手写扫描笔记 PDF / 照片自动学习引擎（风格 DNA 定量测绘 + 多变体单字真迹自动挖掘）。"""

from __future__ import annotations

import io
import math
import os
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image

from .config import CUSTOM_GLYPH_DIR
from .custom_glyphs import (
    MAX_VARIANTS_PER_CHAR,
    load_pack_manifest,
    sanitize_pack_name,
    save_pack_manifest,
)
from .importers import _get_ocr_engine


def _load_note_pages(raw_bytes: bytes, filename: str, max_pages: int = 12) -> List[Image.Image]:
    """将上传的手写笔记 PDF 或单张照片解码为 RGB 图像列表。"""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".pdf":
        import pymupdf

        doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
        pages: List[Image.Image] = []
        try:
            for idx in range(min(len(doc), max_pages)):
                pix = doc[idx].get_pixmap(dpi=200)
                pages.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
        finally:
            doc.close()
        return pages
    with Image.open(io.BytesIO(raw_bytes)) as im:
        return [im.convert("RGB").copy()]


def _extract_clean_ink_mask(crop_rgb: np.ndarray) -> np.ndarray:
    """从扫描手写行图中提取干净墨迹透明掩码 [0, 1]，自动抑制浅纸底与边缘噪点。"""
    gray = 0.299 * crop_rgb[:, :, 0] + 0.587 * crop_rgb[:, :, 1] + 0.114 * crop_rgb[:, :, 2]
    bg = float(np.percentile(gray, 92))
    norm = gray / max(130.0, bg)
    alpha = np.clip((0.86 - norm) / 0.44, 0.0, 1.0)
    alpha[alpha < 0.14] = 0.0
    return alpha


def _is_dominant_red_or_margin_artifact(crop_rgb: np.ndarray, alpha: np.ndarray) -> bool:
    """过滤红色批注框或大面积黑斑（如装订孔污渍），只保留清晰主笔迹单字。"""
    ink_pts = alpha > 0.28
    cnt = int(ink_pts.sum())
    if cnt < 22:
        return True
    area = crop_rgb.shape[0] * crop_rgb.shape[1]
    density = cnt / max(1, area)
    # 过实心黑块通常是涂改涂黑或装订孔
    if density > 0.58 or density < 0.035:
        return True
    return False


def _segment_line_into_char_boxes(
    alpha: np.ndarray, expected_chars: int
) -> List[Tuple[int, int, int, int]]:
    """
    结合连通域水平区间聚类与垂直投影谷值切分，从清晰手写行图中切出单字包围盒。
    仅当切分结果清晰可信时返回完整列表，宁缺毋滥确保真迹质量。
    """
    h, w = alpha.shape
    if expected_chars <= 0 or h < 14 or w < 14:
        return []

    bw = (alpha > 0.24).astype(np.uint8)
    col_proj = bw.sum(axis=0)
    # 找到每个非零墨迹水平段
    in_seg = False
    raw_segs: List[Tuple[int, int]] = []
    seg_start = 0
    for x in range(w):
        if col_proj[x] > 0 and not in_seg:
            in_seg = True
            seg_start = x
        elif col_proj[x] == 0 and in_seg:
            in_seg = False
            if x - seg_start >= 2:
                raw_segs.append((seg_start, x))
    if in_seg and w - seg_start >= 2:
        raw_segs.append((seg_start, w))

    if not raw_segs:
        return []

    # 合并属于同一个汉字左右偏旁的小间隔（阈值约行高的 14%）
    merge_gap = max(2, int(round(h * 0.13)))
    est_char_w = w / max(1, expected_chars)
    merged: List[List[int]] = []
    for s0, s1 in raw_segs:
        if not merged:
            merged.append([s0, s1])
            continue
        prev = merged[-1]
        gap = s0 - prev[1]
        combined_w = s1 - prev[0]
        if gap <= merge_gap and combined_w <= est_char_w * 1.18:
            prev[1] = s1
        else:
            merged.append([s0, s1])

    # 若出现少数两字轻微粘连（宽度 > 1.55 倍估计字宽），按局部垂直投影最浅谷值尝试一分为二
    refined: List[Tuple[int, int]] = []
    for s0, s1 in merged:
        sw = s1 - s0
        if len(merged) < expected_chars and sw > est_char_w * 1.55 and sw < est_char_w * 2.6:
            mid_l = s0 + int(sw * 0.30)
            mid_r = s0 + int(sw * 0.70)
            if mid_r > mid_l:
                cut = mid_l + int(np.argmin(col_proj[mid_l:mid_r]))
                refined.append((s0, cut))
                refined.append((cut, s1))
                continue
        refined.append((s0, s1))

    # 严格对齐检验：只有当切分出的段数与 OCR 识别字符数完全一致时才入库，防止错位污染字库！
    if len(refined) != expected_chars:
        return []

    boxes: List[Tuple[int, int, int, int]] = []
    for x0, x1 in refined:
        sub = alpha[:, x0:x1]
        ys, xs = np.where(sub > 0.22)
        if len(xs) < 16:
            return []
        y0 = max(0, int(ys.min()) - 2)
        y1 = min(h, int(ys.max()) + 3)
        rx0 = max(0, x0 + int(xs.min()) - 2)
        rx1 = min(w, x0 + int(xs.max()) + 3)
        boxes.append((rx0, y0, rx1, y1))
    return boxes


def _estimate_stroke_width_px(alpha: np.ndarray) -> float:
    """用距离变换估算手写笔画中位线宽（像素）。"""
    try:
        import cv2
    except ImportError:
        return 3.0
    bw = (alpha > 0.28).astype(np.uint8)
    if bw.sum() < 40:
        return 3.0
    dist = cv2.distanceTransform(bw, cv2.DIST_L2, 3)
    vals = dist[dist > 0.6]
    if vals.size < 12:
        return 3.0
    return float(np.percentile(vals, 72) * 2.0)


def learn_handwriting_from_notes(
    raw_bytes: bytes,
    filename: str,
    pack_name: str = "我的笔迹",
    max_pages: int = 12,
) -> Dict[str, Any]:
    """
    从任意手写扫描 PDF 或笔记照片中自动学习：
    1. 光学定量测绘笔迹风格 DNA（aspect_x / stroke_boldness / slant_bias / stroke_uptilt / size_jitter / line_wave）；
    2. 结合离线 RapidOCR 与投影谷值精确切字，挖掘多变体高频单字真迹入库。
    """
    safe_pack = sanitize_pack_name(pack_name)
    pages = _load_note_pages(raw_bytes, filename, max_pages=max_pages)
    if not pages:
        raise ValueError("未能从上传文件中读取到有效页面")

    engine = _get_ocr_engine()
    out_dir = os.path.join(CUSTOM_GLYPH_DIR, safe_pack)
    os.makedirs(out_dir, exist_ok=True)
    manifest = load_pack_manifest(out_dir)
    char_map: Dict[str, List[str]] = manifest["chars"]

    aspect_samples: List[float] = []
    stroke_rel_samples: List[float] = []
    line_angle_samples: List[float] = []
    height_samples: List[float] = []

    mined_glyphs = 0
    recognized_lines = 0
    mined_chars_preview: List[str] = []

    for p_idx, pil_im in enumerate(pages):
        rgb_full = np.asarray(pil_im, dtype=np.float32)
        H, W, _ = rgb_full.shape
        ocr_res, _ = engine(np.asarray(pil_im))
        if not ocr_res:
            continue

        for box, text, score in ocr_res:
            try:
                conf = float(score)
            except (TypeError, ValueError):
                conf = 0.0
            if conf < 0.72:
                continue
            clean_txt = "".join(ch for ch in (text or "").strip() if not ch.isspace())
            if len(clean_txt) < 2 or len(clean_txt) > 36:
                continue

            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            x0, x1 = max(0, int(min(xs)) - 4), min(W, int(max(xs)) + 4)
            y0, y1 = max(0, int(min(ys)) - 4), min(H, int(max(ys)) + 4)
            # 跳过靠近页面左右最边缘的装订孔区域
            if x0 < W * 0.03 and (x1 - x0) < W * 0.08:
                continue
            lh, lw = y1 - y0, x1 - x0
            if lh < 18 or lh > H * 0.14 or lw < 24:
                continue

            recognized_lines += 1
            height_samples.append(float(lh))

            # 估算手写行微倾角（横画上挑/行势参考）
            dx_top = float(box[1][0]) - float(box[0][0])
            dy_top = float(box[1][1]) - float(box[0][1])
            if abs(dx_top) > 35:
                ang_deg = math.degrees(math.atan2(dy_top, dx_top))
                if abs(ang_deg) < 12.0:
                    line_angle_samples.append(ang_deg)

            crop_rgb = rgb_full[y0:y1, x0:x1]
            alpha = _extract_clean_ink_mask(crop_rgb)
            if alpha.max() < 0.35:
                continue

            # 统计笔画相对宽度（笔画宽 / 字高）
            sw_px = _estimate_stroke_width_px(alpha)
            stroke_rel_samples.append(sw_px / max(18.0, float(lh)))

            # 尝试精确单字切分与真迹挖掘
            char_boxes = _segment_line_into_char_boxes(alpha, len(clean_txt))
            if not char_boxes:
                # 退一步仅用整行宽/字数粗估宽高比
                if all("\u4e00" <= c <= "\u9fff" for c in clean_txt):
                    aspect_samples.append((lw / len(clean_txt)) / max(18.0, float(lh)))
                continue

            for ch, (cx0, cy0, cx1, cy1) in zip(clean_txt, char_boxes):
                # 仅采集汉字、数字、英文字母，跳过易误识的标点与怪符号
                is_cjk = "\u4e00" <= ch <= "\u9fff"
                is_alnum = ch.isascii() and ch.isalnum()
                if not (is_cjk or is_alnum):
                    continue

                sub_rgb = crop_rgb[cy0:cy1, cx0:cx1]
                sub_alpha = alpha[cy0:cy1, cx0:cx1]
                ch_h, ch_w = sub_alpha.shape
                if ch_h < 14 or ch_w < 8:
                    continue
                if _is_dominant_red_or_margin_artifact(sub_rgb, sub_alpha):
                    continue

                if is_cjk:
                    ratio = ch_w / max(12.0, float(ch_h))
                    if 0.45 <= ratio <= 1.35:
                        aspect_samples.append(ratio)

                variants = char_map.get(ch, [])
                if len(variants) >= MAX_VARIANTS_PER_CHAR:
                    continue

                # 居中加少量透明留白保存为 8-bit 灰度掩码
                pad = 4
                canvas = np.zeros((ch_h + pad * 2, ch_w + pad * 2), dtype=np.uint8)
                canvas[pad : pad + ch_h, pad : pad + ch_w] = np.clip(sub_alpha * 255.0, 0, 255).astype(np.uint8)

                v_idx = len(variants)
                fname = f"u{ord(ch):04x}_n{v_idx}.png"
                while fname in variants:
                    v_idx += 1
                    fname = f"u{ord(ch):04x}_n{v_idx}.png"
                Image.fromarray(canvas, mode="L").save(os.path.join(out_dir, fname))
                variants.append(fname)
                char_map[ch] = variants[:MAX_VARIANTS_PER_CHAR]
                mined_glyphs += 1
                if ch not in mined_chars_preview and len(mined_chars_preview) < 40:
                    mined_chars_preview.append(ch)

    # 汇总你的手写风格 DNA 参数
    med_aspect = float(np.median(aspect_samples)) if aspect_samples else 0.80
    # 映射到引擎 aspect_x 合理区间 [0.72, 1.05]
    aspect_x = round(float(np.clip(med_aspect, 0.72, 1.05)), 2)

    med_stroke_rel = float(np.median(stroke_rel_samples)) if stroke_rel_samples else 0.082
    stroke_boldness = round(float(np.clip(med_stroke_rel / 0.088, 0.78, 1.32)), 2)

    med_tilt = float(np.median(line_angle_samples)) if line_angle_samples else -1.6
    # 若扫描行整体略向右上（dy < 0），转为正的 stroke_uptilt
    stroke_uptilt = round(float(np.clip(-med_tilt * 1.15, -2.5, 5.5)), 1)

    height_cv = (
        float(np.std(height_samples) / max(1.0, float(np.mean(height_samples))))
        if len(height_samples) >= 4
        else 0.18
    )
    size_jitter = round(float(np.clip(0.85 + height_cv * 2.2, 0.85, 1.65)), 2)
    line_wave = round(float(np.clip(0.95 + (float(np.std(line_angle_samples)) * 0.18 if line_angle_samples else 0.25), 0.90, 1.65)), 2)

    # 偏瘦长硬笔风格优先推荐 LongCang 或瘦长化 Yozai
    recommended_font = "longcang" if aspect_x <= 0.79 else "yozai"
    word_spacing = round(float(np.clip((aspect_x - 0.94) * 14.0 - 0.8, -3.4, 1.0)), 1)

    style_profile = {
        "font": recommended_font,
        "custom_glyph_set": safe_pack if len(char_map) > 0 else "",
        "aspect_x": aspect_x,
        "word_spacing": word_spacing,
        "stroke_boldness": stroke_boldness,
        "stroke_uptilt": stroke_uptilt,
        "slant_bias": 1.8 if aspect_x < 0.85 else 0.8,
        "elastic_warp": 0.75,
        "size_jitter": size_jitter,
        "line_wave": line_wave,
        "ink_variation": 1.15,
        "chaos": 1.15,
    }

    save_pack_manifest(out_dir, safe_pack, char_map, style_profile=style_profile)

    return {
        "ok": True,
        "pack_name": safe_pack,
        "pages_analyzed": len(pages),
        "recognized_lines": recognized_lines,
        "mined_glyphs_new": mined_glyphs,
        "total_chars": len(char_map),
        "variants_total": sum(len(v) for v in char_map.values()),
        "sample_chars": "".join(mined_chars_preview),
        "style_profile": style_profile,
    }
