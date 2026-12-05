"""Render bounded, safe terminal frames from the editor's view state."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING

from ._buffer import groups
from ._contracts import Advice, ReplyStatus
from ._dialog import Dialog

if TYPE_CHECKING:
    from ._session import EditorSession


def _printable(text: str) -> str:
    return "".join(
        "    " if char == "\t" else
        "�" if unicodedata.category(char) in {"Cc", "Cf", "Cs"} or char in "\u2028\u2029" else char
        for char in text
    )


def _width(text: str) -> int:
    return sum(
        0 if unicodedata.category(char) in {"Mn", "Me"} else
        2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1
        for char in text
    )


def _clip(text: str, width: int) -> str:
    text = _printable(text)
    end = used = 0
    for start, stop in groups(text):
        span = _width(text[start:stop])
        if used + span > width:
            break
        used += span
        end = stop
    return text[:end]


def _wrap(text: str, width: int) -> Iterable[str]:
    for line in text.splitlines() or [""]:
        printable = _printable(line)
        start = used = 0
        for left, right in groups(printable):
            span = _width(printable[left:right])
            if used and used + span > width:
                yield printable[start:left]
                start = left
                used = 0
            if span > width:
                yield "…"
                start = right
            else:
                used += span
        if start < len(printable) or not printable:
            yield printable[start:]


def _decorate(text: str, sgr: int, *, color: bool) -> str:
    return f"\x1b[{sgr}m{text}\x1b[0m" if color and text else text


def _padded(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def _source_picker_fits(columns: int, rows: int) -> bool:
    return columns >= 38 and rows >= 11


def editor_frame(editor: EditorSession, columns: int, rows: int, *, color: bool) -> str:
    width = max(1, columns - 1)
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
    if editor.dialog is not None and editor.dialog.kind == "sources" and not _source_picker_fits(columns, rows):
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
    start, _, _ = lines[current]
    cursor_column = _width(_printable(buffer.text[start:buffer.cursor]))
    buffer.horizontal = min(max(0, buffer.horizontal, cursor_column - content_width + 1), cursor_column)
    selection = buffer.selection
    output = []
    for index, (start, stop, _) in enumerate(
        lines[buffer.first_line:buffer.first_line + height], start=buffer.first_line
    ):
        prefix = f"{index + 1:>{prefix_width - 2}} {'>' if index == current else ' '}" if prefix_width else ""
        tokens = _line_tokens(buffer.text[start:stop], start, buffer.cursor, selection, current == index)
        stub = _window(tokens, buffer.horizontal, content_width)
        output.append(_clip(prefix + stub, width))
    return output + [""] * max(0, height - len(output))


def _line_tokens(
    line: str, start: int, cursor: int, selection: tuple[int, int] | None, focused: bool
) -> Iterable[tuple[str, bool]]:
    selected = False
    for left, right in groups(line):
        absolute = start + left
        marked = selection is not None and selection[0] <= absolute < selection[1]
        if marked != selected:
            yield ("⟦" if marked else "⟧"), False
            selected = marked
        if focused and cursor == absolute:
            yield "▏", False
        yield _printable(line[left:right]), True
    if selected:
        yield "⟧", False
    if focused and cursor == start + len(line):
        yield "▏", False


def _window(tokens: Iterable[tuple[str, bool]], start: int, width: int) -> str:
    result = []
    position = used = 0
    for value, content in tokens:
        span = _width(value)
        if position >= start:
            if used + span > width:
                break
            result.append(value)
            used += span
        if content:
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
        if dialog.kind == "decision" and editor.message and height >= 4:
            warnings = list(_wrap(editor.message, width))[: max(1, height - 4)]
            result.extend(warnings)
            available = max(1, available - len(warnings))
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
    if detail_rows > 0:
        if len(detail) > detail_rows and detail_rows > 1:
            window = detail_rows - 1
            offset = min(dialog.detail_offset, len(detail) - window)
            result.append(_clip(f"Path {offset + 1}–{offset + window}/{len(detail)} · PgUp/PgDn", width))
            result.extend(detail[offset:offset + window])
        else:
            offset = min(dialog.detail_offset, max(0, len(detail) - detail_rows))
            result.extend(detail[offset:offset + detail_rows])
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
