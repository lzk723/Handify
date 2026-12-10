# -*- coding: utf-8 -*-
"""Markdown + 复杂理工科 LaTeX 编译器与 Token / Block 语义解析器。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

BITMAP_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


@dataclass
class Token:
    kind: str  # 'char', 'space', 'sub', 'sup', 'frac', 'sqrt', 'accent', 'bigop', 'delim', 'cases', 'matrix'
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


@dataclass
class Block:
    kind: str  # 'h1', 'h2', 'p', 'eq', 'table', 'svg', 'image', 'gap'
    text: str = ""
    indent_level: int = 0
    rows: Optional[List[List[str]]] = None
    svg_path: str = ""
    image_path: str = ""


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


def parse_inline(line: str, scale: float = 1.0) -> List[Token]:
    """解析行内结构化排版标记（上下标、分式、根号、顶标、大型算子、自适应括号、方程组与矩阵）。"""
    tokens: List[Token] = []
    i, n = 0, len(line)

    while i < n:
        if line.startswith(r"\hcases{", i):
            nrows_s, nxt = _read_braced_from(line, i + 7)
            nrows = int(nrows_s) if nrows_s.isdigit() else 0
            c_rows: List[Tuple[List[Token], List[Token]]] = []
            for _ in range(nrows):
                left_s, nxt = _read_braced_from(line, nxt)
                right_s, nxt = _read_braced_from(line, nxt)
                c_rows.append(
                    (
                        parse_inline(left_s, scale * 0.90),
                        parse_inline(right_s, scale * 0.88) if right_s else [],
                    )
                )
            tokens.append(Token(kind="cases", scale=scale, cases_rows=c_rows))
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
                    row_cells.append(parse_inline(cell_s, scale * 0.88))
                m_rows.append(row_cells)
            tokens.append(Token(kind="matrix", scale=scale, matrix_bracket=btype or "b", matrix_rows=m_rows))
            i = nxt
            continue

        if line.startswith(r"\hdelim{", i):
            ld, nxt = _read_braced_from(line, i + 7)
            rd, nxt = _read_braced_from(line, nxt)
            inner_s, nxt = _read_braced_from(line, nxt)
            tokens.append(
                Token(
                    kind="delim",
                    scale=scale,
                    left_delim=ld,
                    right_delim=rd,
                    children=parse_inline(inner_s, scale),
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
                    kind="bigop",
                    text=op_s,
                    scale=scale,
                    lower=parse_inline(low_s, scale * 0.62) if low_s else [],
                    upper=parse_inline(up_s, scale * 0.62) if up_s else [],
                )
            )
            i = nxt
            continue

        if line.startswith(r"\frac{", i):
            num_s, nxt = _read_braced_from(line, i + 5)
            den_s, nxt = _read_braced_from(line, nxt)
            tokens.append(
                Token(
                    kind="frac",
                    scale=scale,
                    num=parse_inline(num_s, scale * 0.78),
                    den=parse_inline(den_s, scale * 0.78),
                )
            )
            i = nxt
            continue

        if line.startswith(r"\sqrt{", i):
            inner_s, nxt = _read_braced_from(line, i + 5)
            tokens.append(
                Token(kind="sqrt", scale=scale, children=parse_inline(inner_s, scale * 0.96))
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
                        kind="accent",
                        accent=acc_name,
                        scale=scale,
                        children=parse_inline(inner_s, scale),
                    )
                )
                i = nxt
                matched_acc = True
                break
        if matched_acc:
            continue

        if line.startswith("_{", i):
            sub_s, nxt = _read_braced_from(line, i + 1)
            tokens.append(Token(kind="sub", scale=scale * 0.62, children=parse_inline(sub_s, scale * 0.62)))
            i = nxt
            continue

        if line.startswith("^{", i):
            sup_s, nxt = _read_braced_from(line, i + 1)
            tokens.append(Token(kind="sup", scale=scale * 0.62, children=parse_inline(sup_s, scale * 0.62)))
            i = nxt
            continue

        ch = line[i]
        tokens.append(Token(kind="space" if ch == " " else "char", text=ch, scale=scale))
        i += 1
    return tokens


def convert_math_slashes_to_frac(expr: str) -> str:
    """将数学斜杠分数 A/B 自动转为竖式 \\frac{A}{B}，同时保护物理单位、指数、内部宏与文字选项斜杠。"""
    if "/" not in expr:
        return expr
    protected: List[str] = []
    unit_pat = re.compile(
        r"(?:\[/?(?:h1|h2|eq|table|svg)\]|"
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

    # 保护内部结构化宏及指数块，避免外层斜杠扫描破坏嵌套环境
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
    """在环境深度和花括号深度均为 0 时按 sep 拆分（避免切坏嵌套矩阵/方程组）。"""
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
    """提取并递归编译 \\begin{cases} 与 \\begin{*matrix} 环境，返回 (带占位符文本, 编译结果列表)。"""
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
    """将配对的 \\left( ... \\right) 等自适应括号编译为 \\hdelim{L}{R}{inner}。"""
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

    # 由内向外配对替换，天然支持多层嵌套 \left ... \right
    for _ in range(20):
        # 寻找最右侧的 \left（最内层）
        l_idx = s.rfind(r"\left")
        if l_idx == -1:
            break
        # 确认不是 \leftarrow 等其他命令
        after_l = l_idx + 5
        if after_l < len(s) and s[after_l].isalpha():
            break
        ld, content_start = read_delim(s, after_l)
        r_idx = s.find(r"\right", content_start)
        if r_idx == -1:
            # 找不到配对 \right，剥离孤立 \left
            s = s[:l_idx] + ("" if ld == "." else ld) + s[content_start:]
            continue
        rd, after_r = read_delim(s, r_idx + 6)
        inner = s[content_start:r_idx].strip()
        s = s[:l_idx] + f"\\hdelim{{{ld}}}{{{rd}}}{{{inner}}}" + s[after_r:]

    s = s.replace(r"\left", "").replace(r"\right", "")
    return s


def _compile_bigops(s: str) -> str:
    """将带上下限的 ∫ / ∬ / ∮ / ∑ / ∏ / lim 编译为 \\hbigop{OP}{LOWER}{UPPER}。"""
    ops = ("lim", "∬", "∮", "∫", "∑", "∏")
    out: List[str] = []
    i, n = 0, len(s)
    while i < n:
        matched_op = None
        for op in ops:
            if s.startswith(op, i):
                # 避免把单词里的 lim 误匹配（如 limit）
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
    """将完整 LaTeX 数学表达式（含矩阵、方程组、积分上下限、自适应括号）编译为内部排版标记。"""
    s = expr.strip().replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")

    # 1. 先提取并递归编译 cases / *matrix 环境
    s, env_compiled = _compile_structured_envs(s, auto_frac=auto_frac)

    # 2. 剥离字体/文本包装命令
    for wrapper in (r"\mathrm", r"\text", r"\mathbf", r"\boldsymbol", r"\operatorname", r"\mathbb"):
        while wrapper + "{" in s:
            idx = s.find(wrapper + "{")
            inner, end_j = _read_braced_from(s, idx + len(wrapper))
            s = s[:idx] + inner + s[end_j:]
    s = re.sub(r"\\(?:mathrm|text|mathbf|boldsymbol)\s+", "", s)
    s = re.sub(r"\\(ddot|dot|bar|vec|hat)\s*([A-Za-z]|\\[A-Za-z]+)", r"\\\1{\2}", s)

    # 3. 保留 \left/\right 供下一步处理，先编译常见符号
    for cmd in sorted(LATEX_SYMBOLS.keys(), key=len, reverse=True):
        if cmd[1:].isalpha():
            s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", LATEX_SYMBOLS[cmd], s)
        else:
            s = s.replace(cmd, LATEX_SYMBOLS[cmd])

    # 4. 归一化单字符上下标为花括号形式
    s = s.replace("^{°}", "°").replace("^°", "°")
    s = re.sub(r"_([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ∞])", r"_{\1}", s)
    s = re.sub(r"\^([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ∞′])", r"^{\1}", s)

    # 5. 编译积分/求和/极限上下限与自适应括号
    s = _compile_bigops(s)
    s = _compile_left_right_delims(s)

    # 6. 减号排版规范
    s = re.sub(r"(?<=[\{\(=,^_])-|^-", "−", s)
    s = re.sub(r"(?<![\{\(=,^_])\s*-\s*", " − ", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()

    # 7. 回填递归编译好的结构化环境
    for slot in range(len(env_compiled) - 1, -1, -1):
        s = s.replace(f"\x01E{slot}\x01", env_compiled[slot])

    return convert_math_slashes_to_frac(s) if auto_frac else s


def convert_markdown_inline(text: str, auto_frac: bool = True) -> str:
    """编译行内 Markdown 语法与 $...$ 公式。"""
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
    """拆分 $$...$$ 中的多行对齐公式，同时保护内部 cases/matrix 环境的 \\\\ 不被切开。"""
    unwrapped = re.sub(r"\\begin\{aligned\*?\}|\\end\{aligned\*?\}", "", math_raw)
    unwrapped = re.sub(r"\\begin\{align\*?\}|\\end\{align\*?\}", "", unwrapped)
    lines = _split_top_level(unwrapped, r"\\")
    results: List[str] = []
    for ln in lines:
        cleaned = ln.strip().rstrip(",，.")
        if not cleaned:
            continue
        # 仅当该行不含 cases/matrix 环境时去掉对齐用的 &
        if not re.search(r"\\begin\{(?:cases|[bpvB]?matrix)\}", cleaned):
            cleaned = cleaned.replace("&", "")
        results.append(cleaned)
    return results


def parse_markdown_to_blocks(
    md_text: str, asset_dir: str = "", auto_frac: bool = True
) -> List[Block]:
    """将完整 Markdown/纯文本解析为渲染块序列（含公式、表格、SVG 与位图插图）。"""
    normalized = preprocess_ai_markdown(md_text)
    blocks: List[Block] = []
    lines = normalized.splitlines()
    i, n = 0, len(lines)

    while i < n:
        raw = lines[i].rstrip()
        s = raw.strip()
        if not s:
            blocks.append(Block(kind="gap"))
            i += 1
            continue
        if s == "---" or s == "***":
            i += 1
            continue
        if s.startswith("# "):
            blocks.append(Block(kind="h1", text=convert_markdown_inline(s[2:], auto_frac=auto_frac)))
            i += 1
            continue
        if s.startswith("## "):
            blocks.append(Block(kind="h1", text=convert_markdown_inline(s[3:], auto_frac=auto_frac)))
            i += 1
            continue
        if s.startswith("### "):
            blocks.append(Block(kind="h2", text=convert_markdown_inline(s[4:], auto_frac=auto_frac)))
            i += 1
            continue
        if s.startswith("#### "):
            blocks.append(Block(kind="h2", text=convert_markdown_inline(s[5:], auto_frac=auto_frac)))
            i += 1
            continue
        if s.startswith("$$"):
            if s.endswith("$$") and len(s) > 4:
                math_raw = s[2:-2].strip()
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
                math_raw = "\n".join(buf)
            for ep in _split_block_equations(math_raw):
                blocks.append(Block(kind="eq", text=convert_latex_expr(ep, auto_frac=auto_frac)))
            continue
        if s.startswith("|") and s.endswith("|"):
            rows: List[List[str]] = []
            while i < n and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", lines[i].strip()[1:-1])]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                    rows.append([convert_markdown_inline(c, auto_frac=auto_frac) for c in cells])
                i += 1
            if rows:
                blocks.append(Block(kind="table", rows=rows))
            continue
        m_img = re.match(r"!\[[^\]]*\]\(([^)]+)\)", s)
        if m_img:
            img_ref = m_img.group(1).strip().strip('"').strip("'")
            low_ref = img_ref.lower()
            img_full = img_ref if os.path.isabs(img_ref) else os.path.join(asset_dir, img_ref)
            if low_ref.endswith(".svg"):
                blocks.append(Block(kind="svg", svg_path=img_full))
                i += 1
                continue
            if low_ref.endswith(BITMAP_EXTS):
                blocks.append(Block(kind="image", image_path=img_full))
                i += 1
                continue
        if s.startswith("> "):
            blocks.append(Block(kind="p", text=convert_markdown_inline(s[2:], auto_frac=auto_frac), indent_level=0))
            i += 1
            continue
        m_ul = re.match(r"^(\s*)[-*]\s+(.*)$", raw)
        if m_ul:
            blocks.append(
                Block(
                    kind="p",
                    text="• " + convert_markdown_inline(m_ul.group(2), auto_frac=auto_frac),
                    indent_level=1 if len(m_ul.group(1)) >= 2 else 0,
                )
            )
            i += 1
            continue
        lead = 1 if (len(raw) - len(raw.lstrip(" "))) >= 2 else 0
        blocks.append(Block(kind="p", text=convert_markdown_inline(s, auto_frac=auto_frac), indent_level=lead))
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
