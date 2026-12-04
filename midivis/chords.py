"""和弦识别。

`design.txt` 第 14 行：找出**起始与终止时间相同**的音符，按音高识别和弦。真实
文件的四点修正（都由实测数据逼出来）：

1. **先塌成音级集合**。轨道 3 有 52 组「≥3 个音符」，按音级算是 0 个和弦——
   全是 `D#5 G#5 D#6` 这种八度加倍。
2. **起止必须量化到网格**。真实文件几乎不存在逐 tick 相等的音。
3. **重击要合并成「和声段」**。`Retrologue (Caesar)` 里同一个 C-E-A 每 1/16
   被重击一次，产生 5 个起止不同的组；照字面实现会让和弦区每 0.09 秒闪一次。
   同音级集合、间隔不超过 ``merge_gap_beats`` 的相邻组并成一段，重击只留下
   ``attacks`` 供动画使用。
4. **双音不算和弦**。两个音级的组（五度、三度双音、根音加八度）在真实文件里
   占大多数，但它们不是和弦，显示出来只会让和弦区变成一串括号。默认只要
   ≥3 个音级（``min_pitch_classes``），不足的直接不显示。

识别用模板打分而不是穷举，因为和弦命名本身有歧义（C6 与 Am7 是同一组音）。
打分顺序是确定的：误差数 → 多余音 → 根音偏好 → 和弦类型优先级 → 根音高低。
结果可复现，但不宣称「音乐上唯一正确」。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from .model import PITCH_NAMES_FLAT, PITCH_NAMES_SHARP, Note, TempoMap

#: (后缀, 音程集合)。顺序同时充当「同误差时的优先级」，越靠前越常见/越简单。
QUALITY_TEMPLATES: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("", (0, 4, 7)),            # 大三
    ("m", (0, 3, 7)),           # 小三
    ("7", (0, 4, 7, 10)),       # 属七
    ("m7", (0, 3, 7, 10)),
    ("maj7", (0, 4, 7, 11)),
    ("dim", (0, 3, 6)),
    ("aug", (0, 4, 8)),
    ("sus4", (0, 5, 7)),
    ("sus2", (0, 2, 7)),
    ("m7b5", (0, 3, 6, 10)),
    ("dim7", (0, 3, 6, 9)),
    ("mMaj7", (0, 3, 7, 11)),
    ("6", (0, 4, 7, 9)),
    ("m6", (0, 3, 7, 9)),
    ("add9", (0, 2, 4, 7)),
    ("9", (0, 2, 4, 7, 10)),
    ("maj9", (0, 2, 4, 7, 11)),
    ("m9", (0, 2, 3, 7, 10)),
)

#: 容错规则：允许**缺一个音**（省略五度很常见）或**多一个音**（加九度、挂留），
#: 但不允许同时缺又多的模糊匹配——否则 {C, C#, D} 这种音簇会被硬凑成 sus2。
MAX_MISSING = 1
MAX_EXTRA = 1


@dataclass(frozen=True, slots=True)
class ChordName:
    root: int                     # 音级 0..11
    quality: str                  # 后缀，"" 表示大三和弦
    bass: int | None = None       # 最低音的音级，用于转位标记

    def label(self, *, flats: bool = False) -> str:
        table = PITCH_NAMES_FLAT if flats else PITCH_NAMES_SHARP
        text = table[self.root % 12] + self.quality
        if self.bass is not None and self.bass % 12 != self.root % 12:
            text += "/" + table[self.bass % 12]
        return text


def identify_chord(
    pitch_classes: Iterable[int],
    bass: int | None = None,
    *,
    flats: bool = False,
) -> ChordName | None:
    """给一组音级找和弦名。不足 3 个音级、或误差过大时返回 None。"""
    pcs = frozenset(pc % 12 for pc in pitch_classes)
    if len(pcs) < 3:
        return None
    bass_pc = None if bass is None else bass % 12

    best_key: tuple[int, int, int, int, int, int] | None = None
    best: ChordName | None = None

    for rank, (suffix, intervals) in enumerate(QUALITY_TEMPLATES):
        # 模板的音数必须至少和输入一样多，否则「缺两个音」也算和弦
        if len(intervals) < len(pcs) - MAX_EXTRA:
            continue
        for root in range(12):
            template = {(root + step) % 12 for step in intervals}
            missing = template - pcs
            extra = pcs - template
            if missing and extra:
                continue
            if len(missing) > MAX_MISSING or len(extra) > MAX_EXTRA:
                continue
            if bass_pc is not None and bass_pc == root:
                root_pref = 0
            elif root in pcs:
                root_pref = 1
            else:
                root_pref = 2
            key = (len(missing) + len(extra), len(extra), root_pref, rank, root, 0)
            if best_key is None or key < best_key:
                best_key = key
                best = ChordName(root=root, quality=suffix, bass=bass_pc)

    return best


# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class ChordSegment:
    """一段和声：一段连续时间里音级集合不变的区间。"""

    start_tick: int
    end_tick: int
    start_s: float
    end_s: float
    pitch_classes: tuple[int, ...]     # 排序后的音级
    bass: int | None                   # 最低音的**音级**
    lowest_pitch: int                  # 最低音的实际音高，用于「保留最低 7 个」
    name: ChordName | None             # 识别不出来就是 None → 显示音级集合
    attacks: tuple[int, ...]           # 段内每一次重击的 tick，供跳动动画使用
    label: str = ""

    @property
    def duration_ticks(self) -> int:
        return self.end_tick - self.start_tick

    @property
    def reattacks(self) -> int:
        """段内被重击了几次（不含第一次）。"""
        return max(0, len(self.attacks) - 1)

    @property
    def pitch_class_text(self) -> str:
        return " ".join(PITCH_NAMES_SHARP[pc] for pc in self.pitch_classes)


def analyze_chords(
    notes: Sequence[Note],
    tempos: TempoMap,
    *,
    grid_beats: float = 0.25,
    merge_gap_beats: float = 0.5,
    min_pitch_classes: int = 3,
    flats: bool = False,
) -> tuple[ChordSegment, ...]:
    """把一个轨道的音符编译成一串和声段。

    grid_beats        量化网格，0.25 = 十六分音符
    merge_gap_beats   同音级集合的相邻段允许的最大间隔，0.5 = 八分音符
    min_pitch_classes 至少要几个音级才算和弦（默认 3，双音不算）
    """
    if not notes:
        return ()

    ppq = tempos.ppq
    grid = max(1, int(round(ppq * grid_beats)))
    merge_gap = ppq * merge_gap_beats

    # 1. 量化起止并分组
    buckets: dict[tuple[int, int], tuple[set[int], int]] = {}
    for note in notes:
        start = int(round(note.start_tick / grid)) * grid
        end = int(round(note.end_tick / grid)) * grid
        if end <= start:
            end = start + grid
        key = (start, end)
        entry = buckets.get(key)
        if entry is None:
            buckets[key] = ({note.pitch % 12}, note.pitch)
        else:
            pcs, low = entry
            pcs.add(note.pitch % 12)
            buckets[key] = (pcs, min(low, note.pitch))

    # 2. 按时间排序
    ordered = sorted(buckets.items(), key=lambda item: item[0])

    # 3. 合并同音级集合的相邻组
    merged: list[dict] = []
    for (start, end), (pcs, low) in ordered:
        current = merged[-1] if merged else None
        if (current is not None
                and current["pcs"] == pcs
                and start - current["end"] <= merge_gap):
            current["end"] = max(current["end"], end)
            current["low"] = min(current["low"], low)
            current["attacks"].append(start)
        else:
            merged.append({
                "start": start,
                "end": end,
                "pcs": pcs,
                "low": low,
                "attacks": [start],
            })

    # 4. 过滤 + 命名
    result: list[ChordSegment] = []
    for segment in merged:
        pcs = segment["pcs"]
        if len(pcs) < max(2, min_pitch_classes):
            continue
        bass_pc = segment["low"] % 12
        name = identify_chord(pcs, bass_pc, flats=flats) if len(pcs) >= 3 else None
        result.append(
            ChordSegment(
                start_tick=segment["start"],
                end_tick=segment["end"],
                start_s=tempos.tick_to_s(segment["start"]),
                end_s=tempos.tick_to_s(segment["end"]),
                pitch_classes=tuple(sorted(pcs)),
                bass=bass_pc,
                lowest_pitch=segment["low"],
                name=name,
                attacks=tuple(segment["attacks"]),
                label=name.label(flats=flats) if name is not None else "",
            )
        )

    return tuple(result)
