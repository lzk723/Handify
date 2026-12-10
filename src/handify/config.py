# -*- coding: utf-8 -*-
"""Handify 核心渲染配置、色板预设与路径常量。"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Tuple

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(PACKAGE_DIR)
PROJECT_ROOT = os.path.dirname(SRC_DIR)
FONT_DIR = os.path.join(PROJECT_ROOT, "assets", "fonts")
CUSTOM_GLYPH_DIR = os.path.join(PROJECT_ROOT, "assets", "custom_glyphs")

FONT_PRESETS: Dict[str, str] = {
    "yozai": os.path.join(FONT_DIR, "Yozai-Regular.ttf"),
    "honglei": os.path.join(FONT_DIR, "HongLeiBanShu.ttf"),
    "shoushu": os.path.join(FONT_DIR, "ShouShuTi.ttf"),
    "qiuhong": os.path.join(FONT_DIR, "SlideQiuhong.ttf"),
    "longcang": os.path.join(FONT_DIR, "LongCang-Regular.ttf"),
    "wenkai": os.path.join(FONT_DIR, "LXGWWenKai-Regular.ttf"),
}

FONT_LABELS: Dict[str, str] = {
    "yozai": "悠哉手写体（默认 · 清晰工整）",
    "honglei": "鸿雷板书简体（真实手写硬笔行书）",
    "shoushu": "手书体（日常工科硬笔 · 1.5万字全）",
    "qiuhong": "演示秋鸿楷（书卷气流畅硬笔）",
    "longcang": "龙藏手写体（瘦长行楷风 · 洒脱）",
    "wenkai": "霞鹜文楷（楷体 · 规整兜底）",
}

# 经典中性笔 / 钢笔 / 批注笔墨色预设
INK_PRESETS: Dict[str, Tuple[int, int, int]] = {
    "black": (10, 11, 14),        # 0.5mm 饱满纯黑中性笔（默认）
    "charcoal": (34, 36, 40),     # 柔和碳素黑
    "blue_black": (22, 34, 64),   # 蓝黑钢笔墨水
    "dark_blue": (20, 48, 120),   # 深蓝中性笔
    "blue": (24, 78, 182),        # 标准蓝笔
    "red": (190, 32, 38),         # 批注红笔
    "crimson": (156, 24, 34),     # 暗红重点笔
    "green": (24, 118, 66),       # 墨绿笔记笔
    "purple": (104, 46, 158),     # 紫罗兰笔记笔
}

INK_CHARCOAL = (42, 44, 48)
INK_LIGHT = (132, 135, 140)

# A4 @ 200 DPI 标准画布像素尺寸
PAGE_WIDTH = 1654
PAGE_HEIGHT = 2339


def parse_hex_color(value: str) -> Tuple[int, int, int]:
    """将 #RRGGBB 或预设名解析为 RGB 三元组。"""
    key = (value or "").strip().lower()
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
    """手写渲染全量可调参数（含多维真实字迹参数与单块交互排版覆盖层）。"""

    # 纸张与质感
    paper_type: str = "blank"          # blank | lined | grid
    postprocess: str = "scan"          # none | scan | camscanner | photo
    snap_to_lines: bool = True         # 横线纸模式下基线自动吸附横线

    # 字体与墨水
    font: str = "yozai"                # 预设名或自定义 .ttf 路径
    custom_glyph_set: str = ""         # 个人高频真迹库名（assets/custom_glyphs/<name>）
    ink_color: str = "black"           # 预设名或 #RRGGBB
    ink_density: float = 1.0           # 0.70 ~ 1.30 墨迹浓淡
    stroke_boldness: float = 1.0       # 0.65(0.38mm细笔) ~ 1.50(0.7mm粗笔)

    # 排版几何
    font_size: float = 40.5            # 26.0 ~ 58.0 基准字号
    aspect_x: float = 0.94             # 0.78 ~ 1.15 字形宽高比
    word_spacing: float = -0.6         # -5.0 ~ 10.0 字间距微调
    line_spacing: float = 58.0         # 44.0 ~ 92.0 最小行高 / 横线纸行距
    margin_left: int = 128
    margin_right: int = 112
    margin_top: int = 112
    margin_bottom: int = 104

    # 多维拟人手写自然度参数
    chaos: float = 1.0                 # 全局自然度总倍率 (0.0 ~ 2.2)
    elastic_warp: float = 0.55         # 非刚性微弹性形变 (0.0 ~ 1.6，打破同字同骨架规律)
    slant_bias: float = 0.0            # 整体竖画左右倾角 (-6.0° ~ +10.0°)
    stroke_uptilt: float = 0.0         # 横画右上挑势 (-5.0° ~ +8.0°，还原硬笔行楷神韵)
    size_jitter: float = 1.0           # 单字大小起伏倍率 (0.0 ~ 2.2)
    angle_jitter: float = 1.0          # 单字旋转波动倍率 (0.0 ~ 2.2)
    line_wave: float = 1.0             # 整行基线起伏与斜率倍率 (0.0 ~ 2.2)
    ink_variation: float = 1.0         # 笔压轻重导致的单字浓淡微变化 (0.0 ~ 2.0)
    typo_rate: float = 0.0             # 拟真划错涂改彩蛋概率 (0.0 ~ 0.03，默认关闭)
    seed: int = 2026

    # 编译与性能选项
    auto_frac: bool = True             # 行内斜杠数学分数自动转竖式分式
    image_mode: str = "sketch"         # sketch(自动转手绘黑笔线稿) | grayscale(灰度扫描嵌入)
    fast_preview: bool = False         # 交互预览加速模式

    # 可视化画布单块手动微调覆盖层：{ "block_id": { dx, dy, scale, color, underline } }
    block_overrides: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # 自由描选单字级样式覆盖层：{ "block_id:seq": { color, underline, box, scale } }
    char_overrides: Dict[str, Dict[str, Any]] = field(default_factory=dict)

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
        if "block_overrides" in filtered and not isinstance(filtered["block_overrides"], dict):
            filtered["block_overrides"] = {}
        if "char_overrides" in filtered and not isinstance(filtered["char_overrides"], dict):
            filtered["char_overrides"] = {}
        cfg = cls(**filtered)
        cfg.paper_type = cfg.paper_type if cfg.paper_type in ("blank", "lined", "grid") else "blank"
        cfg.postprocess = cfg.postprocess if cfg.postprocess in ("none", "scan", "camscanner", "photo") else "scan"
        cfg.image_mode = cfg.image_mode if cfg.image_mode in ("sketch", "grayscale") else "sketch"
        cfg.font_size = float(max(26.0, min(58.0, cfg.font_size)))
        cfg.aspect_x = float(max(0.66, min(1.15, cfg.aspect_x)))
        cfg.word_spacing = float(max(-6.0, min(10.0, cfg.word_spacing)))
        cfg.line_spacing = float(max(44.0, min(92.0, cfg.line_spacing)))
        cfg.ink_density = float(max(0.65, min(1.35, cfg.ink_density)))
        cfg.stroke_boldness = float(max(0.65, min(1.55, cfg.stroke_boldness)))
        cfg.chaos = float(max(0.0, min(2.5, cfg.chaos)))
        cfg.elastic_warp = float(max(0.0, min(1.8, cfg.elastic_warp)))
        cfg.slant_bias = float(max(-8.0, min(12.0, cfg.slant_bias)))
        cfg.stroke_uptilt = float(max(-6.0, min(9.0, cfg.stroke_uptilt)))
        cfg.size_jitter = float(max(0.0, min(2.5, cfg.size_jitter)))
        cfg.angle_jitter = float(max(0.0, min(2.5, cfg.angle_jitter)))
        cfg.line_wave = float(max(0.0, min(2.5, cfg.line_wave)))
        cfg.ink_variation = float(max(0.0, min(2.0, cfg.ink_variation)))
        cfg.typo_rate = float(max(0.0, min(0.05, cfg.typo_rate)))
        cfg.margin_left = int(max(60, min(260, cfg.margin_left)))
        cfg.margin_right = int(max(60, min(260, cfg.margin_right)))
        cfg.margin_top = int(max(60, min(260, cfg.margin_top)))
        cfg.margin_bottom = int(max(60, min(260, cfg.margin_bottom)))
        cfg.seed = int(cfg.seed)
        return cfg
