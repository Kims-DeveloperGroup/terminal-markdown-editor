"""Retain the saved baseline beside the shared editable document input."""

from __future__ import annotations

from terminal_text_input import TextInput


class Buffer(TextInput):
    """One Markdown draft and the saved revision used for host operations."""

    def __init__(self, text: str, revision: str | None) -> None:
        super().__init__(text)
        self.saved = text
        self.revision = revision

    @property
    def dirty(self) -> bool:
        return self.text != self.saved
