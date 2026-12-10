# -*- coding: utf-8 -*-
r"""
Handify 通用命令行入口 (handwrite_cli.py)

向下兼容全部原有参数，同时支持新版墨色、质感模式、字号、手写凌乱度与横线吸附选项。
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Tuple

from PIL import Image

# 确保直接运行 python src/handwrite_cli.py 时可找到 src/handify 包
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from handify import (  # noqa: E402
    RenderConfig,
    get_font_manager,
    parse_markdown_to_blocks,
    render_blocks_to_pages,
    save_pages_to_disk,
    split_markdown_by_h2,
)


def main():
    parser = argparse.ArgumentParser(
        description="Handify —— 手写体作业生成器（纯黑中性笔 + 竖式分式 + 手绘表格/简图）"
    )
    parser.add_argument("-i", "--input", required=True, help="输入 Markdown (.md) 或纯文本 (.txt) 文件路径")
    parser.add_argument("-o", "--output-dir", default="output", help="输出目录（默认 ./output）")
    parser.add_argument("--paper", choices=["blank", "lined", "grid"], default="blank", help="纸张类型：blank(纯白A4)/lined(横线)/grid(网格)")
    parser.add_argument("--font", default="yozai", help="字体预设名 (yozai/longcang/wenkai) 或自定义 TTF 路径")
    parser.add_argument("--ink", default="black", help="墨水颜色预设 (black/charcoal/blue_black/dark_blue) 或 #RRGGBB")
    parser.add_argument("--style", choices=["scan", "camscanner", "photo", "none"], default="scan", help="画面质感：scan(干净扫描)/camscanner(高对比扫描)/photo(桌面实拍)/none(无后处理)")
    parser.add_argument("--font-size", type=float, default=40.5, help="基准字号（默认 40.5）")
    parser.add_argument("--line-spacing", type=float, default=58.0, help="行距 / 横线间距（默认 58.0）")
    parser.add_argument("--chaos", type=float, default=1.0, help="手写自然凌乱度（0.0~2.2，默认 1.0）")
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
        font_size=args.font_size,
        line_spacing=args.line_spacing,
        chaos=args.chaos,
        snap_to_lines=not args.no_snap,
        seed=args.seed,
    )
    primary_font, fallback_font = cfg.resolve_font_paths()
    font_mgr = get_font_manager(primary_font, fallback_font)

    with open(args.input, "r", encoding="utf-8") as f:
        raw_text = f.read()

    asset_dir = os.path.dirname(os.path.abspath(args.input))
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


if __name__ == "__main__":
    main()
