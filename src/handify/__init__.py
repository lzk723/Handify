# -*- coding: utf-8 -*-
"""Handify —— 理工科手写体作业渲染引擎与可视化工作台。"""

from .config import FONT_DIR, FONT_PRESETS, INK_PRESETS, PAGE_HEIGHT, PAGE_WIDTH, RenderConfig
from .exporter import (
    images_to_jpeg_bytes,
    images_to_pdf_bytes,
    images_to_png_bytes,
    named_pages_to_zip_bytes,
    save_pages_to_disk,
)
from .fonts import FontManager, get_font_manager, list_available_fonts
from .parser import Block, Token, parse_markdown_to_blocks, split_markdown_by_h2
from .renderer import PagePlan, plan_pages, render_blocks_to_pages, render_page_plan

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "FONT_DIR",
    "FONT_PRESETS",
    "INK_PRESETS",
    "PAGE_WIDTH",
    "PAGE_HEIGHT",
    "RenderConfig",
    "FontManager",
    "get_font_manager",
    "list_available_fonts",
    "Block",
    "Token",
    "parse_markdown_to_blocks",
    "split_markdown_by_h2",
    "PagePlan",
    "plan_pages",
    "render_page_plan",
    "render_blocks_to_pages",
    "images_to_png_bytes",
    "images_to_jpeg_bytes",
    "images_to_pdf_bytes",
    "named_pages_to_zip_bytes",
    "save_pages_to_disk",
]
