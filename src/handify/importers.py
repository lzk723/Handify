# -*- coding: utf-8 -*-
"""多格式文稿导入器：支持 .md / .txt 与 .docx（含标题、表格、嵌入图片与 Word 原生 OMML 公式）。"""

from __future__ import annotations

import io
import os
import re
from typing import Dict, List, Optional, Tuple

import numpy as np
from docx import Document
from PIL import Image

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _local(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def _omml_to_latex(elem) -> str:
    """递归将 Word 原生 OMML 数学节点转为标准 LaTeX 表达式。"""
    tag = _local(elem.tag)

    if tag == "t":
        return elem.text or ""

    if tag in ("oMath", "oMathPara", "e", "num", "den", "sup", "sub", "deg", "fName", "lim"):
        return "".join(_omml_to_latex(ch) for ch in elem)

    if tag == "r":
        return "".join(_omml_to_latex(ch) for ch in elem if _local(ch.tag) == "t")

    if tag == "f":
        # 分式 \frac{num}{den}
        num_el = elem.find(f"{M_NS}num")
        den_el = elem.find(f"{M_NS}den")
        num_s = _omml_to_latex(num_el).strip() if num_el is not None else ""
        den_s = _omml_to_latex(den_el).strip() if den_el is not None else ""
        return f"\\frac{{{num_s}}}{{{den_s}}}"

    if tag == "rad":
        # 根号 \sqrt{e}
        e_el = elem.find(f"{M_NS}e")
        inner = _omml_to_latex(e_el).strip() if e_el is not None else ""
        return f"\\sqrt{{{inner}}}"

    if tag == "sSup":
        e_el = elem.find(f"{M_NS}e")
        sup_el = elem.find(f"{M_NS}sup")
        base = _omml_to_latex(e_el).strip() if e_el is not None else ""
        sup = _omml_to_latex(sup_el).strip() if sup_el is not None else ""
        return f"{base}^{{{sup}}}"

    if tag == "sSub":
        e_el = elem.find(f"{M_NS}e")
        sub_el = elem.find(f"{M_NS}sub")
        base = _omml_to_latex(e_el).strip() if e_el is not None else ""
        sub = _omml_to_latex(sub_el).strip() if sub_el is not None else ""
        return f"{base}_{{{sub}}}"

    if tag == "sSubSup":
        e_el = elem.find(f"{M_NS}e")
        sub_el = elem.find(f"{M_NS}sub")
        sup_el = elem.find(f"{M_NS}sup")
        base = _omml_to_latex(e_el).strip() if e_el is not None else ""
        sub = _omml_to_latex(sub_el).strip() if sub_el is not None else ""
        sup = _omml_to_latex(sup_el).strip() if sup_el is not None else ""
        return f"{base}_{{{sub}}}^{{{sup}}}"

    if tag == "d":
        # 括号定界符 \left( ... \right)
        beg_ch, end_ch = "(", ")"
        dpr = elem.find(f"{M_NS}dPr")
        if dpr is not None:
            b_el = dpr.find(f"{M_NS}begChr")
            e_el = dpr.find(f"{M_NS}endChr")
            if b_el is not None:
                beg_ch = b_el.attrib.get(f"{M_NS}val", "(")
            if e_el is not None:
                end_ch = e_el.attrib.get(f"{M_NS}val", ")")
        inner_parts = [_omml_to_latex(ch).strip() for ch in elem if _local(ch.tag) == "e"]
        inner = ", ".join(inner_parts)
        lb = r"\{" if beg_ch == "{" else (beg_ch or ".")
        rb = r"\}" if end_ch == "}" else (end_ch or ".")
        return f"\\left{lb}{inner}\\right{rb}"

    if tag == "nary":
        # 积分 / 求和 / 连乘大算子
        op_ch = "∫"
        npr = elem.find(f"{M_NS}naryPr")
        if npr is not None:
            chr_el = npr.find(f"{M_NS}chr")
            if chr_el is not None:
                op_ch = chr_el.attrib.get(f"{M_NS}val", "∫")
        op_map = {"∫": r"\int", "∬": r"\iint", "∮": r"\oint", "∑": r"\sum", "∏": r"\prod"}
        op_cmd = op_map.get(op_ch, op_ch)
        sub_el = elem.find(f"{M_NS}sub")
        sup_el = elem.find(f"{M_NS}sup")
        e_el = elem.find(f"{M_NS}e")
        sub_s = _omml_to_latex(sub_el).strip() if sub_el is not None else ""
        sup_s = _omml_to_latex(sup_el).strip() if sup_el is not None else ""
        body_s = _omml_to_latex(e_el).strip() if e_el is not None else ""
        res = op_cmd
        if sub_s:
            res += f"_{{{sub_s}}}"
        if sup_s:
            res += f"^{{{sup_s}}}"
        return f"{res} {body_s}".strip()

    if tag == "acc":
        # 顶标点 / 横线 / 矢量箭头 / 帽子
        acc_ch = "\u0302"
        apr = elem.find(f"{M_NS}accPr")
        if apr is not None:
            c_el = apr.find(f"{M_NS}chr")
            if c_el is not None:
                acc_ch = c_el.attrib.get(f"{M_NS}val", acc_ch)
        acc_map = {
            "\u0307": "dot", "˙": "dot",
            "\u0308": "ddot", "¨": "ddot",
            "\u0304": "bar", "¯": "bar", "‾": "bar",
            "\u20d7": "vec", "→": "vec",
            "\u0302": "hat", "^": "hat",
        }
        cmd = acc_map.get(acc_ch, "bar")
        e_el = elem.find(f"{M_NS}e")
        inner = _omml_to_latex(e_el).strip() if e_el is not None else ""
        return f"\\{cmd}{{{inner}}}"

    if tag == "m":
        # Word 矩阵 -> bmatrix
        rows_out: List[str] = []
        for mr in elem.findall(f"{M_NS}mr"):
            cells = [_omml_to_latex(c).strip() for c in mr.findall(f"{M_NS}e")]
            rows_out.append(" & ".join(cells))
        return r"\begin{bmatrix} " + r" \\ ".join(rows_out) + r" \end{bmatrix}"

    if tag == "func":
        fname = elem.find(f"{M_NS}fName")
        e_el = elem.find(f"{M_NS}e")
        fn_s = _omml_to_latex(fname).strip() if fname is not None else ""
        arg_s = _omml_to_latex(e_el).strip() if e_el is not None else ""
        return f"{fn_s} {arg_s}".strip()

    if tag == "limLow":
        e_el = elem.find(f"{M_NS}e")
        lim_el = elem.find(f"{M_NS}lim")
        base = _omml_to_latex(e_el).strip() if e_el is not None else ""
        lim_s = _omml_to_latex(lim_el).strip() if lim_el is not None else ""
        return f"{base}_{{{lim_s}}}"

    if tag == "bar":
        e_el = elem.find(f"{M_NS}e")
        inner = _omml_to_latex(e_el).strip() if e_el is not None else ""
        return f"\\bar{{{inner}}}"

    # 默认拼接子节点
    return "".join(_omml_to_latex(ch) for ch in elem)


def _extract_docx_paragraph(
    p_elem, rels: Dict[str, object], extract_dir: Optional[str], img_counter: List[int]
) -> Tuple[str, List[str]]:
    """提取单个 Word 段落的混合文本+行内/块级公式，以及内嵌图片 Markdown 行。"""
    parts: List[str] = []
    extracted_imgs: List[str] = []
    has_non_math_text = False
    block_maths: List[str] = []

    for child in p_elem:
        ltag = _local(child.tag)
        if ltag == "r":
            # 文本与换行
            for sub in child:
                stag = _local(sub.tag)
                if stag == "t" and sub.text:
                    parts.append(sub.text)
                    if sub.text.strip():
                        has_non_math_text = True
                elif stag == "tab":
                    parts.append(" ")
                elif stag == "br":
                    parts.append(" ")
                elif stag == "drawing":
                    # 提取内嵌图片
                    for blip in sub.iter(f"{A_NS}blip"):
                        rid = blip.attrib.get(f"{R_NS}embed")
                        if rid and rid in rels and extract_dir:
                            rel = rels[rid]
                            blob = rel.target_part.blob
                            ext = os.path.splitext(str(rel.target_ref))[1].lower() or ".png"
                            if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".svg"):
                                ext = ".png"
                            img_counter[0] += 1
                            fname = f"docx_img_{img_counter[0]}{ext}"
                            os.makedirs(extract_dir, exist_ok=True)
                            with open(os.path.join(extract_dir, fname), "wb") as out_f:
                                out_f.write(blob)
                            extracted_imgs.append(f"![插图{img_counter[0]}]({fname})")
        elif ltag == "hyperlink":
            txt = "".join(t.text or "" for t in child.iter(f"{W_NS}t"))
            if txt:
                parts.append(txt)
                if txt.strip():
                    has_non_math_text = True
        elif ltag == "oMath":
            latex = _omml_to_latex(child).strip()
            if latex:
                parts.append(f"${latex}$")
        elif ltag == "oMathPara":
            latex = _omml_to_latex(child).strip()
            if latex:
                block_maths.append(latex)

    if block_maths and not has_non_math_text and not parts:
        return "\n".join(f"$$\n{m}\n$$" for m in block_maths), extracted_imgs

    if block_maths:
        for m in block_maths:
            parts.append(f"\n$$\n{m}\n$$\n")

    return "".join(parts).strip(), extracted_imgs


def _detect_heading_prefix(p_elem) -> str:
    ppr = p_elem.find(f"{W_NS}pPr")
    if ppr is None:
        return ""
    pstyle = ppr.find(f"{W_NS}pStyle")
    if pstyle is None:
        return ""
    val = (pstyle.attrib.get(f"{W_NS}val", "") or "").lower()
    if val in ("title", "heading1", "1", "标题1") or re.match(r"^heading\s*1$", val):
        return "# "
    if val in ("heading2", "2", "标题2") or re.match(r"^heading\s*2$", val):
        return "## "
    if val in ("heading3", "3", "标题3") or re.match(r"^heading\s*3$", val):
        return "### "
    if val in ("heading4", "4", "标题4") or re.match(r"^heading\s*4$", val):
        return "#### "
    return ""


def _is_list_paragraph(p_elem) -> bool:
    ppr = p_elem.find(f"{W_NS}pPr")
    return ppr is not None and ppr.find(f"{W_NS}numPr") is not None


def docx_to_markdown(docx_source, extract_dir: Optional[str] = None) -> str:
    """将 Word (.docx) 文件路径或字节流转换为 Handify 兼容的 Markdown 文本。"""
    doc = Document(docx_source)
    rels = doc.part.rels
    img_counter = [0]
    md_lines: List[str] = []

    for child in doc.element.body:
        ltag = _local(child.tag)
        if ltag == "p":
            txt, imgs = _extract_docx_paragraph(child, rels, extract_dir, img_counter)
            if txt:
                h_prefix = _detect_heading_prefix(child)
                if h_prefix and not txt.startswith("$$"):
                    md_lines.append(f"{h_prefix}{txt}")
                elif _is_list_paragraph(child) and not txt.startswith("$$"):
                    md_lines.append(f"- {txt}")
                else:
                    md_lines.append(txt)
                md_lines.append("")
            for im_md in imgs:
                md_lines.append(im_md)
                md_lines.append("")
        elif ltag == "tbl":
            rows_md: List[List[str]] = []
            for tr in child.findall(f"{W_NS}tr"):
                row_cells: List[str] = []
                for tc in tr.findall(f"{W_NS}tc"):
                    cell_parts: List[str] = []
                    for p in tc.findall(f"{W_NS}p"):
                        pt, _ = _extract_docx_paragraph(p, rels, extract_dir, img_counter)
                        if pt:
                            cell_parts.append(pt.replace("\n", " "))
                    cell_text = "；".join(cell_parts).replace("|", r"\|")
                    row_cells.append(cell_text)
                if row_cells:
                    rows_md.append(row_cells)
            if rows_md:
                ncols = max(len(r) for r in rows_md)
                norm = [r + [""] * (ncols - len(r)) for r in rows_md]
                md_lines.append("| " + " | ".join(norm[0]) + " |")
                md_lines.append("| " + " | ".join(["---"] * ncols) + " |")
                for r in norm[1:]:
                    md_lines.append("| " + " | ".join(r) + " |")
                md_lines.append("")

    # 清理多余连续空行
    result = "\n".join(md_lines)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result


_OCR_ENGINE = None


def _get_ocr_engine():
    """惰性单例加载离线 RapidOCR 引擎（首次使用约耗时 1 秒，之后毫秒级复用）。"""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _ocr_pil_image_to_lines(pil_img: Image.Image) -> List[str]:
    """对单页扫描图执行离线 OCR，并按阅读顺序（上到下、左到右）合并同行文本。"""
    engine = _get_ocr_engine()
    arr = np.asarray(pil_img.convert("RGB"))
    result, _ = engine(arr)
    if not result:
        return []

    # result 元素格式: [box_4pts, text, confidence]
    items = []
    for box, txt, score in result:
        t = (txt or "").strip()
        if not t:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        yc = (y0 + y1) * 0.5
        h = max(12.0, y1 - y0)
        items.append((yc, x0, x1, h, t))

    items.sort(key=lambda it: (it[0], it[1]))
    grouped_lines: List[List[Tuple[float, float, float, float, str]]] = []
    for it in items:
        if not grouped_lines:
            grouped_lines.append([it])
            continue
        last_group = grouped_lines[-1]
        avg_y = sum(g[0] for g in last_group) / len(last_group)
        avg_h = sum(g[3] for g in last_group) / len(last_group)
        if abs(it[0] - avg_y) <= avg_h * 0.58:
            last_group.append(it)
        else:
            grouped_lines.append([it])

    out_lines: List[str] = []
    for grp in grouped_lines:
        grp.sort(key=lambda g: g[1])
        line_str = " ".join(g[4] for g in grp).strip()
        if line_str:
            out_lines.append(line_str)
    return out_lines


def ocr_image_bytes_to_markdown(raw: bytes) -> str:
    """将单张笔记拍照/截图离线 OCR 识别为 Markdown 文本。"""
    with Image.open(io.BytesIO(raw)) as im:
        lines = _ocr_pil_image_to_lines(im)
    return "\n\n".join(lines).strip()


def pdf_to_markdown(
    pdf_source,
    extract_dir: Optional[str] = None,
    force_ocr: bool = False,
) -> Tuple[str, Dict[str, object]]:
    """
    智能解析 PDF 文件路径或字节流：
    - 电子版文字页：优先使用 pymupdf4llm 提取结构化 Markdown（标题、段落、表格）；
    - 扫描件/纯图片页：自动触发离线 RapidOCR 识别文字并重建段落。
    """
    import pymupdf

    if isinstance(pdf_source, (bytes, bytearray)):
        doc = pymupdf.open(stream=bytes(pdf_source), filetype="pdf")
    else:
        doc = pymupdf.open(pdf_source)

    page_count = len(doc)
    digital_pages = 0
    ocr_pages = 0
    sections: List[str] = []

    try:
        try:
            import pymupdf4llm
        except ImportError:
            pymupdf4llm = None

        for p_idx in range(page_count):
            page = doc[p_idx]
            raw_text = (page.get_text("text") or "").strip()
            use_ocr = force_ocr or (len(raw_text) < 25)

            page_md = ""
            if not use_ocr:
                digital_pages += 1
                if pymupdf4llm is not None:
                    try:
                        page_md = (pymupdf4llm.to_markdown(doc, pages=[p_idx]) or "").strip()
                    except Exception:
                        page_md = raw_text
                else:
                    page_md = raw_text
            else:
                ocr_pages += 1
                pix = page.get_pixmap(dpi=200)
                pil_im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ocr_lines = _ocr_pil_image_to_lines(pil_im)
                page_md = "\n\n".join(ocr_lines).strip()

            if page_md:
                sections.append(page_md)
    finally:
        doc.close()

    md_text = "\n\n".join(sections)
    md_text = re.sub(r"\n{3,}", "\n\n", md_text).strip()
    if ocr_pages == 0:
        mode = "digital_pdf"
    elif digital_pages == 0:
        mode = "ocr_pdf"
    else:
        mode = "hybrid_pdf"

    info: Dict[str, object] = {
        "mode": mode,
        "page_count": page_count,
        "digital_pages": digital_pages,
        "ocr_pages": ocr_pages,
    }
    return md_text, info


def decode_text_bytes(raw: bytes) -> str:
    """智能解码 UTF-8 / UTF-8-SIG / GB18030 纯文本字节。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_document_as_markdown(
    file_path: str, extract_dir: Optional[str] = None, force_ocr: bool = False
) -> Tuple[str, str]:
    """统一加载 .md / .txt / .docx / .pdf 文件，返回 (markdown文本, 资源基准目录)。"""
    abs_path = os.path.abspath(file_path)
    ext = os.path.splitext(abs_path)[1].lower()
    if ext == ".docx":
        target_dir = extract_dir or os.path.join(os.path.dirname(abs_path), "_handify_docx_assets")
        md = docx_to_markdown(abs_path, extract_dir=target_dir)
        return md, target_dir
    if ext == ".pdf":
        target_dir = extract_dir or os.path.dirname(abs_path)
        md, _ = pdf_to_markdown(abs_path, extract_dir=target_dir, force_ocr=force_ocr)
        return md, target_dir
    with open(abs_path, "rb") as f:
        return decode_text_bytes(f.read()), os.path.dirname(abs_path)


def load_uploaded_bytes_as_markdown(
    raw: bytes, filename: str, extract_dir: str, force_ocr: bool = False
) -> Tuple[str, Dict[str, object]]:
    """将 Web 端上传的 .md / .txt / .docx / .pdf / 笔记照片 字节转为 Markdown 文本及解析信息。"""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".docx":
        return docx_to_markdown(io.BytesIO(raw), extract_dir=extract_dir), {"mode": "docx"}
    if ext == ".pdf":
        return pdf_to_markdown(raw, extract_dir=extract_dir, force_ocr=force_ocr)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return ocr_image_bytes_to_markdown(raw), {"mode": "ocr_image"}
    return decode_text_bytes(raw), {"mode": "text"}
