"""Modal picker and prompt state for a single editor view."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._contracts import PickerOption


@dataclass(slots=True)
class Dialog:
    kind: str
    title: str
    options: tuple[PickerOption, ...] = ()
    index: int = 0
    text: str = ""
    mode: str | None = None
    marked: set[int] = field(default_factory=set)
    detail_offset: int = 0

    def move(self, key: str) -> None:
        offset = -1 if key == "up" else 1
        if self.kind == "advice":
            self.index = max(0, self.index + offset)
        elif self.options:
            self.index = min(max(0, self.index + offset), len(self.options) - 1)
            self.detail_offset = 0

    def scroll_detail(self, key: str) -> None:
        self.detail_offset = max(0, self.detail_offset + (-1 if key == "page_up" else 1))

    def toggle(self) -> None:
        if not self.options:
            return
        if self.index in self.marked:
            self.marked.remove(self.index)
        else:
            self.marked.add(self.index)

    @property
    def choice(self) -> str | None:
        return self.options[self.index].value if self.options else None
