"""把 Song / Show 打成可读报告或 JSON。CLI 与测试共用。"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

from .model import Song, pitch_name
from .show import (
    ChordPanel,
    DrumPanel,
    MiscPanel,
    PianoPanel,
    Show,
    SLOT_CHORD,
    SLOT_DRUM,
    SLOT_MISC,
    SLOT_PIANO1,
    SLOT_PIANO2,
)


def _dur_stats(values: list[float]) -> str:
    if not values:
        return "—"
    values = sorted(values)
    return "min %.3f / 中位 %.3f / max %.3f s" % (
        values[0], values[len(values) // 2], values[-1])


# --------------------------------------------------------------------------- #
# Song
# --------------------------------------------------------------------------- #
def text_report(song: Song) -> str:
    lines: list[str] = []
    add = lines.append

    add("== 文件 ==")
    add(f"  文件名        : {song.filename}")
    add(f"  format        : {song.format}")
    add(f"  ticks/beat    : {song.ppq}")
    add(f"  轨道数        : {song.track_count}（有音符 {len(song.playable_tracks)}）")
    add(f"  音符总数      : {song.note_total}")
    add(f"  时长          : {song.duration_s:.3f} s")
    add(f"  结束 tick     : {song.end_tick}")

    add("")
    add("== 元数据 ==")
    add(f"  调            : {song.key if song.key is not None else '（文件未提供）'}")
    add(f"  拍号          : {song.timesigs.display}")
    add(f"  速度          : {song.bpm_display}")
    if song.tempo_change_count > 1:
        for sec, bpm in song.tempos.tempo_changes():
            add(f"      @ {sec:8.3f}s → {bpm:7.2f} BPM")

    add("")
    add("== 轨道（绑定用这个序号）==")
    for track in song.tracks:
        add("")
        add(f"-- 轨道 {track.index}（源轨 {track.source_track}）--")
        enc = "" if track.name_encoding in ("ascii", "utf-8", "already-unicode") else f"  [编码 {track.name_encoding}]"
        add(f"  名称      : {track.name!r}{enc}")
        if track.name_raw and track.name_raw != track.name:
            add(f"  原始       : {track.name_raw!r}")
        add(f"  通道      : {list(track.channels) or '（无）'}")
        add(f"  音色      : {track.program if track.program is not None else '（文件未指定）'}")
        add(f"  打击乐轨  : {'是' if track.is_drum else '否'}")
        add(f"  音符数    : {track.note_count}")
        rng = track.pitch_range
        if rng:
            add(f"  音域      : {rng[0]}..{rng[1]}（{pitch_name(rng[0])}..{pitch_name(rng[1])}）")
            add(f"  峰值复音  : {track.peak_polyphony}")
            add(f"  音符长度  : {_dur_stats([n.duration_s for n in track.notes])}")
        for warning in track.warnings:
            add(f"  ! {warning}")

    if song.warnings:
        add("")
        add("== 提醒 ==")
        for warning in song.warnings:
            add(f"  ! {warning}")

    return "\n".join(lines)


def to_json(song: Song) -> dict[str, Any]:
    data = dataclasses.asdict(song)
    for track in data["tracks"]:
        track["notes"] = [
            {
                "pitch": n["pitch"],
                "name": pitch_name(n["pitch"]),
                "channel": n["channel"],
                "start_tick": n["start_tick"],
                "end_tick": n["end_tick"],
                "start_s": round(n["start_s"], 6),
                "end_s": round(n["end_s"], 6),
            }
            for n in track["notes"]
        ]
    return data


def dumps_json(song: Song, *, indent: int | None = 2) -> str:
    return json.dumps(to_json(song), ensure_ascii=False, indent=indent)


# --------------------------------------------------------------------------- #
# Show
# --------------------------------------------------------------------------- #
def _piano_lines(panel: PianoPanel) -> list[str]:
    bars = sum(len(s.bars) for s in panel.screens)
    peak = max(panel.notes_per_screen) if panel.notes_per_screen else 0
    lines = [
        f"  轨道      : {panel.track_index}「{panel.track_name}」",
        f"  小节/屏   : 共 {bars} 小节，{len(panel.screens)} 屏，每屏 {panel.bars_per_screen} 小节",
        f"  放置音符  : {len(panel.notes)} 个（含跨屏续画，最多一屏 {peak} 个）",
        f"  音名状态  : {len(panel.name_states)} 次变化",
    ]
    if panel.name_states:
        mid = panel.name_states[len(panel.name_states) // 2]
        lines.append(f"  音名样例  : {' '.join(mid.names)}（@ {mid.seconds:.2f}s）")
    return lines


def show_report(show: Show) -> str:
    lines: list[str] = []
    add = lines.append

    add("== 元数据区 ==")
    for key, value in show.metadata.items():
        add(f"  {key:6s} : {value}")
    add(f"  总时长 : {show.duration_s:.3f} s")
    add(f"  已绑定 : {len(show.assignment.tracks())} 条轨道")

    if show.drum is not None:
        panel = show.drum
        pattern = panel.pattern
        grid = panel.grid
        notes = pattern.distinct_notes
        span = f"{notes[0]}–{notes[-1]}" if notes else "—"
        add("")
        add(f"== 鼓谱 · 轨道 {panel.track_index}「{panel.track_name}」==")
        add(f"  规格      : {grid.label()}（{grid.cell_count} 格）· "
            f"实际占用 {len(notes)} 个音名（GM {span}）")
        add(f"  用到格子  : {pattern.used_cells} / {grid.cell_count}")
        add(f"  击打次数  : {pattern.hit_count}")
        if pattern.unknown_total:
            detail = "、".join(f"{note}×{count}" for note, count in pattern.unknown_notes[:8])
            add(f"  表外音符  : {pattern.unknown_total} 次被忽略（{detail}）")
        else:
            add("  表外音符  : 无")

    for slot, panel in ((SLOT_PIANO1, show.pianos[0]), (SLOT_PIANO2, show.pianos[1])):
        if panel is None:
            continue
        add("")
        add(f"== 钢琴 {slot[-1]} ==")
        lines.extend(_piano_lines(panel))

    if show.chord is not None:
        panel = show.chord
        total = len(panel.segments)
        add("")
        add(f"== 和弦 · 轨道 {panel.track_index}「{panel.track_name}」==")
        add(f"  和声段    : {total} 段（识别出和弦 {total - panel.unnamed}，"
            f"只有音级集合 {panel.unnamed}）")
        if total:
            add(f"  段内重击  : {sum(s.reattacks for s in panel.segments)} 次被合并进同一段")
            add("  前 10 段  :")
            for segment in panel.segments[:10]:
                label = segment.label or f"（{segment.pitch_class_text}）"
                add(f"    {segment.start_s:7.2f}s 起  {segment.end_s:7.2f}s 止  "
                    f"{label:10s} 重击 {segment.reattacks}")

    if show.misc is not None:
        panel = show.misc
        add("")
        add(f"== 杂项 · {len(panel.instruments)} / 8 个乐器 ==")
        for instrument in panel.instruments:
            add(f"  轨道 {instrument.track_index:>2}「{instrument.name}」"
                f"  {instrument.note_count} 音符，"
                f"{len(instrument.name_states)} 次音名变化")

    if show.warnings:
        add("")
        add("== 提醒 ==")
        for warning in show.warnings:
            add(f"  ! {warning}")

    return "\n".join(lines)


def show_summary(show: Show) -> dict[str, Any]:
    """紧凑的机读摘要——不是完整事件表，只够校验编译结果。"""
    slots: dict[str, Any] = {}

    if show.drum is not None:
        panel = show.drum
        slots[SLOT_DRUM] = {
            "track_index": panel.track_index,
            "track_name": panel.track_name,
            "grid": panel.grid.label(),
            "hits": panel.pattern.hit_count,
            "used_cells": panel.pattern.used_cells,
            "unknown_total": panel.pattern.unknown_total,
        }

    pianos = {}
    for slot, panel in ((SLOT_PIANO1, show.pianos[0]), (SLOT_PIANO2, show.pianos[1])):
        if panel is None:
            continue
        pianos[slot] = {
            "track_index": panel.track_index,
            "track_name": panel.track_name,
            "screens": len(panel.screens),
            "placed_notes": len(panel.notes),
            "name_states": len(panel.name_states),
        }
    slots["pianos"] = pianos

    if show.chord is not None:
        panel = show.chord
        slots[SLOT_CHORD] = {
            "track_index": panel.track_index,
            "track_name": panel.track_name,
            "segments": len(panel.segments),
            "named": len(panel.segments) - panel.unnamed,
            "unnamed": panel.unnamed,
            "first_labels": [s.label or s.pitch_class_text for s in panel.segments[:8]],
        }

    if show.misc is not None:
        slots[SLOT_MISC] = [
            {
                "track_index": instrument.track_index,
                "track_name": instrument.name,
                "note_count": instrument.note_count,
                "name_states": len(instrument.name_states),
            }
            for instrument in show.misc.instruments
        ]

    assignment = show.assignment
    return {
        "metadata": show.metadata,
        "duration_s": round(show.duration_s, 6),
        "settings": dataclasses.asdict(show.settings),
        "assignment": {
            "drum": assignment.drum,
            "piano1": assignment.piano1,
            "piano2": assignment.piano2,
            "chord": assignment.chord,
            "misc": list(assignment.misc),
            "labels": dict(assignment.labels),
        },
        "slots": slots,
        "warnings": list(show.warnings),
    }


def dumps_show_json(show: Show, *, indent: int | None = 2) -> str:
    return json.dumps(show_summary(show), ensure_ascii=False, indent=indent)
