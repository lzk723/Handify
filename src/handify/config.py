# -*- coding: utf-8 -*-
"""Handify 核心渲染配置与路径常量。"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, Tuple

# src/handify/config.py -> 项目根目录（向上三级）
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(PACKAGE_DIR)
PROJECT_ROOT = os.path.dirname(SRC_DIR)
FONT_DIR = os.path.join(PROJECT_ROOT, "assets", "fonts")

FONT_PRESETS: Dict[str, str] = {
    "yozai": os.path.join(FONT_DIR, "Yozai-Regular.ttf"),
    "longcang": os.path.join(FONT_DIR, "LongCang-Regular.ttf"),
    "wenkai": os.path.join(FONT_DIR, "LXGWWenKai-Regular.ttf"),
}

FONT_LABELS: Dict[str, str] = {
    "yozai": "悠哉手写体（默认 · 清晰工整）",
    "longcang": "龙藏手写体（行楷风 · 洒脱）",
    "wenkai": "霞鹜文楷（楷体 · 规整兜底）",
}

# 经典中性笔/钢笔墨色预设
INK_PRESETS: Dict[str, Tuple[int, int, int]] = {
    "black": (10, 11, 14),        # 0.5mm 饱满纯黑中性笔（默认）
    "charcoal": (34, 36, 40),     # 偏柔和碳素黑
    "blue_black": (22, 34, 64),   # 蓝黑钢笔墨水
    "dark_blue": (20, 48, 120),   # 深蓝中性笔
}

INK_CHARCOAL = (42, 44, 48)
INK_LIGHT = (132, 135, 140)

# A4 @ 200 DPI 标准画布像素尺寸
PAGE_WIDTH = 1654
PAGE_HEIGHT = 2339


def parse_hex_color(value: str) -> Tuple[int, int, int]:
    """将 #RRGGBB 或预设名解析为 RGB 三元组。"""
    key = value.strip().lower()
    if key in INK_PRESETS:
        return INK_PRESETS[key]
    if key.startswith("#") and len(key) == 7:
        try:
            return (int(key[1:3], 16), int(key[3:5], 16), int(key[5:7], 16))
        except ValueError:
            pass
    return INK_PRESETS["black"]


@dataclass
class RenderConfig:
    """手写渲染全量可调参数。"""

    # 纸张与质感
    paper_type: str = "blank"          # blank | lined | grid
    postprocess: str = "scan"          # none | scan | camscanner | photo
    snap_to_lines: bool = True         # 横线纸模式下基线自动吸附横线

    # 字体与墨水
    font: str = "yozai"                # 预设名或自定义 .ttf 路径
    ink_color: str = "black"           # black | charcoal | blue_black | dark_blue | #RRGGBB
    ink_density: float = 1.0           # 0.70 ~ 1.30 墨迹浓淡

    # 排版几何
    font_size: float = 40.5            # 28.0 ~ 56.0 基准字号
    aspect_x: float = 0.94             # 0.80 ~ 1.12 字形宽高比（越小越修长）
    word_spacing: float = -0.6         # -4.0 ~ 8.0 字间距微调
    line_spacing: float = 58.0         # 44.0 ~ 86.0 最小行高 / 横线纸行距
    margin_left: int = 128
    margin_right: int = 112
    margin_top: int = 112
    margin_bottom: int = 104

    # 拟人随机微扰
    chaos: float = 1.0                 # 0.0(极度工整) ~ 2.2(更随意自然)
    seed: int = 2026

    # 编译与性能选项
    auto_frac: bool = True             # 行内斜杠数学分数自动转竖式分式
    image_mode: str = "sketch"         # sketch(自动转手绘黑笔线稿) | grayscale(灰度扫描嵌入)
    fast_preview: bool = False         # 交互预览加速模式（跳过重度全图滤波，保持 100% 一致分页）

    def resolve_ink_rgb(self) -> Tuple[int, int, int]:
        return parse_hex_color(self.ink_color)

    def resolve_font_paths(self) -> Tuple[str, str]:
        """解析主字体与兜底字体绝对路径。"""
        key = self.font.strip()
        if key.lower() in FONT_PRESETS:
            primary = FONT_PRESETS[key.lower()]
        elif os.path.isabs(key) and os.path.exists(key):
            primary = key
        else:
            candidate = os.path.join(FONT_DIR, key)
            primary = candidate if os.path.exists(candidate) else FONT_PRESETS["yozai"]

        fallback = (
            FONT_PRESETS["wenkai"]
            if os.path.abspath(primary) != os.path.abspath(FONT_PRESETS["wenkai"])
            else FONT_PRESETS["yozai"]
        )
        return primary, fallback

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RenderConfig":
        """从字典安全构造配置，自动裁剪合法范围。"""
        valid_fields = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in valid_fields and v is not None}
        cfg = cls(**filtered)
        cfg.paper_type = cfg.paper_type if cfg.paper_type in ("blank", "lined", "grid") else "blank"
        cfg.postprocess = cfg.postprocess if cfg.postprocess in ("none", "scan", "camscanner", "photo") else "scan"
        cfg.image_mode = cfg.image_mode if cfg.image_mode in ("sketch", "grayscale") else "sketch"
        cfg.font_size = float(max(26.0, min(58.0, cfg.font_size)))
        cfg.aspect_x = float(max(0.78, min(1.15, cfg.aspect_x)))
        cfg.word_spacing = float(max(-5.0, min(10.0, cfg.word_spacing)))
        cfg.line_spacing = float(max(44.0, min(92.0, cfg.line_spacing)))
        cfg.ink_density = float(max(0.65, min(1.35, cfg.ink_density)))
        cfg.chaos = float(max(0.0, min(2.5, cfg.chaos)))
        cfg.margin_left = int(max(60, min(260, cfg.margin_left)))
        cfg.margin_right = int(max(60, min(260, cfg.margin_right)))
        cfg.margin_top = int(max(60, min(260, cfg.margin_top)))
        cfg.margin_bottom = int(max(60, min(260, cfg.margin_bottom)))
        cfg.seed = int(cfg.seed)
        return cfg
