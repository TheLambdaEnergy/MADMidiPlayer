# 随程序分发的字体

本分支（`sarasa-mono`）用 **Sarasa Mono SC** 一款字体同时覆盖拉丁与中日韩。

## SarasaMonoSC-Regular.ttf

- **字体名**：Sarasa Mono SC（更纱黑体 Mono）
- **作者**：Renzhi Li（Belleve Invis）
- **许可**：**SIL Open Font License 1.1**
- **来源**：<https://github.com/be5invis/Sarasa-Gothic>，v1.0.44 的
  `SarasaMonoSC-TTF-Unhinted-1.0.44.7z` 解包所得
- **码位**：51,254（ASCII 全、CJK 统一表意全、假名、韩文、♯ ♭ ♮ 与 𝄪 𝄫）
- **等宽**：拉丁 500/1000 em，CJK 1000/1000 em —— **CJK 正好两倍宽**

它是 Inter（拉丁）与思源黑体（CJK）合成的字体，再把两者压到同一套等宽网格上。
所以中英混排不会出现宽度或基线不一致，也不会因为缺字回退到别的字体。

### OFL 的注意点

版权行里带了 Adobe 的 `Reserved Font Name 'Source'`（思源那条随合成字体传下来）：

> Portions Copyright (c) 2014-2021 Adobe Systems Incorporated, with Reserved
> Font Name 'Source'.

- **原样打包**：无额外义务，带上本文件里的 OFL 声明即可；
- **若要子集化/改动**：衍生字体的名字里不能出现 `Source`，改叫 `MADMidiCJK`
  之类的即可。`Sarasa` 本身不是保留名。

完整许可文本见 OFL 1.1 官方页面：<https://openfontlicense.org>

## 为什么不用系统的等线 / OCR A Extended

- **等线**：Windows 自带，不能随程序分发；换台机器就没了。
- **OCR A Extended**：Monotype 商业字体，通常随 Microsoft Office 安装，同样不能分发。

## 字形范围

覆盖 51,254 个码位，包括 `♯ ♭ ♮`（U+266D–U+266F）与 `𝄪 𝄫`（U+1D12A/1D12B）。
不过**程序仍然用 ASCII 的 `F#` / `Gb` 写音名**——保留 OCR 时代的书写习惯，
也避免全角升降号把等宽网格撑开（这个词形宽度恰好没问题，但换字体就不一定了）。

## OCRA.ttf / OCRABold.ttf

仍保留在 `fonts/` 里作为退化兜底（公共领域，见 `master` 分支的说明）。
Sarasa 文件缺失时会自动用它。
