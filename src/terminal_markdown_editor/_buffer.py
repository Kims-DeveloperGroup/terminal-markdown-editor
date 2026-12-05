"""Own Markdown edit offsets, original line breaks and Unicode edit groups."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field


_ENDING = re.compile(r"\r\n|\r|\n")
_JOINER = "\u200d"


def _regional(char: str) -> bool:
    return "\U0001f1e6" <= char <= "\U0001f1ff"


def _extend(char: str) -> bool:
    return unicodedata.category(char) in {"Mn", "Mc", "Me"} or "\U0001f3fb" <= char <= "\U0001f3ff"


def emoji_symbol(char: str) -> bool:
    code = ord(char)
    return not _regional(char) and not _extend(char) and (
        0x1F000 <= code <= 0x1FAFF or 0x2300 <= code <= 0x27FF or char in "©®‼⁉™ℹ"
    )


def groups(text: str) -> Iterator[tuple[int, int]]:
    """Yield indivisible edit spans for newlines and common compound glyphs."""
    i = 0
    while i < len(text):
        start = i
        char = text[i]
        i += 1
        if char in "\r\n":
            if char == "\r" and i < len(text) and text[i] == "\n":
                i += 1
            yield start, i
            continue
        if _regional(char) and i < len(text) and _regional(text[i]):
            i += 1
        pictographic = emoji_symbol(char)
        while i < len(text):
            if _extend(text[i]):
                i += 1
            elif text[i] == _JOINER:
                i += 1
                if not pictographic or i == len(text) or not emoji_symbol(text[i]):
                    break
                i += 1
            else:
                break
        yield start, i


def document_line_count(text: str) -> int:
    """Count original CR, LF and CRLF lines without counting a trailing phantom line."""
    return sum(1 for _ in _ENDING.finditer(text)) + int(bool(text and text[-1] not in "\r\n"))


@dataclass(slots=True)
class Buffer:
    """Mutable editing state; the saved baseline participates only in dirty comparison."""

    text: str
    saved: str = field(init=False)
    revision: str | None
    cursor: int = 0
    anchor: int | None = None
    first_line: int = 0
    horizontal: int = 0
    _preferred_column: int | None = None
    _lines: list[tuple[int, int, str]] = field(default_factory=list, init=False, repr=False)
    _starts: list[int] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self.saved = self.text

    @property
    def dirty(self) -> bool:
        return self.text != self.saved

    @property
    def selection(self) -> tuple[int, int] | None:
        if self.anchor is None or self.cursor == self.anchor:
            return None
        return min(self.anchor, self.cursor), max(self.anchor, self.cursor)

    def lines(self) -> list[tuple[int, int, str]]:
        if not self._lines:
            start = 0
            for newline in _ENDING.finditer(self.text):
                self._lines.append((start, newline.start(), newline.group()))
                start = newline.end()
            self._lines.append((start, len(self.text), ""))
            self._starts = [start for start, _, _ in self._lines]
        return self._lines

    def line_index(self) -> int:
        self.lines()
        return bisect_right(self._starts, self.cursor) - 1

    def replace_selection(self, value: str) -> None:
        start, end = self.selection or (self.cursor, self.cursor)
        self.text = self.text[:start] + value + self.text[end:]
        self._lines.clear()
        self._starts.clear()
        self.cursor = start + len(value)
        # The edit can join previously separate CR and LF characters or glyphs.
        line_start, line_end, ending = self.lines()[self.line_index()]
        if self.cursor > line_end:
            self.cursor = line_end + len(ending)
        elif not value and line_start < self.cursor < line_end:
            for left, right in groups(self.text[line_start:line_end]):
                if line_start + right >= self.cursor:
                    if line_start + left < self.cursor:
                        self.cursor = line_start + right
                    break
        self.anchor = None
        self._preferred_column = None

    def newline(self, text: str = "") -> None:
        lines = self.lines()
        _, _, ending = lines[self.line_index()]
        preferred = ending or next((line[2] for line in lines if line[2]), "\n")
        self.replace_selection(text + preferred)

    def delete(self, backwards: bool) -> None:
        if self.selection is None:
            self.anchor = self._adjacent(-1 if backwards else 1)
        self.replace_selection("")

    def move(self, key: str, *, selecting: bool = False, page: int = 8) -> None:
        if selecting and self.anchor is None:
            self.anchor = self.cursor
        elif not selecting:
            self.anchor = None
        if key in {"left", "right"}:
            self.cursor = self._adjacent(-1 if key == "left" else 1)
            self._preferred_column = None
        elif key in {"up", "down", "page_up", "page_down"}:
            steps = {"up": -1, "down": 1, "page_up": -page, "page_down": page}
            self._move_vertical(steps[key])
        else:
            start, end, _ = self.lines()[self.line_index()]
            self.cursor = start if key in {"home", "ctrl_a"} else end
            self._preferred_column = None

    def delete_line_part(self, key: str) -> None:
        if self.selection is None:
            start, end, _ = self.lines()[self.line_index()]
            if key == "ctrl_w":
                prior = re.search(r"\S+\s*$", self.text[start:self.cursor])
                self.anchor = start + prior.start() if prior else start
            else:
                self.anchor = start if key == "ctrl_u" else end
        self.replace_selection("")

    def _adjacent(self, delta: int) -> int:
        lines = self.lines()
        line = self.line_index()
        start, end, ending = lines[line]
        if delta < 0 and self.cursor == start:
            return lines[line - 1][1] if line else start
        if delta > 0 and self.cursor == end:
            return end + len(ending)
        for left, right in groups(self.text[start:end]):
            if start + right >= self.cursor and delta < 0:
                return start + left
            if start + right > self.cursor and delta > 0:
                return start + right
        return self.cursor

    def _move_vertical(self, step: int) -> None:
        lines = self.lines()
        current = self.line_index()
        start, _, _ = lines[current]
        if self._preferred_column is None:
            self._preferred_column = sum(1 for _ in groups(self.text[start:self.cursor]))
        target = min(max(0, current + step), len(lines) - 1)
        start, end, _ = lines[target]
        positions = [0, *(right for _, right in groups(self.text[start:end]))]
        self.cursor = start + positions[min(self._preferred_column, len(positions) - 1)]
