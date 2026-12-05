"""Adapt the editor session to the embedding application's terminal lifetime."""

from __future__ import annotations

from ._contracts import EditorHost, EditorReply, EditorTerminal, ReplyStatus
from ._session import EditorSession


def run_editor(terminal: EditorTerminal, session: EditorSession, host: EditorHost) -> EditorSession:
    """Drive a borrowed view and return the session even after EOF or interruption."""
    active_error: BaseException | None = None
    session.closed = False
    last_frame: tuple[tuple[int, int], str] | None = None

    def present() -> tuple[int, int]:
        nonlocal last_frame
        columns, rows = terminal.terminal_size()
        frame = session.view(columns, rows, color=terminal.color_enabled())
        presented = ((columns, rows), frame)
        if presented != last_frame:
            terminal.present(frame)
            last_frame = presented
        return columns, rows

    try:
        while not session.closed:
            columns, rows = present()
            try:
                event = terminal.read_event()
            except EOFError:
                event = None
            except KeyboardInterrupt:
                event = "key\tinterrupt"
            if (
                session.dialog is not None and session.dialog.kind in {"sources", "decision"}
                and event not in (None, "key\teof", "key\tescape", "key\tinterrupt", "key\tctrl_q")
                and terminal.terminal_size() != (columns, rows)
            ):
                # A modal action must follow the geometry in which it was displayed.
                continue
            request = session.handle_event(event)
            if request is None:
                continue
            session.status = ReplyStatus.COMPLETED
            session.message = "Working…"
            present()
            try:
                reply = host.handle(request)
            except KeyboardInterrupt:
                reply = EditorReply(ReplyStatus.CANCELLED, "Operation interrupted. Edits kept.")
            except Exception:
                reply = EditorReply(ReplyStatus.FAILED, "The host operation failed. Edits kept.")
            if not isinstance(reply, EditorReply):
                reply = EditorReply(ReplyStatus.FAILED, "The host did not return an editor result.")
            session.receive(request, reply)
        return session
    except BaseException as failure:
        active_error = failure
        raise
    finally:
        try:
            terminal.close_view()
        except BaseException as cleanup_error:
            if active_error is None:
                raise
            active_error.add_note(f"Editor view cleanup failed: {type(cleanup_error).__name__}")
