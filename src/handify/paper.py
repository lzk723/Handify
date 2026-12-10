# -*- coding: utf-8 -*-
"""纸张底纹生成与扫描件/手机实拍物理质感后处理。"""

from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .config import PAGE_HEIGHT, PAGE_WIDTH, RenderConfig


def get_lined_grid_params(config: RenderConfig) -> tuple[int, int]:
    """计算横线纸首行线 Y 坐标与行距（供底纸绘制与文本基线吸附共用）。"""
    step = max(44, int(round(config.line_spacing)))
    first_line_y = config.margin_top + int(round(step * 0.92))
    return first_line_y, step


def build_paper(
    config: RenderConfig,
    rng: np.random.Generator,
    width: int = PAGE_WIDTH,
    height: int = PAGE_HEIGHT,
) -> Image.Image:
    """生成带纸浆纤维纹理的 A4 底纸（纯白 / 横线 / 5mm 方格）。"""
    if config.postprocess == "photo":
        base_rgb = np.array([248.0, 245.0, 238.0], dtype=np.float32)
    elif config.postprocess == "camscanner":
        base_rgb = np.array([254.0, 254.0, 254.0], dtype=np.float32)
    else:
        base_rgb = np.array([252.0, 252.0, 251.0], dtype=np.float32)

    arr = np.ones((height, width, 3), dtype=np.float32) * base_rgb

    if not config.fast_preview:
        low_h, low_w = height // 8, width // 8
        noise_std = 1.65 if config.postprocess == "photo" else 1.15
        fiber_low = rng.normal(0.0, noise_std, (low_h, low_w)).astype(np.float32)
        fiber_img = Image.fromarray(np.clip(fiber_low + 128, 0, 255).astype(np.uint8)).resize(
            (width, height), Image.Resampling.BILINEAR
        )
        arr = np.clip(arr + (np.asarray(fiber_img, dtype=np.float32) - 128.0)[:, :, None], 0, 255)

    img = Image.fromarray(arr.astype(np.uint8), mode="RGB")
    if config.paper_type == "blank":
        return img

    draw = ImageDraw.Draw(img, "RGBA")
    if config.paper_type == "lined":
        first_y, step = get_lined_grid_params(config)
        left_x = max(56, config.margin_left - 28)
        right_x = min(width - 56, width - config.margin_right + 18)
        for y in range(first_y, height - config.margin_bottom + 12, step):
            draw.line([(left_x, y), (right_x, y)], fill=(172, 190, 212, 168), width=2)
        margin_rule_x = max(72, config.margin_left - 14)
        draw.line(
            [(margin_rule_x, max(64, config.margin_top - 8)), (margin_rule_x, height - config.margin_bottom + 14)],
            fill=(214, 172, 176, 152),
            width=2,
        )
    elif config.paper_type == "grid":
        cell = 34
        for x in range(100, width - 90, cell):
            draw.line([(x, 100), (x, height - 96)], fill=(182, 194, 206, 125), width=1)
        for y in range(100, height - 96, cell):
            draw.line([(100, y), (width - 96, y)], fill=(182, 194, 206, 125), width=1)
    return img


def apply_postprocess(
    paper_img: Image.Image,
    ink_layer: Image.Image,
    config: RenderConfig,
    rng: np.random.Generator,
    py_rng: random.Random,
) -> Image.Image:
    """将手写墨水层与纸张融合，并按模式施加扫描件 / 扫描全能王 / 手机实拍质感。"""
    # 快速预览模式：跳过重度全图滤镜，毫秒级合成
    if config.fast_preview or config.postprocess == "none":
        composed = paper_img.convert("RGBA")
        composed.alpha_composite(ink_layer)
        res = composed.convert("RGB")
        if config.postprocess == "photo":
            # 预览模式下也保留轻微暖光渐变感，便于调参直观预览
            arr = np.asarray(res, dtype=np.float32) / 255.0
            h, w, _ = arr.shape
            grad_x = np.linspace(1.02, 0.94, w, dtype=np.float32)[None, :, None]
            grad_y = np.linspace(1.01, 0.95, h, dtype=np.float32)[:, None, None]
            arr = np.clip(arr * grad_x * grad_y, 0.0, 1.0)
            res = Image.fromarray((arr * 255.0).astype(np.uint8), mode="RGB")
        return res

    arr = np.asarray(ink_layer, dtype=np.float32)
    alpha = arr[:, :, 3]
    if np.any(alpha > 5):
        h, w = alpha.shape
        gamma = float(np.clip(0.74 / max(0.65, config.ink_density), 0.45, 1.15))
        a_rich = np.power(np.clip(alpha / 255.0, 0.0, 1.0), gamma) * 255.0
        grain = rng.normal(1.0, 0.038, (h, w)).astype(np.float32)
        grain_img = Image.fromarray(np.clip(grain * 128, 0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(radius=0.48)
        )
        arr[:, :, 3] = np.clip(a_rich * (np.asarray(grain_img, dtype=np.float32) / 128.0), 0, 255)
        ink_layer = Image.fromarray(arr.astype(np.uint8), mode="RGBA").filter(ImageFilter.GaussianBlur(radius=0.16))

    paper = np.asarray(paper_img, dtype=np.float32) / 255.0
    ink = np.asarray(ink_layer, dtype=np.float32) / 255.0
    ink_rgb, ink_a = ink[:, :, :3], ink[:, :, 3:4]
    blended = paper * (1.0 - ink_a) + (paper * ink_rgb * 0.84 + ink_rgb * 0.16) * ink_a

    h, w, _ = blended.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = (xx / w - 0.5) * 2.0, (yy / h - 0.5) * 2.0

    if config.postprocess == "camscanner":
        # 扫描全能王风格：更白背景、更强对比、轻微冷色调与清晰锐化
        vignette = 1.0 - 0.006 * (nx * nx + ny * ny)
        blended = np.clip(blended * vignette[:, :, None] + rng.normal(0.0, 0.0025, (h, w, 1)).astype(np.float32), 0.0, 1.0)
        blended = np.clip((blended - 0.035) / 0.91, 0.0, 1.0)
        res = Image.fromarray((blended * 255.0).astype(np.uint8), mode="RGB")
        tilt = py_rng.uniform(-0.12, 0.12) * max(0.3, min(1.5, config.chaos))
        if abs(tilt) > 0.01:
            res = res.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=(254, 254, 254))
        return res.filter(ImageFilter.UnsharpMask(radius=0.9, percent=95, threshold=2))

    if config.postprocess == "photo":
        # 手机桌面实拍风格：模拟台灯侧向光照梯度、柔和纸面微微弯曲明暗、稍高感光噪点与微斜视角
        light_angle = py_rng.uniform(-0.6, 0.6)
        lx, ly = math.cos(light_angle), math.sin(light_angle)
        lamp_grad = 1.015 - 0.048 * (nx * lx + ny * ly)
        crease = 0.014 * np.sin((ny + 0.15) * math.pi * 1.15) * np.exp(-0.4 * nx * nx)
        vignette = lamp_grad + crease - 0.045 * (nx * nx + ny * ny)
        blended = np.clip(
            blended * vignette[:, :, None] + rng.normal(0.0, 0.0085, (h, w, 1)).astype(np.float32),
            0.0,
            1.0,
        )
        res = Image.fromarray((blended * 255.0).astype(np.uint8), mode="RGB")
        tilt = py_rng.uniform(-0.55, 0.55) * max(0.35, min(1.5, config.chaos))
        if abs(tilt) > 0.02:
            res = res.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=(232, 228, 220))
        return res.filter(ImageFilter.GaussianBlur(radius=0.22))

    # 默认 scan：干净扫描仪自然光影
    vignette = (
        1.0
        + py_rng.uniform(-0.008, 0.008) * nx
        + py_rng.uniform(-0.010, 0.010) * ny
        - 0.011 * (nx * nx + ny * ny)
    )
    blended = np.clip(
        blended * vignette[:, :, None] + rng.normal(0.0, 0.0042, (h, w, 1)).astype(np.float32),
        0.0,
        1.0,
    )
    blended = np.clip((blended - 0.014) / 0.972, 0.0, 1.0)

    res = Image.fromarray((blended * 255.0).astype(np.uint8), mode="RGB")
    tilt = py_rng.uniform(-0.16, 0.16) * max(0.25, min(1.5, config.chaos))
    if abs(tilt) > 0.01:
        res = res.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=(250, 250, 249))
    return res.filter(ImageFilter.UnsharpMask(radius=0.7, percent=55, threshold=2))
