# -*- coding: utf-8 -*-
"""Handify Studio FastAPI 后端：实时分页预览、热区坐标、PDF/Word/OCR 导入、真迹采集与高清导出。"""

from __future__ import annotations

import base64
import os
import tempfile
import time
import urllib.parse
from typing import Any, Dict, List, Tuple

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from .. import __version__
from ..config import PAGE_HEIGHT, PAGE_WIDTH, PROJECT_ROOT, RenderConfig
from ..custom_glyphs import (
    generate_collection_template_pdf_bytes,
    ingest_filled_template,
    list_custom_glyph_sets,
)
from ..exporter import (
    images_to_jpeg_bytes,
    images_to_pdf_bytes,
    images_to_png_bytes,
    named_pages_to_zip_bytes,
)
from ..fonts import get_font_manager, list_available_fonts
from ..importers import load_uploaded_bytes_as_markdown
from ..parser import BITMAP_EXTS, parse_markdown_to_blocks, split_markdown_by_h2
from ..renderer import plan_pages, render_blocks_to_pages, render_page_plan

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SAMPLE_MD_PATH = os.path.join(PROJECT_ROOT, "examples", "inputs", "sample_markdown.md")

UPLOAD_SESSION_DIR = os.path.join(tempfile.gettempdir(), "handify_studio_uploads")
os.makedirs(UPLOAD_SESSION_DIR, exist_ok=True)


STYLE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "clean_scan",
        "name": "纯白清晰扫描",
        "desc": "默认 Yozai 0.5mm 纯黑中性笔 + 干净 A4 扫描件",
        "config": {
            "paper_type": "blank",
            "postprocess": "scan",
            "font": "yozai",
            "ink_color": "black",
            "ink_density": 1.0,
            "stroke_boldness": 1.0,
            "elastic_warp": 0.55,
            "slant_bias": 0.0,
            "font_size": 40.5,
            "line_spacing": 58.0,
            "chaos": 1.0,
            "snap_to_lines": True,
        },
    },
    {
        "id": "lined_homework",
        "name": "横线作业本",
        "desc": "标准横线纸 + 基线自动吸附踩线",
        "config": {
            "paper_type": "lined",
            "postprocess": "scan",
            "font": "yozai",
            "ink_color": "black",
            "ink_density": 1.0,
            "stroke_boldness": 1.0,
            "elastic_warp": 0.6,
            "slant_bias": 1.0,
            "font_size": 39.0,
            "line_spacing": 62.0,
            "chaos": 0.9,
            "snap_to_lines": True,
        },
    },
    {
        "id": "camscanner_bw",
        "name": "扫描全能王风",
        "desc": "高对比度纯白底 + 锐化黑墨，适合网课交作业",
        "config": {
            "paper_type": "blank",
            "postprocess": "camscanner",
            "font": "yozai",
            "ink_color": "black",
            "ink_density": 1.1,
            "stroke_boldness": 1.08,
            "elastic_warp": 0.55,
            "slant_bias": 0.0,
            "font_size": 40.5,
            "line_spacing": 58.0,
            "chaos": 1.0,
            "snap_to_lines": True,
        },
    },
    {
        "id": "desk_photo",
        "name": "桌面手机实拍",
        "desc": "柔和暖色台灯光影 + 0.5mm 碳素黑 + 微倾角",
        "config": {
            "paper_type": "lined",
            "postprocess": "photo",
            "font": "yozai",
            "ink_color": "charcoal",
            "ink_density": 0.96,
            "stroke_boldness": 0.98,
            "elastic_warp": 0.72,
            "slant_bias": 1.5,
            "font_size": 39.5,
            "line_spacing": 62.0,
            "chaos": 1.15,
            "snap_to_lines": True,
        },
    },
    {
        "id": "blue_fountain",
        "name": "蓝黑钢笔笔记",
        "desc": "5mm 方格纸 + 行楷手写体 + 蓝黑墨水 + 右倾笔锋",
        "config": {
            "paper_type": "grid",
            "postprocess": "scan",
            "font": "longcang",
            "ink_color": "blue_black",
            "ink_density": 0.98,
            "stroke_boldness": 1.05,
            "elastic_warp": 0.65,
            "slant_bias": 3.0,
            "font_size": 42.0,
            "line_spacing": 60.0,
            "chaos": 1.1,
            "snap_to_lines": False,
        },
    },
]


class PreviewRequest(BaseModel):
    markdown: str = ""
    config: Dict[str, Any] = Field(default_factory=dict)
    page_index: int = 0
    doc_index: int = 0
    split_h2: bool = False
    fast_preview: bool = True
    preview_width: int = 1100


class ExportRequest(BaseModel):
    markdown: str = ""
    config: Dict[str, Any] = Field(default_factory=dict)
    filename: str = "handify_homework"
    page_index: int = 0
    doc_index: int = 0
    split_h2: bool = False


def _load_sample_markdown() -> str:
    if os.path.exists(SAMPLE_MD_PATH):
        with open(SAMPLE_MD_PATH, "r", encoding="utf-8") as f:
            return f.read()
    return "# Handify 示例\n\n请在这里输入 Markdown 与 LaTeX 公式，例如 $E = mc^2$。"


def _safe_filename(name: str, ext: str) -> str:
    stem = (name or "handify_homework").strip()
    stem = "".join(ch for ch in stem if ch not in '\\/:*?"<>|') or "handify_homework"
    if not stem.lower().endswith(ext.lower()):
        stem += ext
    return stem


def _content_disposition(filename: str) -> str:
    quoted = urllib.parse.quote(filename)
    return f"attachment; filename=\"handify_export{os.path.splitext(filename)[1]}\"; filename*=UTF-8''{quoted}"


def create_app() -> FastAPI:
    application = FastAPI(title="Handify Studio", version=__version__)

    if os.path.isdir(STATIC_DIR):
        application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.get("/")
    async def index():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    @application.get("/api/meta")
    async def get_meta():
        uploaded_svgs = sorted(
            f for f in os.listdir(UPLOAD_SESSION_DIR) if f.lower().endswith(".svg")
        )
        return JSONResponse(
            {
                "version": __version__,
                "page_width": PAGE_WIDTH,
                "page_height": PAGE_HEIGHT,
                "fonts": list_available_fonts(),
                "custom_glyph_sets": list_custom_glyph_sets(),
                "default_config": RenderConfig().to_dict(),
                "presets": STYLE_PRESETS,
                "sample_markdown": _load_sample_markdown(),
                "uploaded_svgs": uploaded_svgs,
            }
        )

    @application.post("/api/upload-svg")
    @application.post("/api/upload-asset")
    async def upload_asset(file: UploadFile = File(...)):
        allowed = (".svg",) + BITMAP_EXTS
        if not file.filename or not file.filename.lower().endswith(allowed):
            raise HTTPException(status_code=400, detail="仅支持上传 .svg / .png / .jpg / .jpeg / .webp / .bmp 插图文件")
        safe_name = os.path.basename(file.filename)
        dest = os.path.join(UPLOAD_SESSION_DIR, safe_name)
        content = await file.read()
        with open(dest, "wb") as f:
            f.write(content)
        return {
            "ok": True,
            "filename": safe_name,
            "markdown_snippet": f"![{os.path.splitext(safe_name)[0]}]({safe_name})",
        }

    @application.post("/api/import-doc")
    async def import_document(
        file: UploadFile = File(...),
        force_ocr: bool = Form(False),
    ):
        if not file.filename:
            raise HTTPException(status_code=400, detail="未检测到上传文件名")
        ext = os.path.splitext(file.filename)[1].lower()
        allowed = (".md", ".txt", ".markdown", ".docx", ".pdf") + BITMAP_EXTS
        if ext not in allowed:
            raise HTTPException(status_code=400, detail="支持导入 .md / .txt / .docx / .pdf 或笔记照片 (.png/.jpg)")
        content = await file.read()
        try:
            md_text, info = load_uploaded_bytes_as_markdown(
                content, file.filename, UPLOAD_SESSION_DIR, force_ocr=force_ocr
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"文档识别或解析失败: {exc}") from exc
        stem = os.path.splitext(os.path.basename(file.filename))[0]
        return {"ok": True, "filename": stem, "markdown": md_text, "info": info}

    @application.get("/api/glyphs/template")
    async def download_glyph_template():
        pdf_bytes = generate_collection_template_pdf_bytes()
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": _content_disposition("Handify_个人高频真迹采集表.pdf")},
        )

    @application.post("/api/glyphs/ingest")
    async def upload_glyph_template(
        file: UploadFile = File(...),
        pack_name: str = Form("我的真迹"),
        page_no: int = Form(1),
    ):
        if not file.filename:
            raise HTTPException(status_code=400, detail="请上传填写后的采集表图片")
        content = await file.read()
        try:
            res = ingest_filled_template(content, pack_name=pack_name, page_no=int(page_no))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"真迹切图入库失败: {exc}") from exc
        res["custom_glyph_sets"] = list_custom_glyph_sets()
        return JSONResponse(res)

    @application.post("/api/preview")
    async def preview_page(req: PreviewRequest):
        t0 = time.perf_counter()
        cfg_dict = dict(req.config)
        cfg_dict["fast_preview"] = bool(req.fast_preview)
        cfg = RenderConfig.from_dict(cfg_dict)

        primary_font, fallback_font = cfg.resolve_font_paths()
        font_mgr = get_font_manager(primary_font, fallback_font)

        docs = split_markdown_by_h2(req.markdown, "preview") if req.split_h2 else [("全文", req.markdown)]
        doc_idx = max(0, min(req.doc_index, len(docs) - 1))
        doc_name, doc_text = docs[doc_idx]

        doc_seed = cfg.seed + (doc_idx + 1) * 41 if req.split_h2 else cfg.seed
        doc_cfg = RenderConfig.from_dict({**cfg.to_dict(), "seed": doc_seed})

        blocks = parse_markdown_to_blocks(doc_text, UPLOAD_SESSION_DIR, auto_frac=doc_cfg.auto_frac)
        plans = plan_pages(blocks, font_mgr, doc_cfg)
        total_pages = len(plans)
        page_idx = max(0, min(req.page_index, total_pages - 1))

        active_plan = plans[page_idx]
        img = render_page_plan(active_plan, font_mgr, doc_cfg)
        max_w = max(600, min(1654, int(req.preview_width)))
        if req.fast_preview:
            raw = images_to_jpeg_bytes(img, max_width=max_w, quality=88)
            mime = "image/jpeg"
        else:
            raw = images_to_png_bytes(img, max_width=max_w)
            mime = "image/png"

        b64 = base64.b64encode(raw).decode("ascii")
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))

        return JSONResponse(
            {
                "total_pages": total_pages,
                "page_index": page_idx,
                "doc_index": doc_idx,
                "doc_name": doc_name,
                "docs": [{"index": i, "name": name} for i, (name, _) in enumerate(docs)],
                "page_width": PAGE_WIDTH,
                "page_height": PAGE_HEIGHT,
                "regions": [r.to_dict() for r in active_plan.regions],
                "render_ms": elapsed_ms,
                "image_data_url": f"data:{mime};base64,{b64}",
            }
        )

    @application.post("/api/export/png")
    async def export_single_png(req: ExportRequest):
        cfg_dict = dict(req.config)
        cfg_dict["fast_preview"] = False
        cfg = RenderConfig.from_dict(cfg_dict)
        primary_font, fallback_font = cfg.resolve_font_paths()
        font_mgr = get_font_manager(primary_font, fallback_font)

        docs = split_markdown_by_h2(req.markdown, req.filename) if req.split_h2 else [(req.filename, req.markdown)]
        doc_idx = max(0, min(req.doc_index, len(docs) - 1))
        doc_name, doc_text = docs[doc_idx]
        doc_seed = cfg.seed + (doc_idx + 1) * 41 if req.split_h2 else cfg.seed
        doc_cfg = RenderConfig.from_dict({**cfg.to_dict(), "seed": doc_seed})

        blocks = parse_markdown_to_blocks(doc_text, UPLOAD_SESSION_DIR, auto_frac=doc_cfg.auto_frac)
        plans = plan_pages(blocks, font_mgr, doc_cfg)
        page_idx = max(0, min(req.page_index, len(plans) - 1))
        img = render_page_plan(plans[page_idx], font_mgr, doc_cfg)

        data = images_to_png_bytes(img)
        fname = _safe_filename(f"{doc_name}_第{page_idx + 1}页", ".png")
        return Response(
            content=data,
            media_type="image/png",
            headers={"Content-Disposition": _content_disposition(fname)},
        )

    @application.post("/api/export/pdf")
    async def export_pdf(req: ExportRequest):
        cfg_dict = dict(req.config)
        cfg_dict["fast_preview"] = False
        cfg = RenderConfig.from_dict(cfg_dict)
        primary_font, fallback_font = cfg.resolve_font_paths()
        font_mgr = get_font_manager(primary_font, fallback_font)

        docs = split_markdown_by_h2(req.markdown, req.filename) if req.split_h2 else [(req.filename, req.markdown)]
        all_pages: List[Image.Image] = []
        for d_idx, (_, doc_text) in enumerate(docs, start=1):
            doc_seed = cfg.seed + d_idx * 41 if req.split_h2 else cfg.seed
            doc_cfg = RenderConfig.from_dict({**cfg.to_dict(), "seed": doc_seed})
            blocks = parse_markdown_to_blocks(doc_text, UPLOAD_SESSION_DIR, auto_frac=doc_cfg.auto_frac)
            all_pages.extend(render_blocks_to_pages(blocks, font_mgr, doc_cfg))

        pdf_bytes = images_to_pdf_bytes(all_pages, resolution=200.0)
        fname = _safe_filename(f"{req.filename}_手写合集", ".pdf")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": _content_disposition(fname)},
        )

    @application.post("/api/export/zip")
    async def export_zip(req: ExportRequest):
        cfg_dict = dict(req.config)
        cfg_dict["fast_preview"] = False
        cfg = RenderConfig.from_dict(cfg_dict)
        primary_font, fallback_font = cfg.resolve_font_paths()
        font_mgr = get_font_manager(primary_font, fallback_font)

        docs = split_markdown_by_h2(req.markdown, req.filename) if req.split_h2 else [(req.filename, req.markdown)]
        named_pages: List[Tuple[str, Image.Image]] = []
        for d_idx, (doc_name, doc_text) in enumerate(docs, start=1):
            doc_seed = cfg.seed + d_idx * 41 if req.split_h2 else cfg.seed
            doc_cfg = RenderConfig.from_dict({**cfg.to_dict(), "seed": doc_seed})
            blocks = parse_markdown_to_blocks(doc_text, UPLOAD_SESSION_DIR, auto_frac=doc_cfg.auto_frac)
            pages = render_blocks_to_pages(blocks, font_mgr, doc_cfg)
            for pno, img in enumerate(pages, start=1):
                suf = f"_第{pno}页" if len(pages) > 1 else ""
                named_pages.append((f"{doc_name}{suf}.png", img))

        zip_bytes = named_pages_to_zip_bytes(named_pages)
        fname = _safe_filename(f"{req.filename}_高清图片包", ".zip")
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": _content_disposition(fname)},
        )

    return application


app = create_app()
