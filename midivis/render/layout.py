"""版面：按概念图 sample.png 的固定分区。

    ┌──────────────────────────────────────────────────────────┐
    │ 文件名                       BPM  拍号  调式        ♩      │  顶栏
    ├──────────────────┬───────────────────────────────────────┤
    │                  │  钢琴 1（音名 + 卷帘）                 │
    │     鼓谱          ├───────────────────────────────────────┤
    │                  │  钢琴 2（音名 + 卷帘）                 │
    ├──────────────────┼───────────────────────────────────────┤
    │   杂项（最多 8）  │  和弦（音名 + 卷帘 + 十二平均律圆图）  │
    └──────────────────┴───────────────────────────────────────┘

左列占宽度的约 37.6%，与概念图一致（概念图 479/1248）。左列上下按 2:1 分，
右列三行等高。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..show import SLOT_CHORD, SLOT_DRUM, SLOT_MISC, SLOT_PIANO1, SLOT_PIANO2

MARGIN = 8
GAP = 8
HEADER_HEIGHT = 58
LEFT_RATIO = 0.376
DRUM_RATIO = 0.66


@dataclass(frozen=True, slots=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def inset(self, dx: float, dy: float | None = None) -> "Rect":
        dy = dx if dy is None else dy
        return Rect(self.x + dx, self.y + dy,
                    max(0.0, self.w - 2 * dx), max(0.0, self.h - 2 * dy))

    def box(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.right, self.bottom)


@dataclass(frozen=True)
class StageLayout:
    header: Rect
    drum: Rect
    piano1: Rect
    piano2: Rect
    chord: Rect
    misc: Rect

    def rect_for(self, slot: str) -> Rect:
        return {
            SLOT_DRUM: self.drum,
            SLOT_PIANO1: self.piano1,
            SLOT_PIANO2: self.piano2,
            SLOT_CHORD: self.chord,
            SLOT_MISC: self.misc,
        }[slot]


def header_rect(width: int, height: int) -> Rect:
    return Rect(MARGIN, 0, width - 2 * MARGIN, HEADER_HEIGHT)


def ui_scale(width: int, height: int) -> float:
    """界面缩放：以 1280×720 为设计基准，16:9 下等于 height/720。"""
    if width <= 0 or height <= 0:
        return 1.0
    return min(width / 1280.0, height / 720.0)


def stage_layout(width: int, height: int) -> StageLayout:
    header = header_rect(width, height)
    body_y = HEADER_HEIGHT
    body_h = max(0, height - body_y - MARGIN)

    left_w = round((width - 2 * MARGIN - GAP) * LEFT_RATIO)
    right_x = MARGIN + left_w + GAP
    right_w = max(0, width - MARGIN - right_x)

    drum_h = round((body_h - GAP) * DRUM_RATIO)
    misc_h = max(0, body_h - drum_h - GAP)

    row_h = max(0.0, (body_h - 2 * GAP) / 3)

    return StageLayout(
        header=header,
        drum=Rect(MARGIN, body_y, left_w, drum_h),
        misc=Rect(MARGIN, body_y + drum_h + GAP, left_w, misc_h),
        piano1=Rect(right_x, body_y, right_w, row_h),
        piano2=Rect(right_x, body_y + row_h + GAP, right_w, row_h),
        chord=Rect(right_x, body_y + 2 * (row_h + GAP), right_w, row_h),
    )
