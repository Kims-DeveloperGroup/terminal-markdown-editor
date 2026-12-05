# Python module index

`terminal_markdown_editor` exports the embeddable editor session, borrowed
terminal protocol, host protocol, commands, and replies. Its editing state
owns text, offsets, selected sources, draft revisions, and advisory presentation.
Its display code manages the viewport and paints bounded editor frames with
terminal geometry provided by the host. The run loop borrows the host terminal and
dispatches only explicit user events. The embedding application retains
terminal streams, document storage, specialist execution, and version control.
The package has no runtime dependency on Story or a terminal frontend.
