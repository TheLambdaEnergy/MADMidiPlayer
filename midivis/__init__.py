"""MIDI 可视化播放器。

分层约定（详见 design.txt 与规划）：
    midi_io  → 把 .mid 读成 model.Song，是唯一接触 mido 的地方
    model    → 纯数据 + 时间换算，无 IO、无渲染、无第三方依赖
    之后才在其上做「演出编译 / 布局 / 渲染」
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
