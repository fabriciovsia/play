"""Visual base: colors, icons, covers, track list (delegate) and theme."""
import hashlib
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PyQt5.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal as Signal
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import QListView, QSlider, QStyle, QStyledItemDelegate, QStyleOptionSlider

from . import paths
from .naming import format_time, track_key

DEFAULT_ACCENT = "#22d760"


def _mix(hex_, target, t):
    """Blend the color hex_ with target (r,g,b) in proportion t (0..1)."""
    c = QColor(hex_)
    return "#%02x%02x%02x" % tuple(int(round(a * (1 - t) + b * t)) for a, b in ((c.red(), target[0]), (c.green(), target[1]), (c.blue(), target[2])))


def build_colors(accent):
    c = QColor(accent)
    if not c.isValid():
        accent = DEFAULT_ACCENT
        c = QColor(accent)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return {
        "bg": "#0d0d0f", "panel": "#111214", "card": "#16171a", "border": "#26272b", "hover": "#1a1b1f",
        "text": "#ececee", "muted": "#8d8f96", "accent": accent,
        "accent2": _mix(accent, (0, 0, 0), 0.2), "accent_hover": _mix(accent, (255, 255, 255), 0.2),
        "chip_bg": _mix(accent, (17, 18, 20), 0.85),
        "on_accent": "#07140b" if lum > 140 else "#ffffff",
        "error": "#e5484d", "warning": "#d9a441",
    }


COLORS = build_colors(str(paths.CONFIG.get("accent") or DEFAULT_ACCENT))

SVG = {
    "play": "M8 5v14l11-7z",
    "pause": "M6 19h4V5H6v14zm8-14v14h4V5h-4z",
    "next": "M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z",
    "prev": "M6 6h2v12H6zm3.5 6l8.5 6V6z",
    "shuffle": "M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z",
    "repeat": "M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z",
    "repeat_one": "M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z",
    "volume": "M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z",
    "volume_low": "M18.5 12c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z",
    "volume_off": "M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z",
    "heart": "M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z",
    "heart_o": "M16.5 3c-1.74 0-3.41.81-4.5 2.09C10.91 3.81 9.24 3 7.5 3 4.42 3 2 5.42 2 8.5c0 3.78 3.4 6.86 8.55 11.54L12 21.35l1.45-1.32C18.6 15.36 22 12.28 22 8.5 22 5.42 19.58 3 16.5 3zm-4.4 15.55l-.1.1-.1-.1C7.14 14.24 4 11.39 4 8.5 4 6.5 5.5 5 7.5 5c1.54 0 3.04.99 3.57 2.36h1.87C13.46 5.99 14.96 5 16.5 5c2 0 3.5 1.5 3.5 3.5 0 2.89-3.14 5.74-7.9 10.05z",
    "home": "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
    "search": "M15.5 14h-.79l-.28-.27C15.41 12.59 16 11.11 16 9.5 16 5.91 13.09 3 9.5 3S3 5.91 3 9.5 5.91 16 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z",
    "library": "M20 2H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-2 5h-3v5.5c0 1.38-1.12 2.5-2.5 2.5S10 13.88 10 12.5s1.12-2.5 2.5-2.5c.57 0 1.08.19 1.5.51V5h4v2zM4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6z",
    "download": "M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z",
    "settings": "M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z",
    "more": "M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z",
    "queue": "M15 6H3v2h12V6zm0 4H3v2h12v-2zM3 16h8v-2H3v2zM17 6v8.18c-.31-.11-.65-.18-1-.18-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3V8h3V6h-5z",
    "add": "M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z",
    "folder": "M10 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z",
    "note": "M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z",
    "check": "M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z",
    "close": "M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z",
}
LOGO_SVG = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%s'>"
            "<rect x='2' y='9' width='2.2' height='6' rx='1.1'/><rect x='6' y='5' width='2.2' height='14' rx='1.1'/>"
            "<rect x='10' y='2' width='2.2' height='20' rx='1.1'/><rect x='14' y='6' width='2.2' height='12' rx='1.1'/>"
            "<rect x='18' y='9' width='2.2' height='6' rx='1.1'/></svg>")

_pix_cache = {}


def icon_pixmap(name, color=None, size=20, dpr=2.0):
    color = color or COLORS["text"]
    k = (name, color, size, dpr)
    if k in _pix_cache:
        return _pix_cache[k]
    if name == "logo":
        svg = LOGO_SVG % color
    else:
        svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path fill='%s' d='%s'/></svg>" % (color, SVG[name])
    r = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    r.render(p)
    p.end()
    pm.setDevicePixelRatio(dpr)
    _pix_cache[k] = pm
    return pm


def icon(name, color=None, size=20):
    return QIcon(icon_pixmap(name, color, size))


# ------------------------------------------------------------------ covers
def _placeholder(size):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size * 2, size * 2)
    g.setColorAt(0, QColor("#2a2c33"))
    g.setColorAt(1, QColor("#1a1b20"))
    p.fillRect(pm.rect(), QBrush(g))
    n = icon_pixmap("note", "#5b5e68", int(size * 0.5), 2.0)
    p.drawPixmap(int(size * 0.5), int(size * 0.5), n)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


class Covers(QObject):
    """Cache of local covers (thumbnails on disk) and web covers (downloaded in the background)."""
    loaded = Signal()
    _web_ready = Signal(str, bytes)

    def __init__(self):
        super().__init__()
        self._local_cover = {}
        self._web = {}
        self._pending = set()
        self._ph = {}
        self._pool = ThreadPoolExecutor(max_workers=4)
        self._web_ready.connect(self._receive)

    def placeholder(self, size):
        if size not in self._ph:
            self._ph[size] = _placeholder(size)
        return self._ph[size]

    def local(self, track, size=64):
        name = track.get("cover") if track else ""
        if not name:
            return self.placeholder(size)
        pm = self._local_cover.get(name)
        if pm is None:
            pm = QPixmap(os.path.join(paths.DIR_COVERS, name))
            if pm.isNull():
                return self.placeholder(size)
            self._local_cover[name] = pm
        return pm

    def web(self, url, size=64):
        if not url:
            return self.placeholder(size)
        pm = self._web.get(url)
        if pm is not None:
            return pm
        file = os.path.join(paths.DIR_WEB, hashlib.sha1(url.encode()).hexdigest()[:24])
        if os.path.exists(file):
            pm = QPixmap(file)
            if not pm.isNull():
                self._web[url] = pm
                return pm
        if url not in self._pending:
            self._pending.add(url)
            self._pool.submit(self._download, url, file)
        return self.placeholder(size)

    def _download(self, url, file):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Play/1.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                payload = r.read()
            with open(file, "wb") as f:
                f.write(payload)
            self._web_ready.emit(url, payload)
        except Exception:
            self._pending.discard(url)

    def _receive(self, url, payload):
        pm = QPixmap()
        if pm.loadFromData(payload):
            self._web[url] = pm
        self._pending.discard(url)
        self.loaded.emit()


def draw_cover(p, pm, rect, radius=8):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    p.save()
    p.setClipPath(path)
    side = min(pm.width(), pm.height())
    source = QRect((pm.width() - side) // 2, (pm.height() - side) // 2, side, side)
    p.drawPixmap(rect, pm, source)
    p.restore()


class Context:
    """References shared by the delegates."""
    def __init__(self, covers, state, player, library, downloads):
        self.covers, self.state, self.player = covers, state, player
        self.library, self.downloads = library, downloads


# ------------------------------------------------------------------ track list
class TrackModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items = []

    def set_items(self, items):
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.UserRole and 0 <= index.row() < len(self.items):
            return self.items[index.row()]
        return None


HEIGHT = 64


def geometry(r):
    cy = r.center().y()
    cover = QRect(r.left() + 12, r.top() + (r.height() - 48) // 2, 48, 48)
    more = QRect(r.right() - 12 - 32, cy - 16, 32, 32)
    dur = QRect(more.left() - 6 - 52, cy - 16, 52, 32)
    action = QRect(dur.left() - 6 - 32, cy - 16, 32, 32)
    text_value = QRect(cover.right() + 14, r.top(), action.left() - cover.right() - 22, r.height())
    return {"cover": cover, "more": more, "dur": dur, "action": action, "text": text_value}


class TrackDelegate(QStyledItemDelegate):
    """mode 'lib': library tracks (heart). mode 'search': results (download button)."""
    def __init__(self, ctx, mode="lib", parent=None):
        super().__init__(parent)
        self.ctx, self.mode = ctx, mode
        self.f_title = QFont()
        self.f_title.setPixelSize(14)
        self.f_title.setWeight(QFont.DemiBold)
        self.f_sub = QFont()
        self.f_sub.setPixelSize(12)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), HEIGHT)

    def search_status(self, it):
        if self.mode != "search":
            return ""
        if it.get("in_library"):
            return "lib"
        return self.ctx.downloads_status(it) if hasattr(self.ctx, "downloads_status") else ""

    def paint(self, p, option, index):
        it = index.data(Qt.UserRole)
        if not it:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = option.rect.adjusted(6, 2, -6, -2)
        g = geometry(r)
        current = self.mode == "lib" and self.ctx.player.current.get("rel") == it.get("rel") and it.get("rel")
        if option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(COLORS["hover"]))
            p.drawRoundedRect(r, 10, 10)

        # cover
        if self.mode == "lib":
            pm = self.ctx.covers.local(it, 48)
        else:
            pm = self.ctx.covers.web(it.get("cover_small", ""), 48)
        draw_cover(p, pm, g["cover"], 8)
        if current:
            p.setBrush(QColor(0, 0, 0, 140))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(g["cover"], 8, 8)
            ic = icon_pixmap("pause" if self.ctx.player.playing else "play", COLORS["accent"], 22)
            p.drawPixmap(g["cover"].center().x() - 11, g["cover"].center().y() - 11, ic)

        # texts
        tr = g["text"]
        fm_t, fm_s = QFontMetrics(self.f_title), QFontMetrics(self.f_sub)
        title = fm_t.elidedText(it.get("title", ""), Qt.ElideRight, tr.width())
        sub = it.get("artist", "")
        if self.mode == "search":
            if it.get("source") == "YouTube":
                sub = it.get("channel", "")
            elif it.get("album"):
                sub = "%s  •  %s" % (sub, it["album"])
        sub = fm_s.elidedText(sub, Qt.ElideRight, tr.width())
        p.setFont(self.f_title)
        p.setPen(QColor(COLORS["accent"] if current else COLORS["text"]))
        p.drawText(QRect(tr.left(), tr.center().y() - 20, tr.width(), 20), Qt.AlignLeft | Qt.AlignBottom, title)
        p.setFont(self.f_sub)
        p.setPen(QColor(COLORS["muted"]))
        p.drawText(QRect(tr.left(), tr.center().y() + 2, tr.width(), 18), Qt.AlignLeft | Qt.AlignTop, sub)

        # duration
        p.setFont(self.f_sub)
        p.setPen(QColor(COLORS["muted"]))
        d = it.get("dur") or 0
        p.drawText(g["dur"], Qt.AlignRight | Qt.AlignVCenter, format_time(d) if d else "")

        # action (heart or download)
        a = g["action"]
        if self.mode == "lib":
            fav = self.ctx.state.is_favorite(it.get("rel", ""))
            ic = icon_pixmap("heart" if fav else "heart_o", COLORS["accent"] if fav else COLORS["muted"], 20)
            p.drawPixmap(a.center().x() - 10, a.center().y() - 10, ic)
        else:
            st = self.search_status(it)
            if st == "lib":
                ic = icon_pixmap("check", COLORS["accent"], 20)
            elif st in ("queued", "downloading"):
                ic = icon_pixmap("download", COLORS["warning"], 20)
            else:
                ic = icon_pixmap("download", COLORS["text"], 20)
            p.drawPixmap(a.center().x() - 10, a.center().y() - 10, ic)

        # three dots
        m = g["more"]
        p.drawPixmap(m.center().x() - 10, m.center().y() - 10, icon_pixmap("more", COLORS["muted"], 20))
        p.restore()


class TrackList(QListView):
    play = Signal(int)
    menu = Signal(int, QPoint)
    action = Signal(int)

    def __init__(self, ctx, mode="lib", parent=None):
        super().__init__(parent)
        self.track_model = TrackModel()
        self.setModel(self.track_model)
        self.delegate = TrackDelegate(ctx, mode, self)
        self.setItemDelegate(self.delegate)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setSelectionMode(QListView.NoSelection)
        self.setFrameShape(QListView.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.verticalScrollBar().setSingleStep(24)

    def set_items(self, items):
        self.track_model.set_items(items)

    def _where(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None, None
        r = self.visualRect(idx).adjusted(6, 2, -6, -2)
        g = geometry(r)
        if g["more"].contains(pos):
            return idx.row(), "more"
        if g["action"].contains(pos):
            return idx.row(), "action"
        return idx.row(), "line"

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            row, where = self._where(e.pos())
            if where == "more":
                self.menu.emit(row, e.globalPos())
                return
            if where == "action":
                self.action.emit(row)
                return
        elif e.button() == Qt.RightButton:
            row, where = self._where(e.pos())
            if row is not None:
                self.menu.emit(row, e.globalPos())
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        row, where = self._where(e.pos())
        if row is not None and where == "line":
            self.play.emit(row)

    def mouseMoveEvent(self, e):
        row, where = self._where(e.pos())
        self.setCursor(Qt.PointingHandCursor if where in ("more", "action") else Qt.ArrowCursor)
        super().mouseMoveEvent(e)

    def item(self, row):
        return self.track_model.items[row] if 0 <= row < len(self.track_model.items) else None


class ClickSlider(QSlider):
    """Slider that jumps to where you click and follows the drag."""
    moving = Signal(int)
    released = Signal(int)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.dragging = False

    def _value(self, e):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        x = e.pos().x() - handle.width() // 2
        span = max(1, groove.width() - handle.width())
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), x - groove.x(), span)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.maximum() > self.minimum():
            self.dragging = True
            v = self._value(e)
            self.setValue(v)
            self.moving.emit(v)
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        if self.dragging:
            v = self._value(e)
            self.setValue(v)
            self.moving.emit(v)
            e.accept()

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = False
            self.released.emit(self.value())
            e.accept()


QSS = """
* { font-family: "Roboto", "Noto Sans", "Ubuntu", "Segoe UI", sans-serif; font-size: 14px; color: %(text)s; outline: 0; }
QMainWindow, QWidget#Root, QWidget#Page, QStackedWidget { background: %(bg)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QWidget#Panel { background: %(panel)s; }
QWidget#Sidebar { background: %(panel)s; border-right: 1px solid #1d1e22; }
QWidget#Bar { background: %(panel)s; border-top: 1px solid #1d1e22; }
QLabel { background: transparent; }
QLabel#Title { font-size: 24px; font-weight: 700; }
QLabel#Section { font-size: 20px; font-weight: 700; }
QLabel#Muted { color: %(muted)s; font-size: 13px; }
QLabel#Notice { color: %(warning)s; }
QLabel#Error { color: %(error)s; }
QLineEdit { background: #1a1b1e; border: 1px solid transparent; border-radius: 12px; padding: 10px 14px; selection-background-color: %(accent2)s; }
QLineEdit:focus { border: 1px solid %(accent2)s; }
QPushButton { background: #1d1e22; border: 1px solid #2a2b30; border-radius: 10px; padding: 8px 16px; }
QPushButton:hover { background: #25262b; }
QPushButton:disabled { color: #5b5e68; }
QPushButton#Primary { background: %(accent)s; color: %(on_accent)s; border: none; font-weight: 700; border-radius: 18px; padding: 9px 22px; }
QPushButton#Primary:hover { background: %(accent_hover)s; }
QPushButton#Nav { background: transparent; border: none; border-radius: 0; text-align: left; padding: 11px 18px 11px 20px; color: %(muted)s; border-left: 3px solid transparent; }
QPushButton#Nav:hover { color: %(text)s; background: #17181b; }
QPushButton#Nav:checked { color: %(accent)s; border-left: 3px solid %(accent)s; background: #131417; }
QPushButton#Icon { background: transparent; border: none; border-radius: 16px; padding: 4px; }
QPushButton#Icon:hover { background: #24252a; }
QPushButton#Tab { background: transparent; border: 1px solid #2a2b30; border-radius: 16px; padding: 7px 16px; color: %(muted)s; }
QPushButton#Tab:checked { background: %(text)s; color: #0d0d0f; border-color: %(text)s; font-weight: 600; }
QPushButton#Chip { background: %(chip_bg)s; border: 1px solid %(accent2)s; color: %(accent)s; border-radius: 14px; padding: 6px 14px; }
QFrame#Card { background: %(card)s; border: 1px solid %(border)s; border-radius: 14px; }
QFrame#Card:hover { background: #1a1b1f; border-color: #35363c; }
QListWidget { background: transparent; border: none; }
QListView { background: transparent; }
QListWidget#Playlists::item { padding: 8px 18px; color: %(muted)s; border-radius: 0; }
QListWidget#Playlists::item:hover { color: %(text)s; background: #17181b; }
QListWidget#Playlists::item:disabled { padding: 16px 18px 4px 22px; color: %(muted)s; }
QCheckBox { spacing: 10px; color: %(text)s; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid #3a3b41; background: #1a1b1e; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; }
QListWidget#Playlists::item:selected { color: %(accent)s; background: #131417; }
QTableWidget { background: %(card)s; border: 1px solid %(border)s; border-radius: 12px; gridline-color: transparent; selection-background-color: #23252a; alternate-background-color: #141518; }
QTableWidget::item { padding: 6px 8px; border: none; }
QHeaderView::section { background: %(panel)s; color: %(muted)s; border: none; border-bottom: 1px solid %(border)s; padding: 8px; font-weight: 600; }
QPlainTextEdit { background: %(card)s; border: 1px solid %(border)s; border-radius: 10px; padding: 8px; font-family: "DejaVu Sans Mono", monospace; font-size: 12px; }
QSlider::groove:horizontal { height: 4px; background: #3a3b41; border-radius: 2px; }
QSlider::sub-page:horizontal { background: %(accent)s; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffffff; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
QSlider::groove:horizontal:hover { background: #4a4b52; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #2f3036; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #44454c; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; height: 0; }
QMenu { background: #1b1c20; border: 1px solid #2c2d32; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 8px 22px 8px 14px; border-radius: 6px; }
QMenu::item:selected { background: #2a2c32; }
QMenu::separator { height: 1px; background: #2c2d32; margin: 5px 8px; }
QToolTip { background: #1b1c20; color: %(text)s; border: 1px solid #2c2d32; }
QMessageBox, QInputDialog, QDialog { background: #15161a; }
QLabel#Toast { background: #24262c; border: 1px solid #34363d; border-radius: 16px; padding: 10px 18px; }
""" % COLORS
