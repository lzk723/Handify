# -*- coding: utf-8 -*-
"""Markdown + 复杂理工科 LaTeX + 局部颜色/下划线富样式编译器与解析器。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

BITMAP_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

INLINE_COLOR_TAGS = ("red", "blue", "black", "green", "purple", "crimson", "blue_black", "dark_blue")


@dataclass
class Token:
    kind: str  # 'char', 'space', 'sub', 'sup', 'frac', 'sqrt', 'accent', 'bigop', 'delim', 'cases', 'matrix', 'style'
    text: str = ""
    accent: str = ""  # 'dot', 'ddot', 'bar', 'vec', 'hat'
    scale: float = 1.0
    children: Optional[List["Token"]] = None
    num: Optional[List["Token"]] = None
    den: Optional[List["Token"]] = None
    # 复杂公式扩展字段
    lower: Optional[List["Token"]] = None
    upper: Optional[List["Token"]] = None
    left_delim: str = ""
    right_delim: str = ""
    cases_rows: Optional[List[Tuple[List["Token"], List["Token"]]]] = None
    matrix_bracket: str = ""  # 'b' | 'p' | 'v' | 'B' | 'n'
    matrix_rows: Optional[List[List[List["Token"]]]] = None
    # 局部文字样式扩展字段（颜色 / 下划线 / 手绘方框圈出）
    color: str = ""      # 空表示继承当前墨色；否则预设名或 #RRGGBB
    underline: str = ""  # '' | 'single' | 'red' | 'wave'
    box: str = ""        # '' | 'red_box' | 'black_box' | 'blue_box'


@dataclass
class Block:
    kind: str  # 'h1', 'h2', 'p', 'eq', 'table', 'svg', 'image', 'gap'
    text: str = ""
    indent_level: int = 0
    rows: Optional[List[List[str]]] = None
    svg_path: str = ""
    image_path: str = ""
    block_id: int = 0
    src_start_line: int = 1
    src_end_line: int = 1


LATEX_SYMBOLS = {
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ",
    r"\varepsilon": "ε", r"\epsilon": "ε", r"\zeta": "ζ", r"\eta": "η",
    r"\theta": "θ", r"\vartheta": "θ", r"\lambda": "λ", r"\mu": "μ",
    r"\nu": "ν", r"\xi": "ξ", r"\pi": "π", r"\rho": "ρ", r"\sigma": "σ",
    r"\tau": "τ", r"\phi": "φ", r"\varphi": "φ", r"\chi": "χ",
    r"\psi": "ψ", r"\omega": "ω",
    r"\Gamma": "Γ", r"\Delta": "Δ", r"\Theta": "Θ", r"\Lambda": "Λ",
    r"\Pi": "Π", r"\Sigma": "∑", r"\Phi": "Φ", r"\Psi": "Ψ", r"\Omega": "Ω",
    r"\approx": "≈", r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥",
    r"\neq": "≠", r"\ne": "≠", r"\equiv": "≡", r"\cong": "≅",
    r"\times": "×", r"\cdot": "·", r"\pm": "±", r"\mp": "∓", r"\sim": "~",
    r"\to": "→", r"\rightarrow": "→", r"\Rightarrow": "⇒", r"\Leftrightarrow": "⇔",
    r"\propto": "∝", r"\partial": "∂", r"\nabla": "∇",
    r"\int": "∫", r"\iint": "∬", r"\oint": "∮", r"\sum": "∑", r"\prod": "∏",
    r"\infty": "∞", r"\circ": "°", r"\degree": "°",
    r"\angle": "∠", r"\perp": "⊥", r"\parallel": "∥", r"\triangle": "△",
    r"\in": "∈", r"\notin": "∉", r"\subset": "⊂", r"\subseteq": "⊆",
    r"\cup": "∪", r"\cap": "∩", r"\forall": "∀", r"\exists": "∃",
    r"\lvert": "|", r"\rvert": "|", r"\lVert": "‖", r"\rVert": "‖",
    r"\cdots": "···", r"\ldots": "...", r"\dots": "...", r"\vdots": "⋮", r"\ddots": "⋱",
    r"\cos": "cos", r"\sin": "sin", r"\tan": "tan", r"\cot": "cot",
    r"\sec": "sec", r"\csc": "csc", r"\sinh": "sinh", r"\cosh": "cosh", r"\tanh": "tanh",
    r"\arcsin": "arcsin", r"\arccos": "arccos", r"\arctan": "arctan",
    r"\max": "max", r"\min": "min", r"\lim": "lim", r"\ln": "ln",
    r"\lg": "lg", r"\log": "log", r"\exp": "exp",
    r"\det": "det", r"\arg": "arg", r"\deg": "deg", r"\gcd": "gcd",
    r"\sup": "sup", r"\inf": "inf", r"\ker": "ker", r"\dim": "dim",
    r"\rank": "rank", r"\tr": "tr", r"\Re": "Re", r"\Im": "Im",
    r"\qquad": "　", r"\quad": " ", r"\,": " ", r"\;": " ", r"\:": " ", r"\ ": " ", r"\!": "", r"\%": "%",
}

MATRIX_ENV_TO_BRACKET = {
    "bmatrix": "b",
    "pmatrix": "p",
    "vmatrix": "v",
    "Bmatrix": "B",
    "matrix": "n",
}


def preprocess_ai_markdown(md_text: str) -> str:
    """兼容常见大模型输出的 LaTeX 定界符：将 \\[...\\] 转为 $$...$$，\\(...\\) 转为 $...$。"""
    text = md_text.replace("\r\n", "\n").replace("\r", "\n")

    def _block_repl(m: re.Match) -> str:
        inner = m.group(1).strip()
        return f"\n$$\n{inner}\n$$\n"

    text = re.sub(r"\\\[(.*?)\\\]", _block_repl, text, flags=re.DOTALL)
    text = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m.group(1).strip()}$", text)
    return text


def _read_braced_from(text: str, idx: int) -> Tuple[str, int]:
    """从 idx（必须指向 '{'）读取配对花括号内部文本，返回 (内容, 结束后的下一个索引)。"""
    n = len(text)
    if idx >= n or text[idx] != "{":
        return "", idx
    depth, start, j = 0, idx + 1, idx
    while j < n:
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[start:j], j + 1
        j += 1
    return text[start:], n


def _match_inline_style_tag(line: str, i: int) -> Optional[Tuple[str, str, str, float, str, int]]:
    """
    匹配行内样式标记，返回 (color, underline, box, scale_mult, inner_text, next_idx)。
    支持：[red]...[/red], [blue]...[/blue], [color=#hex]...[/color],
          [u]...[/u], [ru]...[/ru], [wave]...[/wave], [box]...[/box], [rbox]...[/rbox], [size=1.2]...[/size]
    """
    if line[i] != "[":
        return None

    # 1. 颜色标签 [red]...[/red] 等
    for cname in INLINE_COLOR_TAGS:
        open_tag = f"[{cname}]"
        if line.startswith(open_tag, i):
            close_tag = f"[/{cname}]"
            end_idx = line.find(close_tag, i + len(open_tag))
            if end_idx != -1:
                return cname, "", "", 1.0, line[i + len(open_tag) : end_idx], end_idx + len(close_tag)

    # 2. 自定义颜色 [color=#RRGGBB]...[/color]
    m_col = re.match(r"\[color=([#a-zA-Z0-9_]+)\]", line[i:])
    if m_col:
        close_tag = "[/color]"
        start_inner = i + m_col.end()
        end_idx = line.find(close_tag, start_inner)
        if end_idx != -1:
            return m_col.group(1), "", "", 1.0, line[start_inner:end_idx], end_idx + len(close_tag)

    # 3. 下划线 / 重点红线 / 波浪线
    for tag_name, ul_kind in (("u", "single"), ("ru", "red"), ("wave", "wave")):
        open_tag = f"[{tag_name}]"
        if line.startswith(open_tag, i):
            close_tag = f"[/{tag_name}]"
            end_idx = line.find(close_tag, i + len(open_tag))
            if end_idx != -1:
                return "", ul_kind, "", 1.0, line[i + len(open_tag) : end_idx], end_idx + len(close_tag)

    # 4. 手绘方框圈出重点 [rbox]...[/rbox] / [box]...[/box] / [bbox]...[/bbox]
    for tag_name, box_kind in (("rbox", "red_box"), ("box", "black_box"), ("bbox", "blue_box")):
        open_tag = f"[{tag_name}]"
        if line.startswith(open_tag, i):
            close_tag = f"[/{tag_name}]"
            end_idx = line.find(close_tag, i + len(open_tag))
            if end_idx != -1:
                return "", "", box_kind, 1.0, line[i + len(open_tag) : end_idx], end_idx + len(close_tag)

    # 5. 局部字号 [size=1.2]...[/size]
    m_sz = re.match(r"\[size=([0-9.]+)\]", line[i:])
    if m_sz:
        close_tag = "[/size]"
        start_inner = i + m_sz.end()
        end_idx = line.find(close_tag, start_inner)
        if end_idx != -1:
            try:
                mult = max(0.65, min(1.8, float(m_sz.group(1))))
            except ValueError:
                mult = 1.0
            return "", "", "", mult, line[start_inner:end_idx], end_idx + len(close_tag)

    return None


def parse_inline(
    line: str, scale: float = 1.0, active_color: str = "", active_underline: str = "", active_box: str = ""
) -> List[Token]:
    """解析行内结构化排版标记与局部颜色/下划线/手绘方框样式。"""
    tokens: List[Token] = []
    i, n = 0, len(line)

    while i < n:
        if line[i] == "[":
            matched = _match_inline_style_tag(line, i)
            if matched is not None:
                c_tag, ul_tag, bx_tag, sc_mult, inner_s, nxt = matched
                child_toks = parse_inline(
                    inner_s,
                    scale=scale * sc_mult,
                    active_color=c_tag or active_color,
                    active_underline=ul_tag or active_underline,
                    active_box=bx_tag or active_box,
                )
                tokens.extend(child_toks)
                i = nxt
                continue

        if line.startswith(r"\hcases{", i):
            nrows_s, nxt = _read_braced_from(line, i + 7)
            nrows = int(nrows_s) if nrows_s.isdigit() else 0
            c_rows: List[Tuple[List[Token], List[Token]]] = []
            for _ in range(nrows):
                left_s, nxt = _read_braced_from(line, nxt)
                right_s, nxt = _read_braced_from(line, nxt)
                c_rows.append(
                    (
                        parse_inline(left_s, scale * 0.90, active_color, active_underline, active_box),
                        parse_inline(right_s, scale * 0.88, active_color, active_underline, active_box) if right_s else [],
                    )
                )
            tokens.append(
                Token(
                    kind="cases", scale=scale, cases_rows=c_rows,
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith(r"\hmatrix{", i):
            btype, nxt = _read_braced_from(line, i + 8)
            nrows_s, nxt = _read_braced_from(line, nxt)
            ncols_s, nxt = _read_braced_from(line, nxt)
            nrows = int(nrows_s) if nrows_s.isdigit() else 0
            ncols = int(ncols_s) if ncols_s.isdigit() else 0
            m_rows: List[List[List[Token]]] = []
            for _ in range(nrows):
                row_cells: List[List[Token]] = []
                for _ in range(ncols):
                    cell_s, nxt = _read_braced_from(line, nxt)
                    row_cells.append(parse_inline(cell_s, scale * 0.88, active_color, active_underline, active_box))
                m_rows.append(row_cells)
            tokens.append(
                Token(
                    kind="matrix", scale=scale, matrix_bracket=btype or "b", matrix_rows=m_rows,
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith(r"\hdelim{", i):
            ld, nxt = _read_braced_from(line, i + 7)
            rd, nxt = _read_braced_from(line, nxt)
            inner_s, nxt = _read_braced_from(line, nxt)
            tokens.append(
                Token(
                    kind="delim", scale=scale, left_delim=ld, right_delim=rd,
                    children=parse_inline(inner_s, scale, active_color, active_underline, active_box),
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith(r"\hbigop{", i):
            op_s, nxt = _read_braced_from(line, i + 7)
            low_s, nxt = _read_braced_from(line, nxt)
            up_s, nxt = _read_braced_from(line, nxt)
            tokens.append(
                Token(
                    kind="bigop", text=op_s, scale=scale,
                    lower=parse_inline(low_s, scale * 0.62, active_color, "", "") if low_s else [],
                    upper=parse_inline(up_s, scale * 0.62, active_color, "", "") if up_s else [],
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith(r"\frac{", i):
            num_s, nxt = _read_braced_from(line, i + 5)
            den_s, nxt = _read_braced_from(line, nxt)
            tokens.append(
                Token(
                    kind="frac", scale=scale,
                    num=parse_inline(num_s, scale * 0.78, active_color, "", ""),
                    den=parse_inline(den_s, scale * 0.78, active_color, "", ""),
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith(r"\sqrt{", i):
            inner_s, nxt = _read_braced_from(line, i + 5)
            tokens.append(
                Token(
                    kind="sqrt", scale=scale,
                    children=parse_inline(inner_s, scale * 0.96, active_color, "", ""),
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        matched_acc = False
        for acc_name in ("ddot", "dot", "bar", "vec", "hat"):
            prefix = f"\\{acc_name}{{"
            if line.startswith(prefix, i):
                inner_s, nxt = _read_braced_from(line, i + len(prefix) - 1)
                tokens.append(
                    Token(
                        kind="accent", accent=acc_name, scale=scale,
                        children=parse_inline(inner_s, scale, active_color, "", ""),
                        color=active_color, underline=active_underline, box=active_box,
                    )
                )
                i = nxt
                matched_acc = True
                break
        if matched_acc:
            continue

        if line.startswith("_{", i):
            sub_s, nxt = _read_braced_from(line, i + 1)
            tokens.append(
                Token(
                    kind="sub", scale=scale * 0.62,
                    children=parse_inline(sub_s, scale * 0.62, active_color, "", ""),
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        if line.startswith("^{", i):
            sup_s, nxt = _read_braced_from(line, i + 1)
            tokens.append(
                Token(
                    kind="sup", scale=scale * 0.62,
                    children=parse_inline(sup_s, scale * 0.62, active_color, "", ""),
                    color=active_color, underline=active_underline, box=active_box,
                )
            )
            i = nxt
            continue

        ch = line[i]
        tokens.append(
            Token(
                kind="space" if ch == " " else "char",
                text=ch,
                scale=scale,
                color=active_color,
                underline=active_underline,
                box=active_box,
            )
        )
        i += 1
    return tokens


def convert_math_slashes_to_frac(expr: str) -> str:
    """将数学斜杠分数 A/B 自动转为竖式 \\frac{A}{B}，同时保护物理单位、样式闭标签、指数与内部宏。"""
    if "/" not in expr:
        return expr
    protected: List[str] = []
    unit_pat = re.compile(
        r"(?:\[/?(?:h1|h2|eq|table|svg|red|blue|black|green|purple|crimson|blue_black|dark_blue|color|u|ru|wave|box|rbox|bbox|size)(?:=[^\]]+)?\]|"
        r"km/h|m/s\^\{?2\}?|m/s|r/min|kN/m|N/m|N/rad|kW/t|L/100\s*km|kg/L|kg/m\^\{?3\}?|"
        r"g/\(kW\s*·\s*h\)|N\s*·\s*s/m|N\s*·\s*m/t|s\^\{?2\}?/m\^\{?2\}?|N/\(°\)|rad/s|"
        r"g\s*CO_\{?2\}?/km|g\s*CO_\{?2\}?/mile|CO_\{?2\}?/km|CO_\{?2\}?/mile|"
        r"x/0|y/0|z/0|bar/s|kW/h|g/km|mg/km|L/100|\s+/\s+)"
    )

    def _prot(m: re.Match) -> str:
        idx = len(protected)
        protected.append(m.group(0))
        return f"\x00U{idx}\x00"

    s = unit_pat.sub(_prot, expr)

    out, i, n = [], 0, len(s)
    while i < n:
        matched_macro = False
        for macro, arg_cnt in ((r"\hcases", -1), (r"\hmatrix", -2), (r"\hdelim", 3), (r"\hbigop", 3)):
            if s.startswith(macro + "{", i):
                j = i + len(macro)
                if arg_cnt == -1:
                    nr_s, j = _read_braced_from(s, j)
                    nr = int(nr_s) if nr_s.isdigit() else 0
                    for _ in range(nr * 2):
                        _, j = _read_braced_from(s, j)
                elif arg_cnt == -2:
                    _, j = _read_braced_from(s, j)
                    nr_s, j = _read_braced_from(s, j)
                    nc_s, j = _read_braced_from(s, j)
                    nr = int(nr_s) if nr_s.isdigit() else 0
                    nc = int(nc_s) if nc_s.isdigit() else 0
                    for _ in range(nr * nc):
                        _, j = _read_braced_from(s, j)
                else:
                    for _ in range(arg_cnt):
                        _, j = _read_braced_from(s, j)
                idx = len(protected)
                protected.append(s[i:j])
                out.append(f"\x00U{idx}\x00")
                i = j
                matched_macro = True
                break
        if matched_macro:
            continue

        if s.startswith("^{", i):
            _, j = _read_braced_from(s, i + 1)
            idx = len(protected)
            protected.append(s[i:j])
            out.append(f"\x00U{idx}\x00")
            i = j
        else:
            out.append(s[i])
            i += 1
    s = "".join(out)

    stop_chars = set("+=−≈≤≥<>,，;；:：→⇒⇔∝≠　[]|")

    def strip_parens(t: str) -> str:
        t = t.strip()
        if len(t) >= 2 and t[0] == "(" and t[-1] == ")":
            depth = 0
            for k, ch in enumerate(t):
                depth += 1 if ch == "(" else -1 if ch == ")" else 0
                if depth == 0 and k < len(t) - 1:
                    return t
            return t[1:-1].strip()
        return t

    def is_math(t: str) -> bool:
        return bool(t) and not any("\u4e00" <= c <= "\u9fff" for c in t) and not re.fullmatch(r"\x00U\d+\x00", t)

    pos_search = 0
    for _ in range(30):
        slash_pos, bdepth = -1, 0
        for idx, ch in enumerate(s):
            if ch == "{":
                bdepth += 1
            elif ch == "}":
                bdepth -= 1
            elif ch == "/" and bdepth == 0 and idx >= pos_search:
                slash_pos = idx
                break
        if slash_pos == -1:
            break

        p, pdepth, brdepth, l_start = slash_pos - 1, 0, 0, slash_pos
        while p >= 0:
            ch = s[p]
            if ch == ")":
                pdepth += 1
            elif ch == "(":
                if pdepth == 0:
                    break
                pdepth -= 1
            elif ch == "}":
                brdepth += 1
            elif ch == "{":
                if brdepth == 0:
                    break
                brdepth -= 1
            elif pdepth == 0 and brdepth == 0 and (ch in stop_chars or ch == " " or "\u4e00" <= ch <= "\u9fff"):
                break
            l_start = p
            p -= 1

        q, pdepth, brdepth, r_end = slash_pos + 1, 0, 0, slash_pos + 1
        while q < len(s):
            ch = s[q]
            if ch == "(":
                pdepth += 1
            elif ch == ")":
                if pdepth == 0:
                    break
                pdepth -= 1
            elif ch == "{":
                brdepth += 1
            elif ch == "}":
                if brdepth == 0:
                    break
                brdepth -= 1
            elif pdepth == 0 and brdepth == 0 and (ch in stop_chars or ch in " /（）。，；：、" or "\u4e00" <= ch <= "\u9fff"):
                break
            r_end = q + 1
            q += 1

        num_raw, den_raw = s[l_start:slash_pos].strip(), s[slash_pos + 1 : r_end].strip()
        if is_math(num_raw) and is_math(den_raw):
            repl = r"\frac{" + strip_parens(num_raw) + "}{" + strip_parens(den_raw) + "}"
            s = s[:l_start] + repl + s[r_end:]
            pos_search = l_start + len(repl)
        else:
            pos_search = slash_pos + 1

    for idx in range(len(protected) - 1, -1, -1):
        s = s.replace(f"\x00U{idx}\x00", protected[idx])
    return s


def _split_top_level(text: str, sep: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    i, n = 0, len(text)
    env_depth, brace_depth = 0, 0
    while i < n:
        if text.startswith(r"\begin{", i):
            env_depth += 1
            buf.append(r"\begin{")
            i += 7
            continue
        if text.startswith(r"\end{", i):
            env_depth = max(0, env_depth - 1)
            buf.append(r"\end{")
            i += 5
            continue
        if env_depth == 0 and brace_depth == 0 and text.startswith(sep, i):
            parts.append("".join(buf))
            buf = []
            i += len(sep)
            continue
        ch = text[i]
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _compile_structured_envs(expr: str, auto_frac: bool) -> Tuple[str, List[str]]:
    compiled: List[str] = []
    target_envs = ("cases", "bmatrix", "pmatrix", "vmatrix", "Bmatrix", "matrix")

    s = expr
    while True:
        found = None
        for env in target_envs:
            tag = f"\\begin{{{env}}}"
            idx = s.find(tag)
            if idx != -1 and (found is None or idx < found[0]):
                found = (idx, env, tag)
        if found is None:
            break

        start_idx, env_name, begin_tag = found
        end_tag = f"\\end{{{env_name}}}"
        pos = start_idx + len(begin_tag)
        depth = 1
        end_idx = -1
        while pos < len(s):
            nb = s.find(begin_tag, pos)
            ne = s.find(end_tag, pos)
            if ne == -1:
                break
            if nb != -1 and nb < ne:
                depth += 1
                pos = nb + len(begin_tag)
            else:
                depth -= 1
                if depth == 0:
                    end_idx = ne
                    break
                pos = ne + len(end_tag)

        if end_idx == -1:
            break

        body = s[start_idx + len(begin_tag) : end_idx].strip()
        raw_rows = [r.strip() for r in _split_top_level(body, r"\\") if r.strip()]

        if env_name == "cases":
            encoded_parts = [f"\\hcases{{{len(raw_rows)}}}"]
            for row in raw_rows:
                cols = _split_top_level(row, "&")
                left_c = convert_latex_expr(cols[0].strip(), auto_frac=auto_frac) if cols else ""
                right_c = convert_latex_expr("&".join(cols[1:]).strip(), auto_frac=auto_frac) if len(cols) > 1 else ""
                encoded_parts.append(f"{{{left_c}}}{{{right_c}}}")
            macro_str = "".join(encoded_parts)
        else:
            btype = MATRIX_ENV_TO_BRACKET.get(env_name, "b")
            grid = [[c.strip() for c in _split_top_level(row, "&")] for row in raw_rows]
            ncols = max((len(r) for r in grid), default=0)
            encoded_parts = [f"\\hmatrix{{{btype}}}{{{len(grid)}}}{{{ncols}}}"]
            for r in grid:
                for ci in range(ncols):
                    cell_raw = r[ci] if ci < len(r) else ""
                    cell_c = convert_latex_expr(cell_raw, auto_frac=auto_frac)
                    encoded_parts.append(f"{{{cell_c}}}")
            macro_str = "".join(encoded_parts)

        slot = len(compiled)
        compiled.append(macro_str)
        s = s[:start_idx] + f"\x01E{slot}\x01" + s[end_idx + len(end_tag) :]

    return s, compiled


def _compile_left_right_delims(s: str) -> str:
    def read_delim(text: str, pos: int) -> Tuple[str, int]:
        while pos < len(text) and text[pos] == " ":
            pos += 1
        if pos >= len(text):
            return ".", pos
        if text.startswith(r"\{", pos):
            return "{", pos + 2
        if text.startswith(r"\}", pos):
            return "}", pos + 2
        if text.startswith(r"\lvert", pos) or text.startswith(r"\rvert", pos):
            return "|", pos + 6
        ch = text[pos]
        if ch in "()[]|.":
            return ch, pos + 1
        return ".", pos

    for _ in range(20):
        l_idx = s.rfind(r"\left")
        if l_idx == -1:
            break
        after_l = l_idx + 5
        if after_l < len(s) and s[after_l].isalpha():
            break
        ld, content_start = read_delim(s, after_l)
        r_idx = s.find(r"\right", content_start)
        if r_idx == -1:
            s = s[:l_idx] + ("" if ld == "." else ld) + s[content_start:]
            continue
        rd, after_r = read_delim(s, r_idx + 6)
        inner = s[content_start:r_idx].strip()
        s = s[:l_idx] + f"\\hdelim{{{ld}}}{{{rd}}}{{{inner}}}" + s[after_r:]

    s = s.replace(r"\left", "").replace(r"\right", "")
    return s


def _compile_bigops(s: str) -> str:
    ops = ("lim", "∬", "∮", "∫", "∑", "∏")
    out: List[str] = []
    i, n = 0, len(s)
    while i < n:
        matched_op = None
        for op in ops:
            if s.startswith(op, i):
                if op == "lim":
                    prev_ok = (i == 0) or (not s[i - 1].isalpha())
                    next_pos = i + 3
                    next_ok = (next_pos >= n) or (not s[next_pos].isalpha())
                    if not (prev_ok and next_ok):
                        continue
                matched_op = op
                break

        if matched_op is None:
            out.append(s[i])
            i += 1
            continue

        j = i + len(matched_op)
        while j < n and s[j] == " ":
            j += 1

        lower_s, upper_s = "", ""
        has_bound = False
        for _ in range(2):
            if j < n and s.startswith("_{", j) and not lower_s:
                lower_s, j = _read_braced_from(s, j + 1)
                has_bound = True
            elif j < n and s.startswith("^{", j) and not upper_s:
                upper_s, j = _read_braced_from(s, j + 1)
                has_bound = True
            else:
                break

        if has_bound:
            out.append(f"\\hbigop{{{matched_op}}}{{{lower_s}}}{{{upper_s}}}")
            i = j
        else:
            out.append(matched_op)
            i += len(matched_op)

    return "".join(out)


def convert_latex_expr(expr: str, auto_frac: bool = True) -> str:
    """将完整 LaTeX 数学表达式编译为内部排版标记。"""
    s = expr.strip().replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")
    s, env_compiled = _compile_structured_envs(s, auto_frac=auto_frac)

    for wrapper in (r"\mathrm", r"\text", r"\mathbf", r"\boldsymbol", r"\operatorname", r"\mathbb"):
        while wrapper + "{" in s:
            idx = s.find(wrapper + "{")
            inner, end_j = _read_braced_from(s, idx + len(wrapper))
            s = s[:idx] + inner + s[end_j:]
    s = re.sub(r"\\(?:mathrm|text|mathbf|boldsymbol)\s+", "", s)
    s = re.sub(r"\\(ddot|dot|bar|vec|hat)\s*([A-Za-z]|\\[A-Za-z]+)", r"\\\1{\2}", s)

    for cmd in sorted(LATEX_SYMBOLS.keys(), key=len, reverse=True):
        if cmd[1:].isalpha():
            s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", LATEX_SYMBOLS[cmd], s)
        else:
            s = s.replace(cmd, LATEX_SYMBOLS[cmd])

    s = s.replace("^{°}", "°").replace("^°", "°")
    s = re.sub(r"_([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ∞])", r"_{\1}", s)
    s = re.sub(r"\^([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ∞′])", r"^{\1}", s)

    s = _compile_bigops(s)
    s = _compile_left_right_delims(s)

    s = re.sub(r"(?<=[\{\(=,^_])-|^-", "−", s)
    s = re.sub(r"(?<![\{\(=,^_])\s*-\s*", " − ", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()

    for slot in range(len(env_compiled) - 1, -1, -1):
        s = s.replace(f"\x01E{slot}\x01", env_compiled[slot])

    return convert_math_slashes_to_frac(s) if auto_frac else s


def convert_markdown_inline(text: str, auto_frac: bool = True) -> str:
    """编译行内 Markdown 语法与 $...$ 公式，同时保留 [red]/[blue]/[u] 等局部样式标签。"""
    s = text.strip()
    s = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = s.replace("`", "").replace(r"\|", "|")
    s = re.sub(r"<br\s*/?>", "；", s, flags=re.IGNORECASE)
    s = re.sub(r"\$([^$\n]+?)\$", lambda m: convert_latex_expr(m.group(1), auto_frac=auto_frac), s)
    return s.replace(r"\$", "$")


def _split_block_equations(math_raw: str) -> List[str]:
    unwrapped = re.sub(r"\\begin\{aligned\*?\}|\\end\{aligned\*?\}", "", math_raw)
    unwrapped = re.sub(r"\\begin\{align\*?\}|\\end\{align\*?\}", "", unwrapped)
    lines = _split_top_level(unwrapped, r"\\")
    results: List[str] = []
    for ln in lines:
        cleaned = ln.strip().rstrip(",，.")
        if not cleaned:
            continue
        if not re.search(r"\\begin\{(?:cases|[bpvB]?matrix)\}", cleaned):
            cleaned = cleaned.replace("&", "")
        results.append(cleaned)
    return results


def parse_markdown_to_blocks(
    md_text: str, asset_dir: str = "", auto_frac: bool = True
) -> List[Block]:
    """将完整 Markdown/纯文本解析为带稳定 block_id 与源码行号的渲染块序列。"""
    normalized = preprocess_ai_markdown(md_text)
    blocks: List[Block] = []
    lines = normalized.splitlines()
    i, n = 0, len(lines)
    next_bid = 0

    def add_block(blk: Block):
        nonlocal next_bid
        if blk.kind != "gap":
            blk.block_id = next_bid
            next_bid += 1
        blocks.append(blk)

    while i < n:
        start_ln = i + 1
        raw = lines[i].rstrip()
        s = raw.strip()
        if not s:
            add_block(Block(kind="gap", src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        if s == "---" or s == "***":
            i += 1
            continue
        if s.startswith("# "):
            add_block(Block(kind="h1", text=convert_markdown_inline(s[2:], auto_frac=auto_frac), src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        if s.startswith("## "):
            add_block(Block(kind="h1", text=convert_markdown_inline(s[3:], auto_frac=auto_frac), src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        if s.startswith("### "):
            add_block(Block(kind="h2", text=convert_markdown_inline(s[4:], auto_frac=auto_frac), src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        if s.startswith("#### "):
            add_block(Block(kind="h2", text=convert_markdown_inline(s[5:], auto_frac=auto_frac), src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        if s.startswith("$$"):
            if s.endswith("$$") and len(s) > 4:
                math_raw = s[2:-2].strip()
                end_ln = start_ln
                i += 1
            else:
                buf = [s[2:].strip()] if len(s) > 2 else []
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    buf.append(lines[i].strip())
                    i += 1
                if i < n:
                    tail = lines[i].strip()[:-2].strip()
                    if tail:
                        buf.append(tail)
                    i += 1
                end_ln = i
                math_raw = "\n".join(buf)
            for ep in _split_block_equations(math_raw):
                add_block(Block(kind="eq", text=convert_latex_expr(ep, auto_frac=auto_frac), src_start_line=start_ln, src_end_line=end_ln))
            continue
        if s.startswith("|") and s.endswith("|"):
            rows: List[List[str]] = []
            while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", lines[i].strip()[1:-1])]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                    rows.append([convert_markdown_inline(c, auto_frac=auto_frac) for c in cells])
                i += 1
            if rows:
                add_block(Block(kind="table", rows=rows, src_start_line=start_ln, src_end_line=i))
            continue
        m_img = re.match(r"!\[[^\]]*\]\(([^)]+)\)", s)
        if m_img:
            img_ref = m_img.group(1).strip().strip('"').strip("'")
            low_ref = img_ref.lower()
            img_full = img_ref if os.path.isabs(img_ref) else os.path.join(asset_dir, img_ref)
            if low_ref.endswith(".svg"):
                add_block(Block(kind="svg", svg_path=img_full, src_start_line=start_ln, src_end_line=start_ln))
                i += 1
                continue
            if low_ref.endswith(BITMAP_EXTS):
                add_block(Block(kind="image", image_path=img_full, src_start_line=start_ln, src_end_line=start_ln))
                i += 1
                continue
        if s.startswith("> "):
            add_block(Block(kind="p", text=convert_markdown_inline(s[2:], auto_frac=auto_frac), indent_level=0, src_start_line=start_ln, src_end_line=start_ln))
            i += 1
            continue
        m_ul = re.match(r"^(\s*)[-*]\s+(.*)$", raw)
        if m_ul:
            add_block(
                Block(
                    kind="p",
                    text="• " + convert_markdown_inline(m_ul.group(2), auto_frac=auto_frac),
                    indent_level=1 if len(m_ul.group(1)) >= 2 else 0,
                    src_start_line=start_ln,
                    src_end_line=start_ln,
                )
            )
            i += 1
            continue
        lead = 1 if (len(raw) - len(raw.lstrip(" "))) >= 2 else 0
        add_block(Block(kind="p", text=convert_markdown_inline(s, auto_frac=auto_frac), indent_level=lead, src_start_line=start_ln, src_end_line=start_ln))
        i += 1
    return blocks


def split_markdown_by_h2(raw_text: str, default_stem: str) -> List[Tuple[str, str]]:
    """按二级标题（## ）拆分为多份独立题目文档。"""
    docs: List[Tuple[str, str]] = []
    cur_title: Optional[str] = None
    cur_lines: List[str] = []
    idx = 0
    for ln in raw_text.splitlines():
        if ln.startswith("## "):
            if cur_title is not None:
                idx += 1
                safe = re.sub(r"[\\/:*?\"<>|$\s]+", "", cur_title)[:28]
                docs.append((f"{idx:02d}-{safe}", f"## {cur_title}\n\n" + "\n".join(cur_lines)))
            cur_title, cur_lines = ln[3:].strip(), []
        elif cur_title is not None:
            cur_lines.append(ln)
    if cur_title is not None:
        idx += 1
        safe = re.sub(r"[\\/:*?\"<>|$\s]+", "", cur_title)[:28]
        docs.append((f"{idx:02d}-{safe}", f"## {cur_title}\n\n" + "\n".join(cur_lines)))
    if not docs:
        docs = [(default_stem, raw_text)]
    return docs
