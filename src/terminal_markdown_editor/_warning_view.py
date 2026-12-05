"""Present a bounded warning without exposing an unread Ignore action."""

from __future__ import annotations

from ._dialog import Dialog
from ._display_cells import clip, wrap


def warning_frame(dialog: Dialog, columns: int, rows: int) -> str:
    width = max(1, columns - 1)
    geometry = columns, rows
    if geometry != dialog.warning_geometry:
        dialog.warning_geometry = geometry
        dialog.detail_offset = dialog.warning_seen = dialog.index = 0
    if columns < 38 or rows < 9 or not dialog.text.strip():
        dialog.warning_rows = dialog.detail_limit = 0
        message = "Resize to read the warning" if columns < 38 or rows < 9 else "No warning details were provided"
        return "\n".join(clip(line, width) for line in (message, "Esc cancel")[:rows])

    try:
        lines = tuple(wrap(dialog.text, width, exact=True))
    except ValueError:
        dialog.warning_rows = dialog.detail_limit = 0
        return "\n".join(clip(line, width) for line in ("Resize to read the warning", "Esc cancel"))
    window = rows - 5
    dialog.warning_rows = len(lines)
    dialog.detail_page = window
    dialog.detail_limit = max(0, len(lines) - window)
    offset = min(dialog.detail_offset, dialog.detail_limit)
    stop = min(len(lines), offset + window)
    if offset <= dialog.warning_seen:
        dialog.warning_seen = max(dialog.warning_seen, stop)
    result = [dialog.title, f"Warning {offset + 1}–{stop} / {len(lines)} · PgUp/PgDn", *lines[offset:stop]]
    if dialog.warning_read:
        result.extend(("> Cancel" if dialog.index == 0 else "  Cancel", "> Ignore" if dialog.index == 1 else "  Ignore"))
        result.append("Enter confirm · Esc cancel")
    else:
        result.append("PgUp/PgDn scroll · Esc cancel")
    return "\n".join(clip(line, width) for line in result)
