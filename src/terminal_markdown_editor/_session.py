"""Own the Markdown editing session and translate explicit user actions."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING

from terminal_text_input import TextInput, document_line_count

from ._buffer import Buffer
from ._contracts import (
    Advice,
    Ask,
    ChangeMode,
    Decide,
    EditorDocument,
    EditorEvent,
    EditorReply,
    Exit,
    PickerOption,
    ReplyStatus,
    Review,
    Save,
    SourceScope,
)
from ._dialog import Dialog, source_picker_fits
from ._render import EditorFrame, editor_frame

if TYPE_CHECKING:
    from terminal_text_input import TextInputViewport


_HORIZONTAL = {"left", "right", "home", "end", "ctrl_a", "ctrl_e"}
_VERTICAL = {"up", "down", "page_up", "page_down"}
_MODE = ("f2", "mode")
_SPECIALIST = ("f3", "specialist")
_ASK = ("f4", "ask")
_REVIEW = ("f5", "review")
_SOURCES = ("f6", "sources")
_ADVICE = ("f7", "advice")
_SAVE = ("ctrl_s", "f9", "save")
_EXIT = ("interrupt", "ctrl_q", "exit")
_RANGE = re.compile(r"([1-9][0-9]{0,8})(?:\s*[-–:]\s*([1-9][0-9]{0,8}))?")


def _editable_text(value: str) -> str:
    return "".join(
        char for char in value
        if char in "\t\r\n" or unicodedata.category(char) not in {"Cc", "Cs"}
    )


def _edit_field_key(field: TextInput, key: str, *, selecting: bool, page: int | None = None) -> bool:
    if key in _HORIZONTAL or (page is not None and key in _VERTICAL):
        field.move(key, selecting=selecting, page=page or 8)
    elif key in {"backspace", "delete"}:
        field.delete(backwards=key == "backspace")
    elif key in {"ctrl_u", "ctrl_k", "ctrl_w"}:
        field.delete_line_part(key)
    else:
        return False
    return True


class EditorSession:
    """One resumable editor, with host-provided options and saved revisions."""

    def __init__(
        self,
        document: EditorDocument,
        *,
        modes: Iterable[PickerOption] = (),
        specialists: Iterable[PickerOption] = (),
        sources: Iterable[SourceScope] = (),
    ) -> None:
        self.document = document
        self.modes = tuple(modes)
        self.specialists = tuple(specialists)
        self.available_sources = tuple(sources)
        self.selected_sources: tuple[SourceScope, ...] = ()
        self.specialist = document.default_specialist
        self.buffer = Buffer(document.text, document.revision)
        self.dialog: Dialog | None = None
        self.message = ""
        self.status = ReplyStatus.COMPLETED
        self.advice: Advice | None = None
        self.previous_reviews: list[Advice] = []
        self.closed = False
        self._drafts: dict[tuple[str, str], Buffer] = {}
        self._pending: tuple[str, EditorEvent] | None = None
        self._geometry: tuple[int, int] | None = None

    @property
    def text(self) -> str:
        return self.buffer.text

    @property
    def dirty(self) -> bool:
        return self.buffer.dirty

    @property
    def cursor(self) -> int:
        return self.buffer.cursor

    @property
    def selection(self) -> tuple[int, int] | None:
        return self.buffer.selection

    @property
    def revision(self) -> str | None:
        return self.buffer.revision

    def view(self, columns: int, rows: int, *, color: bool = False) -> str:
        """Produce a complete display frame at the current terminal size."""
        self._geometry = max(1, columns), max(1, rows)
        return editor_frame(self, *self._geometry, color=color, dialog=self.dialog).text

    def _project_view(
        self, size: tuple[int, int], *, color: bool, joined_emoji: bool = False,
    ) -> tuple[EditorFrame, Dialog | None, tuple[TextInput, TextInputViewport] | None]:
        """Prepare a native frame and its dialog state for an acknowledged paint."""
        columns, rows = size
        dialog = replace(self.dialog) if self.dialog is not None else None
        field = self.buffer if dialog is None else dialog.text_input
        initial = field.viewport_state() if field is not None else None
        try:
            frame = editor_frame(
                self, max(1, columns), max(1, rows), color=color,
                dialog=dialog, native_caret=True, joined_emoji=joined_emoji,
            )
            viewport = (field, field.viewport_state()) if field is not None else None
        finally:
            if field is not None and initial is not None:
                field.restore_viewport(initial)
        return frame, dialog, viewport

    def _accept_view(
        self, size: tuple[int, int], dialog: Dialog | None, viewport: tuple[TextInput, TextInputViewport] | None,
    ) -> None:
        columns, rows = size
        self._geometry = max(1, columns), max(1, rows)
        self.dialog = dialog
        if viewport is not None:
            field, state = viewport
            field.restore_viewport(state)

    def handle_event(self, event: str | None) -> EditorEvent | None:
        """Consume one editor input; return only an explicit application event."""
        if self.closed:
            return None
        if event is None or event == "key\teof":
            self.closed = True
            return None
        action, delimiter, argument = event.partition("\t")
        if action == "idle":
            return None
        if self.dialog is not None:
            return self._dialog_event(action, argument if delimiter else "")
        if action in {"line", "text"} and delimiter:
            value = _editable_text(argument)
            if action == "line":
                self.buffer.newline(value)
            else:
                self.buffer.replace_selection(value)
        elif action == "key" and delimiter:
            return self._key(argument)
        return None

    def receive(self, request: EditorEvent, reply: EditorReply) -> None:
        """Accept an authenticated application reply for the dispatched event."""
        if isinstance(request, Decide):
            if self._pending is None or self._pending[0] != request.pending_id:
                raise ValueError("No matching editor decision")
            original = self._pending[1]
            cancelled = not request.ignore
            self._pending = None
            if cancelled and reply.status is ReplyStatus.COMPLETED:
                self.status = ReplyStatus.CANCELLED
                self.message = reply.message or "Operation cancelled."
                return
            request = original
        self.status = reply.status
        self.message = reply.message
        if reply.advice is not None:
            self.advice = reply.advice
            if isinstance(request, Review) and reply.status is ReplyStatus.COMPLETED:
                self.previous_reviews.append(reply.advice)
        if reply.status is ReplyStatus.AWAITING_DECISION:
            assert reply.pending_id is not None
            self._pending = (reply.pending_id, request)
            self.dialog = Dialog("decision", "Proceed despite the warning?", (
                PickerOption("cancel", "Cancel"), PickerOption("ignore", "Ignore"),
            ), text=reply.message)
            return
        if reply.status is not ReplyStatus.COMPLETED:
            return
        if isinstance(request, Save):
            if reply.saved_revision is None:
                self.status = ReplyStatus.FAILED
                self.message = "The host did not acknowledge the saved revision."
                return
            self.buffer.saved = request.buffer
            self.buffer.revision = reply.saved_revision
        if isinstance(request, ChangeMode):
            if reply.document is not None:
                self._load_document(reply.document)
            elif reply.document_options:
                self.dialog = Dialog("document", "Choose document", reply.document_options, mode=request.mode)
        if isinstance(request, Exit):
            self.closed = True

    def _load_document(self, document: EditorDocument) -> None:
        self._drafts[(self.document.mode, self.document.path)] = self.buffer
        draft = self._drafts.pop((document.mode, document.path), None)
        self.document = document
        self.specialist = document.default_specialist
        if draft is None or (not draft.dirty and draft.revision != document.revision):
            self.buffer = Buffer(document.text, document.revision)
        else:
            self.buffer = draft
            if draft.revision != document.revision:
                self.status = ReplyStatus.STALE
                self.message = "The saved revision changed. Your local draft is still open."

    def _key(self, key: str) -> EditorEvent | None:
        key, selecting = (key[6:], True) if key.startswith("shift_") else (key, False)
        page = max(1, self._geometry[1] - 5) if self._geometry else 8
        if _edit_field_key(self.buffer, key, selecting=selecting, page=page):
            return None
        if key == "enter":
            self.buffer.newline()
        elif key == "tab":
            self.buffer.replace_selection("\t")
        elif key == "escape":
            self.buffer.anchor = None
        elif key in _MODE:
            self.dialog = Dialog("mode", "Writing mode", self.modes)
        elif key in _SPECIALIST:
            self.dialog = Dialog("specialist", "Specialist", self.specialists)
        elif key in _ASK or key in _REVIEW:
            self._choose_advisory(key in _REVIEW)
        elif key in _SOURCES:
            self.dialog = Dialog(
                "sources", "Reference sources",
                tuple(PickerOption(str(i), value.label) for i, value in enumerate(self.available_sources)),
            )
            self.dialog.marked.update(
                i for i, value in enumerate(self.available_sources) if value in self.selected_sources
            )
        elif key in _ADVICE:
            self.dialog = Dialog("advice", "Advice and review history")
        elif key in _SAVE:
            return Save(self.document.path, self.revision, self.text)
        elif key in _EXIT:
            if self.dirty or any(draft.dirty for draft in self._drafts.values()):
                self.dialog = Dialog("exit", "Keep unsaved drafts and exit?", (
                    PickerOption("cancel", "Keep editing"), PickerOption("exit", "Exit editor"),
                ))
            else:
                return Exit(self.document.path, False)
        return None

    def _choose_advisory(self, review: bool) -> None:
        if self.specialist is None:
            self.status = ReplyStatus.NEEDS_INPUT
            self.message = "Choose a specialist first (F3)."
        elif review and self.revision is None:
            self.status = ReplyStatus.NEEDS_INPUT
            self.message = "Save this document before requesting a review."
        elif review:
            self.dialog = Dialog("review", "Review saved document",
                                 (PickerOption("whole", "Whole saved file"), PickerOption("range", "Saved line range")))
        else:
            self.dialog = Dialog("ask", "Ask specialist", text_input=TextInput(multiline=False))

    def _dialog_event(self, action: str, value: str) -> EditorEvent | None:
        dialog = self.dialog
        assert dialog is not None
        if action == "key" and value in {"escape", "interrupt", "ctrl_q"}:
            self.dialog = None
            if dialog.kind == "decision" and self._pending is not None:
                return Decide(self._pending[0], False)
        elif dialog.handle_local_input(action, value, self._geometry):
            return None
        elif action == "key" and value == "enter":
            if (dialog.kind == "sources" and not source_picker_fits(self._geometry)) or (
                dialog.kind == "decision" and not dialog.warning_read
            ):
                return None
            return self._confirm_dialog(dialog)
        elif dialog.text_input is not None:
            field = dialog.text_input
            if action in {"text", "line"}:
                text = _editable_text(value).replace("\r", "").replace("\n", "")
                if text:
                    field.replace_selection(text)
                if action == "line":
                    return self._confirm_dialog(dialog)
            elif action == "key":
                key = value.removeprefix("shift_")
                _edit_field_key(field, key, selecting=key != value)
        return None

    def _confirm_dialog(self, dialog: Dialog) -> EditorEvent | None:
        self.dialog = None
        choice = dialog.choice
        if dialog.kind == "mode" and choice is not None:
            return ChangeMode(choice)
        if dialog.kind == "document" and choice is not None and dialog.mode is not None:
            return ChangeMode(dialog.mode, choice)
        if dialog.kind == "specialist" and choice is not None:
            self.specialist = choice
        if dialog.kind == "sources":
            self.selected_sources = tuple(self.available_sources[i] for i in sorted(dialog.marked))
        if dialog.kind == "exit" and choice == "exit":
            return Exit(self.document.path, True)
        if dialog.kind == "decision" and choice is not None and self._pending is not None:
            return Decide(self._pending[0], choice == "ignore")
        if dialog.kind == "ask":
            assert dialog.text_input is not None
            question = dialog.text_input.text
            if not question.strip():
                self.dialog = dialog
                self.message = "Enter a question."
                self.status = ReplyStatus.NEEDS_INPUT
                return None
            assert self.specialist is not None
            return Ask(self.specialist, question, self.selected_sources, self.document.mode)
        if dialog.kind == "review" and choice == "range":
            self.dialog = Dialog("range", "Saved lines (for example, 3–8)", text_input=TextInput(multiline=False))
        if (dialog.kind == "review" and choice == "whole") or dialog.kind == "range":
            return self._review(dialog)
        return None

    def _review(self, dialog: Dialog) -> Review | None:
        assert self.specialist is not None and self.revision is not None
        start = end = None
        if dialog.kind == "range":
            assert dialog.text_input is not None
            match = _RANGE.fullmatch(dialog.text_input.text.strip())
            if match is not None:
                start = int(match[1])
                end = int(match[2] or match[1])
            saved_line_count = document_line_count(self.buffer.saved)
            if start is None or end is None or not 1 <= start <= end <= saved_line_count:
                self.message = f"Enter a range within the {saved_line_count} saved lines."
                self.status = ReplyStatus.NEEDS_INPUT
                self.dialog = dialog
                return None
        scope = SourceScope(self.document.path, start, end, self.revision)
        return Review(self.specialist, scope, self.revision, self.selected_sources)
