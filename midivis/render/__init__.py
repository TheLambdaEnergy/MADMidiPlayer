"""渲染层：与后端无关的绘图接口 + Pillow 实现 + 场景绘制 + 离屏出图。

README 里解释了「字符为什么不平滑」以及这里的三条对策：按字形分字体、
3 倍超采样再缩回、整段文字缓存。
"""

from .canvas import PilCanvas, clear_text_cache, font_path, measure, split_runs
from .frame import contact_sheet, export_sequence, render_canvas, render_frame, render_to_file
from .layout import Rect, StageLayout, stage_layout
from .scenes import StageViews, build_views, draw_stage

__all__ = [
    "PilCanvas",
    "Rect",
    "StageLayout",
    "StageViews",
    "build_views",
    "clear_text_cache",
    "contact_sheet",
    "draw_stage",
    "export_sequence",
    "font_path",
    "measure",
    "render_canvas",
    "render_frame",
    "render_to_file",
    "split_runs",
    "stage_layout",
]
