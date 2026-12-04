"""小节切分。

`design.txt` 第 16 行：钢琴区域「按乐曲的速度和节拍分割整段钢琴，区域内只绘制
三个小节，播完切到下三个小节」。所以需要一张从 tick 到小节、再到「屏」的映射。

拍号中途变化时，按变化点把当前小节截断，新拍号从下一个 tick 重新起算——这
和大多数 DAW 的显示一致。极端情况下（拍号在一个小节正中间变）会产生一个不
完整的小节，`Bar.partial` 会标出来，由界面决定怎么画。
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .model import TimeSignatureMap


@dataclass(frozen=True, slots=True)
class Bar:
    index: int
    start_tick: int
    end_tick: int
    numerator: int
    denominator: int
    partial: bool = False     # 拍号切换造成的不完整小节

    @property
    def length_ticks(self) -> int:
        return self.end_tick - self.start_tick


@dataclass(frozen=True)
class BarGrid:
    ppq: int
    bars: tuple[Bar, ...]

    # 索引缓存，只在 __post_init__ 里赋值；不加注解以免污染 asdict()
    def __post_init__(self) -> None:
        object.__setattr__(self, "_starts", tuple(b.start_tick for b in self.bars))

    @classmethod
    def build(cls, ppq: int, timesigs: TimeSignatureMap, end_tick: int) -> "BarGrid":
        bars: list[Bar] = []
        segments = timesigs.segments

        for i, segment in enumerate(segments):
            start = segment.tick
            stop = segments[i + 1].tick if i + 1 < len(segments) else end_tick
            if stop <= start:
                continue
            length = int(round(segment.numerator * ppq * 4 / segment.denominator))
            if length <= 0:
                continue
            tick = start
            while tick < stop:
                end = min(tick + length, stop)
                bars.append(
                    Bar(
                        index=len(bars),
                        start_tick=tick,
                        end_tick=end,
                        numerator=segment.numerator,
                        denominator=segment.denominator,
                        partial=end - tick < length,
                    )
                )
                tick = end

        return cls(ppq=ppq, bars=tuple(bars))

    # ------------------------------------------------------------------ #
    def __len__(self) -> int:
        return len(self.bars)

    @property
    def partial_count(self) -> int:
        return sum(1 for b in self.bars if b.partial)

    def at_tick(self, tick: float) -> Bar | None:
        """给定 tick 落在哪一小节。超出末尾返回最后一小节。"""
        if not self.bars:
            return None
        position = bisect_right(self._starts, tick) - 1
        if position < 0:
            return self.bars[0]
        return self.bars[position]

    def screen_count(self, bars_per_screen: int) -> int:
        if bars_per_screen <= 0 or not self.bars:
            return 0
        return (len(self.bars) + bars_per_screen - 1) // bars_per_screen

    def screen_of_tick(self, tick: float, bars_per_screen: int) -> int:
        bar = self.at_tick(tick)
        if bar is None:
            return 0
        return bar.index // max(1, bars_per_screen)

    def screen_bars(self, screen: int, bars_per_screen: int) -> tuple[Bar, ...]:
        first = screen * max(1, bars_per_screen)
        return self.bars[first:first + max(1, bars_per_screen)]

    def screen_span(self, screen: int, bars_per_screen: int) -> tuple[int, int]:
        """这一屏覆盖的 tick 区间 [start, end)。"""
        group = self.screen_bars(screen, bars_per_screen)
        if not group:
            return (0, 0)
        return (group[0].start_tick, group[-1].end_tick)

    def describe(self, bars_per_screen: int) -> str:
        if not self.bars:
            return "没有小节"
        text = "%d 小节，每屏 %d 小节 → %d 屏" % (
            len(self.bars), bars_per_screen, self.screen_count(bars_per_screen))
        if self.partial_count:
            text += "（其中 %d 个不完整小节）" % self.partial_count
        return text
