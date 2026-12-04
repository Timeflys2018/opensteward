"""token 计量的单一实现。

引擎里原本散落着 5 处 ``len(text) // 4`` 折算与 2 处 ``* 4`` 反向换算。它们对
中文的估算偏差约 4 倍（一个汉字在多数中文分词器下接近 1 token，而不是 0.25），
使提示词预算在中文场景形同虚设。本模块把这些折算收敛为一处。

设计取舍：
- **不做模型相关分词。** 真实分词要按具体模型走，而预算必须在模型选定之前就能算。
  这里用字符类别做保守估计：CJK 每字 1，其余每 4 字符 1（向上取整）。
- **不提供 ``chars_for_tokens``。** 对混排文本它不是 ``estimate_tokens`` 的逆函数，
  给一个"看起来能反推"的函数只会让人用它，然后在一半的输入上算错。需要"按预算截断"
  就用 :func:`truncate_to_tokens`。
"""

from __future__ import annotations

# CJK 类区段：每字符计 1 token。
# 半角假名（U+FF61–U+FF9F）与半角谚文（U+FFA0–U+FFDC）**不在**这些区段内——
# 它们借住在"Halfwidth and Fullwidth Forms"块里，但字形宽度与拉丁字母相同，
# 按 4 字符 1 token 计才符合实际占用。因此该块只取到 U+FF60，再单独补上全角符号段。
_CJK_RANGES: tuple[tuple[int, int], ...] = (
    (0x1100, 0x11FF),  # Hangul Jamo
    (0x2E80, 0x2EFF),  # CJK Radicals Supplement
    (0x2F00, 0x2FDF),  # Kangxi Radicals
    (0x3000, 0x303F),  # CJK Symbols and Punctuation（含全角空格）
    (0x3040, 0x309F),  # Hiragana
    (0x30A0, 0x30FF),  # Katakana（全角假名）
    (0x3130, 0x318F),  # Hangul Compatibility Jamo
    (0x31C0, 0x31EF),  # CJK Strokes
    (0x3200, 0x32FF),  # Enclosed CJK Letters and Months
    (0x3400, 0x4DBF),  # CJK Unified Ideographs Extension A
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0xA960, 0xA97F),  # Hangul Jamo Extended-A
    (0xAC00, 0xD7AF),  # Hangul Syllables
    (0xD7B0, 0xD7FF),  # Hangul Jamo Extended-B
    (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
    (0xFE30, 0xFE4F),  # CJK Compatibility Forms
    (0xFF00, 0xFF60),  # Fullwidth Forms（全角数字/字母/符号；不含半角假名）
    (0xFFE0, 0xFFE6),  # Fullwidth Signs
    (0x1B000, 0x1B16F),  # Kana Supplement / Extended-A
    (0x20000, 0x2A6DF),  # CJK Ext B
    (0x2A700, 0x2B73F),  # CJK Ext C
    (0x2B740, 0x2B81F),  # CJK Ext D
    (0x2B820, 0x2CEAF),  # CJK Ext E / F
    (0x2CEB0, 0x2EBEF),  # CJK Ext F / I
    (0x30000, 0x3134F),  # CJK Ext G
)

_NON_CJK_CHARS_PER_TOKEN = 4


def _is_cjk(cp: int) -> bool:
    return any(lo <= cp <= hi for lo, hi in _CJK_RANGES)


def _require_str(text: object) -> str:
    if not isinstance(text, str):
        raise TypeError(f"text 必须是 str，收到 {type(text).__name__}")
    return text


def estimate_tokens(text: str) -> int:
    """估算一段文本消耗的 token 数。

    CJK 类字符每字符计 1，其余字符每 4 字符计 1 并向上取整。空串为 0。

    **性质（调用方依赖）**：对同一字符串总是返回同一数值；随字符追加而单调不减。
    裁剪用二分依赖后一条。

    :raises TypeError: ``text`` 不是 ``str``。
    """
    _require_str(text)
    cjk = 0
    other = 0
    for ch in text:
        if _is_cjk(ord(ch)):
            cjk += 1
        else:
            other += 1
    # 非 CJK 部分整体向上取整：拆开逐段取整会高估（"ab" + "cd" 会变成 2 而不是 1）。
    return cjk + -(-other // _NON_CJK_CHARS_PER_TOKEN)


def truncate_to_tokens(text: str, budget: int) -> str:
    """返回满足 ``estimate_tokens(prefix) <= budget`` 的**最长**前缀。

    ``budget`` <= 0 时返回空串；``budget`` 足以容纳全文时返回原文。

    :raises TypeError: ``text`` 不是 ``str``。
    """
    _require_str(text)
    if budget <= 0 or not text:
        return ""
    if estimate_tokens(text) <= budget:
        return text
    # estimate_tokens 对前缀单调不减，因此可二分出最长可行长度。
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(text[:mid]) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo]
