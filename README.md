# Terminal Markdown Editor

An embeddable terminal Markdown editor for direct, user-led writing.

The editor owns the buffer, cursor, keyboard input, and presentation. The host
application owns document storage, assistant calls, and version control.

Licensed under the Apache License, Version 2.0.

The editor uses the independently installed `terminal-text-input` package
for Markdown, Ask and Review range input. Document edits preserve literal
Unicode and line endings.

Existing hosts can present the string returned by `EditorSession.view`.
A host can implement `present_editor_frame(frame, *, size, cursor)` to
place the hardware cursor. The cursor is a zero-based row and cell column,
or `None` when no field is focused. Return `True` after painting. Return
`False` if the size changed before painting so the editor can render again
for the current size.

Hosts that display joined emoji as one glyph can also implement
`editor_joins_emoji()` and return `True` to use the corresponding cell
coordinates.
