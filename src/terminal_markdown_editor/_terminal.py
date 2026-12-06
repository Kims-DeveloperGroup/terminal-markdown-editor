"""Adapt the editor session to the embedding application's terminal lifetime."""

from __future__ import annotations

from ._contracts import EditorHost, EditorReply, EditorTerminal, ReplyStatus
from ._session import EditorSession


def run_editor(terminal: EditorTerminal, session: EditorSession, host: EditorHost) -> EditorSession:
    """Drive a borrowed view and return the session even after EOF or interruption."""
    active_error: BaseException | None = None
    session.closed = False
    last_frame: tuple[tuple[int, int], bool, str, tuple[int, int] | None] | None = None

    def present(*, refresh: bool = True) -> tuple[int, int]:
        nonlocal last_frame
        candidate: tuple[tuple[int, int], bool, str, tuple[int, int] | None]
        while True:
            size = terminal.terminal_size()
            color = terminal.color_enabled()
            if not refresh and last_frame is not None and last_frame[:2] == (size, color):
                return size
            if native_present is None:
                text = session.view(*size, color=color)
                candidate = (size, color, text, None)
                if candidate != last_frame:
                    terminal.present(text)
            else:
                frame, dialog, viewport = session._project_view(size, color=color, joined_emoji=joined_emoji)
                candidate = (size, color, frame.text, frame.cursor)
                if candidate != last_frame:
                    displayed = native_present(frame.text, size=size, cursor=frame.cursor)
                    if type(displayed) is not bool:
                        raise TypeError("present_editor_frame must acknowledge the paint with a bool")
                    if not displayed:
                        last_frame = None
                        continue
                session._accept_view(size, dialog, viewport)
            last_frame = candidate
            return size

    try:
        # Check the class so dynamic instance attributes do not opt a legacy host in.
        native_present = (
            getattr(terminal, "present_editor_frame")
            if callable(getattr(type(terminal), "present_editor_frame", None)) else None
        )
        joined_emoji = (
            native_present is not None
            and callable(getattr(type(terminal), "editor_joins_emoji", None))
            and getattr(terminal, "editor_joins_emoji")() is True
        )
        refresh = True
        while not session.closed:
            size = present(refresh=refresh)
            try:
                event = terminal.read_event()
            except EOFError:
                event = None
            except KeyboardInterrupt:
                event = "key\tinterrupt"
            refresh = event != "idle"
            if (
                session.dialog is not None and session.dialog.kind in {"sources", "decision"}
                and event not in (None, "idle", "key\teof", "key\tescape", "key\tinterrupt", "key\tctrl_q")
                and terminal.terminal_size() != size
            ):
                # A modal action must follow the geometry in which it was displayed.
                continue
            request = session.handle_event(event)
            if request is None:
                continue
            refresh = True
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
