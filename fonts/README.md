# 随程序分发的字体

## OCRA.ttf / OCRABold.ttf

- **字体名**：OCR-A（Regular / Bold）
- **作者**：John Sauter
- **许可**：**Public Domain（公共领域）**
- **来源**：<https://sourceforge.net/projects/ocr-a-font/>
  本仓库的两份文件取自 Debian 的 `fonts-ocr-a` 二进制包
  （`/usr/share/fonts/truetype/ocr-a/`），该包的
  [copyright 文件](https://metadata.ftp-master.debian.org/changelogs//main/f/fonts-ocr-a/fonts-ocr-a_1.0-11_copyright)
  明确写着 `License: Public Domain`。

作者自述：

> The OCR-A font was developed by ANSI to be readable by the computers of the
> 1960s. A site license for the OCR-A font is very expensive, so I undertook to
> create a free font. I started with the MetaFont definitions, used FontForge and
> potrace to construct a TrueType font, then assigned each glyph a Unicode code
> point. I visually compared the resulting character shapes with ANSI X3.17-1977.

公共领域意味着**不需要带许可文件、也不需要署名**，这里保留说明只是出于礼貌，
并方便日后追溯来源。

## 为什么不用系统的 OCR A Extended

那是 Monotype 的商业字体，通常随 Microsoft Office 安装，不能随程序分发；换一台
没装 Office 的机器就只剩 `consola` 兜底，字形完全变样。OCR-A 与它同源（都出自
ANSI X3.17-1977），字形几乎一致，但要宽约 20%、高约 18%，所以排版略有区别。

## 字形范围

只有 114 个码位：95 个可打印 ASCII + 19 个符号（`£ ¥ ¦ ´ · ¸ ¿ Ä Å Æ Ñ Ø ö ü` 等）。
程序只把 0x20–0x7E 交给它，其余字符走中文字体，所以足够。

它**没有**升降号字形（`♯ ♭ ♮`），所以音名一律写成 ASCII 的 `F#` / `Gb`。
