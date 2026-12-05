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

    def test_separate_emoji_joiner_events_insert_before_existing_text(self) -> None:
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "A", "rev1"),
        )
        for character in ("👩", "\u200d", "🚀"):
            session.handle_event(f"text\t{character}")

        self.assertEqual(session.text, "👩‍🚀A")
        self.assertEqual(session.cursor, 3)

    def test_literal_line_keeps_existing_joined_glyph_together(self) -> None:
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "🇰🇷 plan", "rev1"),
        )
        session.handle_event("line\t🇺")

        self.assertEqual(session.text, "🇺\n🇰🇷 plan")
        self.assertEqual(session.cursor, 2)

    def test_skin_tone_emoji_warning_does_not_approve_hidden_rows(self) -> None:
        warning = "\n".join(("✌🏽" * 37) for _ in range(4))
        session = self.set_up_decision(warning)
        frame = session.view(38, 9, color=False)
        self.assertNotIn("Ignore", frame)
        self.assertIsNone(session.handle_event("key\tenter"))

    def test_unjoined_emoji_warning_does_not_approve_hidden_rows(self) -> None:
        # A terminal can render these as two squares even when Unicode makes one cluster.
        session = self.set_up_decision("⬛\u200d⬛" * 72)
        frame = session.view(38, 9, color=False)
        self.assertNotIn("Ignore", frame)
        session.handle_event("key\tdown")
        self.assertIsNone(session.handle_event("key\tenter"))
        self.assertEqual(session.handle_event("key\tescape"), Decide("pending-1", False))

    def test_caret_after_tab_and_standalone_mark_is_visible(self) -> None:
        for mark in ("\ufe0f", "\u20e3"):
            with self.subTest(mark=mark):
                source = "A" * 31 + "\t" + mark
                session = EditorSession(
                    EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", source, "rev1"),
                )
                session.handle_event("key\tend")
                self.assertEqual(session.cursor, len(source))
                self.assertIn("▏", session.view(40, 10, color=False))

    def test_standard_joined_emoji_are_single_edit_units(self) -> None:
        for emoji in ("🐈‍⬛", "🙂‍↔️"):
            with self.subTest(emoji=emoji):
                session = EditorSession(
                    EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", emoji, "rev1"),
                )
                session.handle_event("key\tend")
                session.handle_event("key\tbackspace")
                self.assertEqual(session.text, "")

    def test_selection_from_inside_joined_glyph_removes_whole_visible_selection(self) -> None:
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "🚀", "rev1"),
        )
        for character in ("👩", "\u200d"):
            session.handle_event(f"text\t{character}")
        session.handle_event("key\tshift_right")
        self.assertEqual(session.selection, (0, 3))
        session.handle_event("key\tdelete")
        self.assertEqual(session.text, "")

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
