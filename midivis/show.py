"""演出编译：Song + 用户指定 → 不可变的 Show。

`design.txt` 第 12 行：一旦开始播放就无法暂停和改设置。所以播放期间不该再做任何
解析或分析——这里把能提前算的全部算完，播放循环只做「按时间取当前状态」。

**绑定点必须由用户手动指定**。真实 MIDI 里有指挥轨、作者署名轨、自动化空轨，
靠「通道 9 = 鼓」「音符最多 = 和弦」这类猜测会猜错，所以这里只做校验，不做推荐。

固定五个区域（见 sample.png）：
    drum    鼓控件，1 条轨道，4×4 / 5×5 / 6×6 / 7×7
    piano1  钢琴控件，1 条轨道，音名 + 卷帘
    piano2  钢琴控件，1 条轨道，音名 + 卷帘
    chord   和弦控件，1 条轨道，音名 + 卷帘 + 十二平均律圆图
    misc    杂项控件，最多 8 条轨道，只显示音名
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import ClassVar

from .bars import BarGrid
from .chords import ChordSegment, analyze_chords
from .drums import DrumGrid, DrumPattern, analyze_drums
from .model import KeySignature, Song, Track, pitch_name

# 区域名（同时也是面板的 slot）
SLOT_DRUM = "drum"
SLOT_PIANO1 = "piano1"
SLOT_PIANO2 = "piano2"
SLOT_CHORD = "chord"
SLOT_MISC = "misc"
SLOTS = (SLOT_DRUM, SLOT_PIANO1, SLOT_PIANO2, SLOT_CHORD, SLOT_MISC)

# 展现形式
MODE_DRUM = "drum"
MODE_PIANO = "piano"
MODE_CHORD = "chord"
MODE_MISC = "misc"
MODES = (MODE_DRUM, MODE_PIANO, MODE_CHORD, MODE_MISC)

MODE_LABELS = {
    MODE_DRUM: "鼓谱",
    MODE_PIANO: "钢琴",
    MODE_CHORD: "和弦",
    MODE_MISC: "杂项",
}

#: 杂项区最多装几个乐器
MISC_CAPACITY = 8


class CompileError(Exception):
    """绑定不合法，消息可直接显示。"""


# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Settings:
    """编译参数。窗口尺寸/配色由布局层与主题负责。"""

    bars_per_screen: int = 2          # 一屏几个小节
    note_cap: int = 7                 # 音名最多几个（保留最低的）
    chord_grid_beats: float = 0.25    # 和弦量化网格：十六分音符
    chord_merge_gap_beats: float = 0.5    # 和声段合并间隔：八分音符
    chord_min_pitch_classes: int = 3  # 几个音级才算和弦（双音不算）
    drum_grid_size: int | None = None  # 鼓谱规格 4/5/6/7；None = 按鼓组自动挑


@dataclass(frozen=True)
class Assignment:
    """用户手动指定的绑定点。没有就是 None，绝不自动填充。"""

    drum: int | None = None
    piano1: int | None = None
    piano2: int | None = None
    chord: int | None = None
    misc: tuple[int, ...] = ()

    #: 用户填写的乐器名（覆盖轨道名）。键是槽位名，如 {"piano1": "The Grand 3"}；
    #: 杂项区有多条轨道，键写成 ``misc.<轨道序号>`` 区分。
    labels: tuple[tuple[str, str], ...] = ()

    def label_for(self, slot: str, track: int | None = None) -> str | None:
        """取用户填的显示名。

        ``track`` 给定时只认 ``<slot>.<track>``——杂项区一格里塞多条轨道，只有
        按轨道号才分得清谁的名字是谁的；退回到裸 ``misc`` 会让三个乐器都显示成
        同一个名字，所以不给这个回退。
        """
        key = slot if track is None else f"{slot}.{track}"
        for name, value in self.labels:
            if name == key:
                return value
        return None

    def tracks(self) -> set[int]:
        used = {index for index in (self.drum, self.piano1, self.piano2, self.chord)
                if index is not None}
        used.update(self.misc)
        return used

    def is_empty(self) -> bool:
        return not self.tracks()


# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class BarScreen:
    """一屏 = 连续的若干小节。"""

    index: int
    bars: tuple[int, ...]
    bar_spans: tuple[tuple[int, int], ...]   # 屏内每个小节的 [起, 止) tick
    start_tick: int
    end_tick: int
    start_s: float
    end_s: float
    numerator: int
    denominator: int


@dataclass(frozen=True, slots=True)
class PlacedNote:
    """被放进某一屏的音符。跨屏的音会在相邻两屏各出现一次。"""

    pitch: int
    screen: int
    x0: float
    x1: float
    starts_here: bool
    continues: bool
    start_tick: int
    end_tick: int
    start_s: float
    end_s: float


@dataclass(frozen=True, slots=True)
class NoteNameState:
    """「当前发声的音名」发生变化的时刻。名字按高→低排列。"""

    tick: int
    seconds: float
    names: tuple[str, ...]
    pitches: tuple[int, ...]


@dataclass(frozen=True)
class PianoPanel:
    mode: ClassVar[str] = MODE_PIANO

    slot: str
    track_index: int
    track_name: str
    bars_per_screen: int
    screens: tuple[BarScreen, ...]
    notes: tuple[PlacedNote, ...]
    name_states: tuple[NoteNameState, ...]
    notes_per_screen: tuple[int, ...]


@dataclass(frozen=True)
class ChordPanel:
    mode: ClassVar[str] = MODE_CHORD

    slot: str
    track_index: int
    track_name: str
    segments: tuple[ChordSegment, ...]
    unnamed: int
    #: 和弦区右侧也有卷帘，所以同一条轨道顺便编译一份钢琴视图
    roll: "PianoPanel | None" = None


@dataclass(frozen=True)
class DrumPanel:
    mode: ClassVar[str] = MODE_DRUM

    slot: str
    track_index: int
    track_name: str
    grid: DrumGrid
    pattern: DrumPattern


@dataclass(frozen=True, slots=True)
class MiscInstrument:
    """杂项区的一个乐器：只有名字和音名时间线。"""

    track_index: int
    name: str
    name_states: tuple[NoteNameState, ...]
    note_count: int
    #: 原始音符（只借用引用，不复制），用来算音名跳动的起始时刻
    notes: tuple = ()


@dataclass(frozen=True)
class MiscPanel:
    mode: ClassVar[str] = MODE_MISC

    slot: str
    instruments: tuple[MiscInstrument, ...]


Panel = PianoPanel | ChordPanel | DrumPanel | MiscPanel


@dataclass(frozen=True)
class Show:
    song: Song
    settings: Settings
    assignment: Assignment
    drum: DrumPanel | None = None
    pianos: tuple[PianoPanel | None, PianoPanel | None] = (None, None)
    chord: ChordPanel | None = None
    misc: MiscPanel | None = None
    #: 实际生效的调（文件自带的，或被用户覆盖的）
    key: KeySignature | None = None
    #: 用户填的标题；留空就用文件名
    title: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def panels(self) -> tuple[Panel, ...]:
        """按画面上从上到下、从左到右的顺序。"""
        collected: list[Panel] = []
        if self.drum is not None:
            collected.append(self.drum)
        collected.extend(p for p in self.pianos if p is not None)
        if self.chord is not None:
            collected.append(self.chord)
        if self.misc is not None:
            collected.append(self.misc)
        return tuple(collected)

    @property
    def duration_s(self) -> float:
        return self.song.duration_s

    @property
    def display_title(self) -> str:
        """顶栏显示的名字：用户填了标题就用标题，否则用文件名。"""
        return (self.title or "").strip() or self.song.filename

    def timesig_at(self, t: float) -> str:
        """给定时刻当下的拍号——中途转拍时会跟着变。"""
        tick = self.song.tempos.s_to_tick(max(0.0, t))
        return self.song.timesigs.label_at(tick)

    def bpm_at(self, t: float) -> float:
        """给定时刻当下的速度——中途变速时会跟着变。"""
        tick = self.song.tempos.s_to_tick(max(0.0, t))
        return self.song.tempos.bpm_at(tick)

    @property
    def metadata(self) -> dict[str, str]:
        """元数据区：标题、调、节拍、速度。调写成大调名（如 ``Gb``）。"""
        song = self.song
        key_text = self.key.short if self.key is not None else "UNDEFINED"
        return {
            "标题": self.display_title,
            "调": key_text,
            "节拍": song.timesigs.display,
            "速度": song.bpm_display,
        }


# --------------------------------------------------------------------------- #
def compile_show(
    song: Song,
    assignment: Assignment,
    settings: Settings | None = None,
    drum_grid: DrumGrid | None = None,
    key_override: KeySignature | None = None,
    title: str | None = None,
) -> Show:
    """按用户指定的绑定点编译。所有分析在这一步做完。

    ``key_override`` 用于「文件没有调号」或用户想覆盖的情形；它会同时影响
    画面的调式显示和和弦的升降号写法。

    ``title`` 非空时顶栏改显示它，替代文件名。
    """
    settings = settings or Settings()

    if assignment.is_empty():
        raise CompileError("还没有绑定任何轨道。请在界面或 --assign 里指定。")

    _validate(song, assignment)

    bars = BarGrid.build(song.ppq, song.timesigs, song.end_tick)
    effective_key = key_override if key_override is not None else song.key
    flats = effective_key.prefers_flats if effective_key is not None else False
    warnings: list[str] = []
    if effective_key is None:
        warnings.append("文件没有调号，调式显示为「未指定」；可以在启动器里手动指定。")

    drum = None
    if assignment.drum is not None:
        track = song.tracks[assignment.drum]
        name = assignment.label_for(SLOT_DRUM) or track.display_name
        if not track.has_notes:
            warnings.append(f"鼓谱绑定的轨道 {track.index}「{name}」没有音符。")
        if not track.is_drum:
            warnings.append(
                f"轨道 {track.index}「{name}」不在 GM 鼓通道上，"
                f"按鼓谱显示时表外音符会被忽略。"
            )
        drum = _compile_drum(SLOT_DRUM, track, name, song, drum_grid,
                             settings.drum_grid_size, warnings)

    pianos: list[PianoPanel | None] = []
    for slot, index in ((SLOT_PIANO1, assignment.piano1), (SLOT_PIANO2, assignment.piano2)):
        if index is None:
            pianos.append(None)
            continue
        track = song.tracks[index]
        name = assignment.label_for(slot) or track.display_name
        if not track.has_notes:
            warnings.append(f"钢琴区绑定的轨道 {track.index}「{name}」没有音符。")
        pianos.append(_compile_piano(slot, track, name, bars, song, settings, flats))

    chord = None
    if assignment.chord is not None:
        track = song.tracks[assignment.chord]
        name = assignment.label_for(SLOT_CHORD) or track.display_name
        if not track.has_notes:
            warnings.append(f"和弦区绑定的轨道 {track.index}「{name}」没有音符。")
        chord = _compile_chord(SLOT_CHORD, track, name, bars, song, settings, flats)

    misc = None
    if assignment.misc:
        misc = _compile_misc(song, assignment, settings, flats)

    if drum is None and all(p is None for p in pianos) and chord is None and misc is None:
        raise CompileError("所有绑定的轨道都没有音符，画面上没有任何东西可显示。")

    return Show(
        song=song,
        settings=settings,
        assignment=assignment,
        drum=drum,
        pianos=(pianos[0], pianos[1]),
        chord=chord,
        misc=misc,
        key=effective_key,
        title=(title or "").strip() or None,
        warnings=tuple(warnings),
    )


def _validate(song: Song, assignment: Assignment) -> None:
    if len(assignment.misc) > MISC_CAPACITY:
        raise CompileError(
            f"杂项区最多装 {MISC_CAPACITY} 个乐器，现在给了 {len(assignment.misc)} 个。"
        )
    for slot, index in ((SLOT_DRUM, assignment.drum),
                        (SLOT_PIANO1, assignment.piano1),
                        (SLOT_PIANO2, assignment.piano2),
                        (SLOT_CHORD, assignment.chord)):
        if index is None:
            continue
        if not 0 <= index < song.track_count:
            raise CompileError(
                f"{MODE_LABELS[slot_to_mode(slot)]}区绑定的轨道 {index} 不存在"
                f"（这个文件只有 {song.track_count} 条轨道）。"
            )
    for index in assignment.misc:
        if not 0 <= index < song.track_count:
            raise CompileError(
                f"杂项区绑定的轨道 {index} 不存在（这个文件只有 {song.track_count} 条轨道）。"
            )
    seen: dict[int, str] = {}
    for slot, index in ((SLOT_DRUM, assignment.drum),
                        (SLOT_PIANO1, assignment.piano1),
                        (SLOT_PIANO2, assignment.piano2),
                        (SLOT_CHORD, assignment.chord)):
        if index is None:
            continue
        if index in seen:
            raise CompileError(
                f"轨道 {index} 同时绑给了{seen[index]}区和{MODE_LABELS[slot_to_mode(slot)]}区。"
            )
        seen[index] = MODE_LABELS[slot_to_mode(slot)]
    for index in assignment.misc:
        if index in seen:
            raise CompileError(
                f"轨道 {index} 同时绑给了{seen[index]}区和杂项区。"
            )
        seen[index] = "杂项"


def slot_to_mode(slot: str) -> str:
    return {
        SLOT_DRUM: MODE_DRUM,
        SLOT_PIANO1: MODE_PIANO,
        SLOT_PIANO2: MODE_PIANO,
        SLOT_CHORD: MODE_CHORD,
        SLOT_MISC: MODE_MISC,
    }[slot]


# --------------------------------------------------------------------------- #
def _compile_piano(
    slot: str,
    track: Track,
    name: str,
    bars: BarGrid,
    song: Song,
    settings: Settings,
    flats: bool,
) -> PianoPanel:
    per_screen = max(1, settings.bars_per_screen)
    tempos = song.tempos

    screens: list[BarScreen] = []
    spans: list[tuple[int, int]] = []
    for index in range(bars.screen_count(per_screen)):
        group = bars.screen_bars(index, per_screen)
        start_tick, end_tick = group[0].start_tick, group[-1].end_tick
        spans.append((start_tick, end_tick))
        screens.append(
            BarScreen(
                index=index,
                bars=tuple(b.index for b in group),
                bar_spans=tuple((b.start_tick, b.end_tick) for b in group),
                start_tick=start_tick,
                end_tick=end_tick,
                start_s=tempos.tick_to_s(start_tick),
                end_s=tempos.tick_to_s(end_tick),
                numerator=group[0].numerator,
                denominator=group[0].denominator,
            )
        )

    placed: list[PlacedNote] = []
    for note in track.notes:
        first = bars.screen_of_tick(note.start_tick, per_screen)
        last = bars.screen_of_tick(max(note.start_tick, note.end_tick - 1), per_screen)
        for screen_index in range(first, last + 1):
            span_start, span_end = spans[screen_index]
            width = max(1, span_end - span_start)
            placed.append(
                PlacedNote(
                    pitch=note.pitch,
                    screen=screen_index,
                    x0=min(1.0, max(0.0, (note.start_tick - span_start) / width)),
                    x1=min(1.0, max(0.0, (note.end_tick - span_start) / width)),
                    starts_here=screen_index == first,
                    continues=screen_index < last,
                    start_tick=note.start_tick,
                    end_tick=note.end_tick,
                    start_s=note.start_s,
                    end_s=note.end_s,
                )
            )

    counts = [0] * len(screens)
    for item in placed:
        counts[item.screen] += 1

    return PianoPanel(
        slot=slot,
        track_index=track.index,
        track_name=name,
        bars_per_screen=per_screen,
        screens=tuple(screens),
        notes=tuple(placed),
        name_states=_name_states(track.notes, tempos, settings.note_cap, flats),
        notes_per_screen=tuple(counts),
    )


def _name_states(notes: tuple, tempos, cap: int, flats: bool) -> tuple[NoteNameState, ...]:
    """当前发声音名变化的时间线。超过 cap 时**保留最低的**几个。"""
    if not notes:
        return ()

    events: list[tuple[int, int, int]] = []
    for note in notes:
        events.append((note.start_tick, 1, note.pitch))
        events.append((note.end_tick, 0, note.pitch))   # 0 先处理：先关后开
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    active: Counter[int] = Counter()
    states: list[NoteNameState] = []
    previous: tuple[int, ...] | None = None
    position = 0
    total = len(events)

    while position < total:
        tick = events[position][0]
        while position < total and events[position][0] == tick:
            _, kind, pitch = events[position]
            if kind == 0:
                active[pitch] -= 1
                if active[pitch] <= 0:
                    del active[pitch]
            else:
                active[pitch] += 1
            position += 1

        sounding = tuple(sorted(active))
        kept = sounding[:max(1, cap)] if cap else sounding
        if kept == previous:
            continue
        previous = kept
        states.append(
            NoteNameState(
                tick=tick,
                seconds=tempos.tick_to_s(tick),
                names=tuple(pitch_name(p, flats=flats) for p in reversed(kept)),
                pitches=tuple(reversed(kept)),
            )
        )

    return tuple(states)


def _compile_chord(
    slot: str,
    track: Track,
    name: str,
    bars: BarGrid,
    song: Song,
    settings: Settings,
    flats: bool,
) -> ChordPanel:
    segments = analyze_chords(
        track.notes,
        song.tempos,
        grid_beats=settings.chord_grid_beats,
        merge_gap_beats=settings.chord_merge_gap_beats,
        min_pitch_classes=settings.chord_min_pitch_classes,
        flats=flats,
    )
    return ChordPanel(
        slot=slot,
        track_index=track.index,
        track_name=name,
        segments=segments,
        unnamed=sum(1 for s in segments if s.name is None),
        roll=_compile_piano(slot, track, name, bars, song, settings, flats),
    )


def _compile_drum(
    slot: str,
    track: Track,
    name: str,
    song: Song,
    grid: DrumGrid | None,
    size: int | None,
    warnings: list[str],
) -> DrumPanel:
    if grid is None:
        grid = (DrumGrid.of_size(size) if size is not None
                else DrumGrid.fitting(note.pitch for note in track.notes))
    pattern = analyze_drums(track.notes, song.tempos, grid)
    if pattern.unknown_total:
        better = DrumGrid.suggest(note.pitch for note in track.notes)
        hint = ""
        if better != grid.size:
            hint = f"，能覆盖它全部音符的最小规格是 {better}×{better}"
        warnings.append(
            f"轨道 {track.index}「{name}」有 {pattern.unknown_total} 个音符超出 "
            f"{grid.label()} 网格{hint}。"
        )
    return DrumPanel(
        slot=slot,
        track_index=track.index,
        track_name=name,
        grid=grid,
        pattern=pattern,
    )


def _compile_misc(song: Song, assignment: Assignment, settings: Settings,
                  flats: bool) -> MiscPanel:
    instruments: list[MiscInstrument] = []
    for index in assignment.misc:
        track = song.tracks[index]
        instruments.append(
            MiscInstrument(
                track_index=index,
                name=assignment.label_for(SLOT_MISC, index) or track.display_name,
                name_states=_name_states(track.notes, song.tempos, settings.note_cap, flats),
                note_count=track.note_count,
                notes=track.notes,
            )
        )
    return MiscPanel(slot=SLOT_MISC, instruments=tuple(instruments))
