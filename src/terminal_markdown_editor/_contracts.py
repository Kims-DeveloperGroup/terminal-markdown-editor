"""Public values and host boundaries for a borrowed editor session."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PickerOption:
    """A host-owned choice with a key and printable label."""

    value: str
    label: str


@dataclass(frozen=True, slots=True)
class SourceScope:
    """A whole saved document or an inclusive, one-based saved line range."""

    path: str
    start_line: int | None = None
    end_line: int | None = None
    revision: str | None = None

    def __post_init__(self) -> None:
        if not self.path:
            raise ValueError("A source requires a path")
        if self.start_line is None and self.end_line is None:
            return
        if (
            type(self.start_line) is not int
            or type(self.end_line) is not int
            or not 1 <= self.start_line <= self.end_line
        ):
            raise ValueError("Use a whole file or an inclusive saved line range")

    @property
    def label(self) -> str:
        if self.start_line is None:
            return f"{self.path} · whole file"
        return f"{self.path} · lines {self.start_line}–{self.end_line}"


@dataclass(frozen=True, slots=True)
class EditorDocument:
    """A host-supplied document and authoritative saved revision."""

    path: str
    title: str
    mode: str
    text: str = field(repr=False)
    revision: str | None
    default_specialist: str | None = None


@dataclass(frozen=True, slots=True)
class Advice:
    """Plain host-provided advice and its read or cited saved ranges."""

    text: str
    specialist: str | None = None
    reads: tuple[SourceScope, ...] = ()
    citations: tuple[SourceScope, ...] = ()
    kind: str = "Advice"


@dataclass(frozen=True, slots=True)
class Save:
    path: str
    expected_revision: str | None
    buffer: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Ask:
    specialist: str
    question: str
    sources: tuple[SourceScope, ...]
    mode: str


@dataclass(frozen=True, slots=True)
class Review:
    specialist: str
    scope: SourceScope
    expected_revision: str
    sources: tuple[SourceScope, ...] = ()


@dataclass(frozen=True, slots=True)
class ChangeMode:
    mode: str
    path: str | None = None


@dataclass(frozen=True, slots=True)
class Decide:
    pending_id: str
    ignore: bool


@dataclass(frozen=True, slots=True)
class Exit:
    path: str
    dirty: bool


EditorEvent = Save | Ask | Review | ChangeMode | Decide | Exit


class ReplyStatus(StrEnum):
    COMPLETED = "completed"
    NEEDS_INPUT = "needs_input"
    AWAITING_DECISION = "awaiting_decision"
    CANCELLED = "cancelled"
    STALE = "stale"
    FAILED = "failed"
    RECOVERY_REQUIRED = "recovery_required"


@dataclass(frozen=True, slots=True)
class EditorReply:
    """An exact host result; use a receipt revision to acknowledge a Save."""

    status: ReplyStatus = ReplyStatus.COMPLETED
    message: str = ""
    saved_revision: str | None = None
    document: EditorDocument | None = None
    document_options: tuple[PickerOption, ...] = ()
    advice: Advice | None = None
    pending_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.status) is not ReplyStatus:
            raise TypeError("Use a ReplyStatus for an editor reply")
        if self.saved_revision is not None and (type(self.saved_revision) is not str or not self.saved_revision):
            raise ValueError("A saved revision must be non-empty text")
        if self.pending_id is not None and (type(self.pending_id) is not str or not self.pending_id):
            raise ValueError("A decision ID must be non-empty text")
        if (self.status is ReplyStatus.AWAITING_DECISION) != (self.pending_id is not None):
            raise ValueError("A pending decision requires its exact host ID")


class EditorHost(Protocol):
    """The sole executor for explicitly requested application operations."""

    def handle(self, event: EditorEvent) -> EditorReply:
        """Return the outcome without changing editor-owned state."""


class EditorTerminal(Protocol):
    """A borrowed terminal view supplied and owned by the embedding application.

    Cursor-capable hosts can implement ``present_editor_frame(frame, *, size,
    cursor) -> bool`` on their class. The frame is text, size is (columns,
    rows), and cursor is a zero-based (row, column) pair or None. Return True
    after painting, or False if a geometry change made the frame stale and it
    could not be painted. The editor retries stale frames before reading input.
    Other hosts receive a text frame with an inline caret through ``present``.
    """

    def terminal_size(self) -> tuple[int, int]:
        """Return column and row geometry."""

    def color_enabled(self) -> bool:
        """Return whether the view supports ANSI SGR decoration."""

    def present(self, frame: str) -> None:
        """Paint a complete frame."""

    def read_event(self) -> str | None:
        """Read a key, text, literal line, idle, or EOF event."""

    def close_view(self) -> None:
        """Release the view without closing the application's streams."""
