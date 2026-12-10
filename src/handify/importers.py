# -*- coding: utf-8 -*-
"""多格式文稿导入器：支持 .md / .txt 与 .docx（含标题、表格、嵌入图片与 Word 原生 OMML 公式）。"""

from __future__ import annotations

import io
import os
import re
from typing import Dict, List, Optional, Tuple

from docx import Document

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


def decode_text_bytes(raw: bytes) -> str:
    """智能解码 UTF-8 / UTF-8-SIG / GB18030 纯文本字节。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_document_as_markdown(
    file_path: str, extract_dir: Optional[str] = None
) -> Tuple[str, str]:
    """统一加载 .md / .txt / .docx 文件，返回 (markdown文本, 资源基准目录)。"""
    abs_path = os.path.abspath(file_path)
    ext = os.path.splitext(abs_path)[1].lower()
    if ext == ".docx":
        target_dir = extract_dir or os.path.join(os.path.dirname(abs_path), "_handify_docx_assets")
        md = docx_to_markdown(abs_path, extract_dir=target_dir)
        return md, target_dir
    with open(abs_path, "rb") as f:
        return decode_text_bytes(f.read()), os.path.dirname(abs_path)


def load_uploaded_bytes_as_markdown(
    raw: bytes, filename: str, extract_dir: str
) -> str:
    """将 Web 端上传的 .md / .txt / .docx 字节转为 Markdown 文本。"""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".docx":
        return docx_to_markdown(io.BytesIO(raw), extract_dir=extract_dir)
    return decode_text_bytes(raw)
