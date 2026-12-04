"""元事件文本的编码修复。

背景：SMF 规范里文本类元事件（track_name 等）没有声明编码，默认按 latin-1
读。但真实文件普遍存的是 UTF-8（现代 DAW）或 GBK（中文老工具）。mido 严格
按规范用 latin-1 解码，于是「钢琴」变成 'é\\x92¢ç\\x90´'。

判定顺序（每一步都为真实样本踩过坑）：

1. **UTF-8 优先**。它自带校验，几乎不会误判，现代 DAW 也最常用。
2. **GB18030 / Big5 / Shift-JIS 必须看到「连续的高位字节」才尝试**。
   多字节 CJK 编码的每个字符至少占两个 ≥0x80 的字节；而 latin-1 的西文重音
   字母是**孤立**的一个高位字节。这一条是被真实文件逼出来的：轨道名
   ``MIDI By: Karl Zuñiga`` 里的 ñ 只有一字节 0xF1，早期版本直接喂给
   GB18030，解出了「Zu駃ga」这种垃圾。
3. 都不成立才退回 latin-1。

解码结果同时返回命中的编码名，便于界面提示；界面还允许用户手动改名兜底。
"""

from __future__ import annotations

#: 候选多字节编码，按命中概率排序（GB18030 覆盖 GBK/GB2312）
CJK_ENCODINGS = ("gb18030", "big5", "shift_jis")

_REPLACEMENT = "\ufffd"


def _is_plausible(text: str) -> bool:
    """粗筛：拒绝空串、控制字符和「解出来全是替换符」的结果。"""
    if not text or _REPLACEMENT in text:
        return False
    for ch in text:
        code = ord(ch)
        if code < 0x20 and ch != "\t":   # 控制字符
            return False
        if 0x7F <= code < 0xA0:          # DEL 与 C1 控制区
            return False
    return True


def _high_byte_pairs(raw: bytes) -> int:
    """数一数有多少「相邻两个都是高位字节」的位置。

    多字节 CJK 编码必然产生这种相邻对；孤立的高位字节只可能是 latin-1。
    """
    pairs = 0
    previous_high = False
    for byte in raw:
        high = byte >= 0x80
        if high and previous_high:
            pairs += 1
        previous_high = high
    return pairs


def _decode_raw(raw: bytes) -> tuple[str, str]:
    if not raw:
        return "", "ascii"
    if all(byte < 0x80 for byte in raw):
        return raw.decode("ascii"), "ascii"

    try:
        candidate = raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        if _is_plausible(candidate):
            return candidate, "utf-8"

    if _high_byte_pairs(raw):
        for encoding in CJK_ENCODINGS:
            try:
                candidate = raw.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
            if _is_plausible(candidate):
                return candidate, encoding

    return raw.decode("latin-1"), "latin-1"


def decode_meta_text(value: str) -> tuple[str, str]:
    """把 mido 用 latin-1 解出来的字符串还原成可读文本。

    返回 ``(文本, 实际使用的编码名)``。纯 ASCII 时编码名为 ``"ascii"``。
    """
    if not value:
        return value, "ascii"

    try:
        raw = value.encode("latin-1")
    except UnicodeEncodeError:
        # 已经不是 latin-1 了（例如别处直接给了 unicode），原样返回
        return value, "already-unicode"

    return _decode_raw(raw)


def decode_meta_bytes(raw: bytes) -> tuple[str, str]:
    """直接从原始字节解码（自研解析器路径会用到，先留着）。"""
    return _decode_raw(raw)
