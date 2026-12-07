"""命令行入口。

不带任何参数就打开启动器（等价于双击 启动器.cmd）：

    python -m midivis

带文件则先看结构；给了 --assign 才编译播放：

    python -m midivis song.mid                            # 解析报告（含轨道序号）
    python -m midivis song.mid --assign "drum=2;piano=3"  # 直接播
    python -m midivis song.mid --render out/f.png --at 200

常用开关都会覆盖 settings.ini 里的同名设置。
"""

from __future__ import annotations

import argparse
import sys
import time

from .config import ASSIGN_HELP, Config, PresetStore, default_paths, parse_assignment
from .midi_io import MidiLoadError, load
from .report import dumps_json, dumps_show_json, show_report, text_report
from .show import Assignment, CompileError, compile_show


def _safe_stdio() -> None:
    """Windows 控制台默认是 GBK，轨道名里的 latin-1 残留字符会抛
    UnicodeEncodeError。规则：重定向到管道/文件时统一用 UTF-8，直接连终端时
    沿用终端编码、只放宽错误处理。

    ``pythonw.exe`` 下 ``sys.stdout`` / ``sys.stderr`` 是 None，直接跳过。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            if stream.isatty():
                stream.reconfigure(errors="backslashreplace")
            else:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError):
            pass


def parse_size(text: str) -> tuple[int, int]:
    try:
        width, height = text.lower().split("x")
        return int(width), int(height)
    except ValueError:
        raise CompileError(f"尺寸要写成 宽x高，例如 1280x720，收到 {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="midivis",
        description="MIDI 可视化播放器。不带参数运行会打开启动器。",
    )
    parser.add_argument("path", nargs="?", help="要解析的 .mid 文件（省略则打开启动器）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而不是文本报告")
    parser.add_argument("--assign", metavar="SPEC", help=ASSIGN_HELP)
    parser.add_argument("--launcher", action="store_true", help="强制打开启动器")
    parser.add_argument("--bars", type=int, metavar="N", help="覆盖每屏小节数")
    parser.add_argument("--grid", type=int, choices=(4, 5, 6, 7), metavar="N",
                        help="覆盖鼓谱规格")
    parser.add_argument("--size", metavar="WxH", help="覆盖画面尺寸")
    parser.add_argument("--accent", metavar="RRGGBB", help="覆盖主题底色")
    parser.add_argument("--key", metavar="KEY",
                        help="覆盖调，如 Gb / F# / Am（文件没调号时很有用）")
    parser.add_argument("--title", metavar="TEXT",
                        help="用这段文字替换顶栏显示的文件名")
    parser.add_argument("--window", action="store_true", help="窗口模式（临时关掉全屏）")
    parser.add_argument("--render", metavar="PATH", help="把某一时刻渲染成 PNG")
    parser.add_argument("--at", type=float, metavar="SEC", default=0.0,
                        help="--render 的时刻（秒）")
    parser.add_argument("--sheet", metavar="PATH", help="导出多帧接触表 PNG")
    parser.add_argument("--shots", type=int, metavar="N", default=6,
                        help="接触表包含几帧（默认 6）")
    parser.add_argument("--play", nargs="?", type=float, const=-1.0, metavar="SEC",
                        help="直接播放；给秒数则到时自动关闭")
    parser.add_argument("--fps", type=float, help="覆盖帧率")
    parser.add_argument("--delay", type=float, metavar="SEC",
                        help="窗口出现后等几秒再开始播放（R 重播也会重新等）")
    parser.add_argument("--timing", action="store_true", help="打印各阶段耗时")
    return parser


def main(argv: list[str] | None = None) -> int:
    _safe_stdio()
    # DPI 感知要早于任何窗口创建，否则全屏会被系统二次缩放
    from .app import enable_dpi_awareness

    enable_dpi_awareness()

    args = build_parser().parse_args(argv)

    settings_path, presets_path = default_paths()
    config = Config.load(settings_path)
    presets = PresetStore(presets_path)

    if args.launcher or not args.path:
        from .launcher import run_launcher

        return run_launcher(args.path)

    timer = time.perf_counter()
    try:
        song = load(args.path)
    except MidiLoadError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if args.timing:
        print(f"# 解析 {1000 * (time.perf_counter() - timer):.1f} ms", file=sys.stderr)

    wants_action = bool(args.render or args.sheet or args.play is not None)
    if not (wants_action or args.assign):
        print(dumps_json(song) if args.json else text_report(song))
        return 0

    assignment: Assignment | None = None
    if args.assign:
        try:
            assignment = parse_assignment(args.assign)
        except CompileError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
    else:
        assignment = presets.get(song.filename)

    if assignment is None:
        print("错误：还没有这首曲子的绑定点。", file=sys.stderr)
        print("      用 --assign 指定一次就会记住；或者直接运行 `python -m midivis` "
              "打开启动器。", file=sys.stderr)
        return 2

    try:
        settings = config.to_settings()
        if args.bars is not None:
            settings = _replace(settings, bars_per_screen=max(1, args.bars))
        if args.grid is not None:
            settings = _replace(settings, drum_grid_size=args.grid)

        # 调：命令行 > 预设 > 文件自带
        from .model import KeySignature

        key = None
        key_text = args.key or presets.get_key(song.filename)
        if key_text:
            try:
                key = KeySignature.parse_user(key_text)
            except ValueError as exc:
                print(f"错误：{exc}", file=sys.stderr)
                return 2

        title = (args.title or presets.get_title(song.filename) or "").strip() or None

        timer = time.perf_counter()
        show = compile_show(song, assignment, settings, key_override=key,
                            title=title)
        if args.timing:
            print(f"# 编译 {1000 * (time.perf_counter() - timer):.1f} ms", file=sys.stderr)

        # 顺手记住这次的绑定、调与标题，下次不用再敲
        presets.put(song.filename, assignment, key=key_text or None)
        if args.title:
            presets.set_title(song.filename, args.title)

        from .theme import Theme

        theme = Theme.from_hex(args.accent) if args.accent else config.theme()
        size = parse_size(args.size) if args.size else config.window.size()
        fps = args.fps if args.fps else config.window.fps

        if args.render:
            from .render import build_views
            from .render.frame import render_to_file
            views = build_views(show, size)
            timer = time.perf_counter()
            render_to_file(views, args.at, args.render, theme=theme)
            if args.timing:
                print(f"# 出图 {1000 * (time.perf_counter() - timer):.1f} ms",
                      file=sys.stderr)
            print(f"已写出 {args.render}")

        if args.sheet:
            from .render import build_views, contact_sheet
            views = build_views(show, size)
            contact_sheet(views, args.sheet, shots=max(1, args.shots),
                          size=size, theme=theme)
            print(f"已写出 {args.sheet}")

        if args.play is not None:
            from .app import play
            from .render import build_views
            views = build_views(show, size)
            start_delay = (args.delay if args.delay is not None
                           else config.start_delay)
            play(views, size=size, theme=theme, fps=fps,
                 fullscreen=config.window.fullscreen and not args.window,
                 start=0.0, delay=max(0.0, start_delay),
                 auto_close=None if args.play < 0 else args.play, report=True)

        printed = args.render or args.sheet or args.play is not None
        if not printed or args.json:
            print(dumps_show_json(show) if args.json else show_report(show))
    except CompileError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    return 0


def _replace(settings, **changes):
    from dataclasses import replace

    return replace(settings, **changes)


if __name__ == "__main__":
    raise SystemExit(main())
