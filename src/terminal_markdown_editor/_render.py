"""Render bounded, safe terminal frames from the editor's view state."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from itertools import chain
from typing import TYPE_CHECKING

from ._buffer import groups
from ._contracts import Advice, ReplyStatus
from ._dialog import Dialog, source_picker_fits
from ._display_cells import clip as _clip, printable as _printable, width as _width, wrap as _wrap
from ._warning_view import warning_frame

if TYPE_CHECKING:
    from ._session import EditorSession


def _decorate(text: str, sgr: int, *, color: bool) -> str:
    return f"\x1b[{sgr}m{text}\x1b[0m" if color and text else text


def _padded(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def editor_frame(editor: EditorSession, columns: int, rows: int, *, color: bool) -> str:
    width = max(1, columns - 1)
    if editor.dialog is not None and editor.dialog.kind == "decision":
        return warning_frame(editor.dialog, columns, rows)
    document = editor.document
    dirty = "Modified" if editor.dirty else ("Saved" if editor.revision else "New")
    revision = (editor.revision or "unsaved")[:12]
    saved_state = f"{dirty} · rev {revision}"
    title_width = width - _width(saved_state) - 3
    context = f"{_clip(document.title or document.path, title_width)} · {saved_state}" if title_width > 0 else saved_state
    shortcuts = (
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
    if editor.dialog is not None and editor.dialog.kind == "sources" and not source_picker_fits((columns, rows)):
        body = [_clip("Resize to choose sources", width), _clip("Esc cancel", width)][:body_height]
    else:
        body = (
            _modal(editor, editor.dialog, width, body_height)
            if editor.dialog is not None else _writing_area(editor, width, body_height)
        )
    frame = [_decorate(_clip(context, width), 1, color=color), *body]
    if rows > 2:
        frame.extend(_clip(line, width) for line in (*shortcuts, status))
    elif rows == 2 and editor.dialog is not None:
        frame = [_clip(editor.dialog.title, width), body[0]]
    return "\n".join(frame[:rows])


def _writing_area(editor: EditorSession, width: int, height: int) -> list[str]:
    advice = editor.advice
    if advice is None or width < 78:
        return _editor_rows(editor, width, height)
    left_width = max(38, 2 * width // 3)
    right_width = width - left_width - 3
    left = _editor_rows(editor, left_width, height)
    right = list(_advice_rows(advice, right_width))[:height]
    return [
        _padded(left[i] if i < len(left) else "", left_width)
        + " │ "
        + (right[i] if i < len(right) else "")
        for i in range(height)
    ]


def _editor_rows(editor: EditorSession, width: int, height: int) -> list[str]:
    buffer = editor.buffer
    lines = buffer.lines()
    current = buffer.line_index()
    buffer.first_line = min(max(0, buffer.first_line, current - height + 1), current)
    prefix_width = len(str(len(lines))) + 2 if width >= 10 else 0
    content_width = max(1, width - prefix_width)
    first, last, ending = lines[current]
    selection = buffer.selection
    focused_tokens = _line_tokens(buffer.text[first:last], first, ending, buffer.cursor, selection, True)
    buffer.horizontal, visible_focus = _focused_window(focused_tokens, buffer.horizontal, content_width)
    output = []
    for index, (start, stop, newline) in enumerate(
        lines[buffer.first_line:buffer.first_line + height], start=buffer.first_line
    ):
        prefix = f"{index + 1:>{prefix_width - 2}} {'>' if index == current else ' '}" if prefix_width else ""
        visible = visible_focus if index == current else _window(
            _line_tokens(buffer.text[start:stop], start, newline, buffer.cursor, selection, False),
            buffer.horizontal,
            content_width,
        )
        output.append(_clip(prefix + visible, width))
    return output + [""] * max(0, height - len(output))


def _line_tokens(
    line: str, start: int, ending: str, cursor: int,
    selection: tuple[int, int] | None, focused: bool,
) -> Iterable[tuple[str, bool]]:
    selected = False
    for left, right in groups(line):
        next_selected = selection is not None and start + right > selection[0] and start + left < selection[1]
        if selected != next_selected:
            yield ("⟦" if next_selected else "⟧"), False
            selected = next_selected
        if focused and start + left <= cursor < start + right:
            yield "▏", True
        yield _printable(line[left:right]), False
    line_end = start + len(line)
    newline_selected = bool(ending and selection is not None and selection[0] <= line_end < selection[1])
    if selected != newline_selected:
        yield ("⟦" if newline_selected else "⟧"), False
    if focused and cursor == line_end:
        yield "▏", True
    if newline_selected:
        yield "↵", False
        yield "⟧", False


def _focused_window(
    tokens: Iterable[tuple[str, bool]], horizontal: int, width: int,
) -> tuple[int, str]:
    """Scan to the caret while retaining only the prefix that can remain visible."""
    remaining = iter(tokens)
    preceding: deque[tuple[int, str, int]] = deque()
    caret_column = 0
    for value, is_caret in remaining:
        if is_caret:
            break
        span = _width(value)
        preceding.append((caret_column, value, span))
        caret_column += span
        while preceding and preceding[0][0] + preceding[0][2] <= caret_column - width + 1:
            preceding.popleft()
    last = preceding[-1] if preceding else None
    keep_marker = int(width >= 2 and last is not None and last[1] in {"⟦", "⟧"})
    horizontal = min(max(0, horizontal, caret_column - width + 1), caret_column - keep_marker)
    first = preceding[0][0] if preceding else caret_column
    visible = _window(
        chain(((text, False) for _, text, _ in preceding), (("▏", True),), remaining),
        horizontal - first,
        width,
    )
    return horizontal, visible


def _window(tokens: Iterable[tuple[str, bool]], start: int, width: int) -> str:
    result = []
    position = 0
    for value, _ in tokens:
        span = _width(value)
        if position >= start:
            if position + span > start + width:
                break
            result.append(value)
        elif position + span > start:
            result.append(" " * (position + span - start))
        position += span
    return "".join(result)


def _modal(editor: EditorSession, dialog: Dialog, width: int, height: int) -> list[str]:
    if dialog.kind == "advice":
        return _advice_modal(editor, dialog, width, height)
    if dialog.kind == "sources":
        return _source_modal(editor, dialog, width, height)
    result = [_clip(dialog.title, width)]
    if dialog.kind in {"ask", "range"}:
        prompt_rows = list(_wrap("> " + dialog.text + "▏", width))
        result.extend(prompt_rows[-max(1, height - 2):])
    elif dialog.options:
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
    output = []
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
