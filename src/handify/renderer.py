# -*- coding: utf-8 -*-
"""手写逐字光栅化（含弹性微形变/多维笔迹/局部选色/个人真迹融合）、手绘矢量与可微调分页渲染管线。"""

from __future__ import annotations

import math
import os
import random
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import INK_CHARCOAL, INK_PRESETS, PAGE_HEIGHT, PAGE_WIDTH, RenderConfig, parse_hex_color
from .custom_glyphs import CustomGlyphBank, get_custom_glyph_bank
from .fonts import FontManager
from .layout import measure_tokens, wrap_tokens
from .paper import apply_postprocess, build_paper, get_lined_grid_params
from .parser import Block, Token, convert_math_slashes_to_frac, parse_inline

try:
    import cv2 as _cv2
except ImportError:
    _cv2 = None


# ============================================================
# 页面绘制指令与交互热区包围盒
# ============================================================

@dataclass
class RegionBox:
    block_id: int
    kind: str
    x: float
    y: float
    w: float
    h: float
    src_start_line: int
    src_end_line: int
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LineOp:
    block_id: int
    tokens: List[Token]
    x_start: float
    baseline_y: float
    font_size: float
    word_spacing: float
    line_slope: float
    wave_amp: float
    wave_phase: float
    char_y_sigma: float
    override_color: str = ""
    override_underline: str = ""


@dataclass
class TableChunkOp:
    block_id: int
    x0: float
    y0: float
    tbl_w: float
    ncols: int
    col_ws: List[float]
    tbl_size: float
    pad_x: float
    pad_y: float
    chunk_indices: List[int]
    row_hs: List[float]
    wrapped_grid: list
    override_color: str = ""


@dataclass
class SvgOp:
    block_id: int
    svg_path: str
    x_left: float
    y_top: float
    target_width: float
    override_color: str = ""


@dataclass
class ImageOp:
    block_id: int
    image_path: str
    x_left: float
    y_top: float
    target_width: float
    target_height: float
    override_color: str = ""


@dataclass
class PagePlan:
    page_index: int
    ops: List[object] = field(default_factory=list)
    regions: List[RegionBox] = field(default_factory=list)


# ============================================================
# 非刚性弹性微形变 + 单字光栅化（支持笔尖粗细 / 个人真迹 / 局部墨色）
# ============================================================

def _apply_elastic_micro_warp(
    patch: Image.Image, strength: float, py_rng: random.Random
) -> Image.Image:
    """对单字施加极克制的低频二维弹性微扭曲，打破同一字形骨架完全相同的机械感。"""
    if strength <= 0.02:
        return patch
    w, h = patch.size
    if w < 10 or h < 10:
        return patch

    amp = min(2.2, 0.85 * strength)
    px = py_rng.uniform(0.0, math.tau)
    py = py_rng.uniform(0.0, math.tau)
    fx = py_rng.uniform(0.8, 1.45) * math.pi / max(12.0, float(w))
    fy = py_rng.uniform(0.8, 1.45) * math.pi / max(12.0, float(h))

    arr = np.asarray(patch)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    map_x = xx + amp * np.sin(yy * fy + px)
    map_y = yy + amp * np.cos(xx * fx + py)

    if _cv2 is not None:
        warped = _cv2.remap(
            arr,
            map_x,
            map_y,
            interpolation=_cv2.INTER_LINEAR,
            borderMode=_cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
        return Image.fromarray(warped, mode="RGBA")

    # 纯 NumPy 兜底最近邻/轻量微移
    ix = np.clip(np.rint(map_x).astype(np.int32), 0, w - 1)
    iy = np.clip(np.rint(map_y).astype(np.int32), 0, h - 1)
    return Image.fromarray(arr[iy, ix], mode="RGBA")


def _render_custom_glyph_patch(
    mask_img: Image.Image,
    target_h: int,
    color_rgb: Tuple[int, int, int],
    aspect_x: float,
    angle_deg: float,
    shear_x: float,
    shear_y: float,
    alpha_scale: float,
    chaos: float,
    elastic_warp: float,
    py_rng: random.Random,
) -> Tuple[Image.Image, Tuple[int, int, int, int], float]:
    """将个人高频真迹掩码渲染为与当前墨色、字号、微扰完全一致的 RGBA 图块。"""
    mw, mh = mask_img.size
    scale = max(0.12, (target_h * 0.86) / max(1, mh))
    nw = max(4, int(round(mw * scale)))
    nh = max(4, int(round(mh * scale)))
    resized = mask_img.resize((nw, nh), Image.Resampling.BICUBIC)
    m_arr = np.asarray(resized, dtype=np.float32)

    pad = 12
    gw, gh = nw + pad * 2, nh + pad * 2
    out = np.zeros((gh, gw, 4), dtype=np.uint8)
    jitter = py_rng.randint(-4, 4)
    out[pad : pad + nh, pad : pad + nw, 0] = int(np.clip(color_rgb[0] + jitter, 0, 255))
    out[pad : pad + nh, pad : pad + nw, 1] = int(np.clip(color_rgb[1] + jitter, 0, 255))
    out[pad : pad + nh, pad : pad + nw, 2] = int(np.clip(color_rgb[2] + jitter, 0, 255))
    out[pad : pad + nh, pad : pad + nw, 3] = np.clip(m_arr * alpha_scale, 0, 255).astype(np.uint8)
    patch = Image.fromarray(out, mode="RGBA")

    if elastic_warp > 0.02:
        patch = _apply_elastic_micro_warp(patch, elastic_warp * 0.45, py_rng)
    if abs(shear_x) > 1e-4 or abs(shear_y) > 1e-4:
        w0, h0 = patch.size
        sx_pad = int(abs(shear_x) * h0) + 2
        sy_pad = int(abs(shear_y) * w0) + 2
        patch = patch.transform(
            (w0 + sx_pad * 2, h0 + sy_pad * 2),
            Image.Transform.AFFINE,
            (
                1.0, shear_x, -sx_pad - (shear_x * (h0 * 0.5)),
                shear_y, 1.0, -sy_pad - (shear_y * (w0 * 0.5)),
            ),
            resample=Image.Resampling.BICUBIC,
        )
    if abs(angle_deg) > 0.05:
        patch = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)

    return patch, (0, 0, nw, nh), float(nw)


def render_glyph_patch(
    ch: str,
    font: ImageFont.FreeTypeFont,
    color_rgb: Tuple[int, int, int],
    aspect_x: float,
    angle_deg: float,
    shear_x: float,
    alpha_scale: float,
    chaos: float,
    py_rng: random.Random,
    stroke_boldness: float = 1.0,
    elastic_warp: float = 0.0,
    shear_y: float = 0.0,
) -> Tuple[Image.Image, Tuple[int, int, int, int], float]:
    bbox = font.getbbox(ch)
    if bbox is None:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), (0, 0, 0, 0), 0.0
    adv = font.getlength(ch)

    pad = 14
    gw = max(1, bbox[2] - bbox[0]) + pad * 2
    gh = max(1, bbox[3] - bbox[1]) + pad * 2
    patch = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    d = ImageDraw.Draw(patch)

    jitter = py_rng.randint(-4, 4)
    r = int(np.clip(color_rgb[0] + jitter, 0, 255))
    g = int(np.clip(color_rgb[1] + jitter, 0, 255))
    b = int(np.clip(color_rgb[2] + jitter, 0, 255))
    a = int(np.clip(255 * alpha_scale, 155, 255))
    ox, oy = pad - bbox[0], pad - bbox[1]

    if stroke_boldness < 0.88:
        fine_a = int(np.clip(a * (0.76 + 0.24 * stroke_boldness), 140, 255))
        d.text((ox, oy), ch, font=font, fill=(r, g, b, fine_a))
    elif stroke_boldness <= 1.15:
        d.text((ox, oy), ch, font=font, fill=(r, g, b, a))
        shift_scale = max(0.25, (stroke_boldness - 0.72) / 0.35)
        d.text((ox + 0.55 * shift_scale, oy + 0.35 * shift_scale), ch, font=font, fill=(r, g, b, int(a * 0.68)))
    else:
        spread = min(1.35, (stroke_boldness - 0.85) * 1.1)
        d.text((ox, oy), ch, font=font, fill=(r, g, b, a))
        d.text((ox + spread, oy + 0.35 * spread), ch, font=font, fill=(r, g, b, int(a * 0.78)))
        d.text((ox - 0.45 * spread, oy + 0.65 * spread), ch, font=font, fill=(r, g, b, int(a * 0.65)))
        d.text((ox + 0.35 * spread, oy - 0.40 * spread), ch, font=font, fill=(r, g, b, int(a * 0.55)))

    if elastic_warp > 0.02:
        patch = _apply_elastic_micro_warp(patch, elastic_warp, py_rng)

    eff_aspect = aspect_x * float(np.clip(py_rng.gauss(1.0, 0.018 * chaos), 0.90, 1.10))
    if abs(eff_aspect - 1.0) > 1e-3:
        new_w = max(1, int(round(gw * eff_aspect)))
        patch = patch.resize((new_w, gh), Image.Resampling.BICUBIC)
        adv *= eff_aspect

    if abs(shear_x) > 1e-4 or abs(shear_y) > 1e-4:
        w0, h0 = patch.size
        sx_pad = int(abs(shear_x) * h0) + 2
        sy_pad = int(abs(shear_y) * w0) + 2
        patch = patch.transform(
            (w0 + sx_pad * 2, h0 + sy_pad * 2),
            Image.Transform.AFFINE,
            (
                1.0, shear_x, -sx_pad - (shear_x * (h0 * 0.5)),
                shear_y, 1.0, -sy_pad - (shear_y * (w0 * 0.5)),
            ),
            resample=Image.Resampling.BICUBIC,
        )

    if abs(angle_deg) > 0.05:
        patch = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)

    return patch, bbox, adv


def draw_wobbly_line(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    color_rgba: Tuple[int, int, int, int],
    width: float,
    py_rng: random.Random,
    wobble: float = 0.6,
    dash: Optional[List[float]] = None,
):
    x0, y0 = p0
    x1, y1 = p1
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 0.8:
        return
    ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
    nx, ny = -uy, ux

    def stroke_seg(ax: float, ay: float, bx: float, by: float):
        dlen = math.hypot(bx - ax, by - ay)
        steps = max(2, int(dlen / 15.0))
        pts = []
        bow = py_rng.uniform(-wobble * 0.65, wobble * 0.65)
        for s in range(steps + 1):
            t = s / steps
            off = bow * math.sin(t * math.pi) + py_rng.uniform(-wobble * 0.4, wobble * 0.4)
            if s == 0 or s == steps:
                off *= 0.25
            pts.append((ax + (bx - ax) * t + nx * off, ay + (by - ay) * t + ny * off))
        draw.line(pts, fill=color_rgba, width=max(1, int(round(width))), joint="curve")

    if not dash:
        stroke_seg(x0, y0, x1, y1)
    else:
        pos, idx = 0.0, 0
        while pos < dist:
            seg_len = dash[idx % len(dash)]
            nxt = min(dist, pos + seg_len)
            if idx % 2 == 0 and nxt - pos > 1.0:
                stroke_seg(x0 + ux * pos, y0 + uy * pos, x0 + ux * nxt, y0 + uy * nxt)
            pos = nxt
            idx += 1


def draw_wobbly_polyline(
    draw: ImageDraw.ImageDraw,
    pts: List[Tuple[float, float]],
    color_rgba: Tuple[int, int, int, int],
    width: float,
    py_rng: random.Random,
    wobble: float = 0.5,
    dash: Optional[List[float]] = None,
):
    if len(pts) < 2:
        return
    if not dash:
        wobbled = [
            (x + py_rng.uniform(-wobble, wobble), y + py_rng.uniform(-wobble, wobble))
            if 0 < i < len(pts) - 1
            else (x, y)
            for i, (x, y) in enumerate(pts)
        ]
        draw.line(wobbled, fill=color_rgba, width=max(1, int(round(width))), joint="curve")
    else:
        dash_idx, rem, drawing, seg_pts = 0, dash[0], True, [pts[0]]
        for i in range(len(pts) - 1):
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            d = math.hypot(bx - ax, by - ay)
            if d < 1e-6:
                continue
            t_cur = 0.0
            while t_cur < d:
                step = min(rem, d - t_cur)
                t_nxt = t_cur + step
                px = ax + (bx - ax) * (t_nxt / d) + py_rng.uniform(-wobble * 0.35, wobble * 0.35)
                py = ay + (by - ay) * (t_nxt / d) + py_rng.uniform(-wobble * 0.35, wobble * 0.35)
                if drawing:
                    seg_pts.append((px, py))
                rem -= step
                t_cur = t_nxt
                if rem <= 1e-6:
                    if drawing and len(seg_pts) >= 2:
                        draw.line(seg_pts, fill=color_rgba, width=max(1, int(round(width))), joint="curve")
                    drawing = not drawing
                    dash_idx = (dash_idx + 1) % len(dash)
                    rem = dash[dash_idx]
                    seg_pts = [(px, py)] if drawing else []
        if drawing and len(seg_pts) >= 2:
            draw.line(seg_pts, fill=color_rgba, width=max(1, int(round(width))), joint="curve")


def draw_wavy_underline(
    draw: ImageDraw.ImageDraw,
    x0: float,
    x1: float,
    y: float,
    color_rgba: Tuple[int, int, int, int],
    width: float,
    py_rng: random.Random,
):
    """绘制手写波浪重点下划线。"""
    dist = x1 - x0
    if dist < 4.0:
        return
    steps = max(8, int(dist / 5.0))
    pts = []
    phase = py_rng.uniform(0.0, math.tau)
    for s in range(steps + 1):
        t = s / steps
        px = x0 + dist * t
        py = y + 2.6 * math.sin(phase + px * 0.32) + py_rng.uniform(-0.35, 0.35)
        pts.append((px, py))
    draw.line(pts, fill=color_rgba, width=max(2, int(round(width))), joint="curve")


def draw_hand_box(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color_rgba: Tuple[int, int, int, int],
    width: float,
    py_rng: random.Random,
    chaos: float = 1.0,
):
    """绘制手写重点方框（带轻微手绘出头角与有机抖动，还原真实笔记圈重点习惯）。"""
    pad_x, pad_y = 5.0, 5.0
    lx, ty, rx, by = x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y
    ov = 2.6
    wb = 0.65 * max(0.4, chaos)
    draw_wobbly_line(draw, (lx - ov, ty), (rx + ov, ty + py_rng.uniform(-1.0, 1.0)), color_rgba, width, py_rng, wobble=wb)
    draw_wobbly_line(draw, (rx, ty - ov), (rx + py_rng.uniform(-1.0, 1.0), by + ov), color_rgba, width, py_rng, wobble=wb)
    draw_wobbly_line(draw, (rx + ov, by), (lx - ov, by + py_rng.uniform(-1.0, 1.0)), color_rgba, width, py_rng, wobble=wb)
    draw_wobbly_line(draw, (lx, by + ov), (lx + py_rng.uniform(-1.0, 1.0), ty - ov), color_rgba, width, py_rng, wobble=wb)


def draw_hand_arrow(
    draw: ImageDraw.ImageDraw,
    tip: Tuple[float, float],
    prev: Tuple[float, float],
    color_rgba: Tuple[int, int, int, int],
    width: float,
    py_rng: random.Random,
    head_len: float = 12.5,
):
    dx, dy = tip[0] - prev[0], tip[1] - prev[1]
    if math.hypot(dx, dy) < 1e-3:
        return
    ang = math.atan2(dy, dx)
    s1 = math.radians(26 + py_rng.uniform(-2.5, 2.5))
    s2 = math.radians(26 + py_rng.uniform(-2.5, 2.5))
    p1 = (tip[0] - head_len * math.cos(ang - s1), tip[1] - head_len * math.sin(ang - s1))
    p2 = (tip[0] - head_len * math.cos(ang + s2), tip[1] - head_len * math.sin(ang + s2))
    draw.line([p1, tip, p2], fill=color_rgba, width=max(2, int(round(width))), joint="curve")


def draw_hand_delimiter(
    draw: ImageDraw.ImageDraw,
    kind: str,
    x_left: float,
    top_y: float,
    bot_y: float,
    width_box: float,
    color_rgba: Tuple[int, int, int, int],
    stroke_w: float,
    py_rng: random.Random,
    chaos: float = 1.0,
):
    """绘制自适应高度的手写大型括号：() / [] / || / {}。"""
    if not kind or kind == ".":
        return
    h = max(18.0, bot_y - top_y)
    mid_y = (top_y + bot_y) * 0.5
    wb = 0.35 * chaos

    if kind == "|":
        cx = x_left + width_box * 0.5
        draw_wobbly_line(draw, (cx, top_y), (cx, bot_y), color_rgba, stroke_w, py_rng, wobble=wb)
        return

    if kind == "[":
        x_spine = x_left + width_box * 0.36
        x_tip = x_left + width_box * 0.92
        draw_wobbly_line(draw, (x_tip, top_y), (x_spine, top_y), color_rgba, stroke_w, py_rng, wobble=wb * 0.6)
        draw_wobbly_line(draw, (x_spine, top_y), (x_spine, bot_y), color_rgba, stroke_w, py_rng, wobble=wb)
        draw_wobbly_line(draw, (x_spine, bot_y), (x_tip, bot_y), color_rgba, stroke_w, py_rng, wobble=wb * 0.6)
        return

    if kind == "]":
        x_spine = x_left + width_box * 0.64
        x_tip = x_left + width_box * 0.08
        draw_wobbly_line(draw, (x_tip, top_y), (x_spine, top_y), color_rgba, stroke_w, py_rng, wobble=wb * 0.6)
        draw_wobbly_line(draw, (x_spine, top_y), (x_spine, bot_y), color_rgba, stroke_w, py_rng, wobble=wb)
        draw_wobbly_line(draw, (x_spine, bot_y), (x_tip, bot_y), color_rgba, stroke_w, py_rng, wobble=wb * 0.6)
        return

    if kind in ("(", ")"):
        is_left = kind == "("
        x_end = x_left + (width_box * 0.85 if is_left else width_box * 0.15)
        x_ctrl = x_left + (width_box * 0.06 if is_left else width_box * 0.94)
        pts: List[Tuple[float, float]] = []
        steps = max(14, int(h / 7.0))
        for s in range(steps + 1):
            t = s / steps
            omt = 1.0 - t
            px = omt * omt * x_end + 2 * omt * t * x_ctrl + t * t * x_end
            py = top_y + h * t
            pts.append((px, py))
        draw_wobbly_polyline(draw, pts, color_rgba, stroke_w, py_rng, wobble=wb * 0.65)
        return

    if kind in ("{", "}"):
        is_left = kind == "{"
        x_tip = x_left + (width_box * 0.92 if is_left else width_box * 0.08)
        x_mid = x_left + width_box * 0.50
        x_cusp = x_left + (width_box * 0.10 if is_left else width_box * 0.90)
        top_pts: List[Tuple[float, float]] = []
        bot_pts: List[Tuple[float, float]] = []
        half_steps = max(10, int(h / 12.0))
        p0, p1, p2, p3 = (x_tip, top_y), (x_mid, top_y + h * 0.02), (x_mid, mid_y - h * 0.06), (x_cusp, mid_y)
        for s in range(half_steps + 1):
            t = s / half_steps
            omt = 1.0 - t
            px = omt**3 * p0[0] + 3 * omt**2 * t * p1[0] + 3 * omt * t**2 * p2[0] + t**3 * p3[0]
            py = omt**3 * p0[1] + 3 * omt**2 * t * p1[1] + 3 * omt * t**2 * p2[1] + t**3 * p3[1]
            top_pts.append((px, py))
        q0, q1, q2, q3 = (x_cusp, mid_y), (x_mid, mid_y + h * 0.06), (x_mid, bot_y - h * 0.02), (x_tip, bot_y)
        for s in range(half_steps + 1):
            t = s / half_steps
            omt = 1.0 - t
            px = omt**3 * q0[0] + 3 * omt**2 * t * q1[0] + 3 * omt * t**2 * q2[0] + t**3 * q3[0]
            py = omt**3 * q0[1] + 3 * omt**2 * t * q1[1] + 3 * omt * t**2 * q2[1] + t**3 * q3[1]
            bot_pts.append((px, py))
        draw_wobbly_polyline(draw, top_pts + bot_pts[1:], color_rgba, stroke_w, py_rng, wobble=wb * 0.55)


def draw_token_list(
    ink_layer: Image.Image,
    tokens: List[Token],
    x_start: float,
    baseline_y: float,
    font_mgr: FontManager,
    base_size: float,
    aspect_x: float,
    word_spacing: float,
    py_rng: random.Random,
    line_slope: float = 0.0,
    wave_amp: float = 0.0,
    wave_phase: float = 0.0,
    wave_freq: float = 1.5,
    usable_width: float = 1380.0,
    char_y_sigma: float = 0.72,
    ink_rgb: Tuple[int, int, int] = (10, 11, 14),
    ink_density: float = 1.0,
    chaos: float = 1.0,
    stroke_boldness: float = 1.0,
    elastic_warp: float = 0.55,
    slant_bias: float = 0.0,
    stroke_uptilt: float = 0.0,
    size_jitter_mult: float = 1.0,
    angle_jitter_mult: float = 1.0,
    ink_variation: float = 1.0,
    typo_rate: float = 0.0,
    custom_bank: Optional[CustomGlyphBank] = None,
    override_underline: str = "",
    block_id: int = -1,
    seq_counter: Optional[List[int]] = None,
    char_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    char_boxes_out: Optional[List[Dict[str, Any]]] = None,
) -> float:
    W, H = ink_layer.size
    d_ink = ImageDraw.Draw(ink_layer, "RGBA")
    cur_x = x_start
    base_alpha_scale = float(np.clip(0.98 * ink_density, 0.68, 1.0))
    base_stroke_alpha = int(np.clip(244 * ink_density, 180, 255))
    shear_base = -math.tan(math.radians(slant_bias)) * 0.65
    # 正值 stroke_uptilt 对应横画向右上方轻挑（图像坐标系 Y 向下，故负 shear_y）
    shear_y_base = -math.tan(math.radians(stroke_uptilt)) * 0.72
    c_ov_map = char_overrides or {}

    def local_y(x_pos: float) -> float:
        prog = (x_pos - x_start) / max(1.0, usable_width)
        return baseline_y + line_slope * (x_pos - x_start) + wave_amp * math.sin(wave_phase + prog * wave_freq * math.pi)

    def resolve_tok_rgb(tok: Token) -> Tuple[int, int, int]:
        return parse_hex_color(tok.color) if tok.color else ink_rgb

    def paste_glyph_at(
        ch_text: str,
        eff_sz: int,
        cx: float,
        by_pos: float,
        rgb: Tuple[int, int, int],
        y_extra: float = 0.0,
    ) -> float:
        fnt, _ = font_mgr.get_font(ch_text, eff_sz)
        angle = py_rng.gauss(-0.25 * chaos * angle_jitter_mult, 0.55 * chaos * angle_jitter_mult)
        shear = shear_base + py_rng.gauss(0.008 * chaos, 0.006 * chaos)
        a_var = base_alpha_scale * float(np.clip(py_rng.gauss(1.0, 0.045 * ink_variation), 0.78, 1.05))
        patch, bbox, adv = render_glyph_patch(
            ch_text, fnt, rgb, aspect_x, angle, shear, a_var, chaos, py_rng,
            stroke_boldness=stroke_boldness, elastic_warp=elastic_warp, shear_y=shear_y_base,
        )
        glyph_h = max(1, bbox[3] - bbox[1])
        pad_est = (patch.height - glyph_h) * 0.5
        draw_y = by_pos - glyph_h - pad_est + y_extra + py_rng.gauss(0.0, char_y_sigma * 0.6)
        draw_x = cx + adv * 0.5 - patch.width * 0.5 + py_rng.gauss(0.0, 0.45 * chaos)
        px, py = int(round(draw_x)), int(round(draw_y))
        if -patch.width < px < W and -patch.height < py < H:
            crop = patch.crop((max(0, -px), max(0, -py), min(patch.width, W - px), min(patch.height, H - py)))
            if crop.width > 0 and crop.height > 0:
                ink_layer.alpha_composite(crop, (max(0, px), max(0, py)))
        return adv

    # 跟踪连续下划线与手绘方框区间（支持局部标注与自由描选单字级标注）
    ul_runs: List[Tuple[str, float, float, float, Tuple[int, int, int]]] = []
    active_ul_kind = ""
    active_ul_x0 = cur_x
    active_ul_rgb = ink_rgb

    box_runs: List[Tuple[str, float, float, float, float]] = []
    active_box_kind = ""
    active_bx0, active_by0, active_bx1, active_by1 = 0.0, 0.0, 0.0, 0.0

    def flush_ul(end_x: float):
        nonlocal active_ul_kind
        if active_ul_kind and end_x - active_ul_x0 > 4.0:
            mid_y = local_y((active_ul_x0 + end_x) * 0.5)
            ul_runs.append((active_ul_kind, active_ul_x0, end_x, mid_y + 7.0, active_ul_rgb))
        active_ul_kind = ""

    def flush_box():
        nonlocal active_box_kind
        if active_box_kind and active_bx1 > active_bx0 + 4.0:
            box_runs.append((active_box_kind, active_bx0, active_by0, active_bx1, active_by1))
        active_box_kind = ""

    def update_box_run(box_kind: str, gx0: float, gy0: float, gx1: float, gy1: float):
        nonlocal active_box_kind, active_bx0, active_by0, active_bx1, active_by1
        if box_kind != active_box_kind:
            flush_box()
            if box_kind:
                active_box_kind = box_kind
                active_bx0, active_by0, active_bx1, active_by1 = gx0, gy0, gx1, gy1
        elif box_kind:
            active_bx0 = min(active_bx0, gx0)
            active_by0 = min(active_by0, gy0)
            active_bx1 = max(active_bx1, gx1)
            active_by1 = max(active_by1, gy1)

    sub_kwargs = dict(
        ink_density=ink_density,
        chaos=chaos,
        stroke_boldness=stroke_boldness,
        elastic_warp=elastic_warp,
        slant_bias=slant_bias,
        stroke_uptilt=stroke_uptilt,
        size_jitter_mult=size_jitter_mult,
        angle_jitter_mult=angle_jitter_mult,
        ink_variation=ink_variation,
        typo_rate=0.0,
        custom_bank=custom_bank,
        block_id=block_id,
        seq_counter=seq_counter,
        char_overrides=char_overrides,
        char_boxes_out=char_boxes_out,
    )

    for tok in tokens:
        tok_rgb = resolve_tok_rgb(tok)
        tok_ul = tok.underline or override_underline
        tok_box = tok.box
        tok_scale_mult = 1.0
        char_key = ""

        if tok.kind == "char" and block_id >= 0 and seq_counter is not None:
            char_key = f"{block_id}:{seq_counter[0]}"
            seq_counter[0] += 1
            cov = c_ov_map.get(char_key)
            if cov:
                if cov.get("color"):
                    tok_rgb = parse_hex_color(str(cov["color"]))
                if cov.get("underline"):
                    tok_ul = str(cov["underline"])
                if cov.get("box"):
                    tok_box = str(cov["box"])
                if cov.get("scale"):
                    tok_scale_mult = float(max(0.70, min(1.55, float(cov["scale"]))))

        tok_stroke_rgba = (tok_rgb[0], tok_rgb[1], tok_rgb[2], base_stroke_alpha)

        if tok_ul != active_ul_kind or (tok_ul and tok_rgb != active_ul_rgb and tok_ul != "red"):
            flush_ul(cur_x)
            if tok_ul:
                active_ul_kind = tok_ul
                active_ul_x0 = cur_x
                active_ul_rgb = INK_PRESETS["red"] if tok_ul == "red" else tok_rgb

        if tok.kind != "char" and tok_box != active_box_kind:
            flush_box()

        by = local_y(cur_x)
        if tok.kind == "space":
            cur_x += base_size * 0.30 * tok.scale + py_rng.gauss(0, 0.8 * chaos)
            continue

        if tok.kind == "accent":
            x0 = cur_x
            cur_x = draw_token_list(
                ink_layer, tok.children or [], cur_x, by, font_mgr, base_size, aspect_x, -0.4,
                py_rng, char_y_sigma=0.45 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            cx = (x0 + cur_x) * 0.5 - 1.0
            has_tall = any(c.kind == "char" and (c.text.isupper() or c.text in "bdfhklt") for c in (tok.children or []))
            ay = by - base_size * (0.80 if has_tall else 0.68) * tok.scale
            if tok.accent == "dot":
                r = max(2.2, base_size * 0.055 * tok.scale)
                d_ink.ellipse([cx - r, ay - r, cx + r, ay + r], fill=tok_stroke_rgba)
            elif tok.accent == "ddot":
                r = max(2.0, base_size * 0.05 * tok.scale)
                gap = max(3.5, base_size * 0.11 * tok.scale)
                d_ink.ellipse([cx - gap - r, ay - r, cx - gap + r, ay + r], fill=tok_stroke_rgba)
                d_ink.ellipse([cx + gap - r, ay - r, cx + gap + r, ay + r], fill=tok_stroke_rgba)
            elif tok.accent == "bar":
                hw = max(6.0, (cur_x - x0) * 0.42)
                draw_wobbly_line(d_ink, (cx - hw, ay), (cx + hw, ay), tok_stroke_rgba, 2.4, py_rng, wobble=0.35 * chaos)
            elif tok.accent == "vec":
                hw = max(7.0, (cur_x - x0) * 0.46)
                draw_wobbly_line(d_ink, (cx - hw, ay), (cx + hw, ay), tok_stroke_rgba, 2.2, py_rng, wobble=0.3 * chaos)
                draw_hand_arrow(d_ink, (cx + hw, ay), (cx - hw, ay), tok_stroke_rgba, 2.0, py_rng, head_len=6.5)
            elif tok.accent == "hat":
                hw = max(5.5, (cur_x - x0) * 0.36)
                d_ink.line([(cx - hw, ay + 2.5), (cx, ay - 3.5), (cx + hw, ay + 2.5)], fill=tok_stroke_rgba, width=2, joint="curve")
            cur_x += 1.0
            continue

        if tok.kind in ("sub", "sup"):
            y_shift = base_size * 0.16 if tok.kind == "sub" else -base_size * 0.34
            cur_x = draw_token_list(
                ink_layer, tok.children or [], cur_x, by + y_shift,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.45 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            cur_x += 1.0
            continue

        if tok.kind == "frac":
            num_t, den_t = tok.num or [], tok.den or []
            nw, na, nd = measure_tokens(num_t, font_mgr, base_size, aspect_x, -0.4)
            dw, da, dd = measure_tokens(den_t, font_mgr, base_size, aspect_x, -0.4)
            fw = max(nw, dw) + base_size * 0.30 * tok.scale
            fx0 = cur_x + 3.0
            bar_y = by - base_size * 0.28 * tok.scale
            draw_token_list(
                ink_layer, num_t, fx0 + (fw - nw) * 0.5, bar_y - nd * 0.7 - 2.5,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.4 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            draw_wobbly_line(
                d_ink,
                (fx0, bar_y + py_rng.uniform(-0.4, 0.4) * chaos),
                (fx0 + fw, bar_y + py_rng.uniform(-0.5, 0.4) * chaos),
                tok_stroke_rgba,
                2.5 * stroke_boldness,
                py_rng,
                wobble=0.4 * chaos,
            )
            draw_token_list(
                ink_layer, den_t, fx0 + (fw - dw) * 0.5, bar_y + da + 3.0,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.4 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            cur_x = fx0 + fw + 6.0
            continue

        if tok.kind == "sqrt":
            inner_t = tok.children or []
            iw, ia, id_ = measure_tokens(inner_t, font_mgr, base_size, aspect_x, -0.4)
            hook_w = base_size * 0.44 * tok.scale
            sx0 = cur_x + 2.0
            top_y, bot_y, mid_y = by - ia - 5.0, by + id_ * 0.45, by - ia * 0.32
            rpts = [
                (sx0, mid_y),
                (sx0 + hook_w * 0.25, mid_y - 3.0),
                (sx0 + hook_w * 0.52, bot_y),
                (sx0 + hook_w * 0.94, top_y),
                (sx0 + hook_w + iw + 7.0, top_y + py_rng.uniform(-0.7, 0.7) * chaos),
            ]
            for k in range(len(rpts) - 1):
                draw_wobbly_line(d_ink, rpts[k], rpts[k + 1], tok_stroke_rgba, 2.7 * stroke_boldness, py_rng, wobble=0.45 * chaos)
            draw_token_list(
                ink_layer, inner_t, sx0 + hook_w + 2.0, by,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.45 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            cur_x = sx0 + hook_w + iw + 11.0
            continue

        if tok.kind == "bigop":
            op = tok.text or "∫"
            low_t, up_t = tok.lower or [], tok.upper or []
            lw, la, ld = measure_tokens(low_t, font_mgr, base_size, aspect_x, -0.4) if low_t else (0.0, 0.0, 0.0)
            uw, ua, ud = measure_tokens(up_t, font_mgr, base_size, aspect_x, -0.4) if up_t else (0.0, 0.0, 0.0)

            if op == "lim":
                op_sz = max(14, int(round(base_size * tok.scale * 0.96)))
                fnt, _ = font_mgr.get_font("m", op_sz)
                op_w = fnt.getlength("lim") * aspect_x + 6.0
                box_w = max(op_w, lw) + 4.0
                ox = cur_x + (box_w - op_w) * 0.5 + 2.0
                for ch in "lim":
                    ox += paste_glyph_at(ch, op_sz, ox, by, tok_rgb) + 1.5
                if low_t:
                    draw_token_list(
                        ink_layer, low_t, cur_x + (box_w - lw) * 0.5 + 2.0, by + la + 6.0,
                        font_mgr, base_size, aspect_x, -0.4, py_rng,
                        char_y_sigma=0.35 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                    )
                cur_x += box_w + 6.0
                continue

            if op in ("∑", "∏"):
                op_sz = max(18, int(round(base_size * tok.scale * 1.38)))
                fnt, _ = font_mgr.get_font(op, op_sz)
                op_w = fnt.getlength(op) * aspect_x + 6.0
                box_w = max(op_w, lw, uw) + 6.0
                paste_glyph_at(op, op_sz, cur_x + (box_w - op_w) * 0.5 + 2.0, by + op_sz * 0.14, tok_rgb)
                if up_t:
                    draw_token_list(
                        ink_layer, up_t, cur_x + (box_w - uw) * 0.5 + 2.0, by - op_sz * 0.68 - ud - 2.0,
                        font_mgr, base_size, aspect_x, -0.4, py_rng,
                        char_y_sigma=0.35 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                    )
                if low_t:
                    draw_token_list(
                        ink_layer, low_t, cur_x + (box_w - lw) * 0.5 + 2.0, by + op_sz * 0.24 + la + 2.0,
                        font_mgr, base_size, aspect_x, -0.4, py_rng,
                        char_y_sigma=0.35 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                    )
                cur_x += box_w + 6.0
                continue

            op_sz = max(20, int(round(base_size * tok.scale * 1.50)))
            fnt, _ = font_mgr.get_font(op[0], op_sz)
            op_w = fnt.getlength(op) * aspect_x + 4.0
            paste_glyph_at(op, op_sz, cur_x + 2.0, by + op_sz * 0.16, tok_rgb)
            bx = cur_x + op_w + 2.0
            if up_t:
                draw_token_list(
                    ink_layer, up_t, bx + 2.0, by - op_sz * 0.52,
                    font_mgr, base_size, aspect_x, -0.4, py_rng,
                    char_y_sigma=0.35 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                )
            if low_t:
                draw_token_list(
                    ink_layer, low_t, bx - 1.0, by + op_sz * 0.34,
                    font_mgr, base_size, aspect_x, -0.4, py_rng,
                    char_y_sigma=0.35 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                )
            bound_w = max(lw, uw)
            cur_x += op_w + (bound_w + 4.0 if bound_w > 0 else 0.0) + 6.0
            continue

        if tok.kind == "delim":
            inner_t = tok.children or []
            iw, ia, id_ = measure_tokens(inner_t, font_mgr, base_size, aspect_x, -0.4)
            ld_w = (base_size * 0.36 * tok.scale) if (tok.left_delim and tok.left_delim != ".") else 0.0
            rd_w = (base_size * 0.36 * tok.scale) if (tok.right_delim and tok.right_delim != ".") else 0.0
            pad_v = 4.0 if (ia + id_ > base_size * 1.25 * tok.scale) else 1.0
            top_y, bot_y = by - ia - pad_v, by + id_ + pad_v
            if ld_w > 0:
                draw_hand_delimiter(d_ink, tok.left_delim, cur_x + 1.0, top_y, bot_y, ld_w, tok_stroke_rgba, 2.5 * stroke_boldness, py_rng, chaos)
            inner_x = cur_x + ld_w + 2.0
            draw_token_list(
                ink_layer, inner_t, inner_x, by, font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.42 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
            )
            if rd_w > 0:
                draw_hand_delimiter(d_ink, tok.right_delim, inner_x + iw + 1.0, top_y, bot_y, rd_w, tok_stroke_rgba, 2.5 * stroke_boldness, py_rng, chaos)
            cur_x += ld_w + iw + rd_w + 4.0
            continue

        if tok.kind == "cases":
            c_rows = tok.cases_rows or []
            if not c_rows:
                continue
            row_metrics = []
            max_lw, max_rw, total_h = 0.0, 0.0, 0.0
            has_right = False
            for ltoks, rtoks in c_rows:
                lw, la, ld = measure_tokens(ltoks, font_mgr, base_size, aspect_x, -0.4)
                rw, ra, rd = measure_tokens(rtoks, font_mgr, base_size, aspect_x, -0.4) if rtoks else (0.0, 0.0, 0.0)
                if rtoks:
                    has_right = True
                rh = max(base_size * 1.08 * tok.scale, max(la, ra) + max(ld, rd) + 12.0)
                row_metrics.append((ltoks, rtoks, max(la, ra), max(ld, rd), rh))
                max_lw, max_rw = max(max_lw, lw), max(max_rw, rw)
                total_h += rh

            brace_w = base_size * 0.50 * tok.scale
            col_gap = (base_size * 0.68 * tok.scale) if has_right else 0.0
            axis_y = by - base_size * 0.28 * tok.scale
            top_y, bot_y = axis_y - total_h * 0.5, axis_y + total_h * 0.5
            draw_hand_delimiter(d_ink, "{", cur_x + 2.0, top_y, bot_y, brace_w, tok_stroke_rgba, 2.7 * stroke_boldness, py_rng, chaos)

            ry = top_y
            lx0 = cur_x + brace_w + 6.0
            rx0 = lx0 + max_lw + col_gap
            for ltoks, rtoks, r_asc, r_desc, rh in row_metrics:
                r_bl = ry + (rh - (r_asc + r_desc)) * 0.5 + r_asc
                draw_token_list(
                    ink_layer, ltoks, lx0, r_bl, font_mgr, base_size, aspect_x, -0.4, py_rng,
                    char_y_sigma=0.42 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                )
                if rtoks:
                    draw_token_list(
                        ink_layer, rtoks, rx0, r_bl, font_mgr, base_size, aspect_x, -0.4, py_rng,
                        char_y_sigma=0.42 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                    )
                ry += rh
            cur_x += brace_w + max_lw + col_gap + max_rw + 10.0
            continue

        if tok.kind == "matrix":
            m_rows = tok.matrix_rows or []
            if not m_rows:
                continue
            ncols = max((len(r) for r in m_rows), default=0)
            col_ws = [base_size * 0.55] * ncols
            cell_ws: List[List[float]] = []
            row_specs = []
            total_h = 0.0
            for row in m_rows:
                ra_max, rd_max = base_size * 0.62, base_size * 0.18
                r_cws = []
                for ci in range(ncols):
                    ctoks = row[ci] if ci < len(row) else []
                    cw, ca, cd = measure_tokens(ctoks, font_mgr, base_size, aspect_x, -0.4)
                    col_ws[ci] = max(col_ws[ci], cw)
                    r_cws.append(cw)
                    ra_max, rd_max = max(ra_max, ca), max(rd_max, cd)
                rh = max(base_size * 1.02 * tok.scale, ra_max + rd_max + 12.0)
                cell_ws.append(r_cws)
                row_specs.append((ra_max, rd_max, rh))
                total_h += rh

            col_gap = base_size * 0.58 * tok.scale
            bmap = {"b": ("[", "]"), "p": ("(", ")"), "v": ("|", "|"), "B": ("{", "}"), "n": (".", ".")}
            lb, rb = bmap.get(tok.matrix_bracket, ("[", "]"))
            bw = 0.0 if lb == "." else base_size * 0.42 * tok.scale
            inner_w = sum(col_ws) + col_gap * max(0, ncols - 1)
            axis_y = by - base_size * 0.28 * tok.scale
            top_y, bot_y = axis_y - total_h * 0.5 - 2.0, axis_y + total_h * 0.5 + 2.0

            if bw > 0:
                draw_hand_delimiter(d_ink, lb, cur_x + 2.0, top_y, bot_y, bw, tok_stroke_rgba, 2.7 * stroke_boldness, py_rng, chaos)

            ry = axis_y - total_h * 0.5
            grid_x0 = cur_x + bw + 7.0
            for r_i, row in enumerate(m_rows):
                r_asc, r_desc, rh = row_specs[r_i]
                r_bl = ry + (rh - (r_asc + r_desc)) * 0.5 + r_asc
                cx = grid_x0
                for c_i in range(ncols):
                    ctoks = row[c_i] if c_i < len(row) else []
                    cw = cell_ws[r_i][c_i]
                    draw_token_list(
                        ink_layer, ctoks, cx + (col_ws[c_i] - cw) * 0.5, r_bl,
                        font_mgr, base_size, aspect_x, -0.4, py_rng,
                        char_y_sigma=0.40 * chaos, ink_rgb=tok_rgb, **sub_kwargs,
                    )
                    cx += col_ws[c_i] + col_gap
                ry += rh

            if bw > 0:
                draw_hand_delimiter(d_ink, rb, grid_x0 + inner_w + 3.0, top_y, bot_y, bw, tok_stroke_rgba, 2.7 * stroke_boldness, py_rng, chaos)
            cur_x += bw * 2 + inner_w + 14.0
            continue

        # 拟真笔误涂改彩蛋（仅对普通汉字以极低概率触发，默认 typo_rate=0 关闭）
        if typo_rate > 0.0 and "\u4e00" <= tok.text <= "\u9fff" and py_rng.random() < typo_rate:
            sloppy_sz = max(12, int(round(base_size * tok.scale * 0.94)))
            adv_err = paste_glyph_at(tok.text, sloppy_sz, cur_x, by, tok_rgb)
            # 轻划两道斜线表示笔误划掉
            draw_wobbly_line(d_ink, (cur_x - 2, by - sloppy_sz * 0.25), (cur_x + adv_err + 2, by - sloppy_sz * 0.52), tok_stroke_rgba, 2.2, py_rng, wobble=0.5)
            draw_wobbly_line(d_ink, (cur_x - 1, by - sloppy_sz * 0.08), (cur_x + adv_err + 1, by - sloppy_sz * 0.32), tok_stroke_rgba, 2.0, py_rng, wobble=0.5)
            cur_x += adv_err + 4.0

        # 普通字符绘制（优先命中个人高频真迹多变体掩码库）
        ch_scale = 0.86 if tok.text == "×" else (0.94 if tok.text in "−+=" else 1.0)
        size_jitter = float(np.clip(py_rng.gauss(1.0, 0.020 * chaos * size_jitter_mult), 0.88, 1.12))
        eff_size = max(12, int(round(base_size * tok.scale * tok_scale_mult * ch_scale * size_jitter)))
        angle = py_rng.gauss(-0.25 * chaos * angle_jitter_mult, 0.58 * chaos * angle_jitter_mult)
        shear = shear_base + py_rng.gauss(0.008 * chaos, 0.006 * chaos)
        char_alpha = base_alpha_scale * float(np.clip(py_rng.gauss(1.0, 0.048 * ink_variation), 0.76, 1.04))

        custom_mask = custom_bank.get_mask(tok.text, py_rng) if custom_bank else None
        if custom_mask is not None:
            patch, bbox, adv = _render_custom_glyph_patch(
                custom_mask, eff_size, tok_rgb, aspect_x, angle, shear, shear_y_base, char_alpha, chaos, elastic_warp, py_rng
            )
        else:
            fnt, _ = font_mgr.get_font(tok.text, eff_size)
            patch, bbox, adv = render_glyph_patch(
                tok.text, fnt, tok_rgb, aspect_x, angle, shear, char_alpha, chaos, py_rng,
                stroke_boldness=stroke_boldness, elastic_warp=elastic_warp, shear_y=shear_y_base,
            )

        glyph_h = max(1, bbox[3] - bbox[1])
        glyph_w = max(8, int(round(adv)))
        y_off = 0.0
        if tok.text in "，。、":
            y_off = base_size * 0.03 * tok.scale
        elif tok.text in "·":
            y_off = -base_size * 0.14 * tok.scale
        elif tok.text in ".":
            y_off = base_size * 0.02 * tok.scale
        elif tok.text in "—-−=≈+×→⇒⇔≤≥∝≠≡≅":
            y_off = -base_size * 0.11 * tok.scale
        elif tok.text in "°′":
            y_off = -base_size * 0.28 * tok.scale
        elif tok.text.isascii() and tok.text.isalnum():
            y_off = -base_size * 0.02 * tok.scale

        extra_pad_left = 1.8 if tok.text in "=≈+−×≤≥→⇒⇔∝≠≡≅" else 0.0
        pad_est = (patch.height - glyph_h) * 0.5
        draw_y = by - glyph_h - pad_est + y_off + py_rng.gauss(0.0, char_y_sigma)
        draw_x = cur_x + extra_pad_left + adv * 0.5 - patch.width * 0.5 + py_rng.gauss(0.0, 0.55 * chaos)

        px, py = int(round(draw_x)), int(round(draw_y))
        if -patch.width < px < W and -patch.height < py < H:
            crop = patch.crop((max(0, -px), max(0, -py), min(patch.width, W - px), min(patch.height, H - py)))
            if crop.width > 0 and crop.height > 0:
                ink_layer.alpha_composite(crop, (max(0, px), max(0, py)))

        # 精确单字紧凑包围盒（供画布自由描选与手绘重点方框使用）
        gx0 = cur_x + extra_pad_left
        gy0 = by - glyph_h + y_off - 2.0
        gx1 = gx0 + glyph_w
        gy1 = by + y_off + 4.0
        if char_boxes_out is not None and char_key:
            char_boxes_out.append(
                {
                    "k": char_key,
                    "x": int(round(gx0)),
                    "y": int(round(gy0)),
                    "w": max(10, int(round(gx1 - gx0))),
                    "h": max(14, int(round(gy1 - gy0))),
                    "c": tok.text,
                }
            )
        update_box_run(tok_box, gx0, gy0, gx1, gy1)

        if tok.text in "，。；：、）！？":
            cur_x += adv * 0.74 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text in "（":
            cur_x += adv * 0.82 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text in "=≈+−×≤≥→⇒⇔∝≠≡≅":
            cur_x += adv + 4.5 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text.isascii() or tok.text in "·°′²³αβγδεζηθλμπρσφχψωΓΔΘΛΠΦΨΩ∂∇∫∬∮∑∏∞∠⊥∥△∈∉⊂⊆∪∩∀∃⋮⋱":
            cur_x += adv + 2.4 + py_rng.gauss(0, 0.55 * chaos)
        else:
            cur_x += adv + word_spacing + py_rng.gauss(0, 0.75 * chaos)

    flush_ul(cur_x)
    flush_box()

    # 统一绘制本行手绘下划线 / 红线 / 波浪线
    for ul_kind, ux0, ux1, uy, urgb in ul_runs:
        urgba = (urgb[0], urgb[1], urgb[2], int(np.clip(232 * ink_density, 175, 255)))
        if ul_kind == "wave":
            draw_wavy_underline(d_ink, ux0, ux1, uy + 1.0, urgba, 2.3 * stroke_boldness, py_rng)
        else:
            draw_wobbly_line(d_ink, (ux0, uy), (ux1, uy + py_rng.uniform(-0.8, 0.8)), urgba, 2.4 * stroke_boldness, py_rng, wobble=0.55 * chaos)

    # 统一绘制本行手绘重点方框（红框 / 黑框 / 蓝框）
    box_color_map = {
        "red_box": INK_PRESETS["red"],
        "black_box": INK_PRESETS["black"],
        "blue_box": INK_PRESETS["blue"],
    }
    for bkind, bx0, by0, bx1, by1 in box_runs:
        brgb = box_color_map.get(bkind, INK_PRESETS["red"])
        brgba = (brgb[0], brgb[1], brgb[2], int(np.clip(235 * ink_density, 175, 255)))
        draw_hand_box(d_ink, bx0, by0, bx1, by1, brgba, 2.4 * stroke_boldness, py_rng, chaos=chaos)

    return cur_x


# ============================================================
# SVG 示意图与普通位图转手绘线稿
# ============================================================

def sample_svg_path(d_str: str) -> List[List[Tuple[float, float]]]:
    tokens = re.findall(r"[MLQCZmlqcz]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d_str)
    subpaths, cur_pts, cmd, i = [], [], "", 0
    while i < len(tokens):
        tk = tokens[i]
        if tk in ("M", "L", "Q", "C", "Z", "m", "l", "q", "c", "z"):
            cmd = tk
            if cmd in ("Z", "z") and cur_pts:
                cur_pts.append(cur_pts[0])
            i += 1
            continue
        if cmd == "M" and i + 1 < len(tokens):
            if cur_pts:
                subpaths.append(cur_pts)
            cur_pts = [(float(tokens[i]), float(tokens[i + 1]))]
            cmd = "L"
            i += 2
        elif cmd == "m" and i + 1 < len(tokens):
            ox, oy = cur_pts[-1] if cur_pts else (0.0, 0.0)
            if cur_pts:
                subpaths.append(cur_pts)
            cur_pts = [(ox + float(tokens[i]), oy + float(tokens[i + 1]))]
            cmd = "l"
            i += 2
        elif cmd == "L" and i + 1 < len(tokens):
            cur_pts.append((float(tokens[i]), float(tokens[i + 1])))
            i += 2
        elif cmd == "l" and i + 1 < len(tokens) and cur_pts:
            ox, oy = cur_pts[-1]
            cur_pts.append((ox + float(tokens[i]), oy + float(tokens[i + 1])))
            i += 2
        elif cmd == "Q" and i + 3 < len(tokens) and cur_pts:
            cx, cy, ex, ey = map(float, tokens[i : i + 4])
            sx, sy = cur_pts[-1]
            for s in range(1, 17):
                t = s / 16.0
                omt = 1.0 - t
                cur_pts.append((omt * omt * sx + 2 * omt * t * cx + t * t * ex, omt * omt * sy + 2 * omt * t * cy + t * t * ey))
            i += 4
        elif cmd == "C" and i + 5 < len(tokens) and cur_pts:
            c1x, c1y, c2x, c2y, ex, ey = map(float, tokens[i : i + 6])
            sx, sy = cur_pts[-1]
            for s in range(1, 21):
                t = s / 20.0
                omt = 1.0 - t
                px = omt**3 * sx + 3 * omt**2 * t * c1x + 3 * omt * t**2 * c2x + t**3 * ex
                py = omt**3 * sy + 3 * omt**2 * t * c1y + 3 * omt * t**2 * c2y + t**3 * ey
                cur_pts.append((px, py))
            i += 6
        else:
            i += 1
    if cur_pts:
        subpaths.append(cur_pts)
    return subpaths


def render_svg_handdrawn(
    ink_layer: Image.Image,
    svg_path: str,
    x_left: float,
    y_top: float,
    target_width: float,
    font_mgr: FontManager,
    config: RenderConfig,
    py_rng: random.Random,
    override_color: str = "",
) -> float:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    vb = root.attrib.get("viewBox", "")
    if vb:
        _, _, vw, vh = map(float, vb.split())
    else:
        vw, vh = float(root.attrib.get("width", "760")), float(root.attrib.get("height", "300"))
    scale = target_width / vw
    d_ink = ImageDraw.Draw(ink_layer, "RGBA")
    ink_rgb = parse_hex_color(override_color) if override_color else config.resolve_ink_rgb()
    stroke_rgba = (*ink_rgb, int(np.clip(240 * config.ink_density, 180, 255)))

    def tx_pt(x: float, y: float, ox: float, oy: float) -> Tuple[float, float]:
        return x_left + (x + ox) * scale, y_top + (y + oy) * scale

    def walk(elem: ET.Element, ox: float, oy: float):
        tag = elem.tag.split("}")[-1]
        if tag in ("defs", "title"):
            return
        tr = elem.attrib.get("transform", "")
        cur_ox, cur_oy = ox, oy
        m_tr = re.search(r"translate\(\s*([-\d.]+)[\s,]+([-\d.]+)\s*\)", tr)
        if m_tr:
            cur_ox += float(m_tr.group(1))
            cur_oy += float(m_tr.group(2))
        if tag == "rect" and elem.attrib.get("width") != "100%":
            rx, ry = float(elem.attrib.get("x", "0")), float(elem.attrib.get("y", "0"))
            rw, rh = float(elem.attrib.get("width", "0")), float(elem.attrib.get("height", "0"))
            corners = [tx_pt(px, py, cur_ox, cur_oy) for px, py in [(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh)]]
            for k in range(4):
                draw_wobbly_line(d_ink, corners[k], corners[(k + 1) % 4], stroke_rgba, max(2.2, 2.0 * scale * 0.9), py_rng)
        elif tag == "circle":
            pcx, pcy = tx_pt(float(elem.attrib.get("cx", "0")), float(elem.attrib.get("cy", "0")), cur_ox, cur_oy)
            r = float(elem.attrib.get("r", "3")) * scale
            steps = max(14, int(r * 1.5))
            pts = [(pcx + r * math.cos(math.tau * s / steps), pcy + r * math.sin(math.tau * s / steps)) for s in range(steps + 1)]
            d_ink.line(pts, fill=stroke_rgba, width=max(2, int(round(2.0 * scale))), joint="curve")
        elif tag == "line":
            p0 = tx_pt(float(elem.attrib.get("x1", "0")), float(elem.attrib.get("y1", "0")), cur_ox, cur_oy)
            p1 = tx_pt(float(elem.attrib.get("x2", "0")), float(elem.attrib.get("y2", "0")), cur_ox, cur_oy)
            draw_wobbly_line(d_ink, p0, p1, stroke_rgba, max(2.2, float(elem.attrib.get("stroke-width", "2")) * scale * 0.92), py_rng)
        elif tag == "path":
            dash_attr = elem.attrib.get("stroke-dasharray", "")
            dash = [float(v) * scale for v in re.findall(r"[\d.]+", dash_attr)] or None
            has_arrow = "arrow" in elem.attrib.get("marker-end", "")
            w = max(2.2, float(elem.attrib.get("stroke-width", "2")) * scale * 0.92)
            for sp in sample_svg_path(elem.attrib.get("d", "")):
                t_pts = [tx_pt(px, py, cur_ox, cur_oy) for px, py in sp]
                if len(t_pts) == 2:
                    draw_wobbly_line(d_ink, t_pts[0], t_pts[1], stroke_rgba, w, py_rng, dash=dash)
                else:
                    draw_wobbly_polyline(d_ink, t_pts, stroke_rgba, w, py_rng, dash=dash)
                if has_arrow and len(t_pts) >= 2:
                    draw_hand_arrow(d_ink, t_pts[-1], t_pts[-2], stroke_rgba, w, py_rng)
        elif tag == "text":
            txt = "".join(elem.itertext()).strip()
            if txt:
                lbl_size = max(21.0, min(30.0, 16.2 * scale))
                toks = parse_inline(convert_math_slashes_to_frac(txt) if config.auto_frac else txt, 1.0)
                tw, _, _ = measure_tokens(toks, font_mgr, lbl_size, config.aspect_x, -0.8)
                px, py = tx_pt(float(elem.attrib.get("x", "0")), float(elem.attrib.get("y", "0")), cur_ox, cur_oy)
                anc = elem.attrib.get("text-anchor", "start")
                if anc == "middle":
                    px -= tw * 0.5
                elif anc == "end":
                    px -= tw
                draw_token_list(
                    ink_layer, toks, px, py, font_mgr, lbl_size, config.aspect_x, -0.8, py_rng,
                    char_y_sigma=0.45 * config.chaos, ink_rgb=ink_rgb, ink_density=config.ink_density, chaos=config.chaos,
                    stroke_boldness=config.stroke_boldness, elastic_warp=config.elastic_warp,
                )
        for child in elem:
            walk(child, cur_ox, cur_oy)

    walk(root, 0.0, 0.0)
    return vh * scale


def render_bitmap_handdrawn(
    ink_layer: Image.Image,
    image_path: str,
    x_left: float,
    y_top: float,
    target_width: float,
    target_height: float,
    config: RenderConfig,
    override_color: str = "",
):
    """将普通位图转为透明底手绘黑笔线稿或灰度扫描图，无缝融入作业纸。"""
    with Image.open(image_path) as src:
        rgba = src.convert("RGBA")
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        white_bg.alpha_composite(rgba)
        tw = max(16, int(round(target_width)))
        th = max(16, int(round(target_height)))
        gray_img = white_bg.convert("L").resize((tw, th), Image.Resampling.LANCZOS)

    g = np.asarray(gray_img, dtype=np.float32) / 255.0

    if config.image_mode == "grayscale":
        ink_alpha = np.clip((0.95 - g) / 0.85, 0.0, 1.0)
        ink_alpha[ink_alpha < 0.05] = 0.0
    else:
        blur_img = gray_img.filter(ImageFilter.GaussianBlur(radius=6.0))
        blur = np.asarray(blur_img, dtype=np.float32) / 255.0
        dodge = np.clip(g / (blur + 1e-3), 0.0, 1.0)
        dark_preserve = np.clip((g - 0.14) / 0.72, 0.0, 1.0)
        combined = np.minimum(dodge, dark_preserve)
        ink_alpha = np.clip((0.91 - combined) / 0.52, 0.0, 1.0) ** 1.15
        ink_alpha[ink_alpha < 0.08] = 0.0

    alpha_u8 = np.clip(ink_alpha * 242.0 * config.ink_density, 0.0, 255.0).astype(np.uint8)
    ink_rgb = parse_hex_color(override_color) if override_color else config.resolve_ink_rgb()
    out_arr = np.zeros((th, tw, 4), dtype=np.uint8)
    out_arr[:, :, 0] = ink_rgb[0]
    out_arr[:, :, 1] = ink_rgb[1]
    out_arr[:, :, 2] = ink_rgb[2]
    out_arr[:, :, 3] = alpha_u8
    sketch_patch = Image.fromarray(out_arr, mode="RGBA")

    W, H = ink_layer.size
    px, py = int(round(x_left)), int(round(y_top))
    if -tw < px < W and -th < py < H:
        crop = sketch_patch.crop((max(0, -px), max(0, -py), min(tw, W - px), min(th, H - py)))
        if crop.width > 0 and crop.height > 0:
            ink_layer.alpha_composite(crop, (max(0, px), max(0, py)))


# ============================================================
# 两阶段渲染管线：支持 block_overrides 与精确 RegionBox 导出
# ============================================================

def _block_label(blk: Block) -> str:
    if blk.kind == "table" and blk.rows:
        return f"表格 ({len(blk.rows)}×{max(len(r) for r in blk.rows)})"
    if blk.kind == "svg":
        return f"SVG 简图 ({os.path.basename(blk.svg_path)})"
    if blk.kind == "image":
        return f"手绘插图 ({os.path.basename(blk.image_path)})"
    clean = re.sub(r"\[/?[a-zA-Z0-9_=#.]+\]", "", blk.text).strip()
    prefix = {"h1": "标题", "h2": "小标题", "eq": "公式", "p": "段落"}.get(blk.kind, "文本")
    return f"{prefix}: {clean[:18]}" if clean else prefix


def plan_pages(
    blocks: List[Block], font_mgr: FontManager, config: RenderConfig
) -> List[PagePlan]:
    """分页规划并输出每页交互热区 RegionBox，同时原生应用单块手动微调覆盖层（dx/dy/scale/color）。"""
    py_rng = random.Random(config.seed)
    W, H = PAGE_WIDTH, PAGE_HEIGHT
    ml, mr, mt, mb = config.margin_left, config.margin_right, config.margin_top, config.margin_bottom
    usable_w = W - ml - mr
    base_size = config.font_size
    aspect_x = config.aspect_x
    word_spacing = config.word_spacing
    min_line_step = config.line_spacing
    chaos = config.chaos
    lw_mult = config.line_wave
    overrides = config.block_overrides or {}

    use_snap = (config.paper_type == "lined") and config.snap_to_lines
    first_line_y, line_step = get_lined_grid_params(config)

    pages: List[PagePlan] = []
    cur_plan = PagePlan(page_index=0)
    cur_y = float(mt)
    has_content = False

    def finish_page():
        nonlocal cur_plan, cur_y, has_content
        if not has_content:
            return
        pages.append(cur_plan)
        cur_plan = PagePlan(page_index=len(pages))
        cur_y = float(mt)
        has_content = False

    def ensure_space(needed_h: float):
        if has_content and cur_y + needed_h > H - mb:
            finish_page()

    def place_baseline(asc: float, desc: float, top_pad: float, bottom_pad: float) -> Tuple[float, float]:
        if not use_snap:
            needed = max(min_line_step, asc + desc + top_pad + bottom_pad)
            ensure_space(needed)
            bl = cur_y + asc + top_pad
            next_y = bl + max(19.0, desc + bottom_pad)
            return bl, next_y

        min_bl = cur_y + asc + 3.0
        slot_k = max(0, math.ceil((min_bl - (first_line_y - 4.0)) / line_step))
        rule_y = first_line_y + slot_k * line_step
        bl = rule_y - 4.0
        if has_content and (bl + desc + 4.0 > H - mb):
            finish_page()
            min_bl = cur_y + asc + 3.0
            slot_k = max(0, math.ceil((min_bl - (first_line_y - 4.0)) / line_step))
            rule_y = first_line_y + slot_k * line_step
            bl = rule_y - 4.0
        next_y = max(rule_y + 2.0, bl + desc + 4.0)
        return bl, next_y

    def get_ovr(blk: Block) -> Tuple[float, float, float, str, str]:
        ov = overrides.get(str(blk.block_id)) or {}
        dx = float(ov.get("dx", 0.0))
        dy = float(ov.get("dy", 0.0))
        sc = float(max(0.55, min(1.85, float(ov.get("scale", 1.0)))))
        col = str(ov.get("color", "") or "")
        ul = str(ov.get("underline", "") or "")
        return dx, dy, sc, col, ul

    def merge_region(plan: PagePlan, blk: Block, x0: float, y0: float, x1: float, y1: float):
        # 同一页同一 block_id 的多行合并为一个清爽的整体选区框
        for reg in plan.regions:
            if reg.block_id == blk.block_id:
                nx0 = min(reg.x, x0)
                ny0 = min(reg.y, y0)
                nx1 = max(reg.x + reg.w, x1)
                ny1 = max(reg.y + reg.h, y1)
                reg.x, reg.y, reg.w, reg.h = nx0, ny0, max(20.0, nx1 - nx0), max(20.0, ny1 - ny0)
                return
        plan.regions.append(
            RegionBox(
                block_id=blk.block_id,
                kind=blk.kind,
                x=x0,
                y=y0,
                w=max(24.0, x1 - x0),
                h=max(24.0, y1 - y0),
                src_start_line=blk.src_start_line,
                src_end_line=blk.src_end_line,
                label=_block_label(blk),
            )
        )

    for blk in blocks:
        if blk.kind == "gap":
            if has_content:
                if use_snap:
                    cur_y += line_step * 0.35
                else:
                    cur_y += 15.0 + py_rng.uniform(-1.5, 1.8) * chaos
            continue

        dx, dy, blk_scale, ov_color, ov_ul = get_ovr(blk)

        if blk.kind in ("h1", "h2"):
            eff_fs = base_size * blk_scale
            sc = 1.14 if blk.kind == "h1" else 1.03
            toks = parse_inline(blk.text, scale=sc)
            wrapped = wrap_tokens(
                toks, usable_w, font_mgr, eff_fs, aspect_x, word_spacing,
                0.0, 0.0 if blk.kind == "h1" else 26.0,
            )
            est_h = len(wrapped) * (74.0 if blk.kind == "h1" else 64.0) * blk_scale + (18.0 if blk.kind == "h1" else 95.0)
            ensure_space(est_h)
            if blk.kind == "h2" and has_content and cur_y > mt + 20 and not use_snap:
                cur_y += 10.0
            for ind, ltoks in wrapped:
                lw, asc, desc = measure_tokens(ltoks, font_mgr, eff_fs, aspect_x, word_spacing)
                bl, cur_y = place_baseline(asc, desc, 5.0, 11.0)
                lx = ml + ind + py_rng.gauss(0, 2.0 * chaos) + dx
                ly = bl + dy
                cur_plan.ops.append(
                    LineOp(
                        block_id=blk.block_id, tokens=ltoks, x_start=lx, baseline_y=ly,
                        font_size=eff_fs, word_spacing=word_spacing,
                        line_slope=py_rng.gauss(0.0, (0.0004 if use_snap else 0.0010) * chaos * lw_mult),
                        wave_amp=(0.55 if use_snap else 1.2) * chaos * lw_mult,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.45 if use_snap else 0.65) * chaos,
                        override_color=ov_color, override_underline=ov_ul,
                    )
                )
                merge_region(cur_plan, blk, lx - 6, ly - asc - 6, lx + lw + 8, ly + desc + 8)
                has_content = True
            if blk.kind == "h1" and not use_snap:
                cur_y += 10.0
            continue

        if blk.kind == "eq":
            eff_fs = base_size * blk_scale
            toks = parse_inline(blk.text, scale=1.0)
            for ind, ltoks in wrap_tokens(toks, usable_w, font_mgr, eff_fs, aspect_x, word_spacing * 0.7, 52.0, 88.0):
                lw, asc, desc = measure_tokens(ltoks, font_mgr, eff_fs, aspect_x, word_spacing * 0.7)
                bl, cur_y = place_baseline(asc, desc, 8.0, 14.0)
                lx = ml + ind + py_rng.gauss(0, 2.2 * chaos) + dx
                ly = bl + dy
                cur_plan.ops.append(
                    LineOp(
                        block_id=blk.block_id, tokens=ltoks, x_start=lx, baseline_y=ly,
                        font_size=eff_fs, word_spacing=word_spacing * 0.7,
                        line_slope=py_rng.gauss(0.0, (0.0004 if use_snap else 0.0010) * chaos * lw_mult),
                        wave_amp=(0.55 if use_snap else 1.2) * chaos * lw_mult,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.42 if use_snap else 0.55) * chaos,
                        override_color=ov_color, override_underline=ov_ul,
                    )
                )
                merge_region(cur_plan, blk, lx - 8, ly - asc - 8, lx + lw + 10, ly + desc + 10)
                has_content = True
            continue

        if blk.kind == "p":
            eff_fs = base_size * blk_scale
            toks = parse_inline(blk.text, scale=1.0)
            if blk.indent_level >= 1:
                fi, hi = eff_fs * 0.90, eff_fs * 0.90
            elif re.match(r"^(\d+\.|\(\d+\)|\([a-z]\)|[a-z]\)|①|②|③|④|•|-)\s*", blk.text):
                fi, hi = 0.0, eff_fs * 0.95
            else:
                fi, hi = 0.0, 0.0
            for ind, ltoks in wrap_tokens(toks, usable_w, font_mgr, eff_fs, aspect_x, word_spacing, fi, hi):
                lw, asc, desc = measure_tokens(ltoks, font_mgr, eff_fs, aspect_x, word_spacing)
                bl, cur_y = place_baseline(asc, desc, 5.0, 11.0)
                if not use_snap:
                    cur_y += py_rng.uniform(-1.0, 1.4) * chaos
                lx = ml + ind + py_rng.gauss(0, 2.5 * chaos) + dx
                ly = bl + dy
                cur_plan.ops.append(
                    LineOp(
                        block_id=blk.block_id, tokens=ltoks, x_start=lx, baseline_y=ly,
                        font_size=eff_fs, word_spacing=word_spacing,
                        line_slope=py_rng.gauss(0.0, (0.00045 if use_snap else 0.0013) * chaos * lw_mult),
                        wave_amp=(0.6 if use_snap else 1.5) * chaos * lw_mult,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.48 if use_snap else 0.72) * chaos,
                        override_color=ov_color, override_underline=ov_ul,
                    )
                )
                merge_region(cur_plan, blk, lx - 6, ly - asc - 6, lx + lw + 8, ly + desc + 8)
                has_content = True
            continue

        if blk.kind == "table" and blk.rows:
            rows = blk.rows
            ncols = max(len(r) for r in rows)
            tbl_size = max(20.0, base_size * 0.78 * min(1.35, max(0.65, blk_scale)))
            pad_x, pad_y = 14.0 * blk_scale, 9.0 * blk_scale
            raw_col_w = [80.0 * blk_scale] * ncols
            for r in rows:
                for c_idx, cell in enumerate(r):
                    cw, _, _ = measure_tokens(parse_inline(cell), font_mgr, tbl_size, aspect_x, -0.8)
                    raw_col_w[c_idx] = max(raw_col_w[c_idx], min(cw + pad_x * 2, usable_w * 0.46))
            sum_w = sum(raw_col_w)
            base_tbl_w = min(usable_w - 18.0, max(usable_w * 0.84, sum_w))
            tbl_w = max(280.0, min(usable_w + 80.0, base_tbl_w * blk_scale))
            col_ws = [w * (tbl_w / sum_w) for w in raw_col_w]

            wrapped_grid, row_hs = [], []
            for r in rows:
                w_row, max_h = [], max(38.0, tbl_size * 1.52)
                for c_idx in range(ncols):
                    cell_txt = r[c_idx] if c_idx < len(r) else ""
                    clines = wrap_tokens(
                        parse_inline(cell_txt),
                        max(40.0, col_ws[c_idx] - pad_x * 2 - 12.0),
                        font_mgr, tbl_size, aspect_x, -0.8,
                    )
                    ch_total, line_metrics = pad_y * 2, []
                    for _, cl in clines:
                        cw_l, ca, cd = measure_tokens(cl, font_mgr, tbl_size, aspect_x, -0.8)
                        lh = max(32.0, ca + cd + 9.0)
                        line_metrics.append((cl, cw_l, ca, lh))
                        ch_total += lh
                    w_row.append(line_metrics)
                    max_h = max(max_h, ch_total)
                wrapped_grid.append(w_row)
                row_hs.append(max_h)

            if sum(row_hs) + 24.0 <= (H - mt - mb - 40):
                ensure_space(sum(row_hs) + 24.0)
            else:
                ensure_space(row_hs[0] + (row_hs[1] if len(row_hs) > 1 else 0) + 40)

            cur_y += 10.0
            x0 = ml + 8.0 + py_rng.gauss(0, 1.8 * chaos) + dx
            row_ptr = 0
            while row_ptr < len(rows):
                chunk_indices = [0] if row_ptr > 0 else []
                chunk_h = row_hs[0] if row_ptr > 0 else 0.0
                while row_ptr < len(rows):
                    rh = row_hs[row_ptr]
                    if chunk_indices and cur_y + chunk_h + rh > H - mb:
                        break
                    chunk_indices.append(row_ptr)
                    chunk_h += rh
                    row_ptr += 1

                ty0 = cur_y + dy
                cur_plan.ops.append(
                    TableChunkOp(
                        block_id=blk.block_id, x0=x0, y0=ty0, tbl_w=tbl_w, ncols=ncols,
                        col_ws=col_ws, tbl_size=tbl_size, pad_x=pad_x, pad_y=pad_y,
                        chunk_indices=chunk_indices, row_hs=row_hs, wrapped_grid=wrapped_grid,
                        override_color=ov_color,
                    )
                )
                merge_region(cur_plan, blk, x0 - 6, ty0 - 6, x0 + tbl_w + 6, ty0 + chunk_h + 6)
                cur_y += chunk_h + 18.0
                has_content = True
                if row_ptr < len(rows):
                    finish_page()
            continue

        if blk.kind == "svg" and blk.svg_path and os.path.exists(blk.svg_path):
            tree = ET.parse(blk.svg_path)
            root = tree.getroot()
            vb = root.attrib.get("viewBox", "")
            vw, vh = (
                map(float, vb.split()[2:4])
                if vb
                else (float(root.attrib.get("width", "760")), float(root.attrib.get("height", "300")))
            )
            base_w = min(usable_w - 20.0, 1340.0, 455.0 * vw / max(1.0, vh))
            target_w = max(140.0, min(usable_w + 60.0, base_w * blk_scale))
            est_h = vh * (target_w / vw)
            ensure_space(est_h + 32.0)
            cur_y += 10.0
            sx = ml + (usable_w - target_w) * 0.5 + dx
            sy = cur_y + dy
            cur_plan.ops.append(
                SvgOp(block_id=blk.block_id, svg_path=blk.svg_path, x_left=sx, y_top=sy, target_width=target_w, override_color=ov_color)
            )
            merge_region(cur_plan, blk, sx - 6, sy - 6, sx + target_w + 6, sy + est_h + 6)
            cur_y += est_h + 22.0
            has_content = True
            continue

        if blk.kind == "image" and blk.image_path and os.path.exists(blk.image_path):
            with Image.open(blk.image_path) as im:
                iw, ih = im.size
            max_img_w = min(usable_w - 40.0, 1180.0)
            max_img_h = min(H - mt - mb - 120.0, 620.0)
            scale = min(max_img_w / max(1, iw), max_img_h / max(1, ih), 1.6) * blk_scale
            target_w, target_h = max(120.0, iw * scale), max(80.0, ih * scale)
            ensure_space(target_h + 34.0)
            cur_y += 12.0
            ix = ml + (usable_w - target_w) * 0.5 + dx
            iy = cur_y + dy
            cur_plan.ops.append(
                ImageOp(
                    block_id=blk.block_id, image_path=blk.image_path, x_left=ix, y_top=iy,
                    target_width=target_w, target_height=target_h, override_color=ov_color,
                )
            )
            merge_region(cur_plan, blk, ix - 6, iy - 6, ix + target_w + 6, iy + target_h + 6)
            cur_y += target_h + 22.0
            has_content = True
            continue

    finish_page()
    if not pages:
        pages.append(PagePlan(page_index=0))
    return pages


def render_page_plan(
    plan: PagePlan,
    font_mgr: FontManager,
    config: RenderConfig,
    char_boxes_out: Optional[List[Dict[str, Any]]] = None,
) -> Image.Image:
    """将单个 PagePlan 确定性地光栅化为 A4 图像，并可选输出每个字符的精确像素热区。"""
    page_seed = config.seed + plan.page_index * 997
    py_rng = random.Random(page_seed)
    np_rng = np.random.default_rng(page_seed)

    W, H = PAGE_WIDTH, PAGE_HEIGHT
    usable_w = W - config.margin_left - config.margin_right
    default_ink_rgb = config.resolve_ink_rgb()
    custom_bank = get_custom_glyph_bank(config.custom_glyph_set)
    ink_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d_ink = ImageDraw.Draw(ink_layer, "RGBA")

    block_seq: Dict[int, List[int]] = {}

    def get_seq(bid: int) -> List[int]:
        if bid not in block_seq:
            block_seq[bid] = [0]
        return block_seq[bid]

    common_style = dict(
        ink_density=config.ink_density,
        chaos=config.chaos,
        stroke_boldness=config.stroke_boldness,
        elastic_warp=config.elastic_warp,
        slant_bias=config.slant_bias,
        stroke_uptilt=config.stroke_uptilt,
        size_jitter_mult=config.size_jitter,
        angle_jitter_mult=config.angle_jitter,
        ink_variation=config.ink_variation,
        typo_rate=config.typo_rate,
        custom_bank=custom_bank,
        char_overrides=config.char_overrides,
        char_boxes_out=char_boxes_out,
    )

    for op in plan.ops:
        if isinstance(op, LineOp):
            eff_rgb = parse_hex_color(op.override_color) if op.override_color else default_ink_rgb
            draw_token_list(
                ink_layer,
                op.tokens,
                op.x_start,
                op.baseline_y,
                font_mgr,
                op.font_size,
                config.aspect_x,
                op.word_spacing,
                py_rng,
                line_slope=op.line_slope,
                wave_amp=op.wave_amp,
                wave_phase=op.wave_phase,
                usable_width=usable_w,
                char_y_sigma=op.char_y_sigma,
                ink_rgb=eff_rgb,
                override_underline=op.override_underline,
                block_id=op.block_id,
                seq_counter=get_seq(op.block_id),
                **common_style,
            )
        elif isinstance(op, TableChunkOp):
            eff_rgb = parse_hex_color(op.override_color) if op.override_color else default_ink_rgb
            y0, ry_cur = op.y0, op.y0
            strong_rgba = (*eff_rgb, int(np.clip(228 * config.ink_density, 165, 255)))
            light_rgba = (*INK_CHARCOAL, int(np.clip(195 * config.ink_density, 140, 235)))
            for local_i, r_idx in enumerate(op.chunk_indices):
                is_strong = local_i in (0, 1)
                over = py_rng.uniform(2.0, 4.0)
                draw_wobbly_line(
                    d_ink,
                    (op.x0 - over, ry_cur),
                    (op.x0 + op.tbl_w + over, ry_cur),
                    strong_rgba if is_strong else light_rgba,
                    (2.5 if is_strong else 1.8) * config.stroke_boldness,
                    py_rng,
                    wobble=0.5 * config.chaos,
                )
                ry_cur += op.row_hs[r_idx]
            draw_wobbly_line(
                d_ink, (op.x0 - 3.0, ry_cur), (op.x0 + op.tbl_w + 3.0, ry_cur),
                strong_rgba, 2.5 * config.stroke_boldness, py_rng, wobble=0.5 * config.chaos,
            )

            rx_cur = op.x0
            for c_idx in range(op.ncols + 1):
                is_edge = c_idx in (0, op.ncols)
                draw_wobbly_line(
                    d_ink,
                    (rx_cur, y0 - 2.5),
                    (rx_cur, ry_cur + 2.5),
                    strong_rgba if is_edge else light_rgba,
                    (2.4 if is_edge else 1.7) * config.stroke_boldness,
                    py_rng,
                    wobble=0.5 * config.chaos,
                )
                if c_idx < op.ncols:
                    rx_cur += op.col_ws[c_idx]

            ry_cur = y0
            tbl_style = {**common_style, "typo_rate": 0.0}
            for local_i, r_idx in enumerate(op.chunk_indices):
                rx_cur = op.x0
                for c_idx, cell_lines in enumerate(op.wrapped_grid[r_idx]):
                    cy_cell = ry_cur + op.pad_y
                    for cl, cw_l, ca, lh in cell_lines:
                        cx_draw = (
                            rx_cur + (op.col_ws[c_idx] - cw_l) * 0.5
                            if (local_i == 0 or (len(cell_lines) == 1 and cw_l < op.col_ws[c_idx] * 0.58 and c_idx > 0))
                            else rx_cur + op.pad_x
                        )
                        draw_token_list(
                            ink_layer,
                            cl,
                            cx_draw,
                            cy_cell + ca + 2.0,
                            font_mgr,
                            op.tbl_size,
                            config.aspect_x,
                            -0.8,
                            py_rng,
                            char_y_sigma=0.5 * config.chaos,
                            ink_rgb=eff_rgb,
                            block_id=op.block_id,
                            seq_counter=get_seq(op.block_id),
                            **tbl_style,
                        )
                        cy_cell += lh
                    rx_cur += op.col_ws[c_idx]
                ry_cur += op.row_hs[r_idx]
        elif isinstance(op, SvgOp):
            render_svg_handdrawn(
                ink_layer, op.svg_path, op.x_left, op.y_top, op.target_width, font_mgr, config, py_rng,
                override_color=op.override_color,
            )
        elif isinstance(op, ImageOp):
            render_bitmap_handdrawn(
                ink_layer, op.image_path, op.x_left, op.y_top, op.target_width, op.target_height, config,
                override_color=op.override_color,
            )

    paper_img = build_paper(config, np_rng, W, H)
    return apply_postprocess(paper_img, ink_layer, config, np_rng, py_rng)


def render_blocks_to_pages(
    blocks: List[Block], font_mgr: FontManager, config: RenderConfig
) -> List[Image.Image]:
    """全量渲染所有页面（用于最终导出 PNG / PDF）。"""
    plans = plan_pages(blocks, font_mgr, config)
    return [render_page_plan(p, font_mgr, config) for p in plans]
