"""Modal picker and prompt state for a single editor view."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._contracts import PickerOption


def source_picker_fits(geometry: tuple[int, int] | None) -> bool:
    return geometry is not None and geometry[0] >= 38 and geometry[1] >= 11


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

    detail_limit: int = 0
    detail_page: int = 1
    warning_geometry: tuple[int, int] | None = None
    warning_rows: int = 0
    warning_seen: int = 0

    @property
    def warning_read(self) -> bool:
        return 0 < self.warning_rows <= self.warning_seen

    def handle_local_input(self, action: str, value: str, geometry: tuple[int, int] | None) -> bool:
        """Consume modal navigation and other input that does not call the host."""
        if action == "key" and value in {"up", "down"}:
            if self.kind != "decision" or self.warning_read:
                self.move(value)
        elif action == "key" and value in {"page_up", "page_down"} and self.kind in {"sources", "decision"}:
            self.scroll_detail(value)
        elif action == "text" and value == " " and self.kind == "sources":
            if source_picker_fits(geometry):
                self.toggle()
        elif action == "key" and value == "backspace" and self.kind in {"ask", "range"}:
            self.text = self.text[:-1]
        else:
            return False
        return True

    def move(self, key: str) -> None:
        offset = -1 if key == "up" else 1
        if self.kind == "advice":
            self.index = max(0, self.index + offset)
        elif self.options:
            self.index = min(max(0, self.index + offset), len(self.options) - 1)
            self.detail_offset = 0

    def scroll_detail(self, key: str) -> None:
        step = -self.detail_page if key == "page_up" else self.detail_page
        limit = self.detail_limit
        if self.kind == "decision":
            limit = min(limit, self.warning_seen)
        self.detail_offset = min(limit, max(0, self.detail_offset + step))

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
