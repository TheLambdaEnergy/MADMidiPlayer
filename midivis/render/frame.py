"""离屏出图：把某一时刻渲染成 PIL 图像，以及多帧拼成一张接触表。

「按时间取一帧」是纯函数，所以同一个渲染器既能实时播放，也能按固定步长离线
导出序列（后期补帧用），两者画面完全一致。
"""

from __future__ import annotations

import os
from typing import Sequence

from PIL import Image

from ..theme import DEFAULT_THEME, Theme
from .canvas import PilCanvas
from .layout import stage_layout, ui_scale
from .scenes import StageViews, draw_stage, sample_times

Size = tuple[int, int]


def render_canvas(views: StageViews, t: float, size: Size | None = None,
                  theme: Theme | None = None,
                  countdown: float | None = None) -> PilCanvas:
    theme = theme or DEFAULT_THEME
    target = tuple(size) if size else views.size
    layout = views.layout if target == views.size else stage_layout(*target)
    canvas = PilCanvas(target[0], target[1], theme.bg,
                       scale=ui_scale(target[0], target[1]))
    draw_stage(canvas, views, t, theme, layout, countdown)
    return canvas


def render_frame(views: StageViews, t: float, *, size: Size | None = None,
                 theme: Theme | None = None,
                 countdown: float | None = None) -> Image.Image:
    return render_canvas(views, t, size, theme, countdown).image


def _ensure_parent(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def render_to_file(views: StageViews, t: float, path: str, *,
                   size: Size | None = None, theme: Theme | None = None) -> str:
    _ensure_parent(path)
    render_frame(views, t, size=size, theme=theme).save(path)
    return path


def contact_sheet(
    views: StageViews,
    path: str,
    *,
    shots: int = 6,
    size: Size = (1280, 720),
    tile: Size = (640, 360),
    cols: int = 2,
    theme: Theme | None = None,
    times: Sequence[float] | None = None,
) -> str:
    """把若干时刻的画面缩略拼成一张图，便于一眼看出整体观感。"""
    moments = list(times) if times is not None else sample_times(views, shots)
    thumb_w, thumb_h = tile
    rows = (len(moments) + cols - 1) // cols
    gap = 8
    sheet = Image.new("RGB", (cols * thumb_w + (cols + 1) * gap,
                              rows * thumb_h + (rows + 1) * gap),
                      theme.bg if theme else DEFAULT_THEME.bg)

    for index, moment in enumerate(moments):
        frame = render_frame(views, moment, size=size, theme=theme)
        frame = frame.resize((thumb_w, thumb_h), Image.LANCZOS)
        row, column = divmod(index, cols)
        sheet.paste(frame, (gap + column * (thumb_w + gap),
                            gap + row * (thumb_h + gap)))

    _ensure_parent(path)
    sheet.save(path)
    return path


def export_sequence(
    views: StageViews,
    directory: str,
    *,
    fps: float = 60.0,
    start: float = 0.0,
    end: float | None = None,
    size: Size | None = None,
    theme: Theme | None = None,
    limit: int | None = None,
) -> list[str]:
    """按固定帧率导出 PNG 序列（不做实时播放，时间轴完全确定）。"""
    stop = views.duration if end is None else end
    os.makedirs(directory, exist_ok=True)
    written: list[str] = []
    step = 1.0 / fps
    index = 0
    t = start
    while t <= stop:
        if limit is not None and index >= limit:
            break
        path = os.path.join(directory, f"frame_{index:05d}.png")
        render_frame(views, t, size=size, theme=theme).save(path)
        written.append(path)
        index += 1
        t = start + index * step
    return written
