"""P3 渲染层测试：主题、版面、字体、视图查找、出图确定性。

渲染必须是时间的纯函数——同一时刻渲染两次要字节级相同，否则「离线按固定帧率
逐帧导出」和「实时播放」会得到两种画面。
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from midivis.drums import DrumGrid, DrumHit, DrumPattern
from midivis.midi_io import load
from midivis.render import build_views, contact_sheet, render_frame
from midivis.render.canvas import (
    PilCanvas,
    clear_text_cache,
    font_path,
    measure,
    split_runs,
)
from midivis.render.layout import Rect, header_rect, stage_layout
from midivis.render.scenes import (
    HIT_DECAY,
    ChordView,
    DrumView,
    PianoView,
    beat_position,
    format_time,
)
from midivis.show import Assignment, DrumPanel, Settings, compile_show
from midivis.theme import DEFAULT_THEME, Theme, parse_hex

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "example.mid")


def digest(image) -> str:
    return hashlib.sha256(image.tobytes()).hexdigest()


# --------------------------------------------------------------------------- #
class TestTheme(unittest.TestCase):
    def test_steps_go_accent_to_white(self) -> None:
        theme = Theme.from_hex("C2410C")
        self.assertEqual(theme.bg, (0xC2, 0x41, 0x0C))
        self.assertEqual(theme.ink, (255, 255, 255))
        self.assertEqual(theme.step(0), (0xC2, 0x41, 0x0C))
        self.assertEqual(theme.step(99), (255, 255, 255))
        values = [sum(theme.step(i)) for i in range(7)]
        self.assertEqual(values, sorted(values))

    def test_default_is_black_on_white(self) -> None:
        self.assertEqual(DEFAULT_THEME.bg, (0, 0, 0))
        self.assertEqual(DEFAULT_THEME.ink, (255, 255, 255))

    def test_mix(self) -> None:
        self.assertEqual(Theme.mix((0, 0, 0), (100, 100, 100), 0.0), (0, 0, 0))
        self.assertEqual(Theme.mix((0, 0, 0), (100, 100, 100), 1.0), (100, 100, 100))
        self.assertEqual(Theme.mix((0, 0, 0), (100, 100, 100), 9.0), (100, 100, 100))

    def test_parse_hex(self) -> None:
        self.assertEqual(parse_hex("#c2410c"), (0xC2, 0x41, 0x0C))
        with self.assertRaises(ValueError):
            parse_hex("#abc")


# --------------------------------------------------------------------------- #
class TestLayout(unittest.TestCase):
    def test_rect_geometry(self) -> None:
        rect = Rect(10, 20, 100, 50)
        self.assertEqual((rect.right, rect.bottom), (110, 70))
        self.assertEqual((rect.cx, rect.cy), (60, 45))
        inset = rect.inset(5)
        self.assertEqual((inset.x, inset.y, inset.w, inset.h), (15, 25, 90, 40))

    def test_stage_has_five_regions(self) -> None:
        layout = stage_layout(1280, 720)
        for region in (layout.drum, layout.piano1, layout.piano2, layout.chord, layout.misc):
            self.assertGreater(region.w, 0)
            self.assertGreater(region.h, 0)
            self.assertGreaterEqual(region.x, 0)
            self.assertGreaterEqual(region.y, layout.header.bottom - 1)
            self.assertLessEqual(region.right, 1280.0001)
            self.assertLessEqual(region.bottom, 720.0001)

    def test_left_column_stacks_drum_and_misc(self) -> None:
        layout = stage_layout(1280, 720)
        self.assertAlmostEqual(layout.drum.x, layout.misc.x)
        self.assertAlmostEqual(layout.drum.w, layout.misc.w)
        self.assertLess(layout.drum.bottom, layout.misc.y)
        self.assertGreater(layout.drum.h, layout.misc.h)

    def test_right_column_has_three_rows(self) -> None:
        layout = stage_layout(1280, 720)
        self.assertAlmostEqual(layout.piano1.x, layout.piano2.x)
        self.assertAlmostEqual(layout.piano1.h, layout.piano2.h, delta=1)
        self.assertLess(layout.piano1.bottom, layout.piano2.y)
        self.assertLess(layout.piano2.bottom, layout.chord.y)
        self.assertGreater(layout.piano1.x, layout.drum.right)

    def test_rect_for_slot(self) -> None:
        layout = stage_layout(1280, 720)
        self.assertIs(layout.rect_for("drum"), layout.drum)
        self.assertIs(layout.rect_for("misc"), layout.misc)
        self.assertEqual(header_rect(1280, 720).y, 0)


# --------------------------------------------------------------------------- #
class TestFonts(unittest.TestCase):
    def test_font_files_resolved(self) -> None:
        ascii_path = font_path("ascii", False)
        cjk_path = font_path("cjk", False)
        self.assertIsNotNone(ascii_path)
        self.assertIsNotNone(cjk_path)
        # 本分支：ASCII 与中日韩都走仓库自带的 Sarasa Mono SC
        self.assertTrue(ascii_path.endswith("SarasaMonoSC-Regular.ttf"), ascii_path)
        self.assertEqual(ascii_path, cjk_path, "一款字体应当同时覆盖两种字形")
        self.assertIn("FONTS", ascii_path.upper())

    def test_bundled_fonts_shipped(self) -> None:
        """字体文件必须随仓库走，否则换台机器就退回系统字体。"""
        here = Path(__file__).resolve().parent.parent
        for name in ("SarasaMonoSC-Regular.ttf", "OCRA.ttf"):
            path = here / "fonts" / name
            self.assertTrue(path.exists(), f"缺少 fonts/{name}")
            self.assertGreater(path.stat().st_size, 4096)

    def test_sarasa_covers_cjk_and_latin(self) -> None:
        """一款字体要同时认得 ASCII 与中文/日文，否则混排会露馅。"""
        from PIL import ImageFont

        font = ImageFont.truetype(font_path("cjk", False), 24)
        for text in ("BPM 168", "调节拍速度", "強欲な獣", "ヴォヤージュ"):
            self.assertGreater(font.getlength(text), 0, text)

    def test_ellipsize_fits_width(self) -> None:
        """顶栏标题放不下时截断并补省略号，不能压到右边的 BPM。"""
        from midivis.render.scenes import _ellipsize

        canvas = PilCanvas(400, 80, (0, 0, 0), 1.0)
        text = "A VERY LONG TITLE " * 10
        result = _ellipsize(canvas, text, 200.0, 24)
        self.assertTrue(result.endswith("..."))
        self.assertLessEqual(canvas.text_width(result, 24), 200.0)
        # 宽度本来就够就不动它
        self.assertEqual(_ellipsize(canvas, "SHORT", 200.0, 24), "SHORT")

    def test_split_runs(self) -> None:
        self.assertEqual(split_runs("BPM 168"), [("BPM 168", "ascii")])
        self.assertEqual(split_runs("鼓谱"), [("鼓谱", "cjk")])
        self.assertEqual(split_runs("BPM 168 鼓谱"), [("BPM 168 ", "ascii"), ("鼓谱", "cjk")])
        self.assertEqual(split_runs(""), [])

    def test_non_ascii_punctuation_goes_to_cjk_font(self) -> None:
        """OCR A Extended 没有 · — × 这类字形，交给它就会画成豆腐块。"""
        for text in ("·", "—", "×", "°", "C·A·B", "4×4"):
            for chunk, kind in split_runs(text):
                if kind == "ascii":
                    self.assertTrue(
                        all(0x20 <= ord(ch) <= 0x7E for ch in chunk),
                        f"{text!r} 里的 {chunk!r} 不该走 ASCII 字体",
                    )

    def test_measure_is_positive_and_monotonic(self) -> None:
        small = measure("C4", 12)
        big = measure("C4", 24)
        self.assertGreater(small[0], 0)
        self.assertGreater(big[0], small[0])
        # 混排（中文 + ASCII）也要能测量
        self.assertGreater(measure("鼓谱 4×4", 16)[0], 0)

    def test_supersampling_smooths_edges(self) -> None:
        """超采样后文字边缘必须有中间灰度，而不是非黑即白。"""
        clear_text_cache()
        canvas = PilCanvas(120, 40, (0, 0, 0))
        canvas.text((4, 4), "C4", 28, (255, 255, 255))
        pixels = list(canvas.image.crop((0, 0, 120, 40)).convert("L").get_flattened_data())
        partial = [p for p in pixels if 20 < p < 235]
        self.assertGreater(len(partial), 20, "边缘没有灰度过渡，说明没有抗锯齿")


# --------------------------------------------------------------------------- #
class TestCanvas(unittest.TestCase):
    def test_draw_and_save(self) -> None:
        canvas = PilCanvas(64, 32, (0, 0, 0))
        canvas.rect((0, 0, 32, 32), (255, 255, 255))
        canvas.round_rect((40, 8, 60, 24), 4, fill=(200, 200, 200))
        canvas.circle((52, 16), 8, outline=(255, 255, 255))
        canvas.text((2, 2), "C4", 10, (255, 255, 255))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.png")
            canvas.save(path)
            self.assertTrue(os.path.exists(path))

    def test_degenerate_boxes_ignored(self) -> None:
        canvas = PilCanvas(32, 32, (0, 0, 0))
        canvas.rect((10, 10, 10, 10), (255, 255, 255))
        self.assertEqual(canvas.image.tobytes(), PilCanvas(32, 32, (0, 0, 0)).image.tobytes())

    def test_fit_size_shrinks(self) -> None:
        canvas = PilCanvas(200, 40, (0, 0, 0))
        wide = canvas.fit_size("The Grand 3 Model D Close", 50, 30, 8)
        self.assertLess(wide, 30)
        self.assertGreaterEqual(wide, 8)

    def test_anchor(self) -> None:
        canvas = PilCanvas(100, 40, (0, 0, 0))
        width = canvas.text_width("AB", 20)
        x, _ = canvas._anchor((50, 20), int(width), 20, "mm")
        self.assertAlmostEqual(x + width / 2, 50, delta=1)


# --------------------------------------------------------------------------- #
class TestViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")
        cls.song = load(EXAMPLE)

    def test_drum_intensity_decays(self) -> None:
        grid = DrumGrid.of_size(4)
        hits = (DrumHit(tick=0, seconds=0.0, note=36, row=0, col=0, duration_s=0.1),
                DrumHit(tick=96, seconds=1.0, note=36, row=0, col=0, duration_s=0.1))
        panel = DrumPanel(slot="drum", track_index=0, track_name="鼓", grid=grid,
                          pattern=DrumPattern(hits=hits, unknown_notes=()))
        view = DrumView.build(panel)
        self.assertAlmostEqual(view.intensity(0, 0, 0.0), 1.0)
        self.assertAlmostEqual(view.intensity(0, 0, HIT_DECAY / 2), 0.5, places=6)
        self.assertEqual(view.intensity(0, 0, HIT_DECAY + 0.01), 0.0)
        self.assertEqual(view.intensity(3, 3, 0.0), 0.0)

    def test_chord_lookup(self) -> None:
        show = compile_show(self.song, Assignment(chord=0))
        view = ChordView.build(show.chord)
        self.assertIsNone(view.current(1.0))
        current = view.current(3.0)
        self.assertEqual(current.label, "D")
        self.assertIsNone(view.current(5.0))          # 段间空隙
        self.assertEqual(view.previous(5.0).label, "D")
        self.assertEqual(view.upcoming(5.0).label, "Em7/D")
        self.assertIsNotNone(view.roll_view)

    def test_piano_screen_lookup(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0))
        view = PianoView.build(show.pianos[0])
        self.assertEqual(view.screen_at(0.0).index, 0)
        self.assertEqual(view.screen_at(3.0).index, 1)
        last = len(view.panel.screens) - 1
        self.assertEqual(view.screen_at(show.duration_s + 100).index, last)

    @staticmethod
    def pulse_of(view, name: str, t: float) -> float:
        names = view.names_at(t)
        return view.pulses_at(t)[names.index(name)]

    def test_name_pulse_decays(self) -> None:
        """音名跳动：刚响起时最强，之后按 HIT_DECAY 单调衰减。"""
        show = compile_show(self.song, Assignment(piano1=0))
        view = PianoView.build(show.pianos[0])
        # example.mid 轨道 0 的第一个音 G4 从 0 开始，到 0.0625s 结束
        self.assertEqual(view.names_at(0.0), ("G4",))
        self.assertAlmostEqual(self.pulse_of(view, "G4", 0.0), 1.0, places=6)

        first = self.pulse_of(view, "G4", 0.01)
        second = self.pulse_of(view, "G4", 0.03)
        self.assertGreater(first, second)
        self.assertGreater(second, 0.0)
        # G4 从 0 开始，衰减公式应当严格成立
        self.assertAlmostEqual(first, 1.0 - 0.01 / HIT_DECAY, places=6)
        self.assertAlmostEqual(second, 1.0 - 0.03 / HIT_DECAY, places=6)

        # 早就过了衰减窗口：还有音名在显示，但都不该再跳
        later = view.pulses_at(0.5)
        self.assertTrue(view.names_at(0.5))
        self.assertTrue(all(pulse == 0.0 for pulse in later), later)

    def test_name_pulse_retriggers_on_same_pitch(self) -> None:
        """同一个音高被重新弹响时也要重新跳（不能只看音名集合有没有变）。"""
        show = compile_show(self.song, Assignment(piano1=0))
        view = PianoView.build(show.pianos[0])
        starts = view.starts_by_pitch[67]          # G4
        self.assertGreaterEqual(len(starts), 1)
        for start in starts[:5]:
            self.assertAlmostEqual(self.pulse_of(view, "G4", start), 1.0, places=6)

    def test_misc_pulse_uses_strongest_name(self) -> None:
        show = compile_show(self.song, Assignment(misc=(0,)))
        item = build_views(show).misc.items[0]
        self.assertAlmostEqual(item.pulse_at(0.0), 1.0, places=6)
        self.assertLess(item.pulse_at(HIT_DECAY / 2), 1.0)
        self.assertEqual(item.pulse_at(0.3), 0.0)

    def test_misc_pitch_axis(self) -> None:
        """杂项左框的音高轴：整块共用一个范围，越高越靠右。"""
        from midivis.render.scenes import _pitch_fraction

        show = compile_show(self.song, Assignment(misc=(0, 1)))
        view = build_views(show).misc
        self.assertLess(view.pitch_low, view.pitch_high)

        self.assertEqual(_pitch_fraction(view.pitch_low, view.pitch_low,
                                         view.pitch_high), 0.0)
        self.assertEqual(_pitch_fraction(view.pitch_high, view.pitch_low,
                                         view.pitch_high), 1.0)
        self.assertEqual(_pitch_fraction(0, view.pitch_low, view.pitch_high), 0.0)
        self.assertEqual(_pitch_fraction(127, view.pitch_low, view.pitch_high), 1.0)
        self.assertLess(_pitch_fraction(60, 50, 90), _pitch_fraction(70, 50, 90))
        self.assertEqual(_pitch_fraction(60, 60, 60), 0.5)      # 退化范围不炸

    def test_misc_active_pitches_and_pulses(self) -> None:
        show = compile_show(self.song, Assignment(misc=(0,)))
        item = build_views(show).misc.items[0]
        active = item.active_at(0.0)
        self.assertEqual(len(active), 1)
        pitch, pulse = active[0]
        self.assertEqual(pitch, 67)                 # 第一个音是 G4
        self.assertAlmostEqual(pulse, 1.0, places=6)
        self.assertTrue(all(p <= 1.0 for _, p in item.active_at(0.2)))

    def test_beat_position_across_tempo(self) -> None:
        show = compile_show(self.song, Assignment(piano1=0))
        # 176 BPM，1 拍 ≈ 0.341 s
        self.assertAlmostEqual(beat_position(show, 0.341), 1.0, places=2)

    def test_metronome_follows_denominator(self) -> None:
        """x/8 的一拍是八分音符，节拍器要翻得比四分音符快一倍。"""
        from dataclasses import replace as _replace

        from midivis.model import TimeSignatureMap

        ppq = self.song.ppq
        song44 = _replace(self.song, timesigs=TimeSignatureMap.build(ppq, [(0, 4, 4)]))
        song68 = _replace(self.song, timesigs=TimeSignatureMap.build(ppq, [(0, 6, 8)]))
        quarter = 0.341                       # 176 BPM 下的一个四分音符
        a = beat_position(compile_show(song44, Assignment(piano1=0)), quarter)
        b = beat_position(compile_show(song68, Assignment(piano1=0)), quarter)
        self.assertAlmostEqual(a, 1.0, places=2)
        self.assertAlmostEqual(b, 2.0, places=2)     # 6/8 的拍是八分音符


# --------------------------------------------------------------------------- #
class TestRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")
        song = load(EXAMPLE)
        show = compile_show(song, Assignment(piano1=1, chord=0))
        cls.views = build_views(show, (1280, 720))
        cls.song = song

    def test_frame_size(self) -> None:
        self.assertEqual(render_frame(self.views, 3.0).size, (1280, 720))
        self.assertEqual(render_frame(self.views, 3.0, size=(640, 360)).size, (640, 360))

    def test_same_moment_renders_identically(self) -> None:
        self.assertEqual(digest(render_frame(self.views, 3.0)),
                         digest(render_frame(self.views, 3.0)))

    def test_frame_is_independent_of_call_order(self) -> None:
        later_first = digest(render_frame(self.views, 6.0))
        moment = digest(render_frame(self.views, 3.0))
        again = digest(render_frame(self.views, 6.0))
        self.assertEqual(later_first, again)
        self.assertNotEqual(moment, later_first)

    def test_resolution_change_rebuilds_layout(self) -> None:
        wide = render_frame(self.views, 3.0, size=(1600, 900))
        self.assertEqual(wide.size, (1600, 900))
        back = render_frame(self.views, 3.0, size=(1280, 720))
        self.assertEqual(back.size, (1280, 720))
        self.assertEqual(digest(back), digest(render_frame(self.views, 3.0)))

    def test_render_past_the_end_does_not_crash(self) -> None:
        self.assertEqual(render_frame(self.views, self.views.duration + 10.0).size,
                         (1280, 720))

    def test_contact_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sheet.png")
            contact_sheet(self.views, path, shots=4, size=(320, 180), tile=(160, 90))
            self.assertTrue(os.path.exists(path))

    def test_misc_panel_renders(self) -> None:
        show = compile_show(self.song, Assignment(misc=(0, 1)))
        views = build_views(show, (1280, 720))
        image = render_frame(views, 3.0)
        self.assertEqual(image.size, (1280, 720))
        # 杂项区必须真的画出东西（不是全黑）
        layout = stage_layout(1280, 720)
        crop = image.crop((int(layout.misc.x), int(layout.misc.y),
                           int(layout.misc.right), int(layout.misc.bottom)))
        self.assertGreater(len([p for p in crop.convert("L").get_flattened_data() if p > 40]),
                           50)

    def test_countdown_changes_the_frame(self) -> None:
        plain = digest(render_frame(self.views, 0.0))
        with_countdown = digest(render_frame(self.views, 0.0, countdown=2.4))
        self.assertNotEqual(plain, with_countdown)
        # 0 秒不该留下任何痕迹
        self.assertEqual(digest(render_frame(self.views, 0.0, countdown=0)), plain)

    def test_headless_export_is_deterministic(self) -> None:
        times = [0.5, 2.0, 4.0]
        first = [digest(render_frame(self.views, t)) for t in times]
        second = [digest(render_frame(self.views, t)) for t in times]
        self.assertEqual(first, second)


# --------------------------------------------------------------------------- #
class TestFormatTime(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(format_time(0), "00:00.0")
        self.assertEqual(format_time(125.25), "02:05.2")
        self.assertEqual(format_time(-5), "00:00.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
