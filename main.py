import sys
import os
import fitz  # PyMuPDF
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QSize, Signal
from PySide6.QtGui import (QImage, QPixmap, QAction, QKeySequence, QPainter, QColor,
                           QIcon, QPen, QPolygonF, QActionGroup)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QScrollArea, QWidget, QVBoxLayout, QFileDialog,
    QDockWidget, QListWidget, QListWidgetItem, QLineEdit, QSpinBox, QLabel,
    QInputDialog, QMessageBox, QColorDialog,
)

RECT_TOOLS = ("highlight", "underline", "strike", "rect", "text")


def pix_to_qpixmap(pix, dpr=1.0):
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


class PageWidget(QWidget):
    def __init__(self, viewer, index, width_pt, height_pt):
        super().__init__()
        self.viewer = viewer
        self.index = index
        self.w_pt = width_pt
        self.h_pt = height_pt
        self.zoom = 1.0
        self.pixmap = None
        self.hits = []
        self.drag_start = None
        self.drag_cur = None
        self.ink = []
        self.pan_origin = None
        self.apply_zoom(1.0)
        self.update_cursor()

    def update_cursor(self):
        if self.viewer.tool == "hand":
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.setCursor(Qt.CrossCursor)

    def apply_zoom(self, zoom):
        self.zoom = zoom
        self.setFixedSize(int(self.w_pt * zoom), int(self.h_pt * zoom))
        self.pixmap = None
        self.update()

    def render(self, doc, force=False):
        if self.pixmap is not None and not force:
            return
        dpr = self.devicePixelRatioF()
        m = fitz.Matrix(self.zoom * dpr, self.zoom * dpr)
        pix = doc[self.index].get_pixmap(matrix=m, alpha=False)
        self.pixmap = pix_to_qpixmap(pix, dpr)
        self.update()

    def release(self):
        self.pixmap = None

    # ---- mouse ----
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        tool = self.viewer.tool
        pos = e.position()
        if tool == "hand":
            self.pan_origin = (e.globalPosition().toPoint(),
                               self.viewer.horizontalScrollBar().value(),
                               self.viewer.verticalScrollBar().value())
            self.setCursor(Qt.ClosedHandCursor)
        elif tool in ("note", "erase"):
            z = self.zoom
            self.viewer.annotRequested.emit(tool, self.index, (pos.x() / z, pos.y() / z))
        elif tool in RECT_TOOLS:
            self.drag_start = pos
            self.drag_cur = pos
        elif tool == "ink":
            self.ink = [pos]

    def mouseMoveEvent(self, e):
        tool = self.viewer.tool
        pos = e.position()
        if tool == "hand" and self.pan_origin:
            gp, hx, vy = self.pan_origin
            d = e.globalPosition().toPoint() - gp
            self.viewer.horizontalScrollBar().setValue(hx - d.x())
            self.viewer.verticalScrollBar().setValue(vy - d.y())
        elif self.drag_start is not None:
            self.drag_cur = pos
            self.update()
        elif tool == "ink" and self.ink:
            self.ink.append(pos)
            self.update()

    def mouseReleaseEvent(self, e):
        tool = self.viewer.tool
        z = self.zoom
        if tool == "hand":
            self.pan_origin = None
            self.update_cursor()
        elif self.drag_start is not None and tool in RECT_TOOLS:
            r = QRectF(self.drag_start, self.drag_cur).normalized()
            self.drag_start = self.drag_cur = None
            self.update()
            if r.width() > 3 and r.height() > 3:
                self.viewer.annotRequested.emit(
                    tool, self.index, (r.left() / z, r.top() / z, r.right() / z, r.bottom() / z))
        elif tool == "ink" and self.ink:
            pts = [(p.x() / z, p.y() / z) for p in self.ink]
            self.ink = []
            self.update()
            if len(pts) > 1:
                self.viewer.annotRequested.emit("ink", self.index, pts)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("white"))
        if self.pixmap:
            p.drawPixmap(0, 0, self.pixmap)
        z = self.zoom
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 140, 0, 130))
        for r in self.hits:
            p.drawRect(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z))
        # live previews
        c = QColor(self.viewer.color)
        if self.drag_start is not None and self.drag_cur is not None:
            r = QRectF(self.drag_start, self.drag_cur).normalized()
            fill = QColor(c)
            fill.setAlpha(70)
            p.setBrush(fill)
            p.setPen(QPen(c, 1))
            p.drawRect(r)
        if len(self.ink) > 1:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(c, 2 * z, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF(self.ink))


class Viewer(QScrollArea):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    annotRequested = Signal(str, int, object)

    def __init__(self):
        super().__init__()
        self.doc = None
        self.pages = []
        self.zoom = 1.0
        self.tool = "hand"
        self.color = QColor(255, 220, 0)
        self.setWidgetResizable(True)
        self.container = QWidget()
        self.container.setObjectName("c")
        self.container.setStyleSheet("#c{background:#3b3b3b;}")
        self.vbox = QVBoxLayout(self.container)
        self.vbox.setContentsMargins(0, 12, 0, 12)
        self.vbox.setSpacing(12)
        self.setWidget(self.container)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.update_visible)
        self.verticalScrollBar().valueChanged.connect(lambda _: self.timer.start())

    def set_tool(self, tool):
        self.tool = tool
        for pw in self.pages:
            pw.update_cursor()

    def clear(self):
        while self.vbox.count():
            item = self.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.pages = []

    def load(self, doc):
        self.clear()
        self.doc = doc
        for i, page in enumerate(doc):
            pw = PageWidget(self, i, page.rect.width, page.rect.height)
            pw.apply_zoom(self.zoom)
            self.pages.append(pw)
            self.vbox.addWidget(pw, 0, Qt.AlignHCenter)
        self.vbox.addStretch(1)
        QTimer.singleShot(50, self.update_visible)

    def refresh_page(self, i):
        if 0 <= i < len(self.pages):
            self.pages[i].render(self.doc, force=True)

    def set_zoom(self, z):
        z = max(0.2, min(6.0, z))
        if not self.pages or abs(z - self.zoom) < 0.001:
            return
        vbar = self.verticalScrollBar()
        ratio = vbar.value() / max(1, self.container.height())
        self.zoom = z
        for pw in self.pages:
            pw.apply_zoom(z)
        self.zoomChanged.emit(z)

        def restore():
            vbar.setValue(int(ratio * self.container.height()))
            self.update_visible()
        QTimer.singleShot(40, restore)

    def fit_width(self):
        if not self.pages:
            return
        widest = max(pw.w_pt for pw in self.pages)
        self.set_zoom((self.viewport().width() - 40) / widest)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1))
            e.accept()
        else:
            super().wheelEvent(e)

    def goto_page(self, i):
        if 0 <= i < len(self.pages):
            self.verticalScrollBar().setValue(self.pages[i].y() - 12)

    def goto_rect(self, i, rect):
        if 0 <= i < len(self.pages):
            # make sure layout is current before reading positions
            self.container.layout().activate()
            y = self.pages[i].y() + int(rect.y0 * self.zoom) - self.viewport().height() // 3
            self.verticalScrollBar().setValue(max(0, y))
            self.update_visible()

    def set_hits(self, per_page):
        for pw in self.pages:
            pw.hits = per_page.get(pw.index, [])
            pw.update()

    def current_page(self):
        top = self.verticalScrollBar().value() + 60
        for pw in self.pages:
            if pw.y() + pw.height() > top:
                return pw.index
        return max(0, len(self.pages) - 1)

    def update_visible(self):
        if not self.pages:
            return
        top = self.verticalScrollBar().value()
        h = self.viewport().height()
        lo, hi = top - h, top + 2 * h
        for pw in self.pages:
            if pw.y() + pw.height() >= lo and pw.y() <= hi:
                pw.render(self.doc)
            else:
                pw.release()
        self.pageChanged.emit(self.current_page())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.timer.start()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1300, 900)
        self.doc = None
        self.path = None
        self.dirty = False
        self.undo_stack = []
        self.hits = []
        self.hit_pos = -1
        self.last_query = ""
        self.update_title()

        self.viewer = Viewer()
        self.setCentralWidget(self.viewer)

        self.thumbs = QListWidget()
        self.thumbs.setIconSize(QSize(120, 160))
        self.thumbs.setSpacing(6)
        self.thumbs.currentRowChanged.connect(self.viewer.goto_page)
        dock = QDockWidget("Pages", self)
        dock.setWidget(self.thumbs)
        dock.setMinimumWidth(170)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.thumb_timer = QTimer(self)
        self.thumb_timer.timeout.connect(self.next_thumb)
        self.thumb_i = 0

        self.build_toolbars()
        self.viewer.pageChanged.connect(self.on_page_changed)
        self.viewer.zoomChanged.connect(lambda z: self.zoom_label.setText(f"{int(z * 100)}%"))
        self.viewer.annotRequested.connect(self.on_annot)
        self.statusBar().showMessage("Open a PDF with Ctrl+O")

    # ---------- UI ----------
    def build_toolbars(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)

        def act(bar, text, shortcut, fn):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(fn)
            bar.addAction(a)
            return a

        act(tb, "Open", "Ctrl+O", self.open_dialog)
        act(tb, "Save", "Ctrl+S", self.save)
        act(tb, "Save As", "Ctrl+Shift+S", self.save_as)
        tb.addSeparator()
        act(tb, "Zoom −", "Ctrl+-", lambda: self.viewer.set_zoom(self.viewer.zoom / 1.2))
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(50)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        tb.addWidget(self.zoom_label)
        act(tb, "Zoom +", "Ctrl+=", lambda: self.viewer.set_zoom(self.viewer.zoom * 1.2))
        act(tb, "100%", "Ctrl+0", lambda: self.viewer.set_zoom(1.0))
        act(tb, "Fit width", "Ctrl+9", self.viewer.fit_width)
        tb.addSeparator()
        tb.addWidget(QLabel(" Page "))
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.valueChanged.connect(lambda v: self.viewer.goto_page(v - 1))
        tb.addWidget(self.page_spin)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)

        self.addToolBarBreak()
        tb2 = self.addToolBar("Search")
        tb2.setMovable(False)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search (Enter = next, F3 / Shift+F3)")
        self.search_box.setFixedWidth(300)
        self.search_box.returnPressed.connect(lambda: self.run_search(1))
        self.search_box.textChanged.connect(self.on_search_text)
        tb2.addWidget(self.search_box)
        act(tb2, "Find", "Ctrl+F", lambda: (self.search_box.setFocus(), self.search_box.selectAll()))
        act(tb2, "Prev", "Shift+F3", lambda: self.run_search(-1))
        act(tb2, "Next", "F3", lambda: self.run_search(1))
        self.match_label = QLabel("  ")
        self.match_label.setMinimumWidth(120)
        tb2.addWidget(self.match_label)

        tb2.addSeparator()
        tb2.addWidget(QLabel(" Tools: "))
        group = QActionGroup(self)
        group.setExclusive(True)
        tools = [("✋ Hand", "hand"), ("Highlight", "highlight"), ("Underline", "underline"),
                 ("Strikeout", "strike"), ("Note", "note"), ("Draw", "ink"),
                 ("Box", "rect"), ("Text", "text"), ("Eraser", "erase")]
        for label, key in tools:
            a = QAction(label, self)
            a.setCheckable(True)
            a.setChecked(key == "hand")
            a.triggered.connect(lambda checked, k=key: self.set_tool(k))
            group.addAction(a)
            tb2.addAction(a)
        tb2.addSeparator()
        act(tb2, "Color…", None, self.pick_color)
        act(tb2, "Undo", "Ctrl+Z", self.undo)

    def set_tool(self, key):
        self.viewer.set_tool(key)
        defaults = {"highlight": QColor(255, 220, 0), "underline": QColor(0, 150, 0),
                    "strike": QColor(220, 0, 0), "ink": QColor(220, 0, 0),
                    "rect": QColor(220, 0, 0), "text": QColor(0, 0, 0),
                    "note": QColor(255, 220, 0)}
        if key in defaults:
            self.viewer.color = defaults[key]
        names = {"hand": "Hand: drag to scroll", "highlight": "Highlight: drag over text",
                 "underline": "Underline: drag over text", "strike": "Strikeout: drag over text",
                 "note": "Note: click where you want a sticky note",
                 "ink": "Draw: hold mouse and draw", "rect": "Box: drag a rectangle",
                 "text": "Text: drag a box, then type", "erase": "Eraser: click an annotation to delete it"}
        self.statusBar().showMessage(names.get(key, ""))

    def pick_color(self):
        c = QColorDialog.getColor(self.viewer.color, self, "Pick color")
        if c.isValid():
            self.viewer.color = c

    def rgb(self):
        c = self.viewer.color
        return (c.red() / 255, c.green() / 255, c.blue() / 255)

    def update_title(self):
        name = os.path.basename(self.path) if self.path else "no file"
        self.setWindowTitle(f"PDF Studio — {name}{' *' if self.dirty else ''}")

    # ---------- file ----------
    def open_dialog(self):
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF files (*.pdf)")
        if path:
            self.open_pdf(path)

    def open_pdf(self, path, goto=0):
        try:
            doc = fitz.open(path)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Could not open file:\n{e}")
            return
        if doc.needs_pass:
            pw, ok = QInputDialog.getText(self, "Password", "This PDF is protected:", QLineEdit.Password)
            if not ok or not doc.authenticate(pw):
                QMessageBox.warning(self, "Password", "Wrong password.")
                return
        self.doc = doc
        self.path = path
        self.dirty = False
        self.undo_stack = []
        self.hits, self.hit_pos, self.last_query = [], -1, ""
        self.match_label.setText("  ")
        self.viewer.load(doc)
        self.page_spin.setMaximum(len(doc))
        self.page_total.setText(f" / {len(doc)} ")
        self.start_thumbs()
        self.update_title()
        msg = f"{len(doc)} pages"
        sample = range(min(len(doc), 25))
        if not any(doc[i].get_text("text").strip() for i in sample):
            msg += "  |  WARNING: no selectable text found (scanned PDF?). Search and text highlighting need OCR."
        self.statusBar().showMessage(msg)
        if goto:
            QTimer.singleShot(200, lambda: self.viewer.goto_page(goto))

    def save(self):
        if not self.doc:
            return
        try:
            self.doc.saveIncr()
            self.dirty = False
            self.update_title()
            self.statusBar().showMessage("Saved")
        except Exception:
            self.save_as()

    def save_as(self):
        if not self.doc:
            return
        base = os.path.splitext(self.path or "document.pdf")[0] + "_annotated.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Save As", base, "PDF files (*.pdf)")
        if not path:
            return
        if os.path.abspath(path) == os.path.abspath(self.path or ""):
            self.save()
            return
        try:
            page = self.viewer.current_page()
            self.doc.save(path, garbage=3, deflate=True)
            self.dirty = False
            self.open_pdf(path, goto=page)
            self.statusBar().showMessage(f"Saved to {path}")
        except Exception as e:
            QMessageBox.critical(self, "Save failed", str(e))

    def confirm_discard(self):
        if not (self.doc and self.dirty):
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save changes before continuing?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            self.save()
            return not self.dirty
        return r == QMessageBox.Discard

    def closeEvent(self, e):
        if self.confirm_discard():
            e.accept()
        else:
            e.ignore()

    # ---------- annotations ----------
    def on_annot(self, tool, pno, data):
        if not self.doc:
            return
        page = self.doc[pno]
        annot = None
        try:
            if tool in ("highlight", "underline", "strike"):
                rect = fitz.Rect(*data)
                quads = []
                for w in page.get_text("words"):
                    cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                    if rect.contains(fitz.Point(cx, cy)):
                        quads.append(fitz.Rect(w[:4]).quad)
                if not quads:
                    self.statusBar().showMessage("No text under that selection (drag over words).")
                    return
                if tool == "highlight":
                    annot = page.add_highlight_annot(quads=quads)
                elif tool == "underline":
                    annot = page.add_underline_annot(quads=quads)
                else:
                    annot = page.add_strikeout_annot(quads=quads)
                annot.set_colors(stroke=self.rgb())
                annot.update()
            elif tool == "note":
                text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note text:")
                if not ok or not text.strip():
                    return
                annot = page.add_text_annot(fitz.Point(*data), text)
                annot.set_colors(stroke=self.rgb())
                annot.update()
            elif tool == "ink":
                annot = page.add_ink_annot([data])
                annot.set_colors(stroke=self.rgb())
                annot.set_border(width=2)
                annot.update()
            elif tool == "rect":
                annot = page.add_rect_annot(fitz.Rect(*data))
                annot.set_colors(stroke=self.rgb())
                annot.set_border(width=1.5)
                annot.update()
            elif tool == "text":
                text, ok = QInputDialog.getMultiLineText(self, "Text box", "Text:")
                if not ok or not text.strip():
                    return
                annot = page.add_freetext_annot(fitz.Rect(*data), text, fontsize=12,
                                                fontname="helv", text_color=self.rgb())
            elif tool == "erase":
                pt = fitz.Point(*data)
                target = None
                for a in page.annots() or []:
                    if a.rect.contains(pt):
                        target = a
                if target is None:
                    self.statusBar().showMessage("No annotation there.")
                    return
                page.delete_annot(target)
                self.mark_changed(pno)
                self.statusBar().showMessage("Annotation deleted")
                return
        except Exception as e:
            self.statusBar().showMessage(f"Annotation failed: {e}")
            return
        if annot is not None:
            self.undo_stack.append((pno, annot.xref))
            self.mark_changed(pno)

    def mark_changed(self, pno):
        self.dirty = True
        self.update_title()
        self.viewer.refresh_page(pno)

    def undo(self):
        while self.undo_stack:
            pno, xref = self.undo_stack.pop()
            page = self.doc[pno]
            for a in page.annots() or []:
                if a.xref == xref:
                    page.delete_annot(a)
                    self.mark_changed(pno)
                    self.statusBar().showMessage("Undone")
                    return
        self.statusBar().showMessage("Nothing to undo")

    # ---------- thumbnails ----------
    def start_thumbs(self):
        self.thumb_timer.stop()
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        for i in range(len(self.doc)):
            self.thumbs.addItem(QListWidgetItem(str(i + 1)))
        self.thumbs.blockSignals(False)
        self.thumb_i = 0
        self.thumb_timer.start(5)

    def next_thumb(self):
        if not self.doc or self.thumb_i >= len(self.doc):
            self.thumb_timer.stop()
            return
        page = self.doc[self.thumb_i]
        s = 120 / page.rect.width
        pix = page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
        self.thumbs.item(self.thumb_i).setIcon(QIcon(pix_to_qpixmap(pix)))
        self.thumb_i += 1

    def on_page_changed(self, i):
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(i + 1)
        self.page_spin.blockSignals(False)
        self.thumbs.blockSignals(True)
        self.thumbs.setCurrentRow(i)
        self.thumbs.blockSignals(False)

    # ---------- search ----------
    def on_search_text(self, text):
        if not text.strip():
            self.last_query = ""
            self.hits, self.hit_pos = [], -1
            self.viewer.set_hits({})
            self.match_label.setText("  ")

    def run_search(self, step=1):
        q = self.search_box.text().strip()
        if not self.doc:
            self.statusBar().showMessage("Open a PDF first")
            return
        if not q:
            return
        if q != self.last_query:
            self.last_query = q
            self.hits, per_page = [], {}
            n = len(self.doc)
            for i in range(n):
                if i % 15 == 0:
                    self.match_label.setText(f"  searching {i}/{n}…")
                    QApplication.processEvents()
                rects = self.doc[i].search_for(q)
                if rects:
                    per_page[i] = rects
                    self.hits += [(i, r) for r in rects]
            self.viewer.set_hits(per_page)
            self.hit_pos = -1 if step > 0 else 0
        if not self.hits:
            self.match_label.setText("  0 matches")
            self.statusBar().showMessage(f"No matches for '{q}'")
            return
        self.hit_pos = (self.hit_pos + step) % len(self.hits)
        page, rect = self.hits[self.hit_pos]
        self.viewer.goto_rect(page, rect)
        self.match_label.setText(f"  {self.hit_pos + 1} of {len(self.hits)}")
        self.statusBar().showMessage(f"Match {self.hit_pos + 1} of {len(self.hits)} (page {page + 1})")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    if len(sys.argv) > 1:
        win.open_pdf(sys.argv[1])
    sys.exit(app.exec())