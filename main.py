import sys
import os
import time
import fitz  # PyMuPDF
import teach_extras                 # below "import fitz"
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QSize, Signal
from PySide6.QtGui import (QImage, QPixmap, QAction, QKeySequence, QPainter, QColor,
                           QIcon, QPen, QPolygonF, QActionGroup, QCursor, QPainterPath)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QScrollArea, QWidget, QVBoxLayout, QFileDialog,
    QDockWidget, QListWidget, QListWidgetItem, QLineEdit, QSpinBox, QLabel,
    QInputDialog, QMessageBox, QColorDialog, QDialog, QTextBrowser, QToolBar, QToolTip, QToolButton,
)

RECT_TOOLS = ("highlight", "underline", "strike", "rect", "text")


SHAPE_TOOLS = ("line", "arrow", "ellipse")
FADE_SHAPE_TOOLS = ("fade_line", "fade_rect", "fade_ellipse")
COPY_TOOLS = ("copy_text", "copy_image")
AUTO_HIDE_ON_TOOL = True   # hide the toolbars again as soon as you pick a tool (set False to keep them open)
FADE_MS = 3000          # how long fading pen / shapes stay on screen
FADE_TEXT_MS = 5000     # how long temporary text stays (a bit longer so it can be read)
FADE_TEXT_SIZE = 22     # temporary text size (in PDF points)

HELP_ROWS = [
    ("Drawing and marking", None, None),
    ("Hand", "H", "Drag the page to scroll."),
    ("Highlight / Underline / Strikeout", "I / U / S", "Drag across words in the PDF. Needs selectable text, not a scan."),
    ("Draw", "D", "Hold the mouse button and write freehand."),
    ("Fading pen", "F", "Draw to circle something. It vanishes after 3 seconds and is never saved."),
    ("Fade Line / Box / Circle", "Shift+G / Shift+B / Shift+O", "Drag to draw a shape that vanishes after 3 seconds and is never saved."),
    ("Fade Text", "Shift+T", "Click where you want text, type it, and it appears for 5 seconds then vanishes. Never saved."),
    ("Copy Text / Copy Image", "Y / Shift+Y", "Drag over words to copy the text, or over any area to copy a picture. Then paste into another app."),
    ("Line / Arrow / Circle", "G / A / O", "Drag from the start point to the end point. Arrows point at the end."),
    ("Box", "B", "Drag to draw a rectangle."),
    ("Text", "T", "Drag a box, then type."),
    ("Note", "N", "Click to add a note. Hover over its icon to read it. With Note selected, click the icon to read or edit it."),
    ("Eraser", "E", "Click a saved mark to delete it."),
    ("Erase Word", "Shift+E", "Click one word inside a highlight, underline or strikeout to remove only that word's mark. The rest stays."),
    ("Color / Thickness", "Color button, [ ]", "Each tool remembers its color. [ is thinner, ] is thicker."),
    ("Undo", "Ctrl+Z", "Removes the last mark."),
    ("Directing attention", None, None),
    ("Laser pointer", "L", "Move the mouse to point. Nothing is saved."),
    ("Spotlight", "Q", "Darkens the screen except around the mouse. Press Q again to stop."),
    ("Screen curtain", "C", "Hides the page. Press . to reveal more, , to reveal less, C to remove."),
    ("Pages and recording", None, None),
    ("Whiteboard", "W", "Adds a blank page after the current one."),
    ("Delete whiteboard", "Ctrl+Delete", "Deletes the current page, only if you added it with W. Cannot be undone."),
    ("Show / hide toolbars", "F2 or the ☰ button", "Toolbars start hidden so the page stays clean. Picking a tool hides them again. All shortcuts work while they are hidden."),
    ("Pages sidebar", "F4", "Shows or hides the page thumbnails on the left."),
    ("Presentation mode", "F11 / Esc", "Full screen with menus hidden."),
    ("Floating tools", "P", "Shows or hides a small tool strip on screen. It appears in your recording."),
    ("Start clock", "R", "Press when you start recording."),
    ("New topic / Mistake", "M / X", "Writes the time and page to a _markers.txt file beside the PDF."),
    ("Save", "Ctrl+S", "Saves to a copy ending in _annotated.pdf. The original is not changed."),
]


class Overlay(QWidget):
    """Spotlight and curtain drawn over the page; mouse clicks pass through."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.spot = False
        self.curtain = False
        self.reveal = 0.2
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.hide()

    def refresh(self):
        self.setGeometry(self.parentWidget().rect())
        on = self.spot or self.curtain
        self.setVisible(on)
        self.raise_()
        self.timer.start(30) if on else self.timer.stop()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.spot:
            path = QPainterPath()
            path.addRect(QRectF(self.rect()))
            path.addEllipse(QPointF(self.mapFromGlobal(QCursor.pos())), 130, 130)
            p.fillPath(path, QColor(0, 0, 0, 190))
        if self.curtain:
            y = int(self.height() * self.reveal)
            p.fillRect(0, y, self.width(), self.height() - y, QColor(35, 45, 60))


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
        self.laser = None
        self.fading = []
        self.setMouseTracking(True)
        self.apply_zoom(1.0)
        self.update_cursor()

    def update_cursor(self):
        self.laser = None
        self.update()
        if self.viewer.tool == "laser":
            self.setCursor(Qt.BlankCursor)
        elif self.viewer.tool == "hand":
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
        elif tool == "fade_text":
            QTimer.singleShot(0, lambda p=pos: self.add_fade_text(p))
        elif tool in ("note", "erase", "erase_word"):
            z = self.zoom
            self.viewer.annotRequested.emit(tool, self.index, (pos.x() / z, pos.y() / z))
        elif tool in RECT_TOOLS + SHAPE_TOOLS + FADE_SHAPE_TOOLS + COPY_TOOLS:
            self.drag_start = pos
            self.drag_cur = pos
        elif tool in ("ink", "fade"):
            self.ink = [pos]

    def mouseMoveEvent(self, e):
        tool = self.viewer.tool
        pos = e.position()
        # show a sticky note's text while the mouse is over its icon
        if not e.buttons() and self.viewer.doc:
            page = self.viewer.doc[self.index]
            pt = fitz.Point(pos.x() / self.zoom, pos.y() / self.zoom)
            text = "\n\n".join(a.info["content"] for a in page.annots() or []
                               if a.type[0] == fitz.PDF_ANNOT_TEXT and a.rect.contains(pt))
            if text:
                QToolTip.showText(e.globalPosition().toPoint(), text, self)
            else:
                QToolTip.hideText()
        if tool == "laser":
            self.laser = pos
            self.update()
        elif tool == "hand" and self.pan_origin:
            gp, hx, vy = self.pan_origin
            d = e.globalPosition().toPoint() - gp
            self.viewer.horizontalScrollBar().setValue(hx - d.x())
            self.viewer.verticalScrollBar().setValue(vy - d.y())
        elif self.drag_start is not None:
            self.drag_cur = pos
            self.update()
        elif tool in ("ink", "fade") and self.ink:
            self.ink.append(pos)
            self.update()

    def add_fading(self, item, ms=FADE_MS):
        """Show a temporary mark, then remove exactly that mark after ms milliseconds."""
        self.fading.append(item)
        self.update()
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.drop_fade(item))
        timer.start(ms)

    def add_fade_text(self, pos):
        text, ok = QInputDialog.getMultiLineText(self, "Temporary text", "Text (vanishes after a few seconds):")
        if ok and text.strip():
            z = self.zoom
            self.add_fading(("fade_text", (QPointF(pos.x() / z, pos.y() / z), text)), FADE_TEXT_MS)

    def mouseReleaseEvent(self, e):
        tool = self.viewer.tool
        z = self.zoom
        if tool == "hand":
            self.pan_origin = None
            self.update_cursor()
        elif self.drag_start is not None and tool in SHAPE_TOOLS:
            a, b = self.drag_start, self.drag_cur
            self.drag_start = self.drag_cur = None
            self.update()
            if (b - a).manhattanLength() > 5:
                self.viewer.annotRequested.emit(tool, self.index, (a.x() / z, a.y() / z, b.x() / z, b.y() / z))
        elif self.drag_start is not None and tool in RECT_TOOLS + COPY_TOOLS:
            r = QRectF(self.drag_start, self.drag_cur).normalized()
            self.drag_start = self.drag_cur = None
            self.update()
            if r.width() > 3 and r.height() > 3:
                self.viewer.annotRequested.emit(
                    tool, self.index, (r.left() / z, r.top() / z, r.right() / z, r.bottom() / z))
        elif self.drag_start is not None and tool in FADE_SHAPE_TOOLS:
            a, b = self.drag_start, self.drag_cur
            self.drag_start = self.drag_cur = None
            self.update()
            if (b - a).manhattanLength() > 5:
                pt_a = QPointF(a.x() / z, a.y() / z)
                pt_b = QPointF(b.x() / z, b.y() / z)
                self.add_fading((tool, (pt_a, pt_b)))
        elif tool == "ink" and self.ink:
            pts = [(p.x() / z, p.y() / z) for p in self.ink]
            self.ink = []
            self.update()
            if len(pts) > 1:
                self.viewer.annotRequested.emit("ink", self.index, pts)
        elif tool == "fade" and self.ink:
            stroke = ("ink", [QPointF(p.x() / z, p.y() / z) for p in self.ink])
            self.ink = []
            self.add_fading(stroke)

    def drop_fade(self, item):
        for i, it in enumerate(self.fading):
            if it is item:
                del self.fading[i]
                self.update()
                break

    def leaveEvent(self, e):
        self.laser = None
        self.update()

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
            tool = self.viewer.tool
            is_fade = tool in FADE_SHAPE_TOOLS
            if is_fade:
                c = QColor(self.viewer.fade_color)
            fill = QColor(c)
            fill.setAlpha(70)
            p.setBrush(fill)
            p.setPen(QPen(c, 1))
            if tool in ("line", "arrow", "fade_line"):
                p.setPen(QPen(c, self.viewer.pen_width * z))
                p.drawLine(self.drag_start, self.drag_cur)
            elif tool in ("ellipse", "fade_ellipse"):
                if is_fade:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(c, self.viewer.pen_width * z))
                p.drawEllipse(r)
            else:
                if is_fade:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(c, self.viewer.pen_width * z))
                p.drawRect(r)
        if len(self.ink) > 1:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(c, self.viewer.pen_width * z, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF(self.ink))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self.viewer.fade_color, self.viewer.pen_width * z, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for kind, data in self.fading:
            if kind == "ink":
                p.drawPolyline(QPolygonF([q * z for q in data]))
            elif kind == "fade_line":
                p.drawLine(data[0] * z, data[1] * z)
            elif kind == "fade_rect":
                p.drawRect(QRectF(data[0] * z, data[1] * z).normalized())
            elif kind == "fade_ellipse":
                p.drawEllipse(QRectF(data[0] * z, data[1] * z).normalized())
            elif kind == "fade_text":
                f = p.font()
                f.setPixelSize(max(8, int(FADE_TEXT_SIZE * z)))
                p.setFont(f)
                fm = p.fontMetrics()
                origin = data[0] * z
                for n, line in enumerate(data[1].split("\n")):
                    p.drawText(QPointF(origin.x(), origin.y() + fm.ascent() + n * fm.lineSpacing()), line)
        if self.laser is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 0, 0, 80))
            p.drawEllipse(self.laser, 14, 14)
            p.setBrush(QColor(255, 0, 0, 230))
            p.drawEllipse(self.laser, 6, 6)


class Viewer(QScrollArea):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    annotRequested = Signal(str, int, object)
    resized = Signal()

    def __init__(self):
        super().__init__()
        self.doc = None
        self.pages = []
        self.zoom = 1.0
        self.tool = "hand"
        self.color = QColor(255, 220, 0)
        self.pen_width = 2
        self.fade_color = QColor(255, 80, 0)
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
        self.resized.emit()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1300, 900)
        self.doc = None
        self.path = None
        self.saved_copy = None
        self.clock = None
        self.colors = {k: QColor(*v) for k, v in {
            "highlight": (255, 220, 0), "underline": (0, 150, 0), "strike": (220, 0, 0),
            "ink": (220, 0, 0), "rect": (220, 0, 0), "text": (0, 0, 0),
            "note": (255, 220, 0), "fade": (255, 80, 0), "line": (0, 70, 200),
            "arrow": (220, 0, 0), "ellipse": (220, 0, 0),
            "fade_line": (255, 80, 0), "fade_rect": (255, 80, 0), "fade_ellipse": (255, 80, 0),
            "copy_text": (0, 120, 255), "copy_image": (0, 120, 255), "fade_text": (255, 80, 0)}.items()}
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
        self.dock = dock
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
            self.addAction(a)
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
        pages_act = self.dock.toggleViewAction()   # stays in sync even if you close it with the X
        pages_act.setText("Pages (F4)")
        pages_act.setShortcut(QKeySequence("F4"))
        tb.addAction(pages_act)
        self.addAction(pages_act)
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

        # view aids share the search row
        aids = self.addToolBar("Aids")
        aids.setMovable(False)
        act(aids, "Thinner ([)", "[", lambda: self.change_width(-1))
        act(aids, "Thicker (])", "]", lambda: self.change_width(1))
        act(aids, "Spotlight (Q)", "Q", lambda: self.toggle_overlay("spot"))
        act(aids, "Curtain (C)", "C", lambda: self.toggle_overlay("curtain"))
        act(aids, "Floating tools (P)", "P", lambda: self.palette_bar.setVisible(not self.palette_bar.isVisible()))
        act(aids, "Help (F1)", "F1", self.show_help)

        # marking tools on their own row, temporary + copy tools on the next
        self.addToolBarBreak()
        tools_bar = self.addToolBar("Mark")
        tools_bar.setMovable(False)
        tools_bar.addWidget(QLabel(" Tools: "))
        self.addToolBarBreak()
        temp_bar = self.addToolBar("Temporary and copy")
        temp_bar.setMovable(False)
        temp_bar.addWidget(QLabel(" Temporary / copy: "))
        group = QActionGroup(self)
        group.setExclusive(True)
        mark_tools = [("✋ Hand", "hand"), ("Highlight", "highlight"), ("Underline", "underline"),
                      ("Strikeout", "strike"), ("Note", "note"), ("Draw", "ink"),
                      ("Box", "rect"), ("Text", "text"), ("Line", "line"), ("Arrow", "arrow"),
                      ("Circle", "ellipse"), ("Eraser", "erase"), ("Erase Word", "erase_word")]
        temp_tools = [("Laser", "laser"), ("Fading pen", "fade"),
                      ("Fade Line", "fade_line"), ("Fade Box", "fade_rect"), ("Fade Circle", "fade_ellipse"),
                      ("Fade Text", "fade_text"),
                      ("Copy Text", "copy_text"), ("Copy Image", "copy_image")]
        shortcuts = {"hand": "H", "highlight": "I", "underline": "U", "strike": "S",
                     "note": "N", "ink": "D", "rect": "B", "text": "T", "erase": "E",
                     "laser": "L", "fade": "F", "line": "G", "arrow": "A", "ellipse": "O",
                     "fade_line": "Shift+G", "fade_rect": "Shift+B", "fade_ellipse": "Shift+O",
                     "fade_text": "Shift+T",
                     "copy_text": "Y", "copy_image": "Shift+Y",
                     "erase_word": "Shift+E"}
        for bar, items in ((tools_bar, mark_tools), (temp_bar, temp_tools)):
            for label, key in items:
                a = QAction(label, self)
                a.setCheckable(True)
                a.setChecked(key == "hand")
                a.triggered.connect(lambda checked, k=key: self.set_tool(k))
                group.addAction(a)
                bar.addAction(a)
                self.addAction(a)
                a.setShortcut(shortcuts[key])
        tools_bar.addSeparator()
        act(tools_bar, "Color…", None, self.pick_color)
        act(tools_bar, "Undo", "Ctrl+Z", self.undo)
        temp_bar.addSeparator()
        act(temp_bar, "Color…", None, self.pick_color)

        self.tb, self.tb2 = tb, tb2
        self.aids, self.tools_bar, self.temp_bar = aids, tools_bar, temp_bar
        self.addToolBarBreak()
        self.tb3 = self.addToolBar("Teaching")
        act(self.tb3, "Present (F11)", "F11", self.toggle_present)
        act(self.tb3, "Whiteboard (W)", "W", self.add_whiteboard)
        act(self.tb3, "Start clock (R)", "R", self.start_clock)
        act(self.tb3, "New topic (M)", "M", lambda: self.add_marker("NEW TOPIC"))
        act(self.tb3, "Mistake (X)", "X", lambda: self.add_marker("MISTAKE, cut this"))
        act(self.tb3, "Delete board", "Ctrl+Del", self.delete_whiteboard)
        self.overlay = Overlay(self.viewer)
        for key, step in ((".", 0.05), (",", -0.05)):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _=False, d=step: self.move_curtain(d))
            self.addAction(a)
        self.palette_bar = QToolBar(self.viewer)
        self.palette_bar.setOrientation(Qt.Vertical)
        self.palette_bar.setAutoFillBackground(True)
        wanted = ["✋ Hand", "Draw", "Fading pen", "Highlight", "Line", "Arrow", "Circle", "Eraser",
                  "Laser", "Undo", "Whiteboard (W)", "Spotlight (Q)"]
        by_text = {a.text(): a for a in self.actions()}
        for name in wanted:
            self.palette_bar.addAction(by_text[name])
        self.palette_bar.move(10, 10)
        self.palette_bar.adjustSize()
        self.palette_bar.hide()
        esc = QAction(self)
        esc.setShortcut(QKeySequence("Esc"))
        esc.triggered.connect(lambda: self.isFullScreen() and self.toggle_present())
        self.addAction(esc)

        # toolbars start hidden; the small button (or F2) shows them
        self.menu_btn = QToolButton(self.viewer)
        self.menu_btn.setToolTip("Show / hide toolbars (F2)")
        self.menu_btn.setFixedSize(36, 30)
        self.menu_btn.setCursor(Qt.ArrowCursor)
        self.menu_btn.setStyleSheet(
            "QToolButton{background:rgba(40,40,40,170);color:white;border:none;border-radius:5px;font-size:16px;}"
            "QToolButton:hover{background:rgba(40,40,40,240);}")
        self.menu_btn.clicked.connect(self.toggle_bars)
        f2 = QAction(self)
        f2.setShortcut(QKeySequence("F2"))
        f2.triggered.connect(self.toggle_bars)
        self.addAction(f2)
        self.viewer.resized.connect(self.place_menu_btn)
        self.bars_on = True
        self.bars_were_on = False
        self.set_bars_visible(False)
        self.place_menu_btn()
        self.menu_btn.show()

    # ---------- teaching ----------
    def toggle_present(self):
        entering = not self.isFullScreen()
        if entering:
            self.was_maximized = self.isMaximized()
            self.old_zoom = self.viewer.zoom
            self.dock_was_visible = self.dock.isVisible()
        if entering:
            self.bars_were_on = self.bars_on
            self.set_bars_visible(False)
        else:
            self.set_bars_visible(self.bars_were_on)
        self.statusBar().setVisible(not entering)
        self.menu_btn.setVisible(not entering)
        self.dock.setVisible(False if entering else self.dock_was_visible)
        if entering:
            self.showFullScreen()
            QTimer.singleShot(200, self.viewer.fit_width)
        else:
            self.showMaximized() if self.was_maximized else self.showNormal()
            QTimer.singleShot(200, lambda: self.viewer.set_zoom(self.old_zoom))

    def add_whiteboard(self):
        if not self.doc:
            return
        cur = self.viewer.current_page()
        size = self.doc[cur].rect
        new = cur + 1
        self.doc.new_page(pno=new if new < len(self.doc) else -1, width=size.width, height=size.height)
        self.doc.xref_set_key(self.doc[new].xref, "TeachBoard", "true")
        self.reload_pages(new)

    def delete_whiteboard(self):
        if not self.doc:
            return
        cur = self.viewer.current_page()
        if self.doc.xref_get_key(self.doc[cur].xref, "TeachBoard")[1] != "true" or len(self.doc) == 1:
            QMessageBox.information(self, "Delete board", "Only whiteboard pages you added can be deleted. "
                                    "Scroll so that one is at the top of the screen.")
            return
        r = QMessageBox.question(self, "Delete board", f"Delete whiteboard page {cur + 1} and everything on it?")
        if r == QMessageBox.Yes:
            self.doc.delete_page(cur)
            self.reload_pages(max(0, cur - 1))

    def reload_pages(self, goto):
        # page numbers have shifted, so old undo and search positions are invalid
        self.undo_stack = []
        self.hits, self.hit_pos, self.last_query = [], -1, ""
        self.match_label.setText("  ")
        self.viewer.load(self.doc)
        self.page_spin.setMaximum(len(self.doc))
        self.page_total.setText(f" / {len(self.doc)} ")
        self.start_thumbs()
        self.dirty = True
        self.update_title()
        QTimer.singleShot(200, lambda: self.viewer.goto_page(goto))

    def set_bars_visible(self, on):
        self.bars_on = on
        for b in (self.tb, self.tb2, self.aids, self.tools_bar, self.temp_bar, self.tb3):
            b.setVisible(on)
        self.menu_btn.setText("✕" if on else "☰")

    def toggle_bars(self):
        self.set_bars_visible(not self.bars_on)

    def place_menu_btn(self):
        v = self.viewer
        self.menu_btn.move(v.width() - self.menu_btn.width() - v.verticalScrollBar().width() - 8, 8)
        self.menu_btn.raise_()

    def toggle_overlay(self, name):
        setattr(self.overlay, name, not getattr(self.overlay, name))
        if name == "curtain":
            self.overlay.reveal = 0.2
        self.overlay.refresh()
        self.palette_bar.raise_()
        self.menu_btn.raise_()

    def move_curtain(self, step):
        self.overlay.reveal = max(0.0, min(1.0, self.overlay.reveal + step))
        self.overlay.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "overlay"):
            QTimer.singleShot(100, self.overlay.refresh)

    def show_help(self):
        rows = "".join(
            f"<tr><td colspan=3><h3>{n}</h3></td></tr>" if k is None else
            f"<tr><td><b>{n}</b></td><td>{k}</td><td>{d}</td></tr>" for n, k, d in HELP_ROWS)
        dlg = QDialog(self)
        dlg.setWindowTitle("Help")
        dlg.resize(760, 620)
        view = QTextBrowser()
        view.setHtml("<h2>How to record a lesson</h2><p>Open your PDF (Ctrl+O), start recording in OBS, "
                     "press R, then F11. Press M at each new topic and X after a mistake. "
                     "Press Esc and Save when you finish.</p><table cellpadding=5>" + rows + "</table>")
        QVBoxLayout(dlg).addWidget(view)
        dlg.show()

    def marker_file(self):
        base = os.path.splitext(self.path)[0].removesuffix("_annotated")
        return base + "_markers.txt"

    def write_marker(self, line):
        try:
            with open(self.marker_file(), "a", encoding="utf-8") as f:
                f.write(line + "\n")
            self.statusBar().showMessage(line)
        except OSError as e:
            self.statusBar().showMessage(f"Could not write marker: {e}")

    def start_clock(self):
        if self.doc:
            self.clock = time.monotonic()
            self.write_marker("--- recording started " + time.strftime("%d %b %Y %H:%M"))

    def add_marker(self, label):
        if not self.doc or self.clock is None:
            self.statusBar().showMessage("Open a PDF and press R to start the clock first")
            return
        m, s = divmod(int(time.monotonic() - self.clock), 60)
        self.write_marker(f"{m:02d}:{s:02d}  page {self.viewer.current_page() + 1}  {label}")

    def change_width(self, step):
        self.viewer.pen_width = max(1, min(12, self.viewer.pen_width + step))
        self.statusBar().showMessage(f"Pen width {self.viewer.pen_width}")

    def set_tool(self, key):
        self.viewer.set_tool(key)
        if key in self.colors:
            self.viewer.color = self.colors[key]
        names = {"hand": "Hand: drag to scroll", "highlight": "Highlight: drag over text",
                 "underline": "Underline: drag over text", "strike": "Strikeout: drag over text",
                 "note": "Note: click where you want a sticky note",
                 "ink": "Draw: hold mouse and draw", "rect": "Box: drag a rectangle",
                 "text": "Text: drag a box, then type", "erase": "Eraser: click an annotation to delete it",
                 "laser": "Laser: move the mouse to point", "fade": "Fading pen: strokes vanish after 3 seconds",
                 "line": "Line: drag", "arrow": "Arrow: drag towards the target", "ellipse": "Circle: drag",
                 "fade_line": "Fade Line: vanishes after 3 seconds",
                 "fade_rect": "Fade Box: vanishes after 3 seconds",
                 "fade_ellipse": "Fade Circle: vanishes after 3 seconds",
                 "fade_text": "Fade Text: click, type, and it vanishes after 5 seconds",
                 "copy_text": "Copy Text: drag over words, then paste anywhere",
                 "copy_image": "Copy Image: drag over an area, then paste anywhere",
                 "erase_word": "Erase Word: click one word to remove just its highlight/underline/strikeout"}
        self.statusBar().showMessage(names.get(key, ""))
        if AUTO_HIDE_ON_TOOL and self.bars_on:
            self.set_bars_visible(False)

    def pick_color(self):
        c = QColorDialog.getColor(self.viewer.color, self, "Pick color")
        if c.isValid():
            self.viewer.color = c
            if self.viewer.tool in self.colors:
                self.colors[self.viewer.tool] = c
            if self.viewer.tool in ("fade", "fade_text") + FADE_SHAPE_TOOLS:
                self.viewer.fade_color = c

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
        # never write into the original lecture PDF
        if self.path != self.saved_copy and not self.path.lower().endswith("_annotated.pdf"):
            self.save_as()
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
        base = os.path.splitext(self.path or "document.pdf")[0].removesuffix("_annotated") + "_annotated.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Save As", base, "PDF files (*.pdf)")
        if not path:
            return
        if os.path.abspath(path) == os.path.abspath(self.path or ""):
            if path == self.saved_copy or path.lower().endswith("_annotated.pdf"):
                self.save()
            else:
                QMessageBox.warning(self, "Original protected", "Choose a different file name.")
            return
        try:
            page = self.viewer.current_page()
            self.doc.save(path, garbage=3, deflate=True)
            self.dirty = False
            self.saved_copy = path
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
                pt = fitz.Point(*data)
                for old in page.annots() or []:
                    if old.type[0] == fitz.PDF_ANNOT_TEXT and old.rect.contains(pt):
                        text, ok = QInputDialog.getMultiLineText(
                            self, "Sticky note", "Note text:", old.info["content"])
                        if ok and text.strip() and text != old.info["content"]:
                            old.set_info(content=text)
                            old.update()
                            self.mark_changed(pno)
                        return
                text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note text:")
                if not ok or not text.strip():
                    return
                annot = page.add_text_annot(fitz.Point(*data), text)
                annot.set_colors(stroke=self.rgb())
                annot.update()
            elif tool == "ink":
                annot = page.add_ink_annot([data])
                annot.set_colors(stroke=self.rgb())
                annot.set_border(width=self.viewer.pen_width)
                annot.update()
            elif tool == "rect":
                annot = page.add_rect_annot(fitz.Rect(*data))
                annot.set_colors(stroke=self.rgb())
                annot.set_border(width=1.5)
                annot.update()
            elif tool in SHAPE_TOOLS:
                a, b = fitz.Point(*data[:2]), fitz.Point(*data[2:])
                if tool == "ellipse":
                    annot = page.add_circle_annot(fitz.Rect(a, b).normalize())
                else:
                    annot = page.add_line_annot(a, b)
                    if tool == "arrow":
                        annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
                annot.set_colors(stroke=self.rgb())
                annot.set_border(width=self.viewer.pen_width)
                annot.update()
            elif tool == "text":
                text, ok = QInputDialog.getMultiLineText(self, "Text box", "Text:")
                if not ok or not text.strip():
                    return
                annot = page.add_freetext_annot(fitz.Rect(*data), text, fontsize=12,
                                                fontname="helv", text_color=self.rgb())
            elif tool == "copy_text":
                rect = fitz.Rect(*data)
                words = [w for w in page.get_text("words")
                         if rect.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
                if not words:
                    self.statusBar().showMessage("No text under that selection (drag over words).")
                    return
                words.sort(key=lambda w: (w[5], w[6], w[7]))  # block, line, word
                lines, last = [], None
                for w in words:
                    key = (w[5], w[6])
                    if key != last:
                        lines.append([])
                        last = key
                    lines[-1].append(w[4])
                QApplication.clipboard().setText("\n".join(" ".join(l) for l in lines))
                self.statusBar().showMessage(f"Copied {len(words)} words. Paste with Ctrl+V in another app.")
                return
            elif tool == "copy_image":
                rect = fitz.Rect(*data) & page.rect
                if rect.is_empty:
                    return
                pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=rect, alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                QApplication.clipboard().setImage(img)
                self.statusBar().showMessage("Copied image. Paste with Ctrl+V in another app.")
                return
            elif tool == "erase_word":
                pt = fitz.Point(*data)
                kinds = {fitz.PDF_ANNOT_HIGHLIGHT: page.add_highlight_annot,
                         fitz.PDF_ANNOT_UNDERLINE: page.add_underline_annot,
                         fitz.PDF_ANNOT_STRIKE_OUT: page.add_strikeout_annot,
                         fitz.PDF_ANNOT_SQUIGGLY: page.add_squiggly_annot}
                target, all_rects, hit = None, [], None
                for a in page.annots() or []:
                    if a.type[0] not in kinds:
                        continue
                    v = a.vertices or []
                    rects = []
                    for i in range(0, len(v) - 3, 4):      # 4 points = one word/line piece
                        xs = [p[0] for p in v[i:i + 4]]
                        ys = [p[1] for p in v[i:i + 4]]
                        rects.append(fitz.Rect(min(xs), min(ys), max(xs), max(ys)))
                    for k, r in enumerate(rects):
                        if r.contains(pt):
                            target, all_rects, hit = a, rects, k
                if target is None:
                    self.statusBar().showMessage("No highlight, underline or strikeout there.")
                    return
                r = all_rects[hit]
                # find the word being clicked inside that piece
                cands = []
                for w in page.get_text("words"):
                    wr = fitz.Rect(w[:4])
                    if r.contains(fitz.Point((wr.x0 + wr.x1) / 2, (wr.y0 + wr.y1) / 2)):
                        cands.append(wr)
                word = min(cands, key=lambda c: 0 if c.contains(pt) else min(abs(pt.x - c.x0), abs(pt.x - c.x1)),
                           default=None)
                remaining = [x for k, x in enumerate(all_rects) if k != hit]
                if word is not None and r.width > word.width + 2:    # piece covers several words: split it
                    if word.x0 - r.x0 > 1:
                        remaining.append(fitz.Rect(r.x0, r.y0, word.x0, r.y1))
                    if r.x1 - word.x1 > 1:
                        remaining.append(fitz.Rect(word.x1, r.y0, r.x1, r.y1))
                kind, colors = target.type[0], target.colors
                opacity, content = target.opacity, target.info.get("content", "")
                page.delete_annot(target)
                if remaining:
                    new = kinds[kind](quads=[x.quad for x in remaining])
                    if colors.get("stroke"):
                        new.set_colors(stroke=colors["stroke"])
                    if 0 <= opacity < 1:
                        new.set_opacity(opacity)
                    if content:
                        new.set_info(content=content)
                    new.update()
                self.mark_changed(pno)
                self.statusBar().showMessage("Erased that word's mark")
                return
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
    teach_extras.install(win)       # add this right after it
    win.show()
    if len(sys.argv) > 1:
        win.open_pdf(sys.argv[1])
    sys.exit(app.exec())
