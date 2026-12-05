import unittest

from terminal_markdown_editor import Decide, EditorDocument, EditorReply, EditorSession, ReplyStatus


class WarningReaderTests(unittest.TestCase):
    def set_up_decision(self, warning: str) -> EditorSession:
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "Saved", "rev1"),
        )
        session.handle_event("text\t Draft")
        save = session.handle_event("key\tf9")
        self.assertIsNotNone(save)
        session.receive(save, EditorReply(ReplyStatus.AWAITING_DECISION, warning, pending_id="pending-1"))
        return session

    def test_undersized_warning_can_be_cancelled_but_not_ignored(self) -> None:
        session = self.set_up_decision("Check the stored chapter before replacing it.")
        frame = session.view(38, 8, color=False)
        self.assertIn("Resize to read the warning", frame)
        self.assertNotIn("Ignore", frame)
        session.handle_event("key\tdown")
        self.assertIsNone(session.handle_event("key\tenter"))
        self.assertEqual(session.handle_event("key\tescape"), Decide("pending-1", False))
        self.assertTrue(session.dirty)

    def test_can_ignore_only_after_all_warning_pages_are_displayed(self) -> None:
        warning = "\n".join(f"Warning detail {i}" for i in range(1, 19))
        session = self.set_up_decision(warning)

        frame = session.view(38, 12, color=False)
        self.assertIn("Warning detail 1", frame)
        self.assertNotIn("Warning detail 18", frame)
        self.assertNotIn("Ignore", frame)
        seen = set()
        for _ in range(18):
            seen.update(line.strip() for line in frame.splitlines() if line.strip().startswith("Warning detail "))
            if "Ignore" in frame:
                break
            session.handle_event("key\tpage_down")
            frame = session.view(38, 12, color=False)
        self.assertEqual(seen, set(warning.splitlines()))
        self.assertIn("Warning detail 18", frame)
        self.assertIn("Ignore", frame)
        self.assertIn("Enter confirm", frame)
        session.handle_event("key\tdown")
        self.assertEqual(session.handle_event("key\tenter"), Decide("pending-1", True))

    def test_smaller_geometry_revokes_an_already_read_warning(self) -> None:
        session = self.set_up_decision("One warning.")
        self.assertIn("Ignore", session.view(38, 12, color=False))
        session.handle_event("key\tdown")

        self.assertNotIn("Ignore", session.view(38, 8, color=False))
        self.assertIsNone(session.handle_event("key\tenter"))
        self.assertEqual(session.handle_event("key\tescape"), Decide("pending-1", False))

    def test_delete_between_line_endings_preserves_a_valid_cursor(self) -> None:
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "A\rB\nC", "rev1"),
        )
        session.handle_event("key\tdown")
        session.handle_event("key\tshift_right")
        session.handle_event("key\tdelete")

        self.assertEqual(session.text, "A\r\nC")
        self.assertNotEqual(session.cursor, 2)
        original = session.cursor
        moves = ("left", "right") if original >= 3 else ("right", "left")
        session.handle_event(f"key\t{moves[0]}")
        self.assertNotEqual(session.cursor, original)
        session.handle_event(f"key\t{moves[1]}")
        self.assertEqual(session.cursor, original)
