"""Safe terminal text and cell geometry for editor grapheme groups."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator

from ._buffer import groups


def printable(text: str) -> str:
    return "".join(
        "    " if char == "\t" else
        "�" if (unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char != "\u200d")
        or char in "\u2028\u2029" else char
        for char in text
    )


def _emoji_symbol(char: str) -> bool:
    code = ord(char)
    return 0x1F000 <= code <= 0x1FAFF or 0x2300 <= code <= 0x27FF or char in "©®‼⁉™ℹ"


def _grapheme_width(grapheme: str) -> int:
    bases = [
        char for char in grapheme
        if unicodedata.category(char) not in {"Mn", "Mc", "Me", "Cf"}
        and not "\U0001f3fb" <= char <= "\U0001f3ff"
    ]
    if not bases:
        # A standalone skin-tone modifier is an emoji rather than an attached mark.
        return 2 if any("\U0001f3fb" <= char <= "\U0001f3ff" for char in grapheme) else 0
    if "\ufe0f" in grapheme or "\u20e3" in grapheme or (
        len(bases) == 2 and all("\U0001f1e6" <= char <= "\U0001f1ff" for char in bases)
    ):
        return 2
    cells = [2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1 for char in bases]
    # ZWJ is preserved even for non-emoji text, where it does not combine visible bases.
    if "\u200d" in grapheme and all(_emoji_symbol(char) for char in bases):
        return max(cells)
    return sum(cells)


def width(text: str) -> int:
    return sum(_grapheme_width(text[start:end]) for start, end in groups(text))


def clip(text: str, limit: int) -> str:
    text = printable(text)
    if limit < 1 or not text:
        return ""
    if width(text) <= limit:
        return text
    used = end = 0
    for start, stop in groups(text):
        used += _grapheme_width(text[start:stop])
        if used >= limit:
            break
        end = stop
    return text[:end] + "…"


def wrap(text: str, limit: int, *, exact: bool = False) -> Iterator[str]:
    for line in text.splitlines() or [""]:
        visible = printable(line)
        start = used = 0
        for left, right in groups(visible):
            span = _grapheme_width(visible[left:right])
            if used and used + span > limit:
                yield visible[start:left]
                start = left
                used = 0
            if span > limit:
                if exact:
                    raise ValueError("the terminal cannot show a complete grapheme")
                yield "…"
                start = right
            else:
                used += span
        if start < len(visible) or not visible:
            yield visible[start:]
