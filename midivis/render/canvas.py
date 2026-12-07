"""Pillow 绘图后端。

针对「字符显示不平滑」做了三件事（这是 P3 修改的重点，见 README）：

1. **按字形分字体**：ASCII 走 OCR-A（`fonts/OCRA.ttf`，公共领域），中日韩走
   等线（DengXian）。一个字符串里两种字形混排时，按字符切成若干段，各自用
   对应字体排版。
2. **超采样再缩回**：文字先在 3 倍尺寸上光栅化，再用 LANCZOS 缩到目标尺寸。
   Pillow 的 `ImageDraw.text` 只有 FreeType 的直接栅格化，小字号下笔画会锯齿；
   3 倍超采样等于自己做一个灰度抗锯齿，视觉上接近「次像素平滑」的效果。
3. **缓存整段文字**：超采样很贵，所以把每一段文字（含字号、颜色）的 RGBA 结果
   缓存起来。画面里的文字高度重复（音名、和弦名、小节号），命中率很高，实测
   缓存后单帧反而比不做超采样更快。
"""

from __future__ import annotations

import os
import sys
from collections import OrderedDict
from math import ceil
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from ..theme import RGB

# --------------------------------------------------------------------------- #
# 字体
# --------------------------------------------------------------------------- #
_WINDIR = os.environ.get("WINDIR", r"C:\Windows")

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _bundled(*names: str) -> tuple[str, ...]:
    """仓库自带字体（``fonts/`` 目录）的候选路径，排在系统字体前面。

    源码运行与 PyInstaller 打包两种情形都认：前者相对仓库根，后者由
    ``--add-data "fonts;fonts"`` 放到 ``sys._MEIPASS`` 下。
    """
    bases = [_ROOT]
    unpacked = getattr(sys, "_MEIPASS", None)
    if unpacked:
        bases.append(unpacked)
    return tuple(os.path.join(base, "fonts", name)
                 for base in bases for name in names)


def _system(*names: str) -> tuple[str, ...]:
    return tuple(os.path.join(_WINDIR, "Fonts", name) for name in names)


#: (字体族, 粗体) → 候选路径。第一个存在的就是它。
#:
#: 本分支（``sarasa-mono``）把 ASCII 与中日韩**统一到 Sarasa Mono SC**：
#: 一款文件同时覆盖 5 万多个码位，拉丁与 CJK 都是等宽（CJK 正好 2 倍），
#: 所以中英混排不会出现宽度/基线不一致，也不会因为缺字回退到别的字体。
_FONT_CANDIDATES: dict[tuple[str, bool], tuple[str, ...]] = {
    ("ascii", False): (
        _bundled("SarasaMonoSC-Regular.ttf")     # OFL 1.1，随仓库分发
        + _bundled("OCRA.ttf")                   # 公共领域，退化兜底
        + _system("OCRAEXT.TTF")
        + _system("consola.ttf")
        + ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",)
    ),
    ("ascii", True): (
        _bundled("SarasaMonoSC-Bold.ttf", "SarasaMonoSC-Regular.ttf")
        + _bundled("OCRABold.ttf", "OCRA.ttf")
        + _system("OCRAEXT.TTF")
        + _system("consolab.ttf")
        + ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",)
    ),
    ("cjk", False): (
        _bundled("SarasaMonoSC-Regular.ttf")
        + _system("Deng.ttf")                    # 等线
        + _system("msyh.ttc")
        + ("/System/Library/Fonts/PingFang.ttc",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    ),
    ("cjk", True): (
        _bundled("SarasaMonoSC-Bold.ttf", "SarasaMonoSC-Regular.ttf")
        + _system("Dengb.ttf")
        + _system("msyhbd.ttc")
        + ("/System/Library/Fonts/PingFang.ttc",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")
    ),
}

_RESOLVED: dict[tuple[str, bool], str | None] = {}
_FONT_CACHE: dict[tuple[int, str, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _resolve(kind: str, bold: bool) -> str | None:
    key = (kind, bold)
    if key in _RESOLVED:
        return _RESOLVED[key]
    for path in _FONT_CANDIDATES.get(key, ()):
        if os.path.exists(path):
            _RESOLVED[key] = path
            return path
    _RESOLVED[key] = None
    return None


def font_path(kind: str, bold: bool) -> str | None:
    return _resolve("cjk" if kind == "cjk" else "ascii", bold)


def load_font(pixel_size: int, kind: str, bold: bool = False):
    """按字形族取字体。OCR A Extended 没有粗体，粗体请求也返回它。"""
    pixel_size = max(6, int(pixel_size))
    key = (pixel_size, kind, bold)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    path = font_path(kind, bold)
    try:
        font = ImageFont.truetype(path, pixel_size) if path else ImageFont.load_default()
    except OSError:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def is_cjk(char: str) -> bool:
    code = ord(char)
    return (
        0x2E80 <= code <= 0x9FFF          # 部首、假名、汉字
        or 0x3000 <= code <= 0x303F       # 中文标点
        or 0xFF00 <= code <= 0xFFEF       # 全角
        or 0x20000 <= code <= 0x2FA1F
    )


def is_ascii_text(char: str) -> bool:
    """只有可打印 ASCII 才交给 OCR A Extended。

    ``·`` ``—`` ``×`` ``°`` 这类拉丁补充标点 OCR A Extended 里没有字形，
    交给它就会画出「豆腐块」。所以非 ASCII（不只是中日韩）一律走等线。
    """
    return 0x20 <= ord(char) <= 0x7E


def split_runs(text: str) -> list[tuple[str, str]]:
    """把字符串切成 [(片段, "ascii"|"cjk")]，相邻同类合并。"""
    runs: list[tuple[str, str]] = []
    for char in text:
        kind = "ascii" if is_ascii_text(char) else "cjk"
        if runs and runs[-1][1] == kind:
            runs[-1] = (runs[-1][0] + char, kind)
        else:
            runs.append((char, kind))
    return runs


# --------------------------------------------------------------------------- #
# 文字光栅化（超采样 + 缓存）
# --------------------------------------------------------------------------- #
SUPERSAMPLE = 3
CACHE_LIMIT = 1024

_GEOMETRY: dict[tuple[str, int, bool], tuple[int, int]] = {}
_TILES: "OrderedDict[tuple[str, int, bool, RGB], Image.Image]" = OrderedDict()


def measure(text: str, size: float, bold: bool = False) -> tuple[int, int]:
    """按超采样比例排版后缩回的像素尺寸。"""
    key = (text, round(size), bold)
    cached = _GEOMETRY.get(key)
    if cached is not None:
        return cached

    scale = SUPERSAMPLE
    ascent = descent = 0
    width = 0.0
    for chunk, kind in split_runs(text):
        font = load_font(round(size * scale), kind, bold)
        asc, desc = font.getmetrics()
        ascent = max(ascent, asc)
        descent = max(descent, desc)
        width += font.getlength(chunk)

    size_px = (max(1, ceil(width / scale)), max(1, ceil((ascent + descent) / scale)))
    if len(_GEOMETRY) > CACHE_LIMIT:
        _GEOMETRY.clear()
    _GEOMETRY[key] = size_px
    return size_px


def _render(text: str, size: float, bold: bool, color: RGB) -> Image.Image:
    scale = SUPERSAMPLE
    ascent = descent = 0
    positioned: list[tuple[str, object, float]] = []
    width = 0.0
    for chunk, kind in split_runs(text):
        font = load_font(round(size * scale), kind, bold)
        asc, desc = font.getmetrics()
        ascent = max(ascent, asc)
        descent = max(descent, desc)
        advance = font.getlength(chunk)
        positioned.append((chunk, font, width))
        width += advance

    canvas = Image.new("L", (max(1, ceil(width)), max(1, ascent + descent)), 0)
    draw = ImageDraw.Draw(canvas)
    for chunk, font, x in positioned:
        draw.text((x, ascent), chunk, font=font, fill=255, anchor="ls")

    target = (max(1, ceil(canvas.width / scale)), max(1, ceil(canvas.height / scale)))
    canvas = canvas.resize(target, Image.LANCZOS)

    tile = Image.new("RGBA", target, color + (0,))
    tile.putalpha(canvas)
    return tile


def text_tile(text: str, size: float, color: RGB, bold: bool = False) -> Image.Image:
    key = (text, round(size), bold, color)
    cached = _TILES.get(key)
    if cached is not None:
        _TILES.move_to_end(key)
        return cached

    tile = _render(text, size, bold, color)
    _TILES[key] = tile
    if len(_TILES) > CACHE_LIMIT:
        _TILES.popitem(last=False)
    return tile


def clear_text_cache() -> None:
    _GEOMETRY.clear()
    _TILES.clear()


# --------------------------------------------------------------------------- #
class PilCanvas:
    """一张离屏画布。画完 ``.image`` 就是完整一帧。

    ``scale`` 是界面缩放：所有字号、线宽、圆角都以「720p 设计单位」给出，
    内部乘以 scale。1920×1080 时 scale = 1.5，文字按 1.5 倍光栅化而不是把
    整帧放大——后者会把好不容易做出来的抗锯齿重新糊掉。
    """

    def __init__(self, width: int, height: int, background: RGB = (0, 0, 0),
                 scale: float = 1.0) -> None:
        self.width = width
        self.height = height
        self.scale = max(0.25, float(scale))
        self.image = Image.new("RGB", (width, height), background)
        self.draw = ImageDraw.Draw(self.image)

    # ------------------------------------------------------------------ #
    def rect(self, box: tuple[float, float, float, float], color: RGB) -> None:
        x0, y0, x1, y1 = box
        if x1 - x0 < 0.5 or y1 - y0 < 0.5:
            return
        self.draw.rectangle([round(x0), round(y0), round(x1) - 1, round(y1) - 1], fill=color)

    def round_rect(
        self,
        box: tuple[float, float, float, float],
        radius: float,
        fill: RGB | None = None,
        outline: RGB | None = None,
        width: int = 1,
    ) -> None:
        x0, y0, x1, y1 = box
        if x1 - x0 < 0.5 or y1 - y0 < 0.5:
            return
        self.draw.rounded_rectangle(
            [round(x0), round(y0), round(x1) - 1, round(y1) - 1],
            radius=max(0, round(min(radius * self.scale, (x1 - x0) / 2, (y1 - y0) / 2))),
            fill=fill,
            outline=outline,
            width=max(1, round(width * self.scale)),
        )

    def line(self, start: tuple[float, float], end: tuple[float, float],
             color: RGB, width: float = 1.0) -> None:
        self.draw.line(
            [round(start[0]), round(start[1]), round(end[0]), round(end[1])],
            fill=color, width=max(1, round(width * self.scale)),
        )

    def hline(self, x0: float, x1: float, y: float, color: RGB, width: float = 1.0) -> None:
        self.line((x0, y), (x1, y), color, width)

    def vline(self, x: float, y0: float, y1: float, color: RGB, width: float = 1.0) -> None:
        self.line((x, y0), (x, y1), color, width)

    def circle(self, center: tuple[float, float], radius: float,
               outline: RGB | None = None, fill: RGB | None = None,
               width: float = 1.0) -> None:
        if radius < 0.5:
            return
        cx, cy = center
        self.draw.ellipse(
            [round(cx - radius), round(cy - radius), round(cx + radius), round(cy + radius)],
            outline=outline, fill=fill, width=max(1, round(width * self.scale)),
        )

    # ------------------------------------------------------------------ #
    def text(
        self,
        position: tuple[float, float],
        content: str,
        size: float,
        color: RGB,
        *,
        anchor: str = "lt",
        bold: bool = False,
    ) -> None:
        if not content:
            return
        tile = text_tile(content, size * self.scale, color, bold)
        x, y = self._anchor(position, tile.width, tile.height, anchor)
        self.image.paste(tile, (round(x), round(y)), tile)

    @staticmethod
    def _anchor(position: tuple[float, float], width: int, height: int,
                anchor: str) -> tuple[float, float]:
        x, y = position
        horizontal, vertical = anchor[0], anchor[1]
        if horizontal == "m":
            x -= width / 2
        elif horizontal == "r":
            x -= width
        if vertical == "m":
            y -= height / 2
        elif vertical == "b":
            y -= height
        return x, y

    def text_width(self, content: str, size: float, bold: bool = False) -> float:
        return float(measure(content, size * self.scale, bold)[0])

    def text_height(self, size: float, bold: bool = False) -> float:
        return float(measure("Ag", size * self.scale, bold)[1])

    def fit_size(self, content: str, max_width: float, size: float,
                 min_size: float = 8.0) -> float:
        """按可用宽度缩字号（返回值仍是设计单位）。"""
        current = size
        while current > min_size and self.text_width(content, current) > max_width:
            current -= 1
        return max(min_size, current)

    # ------------------------------------------------------------------ #
    def paste(self, image: Image.Image, position: tuple[float, float] = (0, 0)) -> None:
        self.image.paste(image, (round(position[0]), round(position[1])))

    def save(self, path: str) -> None:
        self.image.save(path)

    def crop(self, box: Iterable[float]) -> Image.Image:
        return self.image.crop(tuple(round(v) for v in box))
