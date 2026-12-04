"""主题：一种主题色（默认黑）作为底色，白色作为墨色，中间几个固定档位。

`design.txt` 第 20 行要求舍弃多色，只用白与一种主题色。概念图是**黑底白字**，
所以主题色是「底色」，白是「墨色」，色阶从底色过渡到白，取用统一入口
``theme.step(i)``，避免各处自己算颜色。
"""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]

WHITE: RGB = (255, 255, 255)
BLACK: RGB = (0, 0, 0)

#: 底色 → 白的固定档位（0 = 底色，1 = 纯白）
STEPS: tuple[float, ...] = (0.00, 0.10, 0.20, 0.34, 0.52, 0.74, 1.00)


def _blend(base: RGB, target: RGB, amount: float) -> RGB:
    amount = max(0.0, min(1.0, amount))
    return (
        round(base[0] + (target[0] - base[0]) * amount),
        round(base[1] + (target[1] - base[1]) * amount),
        round(base[2] + (target[2] - base[2]) * amount),
    )


def parse_hex(text: str) -> RGB:
    """``"#0a0a0a"`` / ``"0a0a0a"`` / ``"000000"`` → RGB。"""
    value = text.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"颜色要写成 6 位十六进制，收到 {text!r}")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


@dataclass(frozen=True)
class Theme:
    accent: RGB
    steps: tuple[RGB, ...]

    @classmethod
    def of(cls, accent: RGB) -> "Theme":
        return cls(accent=accent, steps=tuple(_blend(accent, WHITE, a) for a in STEPS))

    @classmethod
    def from_hex(cls, text: str) -> "Theme":
        return cls.of(parse_hex(text))

    @property
    def bg(self) -> RGB:
        return self.accent

    @property
    def ink(self) -> RGB:
        return WHITE

    def step(self, index: int) -> RGB:
        """0 = 底色，越大越亮，最大档是纯白。"""
        index = max(0, min(len(self.steps) - 1, index))
        return self.steps[index]

    @staticmethod
    def mix(a: RGB, b: RGB, amount: float) -> RGB:
        """在两个颜色之间取中间色，供「亮起程度」这类连续量使用。"""
        return _blend(a, b, amount)

    @property
    def faint(self) -> RGB:
        return self.step(1)

    @property
    def soft(self) -> RGB:
        return self.step(2)

    @property
    def mid(self) -> RGB:
        return self.step(3)

    @property
    def strong(self) -> RGB:
        return self.step(5)

    def __str__(self) -> str:
        return "#%02x%02x%02x" % self.accent


#: 默认主题色：纯黑，与概念图一致。
DEFAULT_ACCENT: RGB = BLACK
DEFAULT_THEME = Theme.of(DEFAULT_ACCENT)
