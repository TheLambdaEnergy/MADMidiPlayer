# MADMIDIPlayer

以独特的视觉风格呈现音符艺术

![1080p 单帧演示图](out/hero_1080.png)

---

## 快速开始

```
双击  启动器.cmd
```

会打开图形启动器：左边选曲子，右边给每条轨道选区域，点「▶ 播放」。
绑定点会按文件名存进 `presets.ini`，**下次打开同一首曲子时自动加载上次的设置**。

左侧的四个开关：

- **标题**：填了就替换播放器**顶栏左侧**的文件名文字（比如把
  `TH08_13.ヴォヤージュ1969 - (ZUN).mid` 改成 `ヴォヤージュ1969`）；
  留空就照旧显示文件名；
- **调**：文件有调号就自动填，没写就手填（`Gb` / `F#` / `Am`）；
- **鼓谱区大小**：`自动` / `4×4（16 格）` / `5×5（25 格）` / `6×6（36 格）` / `7×7（49 格）`
  「自动」= 按这条鼓轨实际用到的音域挑最小规格；
- **显示**：`全屏 / 窗口` × `1920×1080 / 1280×720` 全屏时按所选分辨率渲染并居中。
- **计时器（秒）**：窗口出现后先显示第一帧静帧，等这么多秒才开始播放。顶栏最右
  那一格（平时是节拍器）在等待期间显示倒计时数字。**按 `R` 重播也会重新等一遍**。
  录屏时留出收拾环境的时间。

也可以走命令行（首次需要 .venv，见下）：

```powershell
# 不带参数 = 启动器
.venv\Scripts\python.exe -m midivis

# 直接播（绑定点已存过的话）
.venv\Scripts\python.exe -m midivis song.mid --play

# 看结构 / 出图
.venv\Scripts\python.exe -m midivis song.mid
.venv\Scripts\python.exe -m midivis song.mid --render out/f.png --at 200
.venv\Scripts\python.exe -m midivis song.mid --sheet out/sheet.png --shots 6

# 测试（176 个用例）
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

环境（只两个包）：

```powershell
C:\Python314\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # mido + pillow
```

## 配置

`settings.ini`（窗口、版面、和弦参数，改完重启生效）：

```ini
[window]
width = 1920
height = 1080
fullscreen = true
fps = 30
accent = 000000        ; 主题底色，十六进制

[layout]
bars_per_screen = 2    ; 卷帘一屏几小节
drum_grid = auto       ; auto / 4 / 5 / 6 / 7
note_cap = 7

[playback]
start_delay = 0        ; 窗口出现后等几秒再开始（R 重播也会重新等）

[chord]
grid_beats = 0.25      ; 量化网格（拍）
merge_gap_beats = 0.5  ; 重击合并阈值
min_pitch_classes = 3  ; 几个音级才算和弦
```

`presets.ini`（**由程序自动写入**，每个 section 是一个 MIDI 文件名）：

```ini
[example.mid]
drum =
piano1 = 0
piano2 = 1
chord =
misc = 2,3
label.piano1 = 主钢琴
label.misc.2 = 单簧管
label.misc.3 = 双簧管
key = Gb
title = 我的标题
drum_grid =
```

### 标题

**启动器左侧的「标题」输入框**填了内容，播放器顶栏左侧就显示它，替代文件名的长串
（命令行对应 `--title`）。留空（或只填空格）就照旧显示文件名。按曲子记住。

### 乐器显示名

启动器右侧每条轨道后面有「显示名」输入框，填了就替代轨道自带的 `display_name`。
命令行写成冒号后缀：`drum=2:DRUMS;piano=3:Piano 1`。

**杂项区**一格能塞 8 个乐器，所以名字按轨道号存，写作 `label.misc.<轨道序号>`；
命令行对应 `misc=11:单簧管,12:双簧管`。留空就用轨道自己的名字。

### 调（调式）

顶栏右侧显示调。优先读 MIDI 文件自带的调号；文件没写调号时显示 `UNDEFINED`，可以在
**启动器左侧的「调」输入框**里填，或命令行 `--key Gb`。填过一次就按文件名记住。

写法：大调直接写音名（`Gb`、`F#`、`C`），小调加 `m`（`Am`、`C#m`）。它会同时影响
和弦名里的升降号写法——填 `Gb` 之后和弦就按降号拼。


## 画面分区（固定五个）

```
┌──────────────────────────────────────────────────────────┐
│ 文件名              BPM  拍号  调式                     ♩   │
├──────────────────┬───────────────────────────────────────┤
│                  │  钢琴 1（音名 + 卷帘）                 │
│     鼓谱          ├───────────────────────────────────────┤
│  4×4/5×5/6×6/7×7  │  钢琴 2（音名 + 卷帘）                 │
├──────────────────┼───────────────────────────────────────┤
│   杂项（4 行×2 列）│ 和弦（音名 + 卷帘 + 十二平均律圆图）   │
└──────────────────┴───────────────────────────────────────┘
```


## 代码结构

```
midivis/
  model.py       纯数据 + 时间换算（无 IO、无第三方依赖）
  textfix.py     元事件文本编码修复（UTF-8 / CJK / latin-1）
  midi_io.py     唯一接触 mido 的地方：.mid → Song
  bars.py        小节切分：tick ↔ 小节 ↔ 屏幕
  chords.py      和弦识别 + 和声段合并
  drums.py       GM 打击乐 → N×N 方格（4/5/6/7）
  show.py        演出编译：Song + 手动绑定 → 不可变的 Show
  config.py      settings.ini / presets.ini + 绑定语法
  theme.py       底色 + 白，固定色阶
  app.py         播放窗口（全屏、DPI、热键）
  launcher.py    图形启动器
  render/
    canvas.py    Pillow 后端：字体选择、3× 超采样文字、缓存
    layout.py    五区版面 + 分辨率缩放
    scenes.py    顶栏 + 四个控件的绘制
    frame.py     离屏出图 / 接触表 / 定帧序列导出
  report.py      文本报告 / JSON
  __main__.py    CLI
fonts/            随程序分发的字体（OCR-A，公共领域）
tests/
  test_parse.py     解析层
  test_analysis.py  小节 / 和弦 / 鼓谱 / 编译
  test_render.py    主题 / 版面 / 字体 / 视图 / 出图确定性
  test_config.py    配置 / 绑定语法 / 预设
```

## 字体与字符平滑

**字体**：ASCII 用 `fonts/OCRA.ttf`（OCR-A，**公共领域**，随仓库分发），其余用等线
`Deng.ttf` / `Dengb.ttf`。混排时按字符切段，各用各的字体排版
（`render/canvas.py: split_runs`）。


## 打包发布（portable zip）

只在 Windows 上验证过。先装打包工具（只是构建期依赖，不是运行时依赖）：

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
.\build.ps1
```

产物：

```
dist\MADMidiPlayer-0.1.0-win64.zip      约 22 MB，上传到 Release 的就是它
dist\MADMidiPlayer\MADMidiPlayer.exe
dist\MADMidiPlayer\_internal\           运行时 + fonts\（随包字体）
```

zip 解压出来就是 `MADMidiPlayer.exe` + `_internal\`，**解压即用，不需要装 Python**。
脚本做三件事：`--onedir` 打包、`--add-data fonts;fonts` 把随包字体塞进去、
`Compress-Archive` 压缩（被文件锁挡住时会重试，最多 3 次）。

**portable 布局**——所有可写的东西都在 exe 同级目录，不碰 `%APPDATA%`：

- 第一次运行、检测到没有配置文件时，自动在 exe 旁生成 `settings.ini` 与
  `presets.ini`；之后所有设置都写在这里（和源码运行时的仓库根目录一个道理）；
- 曲子也放 exe 同级目录，启动器会列出那里的 `*.mid` / `*.midi`；
- 所以别解压到 `Program Files` 这类只读目录，放自己的文件夹就行。

发布：在 GitHub 上 `Releases → Draft a new release`，tag 填 `v0.1.0`，
把 `dist\MADMidiPlayer-0.1.0-win64.zip` 传上去即可。

## 版本管理

仓库：<https://github.com/TheLambdaEnergy/MADMidiPlayer>（分支 `main`）

## 实测数据

| | `example.mid` | 真实工程文件（22 轨） |
|---|---|---|
| 大小 | 539 B | 612 KB |
| format / ppq | 1 / 480 | 1 / 96 |
| 轨道（有音符） | 2（2） | 22（15） |
| 音符 | 60 | 39 126 |
| 时长 | 21.8 s | 508.6 s |
| `load()` | 1.2 ms | 860 ms（其中 mido 708 ms） |
| `compile_show()` 5 区 | — | 约 120–130 ms |
| 和弦区 | 4 段全部命名 | 178 段 / 164 命名 / 合并 466 次重击 |
| 鼓谱区 | — | 7458 击打，自动 4×4，用到 11/16 格 |
