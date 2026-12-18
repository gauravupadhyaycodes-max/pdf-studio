"""Whiteboard text editor and lesson extras. Use: teach_extras.install(win)"""
import os
import time
import hashlib
import tempfile
import fitz
from PySide6.QtCore import Qt, QTimer, QSizeF, QRectF, QMarginsF, QByteArray, QBuffer, QIODevice, QObject, QEvent
from PySide6.QtGui import (QAction, QKeySequence, QPainter, QColor, QFont, QImage, QPdfWriter, QPageSize,
                           QTextCharFormat, QTextListFormat, QTextTableFormat, QTextImageFormat, QTextDocument,
                           QPalette, QAbstractTextDocumentLayout)
from PySide6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QToolBar, QTextEdit, QFontComboBox, QSpinBox,
                               QLabel, QColorDialog, QFileDialog, QInputDialog, QMessageBox, QDialogButtonBox)

PX = 96 / 72  # editor pixels per PDF point


class Editor(QDialog):
    def __init__(self, parent, width_pt, height_pt, html=""):
        super().__init__(parent)
        self.setWindowTitle("Board text editor")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(int(width_pt * PX) + 80, 700)
        self.text = QTextEdit()
        self.text.setStyleSheet("QTextEdit{background:white;color:black;}")
        self.text.setLineWrapMode(QTextEdit.FixedPixelWidth)
        self.text.setLineWrapColumnOrWidth(int(width_pt * PX))
        self.text.document().setDocumentMargin(48)
        self.text.document().setDefaultFont(QFont("Arial", 18))
        self.text.setHtml(html)
        self.text.setFontPointSize(18)

        layout = QVBoxLayout(self)
        bars = [QToolBar(), QToolBar(), QToolBar()]
        for bar in bars:
            layout.addWidget(bar)

        def act(bar, label, fn, key=None):
            a = QAction(label, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _=False: fn())
            bar.addAction(a)

        t = self.text
        font = QFontComboBox()
        font.textActivated.connect(lambda name: self.merge(lambda f: f.setFontFamilies([name])))
        bars[0].addWidget(font)
        size = QSpinBox()
        size.setRange(8, 96)
        size.setValue(18)
        size.valueChanged.connect(lambda v: self.merge(lambda f: f.setFontPointSize(v)))
        bars[0].addWidget(size)
        act(bars[0], "B", lambda: self.merge(lambda f: f.setFontWeight(
            QFont.Normal if t.fontWeight() > QFont.Normal else QFont.Bold)), "Ctrl+B")
        act(bars[0], "I", lambda: self.merge(lambda f: f.setFontItalic(not t.fontItalic())), "Ctrl+I")
        act(bars[0], "U", lambda: self.merge(lambda f: f.setFontUnderline(not t.fontUnderline())), "Ctrl+U")
        act(bars[0], "Strike", lambda: self.merge(
            lambda f: f.setFontStrikeOut(not t.currentCharFormat().fontStrikeOut())))
        act(bars[0], "Text color", lambda: self.color(False))
        act(bars[0], "Highlight", lambda: self.color(True))
        act(bars[0], "Clear format", self.clear_format)

        for label, flag, key in (("Left", Qt.AlignLeft, "Ctrl+L"), ("Center", Qt.AlignHCenter, "Ctrl+E"),
                                 ("Right", Qt.AlignRight, "Ctrl+R"), ("Justify", Qt.AlignJustify, "Ctrl+J")):
            act(bars[1], label, lambda f=flag: t.setAlignment(f), key)
        act(bars[1], "Title", lambda: self.heading(32))
        act(bars[1], "Heading", lambda: self.heading(24))
        act(bars[1], "Body", lambda: self.heading(18, False))
        act(bars[1], "• Bullets", lambda: t.textCursor().createList(QTextListFormat.ListDisc))
        act(bars[1], "1. Numbers", lambda: t.textCursor().createList(QTextListFormat.ListDecimal))
        act(bars[1], "Indent +", lambda: self.indent(1))
        act(bars[1], "Indent −", lambda: self.indent(-1))

        act(bars[2], "Undo", t.undo)
        act(bars[2], "Redo", t.redo)
        act(bars[2], "Table", self.table)
        act(bars[2], "Image", self.image)
        act(bars[2], "Line", lambda: t.textCursor().insertHtml("<hr>"))
        act(bars[2], "Date", lambda: t.insertPlainText(time.strftime("%d %B %Y")))
        act(bars[2], "Find / Replace", self.replace, "Ctrl+H")
        act(bars[2], "Open file", self.open_file)
        act(bars[2], "Save file", self.save_file, "Ctrl+S")

        layout.addWidget(t)
        self.count = QLabel()
        layout.addWidget(self.count)
        t.textChanged.connect(self.update_count)
        self.update_count()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Put on board")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        t.document().setModified(False)
        t.setFocus()

    def merge(self, change):
        f = QTextCharFormat()
        change(f)
        self.text.mergeCurrentCharFormat(f)
        self.text.setFocus()

    def color(self, background):
        c = QColorDialog.getColor(QColor("yellow" if background else "black"), self)
        if c.isValid():
            self.merge(lambda f: f.setBackground(c) if background else f.setForeground(c))

    def clear_format(self):
        f = QTextCharFormat()
        f.setFontPointSize(18)
        self.text.setCurrentCharFormat(f)

    def heading(self, size, bold=True):
        cur = self.text.textCursor()
        cur.select(cur.SelectionType.BlockUnderCursor)
        f = QTextCharFormat()
        f.setFontPointSize(size)
        f.setFontWeight(QFont.Bold if bold else QFont.Normal)
        cur.mergeCharFormat(f)
        self.text.mergeCurrentCharFormat(f)

    def indent(self, step):
        cur = self.text.textCursor()
        fmt = cur.blockFormat()
        fmt.setIndent(max(0, fmt.indent() + step))
        cur.setBlockFormat(fmt)

    def table(self):
        rows, ok = QInputDialog.getInt(self, "Table", "Rows:", 3, 1, 30)
        if not ok:
            return
        cols, ok = QInputDialog.getInt(self, "Table", "Columns:", 3, 1, 10)
        if ok:
            fmt = QTextTableFormat()
            fmt.setCellPadding(6)
            fmt.setCellSpacing(0)
            fmt.setBorderCollapse(True)
            self.text.textCursor().insertTable(rows, cols, fmt)

    def image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Image", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        img = QImage(path) if path else QImage()
        if img.isNull():
            return
        limit = self.text.lineWrapColumnOrWidth() - 110
        if img.width() > limit:
            img = img.scaledToWidth(limit, Qt.SmoothTransformation)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        fmt = QTextImageFormat()
        fmt.setName("data:image/png;base64," + bytes(data.toBase64()).decode())
        self.text.textCursor().insertImage(fmt)

    def replace(self):
        old, ok = QInputDialog.getText(self, "Replace", "Find:")
        if not ok or not old:
            return
        new, ok = QInputDialog.getText(self, "Replace", "Replace all with:")
        if not ok:
            return
        doc = self.text.document()
        group = self.text.textCursor()
        group.beginEditBlock()
        cur = doc.find(old)
        while not cur.isNull():
            cur.insertText(new)
            cur = doc.find(old, cur)
        group.endEditBlock()

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open", "", "Text (*.txt *.html *.md)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = f.read()
        except (OSError, UnicodeDecodeError) as e:
            QMessageBox.warning(self, "Open", str(e))
            return
        if path.endswith(".html"):
            self.text.setHtml(data)
        elif path.endswith(".md"):
            self.text.setMarkdown(data)
        else:
            self.text.setPlainText(data)

    def save_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save", "notes.html", "HTML (*.html);;Text (*.txt)")
        if path:
            data = self.text.toPlainText() if path.endswith(".txt") else self.text.toHtml()
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(data)
            except OSError as e:
                QMessageBox.warning(self, "Save", str(e))

    def update_count(self):
        s = self.text.toPlainText()
        self.count.setText(f"{len(s.split())} words, {len(s)} characters")

    def reject(self):
        if not self.text.document().isModified() or QMessageBox.question(
                self, "Discard", "Discard your changes?") == QMessageBox.Yes:
            super().reject()


def render_pdf(html, w_pt, h_pt):
    """Lay the text out into PDF pages the same size as the board."""
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    writer = QPdfWriter(buf)
    writer.setResolution(96)
    writer.setPageSize(QPageSize(QSizeF(w_pt, h_pt), QPageSize.Point, "", QPageSize.ExactMatch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(writer)
    doc.setDefaultFont(QFont("Arial", 18))
    doc.setDocumentMargin(48)
    doc.setHtml(html)
    w, h = w_pt * PX, h_pt * PX
    doc.setPageSize(QSizeF(w, h))
    painter = QPainter(writer)
    for i in range(doc.pageCount()):
        if i:
            writer.newPage()
        painter.save()
        painter.translate(0, -i * h)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.clip = QRectF(0, i * h, w, h)
        pal = QPalette()
        pal.setColor(QPalette.Text, QColor("black"))  # not the system (dark mode) text colour
        ctx.palette = pal
        painter.setClipRect(ctx.clip)
        doc.documentLayout().draw(painter, ctx)
        painter.restore()
    painter.end()
    buf.close()
    return fitz.open("pdf", bytes(data))


def has(doc, i, key):
    return doc.xref_get_key(doc[i].xref, key)[0] != "null"


def edit_board(win):
    doc = win.doc
    if not doc:
        return
    cur = win.viewer.current_page()
    while cur > 0 and has(doc, cur, "TeachCont"):
        cur -= 1
    is_board = has(doc, cur, "TeachBoard")
    size = doc[cur].rect
    html = ""
    if is_board and has(doc, cur, "TeachHTML"):
        ref = int(doc.xref_get_key(doc[cur].xref, "TeachHTML")[1].split()[0])
        html = doc.xref_stream(ref).decode("utf-8")
    dlg = Editor(win, size.width, size.height, html)
    if dlg.exec() != QDialog.Accepted:
        return
    html = dlg.text.toHtml()
    try:
        src = render_pdf(html, size.width, size.height)
        if not is_board:
            cur += 1
            doc.new_page(pno=cur if cur < len(doc) else -1, width=size.width, height=size.height)
        i, n = cur, 0
        # reuse this text's existing pages so drawings on them are kept
        while n < len(src) or (i < len(doc) and n and has(doc, i, "TeachCont")):
            if n and not (i < len(doc) and has(doc, i, "TeachCont")):
                doc.new_page(pno=i if i < len(doc) else -1, width=size.width, height=size.height)
                doc.xref_set_key(doc[i].xref, "TeachCont", "true")
            page = doc[i]
            doc.xref_set_key(page.xref, "TeachBoard", "true")
            for x in page.get_contents():
                doc.update_stream(x, b" ")
            if n < len(src):
                page.show_pdf_page(page.rect, src, n)
            i, n = i + 1, n + 1
        ref = doc.get_new_xref()
        doc.update_object(ref, "<<>>")
        doc.update_stream(ref, html.encode("utf-8"))
        doc.xref_set_key(doc[cur].xref, "TeachHTML", f"{ref} 0 R")
    except Exception as e:
        QMessageBox.critical(win, "Editor", f"Could not put text on the board:\n{e}")
    win.reload_pages(cur)


def export_png(win):
    if not win.doc:
        return
    n = win.viewer.current_page()
    path, _ = QFileDialog.getSaveFileName(win, "Export page", f"page_{n + 1}.png", "PNG (*.png)")
    if path:
        win.doc[n].get_pixmap(matrix=fitz.Matrix(3, 3)).save(path)


def backup_path(win):
    """Backups live in the system temp folder, never beside your PDF."""
    folder = os.path.join(tempfile.gettempdir(), "pdf_studio_backups")
    os.makedirs(folder, exist_ok=True)
    tag = hashlib.md5(os.path.abspath(win.path).encode("utf-8")).hexdigest()[:8]
    name = os.path.splitext(os.path.basename(win.path))[0]
    return os.path.join(folder, f"{name}_{tag}_backup.pdf")


def backup(win):
    if win.doc and win.path and win.dirty:
        try:
            path = backup_path(win)
            win.doc.save(path)
            win.statusBar().showMessage(f"Backup saved: {path}", 3000)
        except Exception as e:
            win.statusBar().showMessage(f"Backup failed: {e}")


def remove_backup(win):
    """Delete the backup on a normal exit. After a crash it stays, so you can recover your work."""
    if win.path:
        try:
            os.remove(backup_path(win))
        except OSError:
            pass


class DropOpen(QObject):
    """Open a PDF dragged onto the window."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.DragEnter, QEvent.Drop) and e.mimeData().hasUrls():
            path = e.mimeData().urls()[0].toLocalFile()
            if path.lower().endswith(".pdf"):
                e.acceptProposedAction()
                if e.type() == QEvent.Drop and self.win.confirm_discard():
                    self.win.open_pdf(path)
                return True
        return False


def install(win):
    for label, key, fn in (("Write on board (Ctrl+E)", "Ctrl+E", edit_board),
                           ("Export page PNG", "Ctrl+Shift+E", export_png)):
        a = QAction(label, win)
        a.setShortcut(QKeySequence(key))
        a.triggered.connect(lambda _=False, f=fn: f(win))
        win.tb3.addAction(a)
        win.addAction(a)

    clock = QLabel()
    clock.setFixedWidth(130)   # fixed width: a changing width re-lays out the window every second
    win.statusBar().addPermanentWidget(clock)

    def tick():
        if win.clock is not None:
            m, s = divmod(int(time.monotonic() - win.clock), 60)
            clock.setText(f"Lesson {m:02d}:{s:02d}")

    for interval, fn in ((1000, tick), (120000, lambda: backup(win))):
        timer = QTimer(win)
        timer.timeout.connect(fn)
        timer.start(interval)

    QApplication.instance().aboutToQuit.connect(lambda: remove_backup(win))

    win.setAcceptDrops(True)
    win.installEventFilter(DropOpen(win))
