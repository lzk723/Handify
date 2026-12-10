# -*- coding: utf-8 -*-
"""字库加载、TrueType cmap 精确覆盖率检测与字体扫描管理。"""

from __future__ import annotations

import os
import struct
from typing import Dict, List, Tuple

from PIL import ImageFont

from .config import FONT_DIR, FONT_LABELS, FONT_PRESETS

_CMAP_CACHE: Dict[str, set[int]] = {}
_FONT_MANAGER_CACHE: Dict[Tuple[str, str], "FontManager"] = {}


def load_cmap_chars(ttf_path: str) -> set[int]:
    """解析 TrueType cmap 表（Format 4 / 12），精确检测字符覆盖率。"""
    abs_path = os.path.abspath(ttf_path)
    if abs_path in _CMAP_CACHE:
        return _CMAP_CACHE[abs_path]

    with open(abs_path, "rb") as f:
        data = f.read()

    num_tables = struct.unpack(">H", data[4:6])[0]
    cmap_off = None
    for i in range(num_tables):
        tag, _, off, _ = struct.unpack(">4sIII", data[12 + i * 16 : 28 + i * 16])
        if tag == b"cmap":
            cmap_off = off
            break
    if cmap_off is None:
        _CMAP_CACHE[abs_path] = set()
        return set()

    num_sub = struct.unpack(">H", data[cmap_off + 2 : cmap_off + 4])[0]
    chars: set[int] = set()
    for i in range(num_sub):
        _, _, sub_off = struct.unpack(
            ">HHI", data[cmap_off + 4 + i * 8 : cmap_off + 12 + i * 8]
        )
        off = cmap_off + sub_off
        fmt = struct.unpack(">H", data[off : off + 2])[0]
        if fmt == 4:
            seg_count = struct.unpack(">H", data[off + 6 : off + 8])[0] // 2
            end_codes = struct.unpack(
                f">{seg_count}H", data[off + 14 : off + 14 + seg_count * 2]
            )
            start_codes = struct.unpack(
                f">{seg_count}H",
                data[off + 16 + seg_count * 2 : off + 16 + seg_count * 4],
            )
            for s, e in zip(start_codes, end_codes):
                if s <= e and s != 0xFFFF:
                    chars.update(range(s, e + 1))
        elif fmt == 12:
            n_groups = struct.unpack(">I", data[off + 12 : off + 16])[0]
            for g in range(n_groups):
                s, e, _ = struct.unpack(
                    ">III", data[off + 16 + g * 12 : off + 28 + g * 12]
                )
                chars.update(range(s, e + 1))

    _CMAP_CACHE[abs_path] = chars
    return chars


class FontManager:
    """主字库 + 二级手写兜底 + 三级全字符集兜底管理器，按字符自动无感降级。"""

    def __init__(self, primary_path: str, fallback_path: str):
        self.primary_path = os.path.abspath(primary_path)
        self.fallback_path = os.path.abspath(fallback_path)
        # 若主字库不是 yozai 且 fallback 是 wenkai，则插入 yozai 作为二级手写兜底，减少缺字突兀感
        yozai_p = os.path.abspath(FONT_PRESETS["yozai"])
        self.mid_fallback_path = (
            yozai_p
            if (os.path.exists(yozai_p) and yozai_p != self.primary_path and yozai_p != self.fallback_path)
            else ""
        )
        self.primary_cmap = load_cmap_chars(self.primary_path)
        self.mid_cmap = load_cmap_chars(self.mid_fallback_path) if self.mid_fallback_path else set()
        self.fallback_cmap = load_cmap_chars(self.fallback_path)
        self._cache: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}

    def has_char(self, ch: str) -> bool:
        code = ord(ch)
        return (code in self.primary_cmap) or (code in self.mid_cmap) or (code in self.fallback_cmap)

    def get_font(self, ch: str, size: int) -> Tuple[ImageFont.FreeTypeFont, bool]:
        code = ord(ch)
        if code in self.primary_cmap:
            path = self.primary_path
            is_primary = True
            scale_f = 0.94
        elif self.mid_fallback_path and code in self.mid_cmap:
            path = self.mid_fallback_path
            is_primary = False
            scale_f = 0.88
        else:
            path = self.fallback_path
            is_primary = False
            scale_f = 0.88
        eff_size = max(12, int(round(size * scale_f)))
        key = (path, eff_size)
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(path, eff_size)
        return self._cache[key], is_primary


def get_font_manager(primary_path: str, fallback_path: str) -> FontManager:
    """按路径缓存 FontManager，避免 Web 每次预览重复解析数十 MB 字体。"""
    key = (os.path.abspath(primary_path), os.path.abspath(fallback_path))
    if key not in _FONT_MANAGER_CACHE:
        _FONT_MANAGER_CACHE[key] = FontManager(primary_path, fallback_path)
    return _FONT_MANAGER_CACHE[key]


def list_available_fonts() -> List[Dict[str, str]]:
    """列出内置预设字体及 assets/fonts/ 中用户新增的自定义 TTF/OTF 字体。"""
    items: List[Dict[str, str]] = []
    seen_paths: set[str] = set()

    for key, path in FONT_PRESETS.items():
        if os.path.exists(path):
            abs_p = os.path.abspath(path)
            seen_paths.add(abs_p)
            items.append(
                {
                    "id": key,
                    "label": FONT_LABELS.get(key, key),
                    "filename": os.path.basename(path),
                    "builtin": "true",
                }
            )

    if os.path.isdir(FONT_DIR):
        for fname in sorted(os.listdir(FONT_DIR)):
            if not fname.lower().endswith((".ttf", ".otf")):
                continue
            abs_p = os.path.abspath(os.path.join(FONT_DIR, fname))
            if abs_p in seen_paths:
                continue
            stem = os.path.splitext(fname)[0]
            items.append(
                {
                    "id": fname,
                    "label": f"{stem}（自定义字库）",
                    "filename": fname,
                    "builtin": "false",
                }
            )

    return items
