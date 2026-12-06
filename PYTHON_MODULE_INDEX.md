# Python module index

`terminal_markdown_editor` exports the embeddable session, terminal and host
protocols, commands, and replies. The session owns retained drafts, saved
revisions, selected sources, and advisory presentation. The installed
`terminal_text_input` package owns the literal buffer, selection, caret and
cell projection for the document, Ask and Review range fields. The editor
composes those fields into frames and supplies caret coordinates to a capable
borrowed terminal.

The embedding application owns terminal streams, document storage,
specialist execution, and version control. The package depends on neither a
specific terminal frontend nor Story.
