"""Safe terminal text and cell geometry for editor grapheme groups."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator

import regex


_GRAPHEME = regex.compile(r"\X")
_PICTOGRAPH = regex.compile(r"\p{Extended_Pictographic}")
_EMOJI = regex.compile(r"\p{Emoji}")


def groups(text: str) -> Iterator[tuple[int, int]]:
    """Yield the spans used by display-only clipping and warning layout."""
    for match in _GRAPHEME.finditer(text):
        yield match.span()


def printable(text: str) -> str:
    return "".join(
        "    " if char == "\t" else
        "�" if (unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char != "\u200d")
        or char in "\u2028\u2029" else char
        for char in text
    )


def _grapheme_width(grapheme: str) -> int:
    # A terminal or its font may render a ZWJ cluster as separate glyphs.
    # Use the unjoined width to keep frame bounds and warning pages conservative.
    if "\u200d" in grapheme:
        return sum(_component_width(part) for part in grapheme.split("\u200d"))
    return _component_width(grapheme)


def _component_width(grapheme: str) -> int:
    normalized = unicodedata.normalize("NFC", grapheme)
    bases = [
        char for char in normalized
        if unicodedata.category(char) not in {"Mn", "Mc", "Me", "Cf"}
        and not "\U0001f3fb" <= char <= "\U0001f3ff"
    ]
    modifiers = sum("\U0001f3fb" <= char <= "\U0001f3ff" for char in grapheme)
    if not bases:
        return 2 * modifiers
    total = sum(2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1 for char in bases)
    base = bases[0]
    # Tab expansion produces spaces that can acquire a standalone selector
    # during final clipping. Only an eligible base can use an emoji variant.
    if (
        ("\ufe0f" in grapheme and _EMOJI.fullmatch(base))
        or ("\u20e3" in grapheme and base in "#*0123456789")
        or (len(bases) == 2 and all("\U0001f1e6" <= char <= "\U0001f1ff" for char in bases))
    ):
        total = max(total, 2)
    if modifiers and all(_PICTOGRAPH.fullmatch(char) for char in bases):
        total = max(total, 2)
        modifiers = max(0, modifiers - len(bases))
    return total + 2 * modifiers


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
