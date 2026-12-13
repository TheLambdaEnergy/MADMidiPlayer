"""场景绘制：把编译好的 Show 按时间画成一帧。

布局按概念图 sample.png：顶栏 + 左列（鼓谱 / 杂项）+ 右列（钢琴×2 / 和弦）。

约定：
* 绘制是时间的纯函数——``draw(t)`` 不依赖上一帧，所以可以任意跳转、可以离线
  按固定步长逐帧导出。
* 每帧只做「查表 + 画」，查找用 bisect，视图对象在 :func:`build_views` 里一次
  性建好。
* 音符三种状态：未到 = 空心描边，正在响 = 实心，已过去 = 暗色描边。「空心变
  实心」就是 design.txt 里「播放到音符时亮起」的那个瞬间。
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from math import ceil, cos, pi, radians, sin

from ..bars import BarGrid
from ..chords import ChordSegment
from ..model import PITCH_NAMES_SHARP, pitch_name
from ..show import (
    BarScreen,
    ChordPanel,
    DrumPanel,
    MiscPanel,
    NoteNameState,
    PianoPanel,
    PlacedNote,
    Show,
    SLOT_CHORD,
    SLOT_DRUM,
    SLOT_MISC,
    SLOT_PIANO1,
    SLOT_PIANO2,
)
from ..theme import Theme
from .canvas import PilCanvas
from .layout import Rect, StageLayout, stage_layout

#: 鼓格亮起的衰减时长
HIT_DECAY = 0.14
#: 音名跳动的幅度（相对字号）。鼓格那种「微微跳动」的缩小版
NAME_PULSE = 0.07
#: 节拍器符号的跳动衰减
PULSE_DECAY = 0.12
#: 音名列宽度
NAMES_WIDTH = 108


# --------------------------------------------------------------------------- #
# 视图对象
# --------------------------------------------------------------------------- #
@dataclass
class DrumView:
    panel: DrumPanel
    cell_times: dict[tuple[int, int], list[float]]

    @classmethod
    def build(cls, panel: DrumPanel) -> "DrumView":
        times: dict[tuple[int, int], list[float]] = {}
        for hit in panel.pattern.hits:
            times.setdefault((hit.row, hit.col), []).append(hit.seconds)
        return cls(panel=panel, cell_times=times)

    def intensity(self, row: int, col: int, t: float) -> float:
        times = self.cell_times.get((row, col))
        if not times:
            return 0.0
        index = bisect_right(times, t) - 1
        if index < 0:
            return 0.0
        age = t - times[index]
        if age >= HIT_DECAY:
            return 0.0
        return 1.0 - age / HIT_DECAY


@dataclass
class ChordView:
    panel: ChordPanel
    starts: list[float]
    roll_view: PianoView | None = None

    @classmethod
    def build(cls, panel: ChordPanel) -> "ChordView":
        return cls(
            panel=panel,
            starts=[s.start_s for s in panel.segments],
            roll_view=PianoView.build(panel.roll) if panel.roll is not None else None,
        )

    def current(self, t: float) -> ChordSegment | None:
        index = bisect_right(self.starts, t) - 1
        if index < 0:
            return None
        segment = self.panel.segments[index]
        return segment if t <= segment.end_s else None

    def previous(self, t: float) -> ChordSegment | None:
        index = bisect_right(self.starts, t) - 1
        return self.panel.segments[index] if index >= 0 else None

    def upcoming(self, t: float) -> ChordSegment | None:
        index = bisect_right(self.starts, t)
        return self.panel.segments[index] if index < len(self.panel.segments) else None


@dataclass
class MiscItemView:
    track_index: int
    name: str
    states: tuple[NoteNameState, ...]
    starts: list[float]
    starts_by_pitch: dict[int, list[float]]

    def names_at(self, t: float) -> tuple[str, ...]:
        if not self.starts:
            return ()
        index = bisect_right(self.starts, t) - 1
        if index < 0:
            return ()
        return self.states[index].names

    def active_at(self, t: float) -> tuple[tuple[int, float], ...]:
        """当前正在发声的音：[(音高, 跳动强度), ...]。音名与点都用它。"""
        if not self.starts:
            return ()
        index = bisect_right(self.starts, t) - 1
        if index < 0:
            return ()
        active: list[tuple[int, float]] = []
        for pitch in self.states[index].pitches:
            times = self.starts_by_pitch.get(pitch)
            pulse = 0.0
            if times:
                latest = bisect_right(times, t) - 1
                if latest >= 0:
                    age = t - times[latest]
                    if age < HIT_DECAY:
                        pulse = 1.0 - age / HIT_DECAY
            active.append((pitch, pulse))
        return tuple(active)

    def pulse_at(self, t: float) -> float:
        """这一格里最强的跳动强度（音名整行一起跳，幅度统一）。"""
        return max((pulse for _, pulse in self.active_at(t)), default=0.0)


@dataclass
class MiscView:
    panel: MiscPanel
    items: list[MiscItemView]
    #: 整块杂项区共用一个音高轴，这样不同乐器之间位置可比
    pitch_low: int = 21
    pitch_high: int = 108

    @classmethod
    def build(cls, panel: MiscPanel) -> "MiscView":
        items: list[MiscItemView] = []
        pitches: list[int] = []
        for instrument in panel.instruments:
            starts: dict[int, list[float]] = {}
            for note in instrument.notes:
                starts.setdefault(note.pitch, []).append(note.start_s)
                pitches.append(note.pitch)
            for times in starts.values():
                times.sort()
            items.append(MiscItemView(
                track_index=instrument.track_index,
                name=instrument.name,
                states=instrument.name_states,
                starts=[s.seconds for s in instrument.name_states],
                starts_by_pitch=starts,
            ))
        return cls(
            panel=panel,
            items=items,
            pitch_low=min(pitches) if pitches else 21,
            pitch_high=max(pitches) if pitches else 108,
        )


@dataclass
class PianoView:
    panel: PianoPanel
    notes_by_screen: dict[int, list[PlacedNote]]
    screen_starts: list[float]
    state_starts: list[float]
    pitch_low: int
    pitch_high: int
    #: 音高 → 该音高所有音符的起始时刻（升序），用来算「这个音名刚跳了几下」
    starts_by_pitch: dict[int, list[float]]

    @classmethod
    def build(cls, panel: PianoPanel) -> "PianoView":
        by_screen: dict[int, list[PlacedNote]] = {}
        starts: dict[int, list[float]] = {}
        for note in panel.notes:
            by_screen.setdefault(note.screen, []).append(note)
            starts.setdefault(note.pitch, []).append(note.start_s)
        for times in starts.values():
            times.sort()
        pitches = [n.pitch for n in panel.notes] or [60]
        return cls(
            panel=panel,
            notes_by_screen=by_screen,
            screen_starts=[s.start_s for s in panel.screens],
            state_starts=[s.seconds for s in panel.name_states],
            pitch_low=min(pitches),
            pitch_high=max(pitches),
            starts_by_pitch=starts,
        )

    def screen_at(self, t: float) -> BarScreen | None:
        if not self.panel.screens:
            return None
        index = bisect_right(self.screen_starts, t) - 1
        if index < 0:
            index = 0
        return self.panel.screens[min(index, len(self.panel.screens) - 1)]

    def state_at(self, t: float) -> NoteNameState | None:
        if not self.state_starts:
            return None
        index = bisect_right(self.state_starts, t) - 1
        if index < 0:
            return None
        return self.panel.name_states[index]

    def names_at(self, t: float) -> tuple[str, ...]:
        state = self.state_at(t)
        return state.names if state is not None else ()

    def pulses_at(self, t: float) -> tuple[float, ...]:
        """每个正在发声的音名「刚响多久」→ 0..1 的跳动强度，与 names 一一对应。

        用音符本身的开始时刻算，而不是音名集合的变化时刻——这样同一个和弦被
        重击（音名集合没变）也能重新跳一下。
        """
        state = self.state_at(t)
        if state is None:
            return ()
        result: list[float] = []
        for pitch in state.pitches:
            times = self.starts_by_pitch.get(pitch)
            if not times:
                result.append(0.0)
                continue
            index = bisect_right(times, t) - 1
            age = t - times[index] if index >= 0 else HIT_DECAY
            result.append(max(0.0, 1.0 - age / HIT_DECAY) if age < HIT_DECAY else 0.0)
        return tuple(result)


@dataclass
class StageViews:
    show: Show
    layout: StageLayout
    size: tuple[int, int]
    bars: BarGrid
    bar_starts: list[int]
    drum: DrumView | None = None
    pianos: tuple[PianoView | None, PianoView | None] = (None, None)
    chord: ChordView | None = None
    misc: MiscView | None = None

    @property
    def duration(self) -> float:
        return self.show.duration_s

    def bar_at_tick(self, tick: float):
        if not self.bars.bars:
            return None
        index = bisect_right(self.bar_starts, tick) - 1
        return self.bars.bars[min(max(0, index), len(self.bars.bars) - 1)]


def build_views(show: Show, size: tuple[int, int] = (1280, 720)) -> StageViews:
    song = show.song
    bars = BarGrid.build(song.ppq, song.timesigs, song.end_tick)
    views = StageViews(
        show=show,
        layout=stage_layout(*size),
        size=size,
        bars=bars,
        bar_starts=[b.start_tick for b in bars.bars],
    )
    if show.drum is not None:
        views.drum = DrumView.build(show.drum)
    if show.pianos[0] is not None:
        views.pianos = (PianoView.build(show.pianos[0]), views.pianos[1])
    if show.pianos[1] is not None:
        views.pianos = (views.pianos[0], PianoView.build(show.pianos[1]))
    if show.chord is not None:
        views.chord = ChordView.build(show.chord)
    if show.misc is not None:
        views.misc = MiscView.build(show.misc)
    return views


# --------------------------------------------------------------------------- #
# 顶栏
# --------------------------------------------------------------------------- #
def beat_position(show: Show, t: float) -> float:
    """拍位置，单位是「谱面上的拍」。

    分母决定一拍多长：4/4 的一拍是四分音符（= ppq 个 tick），6/8 的一拍是八分
    音符（= ppq/2）。恒按四分音符算的话，`x/8` 的曲子节拍器会慢一半。

    复合拍（6/8 通常按两拍挥）这里**没有**特殊处理，一律按分母算，行为可预期。
    """
    song = show.song
    tick = song.tempos.s_to_tick(max(0.0, t))
    seg = song.timesigs.at(tick)
    quarter_per_beat = 4 / seg.denominator
    return tick / (song.ppq * quarter_per_beat)


def bar_position(views: StageViews, t: float) -> tuple[int, int]:
    song = views.show.song
    tick = song.tempos.s_to_tick(max(0.0, t))
    bar = views.bar_at_tick(tick)
    if bar is None:
        return 0, 1
    span = max(1, bar.length_ticks)
    within = int((tick - bar.start_tick) / span * bar.numerator) + 1
    return bar.index + 1, min(bar.numerator, max(1, within))


def format_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes):02d}:{rest:04.1f}"


def draw_header(canvas: PilCanvas, views: StageViews, t: float, theme: Theme,
                rect: Rect, countdown: float | None = None) -> None:
    show = views.show
    song = show.song

    # 最右一格：平时是节拍器；等待开始时改显示倒计时数字。
    # 播放前的节拍器本来没有意义，借用它的位置可以保证任何文件名都不会被压到。
    # 后面那簇文字固定从 rect.right - 52 起算，所以两种情况都不会抖动。
    beat = beat_position(show, t)
    index = int(beat)
    phase = beat - index
    if countdown is not None and countdown > 0:
        canvas.text((rect.right, rect.cy), f"{ceil(countdown)}", 30,
                    theme.ink, anchor="rm", bold=True)
    else:
        pulse = 1.0 - phase / PULSE_DECAY if phase < PULSE_DECAY else 0.0
        glyph = "/" if index % 2 == 0 else "\\"
        glyph_size = 36 + 8 * max(0.0, pulse)
        canvas.text((rect.right, rect.cy), glyph, glyph_size, theme.ink, anchor="rm")
    x = rect.right - 52

    # 拍号与速度都取「当下这一刻」的值：中途转拍/变速时顶栏跟着变，才和卷帘里
    # 的小节号一致（小节切分本来就是按当时的拍号算的）。
    bpm = show.bpm_at(t)
    for text in (show.metadata["调"], show.timesig_at(t), f"BPM {bpm:.0f}"):
        width = canvas.text_width(text, 24)
        canvas.text((x, rect.cy), text, 24, theme.ink, anchor="rm")
        x -= width + 24
    cluster_left = x + 24

    # 顶栏左侧：用户填了标题就显示标题，否则显示文件名。
    # 右侧那簇文字先画，这里才知道还剩多宽——"UNDEFINED" 比原来的「未指定」长得多，
    # 不约束宽度就会和 BPM 撞在一起（长文件名的实测截图里确实撞过）。
    title = show.display_title
    available = max(40.0, cluster_left - rect.x - 14)
    title_size = canvas.fit_size(title, available, 26, 15)
    if canvas.text_width(title, title_size) > available:
        title = _ellipsize(canvas, title, available, title_size)
    canvas.text((rect.x, rect.cy), title, title_size, theme.ink, anchor="lm")

    canvas.hline(rect.x, rect.right, rect.bottom, theme.step(5), 1)


# --------------------------------------------------------------------------- #
# 面板外框
# --------------------------------------------------------------------------- #
def _ellipsize(canvas: PilCanvas, text: str, max_width: float,
               size: float) -> str:
    """缩字号也放不下时，从尾部截断并补上 ASCII 省略号。"""
    if canvas.text_width(text, size) <= max_width:
        return text
    suffix = "..."
    cut = text
    while cut and canvas.text_width(cut + suffix, size) > max_width:
        cut = cut[:-1]
    return (cut.rstrip() + suffix) if cut else ""


def _frame(canvas: PilCanvas, rect: Rect, theme: Theme) -> None:
    canvas.draw.rectangle(
        [round(rect.x), round(rect.y), round(rect.right) - 1, round(rect.bottom) - 1],
        outline=theme.step(4), width=1,
    )


def _wrap(canvas: PilCanvas, text: str, max_width: float, size: float,
          max_lines: int = 3) -> list[str]:
    """按宽度换行：英文按词断，中文（没有空格）按字断。"""
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        candidate = word if not current else current + " " + word
        if canvas.text_width(candidate, size) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
            if len(lines) >= max_lines:
                return lines
        # 单个词就超宽（中文名常见），硬切成几段
        while canvas.text_width(word, size) > max_width and len(word) > 1:
            cut = len(word)
            while cut > 1 and canvas.text_width(word[:cut], size) > max_width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
            if len(lines) >= max_lines:
                return lines
        current = word
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines


# --------------------------------------------------------------------------- #
# 鼓谱
# --------------------------------------------------------------------------- #
def _draw_drum(canvas: PilCanvas, view: DrumView, rect: Rect, t: float, theme: Theme) -> None:
    _frame(canvas, rect, theme)
    grid = view.panel.grid
    size = grid.size

    inner = rect.inset(6)
    cell = min(inner.w, inner.h) / size
    gap = max(1.5, cell * 0.06)
    ox = inner.x + (inner.w - cell * size) / 2
    oy = inner.y

    for slot in grid.slots:
        intensity = view.intensity(slot.row, slot.col, t)
        grow = gap / 2 - intensity * min(gap, cell * 0.30)
        x0 = ox + slot.col * cell + grow
        y0 = oy + slot.row * cell + grow
        x1 = ox + (slot.col + 1) * cell - grow
        y1 = oy + (slot.row + 1) * cell - grow

        if intensity <= 0:
            fill = theme.step(0)
        else:
            fill = Theme.mix(theme.step(0), theme.ink, intensity)
        canvas.draw.rectangle([round(x0), round(y0), round(x1) - 1, round(y1) - 1],
                              fill=fill, outline=theme.ink, width=1)

        if slot.name:
            # cell 是像素，字号是设计单位，所以要除掉 scale，避免双重缩放
            name_size = min(cell * 0.19 / canvas.scale, 14.0)
            name_size = max(8.0, name_size)
            lines = _wrap(canvas, slot.name, (x1 - x0) - 8, name_size)
            # 亮起来的格子里用底色写字，形成反白
            color = theme.bg if intensity > 0.55 else theme.ink
            line_h = name_size * 1.25
            top = (y0 + y1) / 2 - line_h * len(lines) / 2
            for i, line in enumerate(lines):
                canvas.text(((x0 + x1) / 2, top + line_h * (i + 0.5)), line,
                            name_size, color, anchor="mm")


# --------------------------------------------------------------------------- #
# 音名列（钢琴与和弦共用）
# --------------------------------------------------------------------------- #
def _draw_name_column(canvas: PilCanvas, names: tuple[str, ...], rect: Rect,
                      theme: Theme, pulses: tuple[float, ...] = ()) -> None:
    """左侧音名列。每个音名刚响起时按 NAME_PULSE 跳一下，与鼓格同款、幅度小些。"""
    canvas.vline(rect.right, rect.y, rect.bottom, theme.step(5), 1)
    if not names:
        return
    step = min(36.0 * canvas.scale, (rect.h - 16) / max(1, len(names)))
    base = min(30.0, step * 0.80 / canvas.scale)
    total = step * len(names)
    top = rect.y + (rect.h - total) / 2
    for index, name in enumerate(names):
        pulse = pulses[index] if index < len(pulses) else 0.0
        size = base * (1.0 + NAME_PULSE * pulse)
        # anchor 用左中：竖直方向绕行心对称放大，不会把整列往下推
        canvas.text((rect.x + 10, top + step * (index + 0.5)), name, size,
                    theme.ink, anchor="lm")


# --------------------------------------------------------------------------- #
# 卷帘（钢琴与和弦共用）
# --------------------------------------------------------------------------- #
def _draw_roll(
    canvas: PilCanvas,
    rect: Rect,
    view: PianoView,
    t: float,
    theme: Theme,
    *,
    title: str,
) -> None:
    screen = view.screen_at(t)
    if screen is None:
        return

    canvas.text((rect.x + 12, rect.y + 10), title, 15, theme.ink)

    # 这些是设计单位，必须乘 scale；否则 1080p 下页脚只有 20px，
    # 小节数字就会顶到面板边框上。
    title_h = 30.0 * canvas.scale
    footer_h = 22.0 * canvas.scale
    plot = Rect(rect.x + 12, rect.y + title_h, max(0.0, rect.w - 24),
                max(0.0, rect.h - title_h - footer_h))
    if plot.w <= 8 or plot.h <= 8:
        return

    span = max(1, screen.end_tick - screen.start_tick)

    def x_of(tick: float) -> float:
        return plot.x + plot.w * min(1.0, max(0.0, (tick - screen.start_tick) / span))

    # 小节线 + 小节号（贴在小节右端，垂直居中在页脚带里，不碰边框）
    footer_y = (plot.bottom + rect.bottom) / 2
    for bar_index, (bar_start, bar_end) in zip(screen.bars, screen.bar_spans):
        x = x_of(bar_start)
        if x > plot.x + 1:
            canvas.vline(x, plot.y, plot.bottom, theme.step(2), 1)
        canvas.text((x_of(bar_end) - 4, footer_y), str(bar_index + 1),
                    13, theme.step(3), anchor="rm")
    canvas.vline(plot.right, plot.y, plot.bottom, theme.step(2), 1)

    low, high = view.pitch_low, view.pitch_high
    pitch_span = max(1, high - low)
    note_h = max(4.0, plot.h / (pitch_span + 1) * 0.62)

    def y_of(pitch: int) -> float:
        return plot.bottom - (pitch - low) / pitch_span * plot.h

    for note in view.notes_by_screen.get(screen.index, ()):
        x0 = x_of(note.start_tick)
        x1 = x_of(note.end_tick)
        width = max(3.0, x1 - x0)
        y = y_of(note.pitch)
        # 只有「正在演奏」的音符亮起，其余一律暗淡（不区分已演奏/未演奏），
        # 也不再画空心描边——亮起靠实心色块。
        sounding = note.start_s <= t < note.end_s
        canvas.round_rect((x0, y - note_h / 2, x0 + width, y + note_h / 2),
                          note_h / 2,
                          fill=theme.ink if sounding else theme.step(2))


# --------------------------------------------------------------------------- #
# 钢琴控件
# --------------------------------------------------------------------------- #
def _draw_piano(canvas: PilCanvas, view: PianoView, rect: Rect, t: float,
                theme: Theme) -> None:
    _frame(canvas, rect, theme)
    names_w = min(NAMES_WIDTH * canvas.scale, rect.w * 0.20)
    names_rect = Rect(rect.x, rect.y, names_w, rect.h)
    _draw_name_column(canvas, view.names_at(t), names_rect, theme,
                      view.pulses_at(t))
    roll = Rect(rect.x + names_w + 1, rect.y, rect.w - names_w - 1, rect.h)
    _draw_roll(canvas, roll, view, t, theme, title=view.panel.track_name)


# --------------------------------------------------------------------------- #
# 十二平均律圆图
# --------------------------------------------------------------------------- #
def _draw_circle(canvas: PilCanvas, rect: Rect, segment: ChordSegment | None,
                 theme: Theme, ghost: ChordSegment | None = None) -> None:
    side = min(rect.w, rect.h) - 8
    if side < 40:
        return
    radius = side / 2 - 6
    center = (rect.cx, rect.cy)

    canvas.circle(center, radius, outline=theme.step(6), width=2)

    shown = segment if segment is not None else ghost
    dim = segment is None
    chord_pcs = set(shown.pitch_classes) if shown is not None else set()
    for pc in range(12):
        angle = radians(-90 + pc * 30)          # C 在正上方，顺时针
        dx, dy = cos(angle), sin(angle)
        active = pc in chord_pcs
        inner = 0.30 if active else 0.62
        color = theme.step(3) if dim else theme.ink
        canvas.line((center[0] + dx * radius * inner, center[1] + dy * radius * inner),
                    (center[0] + dx * radius, center[1] + dy * radius),
                    color if active else theme.step(2), 2 if active else 1)
        if active:
            # 音名放在两条刻度线**中间**（偏半格 = 15°），不要压在线上
            label_angle = radians(-90 + pc * 30 + 15)
            label_size = radius * 0.20 / canvas.scale
            canvas.text((center[0] + cos(label_angle) * radius * 0.76,
                         center[1] + sin(label_angle) * radius * 0.76),
                        PITCH_NAMES_SHARP[pc], label_size, color, anchor="mm")

    if shown is not None:
        text = shown.label or " ".join(shown.pitch_class_text.split())
        # 未命名的和弦要显示整组音级，可能很长，所以收窄一点免得压到圆周上的音名
        size = canvas.fit_size(text, radius * 1.15, radius * 0.30 / canvas.scale, 9)
        canvas.text(center, text, size,
                    theme.step(3) if dim else theme.ink, anchor="mm", bold=not dim)
    else:
        canvas.text(center, "-", radius * 0.32 / canvas.scale, theme.step(2), anchor="mm")


def _draw_chord(canvas: PilCanvas, view: ChordView, rect: Rect, t: float,
                theme: Theme) -> None:
    _frame(canvas, rect, theme)
    names_w = min(NAMES_WIDTH * canvas.scale, rect.w * 0.130)
    names_rect = Rect(rect.x, rect.y, names_w, rect.h)

    segment = view.current(t)
    names: tuple[str, ...] = ()
    pulses: tuple[float, ...] = ()
    if view.roll_view is not None:
        names = view.roll_view.names_at(t)
        pulses = view.roll_view.pulses_at(t)
    _draw_name_column(canvas, names, names_rect, theme, pulses)

    circle_w = min(rect.h - 10, 215.0 * canvas.scale)
    circle_rect = Rect(rect.right - circle_w - 6, rect.y + 4, circle_w, rect.h - 8)
    _draw_circle(canvas, circle_rect, segment, theme,
                 ghost=view.previous(t) if segment is None else None)

    if view.roll_view is not None:
        roll = Rect(rect.x + names_w + 1, rect.y,
                    max(0.0, circle_rect.x - rect.x - names_w - 8), rect.h)
        _draw_roll(canvas, roll, view.roll_view, t, theme,
                   title=view.panel.track_name)


# --------------------------------------------------------------------------- #
# 杂项
# --------------------------------------------------------------------------- #
def _pitch_fraction(pitch: int, low: int, high: int) -> float:
    """音高在 [low, high] 里的归一化位置：音高越高越靠右。"""
    if high <= low:
        return 0.5
    return min(1.0, max(0.0, (pitch - low) / (high - low)))


def _draw_misc(canvas: PilCanvas, view: MiscView, rect: Rect, t: float,
               theme: Theme) -> None:
    _frame(canvas, rect, theme)
    rows, groups = 4, 2
    row_h = rect.h / rows
    group_w = rect.w / groups

    for row in range(1, rows):
        canvas.hline(rect.x, rect.right, rect.y + row * row_h, theme.step(2), 1)
    canvas.vline(rect.x + group_w, rect.y, rect.bottom, theme.step(5), 1)

    for index in range(rows * groups):
        row, column = divmod(index, groups)
        cell = Rect(rect.x + column * group_w, rect.y + row * row_h, group_w, row_h)
        name_w = group_w * 0.46
        canvas.vline(cell.x + name_w, cell.y + 4, cell.bottom - 4, theme.step(1), 1)

        if index >= len(view.items):
            continue
        item = view.items[index]
        name_size = canvas.fit_size(item.name, name_w - 10, 13, 8)
        canvas.text((cell.x + 5, cell.y + 4), item.name, name_size, theme.step(4))

        # 左框：一条音高轴 + 正在发声的音，音高越高越靠右，与音符同步跳动
        axis = Rect(cell.x + 6, cell.y + 18, name_w - 12, max(0.0, cell.h - 24))
        if axis.w > 12 and axis.h > 6:
            middle = axis.cy
            canvas.hline(axis.x, axis.right, middle, theme.step(1), 1)
            inset = 4.0 * canvas.scale
            span = max(1.0, axis.w - 2 * inset)
            for pitch, pulse in item.active_at(t):
                fraction = _pitch_fraction(pitch, view.pitch_low, view.pitch_high)
                x = axis.x + inset + span * fraction
                radius = (2.6 + 2.2 * pulse) * canvas.scale
                canvas.circle((x, middle), radius, fill=theme.ink)

        names = item.names_at(t)
        if not names:
            continue
        area = group_w - name_w - 12
        cx = cell.x + name_w + area / 2 + 5
        cy = cell.y + 10 + (cell.h - 10) / 2
        content = " ".join(names)
        # 整行按最强的那个音名跳一下（这一格只有一个文本块，逐字排版会抖动）
        pulse = item.pulse_at(t)
        size = canvas.fit_size(content, area, 26 * (1.0 + NAME_PULSE * pulse), 9)
        if canvas.text_width(content, size) > area and len(names) > 1:
            # 一行放不下就折成两行，避免压到隔壁槽位
            half = (len(names) + 1) // 2
            line1, line2 = " ".join(names[:half]), " ".join(names[half:])
            size = min(canvas.fit_size(line1, area, 22, 9),
                       canvas.fit_size(line2, area, 22, 9))
            line_h = size * 1.15
            canvas.text((cx, cy - line_h / 2), line1, size, theme.ink, anchor="mm")
            canvas.text((cx, cy + line_h / 2), line2, size, theme.ink, anchor="mm")
        else:
            canvas.text((cx, cy), content, size, theme.ink, anchor="mm")


# --------------------------------------------------------------------------- #
# 总入口
# --------------------------------------------------------------------------- #
def draw_stage(canvas: PilCanvas, views: StageViews, t: float, theme: Theme,
               layout: StageLayout | None = None,
               countdown: float | None = None) -> None:
    layout = layout or views.layout
    draw_header(canvas, views, t, theme, layout.header, countdown)

    if views.drum is not None:
        _draw_drum(canvas, views.drum, layout.drum, t, theme)
    if views.pianos[0] is not None:
        _draw_piano(canvas, views.pianos[0], layout.piano1, t, theme)
    if views.pianos[1] is not None:
        _draw_piano(canvas, views.pianos[1], layout.piano2, t, theme)
    if views.chord is not None:
        _draw_chord(canvas, views.chord, layout.chord, t, theme)
    if views.misc is not None:
        _draw_misc(canvas, views.misc, layout.misc, t, theme)


def sample_times(views: StageViews, shots: int, *, start: float = 0.0,
                 end: float | None = None) -> list[float]:
    span_end = views.duration if end is None else end
    if shots <= 1:
        return [start]
    step = (span_end - start) / shots
    return [start + step * (i + 0.5) for i in range(shots)]
