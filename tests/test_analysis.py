"""P2 编译层测试：小节切分、和弦识别、鼓谱规格、演出编译。

    python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import os
import unittest

from midivis.bars import BarGrid
from midivis.chords import identify_chord, analyze_chords
from midivis.drums import GRID_SIZES, PRIORITY_NOTES, DrumGrid, analyze_drums
from midivis.midi_io import load
from midivis.model import Note, TempoMap, TimeSignatureMap
from midivis.show import (
    Assignment,
    ChordPanel,
    CompileError,
    DrumPanel,
    MiscPanel,
    PianoPanel,
    Settings,
    _name_states,
    compile_show,
)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "example.mid")
BIG = os.path.join(HERE, "TFM0-010b_07.強欲な獣のメメント - (Karl Zuñiga).mid")


def _tempos(ppq: int = 96) -> TempoMap:
    return TempoMap.build(ppq, [(0, 500_000)])


def _notes(pitches, start: int, end: int, tempos: TempoMap) -> list[Note]:
    return [
        Note(pitch=p, channel=0,
             start_tick=start, end_tick=end,
             start_s=tempos.tick_to_s(start), end_s=tempos.tick_to_s(end))
        for p in pitches
    ]


# --------------------------------------------------------------------------- #
class TestBarGrid(unittest.TestCase):
    def test_simple_4_4(self) -> None:
        ppq = 480
        grid = BarGrid.build(ppq, TimeSignatureMap.build(ppq, [(0, 4, 4)]), 3840)
        self.assertEqual(len(grid), 2)
        self.assertEqual(grid.bars[0].start_tick, 0)
        self.assertEqual(grid.bars[0].end_tick, 1920)
        self.assertEqual(grid.partial_count, 0)

    def test_screen_math(self) -> None:
        ppq = 480
        grid = BarGrid.build(ppq, TimeSignatureMap.build(ppq, [(0, 4, 4)]), 1920 * 7)
        self.assertEqual(grid.screen_count(3), 3)
        self.assertEqual(grid.screen_of_tick(0, 3), 0)
        self.assertEqual(grid.screen_of_tick(1920 * 2, 3), 0)
        self.assertEqual(grid.screen_of_tick(1920 * 3, 3), 1)
        self.assertEqual(grid.screen_span(1, 3), (1920 * 3, 1920 * 6))

    def test_time_signature_change_and_partial_bar(self) -> None:
        ppq = 480
        timesigs = TimeSignatureMap.build(ppq, [(0, 4, 4), (3840, 3, 4)])
        grid = BarGrid.build(ppq, timesigs, 7200)
        self.assertEqual(len(grid), 5)
        self.assertEqual(grid.bars[2].numerator, 3)
        self.assertEqual(grid.bars[2].length_ticks, 1440)
        self.assertTrue(grid.bars[4].partial)

    def test_empty(self) -> None:
        grid = BarGrid.build(480, TimeSignatureMap.build(480, []), 0)
        self.assertEqual(len(grid), 0)
        self.assertIsNone(grid.at_tick(0))


# --------------------------------------------------------------------------- #
class TestChordNaming(unittest.TestCase):
    def check(self, pcs, bass, expected) -> None:
        chord = identify_chord(pcs, bass)
        actual = chord.label() if chord is not None else None
        self.assertEqual(actual, expected, f"{pcs} bass={bass}")

    def test_triads(self) -> None:
        self.check((0, 4, 7), 0, "C")
        self.check((9, 0, 4), 9, "Am")
        self.check((4, 7, 11), 4, "Em")

    def test_inversion_uses_slash(self) -> None:
        self.check((9, 0, 4), 0, "Am/C")
        self.check((2, 7, 11), 2, "G/D")

    def test_sevenths(self) -> None:
        self.check((0, 4, 7, 11), 0, "Cmaj7")
        self.check((0, 3, 6, 10), 0, "Cm7b5")

    def test_same_pitches_different_bass(self) -> None:
        self.check((0, 4, 7, 9), 0, "C6")
        self.check((0, 4, 7, 9), 9, "Am7")

    def test_cluster_rejected(self) -> None:
        self.assertIsNone(identify_chord((0, 1, 2), 0))

    def test_needs_three_pitch_classes(self) -> None:
        self.assertIsNone(identify_chord((0, 7), 0))


# --------------------------------------------------------------------------- #
class TestChordSegments(unittest.TestCase):
    def test_reattacks_merge_into_one_segment(self) -> None:
        tempos = _tempos()
        notes = []
        for start, end in ((0, 144), (192, 216), (240, 264)):
            notes += _notes((60, 64, 69), start, end, tempos)
        segments = analyze_chords(notes, tempos)
        self.assertEqual(len(segments), 1)
        self.assertEqual((segments[0].start_tick, segments[0].end_tick), (0, 264))
        self.assertEqual(segments[0].attacks, (0, 192, 240))
        self.assertEqual(segments[0].label, "Am/C")

    def test_two_note_groups_never_count_as_chords(self) -> None:
        tempos = _tempos()
        self.assertEqual(analyze_chords(_notes((60, 67), 0, 48, tempos), tempos), ())
        self.assertEqual(analyze_chords(_notes((60, 67), 0, 480, tempos), tempos), ())

    def test_octave_doubling_is_not_a_chord(self) -> None:
        tempos = _tempos()
        self.assertEqual(analyze_chords(_notes((75, 80, 87), 0, 480, tempos), tempos), ())

    def test_quantization_brings_notes_together(self) -> None:
        tempos = _tempos()
        notes = _notes((60,), 0, 96, tempos)
        notes += _notes((64,), 5, 96, tempos)
        notes += _notes((67,), 2, 96, tempos)
        segments = analyze_chords(notes, tempos)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].label, "C")


# --------------------------------------------------------------------------- #
class TestDrumGrid(unittest.TestCase):
    def test_sizes(self) -> None:
        for size in GRID_SIZES:
            grid = DrumGrid.of_size(size)
            self.assertEqual(grid.size, size)
            self.assertEqual(len(grid.slots), size * size)
            self.assertEqual(len(set(grid.mapped_notes)), size * size)

    def test_priority_covers_standard_kit_first(self) -> None:
        self.assertEqual(PRIORITY_NOTES[:16], tuple(range(36, 52)))
        self.assertEqual(len(PRIORITY_NOTES), 49)
        self.assertEqual(PRIORITY_NOTES[-1], 35)

    def test_cells(self) -> None:
        small = DrumGrid.of_size(4)
        self.assertEqual(small.cell_for(36), (0, 0))
        self.assertEqual(small.cell_for(51), (3, 3))
        self.assertIsNone(small.cell_for(52))
        self.assertIsNone(small.cell_for(35))
        self.assertEqual(DrumGrid.of_size(7).cell_for(35), (6, 6))

    def test_suggest_picks_smallest_fitting_size(self) -> None:
        self.assertEqual(DrumGrid.suggest([36, 51]), 4)
        self.assertEqual(DrumGrid.suggest([36, 52]), 5)
        self.assertEqual(DrumGrid.suggest([36, 72]), 7)
        self.assertEqual(DrumGrid.suggest([35]), 7)

    def test_drum_names_are_english(self) -> None:
        # 画面上显示的是 GM 标准英文名
        from midivis.drums import DRUM_NAMES
        self.assertEqual(DRUM_NAMES[36], "Bass Drum 1")
        self.assertEqual(DRUM_NAMES[42], "Closed Hi-Hat")
        for note, name in DRUM_NAMES.items():
            self.assertTrue(name.isascii(), f"{note} → {name!r} 不是纯 ASCII")

    def test_unknown_notes_counted(self) -> None:
        tempos = _tempos()
        notes = _notes((36, 38), 0, 24, tempos) + _notes((90,), 48, 72, tempos)
        pattern = analyze_drums(notes, tempos)
        self.assertEqual(pattern.hit_count, 2)
        self.assertEqual(pattern.unknown_notes, ((90, 1),))


# --------------------------------------------------------------------------- #
class TestNameStates(unittest.TestCase):
    def test_cap_keeps_lowest_seven(self) -> None:
        tempos = _tempos()
        notes = _notes(tuple(range(60, 69)), 0, 480, tempos)
        states = _name_states(tuple(notes), tempos, 7, False)
        self.assertEqual(len(states), 2)
        self.assertEqual(states[0].names,
                         ("F#4", "F4", "E4", "D#4", "D4", "C#4", "C4"))
        self.assertEqual(states[1].names, ())

    def test_state_changes_on_real_boundaries(self) -> None:
        tempos = _tempos()
        notes = _notes((60,), 0, 192, tempos) + _notes((64,), 96, 288, tempos)
        states = _name_states(tuple(notes), tempos, 7, False)
        self.assertEqual([s.tick for s in states], [0, 96, 192, 288])
        self.assertEqual([s.names for s in states],
                         [("C4",), ("E4", "C4"), ("E4",), ()])


# --------------------------------------------------------------------------- #
class TestAttributeValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")
        cls.song = load(EXAMPLE)

    def test_empty_assignment_rejected(self) -> None:
        with self.assertRaises(CompileError):
            compile_show(self.song, Assignment())

    def test_track_out_of_range(self) -> None:
        with self.assertRaises(CompileError):
            compile_show(self.song, Assignment(piano1=9))

    def test_duplicate_track_rejected(self) -> None:
        with self.assertRaises(CompileError):
            compile_show(self.song, Assignment(piano1=0, piano2=0))
        with self.assertRaises(CompileError):
            compile_show(self.song, Assignment(piano1=0, misc=(0,)))

    def test_misc_capacity(self) -> None:
        with self.assertRaises(CompileError):
            compile_show(self.song, Assignment(misc=(0,) * 9))


# --------------------------------------------------------------------------- #
class TestCompileShow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")
        cls.song = load(EXAMPLE)

    def test_metadata_shows_major_key_name(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0))
        self.assertEqual(show.metadata["调"], "C")
        self.assertEqual(show.metadata["节拍"], "4/4")
        self.assertEqual(show.metadata["标题"], "example.mid")

    def test_key_undefined_uses_english(self) -> None:
        """文件没有调号时画面上写 UNDEFINED（画面上的兜底一律英文）。"""
        from dataclasses import replace as _replace

        song = _replace(self.song, key=None)
        show = compile_show(song, Assignment(piano1=0))
        self.assertIsNone(show.key)
        self.assertEqual(show.metadata["调"], "UNDEFINED")

    def test_unnamed_track_uses_english_placeholder(self) -> None:
        from dataclasses import replace as _replace

        track = _replace(self.song.tracks[0], name="   ")
        self.assertEqual(track.display_name, f"Track #{track.index}")

    def test_timesig_follows_changes(self) -> None:
        """中途转拍时，顶栏取的拍号要跟着变（原来永远是第一段）。"""
        from dataclasses import replace as _replace

        from midivis.model import TimeSignatureMap

        ppq = self.song.ppq
        timesigs = TimeSignatureMap.build(ppq, [(0, 4, 4), (ppq * 4, 3, 4)])
        show = compile_show(_replace(self.song, timesigs=timesigs),
                            Assignment(piano1=0))
        # 第 4 拍处转 3/4；176 BPM 下约 1.364 s
        self.assertEqual(show.timesig_at(0.0), "4/4")
        self.assertEqual(show.timesig_at(1.0), "4/4")
        self.assertEqual(show.timesig_at(1.5), "3/4")

    def test_timesig_summary_lists_changes(self) -> None:
        """报告里的摘要把变化列出来，而不是只写第一段。"""
        from dataclasses import replace as _replace

        from midivis.model import TimeSignatureMap

        ppq = self.song.ppq
        timesigs = TimeSignatureMap.build(ppq, [(0, 4, 4), (ppq * 4, 3, 4)])
        show = compile_show(_replace(self.song, timesigs=timesigs),
                            Assignment(piano1=0))
        self.assertEqual(show.metadata["节拍"], "4/4 → 3/4")
        # 只有一段时保持简洁
        self.assertEqual(
            compile_show(self.song, Assignment(piano1=0)).metadata["节拍"], "4/4")

    def test_bpm_follows_tempo_changes(self) -> None:
        """中途变速时 BPM 也要跟着变。"""
        from dataclasses import replace as _replace

        from midivis.model import TempoMap

        ppq = self.song.ppq
        # 0 tick 起 120 BPM，第 4 拍起 240 BPM（第 4 拍落在 2.0 s）
        tempos = TempoMap.build(ppq, [(0, 500_000), (ppq * 4, 250_000)])
        show = compile_show(_replace(self.song, tempos=tempos),
                            Assignment(piano1=0))
        self.assertAlmostEqual(show.bpm_at(0.0), 120.0, places=3)
        self.assertAlmostEqual(show.bpm_at(1.0), 120.0, places=3)
        self.assertAlmostEqual(show.bpm_at(2.5), 240.0, places=3)

    def test_misc_labels_are_per_track(self) -> None:
        """杂项每个乐器各自的名字（这是之前的 bug：填了不生效）。"""
        assignment = Assignment(misc=(0, 1),
                                labels=(("misc.0", "甲"), ("misc.1", "乙")))
        show = compile_show(self.song, assignment)
        self.assertEqual([i.name for i in show.misc.instruments], ["甲", "乙"])

    def test_misc_label_falls_back_to_track_name(self) -> None:
        assignment = Assignment(misc=(0,), labels=(("misc.1", "别的轨道"),))
        show = compile_show(self.song, assignment)
        self.assertEqual(show.misc.instruments[0].name,
                         self.song.tracks[0].display_name)

    def test_bare_misc_label_is_ignored(self) -> None:
        """老预设里的裸 misc 键会让所有乐器同名，所以不生效。"""
        assignment = Assignment(misc=(0, 1), labels=(("misc", "都叫这个"),))
        show = compile_show(self.song, assignment)
        self.assertNotIn("都叫这个", [i.name for i in show.misc.instruments])

    def test_title_overrides_filename(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0), title="我的标题")
        self.assertEqual(show.display_title, "我的标题")
        self.assertEqual(show.metadata["标题"], "我的标题")

    def test_blank_title_falls_back_to_filename(self) -> None:
        for blank in (None, "", "   "):
            show = compile_show(self.song, Assignment(piano1=0), title=blank)
            self.assertEqual(show.display_title, "example.mid")
            self.assertIsNone(show.title)

    def test_key_can_be_overridden(self) -> None:
        from midivis.model import KeySignature

        show = compile_show(self.song, Assignment(piano1=0),
                            key_override=KeySignature.parse_user("Gb"))
        self.assertEqual(show.metadata["调"], "Gb")
        # 覆盖后和弦要按降号写
        chord_show = compile_show(self.song, Assignment(chord=0),
                                  key_override=KeySignature.parse_user("Gb"))
        labels = [s.label for s in chord_show.chord.segments if s.label]
        self.assertTrue(labels)
        self.assertTrue(all("#" not in label for label in labels), labels)

    def test_minor_key_shows_m(self) -> None:
        from midivis.model import KeySignature

        show = compile_show(self.song, Assignment(piano1=0),
                            key_override=KeySignature.parse_user("Am"))
        self.assertEqual(show.metadata["调"], "Am")

    def test_two_pianos(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0, piano2=1))
        self.assertEqual(len(show.pianos), 2)
        self.assertEqual(show.pianos[0].slot, "piano1")
        self.assertEqual(show.pianos[1].slot, "piano2")
        self.assertEqual([p.track_index for p in show.pianos if p], [0, 1])

    def test_piano_screens_default_two_bars(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0))
        panel = show.pianos[0]
        self.assertIsInstance(panel, PianoPanel)
        self.assertEqual(len(panel.screens), 8)
        self.assertEqual(panel.screens[0].bars, (0, 1))
        self.assertEqual(len(panel.notes), 46)

    def test_chord_panel_on_example(self) -> None:
        show = compile_show(self.song, Assignment(chord=0))
        panel = show.chord
        self.assertIsInstance(panel, ChordPanel)
        self.assertEqual(len(panel.segments), 4)
        self.assertEqual([s.label for s in panel.segments], ["D", "Em7/D", "E7", "D"])
        # 和弦区右侧也有卷帘，所以要附带一份钢琴视图
        self.assertIsNotNone(panel.roll)
        self.assertEqual(len(panel.roll.notes), 46)

    def test_custom_label(self) -> None:
        show = compile_show(
            self.song,
            Assignment(piano1=0, labels=(("piano1", "主钢琴"),)),
        )
        self.assertEqual(show.pianos[0].track_name, "主钢琴")

    def test_misc_panel(self) -> None:
        show = compile_show(self.song, Assignment(misc=(0, 1)))
        panel = show.misc
        self.assertIsInstance(panel, MiscPanel)
        self.assertEqual([i.track_index for i in panel.instruments], [0, 1])
        self.assertEqual(panel.slot, "misc")

    def test_panel_order_follows_stage(self) -> None:
        # 画面上固定是 鼓 → 钢琴1 → 钢琴2 → 和弦 → 杂项
        show = compile_show(self.song, Assignment(drum=0, piano1=1))
        self.assertEqual([p.slot for p in show.panels], ["drum", "piano1"])

    def test_absent_slots_stay_none(self) -> None:
        show = compile_show(self.song, Assignment(chord=0))
        self.assertIsNone(show.drum)
        self.assertEqual(show.pianos, (None, None))
        self.assertIsNone(show.misc)

    def test_drum_outside_gm_warns(self) -> None:
        show = compile_show(self.song, Assignment(drum=0))
        self.assertIsInstance(show.drum, DrumPanel)
        self.assertTrue(any("不在 GM 鼓通道" in w for w in show.warnings))


# --------------------------------------------------------------------------- #
class TestCompileBigFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(BIG):
            raise unittest.SkipTest("真实样本文件不在仓库里")
        cls.song = load(BIG)

    def test_drum_auto_sizes_to_kit(self) -> None:
        show = compile_show(self.song, Assignment(drum=2))
        panel = show.drum
        self.assertEqual(panel.grid.size, 4)          # 这套鼓占 36–51
        self.assertEqual(panel.pattern.hit_count, 7458)
        self.assertEqual(panel.pattern.unknown_total, 0)
        self.assertEqual(panel.pattern.used_cells, 11)

    def test_forced_small_grid_reports_overflow(self) -> None:
        show = compile_show(self.song, Assignment(drum=3),
                            Settings(drum_grid_size=4))
        self.assertGreater(show.drum.pattern.unknown_total, 0)
        self.assertTrue(any("超出" in w for w in show.warnings))

    def test_chord_panel(self) -> None:
        show = compile_show(self.song, Assignment(chord=5))
        panel = show.chord
        self.assertEqual(len(panel.segments), 178)
        self.assertEqual(panel.unnamed, 14)
        self.assertEqual(sum(s.reattacks for s in panel.segments), 466)
        labels = [s.label for s in panel.segments if s.label]
        self.assertIn("Am/C", labels)
        self.assertTrue(all(len(s.pitch_classes) >= 3 for s in panel.segments))

    def test_full_assignment(self) -> None:
        show = compile_show(
            self.song,
            Assignment(drum=2, piano1=3, piano2=8, chord=5, misc=(11, 12, 13)),
        )
        self.assertEqual(len(show.panels), 5)
        self.assertEqual(len(show.assignment.tracks()), 7)
        self.assertEqual(len(show.misc.instruments), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
