# MIDI 可视化播放器

以「非下落色块」的方式呈现 MIDI 的动效艺术。无音频输出，只负责画面。
需求见 [design.txt](design.txt)，界面见 [sample.png](sample.png) 与
[sampleintroduction.txt](sampleintroduction.txt)。

进度：**P1 解析 ✅　P2 演出编译 ✅　P3 渲染 ✅　P4 启动器与配置 ✅**

![1080p 单帧](out/hero_1080.png)

---

## 快速开始

```
双击  启动器.cmd
```

会打开图形启动器：左边选曲子，右边给每条轨道选区域，点「▶ 播放」。
绑定点按文件名存进 `presets.ini`，**下次打开同一首曲子自动恢复，不用再点**。

左侧还有四个开关：

- **标题**：填了就替换播放器**顶栏左侧**的文件名文字（比如把
  `TH08_13.ヴォヤージュ1969 - (ZUN).mid` 改成 `ヴォヤージュ1969`）——按曲子记住；
  留空就照旧显示文件名；
- **调**：文件有调号就自动填，没写就手填（`Gb` / `F#` / `Am`）——按曲子记住；
- **鼓谱区大小**：`自动` / `4×4（16 格）` / `5×5（25 格）` / `6×6（36 格）` / `7×7（49 格）`
  ——按曲子记住。「自动」= 按这条鼓轨实际用到的音域挑最小规格；
- **显示**：`全屏 / 窗口` × `1920×1080 / 1280×720` ——全局偏好，写回 `settings.ini`
  （就地改，不冲掉文件里的注释）。全屏时按所选分辨率渲染并居中，所以 720p 全屏
  是真 720p（两侧留主题色边），不会被拉伸糊掉。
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

# 测试（159 个用例）
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

环境（只两个包）：

```powershell
C:\Python314\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # mido + pillow
```

## 分辨率与操控

目标 16:9。默认 **1920×1080 全屏**（不显示 Windows 标题栏），1280×720 也验证过。

| 热键 | 作用 |
|---|---|
| `Esc` | 退出 |
| `F11` | 全屏 / 窗口切换 |
| `R` | 从头重播 |

字号、线宽、圆角都以「720p 设计单位」给出，内部按 `height/720` 缩放——
1920×1080 时文字是**按 1.5 倍重新光栅化**，而不是把 720p 整帧放大（后者会把
抗锯齿糊掉）。程序启动时还会声明 Windows DPI 感知，避免系统再插值一次。

实测：

| 分辨率 | 30 fps | 45 fps | 60 fps |
|---|---|---|---|
| 1920×1080 全屏（5 面板） | **30.0** | 43.7 | — |
| 1280×720 窗口（5 面板） | 30.0 | 44.9 | **59.7** |

1080p 下 30 fps 稳稳达标，45 fps 差一点点，所以默认写 30。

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

内容语法与 `--assign` 完全一致，两者共用同一个解析器。

**为什么绑定点必须手动指定**：真实 MIDI 里有指挥轨、作者署名轨、自动化空轨，
靠「通道 9 = 鼓」「音符最多 = 和弦」这类猜测会猜错。所以程序只做校验，不做推荐。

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

**顶栏右侧那一簇（BPM / 拍号）跟着播放位置走**——MIDI 中途转拍或变速时会实时变，
和卷帘里的小节号保持一致（小节切分本来就是按当时的拍号算的）。实测样本
`TH08_13` 就是 4/4 → 3/4 → 4/4 三段。

`x/8` 这类拍号下，节拍器图标按**分母**翻（八分音符一拍），不再恒按四分音符；
复合拍（6/8 通常按两拍挥）没有特殊处理，行为可预期。文本报告里的拍号是静态摘要，
会把变化列全（`4/4 → 3/4 → 4/4`），不是只写第一段。

- **鼓谱**：格子亮起时微微外扩、反白显示乐器名；乐器名用 GM 标准英文
  （`Bass Drum 1`、`Closed Hi-Hat`…），长名按词换行。规格按鼓组实际音域自动挑
  （示例文件的 Groove Agent「Elementics」占 36–51，正好 4×4）。
- **钢琴**：左侧竖排当前发声的音名，右侧按小节切屏的卷帘。音符**只有两态**——
  正在演奏的实心亮起，其余一律暗淡（不区分是否演奏过），不画播放头竖线，也不
  用空心描边。小节号居中放在页脚带里，不压面板边框。
  左列音名在**刚响起的那一下轻微放大再回落**（`NAME_PULSE = 0.07`，与鼓格同款
  衰减、幅度更小）。它按「该音高最近一次开始的时刻」算，所以同一个音高被重击
  也会重新跳，而不是只看音名集合有没有变化。
- **和弦**：左侧音名（与钢琴同款，同样会跳），中间卷帘，右侧十二平均律圆图（C 在
  正上方顺时针）。圆图的刻度线指向音级，**音名放在两条线的中间**（偏半格 15°），
  不压在线上。没有当前和弦时把上一个和弦留成暗色残影。
- **杂项**：**4 行 × 2 列共 8 个槽位**，只显示乐器名与音名，不画卷帘——留给占比不
  高的乐器，避免它们占一整块卷帘却大部分时间空着。左半框是一条**音高轴**：正在发声
  的音以圆点标出，**音高越高越靠右**，刚响起时圆点放大一下再回落（与音名共用同一个
  衰减）。整块杂项区**共用一个音高范围**，所以不同槽位的左右位置可以直接比较——低音
  乐器永远偏左、高音永远偏右。右侧音名整行一起跳，不做逐字排版，免得字宽变化把整行
  推来推去。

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

之所以换掉系统里的 OCR A Extended：它是 Monotype 的商业字体，通常随 Microsoft Office
安装，**不能随程序分发**，而且干净机器上根本没有。`fonts/OCRA.ttf` 是 John Sauter 按
ANSI X3.17-1977 逐字形比对重建的公共领域字体，正好 24 KB（[Debian copyright 文件
确认](https://metadata.ftp-master.debian.org/changelogs//main/f/fonts-ocr-a/fonts-ocr-a_1.0-11_copyright)）。
候选链是「仓库自带 → 系统 OCR A Extended → consola」，所以字体目录丢了也还能跑。

规则是「**只有可打印 ASCII（0x20–0x7E）走 OCR-A，其他一律走中文字体**」。
之前只把中日韩判给等线，结果 `·`（U+00B7）、`—`（U+2014）这类拉丁补充标点落到
OCR A Extended，字体里没有字形，就画成了「豆腐块」——当时未命名的和弦显示成
`C□A□B`。现在这些字符走等线；同时把和弦音级的分隔符换成空格，双保险。

**画面上的兜底文案一律英文**，因为 OCR-A 一个汉字都没有，中英混排会显得割裂：

| 场景 | 显示 |
|---|---|
| 文件没有调号 | `UNDEFINED`（原来是「未指定」） |
| 轨道没有名字 | `Track #3`（原来是「轨道 #3」） |
| 速度有变化 | `BPM ~168`（原来是 `≈168`，`≈` 也是非 ASCII） |

顶栏标题会按右侧信息簇的剩余宽度自动缩字号，仍放不下就截断成 `...`，不会和 BPM 撞。

> **待办**：等线只是「暂时替代」，将来换成正式的中文界面字体（或在另一分支换
> Sarasa Mono SC，见 git 分支 `sarasa-mono`）。

**不平滑的根源**：Pillow 的 `ImageDraw.text` 是 FreeType 直接栅格化到目标字号，
没有超采样，也不做亚像素定位。OCR A Extended 是细笔画单线字体，小字号下最容易
笔画缺失、字宽跳动。

**三条对策（已实现）**：

1. **3 倍超采样再缩回**：先在 3× 尺寸光栅化，再用 LANCZOS 缩到目标尺寸，等于自己
   做了一个灰度抗锯齿。测试里断言「边缘必须存在中间灰度」，不做超采样这条会失败。
2. **按字形分字体**：避免回退字体把中英文撑成不同宽度或不同基线。
3. **整段文字缓存**（LRU 1024，键含字号与颜色）：画面文字高度重复，命中率极高。
   实测加了超采样之后帧率没有下降。

**还没做、需要权衡的**：

- **亚像素定位**：现在贴图按整像素对齐，文字在动画里移动时会有 ±0.5px 台阶。
- **LCD 次像素渲染**（ClearType 那种彩色边缘）：Pillow 不支持，只能换 Skia / Qt。
- **字体 hinting**：Pillow 不暴露 FreeType 的 hinting 开关。
- **大字号降级**：>40px 时超采样收益变小，可按字号自适应降到 2×（省算力）。

## 故障排查

**双击 `启动器.cmd` 闪一下就消失？**
先看项目根目录有没有 `launcher_error.log`——启动器崩溃时会把完整 traceback 写进去，
并尽量弹一个对话框。注意 `启动器.cmd` 必须是**纯 ASCII**：cmd.exe 按系统 OEM 代码页
（中文系统是 GBK）读 `.cmd`，写成 UTF-8 的中文注释会被打碎成非法命令（曾经的坑）。

**点「播放」后只有黑屏？**
看 `player_error.log`。这个坑的根因是 `ImageTk.PhotoImage` 不指定 master 时会挂到
`tkinter._default_root`，而**两个独立的 `tk.Tk()` 是两个 Tcl 解释器**，图片名不通用，
往播放窗口贴图就会抛 `image "pyimage1" doesn't exist`，帧循环当场死掉、画面只剩黑底。
现在播放在启动器的解释器里开 `Toplevel`，并且所有 `PhotoImage` 都显式
`master=canvas`；`tick()` 里也包了兜底，任何异常都会写日志并退出，不会再静默黑屏。

**控制台里按 Ctrl+C 报 `KeyboardInterrupt`？**
那是 Python 的默认行为，现在已经在播放窗口里接住了，安静退出，不吐 traceback。

**杂项能放几条？**
最多 8 条，可以多条同时选「杂项」；只有「同一条轨道放进杂项两次」和「超过 8 条」
会被拒绝。钢琴 1 / 钢琴 2 / 鼓谱 / 和弦各自只能放一条。

**全屏被系统缩放糊掉？**
DPI 感知必须在**创建第一个窗口之前**声明。现在 `run_launcher()` 和 `main()` 一进来
就调用 `enable_dpi_awareness()`，`screen_size()` 也改走 Win32 `GetSystemMetrics`，
不再为了问尺寸另建一个 Tk 解释器。

## 版本管理

仓库：<https://github.com/TheLambdaEnergy/MADMidiPlayer>（分支 `main`）

约定：**每次有实质改动就提交一次**，提交信息写清「改了什么、为什么」。

```powershell
git log --oneline        # 看历史
git status               # 看有没有未提交的改动
git push                 # 上游是 MADMidiPlayer/main
```

新机器上拉下来之后：

```powershell
git clone https://github.com/TheLambdaEnergy/MADMidiPlayer.git
cd MADMidiPlayer
C:\Python314\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

`settings.ini` 第一次运行时由程序自动生成（默认 1920×1080 全屏、无延迟），也可以直接
复制 `settings.example.ini` 改名。

哪些东西不进版本库（见 `.gitignore`）：

| 忽略 | 原因 |
|---|---|
| `.venv/`、`__pycache__/` | 环境与缓存，可重建 |
| `settings.ini` | 本机个人偏好（分辨率、计时器等）；仓库里放 `settings.example.ini` 模板 |
| `presets.ini` | 每播一次就会被程序改写；仓库里放 `presets.example.ini` 模板 |
| `player_error.log`、`launcher_error.log` | 运行时错误日志 |

两个模板的作用：新克隆仓库时，程序发现 `settings.ini` 不存在会**自动按内置默认值生成**
一份；`settings.example.ini` 就是那份默认值的可读副本（有测试保证两者不会走样）。
想手动改，复制模板再改即可。

> 注意：这台机器上 `H:\DEV\MIDI` 的所有者是另一个 Windows 账户，git 会报
> `dubious ownership`。已经加过一次白名单：
> `git config --global --add safe.directory H:/DEV/MIDI`（撤销用 `--unset`）。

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

## 已知取舍

- **空屏不提示**：某条钢琴轨实测 59% 的屏没有音符，此时卷帘只保留小节线与小节号，
  不加任何提示文字。（若要做「跳过空小节直接接下一段」，那是另一套分屏逻辑。）
- 力度、声像、滑音、CC 全部丢弃；延音踏板 CC64 也丢弃。
- 同音高重叠按 FIFO 配对；悬空 note_off 计数后忽略；悬空 note_on 截断到轨道末尾。
- format 0 按通道拆伪轨；format 2 明确报错。
- **畸形元事件会被容忍**：mido 1.3.3 解码长度为 0 的 `key_signature` 时直接
  `IndexError`，整首歌读不进来。适配层把解析失败的元事件退化成未知事件，坏掉的
  调号被忽略（显示「未指定」）而不是瞎猜，音高数据照常读入。
- **SysEx 直接忽略**：它没有 channel，扫描器只处理通道消息。
- 轨道名编码按 `UTF-8 →（GB18030 / Big5 / Shift-JIS，仅当出现连续高位字节）→
  latin-1` 判定（被 `MIDI By: Karl Zuñiga` 的孤立字节 0xF1 逼出来的规则）。
- 和弦命名有天然歧义，结果确定可复现，但不宣称「音乐上唯一正确」。
