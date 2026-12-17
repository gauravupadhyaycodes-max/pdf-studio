# PDF Studio

A lightweight desktop PDF viewer, annotator and lesson-recording tool built with Python, PySide6 and PyMuPDF.

## Features

**Reading**

- Open PDFs, including password-protected ones, or drag a PDF onto the window
- Page thumbnails, page jumping, zoom and fit width
- Text search with highlighted matches

**Annotating**

- Highlight, underline and strikeout text
- Sticky notes, freehand drawing, lines, arrows, circles, boxes and text boxes
- Color picker, pen thickness, eraser and undo for new annotations
- Save to an `_annotated.pdf` copy, leaving the original unchanged

**Whiteboard and text editor**

- Add blank whiteboard pages
- Write on a board with a text editor: fonts, colors, headings, lists, tables, images, find and replace, word count
- Long text continues onto extra pages and can be edited again

**Teaching and recording**

- Presentation mode, laser pointer, spotlight, screen curtain and fading pen
- Floating tool strip
- Lesson clock, with topic and mistake markers saved to a `_markers.txt` file
- Backup copy every 2 minutes while there are unsaved changes
- Export the current page as PNG

## Requirements

Python 3.10 or newer.

## Run from source

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

To open a file directly: `python main.py file.pdf`

## Build the desktop app (Windows)

```
pip install pyinstaller
python -m PyInstaller --noconfirm --windowed --name PDFStudio main.py
```

The app is created at `dist/PDFStudio/PDFStudio.exe`. Keep the whole `PDFStudio` folder together.

## Keyboard shortcuts

| Action                                | Shortcut                       |
| ------------------------------------- | ------------------------------ |
| Open / Save / Save As                 | Ctrl+O / Ctrl+S / Ctrl+Shift+S |
| Zoom in / out                         | Ctrl+= / Ctrl+-                |
| 100% / Fit width                      | Ctrl+0 / Ctrl+9                |
| Find, next, previous                  | Ctrl+F, F3, Shift+F3           |
| Undo                                  | Ctrl+Z                         |
| Hand, Highlight, Underline, Strikeout | H, I, U, S                     |
| Note, Draw, Box, Text, Eraser         | N, D, B, T, E                  |
| Line, Arrow, Circle                   | G, A, O                        |
| Laser, Fading pen, Spotlight, Curtain | L, F, Q, C                     |
| Curtain: reveal more / less           | . / ,                          |
| Thinner / thicker pen                 | [ / ]                          |
| New whiteboard / delete it            | W / Ctrl+Delete                |
| Write on board                        | Ctrl+E                         |
| Export page as PNG                    | Ctrl+Shift+E                   |
| Presentation mode / leave it          | F11 / Esc                      |
| Floating tools, Help                  | P, F1                          |
| Start clock, New topic, Mistake       | R, M, X                        |

## Limitations

- Scanned PDFs without a text layer can't be searched or text-highlighted, as there is no built-in OCR.
- Undo does not reverse text placed on a board.

## License

AGPL-3.0. See `LICENSE`.
