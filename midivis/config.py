"""配置文件与预设。

两个文件，都在项目根目录：

``settings.ini``  窗口、版面、和弦参数。**不再每次敲命令参数**。
``presets.ini``   按文件名记录「哪条轨道绑到哪个区域」，播放一次就记住。

``presets.ini`` 的每个 section 就是一个 MIDI 文件名，内容与 ``--assign`` 的语法
完全一致，所以命令行和图形启动器共用同一套解析：

.. code-block:: ini

    [example.mid]
    drum =
    piano1 = 0
    piano2 = 1
    chord =
    misc =
    label.piano1 = 主钢琴
"""

from __future__ import annotations

import configparser
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .show import (
    MISC_CAPACITY,
    Assignment,
    CompileError,
    Settings,
)
from .theme import DEFAULT_ACCENT, RGB, parse_hex

SETTINGS_NAME = "settings.ini"
PRESETS_NAME = "presets.ini"

DEFAULT_SETTINGS_TEXT = """\
; MIDI 可视化播放器 —— 设置
; 改完直接重启程序即可，不需要命令行参数。

[window]
; 16:9。全屏时不显示 Windows 标题栏；窗口模式下用这两个值开窗。
width = 1920
height = 1080
fullscreen = true
; 30 / 45 / 60 实测都能跑满
fps = 30
; 主题底色，六位十六进制。默认纯黑，与概念图一致。
accent = 000000

[layout]
; 钢琴 / 和弦的卷帘一屏画几小节
bars_per_screen = 2
; 鼓谱规格：auto / 4 / 5 / 6 / 7（auto = 按鼓组实际音域自动挑）
drum_grid = auto
; 音名列最多显示几个（保留最低的）
note_cap = 7

[playback]
; 播放窗口出现后等几秒再开始（0 = 立刻开始）。R 重播也会重新等。
; 录屏时留出时间收拾环境。
start_delay = 0

[chord]
; 和弦识别的量化网格（单位：拍）。0.25 = 十六分音符
grid_beats = 0.25
; 同一和弦被重击时，间隔不超过这个值就合并成一段
merge_gap_beats = 0.5
; 至少几个音级才算和弦
min_pitch_classes = 3
"""


# --------------------------------------------------------------------------- #
@dataclass
class WindowConfig:
    width: int = 1920
    height: int = 1080
    fullscreen: bool = True
    fps: float = 30.0
    accent: RGB = DEFAULT_ACCENT

    def size(self) -> tuple[int, int]:
        return (max(320, self.width), max(240, self.height))


@dataclass
class Config:
    window: WindowConfig = field(default_factory=WindowConfig)
    bars_per_screen: int = 2
    drum_grid: int | None = None       # None = auto
    note_cap: int = 7
    chord_grid_beats: float = 0.25
    chord_merge_gap_beats: float = 0.5
    chord_min_pitch_classes: int = 3
    start_delay: float = 0.0           # 播放窗口出现后等几秒再开始
    path: Path | None = None

    # ------------------------------------------------------------------ #
    @classmethod
    def load(cls, path: str | Path) -> "Config":
        """读配置；文件不存在就写一份默认值出来。"""
        target = Path(path)
        if not target.exists():
            target.write_text(DEFAULT_SETTINGS_TEXT, encoding="utf-8")
            return cls(path=target)

        parser = configparser.ConfigParser()
        # utf-8-sig：用记事本改过一次就会带上 BOM，直接 utf-8 读会把 BOM 当成
        # section 名的一部分，报 MissingSectionHeaderError。
        parser.read(target, encoding="utf-8-sig")
        config = cls(path=target)

        window = parser["window"] if parser.has_section("window") else None
        if window is not None:
            config.window.width = _int(window, "width", config.window.width)
            config.window.height = _int(window, "height", config.window.height)
            config.window.fullscreen = _bool(window, "fullscreen", config.window.fullscreen)
            config.window.fps = _float(window, "fps", config.window.fps)
            accent = window.get("accent", "").strip()
            if accent:
                try:
                    config.window.accent = parse_hex(accent)
                except ValueError:
                    pass

        layout = parser["layout"] if parser.has_section("layout") else None
        if layout is not None:
            config.bars_per_screen = max(1, _int(layout, "bars_per_screen",
                                                 config.bars_per_screen))
            config.note_cap = max(1, _int(layout, "note_cap", config.note_cap))
            grid = layout.get("drum_grid", "").strip().lower()
            if grid in ("4", "5", "6", "7"):
                config.drum_grid = int(grid)
            elif grid in ("auto", ""):
                config.drum_grid = None

        chord = parser["chord"] if parser.has_section("chord") else None
        if chord is not None:
            config.chord_grid_beats = _float(chord, "grid_beats", config.chord_grid_beats)
            config.chord_merge_gap_beats = _float(chord, "merge_gap_beats",
                                                  config.chord_merge_gap_beats)
            config.chord_min_pitch_classes = _int(chord, "min_pitch_classes",
                                                  config.chord_min_pitch_classes)

        playback = parser["playback"] if parser.has_section("playback") else None
        if playback is not None:
            config.start_delay = max(0.0, _float(playback, "start_delay",
                                                 config.start_delay))

        return config

    # ------------------------------------------------------------------ #
    def to_settings(self) -> Settings:
        return Settings(
            bars_per_screen=self.bars_per_screen,
            note_cap=self.note_cap,
            chord_grid_beats=self.chord_grid_beats,
            chord_merge_gap_beats=self.chord_merge_gap_beats,
            chord_min_pitch_classes=self.chord_min_pitch_classes,
            drum_grid_size=self.drum_grid,
        )

    def theme(self):
        from .theme import Theme

        return Theme.of(self.window.accent)

    def update_window(self, *, width: int | None = None, height: int | None = None,
                      fullscreen: bool | None = None) -> None:
        """就地改写 ``settings.ini`` 里的 [window] 三项，**保留注释和排版**。

        ``save()`` 是整份重写，会丢掉手写的注释；启动器改显示选项走这里。
        """
        if width is not None:
            self.window.width = max(320, width)
        if height is not None:
            self.window.height = max(240, height)
        if fullscreen is not None:
            self.window.fullscreen = fullscreen
        if self.path is None:
            return

        text = (self.path.read_text(encoding="utf-8")
                if self.path.exists() else DEFAULT_SETTINGS_TEXT)
        text = _patch_section(text, "window", {
            "width": str(self.window.width),
            "height": str(self.window.height),
            "fullscreen": "true" if self.window.fullscreen else "false",
        })
        self.path.write_text(text, encoding="utf-8")

    def update_playback(self, *, start_delay: float | None = None) -> None:
        """就地改写 ``settings.ini`` 的 [playback]，同样保留注释。"""
        if start_delay is not None:
            self.start_delay = max(0.0, float(start_delay))
        if self.path is None:
            return
        text = (self.path.read_text(encoding="utf-8")
                if self.path.exists() else DEFAULT_SETTINGS_TEXT)
        text = _patch_section(text, "playback", {
            "start_delay": f"{self.start_delay:g}",
        })
        self.path.write_text(text, encoding="utf-8")

    def save(self) -> None:
        if self.path is None:
            return
        parser = configparser.ConfigParser()
        parser["window"] = {
            "width": str(self.window.width),
            "height": str(self.window.height),
            "fullscreen": "true" if self.window.fullscreen else "false",
            "fps": f"{self.window.fps:g}",
            "accent": "%02x%02x%02x" % self.window.accent,
        }
        parser["layout"] = {
            "bars_per_screen": str(self.bars_per_screen),
            "drum_grid": "auto" if self.drum_grid is None else str(self.drum_grid),
            "note_cap": str(self.note_cap),
        }
        parser["chord"] = {
            "grid_beats": f"{self.chord_grid_beats:g}",
            "merge_gap_beats": f"{self.chord_merge_gap_beats:g}",
            "min_pitch_classes": str(self.chord_min_pitch_classes),
        }
        parser["playback"] = {"start_delay": f"{self.start_delay:g}"}
        self.path.write_text("", encoding="utf-8")
        with open(self.path, "w", encoding="utf-8") as handle:
            parser.write(handle)


def _patch_section(text: str, section: str, values: dict[str, str]) -> str:
    """在 ini 文本里就地改某个节的若干键，其余内容（含注释）原样保留。"""
    lines = text.splitlines()
    target = section.lower()
    start: int | None = None
    end: int | None = None

    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if start is None:
                if stripped[1:-1].strip().lower() == target:
                    start = index
            else:
                end = index
                break

    if start is None:
        # 整个 [window] 节都不存在：追加一节
        lines += ["", f"[{section}]", *(f"{k} = {v}" for k, v in values.items())]
        return "\n".join(lines) + "\n"

    if end is None:
        end = len(lines)

    body = lines[start + 1:end]
    written: set[str] = set()
    pattern = re.compile(r"^(\s*)([A-Za-z_][\w]*)\s*[=:]\s*(.*)$")
    for position, line in enumerate(body):
        match = pattern.match(line)
        if not match:
            continue
        key = match.group(2).lower()
        if key in values:
            body[position] = f"{key} = {values[key]}"
            written.add(key)

    for key, value in values.items():
        if key not in written:
            body.append(f"{key} = {value}")

    return "\n".join(lines[:start + 1] + body + lines[end:]) + "\n"


def _int(section, key: str, default: int) -> int:
    try:
        return int(float(section.get(key, str(default))))
    except (TypeError, ValueError):
        return default


def _float(section, key: str, default: float) -> float:
    try:
        return float(section.get(key, str(default)))
    except (TypeError, ValueError):
        return default


def _bool(section, key: str, default: bool) -> bool:
    raw = section.get(key, "true" if default else "false").strip().lower()
    return raw in ("1", "true", "yes", "on", "是")


# --------------------------------------------------------------------------- #
# 绑定语法（命令行与启动器共用）
# --------------------------------------------------------------------------- #
ASSIGN_HELP = (
    '手动指定绑定点，分号分隔，如 "drum=2;piano=3;piano=8:Rhodes;'
    'chord=5;misc=11,12,13"。键：drum / piano / chord / misc；'
    "piano 可写两次；冒号后是画面上显示的乐器名。"
)


def parse_assignment(text: str) -> Assignment:
    """把 ``"drum=2;piano=3;piano=8"`` 解析成 Assignment。绝不自动补全。"""
    drum: int | None = None
    pianos: list[int] = []
    chord: int | None = None
    misc: list[int] = []
    labels: list[tuple[str, str]] = []

    for chunk in text.replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise CompileError(f"绑定项要写成 槽位=轨道序号，收到 {chunk!r}")
        key, value = chunk.split("=", 1)
        key, value = key.strip().lower(), value.strip()

        if key == "misc":
            for part in value.split(","):
                part = part.strip()
                if not part:
                    continue
                # misc 里每条轨道可以带自己的显示名：misc=11:Clarinet,12:Oboe
                name = None
                if ":" in part:
                    part, name = part.split(":", 1)
                    part, name = part.strip(), name.strip()
                index = _index(part)
                misc.append(index)
                if name:
                    labels.append((f"misc.{index}", name))
            continue
        if key not in ("drum", "piano", "chord"):
            raise CompileError(f"未知的槽位 {key!r}。可用：drum / piano / chord / misc")

        label = None
        if ":" in value:
            value, label = value.split(":", 1)
            value, label = value.strip(), label.strip()

        if key == "drum":
            drum = _index(value)
            if label:
                labels.append(("drum", label))
        elif key == "chord":
            chord = _index(value)
            if label:
                labels.append(("chord", label))
        else:
            if len(pianos) >= 2:
                raise CompileError("piano 最多写两次（画面上只有两块钢琴区）。")
            pianos.append(_index(value))
            if label:
                labels.append(("piano1" if len(pianos) == 1 else "piano2", label))

    if len(misc) > MISC_CAPACITY:
        raise CompileError(f"misc 最多 {MISC_CAPACITY} 个乐器，现在给了 {len(misc)} 个。")

    return Assignment(
        drum=drum,
        piano1=pianos[0] if len(pianos) > 0 else None,
        piano2=pianos[1] if len(pianos) > 1 else None,
        chord=chord,
        misc=tuple(misc),
        labels=tuple(labels),
    )


def _index(text: str) -> int:
    try:
        return int(text.strip())
    except ValueError:
        raise CompileError(f"轨道序号不是整数：{text!r}") from None


def format_assignment(assignment: Assignment) -> str:
    """Assignment → 一行 ``--assign`` 文本。"""
    labels = dict(assignment.labels)
    parts: list[str] = []
    for cli_key, slot, index in (
        ("drum", "drum", assignment.drum),
        ("piano", "piano1", assignment.piano1),
        ("piano", "piano2", assignment.piano2),
        ("chord", "chord", assignment.chord),
    ):
        if index is None:
            continue
        label = labels.get(slot)
        parts.append(f"{cli_key}={index}" + (f":{label}" if label else ""))
    if assignment.misc:
        items = []
        for index in assignment.misc:
            name = labels.get(f"misc.{index}")
            items.append(f"{index}:{name}" if name else str(index))
        parts.append("misc=" + ",".join(items))
    return ";".join(parts)


# --------------------------------------------------------------------------- #
class PresetStore:
    """按 MIDI 文件名保存绑定点与调。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.songs: dict[str, Assignment] = {}
        self.keys: dict[str, str] = {}
        self.grids: dict[str, int] = {}
        self.titles: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        self.songs = {}
        self.keys = {}
        self.grids = {}
        self.titles = {}
        if not self.path.exists():
            return
        parser = configparser.ConfigParser()
        parser.read(self.path, encoding="utf-8-sig")
        for name in parser.sections():
            section = parser[name]
            key = section.get("key", "").strip()
            if key:
                self.keys[name] = key
            title = section.get("title", "").strip()
            if title:
                self.titles[name] = title
            raw_grid = section.get("drum_grid", "").strip()
            if raw_grid.isdigit() and int(raw_grid) in (4, 5, 6, 7):
                self.grids[name] = int(raw_grid)
            try:
                self.songs[name] = _assignment_from_section(section)
            except CompileError:
                continue                      # 坏条目跳过，别让整个启动失败

    def get(self, filename: str) -> Assignment | None:
        return self.songs.get(filename)

    def get_key(self, filename: str) -> str | None:
        return self.keys.get(filename) or None

    def get_title(self, filename: str) -> str | None:
        """顶栏自定义标题；None 表示用文件名。"""
        return self.titles.get(filename) or None

    def set_title(self, filename: str, title: str | None) -> None:
        if title and title.strip():
            self.titles[filename] = title.strip()
        else:
            self.titles.pop(filename, None)
        self.save()

    def get_grid(self, filename: str) -> int | None:
        """这首歌上次选的鼓谱规格；None 表示按 settings.ini / 自动。"""
        return self.grids.get(filename)

    def set_grid(self, filename: str, grid: int | None) -> None:
        if grid is None:
            if filename in self.grids:
                self.grids.pop(filename)
                self.save()
            return
        self.grids[filename] = grid
        self.save()

    def put(self, filename: str, assignment: Assignment,
            key: str | None = None) -> None:
        self.songs[filename] = assignment
        if key:
            self.keys[filename] = key
        else:
            self.keys.pop(filename, None)
        self.save()

    def save(self) -> None:
        parser = configparser.ConfigParser()
        for name, assignment in sorted(self.songs.items()):
            section: dict[str, str] = {}
            for slot, index in (("drum", assignment.drum),
                                ("piano1", assignment.piano1),
                                ("piano2", assignment.piano2),
                                ("chord", assignment.chord)):
                section[slot] = "" if index is None else str(index)
            section["misc"] = ",".join(str(i) for i in assignment.misc)
            for slot, label in assignment.labels:
                section[f"label.{slot}"] = label
            section["key"] = self.keys.get(name, "")
            section["title"] = self.titles.get(name, "")
            grid = self.grids.get(name)
            section["drum_grid"] = "" if grid is None else str(grid)
            parser[name] = section

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as handle:
            parser.write(handle)


def _assignment_from_section(section) -> Assignment:
    def index_of(key: str) -> int | None:
        raw = section.get(key, "").strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    misc_raw = section.get("misc", "").strip()
    try:
        misc = tuple(int(part) for part in
                     misc_raw.replace(" ", "").split(",") if part)
    except ValueError:
        raise CompileError(f"misc 里不是轨道序号：{misc_raw!r}") from None

    # 裸的 label.misc 是修复前的遗留：那时杂项的名字按槽位存，多条轨道共用
    # 一个键、且根本没被用上。现在按轨道存 label.misc.<序号>，这个旧键永远是
    # 死数据，直接丢掉（下一次保存就把它从文件里清掉）。
    labels = tuple(
        (key[len("label."):], value.strip())
        for key, value in section.items()
        if key.startswith("label.") and value.strip()
        and key[len("label."):] != "misc"
    )
    return Assignment(
        drum=index_of("drum"),
        piano1=index_of("piano1"),
        piano2=index_of("piano2"),
        chord=index_of("chord"),
        misc=misc,
        labels=labels,
    )


def project_dir() -> Path:
    """程序根目录——``settings.ini`` / ``presets.ini`` / 曲子都放这里。

    * **源码运行**：本包的上一级（仓库根）。
    * **打包运行**（PyInstaller）：**exe 所在目录**。

    第二点很关键：冻结之后 ``__file__`` 指向包内部的 ``_internal``，而那里在
    onefile 模式下是临时目录、退出即删，``settings.ini`` 每次启动都会重来一遍；
    即使是 onedir，用户也不该去 ``_internal`` 里找配置。所以这里统一改成 exe 同级，
    也就是 portable（解压即用）的布局。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_paths() -> tuple[Path, Path]:
    root = project_dir()
    return root / SETTINGS_NAME, root / PRESETS_NAME
