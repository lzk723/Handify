# -*- coding: utf-8 -*-
"""Handify —— 理工科手写体作业渲染引擎与可视化工作台。"""

from .config import (
    CUSTOM_GLYPH_DIR,
    FONT_DIR,
    FONT_PRESETS,
    INK_PRESETS,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    RenderConfig,
)
from .custom_glyphs import (
    CustomGlyphBank,
    generate_collection_template_pdf_bytes,
    get_custom_glyph_bank,
    ingest_filled_template,
    list_custom_glyph_sets,
)
from .exporter import (
    images_to_jpeg_bytes,
    images_to_pdf_bytes,
    images_to_png_bytes,
    named_pages_to_zip_bytes,
    save_pages_to_disk,
)
from .fonts import FontManager, get_font_manager, list_available_fonts
from .importers import (
    decode_text_bytes,
    docx_to_markdown,
    load_document_as_markdown,
    load_uploaded_bytes_as_markdown,
    ocr_image_bytes_to_markdown,
    pdf_to_markdown,
)
from .parser import Block, Token, parse_markdown_to_blocks, split_markdown_by_h2
from .renderer import PagePlan, RegionBox, plan_pages, render_blocks_to_pages, render_page_plan
from .style_learner import learn_handwriting_from_notes

__version__ = "1.3.0"

__all__ = [
    "__version__",
    "CUSTOM_GLYPH_DIR",
    "FONT_DIR",
    "FONT_PRESETS",
    "INK_PRESETS",
    "PAGE_WIDTH",
    "PAGE_HEIGHT",
    "RenderConfig",
    "CustomGlyphBank",
    "generate_collection_template_pdf_bytes",
    "get_custom_glyph_bank",
    "ingest_filled_template",
    "list_custom_glyph_sets",
    "learn_handwriting_from_notes",
    "FontManager",
    "get_font_manager",
    "list_available_fonts",
    "decode_text_bytes",
    "docx_to_markdown",
    "pdf_to_markdown",
    "ocr_image_bytes_to_markdown",
    "load_document_as_markdown",
    "load_uploaded_bytes_as_markdown",
    "Block",
    "Token",
    "parse_markdown_to_blocks",
    "split_markdown_by_h2",
    "PagePlan",
    "RegionBox",
    "plan_pages",
    "render_page_plan",
    "render_blocks_to_pages",
    "images_to_png_bytes",
    "images_to_jpeg_bytes",
    "images_to_pdf_bytes",
    "named_pages_to_zip_bytes",
    "save_pages_to_disk",
]
