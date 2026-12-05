import unittest
from unittest.mock import Mock

from terminal_markdown_editor import EditorDocument, EditorSession, SourceScope, run_editor


class CompactSourcePickerTests(unittest.TestCase):
    def test_long_common_prefixes_show_exact_focused_path_and_scope(self) -> None:
        directory = "references/long-common-prefix/rules-and-research/"
        west = SourceScope(directory + "additional-chronology-details-west.doc.md", 2, 8)
        east = SourceScope(directory + "additional-chronology-details-east.doc.md", 13, 20)
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "Draft", "rev1"),
            sources=(west, east),
        )

        session.handle_event("key\tf6")
        self.assert_source_frame(session.view(38, 18, color=False), west)
        session.handle_event("text\t ")
        session.handle_event("key\tdown")
        self.assert_source_frame(session.view(38, 18, color=False), east)
        session.handle_event("text\t ")
        session.handle_event("key\tenter")

        self.assertEqual(session.selected_sources, (west, east))

    def test_short_terminal_requires_resize_before_source_selection(self) -> None:
        source = SourceScope("references/outline.md", 2, 8)
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "Draft", "rev1"),
            sources=(source,),
        )
        terminal = Mock()
        terminal.terminal_size.return_value = (38, 8)
        terminal.color_enabled.return_value = False
        terminal.read_event.side_effect = ("key\tf6", "text\t ", "key\tenter", "key\tescape", None)
        host = Mock()

        self.assertIs(run_editor(terminal, session, host), session)

        frames = [call.args[0] for call in terminal.present.call_args_list]
        self.assertTrue(any("Resize to choose sources" in frame for frame in frames))
        self.assertEqual(session.selected_sources, ())
        host.handle.assert_not_called()
        terminal.close_view.assert_called_once_with()

    def test_does_not_confirm_a_choice_after_geometry_changes_during_read(self) -> None:
        source = SourceScope("references/outline.md", 2, 8)
        session = EditorSession(
            EditorDocument("manuscript/chapter.md", "Chapter", "manuscript", "Draft", "rev1"),
            sources=(source,),
        )
        terminal = Mock()
        terminal.terminal_size.return_value = (38, 18)
        terminal.color_enabled.return_value = False
        keys = iter(("key\tf6", "text\t ", "key\tenter", "key\tescape", None))

        def read_event() -> str | None:
            event = next(keys)
            if event == "key\tenter":
                terminal.terminal_size.return_value = (38, 8)
            return event

        terminal.read_event.side_effect = read_event
        host = Mock()
        self.assertIs(run_editor(terminal, session, host), session)

        frames = [call.args[0] for call in terminal.present.call_args_list]
        self.assertTrue(any("Saved lines 2–8" in frame for frame in frames))
        self.assertTrue(any("Resize to choose sources" in frame for frame in frames))
        self.assertEqual(session.selected_sources, ())
        host.handle.assert_not_called()

    def assert_source_frame(self, frame: str, source: SourceScope) -> None:
        self.assertIn("…chronology-details-west.doc.md", frame)
        self.assertIn("…chronology-details-east.doc.md", frame)
        scope = f"Saved lines {source.start_line}–{source.end_line}"
        self.assertIn(scope, frame)
        self.assertIn("Esc cancel", frame)
        detail = frame.split(scope, 1)[1].split("Space mark", 1)[0]
        self.assertIn(source.path, "".join(detail.splitlines()))
        self.assertNotIn("\x1b", frame)
