"""纯数据模型 + 时间换算。

设计要点（对应 design.txt 的更新）：
* 钢琴区域改成「按小节切屏、区域内音符亮起」，所以音符必须**同时**保留
  tick 与秒：tick 决定它落在哪个小节、屏内什么位置；秒决定它在什么时候亮。
* 元数据区要显示 调 / 节拍 / 速度，所以这三张表都要保留下来，而不是只留
  一个「当前值」。
* 这里不导入 mido、不碰文件、不碰屏幕。所有换算都是纯函数。
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Iterator, Sequence

DEFAULT_TEMPO = 500_000  # 规范默认 120 BPM（微秒/四分音符）

PITCH_NAMES_SHARP = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
PITCH_NAMES_FLAT = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

#: 调号 → 五度圈位置（正数为升号数，负数为降号数）
KEY_FIFTHS = {
    "Cb": -7, "Gb": -6, "Db": -5, "Ab": -4, "Eb": -3, "Bb": -2, "F": -1,
    "C": 0,
    "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
}


def pitch_name(pitch: int, *, flats: bool = False) -> str:
    """MIDI 音高 → 科学音高记法（C4 = 60）。"""
    table = PITCH_NAMES_FLAT if flats else PITCH_NAMES_SHARP
    return f"{table[pitch % 12]}{pitch // 12 - 1}"


# --------------------------------------------------------------------------- #
# 音符
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class Note:
    """一个音符。力度、声像、滑音等按 design.txt 舍弃，不保留。"""

    pitch: int
    channel: int
    start_tick: int
    end_tick: int
    start_s: float
    end_s: float

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s

    @property
    def duration_tick(self) -> int:
        return self.end_tick - self.start_tick

    @property
    def name(self) -> str:
        return pitch_name(self.pitch)


# --------------------------------------------------------------------------- #
# 速度表
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class TempoSegment:
    tick: int
    sec: float
    us_per_beat: int


@dataclass(frozen=True)
class TempoMap:
    """分段线性速度表。段内速度恒定，跨段需要累加时间。"""

    ppq: int
    segments: tuple[TempoSegment, ...]

    # 下面两个只在 __post_init__ 里赋值，故意不加类型注解：加了就会成为
    # dataclass 字段，进而混进 asdict()/JSON，制造重复的索引副本。
    def __post_init__(self) -> None:
        object.__setattr__(self, "_ticks", tuple(s.tick for s in self.segments))
        object.__setattr__(self, "_secs", tuple(s.sec for s in self.segments))

    @classmethod
    def build(cls, ppq: int, events: Sequence[tuple[int, int]]) -> "TempoMap":
        """events: [(tick, us_per_beat), ...]，内部会排序。"""
        segments = [TempoSegment(0, 0.0, DEFAULT_TEMPO)]
        for tick, us_per_beat in sorted(events, key=lambda e: e[0]):
            last = segments[-1]
            if tick < last.tick:
                continue
            if tick == last.tick:
                segments[-1] = TempoSegment(tick, last.sec, us_per_beat)
            else:
                sec = last.sec + (tick - last.tick) * last.us_per_beat / 1e6 / ppq
                segments.append(TempoSegment(tick, sec, us_per_beat))
        return cls(ppq, tuple(segments))

    @property
    def bpm_at_start(self) -> float:
        return 60e6 / self.segments[0].us_per_beat

    def at(self, tick: float) -> TempoSegment:
        """给定 tick 所在的速度段。"""
        return self.segments[bisect_right(self._ticks, tick) - 1]

    def bpm_at(self, tick: float) -> float:
        """给定位置的速度（BPM）。MIDI 的速度总以四分音符为单位。"""
        return 60e6 / self.at(tick).us_per_beat

    def tick_to_s(self, tick: float) -> float:
        seg = self.segments[bisect_right(self._ticks, tick) - 1]
        return seg.sec + (tick - seg.tick) * seg.us_per_beat / 1e6 / self.ppq

    def s_to_tick(self, sec: float) -> float:
        seg = self.segments[bisect_right(self._secs, sec) - 1]
        return seg.tick + (sec - seg.sec) * 1e6 * self.ppq / seg.us_per_beat

    def tempo_changes(self) -> list[tuple[float, float]]:
        """[(秒, BPM), ...]，给元数据区/调试用。"""
        return [(s.sec, 60e6 / s.us_per_beat) for s in self.segments]


# --------------------------------------------------------------------------- #
# 拍号表
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class TimeSigSegment:
    tick: int
    numerator: int
    denominator: int


@dataclass(frozen=True)
class TimeSignatureMap:
    """分段拍号表。小节长度随拍号变化，钢琴区域的分屏依赖它。"""

    ppq: int
    segments: tuple[TimeSigSegment, ...]

    # 同 TempoMap：不加类型注解，避免变成 dataclass 字段混进 JSON
    def __post_init__(self) -> None:
        object.__setattr__(self, "_ticks", tuple(s.tick for s in self.segments))

    @classmethod
    def build(cls, ppq: int, events: Sequence[tuple[int, int, int]]) -> "TimeSignatureMap":
        segments: list[TimeSigSegment] = [TimeSigSegment(0, 4, 4)]
        for tick, num, den in sorted(events, key=lambda e: e[0]):
            if num <= 0 or den <= 0:
                continue
            if tick <= segments[-1].tick:
                segments[-1] = TimeSigSegment(segments[-1].tick, num, den)
            else:
                segments.append(TimeSigSegment(tick, num, den))
        return cls(ppq, tuple(segments))

    def at(self, tick: float) -> TimeSigSegment:
        return self.segments[bisect_right(self._ticks, tick) - 1]

    def bar_ticks(self, tick: float) -> float:
        """给定位置所在小节的长度（tick 数）。"""
        seg = self.at(tick)
        return seg.numerator * self.ppq * 4 / seg.denominator

    def label_at(self, tick: float) -> str:
        """给定位置当下的拍号写法，如 ``4/4``。"""
        seg = self.at(tick)
        return f"{seg.numerator}/{seg.denominator}"

    @property
    def display(self) -> str:
        """报告用：把整首曲子的拍号变化列出来。

        画面上顶栏用的是 :meth:`label_at`，会跟着播放位置变；这里给的是静态摘要，
        这样「中途转 3/4」在报告里一眼能看出来，而不是只写第一段的 4/4。
        """
        labels = [f"{s.numerator}/{s.denominator}" for s in self.segments]
        if len(labels) == 1:
            return labels[0]
        text = " → ".join(labels[:4])
        if len(labels) > 4:
            text += f" → …（共 {len(labels)} 段）"
        return text


# --------------------------------------------------------------------------- #
# 调号
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class KeySignature:
    """例如 C 大调 → tonic='C', mode='major', fifths=0。"""

    tonic: str
    mode: str
    fifths: int | None = None

    @classmethod
    def parse(cls, key: str) -> "KeySignature":
        """mido 的 key_signature.key 形如 'C'、'F#m'、'Bb'。"""
        key = key.strip()
        mode = "minor" if key.endswith("m") else "major"
        tonic = key[:-1] if mode == "minor" else key
        return cls(tonic, mode, KEY_FIFTHS.get(tonic))

    @classmethod
    def parse_user(cls, text: str) -> "KeySignature":
        """解析用户手填的调，如 ``Gb`` / ``F#`` / ``Am``。

        写错时抛 ValueError，消息可以直接显示。
        """
        raw = text.strip()
        if not raw:
            raise ValueError("调不能为空")
        key = raw[0].upper() + raw[1:]
        mode = "minor" if key.endswith(("m", "M")) and len(key) > 1 else "major"
        tonic = key[:-1] if mode == "minor" else key
        tonic = tonic[0].upper() + tonic[1:] if tonic else ""
        if tonic not in KEY_FIFTHS:
            allowed = "、".join(sorted(KEY_FIFTHS, key=lambda k: KEY_FIFTHS[k]))
            raise ValueError(f"不认识的调 {text!r}。可用：{allowed}（小调加 m，如 Am）")
        return cls(tonic, mode, KEY_FIFTHS[tonic])

    @property
    def short(self) -> str:
        """画面上显示的写法：大调就是 `Gb`，小调加 m 写成 `Gbm`。"""
        return f"{self.tonic}{'m' if self.mode == 'minor' else ''}"

    @property
    def prefers_flats(self) -> bool:
        """调号决定升降号写法（design.txt：用户指定的主调仅用于此）。"""
        return (self.fifths or 0) < 0

    @property
    def display(self) -> str:
        return f"{self.tonic}{' minor' if self.mode == 'minor' else ' major'}"

    def __str__(self) -> str:               # 给中文界面用
        return f"{self.tonic}{'小调' if self.mode == 'minor' else '大调'}"


# --------------------------------------------------------------------------- #
# 轨道
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Track:
    """一条轨道（format 0 文件会按通道拆成多条伪轨）。

    ``index`` 是拆分后的对外序号，绑定配置用它；``source_track`` 是原始文件
    里的轨道号，仅用于排查。
    """

    index: int
    source_track: int
    name: str                       # 修过编码的可显示名
    name_raw: str                   # mido 原样给出的（latin-1）名
    name_encoding: str              # 实际命中的编码，供界面提示
    program: int | None
    channels: tuple[int, ...]
    notes: tuple[Note, ...]
    is_drum: bool
    peak_polyphony: int
    warnings: tuple[str, ...] = ()

    @property
    def note_count(self) -> int:
        return len(self.notes)

    @property
    def has_notes(self) -> bool:
        return bool(self.notes)

    @property
    def pitch_range(self) -> tuple[int, int] | None:
        if not self.notes:
            return None
        pitches = [n.pitch for n in self.notes]
        return min(pitches), max(pitches)

    @property
    def display_name(self) -> str:
        """空名的轨道给个占位，避免界面上出现空白点击区。

        用英文是因为它会被画到画面上（钢琴区标题、杂项乐器名），而画面上的
        字形只有 OCR-A 与中文字体两套，占位串走同一套 ASCII 更整齐。
        """
        return self.name.strip() or f"Track #{self.index}"

    def notes_by_start(self) -> tuple[Note, ...]:
        """按起始时间排序（已缓存的顺序，导入时排好）。"""
        return self.notes


# --------------------------------------------------------------------------- #
# 整首歌
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Song:
    path: str
    filename: str
    format: int
    ppq: int
    end_tick: int
    duration_s: float
    tempos: TempoMap
    timesigs: TimeSignatureMap
    key: KeySignature | None
    tracks: tuple[Track, ...]
    warnings: tuple[str, ...] = ()

    @property
    def track_count(self) -> int:
        return len(self.tracks)

    @property
    def playable_tracks(self) -> tuple[Track, ...]:
        """有音符的轨道——绑定界面只该列出这些。"""
        return tuple(t for t in self.tracks if t.has_notes)

    @property
    def note_total(self) -> int:
        return sum(t.note_count for t in self.tracks)

    @property
    def bpm_display(self) -> str:
        changes = self.tempos.tempo_changes()
        if len(changes) == 1:
            return f"{changes[0][1]:.1f} BPM"
        return f"{changes[0][1]:.1f} BPM（{len(changes)} 段变速）"

    @property
    def tempo_change_count(self) -> int:
        return len(self.tempos.segments)

    def tracks_with_notes(self) -> Iterator[Track]:
        return (t for t in self.tracks if t.has_notes)
