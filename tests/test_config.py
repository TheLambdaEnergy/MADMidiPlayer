"""配置与预设测试：settings.ini 往返、绑定语法、按文件名记忆。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from midivis.config import (
    Config,
    PresetStore,
    WindowConfig,
    format_assignment,
    parse_assignment,
)
from midivis.show import Assignment, CompileError


class TestConfig(unittest.TestCase):
    def test_project_dir_uses_exe_when_frozen(self) -> None:
        """打包运行时，配置与曲子都在 exe 同级目录（portable 布局）。"""
        from unittest import mock

        from midivis import config as config_module

        exe = Path(r"C:\apps\MADMidiPlayer\MADMidiPlayer.exe")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", str(exe)):
            self.assertEqual(config_module.project_dir(), exe.parent)

    def test_project_dir_defaults_to_repo_root(self) -> None:
        from midivis import config as config_module

        expected = Path(__file__).resolve().parent.parent
        self.assertEqual(config_module.project_dir(), expected)

    def test_example_file_matches_defaults(self) -> None:
        """仓库里的 settings.example.ini 必须和程序内置默认值一致。

        否则新克隆的人拿到的是「过时的文档」，而程序生成的是另一套值。
        """
        from midivis.config import DEFAULT_SETTINGS_TEXT

        here = Path(__file__).resolve().parent.parent
        example = here / "settings.example.ini"
        self.assertTrue(example.exists(), "缺少 settings.example.ini")
        self.assertEqual(example.read_text(encoding="utf-8"), DEFAULT_SETTINGS_TEXT)

    def test_missing_file_writes_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            config = Config.load(path)
            self.assertTrue(path.exists())
            self.assertEqual(config.window.width, 1920)
            self.assertEqual(config.window.height, 1080)
            self.assertTrue(config.window.fullscreen)
            self.assertEqual(config.bars_per_screen, 2)
            self.assertIsNone(config.drum_grid)

    def test_reads_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text(
                "[window]\nwidth = 1280\nheight = 720\nfullscreen = false\n"
                "fps = 45\naccent = c2410c\n\n"
                "[layout]\nbars_per_screen = 4\ndrum_grid = 6\nnote_cap = 5\n\n"
                "[chord]\ngrid_beats = 0.5\nmerge_gap_beats = 1\nmin_pitch_classes = 2\n",
                encoding="utf-8",
            )
            config = Config.load(path)
            self.assertEqual(config.window.size(), (1280, 720))
            self.assertFalse(config.window.fullscreen)
            self.assertEqual(config.window.fps, 45.0)
            self.assertEqual(config.window.accent, (0xC2, 0x41, 0x0C))
            self.assertEqual(config.bars_per_screen, 4)
            self.assertEqual(config.drum_grid, 6)
            self.assertEqual(config.note_cap, 5)
            self.assertEqual(config.chord_grid_beats, 0.5)
            self.assertEqual(config.chord_min_pitch_classes, 2)

    def test_save_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            config = Config.load(path)
            config.window = WindowConfig(width=1600, height=900, fullscreen=False,
                                         fps=60, accent=(0x10, 0x20, 0x30))
            config.bars_per_screen = 3
            config.drum_grid = 7
            config.save()

            again = Config.load(path)
            self.assertEqual(again.window.size(), (1600, 900))
            self.assertFalse(again.window.fullscreen)
            self.assertEqual(again.window.fps, 60.0)
            self.assertEqual(again.window.accent, (0x10, 0x20, 0x30))
            self.assertEqual(again.bars_per_screen, 3)
            self.assertEqual(again.drum_grid, 7)

    def test_to_settings_maps_fields(self) -> None:
        config = Config()
        config.bars_per_screen = 3
        config.drum_grid = 5
        config.note_cap = 6
        settings = config.to_settings()
        self.assertEqual(settings.bars_per_screen, 3)
        self.assertEqual(settings.drum_grid_size, 5)
        self.assertEqual(settings.note_cap, 6)

    def test_update_window_keeps_comments(self) -> None:
        """启动器改显示选项时不能把 settings.ini 的手写注释冲掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text(
                "; 手写注释要保留\n"
                "[window]\n"
                "; 16:9\n"
                "width = 1920\nheight = 1080\nfullscreen = true\n\n"
                "[layout]\nbars_per_screen = 2\n",
                encoding="utf-8",
            )
            config = Config.load(path)
            config.update_window(width=1280, height=720, fullscreen=False)

            text = path.read_text(encoding="utf-8")
            self.assertIn("; 手写注释要保留", text)
            self.assertIn("; 16:9", text)
            self.assertIn("width = 1280", text)
            self.assertIn("height = 720", text)
            self.assertIn("fullscreen = false", text)
            self.assertIn("bars_per_screen = 2", text)

            again = Config.load(path)
            self.assertEqual(again.window.size(), (1280, 720))
            self.assertFalse(again.window.fullscreen)
            self.assertEqual(again.bars_per_screen, 2)

    def test_update_window_adds_missing_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text("[layout]\nbars_per_screen = 3\n", encoding="utf-8")
            config = Config.load(path)
            config.update_window(width=1280, height=720, fullscreen=True)
            again = Config.load(path)
            self.assertEqual(again.window.size(), (1280, 720))
            self.assertTrue(again.window.fullscreen)
            self.assertEqual(again.bars_per_screen, 3)

    def test_update_window_without_path_does_not_crash(self) -> None:
        Config().update_window(width=800, height=600, fullscreen=False)

    def test_start_delay_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text("[playback]\nstart_delay = 3.5\n", encoding="utf-8")
            self.assertEqual(Config.load(path).start_delay, 3.5)

            config = Config.load(path)
            config.update_playback(start_delay=7.5)
            self.assertEqual(Config.load(path).start_delay, 7.5)

    def test_update_playback_keeps_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text(
                "; 注释别丢\n[playback]\n; 录屏用\nstart_delay = 0\n\n"
                "[window]\nwidth = 1920\nheight = 1080\nfullscreen = true\n",
                encoding="utf-8",
            )
            config = Config.load(path)
            config.update_playback(start_delay=5)
            text = path.read_text(encoding="utf-8")
            self.assertIn("; 注释别丢", text)
            self.assertIn("; 录屏用", text)
            self.assertIn("start_delay = 5", text)
            self.assertIn("width = 1920", text)
            self.assertEqual(Config.load(path).start_delay, 5)

    def test_negative_delay_is_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text("[playback]\nstart_delay = -3\n", encoding="utf-8")
            self.assertEqual(Config.load(path).start_delay, 0.0)

    def test_old_template_is_ignored(self) -> None:
        # 旧模板里的 [general]/[interface] 不认识，应当安静地退回默认值
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text("[general]\nwindowswidth=1280\nwindowsheight=720\n",
                            encoding="utf-8")
            config = Config.load(path)
            self.assertEqual(config.window.size(), (1920, 1080))


class TestAssignmentSyntax(unittest.TestCase):
    def test_full_spec(self) -> None:
        assignment = parse_assignment(
            "drum=2;piano=3;piano=8:Rhodes;chord=5;misc=11,12,13")
        self.assertEqual(assignment.drum, 2)
        self.assertEqual(assignment.piano1, 3)
        self.assertEqual(assignment.piano2, 8)
        self.assertEqual(assignment.chord, 5)
        self.assertEqual(assignment.misc, (11, 12, 13))
        self.assertEqual(dict(assignment.labels)["piano2"], "Rhodes")

    def test_labels_do_not_shift_piano_pairs(self) -> None:
        # 只给第二块钢琴写名字，不能把它的序号错当成第一块
        assignment = parse_assignment("piano=3;piano=8:Rhodes")
        self.assertEqual((assignment.piano1, assignment.piano2), (3, 8))
        self.assertEqual(dict(assignment.labels), {"piano2": "Rhodes"})

    def test_errors(self) -> None:
        for bad in ("piano", "foo=1", "piano=abc", "piano=1;piano=2;piano=3"):
            with self.assertRaises(CompileError, msg=bad):
                parse_assignment(bad)

    def test_misc_capacity(self) -> None:
        with self.assertRaises(CompileError):
            parse_assignment("misc=" + ",".join(str(i) for i in range(9)))

    def test_format_roundtrip(self) -> None:
        original = Assignment(drum=2, piano1=3, piano2=8, chord=5,
                              misc=(11, 12), labels=(("piano2", "Rhodes"),))
        text = format_assignment(original)
        again = parse_assignment(text)
        self.assertEqual(again, original)


class TestPresetStore(unittest.TestCase):
    def test_put_and_get(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            self.assertIsNone(store.get("a.mid"))
            assignment = Assignment(piano1=0, piano2=1, misc=(3, 4),
                                    labels=(("piano1", "主钢琴"),))
            store.put("a.mid", assignment)
            self.assertTrue(path.exists())

            again = PresetStore(path)
            self.assertEqual(again.get("a.mid"), assignment)

    def test_corrupt_section_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            path.write_text(
                "[good.mid]\npiano1 = 0\n\n[bad.mid]\npiano1 = ???\nmisc = 1,x\n",
                encoding="utf-8",
            )
            store = PresetStore(path)
            self.assertIsNotNone(store.get("good.mid"))
            self.assertIsNone(store.get("bad.mid"))

    def test_keeps_unicode_file_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            name = "強欲な獣のメメント.mid"
            store.put(name, Assignment(piano1=0))
            self.assertEqual(PresetStore(path).get(name).piano1, 0)

    def test_grid_is_saved_per_song(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            store.put("a.mid", Assignment(drum=0))
            self.assertIsNone(store.get_grid("a.mid"))     # 默认自动

            store.set_grid("a.mid", 7)
            again = PresetStore(path)
            self.assertEqual(again.get_grid("a.mid"), 7)
            self.assertEqual(again.get("a.mid").drum, 0)   # 绑定没被冲掉

            again.set_grid("a.mid", None)                  # 改回自动
            self.assertIsNone(PresetStore(path).get_grid("a.mid"))

    def test_put_does_not_clear_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            store.put("a.mid", Assignment(piano1=0))
            store.set_grid("a.mid", 5)
            store.put("a.mid", Assignment(piano1=1), key="Gb")
            again = PresetStore(path)
            self.assertEqual(again.get_grid("a.mid"), 5)
            self.assertEqual(again.get_key("a.mid"), "Gb")

    def test_title_is_saved_per_song(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            store.put("a.mid", Assignment(piano1=0))
            self.assertIsNone(store.get_title("a.mid"))     # 默认用文件名

            store.set_title("a.mid", "  我的标题  ")
            again = PresetStore(path)
            self.assertEqual(again.get_title("a.mid"), "我的标题")   # 两头空白被去掉
            self.assertEqual(again.get("a.mid").piano1, 0)

            again.set_title("a.mid", "")                    # 清空 → 回到文件名
            self.assertIsNone(PresetStore(path).get_title("a.mid"))

    def test_put_does_not_clear_title(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            store.set_title("a.mid", "标题")
            store.put("a.mid", Assignment(piano1=0), key="Gb")
            self.assertEqual(PresetStore(path).get_title("a.mid"), "标题")

    def test_misc_labels_survive_save_and_load(self) -> None:
        """杂项每个乐器的名字按轨道号存，不能互相覆盖。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            store = PresetStore(path)
            store.put("a.mid", Assignment(
                misc=(3, 5), labels=(("misc.3", "单簧管"), ("misc.5", "双簧管"))))

            assignment = PresetStore(path).get("a.mid")
            self.assertEqual(assignment.misc, (3, 5))
            self.assertEqual(assignment.label_for("misc", 3), "单簧管")
            self.assertEqual(assignment.label_for("misc", 5), "双簧管")

    def test_misc_labels_round_trip_through_cli_syntax(self) -> None:
        assignment = parse_assignment("misc=11:Clarinet,12:Oboe;drum=2")
        self.assertEqual(assignment.misc, (11, 12))
        self.assertEqual(assignment.label_for("misc", 11), "Clarinet")
        self.assertEqual(assignment.label_for("misc", 12), "Oboe")
        # 写回去再解析，结果不变
        again = parse_assignment(format_assignment(assignment))
        self.assertEqual(again.misc, (11, 12))
        self.assertEqual(again.label_for("misc", 12), "Oboe")

    def test_legacy_bare_misc_label_is_dropped(self) -> None:
        """修复前的裸 label.misc 是死数据（那时压根没生效），读入时丢掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            path.write_text(
                "[a.mid]\nmisc = 3,5\nlabel.misc = 旧名字\n"
                "label.misc.5 = 双簧管\n", encoding="utf-8")
            assignment = PresetStore(path).get("a.mid")
            self.assertIsNone(assignment.label_for("misc"))          # 裸键没了
            self.assertIsNone(assignment.label_for("misc", 3))
            self.assertEqual(assignment.label_for("misc", 5), "双簧管")

    def test_ignores_bad_grid_value(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            path.write_text("[a.mid]\npiano1 = 0\ndrum_grid = 9\n", encoding="utf-8")
            self.assertIsNone(PresetStore(path).get_grid("a.mid"))

    def test_reads_file_with_bom(self) -> None:
        """记事本保存会带 BOM，读配置不能因此炸掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.ini"
            path.write_text("[a.mid]\npiano1 = 2\nkey = Gb\n",
                            encoding="utf-8-sig")
            store = PresetStore(path)
            self.assertEqual(store.get("a.mid").piano1, 2)
            self.assertEqual(store.get_key("a.mid"), "Gb")

    def test_settings_with_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.ini"
            path.write_text("[window]\nwidth = 1280\nheight = 720\n",
                            encoding="utf-8-sig")
            config = Config.load(path)
            self.assertEqual(config.window.size(), (1280, 720))


if __name__ == "__main__":
    unittest.main(verbosity=2)
