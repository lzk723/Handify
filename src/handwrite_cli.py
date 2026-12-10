# -*- coding: utf-8 -*-
r"""
Handify 通用命令行入口 (handwrite_cli.py)

支持输入 Markdown (.md)、纯文本 (.txt) 与 Word 文档 (.docx，含原生公式/表格/插图)。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from typing import List, Tuple

from PIL import Image

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from handify import (  # noqa: E402
    RenderConfig,
    get_font_manager,
    load_document_as_markdown,
    parse_markdown_to_blocks,
    render_blocks_to_pages,
    save_pages_to_disk,
    split_markdown_by_h2,
)


def main():
    parser = argparse.ArgumentParser(
        description="Handify —— 手写体作业生成器（支持 Markdown/TXT/Word + 复杂公式 + 手绘表格/线稿插图）"
    )
    parser.add_argument("-i", "--input", required=True, help="输入 Markdown (.md)、纯文本 (.txt)、Word (.docx) 或 PDF (.pdf) 文件路径")
    parser.add_argument("-o", "--output-dir", default="output", help="输出目录（默认 ./output）")
    parser.add_argument("--paper", choices=["blank", "lined", "grid"], default="blank", help="纸张类型：blank(纯白A4)/lined(横线)/grid(网格)")
    parser.add_argument("--font", default="yozai", help="字体预设名 (yozai/honglei/shoushu/qiuhong/longcang/wenkai) 或自定义 TTF 路径")
    parser.add_argument("--ink", default="black", help="墨水颜色预设 (black/charcoal/blue_black/dark_blue) 或 #RRGGBB")
    parser.add_argument("--style", choices=["scan", "camscanner", "photo", "none"], default="scan", help="画面质感：scan/camscanner/photo/none")
    parser.add_argument("--image-mode", choices=["sketch", "grayscale"], default="sketch", help="位图插图处理：sketch(自动转手绘黑笔线稿)/grayscale(灰度扫描嵌入)")
    parser.add_argument("--font-size", type=float, default=40.5, help="基准字号（默认 40.5）")
    parser.add_argument("--line-spacing", type=float, default=58.0, help="行距 / 横线间距（默认 58.0）")
    parser.add_argument("--chaos", type=float, default=1.0, help="手写自然凌乱度（0.0~2.2，默认 1.0）")
    parser.add_argument("--elastic-warp", type=float, default=0.55, help="单字弹性微形变（0.0~1.6，默认 0.55）")
    parser.add_argument("--boldness", type=float, default=1.0, help="笔尖粗细（0.65细笔~1.5粗笔，默认 1.0）")
    parser.add_argument("--slant", type=float, default=0.0, help="整体书写倾角倾向（-6~+10度，默认 0.0）")
    parser.add_argument("--custom-glyphs", default="", help="启用个人高频真迹库名（位于 assets/custom_glyphs/）")
    parser.add_argument("--force-ocr", action="store_true", help="导入 PDF 时强制使用离线 OCR 逐页识别")
    parser.add_argument("--no-snap", action="store_true", help="横线纸模式下关闭基线自动吸附")
    parser.add_argument("--split-h2", action="store_true", help="按 Markdown 二级标题 (## ) 拆分为独立题目图片")
    parser.add_argument("--pdf", action="store_true", help="同时导出合并预览 PDF")
    parser.add_argument("--seed", type=int, default=2026, help="随机种子（修改可产生不同手写排布）")
    args = parser.parse_args()

    cfg = RenderConfig(
        paper_type=args.paper,
        font=args.font,
        ink_color=args.ink,
        postprocess=args.style,
        image_mode=args.image_mode,
        font_size=args.font_size,
        line_spacing=args.line_spacing,
        chaos=args.chaos,
        elastic_warp=args.elastic_warp,
        stroke_boldness=args.boldness,
        slant_bias=args.slant,
        custom_glyph_set=args.custom_glyphs,
        snap_to_lines=not args.no_snap,
        seed=args.seed,
    )
    primary_font, fallback_font = cfg.resolve_font_paths()
    font_mgr = get_font_manager(primary_font, fallback_font)

    temp_extract_dir = None
    try:
        if args.input.lower().endswith(".docx"):
            temp_extract_dir = tempfile.mkdtemp(prefix="handify_docx_")
        raw_text, asset_dir = load_document_as_markdown(args.input, extract_dir=temp_extract_dir, force_ocr=args.force_ocr)
        stem = os.path.splitext(os.path.basename(args.input))[0]
        docs = split_markdown_by_h2(raw_text, stem) if args.split_h2 else [(stem, raw_text)]

        named_pages: List[Tuple[str, Image.Image]] = []
        for d_idx, (doc_name, doc_text) in enumerate(docs, start=1):
            doc_cfg = RenderConfig.from_dict({**cfg.to_dict(), "seed": cfg.seed + d_idx * 41})
            blocks = parse_markdown_to_blocks(doc_text, asset_dir, auto_frac=doc_cfg.auto_frac)
            pages = render_blocks_to_pages(blocks, font_mgr, doc_cfg)
            for pno, img in enumerate(pages, start=1):
                suf = f"_第{pno}页" if len(pages) > 1 else ""
                named_pages.append((f"{doc_name}{suf}.png", img))

        pdf_path = os.path.join(args.output_dir, f"{stem}_手写合集.pdf") if args.pdf else ""
        saved_pngs, out_pdf = save_pages_to_disk(named_pages, args.output_dir, pdf_path=pdf_path)
        for p in saved_pngs:
            print(f"[OK] {p}")
        if out_pdf:
            print(f"[PDF] {out_pdf} ({len(saved_pngs)} pages)")
    finally:
        if temp_extract_dir and os.path.isdir(temp_extract_dir):
            shutil.rmtree(temp_extract_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
