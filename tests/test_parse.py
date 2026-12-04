"""解析层测试。pytest 不是必需依赖，直接用标准库 unittest：

    python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import os
import struct
import tempfile
import unittest

import mido

from midivis.midi_io import MidiLoadError, load
from midivis.model import (
    KeySignature,
    Note,
    TempoMap,
    TimeSignatureMap,
    pitch_name,
)
from midivis.textfix import decode_meta_text

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "example.mid")


def _mojibake(text: str) -> str:
    """模拟第三方工具写进 MIDI 的 UTF-8 文本：mido 写 meta 时用 latin-1，
    所以要先把它降成 latin-1 可表示的「假字符」。"""
    return text.encode("utf-8").decode("latin-1")


class TempMidiMixin:
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def path(self, name: str) -> str:
        return os.path.join(self._tmp.name, name)

    def save(self, name: str, mid: mido.MidiFile) -> str:
        target = self.path(name)
        mid.save(target)
        return target

    def save_bytes(self, name: str, data: bytes) -> str:
        target = self.path(name)
        with open(target, "wb") as fh:
            fh.write(data)
        return target


# --------------------------------------------------------------------------- #
class TestTextFix(unittest.TestCase):
    def test_utf8_chinese(self) -> None:
        raw = "钢琴".encode("utf-8")
        text, enc = decode_meta_text(raw.decode("latin-1"))
        self.assertEqual(text, "钢琴")
        self.assertEqual(enc, "utf-8")

    def test_gbk_chinese(self) -> None:
        raw = "钢琴".encode("gbk")
        text, enc = decode_meta_text(raw.decode("latin-1"))
        self.assertEqual(text, "钢琴")
        self.assertIn(enc, ("gb18030", "big5"))  # GBK 落在 GB18030 里

    def test_ascii(self) -> None:
        text, enc = decode_meta_text("Piano")
        self.assertEqual((text, enc), ("Piano", "ascii"))

    def test_latin1_only(self) -> None:
        text, enc = decode_meta_text("Café")
        self.assertEqual(text, "Café")
        self.assertEqual(enc, "latin-1")

    def test_isolated_high_byte_stays_latin1(self) -> None:
        # 真实样本里的坑：ñ 只有一个字节 0xF1，早期版本会把它当 GBK 解成「駃」
        name = "MIDI By: Karl Zuñiga"
        text, enc = decode_meta_text(name)
        self.assertEqual(text, name)
        self.assertEqual(enc, "latin-1")

    def test_utf8_beats_cjk_decoders(self) -> None:
        raw = "测试轨道".encode("utf-8")
        text, enc = decode_meta_text(raw.decode("latin-1"))
        self.assertEqual((text, enc), ("测试轨道", "utf-8"))


class TestModelMath(unittest.TestCase):
    def test_pitch_name(self) -> None:
        self.assertEqual(pitch_name(60), "C4")
        self.assertEqual(pitch_name(61), "C#4")
        self.assertEqual(pitch_name(21), "A0")
        self.assertEqual(pitch_name(108), "C8")
        self.assertEqual(pitch_name(61, flats=True), "Db4")

    def test_tempo_map_single(self) -> None:
        tm = TempoMap.build(480, [(0, 500_000)])
        self.assertAlmostEqual(tm.tick_to_s(0), 0.0)
        self.assertAlmostEqual(tm.tick_to_s(480), 0.5)
        self.assertAlmostEqual(tm.bpm_at_start, 120.0)

    def test_tempo_map_change(self) -> None:
        tm = TempoMap.build(480, [(0, 500_000), (960, 1_000_000)])
        self.assertAlmostEqual(tm.tick_to_s(960), 1.0)
        self.assertAlmostEqual(tm.tick_to_s(1440), 2.0)          # 第二段 60 BPM
        self.assertAlmostEqual(tm.s_to_tick(1.5), 1200.0)
        self.assertEqual(tm.tempo_changes(), [(0.0, 120.0), (1.0, 60.0)])

    def test_tempo_map_without_initial_event(self) -> None:
        # 第一个速度事件不在 tick 0：之前的部分应按规范默认 120 BPM
        tm = TempoMap.build(480, [(960, 1_000_000)])
        self.assertAlmostEqual(tm.tick_to_s(960), 1.0)
        self.assertAlmostEqual(tm.bpm_at_start, 120.0)

    def test_time_signature(self) -> None:
        ts = TimeSignatureMap.build(480, [(0, 3, 4)])
        self.assertEqual(ts.display, "3/4")
        self.assertAlmostEqual(ts.bar_ticks(0), 1440.0)

    def test_key_signature(self) -> None:
        self.assertEqual(KeySignature.parse("C").fifths, 0)
        self.assertFalse(KeySignature.parse("C").prefers_flats)
        minor = KeySignature.parse("F#m")
        self.assertEqual((minor.tonic, minor.mode, minor.fifths), ("F#", "minor", 6))
        self.assertTrue(KeySignature.parse("Bb").prefers_flats)
        self.assertEqual(str(KeySignature.parse("Eb")), "Eb大调")

    def test_peak_polyphony_ignores_touching_notes(self) -> None:
        # 首尾相接不应算作重叠
        from midivis.midi_io import _peak_polyphony

        a = Note(pitch=60, channel=0, start_tick=0, end_tick=480, start_s=0.0, end_s=0.5)
        b = Note(pitch=62, channel=0, start_tick=480, end_tick=960, start_s=0.5, end_s=1.0)
        self.assertEqual(_peak_polyphony((a, b)), 1)


# --------------------------------------------------------------------------- #
class TestExampleFile(unittest.TestCase):
    """对着真实样本锁定数字，防止回归。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")
        cls.song = load(EXAMPLE)

    def test_header(self) -> None:
        self.assertEqual(self.song.format, 1)
        self.assertEqual(self.song.ppq, 480)
        self.assertEqual(self.song.track_count, 2)
        self.assertEqual(self.song.note_total, 60)
        self.assertEqual(self.song.end_tick, 30720)
        self.assertAlmostEqual(self.song.duration_s, 21.818181, places=4)

    def test_metadata(self) -> None:
        self.assertEqual(str(self.song.key), "C大调")
        self.assertEqual(self.song.timesigs.display, "4/4")
        # 文件里存的是整数微秒/四分音符，反算 BPM 有约 5e-5 的舍入误差
        self.assertAlmostEqual(self.song.tempos.bpm_at_start, 176.0, places=3)
        self.assertEqual(self.song.tempo_change_count, 1)

    def test_track0(self) -> None:
        track = self.song.tracks[0]
        self.assertEqual(track.name, "钢琴")           # 编码修复的回归锚点
        self.assertEqual(track.name_encoding, "utf-8")
        self.assertEqual(track.note_count, 46)
        self.assertEqual(track.pitch_range, (62, 86))
        self.assertEqual(track.peak_polyphony, 4)
        self.assertEqual(track.program, 0)
        self.assertFalse(track.is_drum)
        self.assertEqual(track.channels, (0,))
        self.assertEqual(track.warnings, ())

    def test_track1_has_no_program_change(self) -> None:
        track = self.song.tracks[1]
        self.assertEqual(track.note_count, 14)
        self.assertEqual(track.pitch_range, (67, 74))
        self.assertEqual(track.peak_polyphony, 2)
        self.assertIsNone(track.program)               # 文件没写音色，不能瞎猜
        self.assertAlmostEqual(track.notes[0].start_s, 11.590909, places=4)

    def test_notes_are_sorted_and_consistent(self) -> None:
        for track in self.song.tracks:
            starts = [n.start_tick for n in track.notes]
            self.assertEqual(starts, sorted(starts))
            for note in track.notes:
                self.assertGreater(note.end_tick, note.start_tick)
                self.assertLessEqual(note.end_s, self.song.duration_s + 1e-6)

    def test_no_drums(self) -> None:
        self.assertFalse(any(t.is_drum for t in self.song.tracks))


# --------------------------------------------------------------------------- #
class TestRealWorldFile(unittest.TestCase):
    """真实的多轨工程文件（22 轨 / 3.9 万音符 / 8.5 分钟）。

    它同时锁住三件事：鼓轨自动识别、latin-1 与 GBK 编码的区分、大文件性能。
    """

    PATTERN = "TFM0-010b_07.強欲な獣のメメント - (Karl Zuñiga).mid"

    @classmethod
    def setUpClass(cls) -> None:
        path = os.path.join(os.path.dirname(EXAMPLE), cls.PATTERN)
        if not os.path.exists(path):
            raise unittest.SkipTest("真实样本文件不在仓库里")
        cls.song = load(path)

    def test_header(self) -> None:
        self.assertEqual(self.song.format, 1)
        self.assertEqual(self.song.ppq, 96)
        self.assertEqual(self.song.track_count, 22)
        self.assertEqual(len(self.song.playable_tracks), 15)   # 其余是自动化空轨
        self.assertEqual(self.song.note_total, 39126)
        self.assertEqual(self.song.end_tick, 136705)
        self.assertAlmostEqual(self.song.duration_s, 508.575, places=2)

    def test_missing_key_is_reported(self) -> None:
        self.assertIsNone(self.song.key)
        self.assertTrue(any("调号" in w for w in self.song.warnings))

    def test_drum_track_detected(self) -> None:
        drums = self.song.tracks[2]
        self.assertTrue(drums.is_drum)
        self.assertEqual(drums.channels, (9,))
        self.assertEqual(drums.note_count, 7458)
        self.assertEqual(drums.pitch_range, (36, 51))

    def test_latin1_name_not_stolen_by_gbk(self) -> None:
        track = self.song.tracks[21]
        self.assertEqual(track.name, "MIDI By: Karl Zuñiga")
        self.assertEqual(track.name_encoding, "latin-1")

    def test_polyphony_fits_note_name_cap(self) -> None:
        # design.txt 里「同时发声大概率不超过七个」在这份文件里成立
        self.assertLessEqual(max(t.peak_polyphony for t in self.song.tracks), 7)


# --------------------------------------------------------------------------- #
class TestSyntheticFiles(TempMidiMixin, unittest.TestCase):
    def _simple(self, name: str = "简单.mid") -> mido.MidiFile:
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.MetaMessage("track_name", name=_mojibake("主旋律"), time=0))
        track.append(mido.MetaMessage("set_tempo", tempo=500_000, time=0))
        track.append(mido.MetaMessage("time_signature", numerator=3, denominator=4, time=0))
        track.append(mido.Message("program_change", channel=0, program=40, time=0))
        track.append(mido.Message("note_on", channel=0, note=60, velocity=100, time=0))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=480))
        return mid

    def test_basic_roundtrip(self) -> None:
        path = self.save("s.mid", self._simple())
        song = load(path)
        self.assertEqual(song.filename, "s.mid")
        self.assertEqual(song.tracks[0].name, "主旋律")
        self.assertEqual(song.tempos.bpm_at_start, 120.0)
        self.assertEqual(song.timesigs.display, "3/4")
        self.assertEqual(song.tracks[0].program, 40)
        self.assertEqual(song.tracks[0].note_count, 1)
        self.assertAlmostEqual(song.duration_s, 0.5)

    def test_format0_split_by_channel(self) -> None:
        mid = mido.MidiFile(type=0, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_on", channel=0, note=60, velocity=90, time=0))
        track.append(mido.Message("note_on", channel=9, note=36, velocity=90, time=0))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=480))
        track.append(mido.Message("note_off", channel=9, note=36, velocity=0, time=480))
        song = load(self.save("f0.mid", mid))
        self.assertEqual(song.track_count, 2)
        self.assertEqual([t.channels for t in song.tracks], [(0,), (9,)])
        self.assertFalse(song.tracks[0].is_drum)
        self.assertTrue(song.tracks[1].is_drum)        # 通道 9 自动识别成鼓
        self.assertTrue(any("按通道拆成" in w for w in song.warnings))

    def test_orphan_note_off(self) -> None:
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=0))
        song = load(self.save("orphan.mid", mid))
        self.assertEqual(song.tracks[0].note_count, 0)
        self.assertTrue(any("没有对应的 note on" in w for w in song.tracks[0].warnings))

    def test_zero_length_key_signature(self) -> None:
        """字段不足的元事件不该让整首歌读不进来。

        mido 1.3.3 解 ``key_signature`` 时直接取 ``data[0]``，遇到长度 0 就
        IndexError（实测 TH08 那份 ZUN 的 MIDI 就是）。适配层把这类解析失败
        退化成 UnknownMetaMessage，音高数据照常。
        """
        body = (b"\x00\xff\x59\x00"      # delta 0, key_signature, 长度 0（坏的）
                b"\x00\x90\x3c\x64"      # note on C4
                b"\x60\x80\x3c\x00"      # delta 96, note off
                b"\x00\xff\x2f\x00")     # end of track
        data = (b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
                + b"MTrk" + struct.pack(">I", len(body)) + body)

        song = load(self.save_bytes("badmeta.mid", data))
        self.assertEqual(song.track_count, 1)
        self.assertEqual(song.note_total, 1)
        self.assertEqual(song.tracks[0].notes[0].pitch, 60)
        # 坏掉的调号被忽略，而不是瞎猜一个调
        self.assertIsNone(song.key)

    def test_sysex_is_ignored(self) -> None:
        """SysEx 消息没有 channel，扫描器不能拿它当通道消息处理。"""
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("sysex", data=[0x7E, 0x7F, 0x09, 0x01], time=0))
        track.append(mido.Message("note_on", channel=0, note=60, velocity=90, time=0))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=480))

        song = load(self.save("sysex.mid", mid))
        self.assertEqual(song.track_count, 1)
        self.assertEqual(song.note_total, 1)
        # SysEx 不该把通道列表搞脏
        self.assertEqual(song.tracks[0].channels, (0,))

    def test_unclosed_note_is_truncated(self) -> None:
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_on", channel=0, note=64, velocity=99, time=0))
        track.append(mido.MetaMessage("end_of_track", time=960))
        song = load(self.save("unclosed.mid", mid))
        notes = song.tracks[0].notes
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].end_tick, 960)
        self.assertTrue(any("没有 note off" in w for w in song.tracks[0].warnings))

    def test_zero_length_note_dropped(self) -> None:
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_on", channel=0, note=60, velocity=99, time=0))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=0))
        song = load(self.save("zero.mid", mid))
        self.assertEqual(song.tracks[0].note_count, 0)
        self.assertTrue(any("长度为零" in w for w in song.tracks[0].warnings))

    def test_overlapping_same_pitch_pairs_fifo(self) -> None:
        # on@0, on@240, off@480, off@720 → FIFO 得到 (0,480) 与 (240,720)
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_on", channel=0, note=60, velocity=99, time=0))
        track.append(mido.Message("note_on", channel=0, note=60, velocity=99, time=240))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=240))
        track.append(mido.Message("note_off", channel=0, note=60, velocity=0, time=240))
        song = load(self.save("overlap.mid", mid))
        spans = [(n.start_tick, n.end_tick) for n in song.tracks[0].notes]
        self.assertEqual(spans, [(0, 480), (240, 720)])

    def test_velocity_zero_is_note_off(self) -> None:
        mid = mido.MidiFile(type=1, ticks_per_beat=480)
        track = mido.MidiTrack()
        mid.tracks.append(track)
        track.append(mido.Message("note_on", channel=0, note=60, velocity=99, time=0))
        track.append(mido.Message("note_on", channel=0, note=60, velocity=0, time=480))
        song = load(self.save("vel0.mid", mid))
        self.assertEqual(song.tracks[0].note_count, 1)
        self.assertEqual(song.tracks[0].notes[0].end_tick, 480)

    def test_format2_rejected(self) -> None:
        header = b"MThd" + struct.pack(">IHHH", 6, 2, 0, 480)
        path = self.save_bytes("f2.mid", header)
        with self.assertRaises(MidiLoadError) as ctx:
            load(path)
        self.assertIn("format 2", str(ctx.exception))

    def test_garbage_file(self) -> None:
        path = self.save_bytes("bad.mid", b"this is definitely not a midi file" * 3)
        with self.assertRaises(MidiLoadError):
            load(path)

    def test_missing_file(self) -> None:
        with self.assertRaises(MidiLoadError) as ctx:
            load(self.path("nope.mid"))
        self.assertIn("找不到文件", str(ctx.exception))

    def test_directory(self) -> None:
        with self.assertRaises(MidiLoadError) as ctx:
            load(self._tmp.name)
        self.assertIn("文件夹", str(ctx.exception))

    def test_empty_track_kept_with_index(self) -> None:
        mid = self._simple()
        mid.tracks.insert(0, mido.MidiTrack())          # 常见：轨道 0 只放元数据
        song = load(self.save("conductor.mid", mid))
        self.assertEqual(song.track_count, 2)
        self.assertEqual(song.tracks[0].note_count, 0)
        self.assertEqual(song.tracks[0].index, 0)
        self.assertEqual(song.tracks[1].index, 1)
        self.assertEqual(len(song.playable_tracks), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
