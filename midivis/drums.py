"""鼓谱：GM 打击乐 → N×N 方格（4×4 / 5×5 / 6×6 / 7×7）。

`design.txt` 第 15 行：7×7 方格，音符被演奏时对应方格亮起。

**规格的意义**：音源用的鼓组不同，实际占用的音符范围也不同。示例文件里鼓轨
用 Groove Agent 5 的 Elementics 预设，占 36–51 共 16 个音名——正好是 4×4。
所以规格不是越小越省，而是**让网格刚好覆盖这套鼓，不留空格子、也不丢音**。

**排列规则**：把 GM 35–83 这段打击乐按音高升序排列，取前 N² 个，行优先铺进
N×N。这个顺序有一个方便的性质：`36–51` 恰好是标准 16 件套鼓（也是上面那个
预设的音域），所以 4×4 精确覆盖它；5×5 再往后接 52–60，6×6 接到 71，7×7 覆盖
全部 49 个。

唯一例外是 35（原声底鼓）：它排在**最后**，只在 7×7 出现，占右下角一格。
因为 36 已经是最常用的底鼓音，把 35 放最前面会让 4×4 变成 35–50，反而漏掉
51（叮叮镲1）——那样对示例文件更糟。

音源不确定是常态：非 GM 映射的鼓轨会出现表外音符。**表外音符忽略但计数**，
并且 `suggest()` 会给出「能覆盖这套鼓的最小规格」，避免鼓没亮却查不到原因。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Sequence

from .model import Note, TempoMap

#: 可选规格
GRID_SIZES = (4, 5, 6, 7)

#: GM 打击乐英文名（画面上显示的就是这些）
DRUM_NAMES: dict[int, str] = {
    35: "Acoustic Bass Drum", 36: "Bass Drum 1", 37: "Side Stick",
    38: "Acoustic Snare", 39: "Hand Clap", 40: "Electric Snare",
    41: "Low Floor Tom", 42: "Closed Hi-Hat", 43: "High Floor Tom",
    44: "Pedal Hi-Hat", 45: "Low Tom", 46: "Open Hi-Hat",
    47: "Low-Mid Tom", 48: "Hi-Mid Tom", 49: "Crash Cymbal 1",
    50: "High Tom", 51: "Ride Cymbal 1", 52: "Chinese Cymbal",
    53: "Ride Bell", 54: "Tambourine", 55: "Splash Cymbal",
    56: "Cowbell", 57: "Crash Cymbal 2", 58: "Vibraslap",
    59: "Ride Cymbal 2", 60: "Hi Bongo", 61: "Low Bongo",
    62: "Mute Hi Conga", 63: "Open Hi Conga", 64: "Low Conga",
    65: "High Timbale", 66: "Low Timbale", 67: "High Agogo",
    68: "Low Agogo", 69: "Cabasa", 70: "Maracas",
    71: "Short Whistle", 72: "Long Whistle", 73: "Short Guiro",
    74: "Long Guiro", 75: "Claves", 76: "Hi Wood Block",
    77: "Low Wood Block", 78: "Mute Cuica", 79: "Open Cuica",
    80: "Mute Triangle", 81: "Open Triangle", 82: "Shaker",
    83: "Jingle Bell",
}

#: 音高 → 家族（用于行标签）
_FAMILY_RANGES: tuple[tuple[range, str], ...] = (
    (range(35, 37), "底鼓"),
    (range(37, 41), "军鼓"),
    (range(41, 42), "嗵鼓"),
    (range(42, 47), "踩镲"),
    (range(47, 51), "嗵鼓"),
    (range(51, 60), "镲片"),
    (range(60, 65), "拉丁"),
    (range(65, 71), "拉丁"),
    (range(71, 78), "效果"),
    (range(78, 84), "效果"),
)


def drum_family(note: int) -> str:
    for span, name in _FAMILY_RANGES:
        if note in span:
            return name
    return "其他"


#: 排列优先级：GM 35–83 升序，35 放最后（见模块说明）
PRIORITY_NOTES: tuple[int, ...] = tuple(range(36, 84)) + (35,)


@dataclass(frozen=True, slots=True)
class DrumSlot:
    row: int
    col: int
    note: int
    name: str
    family: str


@dataclass(frozen=True)
class DrumGrid:
    size: int
    slots: tuple[DrumSlot, ...]           # 行优先展平，共 size² 个
    rows: tuple[str, ...]                 # 每行的家族标签

    # 音符 → (行, 列) 索引，只在 __post_init__ 里建；不加注解以免变成字段
    def __post_init__(self) -> None:
        index = {slot.note: (slot.row, slot.col) for slot in self.slots}
        object.__setattr__(self, "_index", index)

    @classmethod
    def of_size(cls, size: int) -> "DrumGrid":
        if size not in GRID_SIZES:
            raise ValueError(
                f"鼓谱规格只能是 {'、'.join(f'{n}×{n}' for n in GRID_SIZES)}，"
                f"收到 {size}。"
            )
        notes = PRIORITY_NOTES[: size * size]
        slots = tuple(
            DrumSlot(
                row=index // size,
                col=index % size,
                note=note,
                name=DRUM_NAMES.get(note, f"音符 {note}"),
                family=drum_family(note),
            )
            for index, note in enumerate(notes)
        )
        rows = []
        for row in range(size):
            families = Counter(s.family for s in slots[row * size:(row + 1) * size])
            rows.append(families.most_common(1)[0][0])
        return cls(size=size, slots=slots, rows=tuple(rows))

    @classmethod
    def suggest(cls, notes: Iterable[int]) -> int:
        """能覆盖这些音符的最小规格；都不够就返回最大规格。"""
        used = set(notes)
        for size in GRID_SIZES:
            if used <= set(PRIORITY_NOTES[: size * size]):
                return size
        return GRID_SIZES[-1]

    @classmethod
    def fitting(cls, notes: Iterable[int]) -> "DrumGrid":
        return cls.of_size(cls.suggest(notes))

    # ------------------------------------------------------------------ #
    @property
    def cell_count(self) -> int:
        return self.size * self.size

    @property
    def mapped_notes(self) -> tuple[int, ...]:
        return tuple(sorted(self._index))

    def cell_for(self, note: int) -> tuple[int, int] | None:
        return self._index.get(note)

    def slot_at(self, row: int, col: int) -> DrumSlot:
        return self.slots[row * self.size + col]

    def label(self) -> str:
        return f"{self.size}×{self.size}"


# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class DrumHit:
    tick: int
    seconds: float
    note: int
    row: int
    col: int
    duration_s: float


@dataclass(frozen=True)
class DrumPattern:
    hits: tuple[DrumHit, ...]
    unknown_notes: tuple[tuple[int, int], ...]    # (音符, 次数)，表外音符

    @property
    def hit_count(self) -> int:
        return len(self.hits)

    @property
    def unknown_total(self) -> int:
        return sum(count for _, count in self.unknown_notes)

    @property
    def used_cells(self) -> int:
        return len({(h.row, h.col) for h in self.hits})

    @property
    def distinct_notes(self) -> tuple[int, ...]:
        return tuple(sorted({h.note for h in self.hits}))


def analyze_drums(
    notes: Sequence[Note],
    tempos: TempoMap,
    grid: DrumGrid | None = None,
) -> DrumPattern:
    """把一条鼓轨编译成「哪一格在何时亮起」。表外音符忽略并计数。"""
    if grid is None:
        grid = DrumGrid.fitting(note.pitch for note in notes)

    hits: list[DrumHit] = []
    unknown: Counter[int] = Counter()

    for note in notes:
        cell = grid.cell_for(note.pitch)
        if cell is None:
            unknown[note.pitch] += 1
            continue
        row, col = cell
        hits.append(
            DrumHit(
                tick=note.start_tick,
                seconds=note.start_s,
                note=note.pitch,
                row=row,
                col=col,
                duration_s=note.duration_s,
            )
        )

    hits.sort(key=lambda h: (h.tick, h.row, h.col))
    return DrumPattern(
        hits=tuple(hits),
        unknown_notes=tuple(sorted(unknown.items())),
    )
