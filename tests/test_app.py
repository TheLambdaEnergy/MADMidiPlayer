"""播放窗口的回归测试。

重点是那次「黑屏」的根因：``ImageTk.PhotoImage`` 不指定 master 时会挂到
``tkinter._default_root``。**两个独立的 ``tk.Tk()`` 是两个 Tcl 解释器**，图片名
在解释器之间不通用，于是往播放窗口的 canvas 上贴图会抛
``image "pyimage1" doesn't exist``，帧循环当场死掉、画面只剩黑底。

修复有两条，这里都锁住：
1. 播放窗口改用 ``Toplevel(master)`` 而不是另开 ``Tk()``；
2. ``PhotoImage(..., master=canvas)`` 显式指定从属。
"""

from __future__ import annotations

import tkinter as tk
import unittest

from PIL import Image, ImageTk

from midivis.app import _canvas_size, enable_dpi_awareness, screen_size


class TestDpiAndScreen(unittest.TestCase):
    def test_enable_dpi_awareness_is_safe(self) -> None:
        enable_dpi_awareness()          # 重复调用也不该抛

    def test_screen_size_is_positive(self) -> None:
        width, height = screen_size()
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)

    def test_canvas_size(self) -> None:
        # 窗口模式：就是请求的尺寸
        self.assertEqual(_canvas_size((1280, 720), False), (1280, 720))
        # 全屏模式：不超过屏幕（720p 全屏就是真 720p，居中显示）
        self.assertEqual(_canvas_size((640, 360), True), (640, 360))
        screen_w, screen_h = screen_size()
        self.assertEqual(_canvas_size((screen_w + 50, screen_h + 50), True),
                         (screen_w, screen_h))


class TestPhotoImageMaster(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest("没有可用的窗口系统")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_separate_tk_roots_need_explicit_master(self) -> None:
        """两个独立 Tk() 时，不指定 master 的 PhotoImage 贴不上——黑屏的根因。"""
        other = tk.Tk()
        other.withdraw()
        self.addCleanup(other.destroy)
        canvas = tk.Canvas(other, width=40, height=40)
        canvas.pack()
        other.update()

        image = Image.new("RGB", (40, 40), (255, 255, 255))

        stray = ImageTk.PhotoImage(image)          # 挂到 self.root 的解释器上
        with self.assertRaises(tk.TclError):
            canvas.create_image(0, 0, anchor="nw", image=stray)

        owned = ImageTk.PhotoImage(image, master=canvas)
        canvas.create_image(0, 0, anchor="nw", image=owned)   # 不该抛
        other.update()

    def test_toplevel_shares_interpreter(self) -> None:
        """Toplevel 与 master 共用解释器，所以现在启动器走这条路。"""
        player = tk.Toplevel(self.root)
        self.addCleanup(player.destroy)
        canvas = tk.Canvas(player, width=64, height=64, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        player.update()

        photo = ImageTk.PhotoImage(Image.new("RGB", (64, 64), (0, 0, 0)),
                                   master=canvas)
        canvas.create_image(0, 0, anchor="nw", image=photo)
        # 播放循环会复用同一张 PhotoImage 贴下一帧
        photo.paste(Image.new("RGB", (64, 64), (255, 255, 255)))
        player.update()


if __name__ == "__main__":
    unittest.main(verbosity=2)
