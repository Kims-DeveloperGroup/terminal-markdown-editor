"""Render bounded, safe terminal frames from the editor's view state."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice
from typing import TYPE_CHECKING

from terminal_text_input import TextInputView, editor_display_width

from ._contracts import Advice, ReplyStatus
from ._dialog import Dialog, source_picker_fits
from ._display_cells import clip as _clip, groups, printable as _printable, width as _width, wrap as _wrap
from ._warning_view import warning_frame

if TYPE_CHECKING:
    from ._session import EditorSession


@dataclass(frozen=True, slots=True)
class EditorFrame:
    text: str
    cursor: tuple[int, int] | None = None


def _decorate(text: str, sgr: int, *, color: bool) -> str:
    return f"\x1b[{sgr}m{text}\x1b[0m" if color and text else text


def editor_frame(
    editor: EditorSession, columns: int, rows: int, *, color: bool,
    dialog: Dialog | None, native_caret: bool = False, joined_emoji: bool = False,
) -> EditorFrame:
    width = max(1, columns - 1)
    if dialog is not None and dialog.kind == "decision":
        return EditorFrame(warning_frame(dialog, columns, rows))
    document = editor.document
    dirty = "Modified" if editor.dirty else ("Saved" if editor.revision else "New")
    revision = (editor.revision or "unsaved")[:12]
    saved_state = f"{dirty} · rev {revision}"
    title_width = width - _width(saved_state) - 3
    context = f"{_clip(document.title or document.path, title_width)} · {saved_state}" if title_width > 0 else saved_state
    shortcuts: tuple[str, ...] = (
        "F2 Mode · F3 Specialist · F4 Ask · F5 Review",
        "F6 Sources · F7 Advice · F9 Save · Ctrl+C Exit",
    )
    if columns < 46:
        shortcuts = (
            "F2 Mode · F3 Specialist · F4 Ask",
            "F5 Review · F6 Sources · F7 Advice",
            "F9 Save · ^C Exit",
        )
    if rows < 8:
        shortcuts = ("F9 Save · ^C Exit",) if rows >= 4 else ()
    body_height = max(1, rows - len(shortcuts) - 2)
    specialist = editor.specialist or "Choose specialist"
    status = editor.message or f"{specialist} · {len(editor.selected_sources)} selected sources"
    if editor.status is not ReplyStatus.COMPLETED:
        status = f"{editor.status.value.replace('_', ' ')} · {status}"
    if dialog is None:
        body = _writing_area(editor, width, body_height, native_caret=native_caret, joined_emoji=joined_emoji)
    elif dialog.text_input is not None:
        body = _prompt_view(dialog, width, body_height, native_caret=native_caret, joined_emoji=joined_emoji)
    elif dialog.kind == "sources" and not source_picker_fits((columns, rows)):
        body = TextInputView((_clip("Resize to choose sources", width), _clip("Esc cancel", width))[:body_height], None)
    else:
        body = TextInputView(tuple(_modal(editor, dialog, width, body_height)), None)
    frame = [_decorate(_clip(context, width), 1, color=color), *body.rows]
    if rows > 2:
        frame.extend(_clip(line, width) for line in (*shortcuts, status))
    elif rows == 2 and dialog is not None:
        frame = [_clip(dialog.title, width), body.rows[0]]
    cursor = None
    if body.cursor is not None:
        row, column = body.cursor
        if row + 1 < rows:
            cursor = (row + 1, column)
    return EditorFrame("\n".join(frame[:rows]), cursor)


def _writing_area(
    editor: EditorSession, width: int, height: int, *, native_caret: bool, joined_emoji: bool,
) -> TextInputView:
    advice = editor.advice
    if advice is None or width < 78:
        return editor.buffer.render(
            width, height, native_caret=native_caret, line_numbers=True, joined_emoji=joined_emoji,
        )
    left_width = max(38, 2 * width // 3)
    right_width = width - left_width - 3
    left = editor.buffer.render(
        left_width, height, native_caret=native_caret, line_numbers=True, joined_emoji=joined_emoji,
    )
    right = tuple(islice(_advice_rows(advice, right_width), height))
    result = []
    for index, line in enumerate(left.rows):
        padding = " " * (left_width - editor_display_width(line, joined_emoji=joined_emoji))
        result.append(line + padding + " │ " + (right[index] if index < len(right) else ""))
    return TextInputView(tuple(result), left.cursor)


def _prompt_view(
    dialog: Dialog, width: int, height: int, *, native_caret: bool, joined_emoji: bool,
) -> TextInputView:
    assert dialog.text_input is not None
    prefix = "> " if width >= 4 else ""
    field = dialog.text_input.render(width - len(prefix), 1, native_caret=native_caret, joined_emoji=joined_emoji)
    result = [_clip(dialog.title, width)] if height > 1 else []
    cursor = (len(result), field.cursor[1] + len(prefix)) if field.cursor is not None else None
    result.append(prefix + field.rows[0])
    if height > 2:
        result.append(_clip("Enter confirm · Esc cancel", width))
    return TextInputView(tuple(result), cursor)


def _modal(editor: EditorSession, dialog: Dialog, width: int, height: int) -> list[str]:
    if dialog.kind == "advice":
        return _advice_modal(editor, dialog, width, height)
    if dialog.kind == "sources":
        return _source_modal(editor, dialog, width, height)
    result = [_clip(dialog.title, width)]
    if dialog.options:
        available = max(1, height - 2)
        offset = max(0, dialog.index - available + 1)
        for i, option in enumerate(dialog.options[offset:offset + available], start=offset):
            pointer = "> " if i == dialog.index else "  "
            result.append(_clip(pointer + option.label, width))
    else:
        result.append(_clip("No choices available", width))
    hint = "Enter confirm · Esc cancel"
    return result[:max(1, height - 1)] + ([_clip(hint, width)] if height > 1 else [])


def _path_tail(path: str, width: int) -> str:
    path = _printable(path)
    if _width(path) <= width:
        return path
    if width <= 1:
        return "…" if width else ""
    first, used = len(path), 1
    for start, end in reversed(tuple(groups(path))):
        used += _width(path[start:end])
        if used > width:
            break
        first = start
    return "…" + path[first:]


def _source_modal(editor: EditorSession, dialog: Dialog, width: int, height: int) -> list[str]:
    hint = _clip("Space mark · Enter done · Esc cancel", width)
    title = _clip(dialog.title, width)
    sources = editor.available_sources
    if not sources:
        result = [title, _clip("No choices available", width), hint]
        return result[:height]
    focused = sources[dialog.index]
    scope = "Whole saved file" if focused.start_line is None else f"Saved lines {focused.start_line}–{focused.end_line}"
    if height <= 2:
        return [_clip(scope, width), hint][:height]

    option_count = max(0, min(len(sources), (height - 4) // 2))
    start = min(max(0, dialog.index - option_count + 1), len(sources) - option_count)
    result = [title]
    for index in range(start, start + option_count):
        pointer = "> " if index == dialog.index else "  "
        mark = "[x] " if index in dialog.marked else "[ ] "
        tail = _path_tail(sources[index].path, max(0, width - len(pointer + mark)))
        result.append(_clip(pointer + mark + tail, width))
    result.append(_clip(scope, width))

    detail = list(_wrap(focused.path, width))
    detail_rows = height - len(result) - 1
    show_range = len(detail) > detail_rows and detail_rows > 1
    window = detail_rows - int(show_range)
    dialog.detail_limit = max(0, len(detail) - max(1, window))
    dialog.detail_offset = min(dialog.detail_offset, dialog.detail_limit)
    offset = dialog.detail_offset
    if window > 0:
        if show_range:
            result.append(_clip(f"Path {offset + 1}–{offset + window} · PgUp/PgDn", width))
        result.extend(detail[offset:offset + window])
    return result + [hint]


def _advice_rows(advice: Advice, width: int) -> Iterable[str]:
    role = f" · {advice.specialist}" if advice.specialist else ""
    yield _clip(advice.kind + role, width)
    yield from _wrap(advice.text, width)
    for label, sources in (("Read sources", advice.reads), ("Cited evidence", advice.citations)):
        if sources:
            yield _clip(label, width)
            for scope in sources:
                revision = f" · rev {scope.revision[:12]}" if scope.revision else ""
                yield from _wrap(scope.label + revision, width)


def _advice_modal(editor: EditorSession, dialog: Dialog, width: int, height: int) -> list[str]:
    output: list[str] = []
    if editor.advice is not None:
        output.extend(_advice_rows(editor.advice, width))
    previous = editor.previous_reviews
    if previous and previous[-1] is editor.advice:
        previous = previous[:-1]
    if previous:
        output.append(_clip("Earlier reviews", width))
        for review in reversed(previous):
            output.extend(_advice_rows(review, width))
    if not output:
        return [_clip("No advice yet", width)]
    window = max(1, height - 1)
    dialog.index = min(dialog.index, max(0, len(output) - window))
    visible = output[dialog.index:dialog.index + window]
    return visible + ([_clip("↑↓ scroll · Esc return", width)] if height > 1 else [])
