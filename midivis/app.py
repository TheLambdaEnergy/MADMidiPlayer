"""实时播放窗口：Pillow 离屏渲染一帧，再整帧贴到 tkinter 上。

`design.txt` 第 12 行：开始播放后不能暂停、不能改设置，只有「停止」再重播。
所以这里没有暂停——热键只做「退出 / 全屏切换 / 重播」。

热键：
    Esc      退出
    F11      全屏 / 窗口切换
    R        从头重播

**两个踩过的坑**：

1. ``ImageTk.PhotoImage`` 不指定 master 时会挂到 ``tkinter._default_root``（也就是
   第一个 Tk 解释器，通常是启动器）。此时再往播放窗口的 canvas 上贴图就会报
   ``image "pyimage1" doesn't exist``，帧循环直接死掉，画面只剩黑底。所以所有
   PhotoImage 都必须显式 ``master=canvas``，并且优先用 Toplevel 而不是另开 Tk。
2. Windows 的 DPI 感知必须在**创建任何窗口之前**声明，否则进程已经按逻辑像素
   建过窗口，再声明也没用，全屏会被系统二次缩放。所以 ``enable_dpi_awareness()``
   要在程序入口就调用。
"""

from __future__ import annotations

import time
import tkinter as tk

from PIL import ImageTk

from .render.frame import render_frame
from .render.layout import ui_scale
from .render.scenes import StageViews
from .theme import DEFAULT_THEME, Theme

#: 出错时把 traceback 写到哪儿（pythonw 下没有控制台）
ERROR_LOG = "player_error.log"


def enable_dpi_awareness() -> None:
    """让 Tk 拿到真实像素，而不是被系统缩放过的尺寸。必须早于任何 Tk()。"""
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # 每显示器 DPI 感知
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass                                                # 非 Windows 就算了


def screen_size() -> tuple[int, int]:
    """主屏分辨率。优先走 Win32，避免为了问尺寸再建一个 Tk 解释器。"""
    try:
        import ctypes

        width = ctypes.windll.user32.GetSystemMetrics(0)
        height = ctypes.windll.user32.GetSystemMetrics(1)
        if width > 0 and height > 0:
            return (width, height)
    except Exception:
        pass
    root = tk.Tk()
    root.withdraw()
    size = (root.winfo_screenwidth(), root.winfo_screenheight())
    root.destroy()
    return size


def log_error() -> None:
    import traceback
    from pathlib import Path

    try:
        Path(ERROR_LOG).write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:
        pass


def _canvas_size(base: tuple[int, int], fullscreen: bool) -> tuple[int, int]:
    """全屏时按「请求的分辨率」渲染并居中，不强行拉到屏幕大小。

    这样选 720p 全屏就是真 720p（居中、两侧留主题色边），而不是把 720p
    拉伸到 1080p 变糊；选 1080p 在 1080p 屏上正好铺满。
    """
    if not fullscreen:
        return base
    screen_w, screen_h = screen_size()
    return (min(base[0], screen_w), min(base[1], screen_h))


def play(
    views: StageViews,
    *,
    size: tuple[int, int] | None = None,
    theme: Theme | None = None,
    fps: float = 30.0,
    start: float = 0.0,
    auto_close: float | None = None,
    report: bool = False,
    fullscreen: bool = True,
    title: str = "MIDI 可视化",
    master: tk.Misc | None = None,
    delay: float = 0.0,
) -> dict[str, float]:
    """打开窗口播放。返回实测统计（帧数、耗时、帧率）。

    ``master`` 给了就用它开一个 Toplevel（启动器走这条路，避免多解释器），
    没给就自己建一个 Tk（命令行走这条路）。

    ``delay`` 是「窗口出现后等几秒再开始」。等待期间显示第一帧静帧 + 顶栏倒计时；
    ``R`` 重播也会重新等一遍。
    """
    theme = theme or DEFAULT_THEME
    own_root = master is None
    if own_root:
        enable_dpi_awareness()
        root = tk.Tk()
    else:
        root = tk.Toplevel(master)

    base = size or (1280, 720)
    root.title(title)
    root.configure(background="#%02x%02x%02x" % theme.bg)
    root.attributes("-fullscreen", bool(fullscreen))
    if not fullscreen:
        root.geometry(f"{base[0]}x{base[1]}")

    current = _canvas_size(base, fullscreen)
    canvas = tk.Canvas(root, width=current[0], height=current[1],
                       highlightthickness=0, bd=0,
                       background="#%02x%02x%02x" % theme.bg)
    # 居中放置：全屏 + 720p 时两侧会留出主题色边，而不是被拉伸
    canvas.place(relx=0.5, rely=0.5, anchor="center")

    state: dict[str, object] = {
        "size": current, "photo": None, "item": None,
        "frames": 0, "period": 1.0 / max(1.0, fps),
        "opened": time.perf_counter(),
        "play_started": None,
        "wait_until": 0.0,
        "stop_at": (views.duration if auto_close is None
                    else min(views.duration, start + auto_close)),
        "done": False,
    }
    wait = max(0.0, float(delay))
    if wait <= 0:
        state["play_started"] = state["opened"]
    else:
        state["wait_until"] = float(state["opened"]) + wait

    stats: dict[str, float] = {"frames": 0.0, "elapsed": 0.0, "fps": 0.0}

    def show(image) -> None:
        photo = state["photo"]
        if photo is None:
            tk_photo = ImageTk.PhotoImage(image, master=canvas)
            state["photo"] = tk_photo
            state["item"] = canvas.create_image(0, 0, anchor="nw", image=tk_photo)
        else:
            photo.paste(image)

    def finish() -> None:
        if state["done"]:
            return
        state["done"] = True
        base = state["play_started"] or state["opened"]
        elapsed = time.perf_counter() - float(base)
        frames = int(state["frames"])
        stats.update(frames=float(frames), elapsed=elapsed,
                     fps=frames / elapsed if elapsed > 0 else 0.0)
        if report:
            print(f"帧数 {frames} / 耗时 {elapsed:.2f}s / 实测 {stats['fps']:.1f} fps")
        try:
            root.destroy()
        except tk.TclError:
            pass
        try:
            root.quit()
        except tk.TclError:
            pass

    def restart(_event=None) -> None:
        now = time.perf_counter()
        state["frames"] = 0
        if wait > 0:
            state["play_started"] = None
            state["wait_until"] = now + wait
        else:
            state["play_started"] = now

    def toggle_fullscreen(_event=None) -> None:
        going_full = not bool(root.attributes("-fullscreen"))
        root.attributes("-fullscreen", going_full)
        if not going_full:
            root.geometry(f"{base[0]}x{base[1]}")
        new_size = _canvas_size(base, going_full)
        state["size"] = new_size
        canvas.configure(width=new_size[0], height=new_size[1])
        state["photo"] = None
        state["item"] = None
        canvas.delete("all")
        root.update_idletasks()

    def tick() -> None:
        if state["done"]:
            return
        try:
            now = time.perf_counter()
            play_started = state["play_started"]

            # 等计时器：显示第一帧静帧 + 顶栏倒计时，不计数
            if play_started is None:
                remaining = float(state["wait_until"]) - now
                if remaining > 0:
                    show(render_frame(views, start, size=state["size"],
                                      theme=theme, countdown=remaining))
                    root.after(60, tick)
                    return
                state["play_started"] = now
                play_started = now

            t = start + (now - float(play_started))
            if t >= float(state["stop_at"]):
                finish()
                return

            show(render_frame(views, t, size=state["size"], theme=theme))
            state["frames"] = int(state["frames"]) + 1

            target = float(play_started) + int(state["frames"]) * float(state["period"])
            delay_ms = max(0, int((target - time.perf_counter()) * 1000))
            root.after(delay_ms, tick)
        except Exception:
            log_error()
            finish()

    root.bind("<Escape>", lambda _e: finish())
    root.bind("<F11>", toggle_fullscreen)
    root.bind("<r>", restart)
    root.bind("<R>", restart)
    root.protocol("WM_DELETE_WINDOW", finish)
    if own_root:
        root.after(0, tick)
    else:
        # Toplevel 已经由 master 的事件循环驱动，立刻起第一帧即可
        root.after_idle(tick)

    try:
        root.mainloop()
    except KeyboardInterrupt:
        # 控制台里按 Ctrl+C 不该吐一堆 traceback，安静退出就好
        finish()
    return stats


def scale_for(width: int, height: int) -> float:
    return ui_scale(width, height)
