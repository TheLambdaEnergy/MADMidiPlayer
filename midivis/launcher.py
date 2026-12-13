"""启动器：不敲命令也能选文件、指定绑定点、开播。

流程刻意只有三步：**选文件 → 每条轨道选区域 → 播放**。绑定点会按文件名存进
``presets.ini``，下次打开同一首曲子自动恢复，不用再点一遍。

热键与播放窗口一致：Esc 退出、F11 全屏切换、R 重播（播放中生效）。
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox

from .app import enable_dpi_awareness, play
from .config import Config, PresetStore, default_paths
from .midi_io import MidiLoadError, load
from .model import KeySignature
from .render import build_views
from .show import MISC_CAPACITY, Assignment, CompileError, Song, compile_show

#: (显示名, 槽位)
MODE_CHOICES: tuple[tuple[str, str | None], ...] = (
    ("不显示", None),
    ("鼓谱", "drum"),
    ("钢琴 1", "piano1"),
    ("钢琴 2", "piano2"),
    ("和弦", "chord"),
    ("杂项", "misc"),
)
LABEL_TO_SLOT = {label: slot for label, slot in MODE_CHOICES}
SLOT_TO_LABEL = {slot: label for label, slot in MODE_CHOICES}

#: 鼓谱规格：(显示名, 规格)。None = 自动（按鼓组音域挑，或跟 settings.ini）
GRID_CHOICES: tuple[tuple[str, int | None], ...] = (
    ("自动", None),
    ("4×4（16 格）", 4),
    ("5×5（25 格）", 5),
    ("6×6（36 格）", 6),
    ("7×7（49 格）", 7),
)
LABEL_TO_GRID = dict(GRID_CHOICES)
GRID_TO_LABEL = {value: label for label, value in GRID_CHOICES}

#: 显示选项
DISPLAY_MODES: tuple[str, ...] = ("全屏", "窗口")
RESOLUTIONS: dict[str, tuple[int, int]] = {
    "1920×1080": (1920, 1080),
    "1280×720": (1280, 720),
}

BG = "#101010"
FG = "#f0f0f0"
DIM = "#8a8a8a"
ACCENT = "#d06030"
PANEL = "#1a1a1a"


#: 认作 MIDI 的扩展名（小写比较）
MIDI_SUFFIXES = (".mid", ".midi")


def _midi_files(folder: Path) -> list[Path]:
    """目录里的 MIDI 文件，按名字排序。

    只遍历一次、统一按小写比较后缀：**Windows 的文件系统不区分大小写**，
    ``glob("*.mid")`` 和 ``glob("*.MID")`` 返回的是同一批文件，分别 glob 再相加
    会让每首歌在列表里出现两遍（这就是那个「文件显示两遍」的 bug）。
    """
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    return sorted(
        (p for p in entries if p.is_file() and p.suffix.lower() in MIDI_SUFFIXES),
        key=lambda p: p.name.lower(),
    )


def _pack_padding(widget: tk.Misc) -> int:
    """取控件在竖直方向上「请求高度之外」还占多少。

    两个容易漏的点：
    * ``pady`` 可能是 int、可能是 ``(10, 2)`` 这样的元组、也可能是 ``"10 2"`` 字符串；
    * ``ipady`` **不计入** ``winfo_reqheight()``，但它确实会让控件高 ``2*ipady``。
    """
    try:
        info = widget.pack_info()
    except tk.TclError:
        return 0

    total = 0
    raw = info.get("pady", 0)
    if isinstance(raw, (tuple, list)):
        for part in raw:
            try:
                total += int(float(part))
            except (TypeError, ValueError):
                pass
    else:
        for part in str(raw).split():
            try:
                total += int(float(part))
            except ValueError:
                pass

    try:
        total += 2 * int(info.get("ipady", 0) or 0)
    except (TypeError, ValueError):
        pass
    return total


class Launcher:
    WIDTH = 1120
    LEFT_WIDTH = 230

    def __init__(self, config: Config, presets: PresetStore,
                 start_file: str | None = None) -> None:
        self.config = config
        self.presets = presets
        self.song: Song | None = None
        self.rows: list[dict] = []

        self.root = tk.Tk()
        self.root.title("MIDI 可视化 — 启动器")
        self.root.configure(background=BG)
        self.root.geometry("1120x760")     # 占位，_build 里会按内容重算
        self.root.minsize(900, 600)
        self.root.protocol("WM_DELETE_WINDOW", self._quit)

        self._build()
        self._fit_window()
        self._fill_files()
        self._fill_display()
        if start_file:
            self._load(start_file)

    def _fit_window(self) -> None:
        """按左列内容算窗口高度。

        左列用了 ``pack_propagate(False)``（为了固定宽度），代价是它的内容高度
        不会传给窗口——窗口只会按右列算，于是底部的「播放」按钮被挤扁。这里自己
        把子控件的请求高度 **加上 pack 的 pady** 累起来，窗口和最小尺寸都按它来，
        以后再加控件也不会重演。
        """
        # 必须先让几何管理器算一遍：容器控件（Frame）在 idle 之前 reqheight 报 1，
        # 会把整行的高度漏掉。update_idletasks 只处理 idle 任务，不会把窗口显示出来。
        self.root.update_idletasks()
        content = sum(
            child.winfo_reqheight() + _pack_padding(child)
            for child in self.left.winfo_children()
        )
        # 顶部标题条 + 各层 pady + 一点点余量
        height = self.head.winfo_reqheight() + 18 + 12 + content + 12
        height = max(820, height)
        self.root.geometry(f"{self.WIDTH}x{height}")
        self.root.minsize(900, height)

    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        head = tk.Frame(self.root, background=BG)
        head.pack(fill="x", padx=14, pady=(12, 6))
        self.head = head
        tk.Label(head, text="MIDI 可视化", background=BG, foreground=ACCENT,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        self.status = tk.Label(head, text="选一首曲子", background=BG, foreground=DIM,
                               font=("Microsoft YaHei UI", 9))
        self.status.pack(side="right")

        body = tk.Frame(self.root, background=BG)
        body.pack(fill="both", expand=True, padx=14, pady=6)

        left = tk.Frame(body, background=BG, width=self.LEFT_WIDTH)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        self.left = left
        tk.Label(left, text="曲子", background=BG, foreground=DIM, anchor="w",
                 font=("Microsoft YaHei UI", 9)).pack(fill="x")
        self.file_list = tk.Listbox(left, background=PANEL, foreground=FG,
                                    selectbackground=ACCENT, selectforeground="#ffffff",
                                    borderwidth=0, highlightthickness=0,
                                    font=("Microsoft YaHei UI", 9), activestyle="none")
        self.file_list.pack(fill="both", expand=True, pady=(4, 6))
        self.file_list.bind("<<ListboxSelect>>", self._on_pick_file)

        tk.Button(left, text="浏览…", command=self._browse, background=PANEL,
                  foreground=FG, activebackground=ACCENT, activeforeground="#fff",
                  borderwidth=0, font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=2)
        tk.Button(left, text="重新读取文件夹", command=self._fill_files, background=PANEL,
                  foreground=DIM, activebackground=ACCENT, activeforeground="#fff",
                  borderwidth=0, font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=2)

        # 标题：填了就替换播放器顶栏的文件名，按曲子记住
        tk.Label(left, text="标题（留空显示文件名）", background=BG, foreground=DIM,
                 anchor="w", font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(10, 2))
        self.title_var = tk.StringVar()
        tk.Entry(left, textvariable=self.title_var, background=PANEL, foreground=FG,
                 insertbackground=FG, borderwidth=0, highlightthickness=0,
                 font=("Microsoft YaHei UI", 11)).pack(fill="x", ipady=3)

        # 调：文件有调号就自动填，也可手改（如 Gb、F#、Am）
        tk.Label(left, text="调（留空用文件自带的）", background=BG, foreground=DIM,
                 anchor="w", font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(10, 2))
        self.key_var = tk.StringVar()
        tk.Entry(left, textvariable=self.key_var, background=PANEL, foreground=FG,
                 insertbackground=FG, borderwidth=0, highlightthickness=0,
                 font=("Microsoft YaHei UI", 11)).pack(fill="x", ipady=3)
        self.key_hint = tk.Label(left, text="", background=BG, foreground=DIM,
                                 anchor="w", font=("Microsoft YaHei UI", 8))
        self.key_hint.pack(fill="x", pady=(2, 0))

        # 鼓谱规格：16/25/36/49 格，按曲子记住
        tk.Label(left, text="鼓谱区大小", background=BG, foreground=DIM, anchor="w",
                 font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(10, 2))
        self.grid_var = tk.StringVar(value=GRID_CHOICES[0][0])
        grid_menu = tk.OptionMenu(left, self.grid_var,
                                  *[label for label, _ in GRID_CHOICES])
        grid_menu.configure(background=PANEL, foreground=FG, activebackground=ACCENT,
                            activeforeground="#ffffff", borderwidth=0,
                            highlightthickness=0, anchor="w",
                            font=("Microsoft YaHei UI", 10))
        grid_menu["menu"].configure(background=PANEL, foreground=FG,
                                    activebackground=ACCENT, activeforeground="#ffffff")
        grid_menu.pack(fill="x")

        # 显示：全屏 / 窗口，1080p / 720p（全局偏好，写回 settings.ini）
        tk.Label(left, text="显示", background=BG, foreground=DIM, anchor="w",
                 font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(10, 2))
        display_row = tk.Frame(left, background=BG)
        display_row.pack(fill="x")
        self.fullscreen_var = tk.StringVar(value=DISPLAY_MODES[0])
        self.resolution_var = tk.StringVar(value=list(RESOLUTIONS)[0])
        for variable, choices in ((self.fullscreen_var, DISPLAY_MODES),
                                  (self.resolution_var, list(RESOLUTIONS))):
            menu = tk.OptionMenu(display_row, variable, *choices)
            menu.configure(background=PANEL, foreground=FG,
                           activebackground=ACCENT, activeforeground="#ffffff",
                           borderwidth=0, highlightthickness=0, anchor="w",
                           font=("Microsoft YaHei UI", 9))
            menu["menu"].configure(background=PANEL, foreground=FG,
                                   activebackground=ACCENT, activeforeground="#ffffff")
            menu.pack(side="left", fill="x", expand=True, padx=(0, 4))

        # 计时器：窗口出现后等几秒再开始，R 重播也重新等
        tk.Label(left, text="计时器（秒）", background=BG, foreground=DIM, anchor="w",
                 font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(10, 2))
        self.delay_var = tk.StringVar(value="0")
        tk.Entry(left, textvariable=self.delay_var, background=PANEL, foreground=FG,
                 insertbackground=FG, borderwidth=0, highlightthickness=0,
                 font=("Microsoft YaHei UI", 11)).pack(fill="x", ipady=3)
        tk.Label(left, text="窗口出现后等这么久再开始；按 R 重播也会重新等",
                 background=BG, foreground=DIM, anchor="w", justify="left",
                 wraplength=206, font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(2, 0))

        tk.Button(left, text="▶  播放", command=self._play, background=ACCENT,
                  foreground="#ffffff", activebackground="#e07040",
                  activeforeground="#ffffff", borderwidth=0,
                  font=("Microsoft YaHei UI", 12, "bold")).pack(fill="x", pady=(14, 2))
        tk.Label(left, text="Esc 退出 · F11 全屏 · R 重播", background=BG,
                 foreground=DIM, font=("Microsoft YaHei UI", 8)).pack(fill="x")

        right = tk.Frame(body, background=BG)
        right.pack(side="left", fill="both", expand=True)
        tk.Label(right, text="轨道 — 每条轨道选一个区域（同一区域只能放一条轨道，杂项最多 8 条）",
                 background=BG, foreground=DIM, anchor="w",
                 font=("Microsoft YaHei UI", 9)).pack(fill="x")

        holder = tk.Frame(right, background=BG)
        holder.pack(fill="both", expand=True, pady=(4, 0))
        self.canvas = tk.Canvas(holder, background=BG, highlightthickness=0)
        scroll = tk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, background=BG)
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.configure(yscrollcommand=scroll.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    # ------------------------------------------------------------------ #
    def _on_wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _fill_files(self) -> None:
        self.file_list.delete(0, "end")
        files = _midi_files(Path(default_paths()[0]).parent)
        for path in files:
            self.file_list.insert("end", path.name)
        self.status.configure(text=f"{len(files)} 首曲子")

    def _fill_display(self) -> None:
        """显示与计时器都是全局的，直接从 settings.ini 读。"""
        window = self.config.window
        self.fullscreen_var.set(DISPLAY_MODES[0] if window.fullscreen
                                else DISPLAY_MODES[1])
        label = f"{window.width}×{window.height}"
        self.resolution_var.set(label if label in RESOLUTIONS
                                else list(RESOLUTIONS)[0])
        self.delay_var.set(f"{self.config.start_delay:g}")

    def _browse(self) -> None:
        chosen = filedialog.askopenfilename(
            title="选择 MIDI 文件",
            filetypes=[("MIDI", "*.mid *.midi *.MID *.MIDI"), ("所有文件", "*.*")],
        )
        if chosen:
            self._load(chosen)

    def _on_pick_file(self, _event=None) -> None:
        selection = self.file_list.curselection()
        if not selection:
            return
        folder = Path(default_paths()[0]).parent
        self._load(str(folder / self.file_list.get(selection[0])))

    # ------------------------------------------------------------------ #
    def _load(self, path: str) -> None:
        try:
            self.song = load(path)
        except MidiLoadError as exc:
            messagebox.showerror("读不了这个文件", str(exc))
            return
        self.path = Path(path)
        self._build_rows()
        preset = self.presets.get(self.path.name)
        if preset is not None:
            self._apply(preset)
            self.status.configure(text=f"{self.path.name} · 已套用上次的绑定")
        else:
            self.status.configure(text=f"{self.path.name} · 请指定绑定")
        self._fill_title()
        self._fill_key()
        self._fill_grid()

    def _fill_title(self) -> None:
        """标题：只有用户填过才有；留空表示顶栏显示文件名。"""
        self.title_var.set(self.presets.get_title(self.path.name) or "")

    def _fill_key(self) -> None:
        """调：优先用手动存的，其次用文件自带的，都没有就留空。"""
        assert self.song is not None
        saved = self.presets.get_key(self.path.name)
        if saved:
            self.key_var.set(saved)
        elif self.song.key is not None:
            self.key_var.set(self.song.key.short)
        else:
            self.key_var.set("")
        self.key_hint.configure(
            text=(f"文件自带：{self.song.key.short}" if self.song.key is not None
                  else "文件没有调号，请手动填写")
        )

    def _fill_grid(self) -> None:
        """鼓谱规格：按曲子记住，默认「自动」（按鼓组音域挑）。"""
        saved = self.presets.get_grid(self.path.name)
        self.grid_var.set(GRID_TO_LABEL.get(saved, GRID_CHOICES[0][0]))

    def _build_rows(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        self.rows = []
        assert self.song is not None

        header = ("序号", "名称", "音符", "通道", "区域", "显示名")
        widths = (5, 34, 7, 7, 10, 20)
        for column, (text, width) in enumerate(zip(header, widths)):
            label = tk.Label(self.inner, text=text, background=BG, foreground=DIM,
                             anchor="w", width=width,
                             font=("Microsoft YaHei UI", 8))
            label.grid(row=0, column=column, sticky="w", padx=3, pady=(0, 4))

        for order, track in enumerate(self.song.tracks, start=1):
            row = len(self.rows) + 1
            base = {"background": BG, "foreground": FG if track.has_notes else DIM,
                    "font": ("Microsoft YaHei UI", 9), "anchor": "w"}
            tk.Label(self.inner, text=str(track.index), width=widths[0], **base).grid(
                row=row, column=0, sticky="w", padx=3)
            name = track.display_name
            tk.Label(self.inner, text=name[:34], width=widths[1], **base).grid(
                row=row, column=1, sticky="w", padx=3)
            tk.Label(self.inner, text=str(track.note_count), width=widths[2], **base).grid(
                row=row, column=2, sticky="w", padx=3)
            channels = ",".join(str(c + 1) for c in track.channels)
            tk.Label(self.inner, text=channels or "-", width=widths[3], **base).grid(
                row=row, column=3, sticky="w", padx=3)

            mode_var = tk.StringVar(value=MODE_CHOICES[0][0])
            menu = tk.OptionMenu(self.inner, mode_var, *[c[0] for c in MODE_CHOICES])
            menu.configure(width=widths[4], background=PANEL, foreground=FG,
                           activebackground=ACCENT, activeforeground="#ffffff",
                           borderwidth=0, highlightthickness=0,
                           font=("Microsoft YaHei UI", 9), anchor="w")
            menu["menu"].configure(background=PANEL, foreground=FG,
                                   activebackground=ACCENT, activeforeground="#ffffff")
            menu.grid(row=row, column=4, sticky="w", padx=3, pady=1)

            label_var = tk.StringVar(value="")
            entry = tk.Entry(self.inner, textvariable=label_var, width=widths[5],
                             background=PANEL, foreground=FG, insertbackground=FG,
                             borderwidth=0, highlightthickness=0,
                             font=("Microsoft YaHei UI", 9))
            entry.grid(row=row, column=5, sticky="w", padx=3, pady=1)

            self.rows.append({
                "track": track, "mode": mode_var, "label": label_var,
            })

    def _apply(self, assignment: Assignment) -> None:
        mapping: dict[int, tuple[str, str]] = {}
        for slot, index in (("drum", assignment.drum),
                            ("piano1", assignment.piano1),
                            ("piano2", assignment.piano2),
                            ("chord", assignment.chord)):
            if index is not None:
                mapping[index] = (slot, assignment.label_for(slot) or "")
        for index in assignment.misc:
            # 杂项是多条轨道共用一格，名字按轨道号取
            mapping.setdefault(index, ("misc",
                                       assignment.label_for("misc", index) or ""))

        for row in self.rows:
            slot, label = mapping.get(row["track"].index, (None, ""))
            row["mode"].set(SLOT_TO_LABEL[slot])
            if label:
                row["label"].set(label)

    # ------------------------------------------------------------------ #
    def _collect(self) -> Assignment | None:
        drum = piano1 = piano2 = chord = None
        misc: list[int] = []
        labels: list[tuple[str, str]] = []
        used: dict[str, int] = {}          # 单槽位 → 轨道号

        for row in self.rows:
            slot = LABEL_TO_SLOT[row["mode"].get()]
            if slot is None:
                continue
            index = row["track"].index
            label = row["label"].get().strip()

            if slot == "misc":
                # 杂项可以放多条，只挡「同一个轨道放两次」和「超出 8 个」
                if index in misc:
                    messagebox.showerror("重复绑定", f"轨道 {index} 已经在杂项里了。")
                    return None
                if len(misc) >= MISC_CAPACITY:
                    messagebox.showerror(
                        "杂项放不下了", f"杂项最多 {MISC_CAPACITY} 个乐器。")
                    return None
                misc.append(index)
                if label:
                    labels.append((f"misc.{index}", label))
                continue

            if slot in used:
                messagebox.showerror(
                    "绑定冲突",
                    f"轨道 {index} 和轨道 {used[slot]} 都想放到「{SLOT_TO_LABEL[slot]}」。\n"
                    f"同一区域只能放一条轨道。",
                )
                return None
            used[slot] = index
            if slot == "drum":
                drum = index
            elif slot == "piano1":
                piano1 = index
            elif slot == "piano2":
                piano2 = index
            else:
                chord = index
            if label:
                labels.append((slot, label))

        if not (drum is not None or piano1 is not None or piano2 is not None
                or chord is not None or misc):
            messagebox.showinfo("还没有绑定", "请至少给一条轨道选一个区域。")
            return None

        return Assignment(drum=drum, piano1=piano1, piano2=piano2,
                          chord=chord, misc=tuple(misc), labels=tuple(labels))

    def _play(self) -> None:
        if self.song is None:
            messagebox.showinfo("先选一首曲子", "左边列表里没有可播的 MIDI。")
            return
        assignment = self._collect()
        if assignment is None:
            return

        key_text = self.key_var.get().strip()
        key = None
        if key_text:
            try:
                key = KeySignature.parse_user(key_text)
            except ValueError as exc:
                messagebox.showerror("调写错了", str(exc))
                return

        try:
            settings = self.config.to_settings()
            grid = LABEL_TO_GRID.get(self.grid_var.get())
            if grid is not None:
                settings = replace(settings, drum_grid_size=grid)
            show = compile_show(self.song, assignment, settings,
                                key_override=key,
                                title=self.title_var.get().strip() or None)
        except CompileError as exc:
            messagebox.showerror("无法播放", str(exc))
            return

        self.presets.put(self.path.name, assignment, key=key_text or None)
        self.presets.set_grid(self.path.name, grid)
        self.presets.set_title(self.path.name, self.title_var.get())

        # 显示选项是全局偏好，用到时才写回 settings.ini（保留注释）
        fullscreen = self.fullscreen_var.get() == DISPLAY_MODES[0]
        target_size = RESOLUTIONS.get(self.resolution_var.get(), (1920, 1080))
        if (self.config.window.fullscreen != fullscreen
                or self.config.window.size() != target_size):
            self.config.update_window(width=target_size[0], height=target_size[1],
                                      fullscreen=fullscreen)

        raw_delay = self.delay_var.get().strip()
        try:
            start_delay = float(raw_delay) if raw_delay else 0.0
        except ValueError:
            messagebox.showerror("计时器填错了",
                                 f"要填秒数（可带小数），收到 {raw_delay!r}")
            return
        if start_delay < 0:
            start_delay = 0.0
        if start_delay > 600:
            messagebox.showerror("计时器太长了", "最多 600 秒。")
            return
        if abs(self.config.start_delay - start_delay) > 1e-9:
            self.config.update_playback(start_delay=start_delay)

        window = self.config.window
        views = build_views(show, target_size)
        theme = self.config.theme()

        self.root.withdraw()
        try:
            # master=self.root：复用启动器的 Tk 解释器开一个 Toplevel，
            # 别另起 Tk——否则 PhotoImage 会挂到默认解释器上，画面全黑。
            play(views, size=target_size, theme=theme, fps=window.fps,
                 fullscreen=fullscreen, title=self.path.name,
                 master=self.root, delay=start_delay)
        except Exception:
            report_crash()
        finally:
            self.root.deiconify()
            self.status.configure(text=f"{self.path.name} · 绑定已保存")

    def _quit(self) -> None:
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


# --------------------------------------------------------------------------- #
def report_crash() -> None:
    """pythonw 下没有控制台，把 traceback 写进文件并弹窗，别再静默闪退。"""
    import traceback

    text = traceback.format_exc()
    log = default_paths()[0].parent / "launcher_error.log"
    try:
        log.write_text(text, encoding="utf-8")
    except OSError:
        log = None
    try:
        from tkinter import messagebox

        messagebox.showerror(
            "出错了",
            f"{text[-1200:]}\n\n完整信息已写入：{log}" if log else text[-1200:],
        )
    except Exception:
        pass


def run_launcher(start_file: str | None = None) -> int:
    # DPI 感知必须早于第一个窗口，否则全屏会被 Windows 二次缩放糊掉
    enable_dpi_awareness()
    settings_path, presets_path = default_paths()
    try:
        config = Config.load(settings_path)
        presets = PresetStore(presets_path)
        Launcher(config, presets, start_file).run()
    except Exception:
        report_crash()
        return 1
    return 0
