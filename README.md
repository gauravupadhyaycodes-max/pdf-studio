# PDF Studio

A lightweight desktop PDF viewer and annotator built with Python, PySide6 and PyMuPDF.

## Features

- Open PDFs, including password-protected ones
- Page thumbnails, page jumping, zoom and fit width
- Text search with highlighted matches
- Highlight, underline and strikeout text
- Sticky notes, freehand drawing, boxes and text boxes
- Color picker, eraser and undo for new annotations
- Save, or Save As a new file

## Requirements

Python 3.10 or newer.

## Run from source

```
pip install -r requirements.txt
python main.py
```

To open a file directly: `python main.py file.pdf`

## Build the desktop app (Windows)

```

(.venv) D:\pdf_studio>python -m venv .venv       
(.venv) D:\pdf_studio>.venv\Scripts\activate     
(.venv) D:\pdf_studio>pip install pymupdf PySide6
(.venv) D:\pdf_studio>pip install pyside6 pymupdf pyinstaller
pip install pyinstaller
python -m PyInstaller --noconfirm --windowed --name PDFStudio main.py
pip install PySide6 PyMuPDF
python main.py
```

The app is created at `dist/PDFStudio/PDFStudio.exe`.

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Open | Ctrl+O |
| Save / Save As | Ctrl+S / Ctrl+Shift+S |
| Zoom in / out | Ctrl+= / Ctrl+- |
| 100% / Fit width | Ctrl+0 / Ctrl+9 |
| Find | Ctrl+F |
| Next / previous match | F3 / Shift+F3 |
| Undo | Ctrl+Z |

## Limitations

Scanned PDFs without a text layer can't be searched or text-highlighted, as there is no built-in OCR.

## License

AGPL-3.0. See `LICENSE`.
