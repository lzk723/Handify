# -*- coding: utf-8 -*-
"""Handify 导出模块：支持落盘 PNG/PDF 及内存字节流（PNG / PDF / ZIP）。"""

from __future__ import annotations

import io
import os
import zipfile
from typing import List, Tuple

from PIL import Image


def images_to_png_bytes(img: Image.Image, max_width: int = 0) -> bytes:
    """将单页图像编码为 PNG 字节流；预览时可按 max_width 等比缩小以加快传输。"""
    out = img
    if max_width > 0 and img.width > max_width:
        ratio = max_width / img.width
        out = img.resize((max_width, int(round(img.height * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def images_to_jpeg_bytes(img: Image.Image, max_width: int = 0, quality: int = 88) -> bytes:
    """将单页图像编码为 JPEG 字节流（用于工作台极速预览传输）。"""
    out = img
    if max_width > 0 and img.width > max_width:
        ratio = max_width / img.width
        out = img.resize((max_width, int(round(img.height * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def images_to_pdf_bytes(pages: List[Image.Image], resolution: float = 200.0) -> bytes:
    """将多页 A4 图像合并为多页 PDF 字节流。"""
    if not pages:
        return b""
    rgb_pages = [p.convert("RGB") for p in pages]
    buf = io.BytesIO()
    rgb_pages[0].save(
        buf,
        format="PDF",
        save_all=True,
        append_images=rgb_pages[1:],
        resolution=resolution,
    )
    return buf.getvalue()


def named_pages_to_zip_bytes(named_pages: List[Tuple[str, Image.Image]]) -> bytes:
    """将多页高清 PNG 打包为 ZIP 字节流。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, img in named_pages:
            zf.writestr(fname, images_to_png_bytes(img))
    return buf.getvalue()


def save_pages_to_disk(
    named_pages: List[Tuple[str, Image.Image]],
    output_dir: str,
    pdf_path: str = "",
) -> Tuple[List[str], str]:
    """将页面保存为 PNG 序列，并可选输出合并 PDF。"""
    os.makedirs(output_dir, exist_ok=True)
    saved_pngs: List[str] = []
    all_imgs: List[Image.Image] = []
    for fname, img in named_pages:
        out_png = os.path.join(output_dir, fname)
        img.save(out_png, quality=95)
        saved_pngs.append(out_png)
        all_imgs.append(img)

    out_pdf = ""
    if pdf_path and all_imgs:
        all_imgs[0].convert("RGB").save(
            pdf_path,
            save_all=True,
            append_images=[im.convert("RGB") for im in all_imgs[1:]],
            resolution=200.0,
        )
        out_pdf = pdf_path
    return saved_pngs, out_pdf
