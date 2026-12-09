import unittest
from collections.abc import Iterable
from dataclasses import dataclass
from unittest.mock import Mock, call, patch

from terminal_markdown_editor import (
    Ask,
    Decide,
    EditorDocument,
    EditorReply,
    EditorSession,
    ReplyStatus,
    Review,
    Save,
    SourceScope,
    run_editor,
)
from terminal_text_input import TextInput, editor_display_width


PATH = "manuscript/chapter.md"
REVISION = "saved-revision"
SPECIALIST = "writer"


@dataclass(frozen=True)
class Paint:
    frame: str
    size: tuple[int, int]
    cursor: tuple[int, int] | None = None


class LegacyTerminal:
    def __init__(self, events: Iterable[str | None], size: tuple[int, int]) -> None:
        self.size = size
        self.events = iter(events)
        self.accepted: list[Paint] = []
        self.before_read: list[Paint] = []
        self.legacy_paints = 0
        self.closes = 0

    def terminal_size(self) -> tuple[int, int]:
        return self.size

    def color_enabled(self) -> bool:
        return False

    def present(self, frame: str) -> None:
        self.legacy_paints += 1
        self.accepted.append(Paint(frame, self.size))

    def read_event(self) -> str | None:
        self.before_read.append(self.accepted[-1])
        return next(self.events)

    def close_view(self) -> None:
        self.closes += 1


class CursorTerminal(LegacyTerminal):
    def __init__(self, events: Iterable[str | None], size: tuple[int, int]) -> None:
        super().__init__(events, size)
        self.attempts: list[Paint] = []
        self.resize_before_first_paint: tuple[int, int] | None = None

    def present_editor_frame(
        self, frame: str, *, size: tuple[int, int], cursor: tuple[int, int] | None,
    ) -> bool:
        paint = Paint(frame, size, cursor)
        self.attempts.append(paint)
        if self.resize_before_first_paint is not None:
            self.size, self.resize_before_first_paint = self.resize_before_first_paint, None
        if size != self.size:
            return False
        self.accepted.append(paint)
        return True


def session_with(text: str, *sources: SourceScope) -> EditorSession:
    document = EditorDocument(PATH, "Chapter", "manuscript", text, REVISION, SPECIALIST)
    return EditorSession(document, sources=sources)


class EditorTextInputTests(unittest.TestCase):
    def test_native_caret_follows_the_hosts_emoji_width_policy(self) -> None:
        class JoinedEmojiTerminal(CursorTerminal):
            def editor_joins_emoji(self) -> bool:
                return True

        events = (
            "key\tright", "key\tf4", "text\t👩\u200d💻가", "key\thome", "key\tright", None,
        )
        for terminal_type, document_cell, prompt_cell in (
            (CursorTerminal, 7, 6),
            (JoinedEmojiTerminal, 5, 4),
        ):
            terminal = terminal_type(events, (40, 15))
            run_editor(terminal, session_with("👩\u200d💻가"), Mock())
            self.assertEqual(terminal.before_read[1].cursor, (1, document_cell))
            self.assertEqual(terminal.before_read[-1].cursor, (2, prompt_cell))

    def test_rejected_native_frame_preserves_the_existing_document_scroll(self) -> None:
        session = session_with("\n".join(f"line {number}" for number in range(1, 13)))
        session.buffer.cursor = session.text.index("line 7")
        terminal = CursorTerminal((None,), (80, 3))
        terminal.resize_before_first_paint = (80, 15)

        run_editor(terminal, session, Mock())

        self.assertEqual(len(terminal.attempts), 2)
        self.assertIn("line 1", terminal.accepted[0].frame.splitlines()[1])
        self.assertEqual(terminal.accepted[0].cursor, (7, 4))

    def test_document_paint_uses_native_caret_and_save_retains_exact_source(self) -> None:
        source = "가나다라\r\n보존"
        edited = "가나마다라\r\n보존"
        for width in (20, 40, 80):
            with self.subTest(width=width):
                session = session_with(source)
                terminal = CursorTerminal(
                    ("key\tright", "key\tright", "text\t마", "key\tf9", None), (width, 15),
                )
                host = Mock()
                host.handle.return_value = EditorReply(saved_revision="new-revision")

                self.assertIs(run_editor(terminal, session, host), session)

                first, _, middle, after_edit, _ = terminal.before_read
                position = middle.cursor
                assert position is not None
                row, column = position
                first_rows = first.frame.splitlines()
                middle_rows = middle.frame.splitlines()
                self.assertEqual(len(first_rows), len(middle_rows))
                self.assertEqual(
                    [index for index, (before, after) in enumerate(zip(first_rows, middle_rows)) if before != after],
                    [row],
                )
                self.assertTrue(middle_rows[row].endswith("가나 다라"))
                self.assertEqual(column, editor_display_width(middle_rows[row].removesuffix(" 다라")))
                self.assertIn("가나마 다라", after_edit.frame)
                self.assertNotIn("다", after_edit.frame)
                host.handle.assert_called_once_with(Save(PATH, REVISION, edited))
                self.assertEqual((session.text, session.revision, session.dirty), (edited, "new-revision", False))
                self.assertEqual((terminal.legacy_paints, terminal.closes), (0, 1))

    def test_ask_edits_literal_hangul_with_ctrl_and_arrows_and_keeps_saved_sources(self) -> None:
        reference = SourceScope("notes/outline.md", 2, 4, "outline-revision")
        session = session_with("본문", reference)
        terminal = CursorTerminal(
            (
                "key\tf6", "text\t ", "key\tenter",
                "key\tf4", "text\t가나다라", "key\tctrl_a", "key\tright", "key\tright",
                "text\tᄆ", "text\tᅡ", "key\tdelete", "key\tenter", None,
            ),
            (40, 15),
        )
        host = Mock()
        host.handle.return_value = EditorReply()

        run_editor(terminal, session, host)

        insert_frame = terminal.before_read[8]
        position = insert_frame.cursor
        assert position is not None
        row, column = position
        line = insert_frame.frame.splitlines()[row]
        self.assertTrue(line.endswith("가나 다라"))
        self.assertEqual(column, editor_display_width(line.removesuffix(" 다라")))
        host.handle.assert_called_once_with(Ask(SPECIALIST, "가나마라", (reference,), "manuscript"))
        self.assertEqual((session.text, session.revision, session.dirty), ("본문", REVISION, False))

    def test_review_range_correction_uses_saved_lines_and_exact_revision(self) -> None:
        source = "하나\r\n둘\r셋"
        session = session_with(source)
        terminal = CursorTerminal(
            (
                "text\t초안\n", "key\tf5", "key\tdown", "key\tenter", "text\t2-4", "key\tenter",
                "key\tctrl_a", "key\tright", "key\tright", "key\tdelete", "text\t3", "key\tenter", None,
            ),
            (80, 15),
        )
        host = Mock()
        host.handle.return_value = EditorReply()

        run_editor(terminal, session, host)

        invalid_frame, insert_frame, corrected_frame = (terminal.before_read[index] for index in (6, 9, 11))
        self.assertIn("Enter a range within the 3 saved lines.", invalid_frame.frame)
        position = insert_frame.cursor
        assert position is not None
        row, column = position
        self.assertEqual(insert_frame.frame.splitlines()[row], "> 2- 4")
        self.assertEqual(column, 4)
        self.assertIn("2-3", corrected_frame.frame)
        host.handle.assert_called_once_with(Review(SPECIALIST, SourceScope(PATH, 2, 3, REVISION), REVISION))
        self.assertEqual((session.text, session.revision, session.dirty), ("초안\n" + source, REVISION, True))

    def test_discarded_geometry_cannot_make_a_warning_confirmable(self) -> None:
        session = session_with("본문")
        session.receive(
            Save(PATH, REVISION, "본문"),
            EditorReply(ReplyStatus.AWAITING_DECISION, "Warning detail.", pending_id="once"),
        )
        terminal = CursorTerminal(("key\tdown", "key\tenter", "key\tescape", None), (80, 15))
        terminal.resize_before_first_paint = (20, 3)
        host = Mock()
        host.handle.return_value = EditorReply()

        run_editor(terminal, session, host)

        self.assertGreaterEqual(len(terminal.attempts), 2)
        self.assertEqual(terminal.attempts[0].size, (80, 15))
        self.assertIn("Ignore", terminal.attempts[0].frame)
        first_read = terminal.before_read[0]
        self.assertEqual(first_read.size, (20, 3))
        self.assertNotIn("Ignore", first_read.frame)
        self.assertIsNone(first_read.cursor)
        self.assertEqual(host.handle.mock_calls, [call(Decide("once", False))])

    def test_idle_skips_frame_construction_and_legacy_terminal_keeps_inline_caret(self) -> None:
        terminal = LegacyTerminal(("idle", "idle", "key\tright", "idle", None), (40, 15))
        host = Mock()
        original_render = TextInput.render

        with patch.object(TextInput, "render", autospec=True, side_effect=original_render) as render:
            run_editor(terminal, session_with("한글"), host)

        self.assertEqual(render.call_count, 2)
        self.assertEqual((terminal.legacy_paints, terminal.closes), (2, 1))
        self.assertIn("▏한글", terminal.accepted[0].frame)
        self.assertIn("한▏글", terminal.accepted[1].frame)
        host.handle.assert_not_called()
