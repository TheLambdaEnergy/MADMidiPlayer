"""唯一接触 mido 的地方：把 .mid 读成 model.Song。

为什么只用 mido 的「读」这一层：
* format 0/1、running status、变长量、SysEx 这些边缘情况 mido 已经踩过坑，
  自己重写性价比低；
* 但它按 SMF 规范用 latin-1 解文本（中文轨道名必乱码），且只给 Message 对象
  流。所以这里做三件事：修编码、自己配对 note on/off、换成紧凑的数据模型。

将来若要摆脱 mido，只需替换本文件，上层无感。
"""

from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path

import mido

from .model import (
    KeySignature,
    Note,
    Song,
    TempoMap,
    TimeSignatureMap,
    Track,
)
from .textfix import decode_meta_text

#: GM 打击乐通道（0 起算，即人们常说的第 10 通道）
DRUM_CHANNEL = 9


class MidiLoadError(Exception):
    """加载失败，消息已是可以直接显示给用户的中文。"""


def load(path: str | Path) -> Song:
    """读取 MIDI 文件。失败时抛 :class:`MidiLoadError`。"""
    p = Path(path)
    if not p.exists():
        raise MidiLoadError(f"找不到文件：{p}")
    if p.is_dir():
        raise MidiLoadError(f"这是一个文件夹，不是 MIDI 文件：{p}")

    _install_tolerant_meta()
    try:
        mid = mido.MidiFile(str(p))
    except Exception as exc:  # mido 的异常类型不稳定，统一转成可读消息
        raise MidiLoadError(
            f"「{p.name}」不是可解析的 MIDI 文件（{type(exc).__name__}: {exc}）"
        ) from exc

    return _build_song(p, mid)


def _install_tolerant_meta() -> None:
    """让 mido 容忍字段不足的 meta 事件。

    mido 1.3.3 解码 ``key_signature`` 时直接取 ``data[0]``，遇到长度为 0 的元
    事件就抛 ``IndexError``，整首歌直接读不进来。真实文件里这种畸形事件并不罕
    见（实测 TH08 那份 ZUN 的 MIDI 就是）。

    这里把 ``midifiles.build_meta_message`` 包一层：解析失败就退化成
    ``UnknownMetaMessage``，后续按未知事件忽略，不牵连其它轨道。幂等。
    """
    from mido.midifiles import midifiles as _module
    from mido.midifiles.meta import UnknownMetaMessage

    original = _module.build_meta_message
    if getattr(original, "_midivis_tolerant", False):
        return

    def tolerant(meta_type, data, delta=0):
        try:
            return original(meta_type, data, delta)
        except Exception:
            return UnknownMetaMessage(type_byte=meta_type, data=bytes(data), time=delta)

    tolerant._midivis_tolerant = True          # type: ignore[attr-defined]
    _module.build_meta_message = tolerant      # type: ignore[assignment]


# --------------------------------------------------------------------------- #
def _build_song(p: Path, mid: mido.MidiFile) -> Song:
    warnings: list[str] = []
    fmt = getattr(mid, "type", 0)
    if fmt == 2:
        raise MidiLoadError(
            "不支持 format 2 的 MIDI 文件（它把多条轨道当作互不同步的独立序列，"
            "无法做统一时间轴）。"
        )
    if fmt not in (0, 1):
        warnings.append(f"未知的 MIDI format {fmt}，按 format 1 处理。")
        fmt = 1

    ppq = mid.ticks_per_beat or 480

    tempo_events: list[tuple[int, int]] = []
    timesig_events: list[tuple[int, int, int]] = []
    key_events: list[tuple[int, str]] = []

    for tr in mid.tracks:
        tick = 0
        for msg in tr:
            tick += msg.time
            if not msg.is_meta:
                continue
            if msg.type == "set_tempo":
                tempo_events.append((tick, msg.tempo))
            elif msg.type == "time_signature":
                timesig_events.append((tick, msg.numerator, msg.denominator))
            elif msg.type == "key_signature":
                key_events.append((tick, msg.key))

    tempos = TempoMap.build(ppq, tempo_events)
    timesigs = TimeSignatureMap.build(ppq, timesig_events)
    key = KeySignature.parse(sorted(key_events, key=lambda e: e[0])[0][1]) if key_events else None
    if key is None:
        warnings.append("文件没有调号信息，主调需要用户手动指定。")

    tracks: list[Track] = []
    end_tick = 0

    for src_index, tr in enumerate(mid.tracks):
        scanned = _scan_track(tr, src_index)
        end_tick = max(end_tick, scanned.raw_end_tick)

        if fmt == 0 and len(scanned.raw_notes_channels()) > 1:
            # format 0 把所有东西塞进一条轨：按通道拆成伪轨，否则无法分别绑定
            groups: dict[int, list[tuple[int, int, int, int]]] = defaultdict(list)
            for note in scanned.raw_notes:
                groups[note[1]].append(note)
            for ch in sorted(groups):
                tracks.append(
                    _make_track(
                        index=len(tracks),
                        source_track=src_index,
                        name=scanned.name,
                        name_raw=scanned.name_raw,
                        name_encoding=scanned.name_encoding,
                        program=scanned.program_for_channel(ch),
                        channels=(ch,),
                        raw_notes=groups[ch],
                        tempos=tempos,
                        extra_warnings=scanned.track_warnings + (
                            f"format 0 文件：已把通道 {ch + 1} 拆成独立轨道。",
                        ),
                    )
                )
            if len(groups) > 1:
                warnings.append(
                    f"format 0 文件，轨道 {src_index} 按通道拆成了 {len(groups)} 条轨道。"
                )
        else:
            tracks.append(
                _make_track(
                    index=len(tracks),
                    source_track=src_index,
                    name=scanned.name,
                    name_raw=scanned.name_raw,
                    name_encoding=scanned.name_encoding,
                    program=scanned.program,
                    channels=tuple(sorted(scanned.channels)),
                    raw_notes=scanned.raw_notes,
                    tempos=tempos,
                    extra_warnings=scanned.track_warnings,
                )
            )

    if not tracks:
        warnings.append("这个文件里没有任何轨道。")
    if sum(t.note_count for t in tracks) == 0:
        warnings.append("这个文件里没有任何音符。")

    return Song(
        path=str(p),
        filename=p.name,
        format=fmt,
        ppq=ppq,
        end_tick=end_tick,
        duration_s=tempos.tick_to_s(end_tick),
        tempos=tempos,
        timesigs=timesigs,
        key=key,
        tracks=tuple(tracks),
        warnings=tuple(warnings),
    )


# --------------------------------------------------------------------------- #
class _Scanned:
    """一条原始轨道扫完后的中间结果。"""

    __slots__ = (
        "source_track", "name", "name_raw", "name_encoding",
        "channels", "programs", "raw_notes", "raw_end_tick", "track_warnings",
    )

    def __init__(self) -> None:
        self.source_track = 0
        self.name = ""
        self.name_raw = ""
        self.name_encoding = "ascii"
        self.channels: set[int] = set()
        self.programs: dict[int | None, int] = {}
        self.raw_notes: list[tuple[int, int, int, int]] = []  # (pitch, ch, start_tick, end_tick)
        self.raw_end_tick = 0
        self.track_warnings: tuple[str, ...] = ()

    def raw_notes_channels(self) -> set[int]:
        return {n[1] for n in self.raw_notes}

    def program_for_channel(self, channel: int) -> int | None:
        return self.programs.get(channel, self.programs.get(None))

    @property
    def program(self) -> int | None:
        if not self.programs:
            return None
        # 优先取「不绑定通道」的那个 program_change，否则取最小的通道
        if len(self.programs) == 1:
            return next(iter(self.programs.values()))
        return self.programs[min(k for k in self.programs if k is not None)]


def _scan_track(tr, source_index: int) -> _Scanned:
    """扫一条轨道：配对一个音的开与关，收集通道/音色/名字。"""
    out = _Scanned()
    out.source_track = source_index

    # (channel, pitch) → 待关闭的起始 tick 队列。
    # 用 FIFO：同音高重叠时（踩踏板、两条独立声部），先按下先松开更接近原意。
    active: dict[tuple[int, int], deque[int]] = defaultdict(deque)
    orphan_off = 0
    zero_length = 0
    tick = 0
    name_seen = False

    for msg in tr:
        tick += msg.time
        if msg.is_meta:
            if msg.type == "track_name" and not name_seen:
                out.name_raw = msg.name
                out.name, out.name_encoding = decode_meta_text(msg.name)
                name_seen = True
            continue

        # SysEx 之类的消息没有 channel，直接丢弃——我们只关心音符与音色
        channel = getattr(msg, "channel", None)
        if channel is None:
            continue

        out.channels.add(channel)
        if msg.type == "program_change":
            current = out.programs.get(channel)
            if current is None:
                out.programs[channel] = msg.program
        elif msg.type == "note_on" and msg.velocity > 0:
            active[(channel, msg.note)].append(tick)
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            queue = active.get((channel, msg.note))
            if not queue:
                orphan_off += 1
                continue
            start = queue.popleft()
            if tick > start:
                out.raw_notes.append((msg.note, channel, start, tick))
            else:
                zero_length += 1

    out.raw_end_tick = tick

    unclosed = 0
    for (channel, pitch), queue in active.items():
        while queue:
            start = queue.popleft()
            unclosed += 1
            # 没有 note off：截断到轨道末尾，别丢掉这个音
            if out.raw_end_tick > start:
                out.raw_notes.append((pitch, channel, start, out.raw_end_tick))

    problems: list[str] = []
    if orphan_off:
        problems.append(f"{orphan_off} 个 note off 没有对应的 note on，已忽略。")
    if unclosed:
        problems.append(f"{unclosed} 个音没有 note off，已截断到轨道末尾。")
    if zero_length:
        problems.append(f"{zero_length} 个音长度为零，已忽略。")
    out.track_warnings = tuple(problems)
    return out


def _make_track(
    *,
    index: int,
    source_track: int,
    name: str,
    name_raw: str,
    name_encoding: str,
    program: int | None,
    channels: tuple[int, ...],
    raw_notes: list[tuple[int, int, int, int]],
    tempos: TempoMap,
    extra_warnings: tuple[str, ...] = (),
) -> Track:
    notes = tuple(
        sorted(
            (
                Note(
                    pitch=pitch,
                    channel=channel,
                    start_tick=start,
                    end_tick=end,
                    start_s=tempos.tick_to_s(start),
                    end_s=tempos.tick_to_s(end),
                )
                for pitch, channel, start, end in raw_notes
            ),
            key=lambda n: (n.start_tick, n.pitch),
        )
    )

    return Track(
        index=index,
        source_track=source_track,
        name=name,
        name_raw=name_raw,
        name_encoding=name_encoding,
        program=program,
        channels=channels,
        notes=notes,
        is_drum=DRUM_CHANNEL in channels,
        peak_polyphony=_peak_polyphony(notes),
        warnings=extra_warnings,
    )


def _peak_polyphony(notes: tuple[Note, ...]) -> int:
    if not notes:
        return 0
    # 同一 tick 上「先结束再开始」，否则首尾相接的两个音会被算成重叠
    events: list[tuple[int, int]] = []
    for note in notes:
        events.append((note.start_tick, 1))
        events.append((note.end_tick, -1))
    events.sort(key=lambda e: (e[0], e[1]))
    current = peak = 0
    for _, delta in events:
        current += delta
        if current > peak:
            peak = current
    return peak
