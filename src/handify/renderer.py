# -*- coding: utf-8 -*-
"""手写逐字光栅化、手绘矢量图形、分页规划与单页/全量渲染管线。"""

from __future__ import annotations

import math
import os
import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import INK_CHARCOAL, PAGE_HEIGHT, PAGE_WIDTH, RenderConfig
from .fonts import FontManager
from .layout import measure_tokens, wrap_tokens
from .paper import apply_postprocess, build_paper, get_lined_grid_params
from .parser import Block, Token, convert_math_slashes_to_frac, parse_inline


# ============================================================
# 页面绘制指令（将“布局分页”与“像素光栅化”彻底解耦，实现极速单页预览）
# ============================================================

@dataclass
class LineOp:
    tokens: List[Token]
    x_start: float
    baseline_y: float
    word_spacing: float
    line_slope: float
    wave_amp: float
    wave_phase: float
    char_y_sigma: float


@dataclass
class TableChunkOp:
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


@dataclass
class SvgOp:
    svg_path: str
    x_left: float
    y_top: float
    target_width: float


@dataclass
class PagePlan:
    page_index: int
    ops: List[object] = field(default_factory=list)


# ============================================================
# 单字图块与手绘抖动图元
# ============================================================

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
    a = int(np.clip(255 * alpha_scale, 180, 255))
    ox, oy = pad - bbox[0], pad - bbox[1]
    d.text((ox, oy), ch, font=font, fill=(r, g, b, a))
    d.text((ox + 0.55, oy + 0.35), ch, font=font, fill=(r, g, b, int(a * 0.68)))

    eff_aspect = aspect_x * float(np.clip(py_rng.gauss(1.0, 0.018 * chaos), 0.92, 1.08))
    if abs(eff_aspect - 1.0) > 1e-3:
        new_w = max(1, int(round(gw * eff_aspect)))
        patch = patch.resize((new_w, gh), Image.Resampling.BICUBIC)
        adv *= eff_aspect

    if abs(shear_x) > 1e-4:
        w0, h0 = patch.size
        shift = int(abs(shear_x) * h0) + 2
        patch = patch.transform(
            (w0 + shift * 2, h0),
            Image.Transform.AFFINE,
            (1.0, shear_x, -shift if shear_x >= 0 else -shift - shear_x * h0, 0.0, 1.0, 0.0),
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
) -> float:
    W, H = ink_layer.size
    d_ink = ImageDraw.Draw(ink_layer, "RGBA")
    cur_x = x_start
    alpha_scale = float(np.clip(0.98 * ink_density, 0.70, 1.0))
    stroke_alpha = int(np.clip(244 * ink_density, 185, 255))

    def local_y(x_pos: float) -> float:
        prog = (x_pos - x_start) / max(1.0, usable_width)
        return baseline_y + line_slope * (x_pos - x_start) + wave_amp * math.sin(wave_phase + prog * wave_freq * math.pi)

    for tok in tokens:
        by = local_y(cur_x)
        if tok.kind == "space":
            cur_x += base_size * 0.30 * tok.scale + py_rng.gauss(0, 0.8 * chaos)
            continue

        if tok.kind == "accent":
            x0 = cur_x
            cur_x = draw_token_list(
                ink_layer, tok.children or [], cur_x, by, font_mgr, base_size, aspect_x, -0.4,
                py_rng, char_y_sigma=0.45 * chaos, ink_rgb=ink_rgb, ink_density=ink_density, chaos=chaos,
            )
            cx = (x0 + cur_x) * 0.5 - 1.0
            ay = by - base_size * 0.70 * tok.scale
            rgba = (ink_rgb[0], ink_rgb[1], ink_rgb[2], stroke_alpha)
            if tok.accent == "dot":
                r = max(2.2, base_size * 0.055 * tok.scale)
                d_ink.ellipse([cx - r, ay - r, cx + r, ay + r], fill=rgba)
            elif tok.accent == "ddot":
                r = max(2.0, base_size * 0.05 * tok.scale)
                gap = max(3.5, base_size * 0.11 * tok.scale)
                d_ink.ellipse([cx - gap - r, ay - r, cx - gap + r, ay + r], fill=rgba)
                d_ink.ellipse([cx + gap - r, ay - r, cx + gap + r, ay + r], fill=rgba)
            elif tok.accent == "bar":
                hw = max(6.0, (cur_x - x0) * 0.42)
                draw_wobbly_line(d_ink, (cx - hw, ay), (cx + hw, ay), rgba, 2.4, py_rng, wobble=0.35 * chaos)
            elif tok.accent == "vec":
                hw = max(7.0, (cur_x - x0) * 0.46)
                draw_wobbly_line(d_ink, (cx - hw, ay), (cx + hw, ay), rgba, 2.2, py_rng, wobble=0.3 * chaos)
                draw_hand_arrow(d_ink, (cx + hw, ay), (cx - hw, ay), rgba, 2.0, py_rng, head_len=6.5)
            elif tok.accent == "hat":
                hw = max(5.5, (cur_x - x0) * 0.36)
                d_ink.line([(cx - hw, ay + 2.5), (cx, ay - 3.5), (cx + hw, ay + 2.5)], fill=rgba, width=2, joint="curve")
            cur_x += 1.0
            continue

        if tok.kind in ("sub", "sup"):
            y_shift = base_size * 0.16 if tok.kind == "sub" else -base_size * 0.34
            cur_x = draw_token_list(
                ink_layer, tok.children or [], cur_x, by + y_shift,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.45 * chaos, ink_rgb=ink_rgb, ink_density=ink_density, chaos=chaos,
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
                char_y_sigma=0.4 * chaos, ink_rgb=ink_rgb, ink_density=ink_density, chaos=chaos,
            )
            draw_wobbly_line(
                d_ink,
                (fx0, bar_y + py_rng.uniform(-0.4, 0.4) * chaos),
                (fx0 + fw, bar_y + py_rng.uniform(-0.5, 0.4) * chaos),
                (ink_rgb[0], ink_rgb[1], ink_rgb[2], stroke_alpha),
                2.6,
                py_rng,
                wobble=0.4 * chaos,
            )
            draw_token_list(
                ink_layer, den_t, fx0 + (fw - dw) * 0.5, bar_y + da + 3.0,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.4 * chaos, ink_rgb=ink_rgb, ink_density=ink_density, chaos=chaos,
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
            rgba = (ink_rgb[0], ink_rgb[1], ink_rgb[2], stroke_alpha)
            for k in range(len(rpts) - 1):
                draw_wobbly_line(d_ink, rpts[k], rpts[k + 1], rgba, 2.8, py_rng, wobble=0.45 * chaos)
            draw_token_list(
                ink_layer, inner_t, sx0 + hook_w + 2.0, by,
                font_mgr, base_size, aspect_x, -0.4, py_rng,
                char_y_sigma=0.45 * chaos, ink_rgb=ink_rgb, ink_density=ink_density, chaos=chaos,
            )
            cur_x = sx0 + hook_w + iw + 11.0
            continue

        ch_scale = 0.86 if tok.text == "×" else (0.94 if tok.text in "−+=" else 1.0)
        size_jitter = float(np.clip(py_rng.gauss(1.0, 0.020 * chaos), 0.92, 1.08))
        eff_size = max(12, int(round(base_size * tok.scale * ch_scale * size_jitter)))
        fnt, _ = font_mgr.get_font(tok.text, eff_size)

        angle = py_rng.gauss(-0.25 * chaos, 0.58 * chaos)
        shear = py_rng.gauss(0.008 * chaos, 0.006 * chaos)
        patch, bbox, adv = render_glyph_patch(
            tok.text, fnt, ink_rgb, aspect_x, angle, shear, alpha_scale, chaos, py_rng
        )
        glyph_h = max(1, bbox[3] - bbox[1])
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

        if tok.text in "，。；：、）！？":
            cur_x += adv * 0.74 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text in "（":
            cur_x += adv * 0.82 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text in "=≈+−×≤≥→⇒⇔∝≠≡≅":
            cur_x += adv + 4.5 + py_rng.gauss(0, 0.55 * chaos)
        elif tok.text.isascii() or tok.text in "·°′²³αβγδεζηθλμπρσφχψωΓΔΘΛΠΦΨΩ∂∇∫∬∮∑∏∞∠⊥∥△∈∉⊂⊆∪∩∀∃":
            cur_x += adv + 2.4 + py_rng.gauss(0, 0.55 * chaos)
        else:
            cur_x += adv + word_spacing + py_rng.gauss(0, 0.75 * chaos)
    return cur_x


# ============================================================
# SVG 示意图手绘重绘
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
    ink_rgb = config.resolve_ink_rgb()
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
                )
        for child in elem:
            walk(child, cur_ox, cur_oy)

    walk(root, 0.0, 0.0)
    return vh * scale


# ============================================================
# 两阶段渲染管线：阶段1 极速分页规划 + 阶段2 按页确定性光栅化
# ============================================================

def plan_pages(
    blocks: List[Block], font_mgr: FontManager, config: RenderConfig
) -> List[PagePlan]:
    """仅做度量、折行、横线纸基线吸附与分页规划（不进行位图绘制，耗时毫秒级）。"""
    py_rng = random.Random(config.seed)
    W, H = PAGE_WIDTH, PAGE_HEIGHT
    ml, mr, mt, mb = config.margin_left, config.margin_right, config.margin_top, config.margin_bottom
    usable_w = W - ml - mr
    base_size = config.font_size
    aspect_x = config.aspect_x
    word_spacing = config.word_spacing
    min_line_step = config.line_spacing
    chaos = config.chaos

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
        """计算文本基线位置；横线纸模式下自动将基线吸附到下一条可用横线。"""
        if not use_snap:
            needed = max(min_line_step, asc + desc + top_pad + bottom_pad)
            ensure_space(needed)
            bl = cur_y + asc + top_pad
            next_y = bl + max(19.0, desc + bottom_pad)
            return bl, next_y

        # 横线纸基线吸附：寻找满足 baseline - asc - 4 >= cur_y 的最小横线槽位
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

    for blk in blocks:
        if blk.kind == "gap":
            if has_content:
                if use_snap:
                    cur_y += line_step * 0.35
                else:
                    cur_y += 15.0 + py_rng.uniform(-1.5, 1.8) * chaos
            continue

        if blk.kind in ("h1", "h2"):
            sc = 1.14 if blk.kind == "h1" else 1.03
            toks = parse_inline(blk.text, scale=sc)
            wrapped = wrap_tokens(
                toks, usable_w, font_mgr, base_size, aspect_x, word_spacing,
                0.0, 0.0 if blk.kind == "h1" else 26.0,
            )
            est_h = len(wrapped) * (74.0 if blk.kind == "h1" else 64.0) + (18.0 if blk.kind == "h1" else 95.0)
            ensure_space(est_h)
            if blk.kind == "h2" and has_content and cur_y > mt + 20 and not use_snap:
                cur_y += 10.0
            for ind, ltoks in wrapped:
                _, asc, desc = measure_tokens(ltoks, font_mgr, base_size, aspect_x, word_spacing)
                bl, cur_y = place_baseline(asc, desc, 5.0, 11.0)
                cur_plan.ops.append(
                    LineOp(
                        tokens=ltoks,
                        x_start=ml + ind + py_rng.gauss(0, 2.0 * chaos),
                        baseline_y=bl,
                        word_spacing=word_spacing,
                        line_slope=py_rng.gauss(0.0, (0.0004 if use_snap else 0.0010) * chaos),
                        wave_amp=(0.55 if use_snap else 1.2) * chaos,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.45 if use_snap else 0.65) * chaos,
                    )
                )
                has_content = True
            if blk.kind == "h1" and not use_snap:
                cur_y += 10.0
            continue

        if blk.kind == "eq":
            toks = parse_inline(blk.text, scale=1.0)
            for ind, ltoks in wrap_tokens(toks, usable_w, font_mgr, base_size, aspect_x, word_spacing * 0.7, 52.0, 88.0):
                _, asc, desc = measure_tokens(ltoks, font_mgr, base_size, aspect_x, word_spacing * 0.7)
                bl, cur_y = place_baseline(asc, desc, 8.0, 12.0)
                cur_plan.ops.append(
                    LineOp(
                        tokens=ltoks,
                        x_start=ml + ind + py_rng.gauss(0, 2.2 * chaos),
                        baseline_y=bl,
                        word_spacing=word_spacing * 0.7,
                        line_slope=py_rng.gauss(0.0, (0.0004 if use_snap else 0.0010) * chaos),
                        wave_amp=(0.55 if use_snap else 1.2) * chaos,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.42 if use_snap else 0.55) * chaos,
                    )
                )
                has_content = True
            continue

        if blk.kind == "p":
            toks = parse_inline(blk.text, scale=1.0)
            if blk.indent_level >= 1:
                fi, hi = base_size * 0.90, base_size * 0.90
            elif re.match(r"^(\d+\.|\(\d+\)|\([a-z]\)|[a-z]\)|①|②|③|④|•|-)\s*", blk.text):
                fi, hi = 0.0, base_size * 0.95
            else:
                fi, hi = 0.0, 0.0
            for ind, ltoks in wrap_tokens(toks, usable_w, font_mgr, base_size, aspect_x, word_spacing, fi, hi):
                _, asc, desc = measure_tokens(ltoks, font_mgr, base_size, aspect_x, word_spacing)
                bl, cur_y = place_baseline(asc, desc, 5.0, 11.0)
                if not use_snap:
                    cur_y += py_rng.uniform(-1.0, 1.4) * chaos
                cur_plan.ops.append(
                    LineOp(
                        tokens=ltoks,
                        x_start=ml + ind + py_rng.gauss(0, 2.5 * chaos),
                        baseline_y=bl,
                        word_spacing=word_spacing,
                        line_slope=py_rng.gauss(0.0, (0.00045 if use_snap else 0.0013) * chaos),
                        wave_amp=(0.6 if use_snap else 1.5) * chaos,
                        wave_phase=py_rng.uniform(0, math.tau),
                        char_y_sigma=(0.48 if use_snap else 0.72) * chaos,
                    )
                )
                has_content = True
            continue

        if blk.kind == "table" and blk.rows:
            rows = blk.rows
            ncols = max(len(r) for r in rows)
            tbl_size = max(24.0, base_size * 0.78)
            pad_x, pad_y = 14.0, 9.0
            raw_col_w = [80.0] * ncols
            for r in rows:
                for c_idx, cell in enumerate(r):
                    cw, _, _ = measure_tokens(parse_inline(cell), font_mgr, tbl_size, aspect_x, -0.8)
                    raw_col_w[c_idx] = max(raw_col_w[c_idx], min(cw + pad_x * 2, usable_w * 0.46))
            sum_w = sum(raw_col_w)
            tbl_w = min(usable_w - 18.0, max(usable_w * 0.84, sum_w))
            col_ws = [w * (tbl_w / sum_w) for w in raw_col_w]

            wrapped_grid, row_hs = [], []
            for r in rows:
                w_row, max_h = [], max(42.0, tbl_size * 1.52)
                for c_idx in range(ncols):
                    cell_txt = r[c_idx] if c_idx < len(r) else ""
                    clines = wrap_tokens(
                        parse_inline(cell_txt),
                        max(40.0, col_ws[c_idx] - pad_x * 2 - 12.0),
                        font_mgr,
                        tbl_size,
                        aspect_x,
                        -0.8,
                    )
                    ch_total, line_metrics = pad_y * 2, []
                    for _, cl in clines:
                        cw_l, ca, cd = measure_tokens(cl, font_mgr, tbl_size, aspect_x, -0.8)
                        lh = max(36.0, ca + cd + 9.0)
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
            x0 = ml + 8.0 + py_rng.gauss(0, 1.8 * chaos)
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

                cur_plan.ops.append(
                    TableChunkOp(
                        x0=x0,
                        y0=cur_y,
                        tbl_w=tbl_w,
                        ncols=ncols,
                        col_ws=col_ws,
                        tbl_size=tbl_size,
                        pad_x=pad_x,
                        pad_y=pad_y,
                        chunk_indices=chunk_indices,
                        row_hs=row_hs,
                        wrapped_grid=wrapped_grid,
                    )
                )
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
            target_w = min(usable_w - 20.0, 1340.0, 455.0 * vw / max(1.0, vh))
            est_h = vh * (target_w / vw)
            ensure_space(est_h + 32.0)
            cur_y += 10.0
            cur_plan.ops.append(
                SvgOp(
                    svg_path=blk.svg_path,
                    x_left=ml + (usable_w - target_w) * 0.5,
                    y_top=cur_y,
                    target_width=target_w,
                )
            )
            cur_y += est_h + 22.0
            has_content = True
            continue

    finish_page()
    if not pages:
        pages.append(PagePlan(page_index=0))
    return pages


def render_page_plan(
    plan: PagePlan, font_mgr: FontManager, config: RenderConfig
) -> Image.Image:
    """将单个 PagePlan 确定性地光栅化为 A4 图像。"""
    page_seed = config.seed + plan.page_index * 997
    py_rng = random.Random(page_seed)
    np_rng = np.random.default_rng(page_seed)

    W, H = PAGE_WIDTH, PAGE_HEIGHT
    usable_w = W - config.margin_left - config.margin_right
    ink_rgb = config.resolve_ink_rgb()
    ink_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d_ink = ImageDraw.Draw(ink_layer, "RGBA")

    for op in plan.ops:
        if isinstance(op, LineOp):
            draw_token_list(
                ink_layer,
                op.tokens,
                op.x_start,
                op.baseline_y,
                font_mgr,
                config.font_size,
                config.aspect_x,
                op.word_spacing,
                py_rng,
                line_slope=op.line_slope,
                wave_amp=op.wave_amp,
                wave_phase=op.wave_phase,
                usable_width=usable_w,
                char_y_sigma=op.char_y_sigma,
                ink_rgb=ink_rgb,
                ink_density=config.ink_density,
                chaos=config.chaos,
            )
        elif isinstance(op, TableChunkOp):
            y0, ry_cur = op.y0, op.y0
            strong_rgba = (*ink_rgb, int(np.clip(228 * config.ink_density, 165, 255)))
            light_rgba = (*INK_CHARCOAL, int(np.clip(195 * config.ink_density, 140, 235)))
            for local_i, r_idx in enumerate(op.chunk_indices):
                is_strong = local_i in (0, 1)
                over = py_rng.uniform(2.0, 4.0)
                draw_wobbly_line(
                    d_ink,
                    (op.x0 - over, ry_cur),
                    (op.x0 + op.tbl_w + over, ry_cur),
                    strong_rgba if is_strong else light_rgba,
                    2.5 if is_strong else 1.8,
                    py_rng,
                    wobble=0.5 * config.chaos,
                )
                ry_cur += op.row_hs[r_idx]
            draw_wobbly_line(
                d_ink, (op.x0 - 3.0, ry_cur), (op.x0 + op.tbl_w + 3.0, ry_cur),
                strong_rgba, 2.5, py_rng, wobble=0.5 * config.chaos,
            )

            rx_cur = op.x0
            for c_idx in range(op.ncols + 1):
                is_edge = c_idx in (0, op.ncols)
                draw_wobbly_line(
                    d_ink,
                    (rx_cur, y0 - 2.5),
                    (rx_cur, ry_cur + 2.5),
                    strong_rgba if is_edge else light_rgba,
                    2.4 if is_edge else 1.7,
                    py_rng,
                    wobble=0.5 * config.chaos,
                )
                if c_idx < op.ncols:
                    rx_cur += op.col_ws[c_idx]

            ry_cur = y0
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
                            ink_rgb=ink_rgb,
                            ink_density=config.ink_density,
                            chaos=config.chaos,
                        )
                        cy_cell += lh
                    rx_cur += op.col_ws[c_idx]
                ry_cur += op.row_hs[r_idx]
        elif isinstance(op, SvgOp):
            render_svg_handdrawn(
                ink_layer, op.svg_path, op.x_left, op.y_top, op.target_width, font_mgr, config, py_rng
            )

    paper_img = build_paper(config, np_rng, W, H)
    return apply_postprocess(paper_img, ink_layer, config, np_rng, py_rng)


def render_blocks_to_pages(
    blocks: List[Block], font_mgr: FontManager, config: RenderConfig
) -> List[Image.Image]:
    """全量渲染所有页面（用于最终导出 PNG / PDF）。"""
    plans = plan_pages(blocks, font_mgr, config)
    return [render_page_plan(p, font_mgr, config) for p in plans]
