"""Own Markdown edit offsets, original line breaks and Unicode edit groups."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field

import regex


_ENDING = re.compile(r"\r\n|\r|\n")
_GRAPHEME = regex.compile(r"\X")
_CACHED_LINES = 4
_CACHED_BOUNDARIES = 8


def groups(text: str) -> Iterator[tuple[int, int]]:
    """Yield the original text offsets of Unicode extended grapheme clusters."""
    for match in _GRAPHEME.finditer(text):
        yield match.span()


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
    _offset_cache: dict[int, tuple[int, ...]] = field(default_factory=dict, init=False, repr=False)
    _boundary_cache: dict[int, tuple[int, int]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self.saved = self.text

    @property
    def dirty(self) -> bool:
        return self.text != self.saved

    @property
    def selection(self) -> tuple[int, int] | None:
        if self.anchor is None or self.cursor == self.anchor:
            return None
        first, last = sorted((self.anchor, self.cursor))
        return self._boundary(first, -1), self._boundary(last, 1)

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
        return self._line_at(self.cursor)

    def replace_selection(self, value: str) -> None:
        start, end = self.selection or (self.cursor, self.cursor)
        self.text = self.text[:start] + value + self.text[end:]
        self._lines.clear()
        self._starts.clear()
        self._offset_cache.clear()
        self._boundary_cache.clear()
        self.cursor = start + len(value)
        if 0 < self.cursor < len(self.text) and self.text[self.cursor - 1:self.cursor + 1] == "\r\n":
            self.cursor += 1
        elif not value:
            self.cursor = self._boundary(self.cursor, 1)
        # While text arrives one code point at a time, keep its exact insertion site.
        # Movement and selection resolve an interior site before acting on a grapheme.
        self.anchor = None
        self._preferred_column = None

    def newline(self, text: str = "") -> None:
        selection = self.selection
        position = self.cursor if selection is None else selection[0]
        lines = self.lines()
        _, _, ending = lines[self._line_at(position)]
        preferred = ending or next((line[2] for line in lines if line[2]), "\n")
        self.replace_selection(text + preferred)

    def delete(self, backwards: bool) -> None:
        if self.selection is None:
            self.anchor = self._adjacent(-1 if backwards else 1)
        self.replace_selection("")

    def move(self, key: str, *, selecting: bool = False, page: int = 8) -> None:
        origin = self.cursor
        if not selecting:
            self.anchor = None
        if key in {"left", "right"}:
            self.cursor = self._adjacent(-1 if key == "left" else 1, cache=True)
            self._preferred_column = None
        elif key in {"up", "down", "page_up", "page_down"}:
            steps = {"up": -1, "down": 1, "page_up": -page, "page_down": page}
            self._move_vertical(steps[key])
        else:
            start, end, _ = self.lines()[self.line_index()]
            self.cursor = start if key in {"home", "ctrl_a"} else end
            self._preferred_column = None
        if selecting and self.anchor is None and self.cursor != origin:
            self.anchor = self._boundary(origin, -1 if self.cursor > origin else 1)

    def delete_line_part(self, key: str) -> None:
        if self.selection is None:
            start, end, _ = self.lines()[self.line_index()]
            if key == "ctrl_w":
                prior = re.search(r"\S+\s*$", self.text[start:self.cursor])
                self.anchor = start + prior.start() if prior else start
            else:
                self.anchor = start if key == "ctrl_u" else end
        self.replace_selection("")

    def _line_at(self, position: int) -> int:
        self.lines()
        return bisect_right(self._starts, position) - 1

    def _offsets(self, line: int) -> tuple[int, ...]:
        cached = self._offset_cache.get(line)
        if cached is None:
            start, end, _ = self.lines()[line]
            cached = (start, *(match.end() for match in _GRAPHEME.finditer(self.text, start, end)))
            if len(self._offset_cache) == _CACHED_LINES:
                del self._offset_cache[next(iter(self._offset_cache))]
            self._offset_cache[line] = cached
        return cached

    def _boundary(self, position: int, delta: int) -> int:
        line = self._line_at(position)
        start, end, ending = self.lines()[line]
        if position == start or position == end:
            return position
        if position > end:
            return end if delta < 0 else end + len(ending)
        return self._line_boundary(line, position, delta)

    def _line_boundary(self, line: int, position: int, delta: int, *, cache: bool = False) -> int:
        """Find a boundary within a line, scanning only the needed prefix for edits."""
        start, end, _ = self.lines()[line]
        # Adjacent ASCII characters break here. CRLF is outside the line body.
        if position == start or position == end or self.text[position - 1:position + 1].isascii():
            return position
        offsets = self._offsets(line) if cache else self._offset_cache.get(line)
        if offsets is not None:
            index = bisect_left(offsets, position) if delta > 0 else bisect_right(offsets, position) - 1
            return offsets[index]
        bounds = self._boundary_cache.get(position)
        if bounds is None:
            for match in _GRAPHEME.finditer(self.text, start, end):
                if match.end() >= position:
                    first = match.end() if match.end() == position else match.start()
                    bounds = (first, match.end())
                    break
            if bounds is None:
                return end
            if len(self._boundary_cache) == _CACHED_BOUNDARIES:
                del self._boundary_cache[next(iter(self._boundary_cache))]
            self._boundary_cache[position] = bounds
        return bounds[1 if delta > 0 else 0]

    def _adjacent(self, delta: int, *, cache: bool = False) -> int:
        line = self.line_index()
        lines = self.lines()
        start, end, ending = lines[line]
        if delta < 0 and self.cursor == start:
            return lines[line - 1][1] if line else start
        if delta > 0 and self.cursor >= end:
            return end + len(ending)
        return self._line_boundary(line, self.cursor + delta, delta, cache=cache)

    def _move_vertical(self, step: int) -> None:
        lines = self.lines()
        current = self.line_index()
        if self._preferred_column is None:
            self._preferred_column = bisect_right(self._offsets(current), self.cursor) - 1
        target = min(max(0, current + step), len(lines) - 1)
        offsets = self._offsets(target)
        self.cursor = offsets[min(self._preferred_column, len(offsets) - 1)]
