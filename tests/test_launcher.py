"""启动器测试：读文件、套预设、绑定收集规则。

用 ``withdraw()`` 隐藏窗口，并替换掉 messagebox，避免测试时弹窗卡住。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from midivis import launcher as launcher_module
from midivis.config import Config, PresetStore
from midivis.launcher import Launcher, SLOT_TO_LABEL, _midi_files
from midivis.show import Assignment

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "example.mid")


class _SilentBox:
    """替代 messagebox：记下调用，不阻塞。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def showerror(self, title, message) -> None:
        self.calls.append(("error", f"{title}: {message}"))

    def showinfo(self, title, message) -> None:
        self.calls.append(("info", f"{title}: {message}"))


class TestLauncher(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.exists(EXAMPLE):
            raise unittest.SkipTest("example.mid 不在仓库里")

    def setUp(self) -> None:
        self.box = _SilentBox()
        self._original = launcher_module.messagebox
        launcher_module.messagebox = self.box

        # 用临时预设库，别碰用户本机那份 presets.ini
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.presets = PresetStore(os.path.join(self._tmp.name, "presets.ini"))
        self.presets.put("example.mid", Assignment(piano1=0, piano2=1))
        self.presets.set_title("example.mid", "测试标题")

        self.config = Config()
        self.config.window.fullscreen = False
        self.launcher = Launcher(self.config, self.presets)
        self.launcher.root.withdraw()
        self.launcher._load(EXAMPLE)
        self.launcher.root.update()

    def tearDown(self) -> None:
        self.launcher.root.destroy()
        launcher_module.messagebox = self._original

    def _set_all(self, label: str) -> None:
        for row in self.launcher.rows:
            row["mode"].set(label)
            row["label"].set("")

    def test_window_is_tall_enough_for_all_controls(self) -> None:
        """左列 pack_propagate(False)，窗口高度必须按内容算，否则按钮会被压扁。"""
        # 必须真正映射一次才会分配几何；用全透明避免测试时闪窗
        self.launcher.root.attributes("-alpha", 0.0)
        self.launcher.root.deiconify()
        self.launcher.root.update()
        squeezed = [
            (child.winfo_class(), child.winfo_height(), child.winfo_reqheight())
            for child in self.launcher.left.winfo_children()
            if child.winfo_height() < child.winfo_reqheight()
        ]
        self.assertEqual(squeezed, [], "有控件被压缩了")
        # 最后那个 Button 就是「播放」，必须完整可见
        buttons = [c for c in self.launcher.left.winfo_children()
                   if c.winfo_class() == "Button"]
        self.assertGreaterEqual(buttons[-1].winfo_height(),
                                buttons[-1].winfo_reqheight())

    def test_title_field_fills_from_preset(self) -> None:
        """选了曲子就把存过的标题填进输入框。"""
        self.assertEqual(self.launcher.title_var.get(), "测试标题")

    def test_midi_files_deduplicated(self) -> None:
        """Windows 不区分大小写，*.mid 和 *.MID 是同一批文件，不能列两遍。"""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.mid", "b.MID", "c.midi", "d.txt", "e.Midi"):
                Path(tmp, name).write_bytes(b"")
            names = [p.name for p in _midi_files(Path(tmp))]
            self.assertEqual(sorted(names), sorted(["a.mid", "b.MID", "c.midi", "e.Midi"]))

    def test_file_list_has_no_duplicates(self) -> None:
        names = list(self.launcher.file_list.get(0, "end"))
        self.assertGreater(len(names), 0)
        self.assertEqual(len(names), len(set(names)), names)

    def test_misc_labels_are_collected_per_track(self) -> None:
        """杂项两条轨道各填各的名字，不能互相覆盖（这是之前的 bug）。"""
        for row, name in zip(self.launcher.rows, ("甲", "乙")):
            row["mode"].set(SLOT_TO_LABEL["misc"])
            row["label"].set(name)
        assignment = self.launcher._collect()
        self.assertIsNotNone(assignment, self.box.calls)
        self.assertEqual(assignment.label_for("misc", 0), "甲")
        self.assertEqual(assignment.label_for("misc", 1), "乙")

        # 回填到界面也要各回各位
        for row in self.launcher.rows:
            row["label"].set("")
        self.launcher._apply(assignment)
        self.assertEqual([row["label"].get() for row in self.launcher.rows],
                         ["甲", "乙"])

    def test_rows_match_tracks(self) -> None:
        self.assertEqual(len(self.launcher.rows), self.launcher.song.track_count)
        self.assertEqual([r["track"].index for r in self.launcher.rows], [0, 1])

    def test_saved_preset_is_applied(self) -> None:
        self.assertEqual(self.launcher.rows[0]["mode"].get(), SLOT_TO_LABEL["piano1"])
        self.assertEqual(self.launcher.rows[1]["mode"].get(), SLOT_TO_LABEL["piano2"])

    def test_misc_accepts_multiple_tracks(self) -> None:
        # 这是之前的 bug：第二条件杂项被当成「同一区域重复」挡掉了
        self._set_all(SLOT_TO_LABEL["misc"])
        assignment = self.launcher._collect()
        self.assertIsNotNone(assignment, self.box.calls)
        self.assertEqual(assignment.misc, (0, 1))
        self.assertEqual(self.box.calls, [])

    def test_single_slot_conflict_is_rejected(self) -> None:
        self._set_all(SLOT_TO_LABEL["piano1"])
        self.assertIsNone(self.launcher._collect())
        self.assertTrue(any("绑定冲突" in text for _, text in self.box.calls))

    def test_empty_binding_is_rejected(self) -> None:
        self._set_all("不显示")
        self.assertIsNone(self.launcher._collect())
        self.assertTrue(any("还没有绑定" in text for _, text in self.box.calls))

    def test_mixed_binding(self) -> None:
        self.launcher.rows[0]["mode"].set(SLOT_TO_LABEL["misc"])
        self.launcher.rows[1]["mode"].set(SLOT_TO_LABEL["chord"])
        assignment = self.launcher._collect()
        self.assertEqual(assignment.misc, (0,))
        self.assertEqual(assignment.chord, 1)

    def test_custom_label_is_kept(self) -> None:
        self._set_all("不显示")
        self.launcher.rows[0]["mode"].set(SLOT_TO_LABEL["piano1"])
        self.launcher.rows[0]["label"].set("主钢琴")
        assignment = self.launcher._collect()
        self.assertEqual(dict(assignment.labels), {"piano1": "主钢琴"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
