# -*- coding: utf-8 -*-
"""Token 递归度量与中文避头尾自动折行排版（支持复杂矩阵、方程组、积分上下限与自适应括号）。"""

from __future__ import annotations

from typing import List, Tuple

from .fonts import FontManager
from .parser import Token


def measure_token(
    tok: Token, font_mgr: FontManager, base_size: float, aspect_x: float, word_spacing: float
) -> Tuple[float, float, float]:
    """返回 (宽度, 上伸量 ascent, 下伸量 descent)。"""
    if tok.kind == "space":
        return base_size * 0.30 * tok.scale, base_size * 0.70 * tok.scale, base_size * 0.15 * tok.scale

    if tok.kind == "char":
        ch_scale = 0.86 if tok.text == "×" else (0.94 if tok.text in "−+=" else 1.0)
        sz = max(12, int(round(base_size * tok.scale * ch_scale)))
        fnt, _ = font_mgr.get_font(tok.text, sz)
        adv = fnt.getlength(tok.text) * aspect_x
        if tok.text in "，。；：、）！？":
            w = adv * 0.74
        elif tok.text in "（":
            w = adv * 0.82
        elif tok.text in "=≈+−×≤≥→⇒⇔∝≠≡≅":
            w = adv + 4.5
        elif tok.text.isascii() or tok.text in "·°′²³αβγδεζηθλμπρσφχψωΓΔΘΛΠΦΨΩ∂∇∫∬∮∑∏∞∠⊥∥△∈∉⊂⊆∪∩∀∃⋮⋱":
            w = adv + 2.4
        else:
            w = adv + word_spacing
        return max(5.0, w), sz * 0.80, sz * 0.22

    if tok.kind == "accent":
        iw, ia, id_ = measure_tokens(tok.children or [], font_mgr, base_size, aspect_x, -0.4)
        extra_h = 9.0 if tok.accent in ("vec", "hat") else 7.0
        return iw + 1.0, ia + extra_h, id_

    if tok.kind in ("sub", "sup"):
        w = sum(measure_token(st, font_mgr, base_size, aspect_x, -0.4)[0] * 0.96 for st in (tok.children or []))
        if tok.kind == "sub":
            return w + 1.0, base_size * 0.45 * tok.scale, base_size * 0.36
        return w + 1.0, base_size * 0.95, base_size * 0.10

    if tok.kind == "frac":
        nw, na, nd = measure_tokens(tok.num or [], font_mgr, base_size, aspect_x, -0.4)
        dw, da, dd = measure_tokens(tok.den or [], font_mgr, base_size, aspect_x, -0.4)
        fw = max(nw, dw) + base_size * 0.30 * tok.scale
        bar_offset = base_size * 0.28 * tok.scale
        ascent = bar_offset + 4.0 + na + nd * 0.65
        descent = max(base_size * 0.22, da + dd * 0.65 + 5.0 - bar_offset)
        return fw + 6.0, ascent, descent

    if tok.kind == "sqrt":
        iw, ia, id_ = measure_tokens(tok.children or [], font_mgr, base_size, aspect_x, -0.4)
        hook_w = base_size * 0.46 * tok.scale
        return hook_w + iw + 10.0, ia + 10.0, id_ + 3.0

    if tok.kind == "bigop":
        op = tok.text or "∫"
        lw, la, ld = measure_tokens(tok.lower or [], font_mgr, base_size, aspect_x, -0.4) if tok.lower else (0.0, 0.0, 0.0)
        uw, ua, ud = measure_tokens(tok.upper or [], font_mgr, base_size, aspect_x, -0.4) if tok.upper else (0.0, 0.0, 0.0)

        if op == "lim":
            op_sz = max(14, int(round(base_size * tok.scale * 0.96)))
            fnt, _ = font_mgr.get_font("m", op_sz)
            op_w = fnt.getlength("lim") * aspect_x + 6.0
            total_w = max(op_w, lw) + 8.0
            asc = op_sz * 0.80
            desc = (op_sz * 0.22) + (la + ld + 4.0 if tok.lower else 0.0)
            return total_w, asc, desc

        if op in ("∑", "∏"):
            op_sz = max(18, int(round(base_size * tok.scale * 1.38)))
            fnt, _ = font_mgr.get_font(op, op_sz)
            op_w = fnt.getlength(op) * aspect_x + 6.0
            total_w = max(op_w, lw, uw) + 10.0
            asc = op_sz * 0.72 + (ua + ud + 5.0 if tok.upper else 0.0)
            desc = op_sz * 0.28 + (la + ld + 5.0 if tok.lower else 0.0)
            return total_w, asc, desc

        # 积分算子 ∫ / ∬ / ∮：右侧优雅上下限
        op_sz = max(20, int(round(base_size * tok.scale * 1.50)))
        fnt, _ = font_mgr.get_font(op[0], op_sz)
        op_w = fnt.getlength(op) * aspect_x + 4.0
        bound_w = max(lw, uw)
        total_w = op_w + (bound_w + 4.0 if bound_w > 0 else 0.0) + 6.0
        asc = max(op_sz * 0.82, op_sz * 0.62 + (ua if tok.upper else 0.0)) + 4.0
        desc = max(op_sz * 0.36, op_sz * 0.25 + (ld + la * 0.65 if tok.lower else 0.0)) + 4.0
        return total_w, asc, desc

    if tok.kind == "delim":
        iw, ia, id_ = measure_tokens(tok.children or [], font_mgr, base_size, aspect_x, -0.4)
        ld_w = (base_size * 0.36 * tok.scale) if (tok.left_delim and tok.left_delim != ".") else 0.0
        rd_w = (base_size * 0.36 * tok.scale) if (tok.right_delim and tok.right_delim != ".") else 0.0
        pad_v = 5.0 if (ia + id_ > base_size * 1.25 * tok.scale) else 1.0
        return ld_w + iw + rd_w + 4.0, ia + pad_v, id_ + pad_v

    if tok.kind == "cases":
        c_rows = tok.cases_rows or []
        if not c_rows:
            return base_size * 0.6, base_size * 0.75, base_size * 0.22
        max_lw, max_rw = 0.0, 0.0
        total_h = 0.0
        has_right = False
        for ltoks, rtoks in c_rows:
            lw, la, ld = measure_tokens(ltoks, font_mgr, base_size, aspect_x, -0.4)
            rw, ra, rd = measure_tokens(rtoks, font_mgr, base_size, aspect_x, -0.4) if rtoks else (0.0, 0.0, 0.0)
            if rtoks:
                has_right = True
            max_lw = max(max_lw, lw)
            max_rw = max(max_rw, rw)
            total_h += max(base_size * 1.08 * tok.scale, max(la, ra) + max(ld, rd) + 12.0)
        brace_w = base_size * 0.50 * tok.scale
        col_gap = (base_size * 0.68 * tok.scale) if has_right else 0.0
        axis_off = base_size * 0.28 * tok.scale
        asc = total_h * 0.5 + axis_off + 5.0
        desc = max(base_size * 0.22, total_h * 0.5 - axis_off + 5.0)
        return brace_w + max_lw + col_gap + max_rw + 10.0, asc, desc

    if tok.kind == "matrix":
        m_rows = tok.matrix_rows or []
        if not m_rows:
            return base_size * 0.8, base_size * 0.75, base_size * 0.22
        ncols = max((len(r) for r in m_rows), default=0)
        col_ws = [base_size * 0.55] * ncols
        total_h = 0.0
        for row in m_rows:
            ra_max, rd_max = base_size * 0.62, base_size * 0.18
            for ci, cell_toks in enumerate(row):
                cw, ca, cd = measure_tokens(cell_toks, font_mgr, base_size, aspect_x, -0.4)
                col_ws[ci] = max(col_ws[ci], cw)
                ra_max = max(ra_max, ca)
                rd_max = max(rd_max, cd)
            total_h += max(base_size * 1.02 * tok.scale, ra_max + rd_max + 12.0)
        col_gap = base_size * 0.58 * tok.scale
        bw = 0.0 if tok.matrix_bracket == "n" else base_size * 0.42 * tok.scale
        inner_w = sum(col_ws) + col_gap * max(0, ncols - 1)
        axis_off = base_size * 0.28 * tok.scale
        asc = total_h * 0.5 + axis_off + 6.0
        desc = max(base_size * 0.22, total_h * 0.5 - axis_off + 6.0)
        return bw * 2 + inner_w + 14.0, asc, desc

    return 0.0, base_size * 0.75, base_size * 0.20


def measure_tokens(
    toks: List[Token], font_mgr: FontManager, base_size: float, aspect_x: float, word_spacing: float
) -> Tuple[float, float, float]:
    total_w, max_a, max_d = 0.0, base_size * 0.65, base_size * 0.18
    for t in toks:
        w, a, d = measure_token(t, font_mgr, base_size, aspect_x, word_spacing)
        total_w += w
        max_a = max(max_a, a)
        max_d = max(max_d, d)
    return total_w, max_a, max_d


def wrap_tokens(
    tokens: List[Token],
    max_width: float,
    font_mgr: FontManager,
    base_size: float,
    aspect_x: float,
    word_spacing: float,
    first_indent: float = 0.0,
    hang_indent: float = 0.0,
) -> List[Tuple[float, List[Token]]]:
    """智能折行：保护数字/英文/物理单位不拆断，并遵守中文避头尾标点规则。"""
    if not tokens:
        return [(first_indent, [])]

    no_line_start = set("，。；：、）！？.,;:)!?%°′")
    no_line_end = set("（【《“‘([")

    def is_unit_char(t: Token) -> bool:
        return t.kind == "char" and (
            (t.text.isascii() and (t.text.isalnum() or t.text in "/.-%"))
            or t.text in "·°′²³"
        )

    groups: List[List[Token]] = []
    i, n = 0, len(tokens)
    while i < n:
        grp = [tokens[i]]
        if tokens[i].kind == "char" and tokens[i].text in no_line_end and i + 1 < n:
            i += 1
            grp.append(tokens[i])
        if is_unit_char(tokens[i]):
            while i + 1 < n and (is_unit_char(tokens[i + 1]) or tokens[i + 1].kind in ("sub", "sup")):
                if tokens[i + 1].kind == "char" and tokens[i + 1].text == "." and len(grp) == 1 and grp[0].text.isdigit():
                    i += 1
                    grp.append(tokens[i])
                    break
                if len(grp) >= 12 and tokens[i + 1].kind == "char" and tokens[i + 1].text in "/(":
                    break
                i += 1
                grp.append(tokens[i])
        i += 1
        while i < n and tokens[i].kind in ("sub", "sup"):
            grp.append(tokens[i])
            i += 1
        groups.append(grp)

    lines: List[Tuple[float, List[Token]]] = []
    cur_line: List[Token] = []
    cur_indent = first_indent
    cur_w = cur_indent
    for grp in groups:
        gw = sum(measure_token(t, font_mgr, base_size, aspect_x, word_spacing)[0] for t in grp)
        first_ch = grp[0].text if grp[0].kind == "char" else ""
        if cur_line and (cur_w + gw > max_width) and (first_ch not in no_line_start):
            lines.append((cur_indent, cur_line))
            cur_line = []
            cur_indent = hang_indent
            cur_w = cur_indent
            if grp[0].kind == "space":
                continue
        cur_line.extend(grp)
        cur_w += gw
    if cur_line:
        lines.append((cur_indent, cur_line))
    return lines
