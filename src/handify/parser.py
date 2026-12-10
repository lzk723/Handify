# -*- coding: utf-8 -*-
"""Markdown + LaTeX 编译器与 Token / Block 语义解析器。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class Token:
    kind: str  # 'char', 'space', 'sub', 'sup', 'frac', 'sqrt', 'accent'
    text: str = ""
    accent: str = ""  # 'dot', 'ddot', 'bar', 'vec', 'hat'
    scale: float = 1.0
    children: Optional[List["Token"]] = None
    num: Optional[List["Token"]] = None
    den: Optional[List["Token"]] = None


@dataclass
class Block:
    kind: str  # 'h1', 'h2', 'p', 'eq', 'table', 'svg', 'gap'
    text: str = ""
    indent_level: int = 0
    rows: Optional[List[List[str]]] = None
    svg_path: str = ""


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
    r"\cos": "cos", r"\sin": "sin", r"\tan": "tan", r"\cot": "cot",
    r"\arcsin": "arcsin", r"\arccos": "arccos", r"\arctan": "arctan",
    r"\max": "max", r"\min": "min", r"\lim": "lim", r"\ln": "ln",
    r"\lg": "lg", r"\log": "log", r"\exp": "exp",
    r"\qquad": "　", r"\quad": " ", r"\,": " ", r"\;": " ", r"\:": " ", r"\ ": " ", r"\!": "", r"\%": "%",
    r"\left": "", r"\right": "",
}


def preprocess_ai_markdown(md_text: str) -> str:
    """兼容常见大模型输出的 LaTeX 定界符：将 \\[...\\] 转为 $$...$$，\\(...\\) 转为 $...$。"""
    text = md_text.replace("\r\n", "\n").replace("\r", "\n")

    # 块级公式 \[ ... \]
    def _block_repl(m: re.Match) -> str:
        inner = m.group(1).strip()
        return f"\n$$\n{inner}\n$$\n"

    text = re.sub(r"\\\[(.*?)\\\]", _block_repl, text, flags=re.DOTALL)
    # 行内公式 \( ... \)
    text = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m.group(1).strip()}$", text)
    return text


def parse_inline(line: str, scale: float = 1.0) -> List[Token]:
    """解析行内标记：_{...}, ^{...}, \\frac{...}{...}, \\sqrt{...}, \\dot/\\ddot/\\bar/\\vec/\\hat{...}。"""
    tokens: List[Token] = []
    i, n = 0, len(line)

    def read_braced(idx: int) -> Tuple[str, int]:
        if idx >= n or line[idx] != "{":
            return "", idx
        depth, start, j = 0, idx + 1, idx
        while j < n:
            if line[j] == "{":
                depth += 1
            elif line[j] == "}":
                depth -= 1
                if depth == 0:
                    return line[start:j], j + 1
            j += 1
        return line[start:], n

    while i < n:
        if line.startswith(r"\frac{", i):
            num_s, nxt = read_braced(i + 5)
            den_s, nxt = read_braced(nxt)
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
            inner_s, nxt = read_braced(i + 5)
            tokens.append(
                Token(kind="sqrt", scale=scale, children=parse_inline(inner_s, scale * 0.96))
            )
            i = nxt
            continue

        matched_acc = False
        for acc_name in ("ddot", "dot", "bar", "vec", "hat"):
            prefix = f"\\{acc_name}{{"
            if line.startswith(prefix, i):
                inner_s, nxt = read_braced(i + len(prefix) - 1)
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
            sub_s, nxt = read_braced(i + 1)
            tokens.append(Token(kind="sub", scale=scale * 0.62, children=parse_inline(sub_s, scale * 0.62)))
            i = nxt
            continue

        if line.startswith("^{", i):
            sup_s, nxt = read_braced(i + 1)
            tokens.append(Token(kind="sup", scale=scale * 0.62, children=parse_inline(sup_s, scale * 0.62)))
            i = nxt
            continue

        ch = line[i]
        tokens.append(Token(kind="space" if ch == " " else "char", text=ch, scale=scale))
        i += 1
    return tokens


def convert_math_slashes_to_frac(expr: str) -> str:
    """将数学斜杠分数 A/B 自动转为竖式 \\frac{A}{B}，同时保护物理单位、指数与文字选项斜杠。"""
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

    out, i, n = [], 0, len(s)
    while i < n:
        if s.startswith("^{", i):
            depth, j = 1, i + 2
            while j < n and depth > 0:
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                j += 1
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


def convert_latex_expr(expr: str, auto_frac: bool = True) -> str:
    """将常见 LaTeX 数学表达式编译为内部排版标记字符串。"""
    s = expr.strip().replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")
    for wrapper in (r"\mathrm", r"\text", r"\mathbf", r"\boldsymbol", r"\operatorname"):
        while wrapper + "{" in s:
            idx = s.find(wrapper + "{")
            start, depth, j = idx + len(wrapper) + 1, 1, idx + len(wrapper) + 1
            while j < len(s) and depth > 0:
                depth += 1 if s[j] == "{" else -1 if s[j] == "}" else 0
                j += 1
            s = s[:idx] + s[start : j - 1] + s[j:]
    s = re.sub(r"\\(?:mathrm|text|mathbf|boldsymbol)\s+", "", s)
    s = re.sub(r"\\(ddot|dot|bar|vec|hat)\s*([A-Za-z]|\\[A-Za-z]+)", r"\\\1{\2}", s)
    for cmd in sorted(LATEX_SYMBOLS.keys(), key=len, reverse=True):
        if cmd[1:].isalpha():
            s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", LATEX_SYMBOLS[cmd], s)
        else:
            s = s.replace(cmd, LATEX_SYMBOLS[cmd])
    s = s.replace("^{°}", "°").replace("^°", "°")
    s = re.sub(r"_([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ])", r"_{\1}", s)
    s = re.sub(r"\^([A-Za-z0-9αβγδεζηθλμπρσφχψωΔΩ′])", r"^{\1}", s)
    s = re.sub(r"(?<=[\{\(=,^_])-|^-", "−", s)
    s = re.sub(r"(?<![\{\(=,^_])\s*-\s*", " − ", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()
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


def parse_markdown_to_blocks(
    md_text: str, asset_dir: str = "", auto_frac: bool = True
) -> List[Block]:
    """将完整 Markdown/纯文本解析为渲染块序列。"""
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
            math_raw = re.sub(r"\\begin\{aligned\}|\\end\{aligned\}", "", math_raw).replace("&", "")
            for ep in [p.strip().rstrip(",，.") for p in re.split(r"\\\\", math_raw) if p.strip()]:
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
        if m_img and m_img.group(1).lower().endswith(".svg"):
            svg_ref = m_img.group(1)
            svg_full = svg_ref if os.path.isabs(svg_ref) else os.path.join(asset_dir, svg_ref)
            blocks.append(Block(kind="svg", svg_path=svg_full))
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
