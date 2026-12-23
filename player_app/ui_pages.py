"""Interface pages: home, list, search, downloads and settings."""
import os
import subprocess
import sys
import threading
import traceback

from PyQt5.QtCore import QPoint, QRect, QRectF, Qt, QTimer, QUrl, pyqtSignal as Signal
from PyQt5.QtGui import QBrush, QColor, QDesktopServices, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QColorDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import search, deps, paths
from .naming import link_mode, file_name, safe_folder, split_info
from .extras import create_shortcut
from .ui_base import DEFAULT_ACCENT, COLORS, TrackList, icon, icon_pixmap


def rounded(pm, size, radius=8):
    """Return a square QPixmap with rounded corners."""
    output = QPixmap(size * 2, size * 2)
    output.fill(Qt.transparent)
    p = QPainter(output)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size * 2, size * 2), radius * 2, radius * 2)
    p.setClipPath(path)
    side = min(pm.width(), pm.height())
    p.drawPixmap(QRect(0, 0, size * 2, size * 2), pm, QRect((pm.width() - side) // 2, (pm.height() - side) // 2, side, side))
    p.end()
    output.setDevicePixelRatio(2)
    return output


def plural(n):
    return "%d song" % n if n == 1 else "%d songs" % n


def clear_layout(lay):
    while lay.count():
        w = lay.takeAt(0)
        if w.widget():
            w.widget().deleteLater()
        elif w.layout():
            clear_layout(w.layout())


class Card(QFrame):
    card_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.card_clicked.emit()


def label(text_value, name=None, wrap=False):
    l = QLabel(text_value)
    if name:
        l.setObjectName(name)
    l.setWordWrap(wrap)
    return l


# ============================================================ track list
class ListPage(QWidget):
    play_all = Signal(bool)

    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("Page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 8, 22, 0)
        lay.setSpacing(6)
        self.title = label("", "Title")
        self.sub = label("", "Muted")
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 10, 0, 10)
        self.b_play_sel = QPushButton("  Play")
        self.b_play_sel.setObjectName("Primary")
        self.b_play_sel.setIcon(icon("play", COLORS["on_accent"], 18))
        self.b_play_sel.clicked.connect(lambda: self.play_all.emit(False))
        self.b_shuffle = QPushButton("  Shuffle")
        self.b_shuffle.setIcon(icon("shuffle", COLORS["text"], 18))
        self.b_shuffle.clicked.connect(lambda: self.play_all.emit(True))
        bar.addWidget(self.b_play_sel)
        bar.addSpacing(8)
        bar.addWidget(self.b_shuffle)
        bar.addStretch()
        lay.addLayout(bar)
        self.items_list = TrackList(ctx, "lib")
        lay.addWidget(self.items_list, 1)
        self.empty = label("", "Muted", True)
        self.empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.empty)
        self.track_key = None

    def set_items(self, title, subtitle, tracks, empty=""):
        self.title.setText(title)
        self.sub.setText(subtitle)
        self.items_list.set_items(tracks)
        has = bool(tracks)
        self.items_list.setVisible(has)
        self.empty.setVisible(not has)
        self.empty.setText(empty)
        self.b_play_sel.setEnabled(has)
        self.b_shuffle.setEnabled(has)


# ============================================================ home
class HomePage(QWidget):
    play_track = Signal(object, object)      # track, context list
    open_playlist = Signal(str)

    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        area = QScrollArea()
        area.setWidgetResizable(True)
        root_dir = QVBoxLayout(self)
        root_dir.setContentsMargins(0, 0, 0, 0)
        root_dir.addWidget(area)
        self.content = QWidget()
        self.content.setObjectName("Page")
        area.setWidget(self.content)
        self.lay = QVBoxLayout(self.content)
        self.lay.setContentsMargins(34, 8, 34, 24)
        self.lay.setSpacing(14)

    def refresh(self, recent, playlists):
        """recent: list of tracks; playlists: list of (name, tracks, icon)."""
        clear_layout(self.lay)
        if not recent and not playlists:
            empty = label("Your library is empty.\nUse \"Search\" to find songs or \"Downloads\" "
                           "to paste a YouTube playlist link.", "Muted", True)
            empty.setAlignment(Qt.AlignCenter)
            self.lay.addStretch()
            self.lay.addWidget(empty)
            self.lay.addStretch()
            return
        if recent:
            self.lay.addWidget(label("Recently played", "Section"))
            grid = QGridLayout()
            grid.setSpacing(14)
            for i, f in enumerate(recent[:8]):
                grid.addWidget(self._recent_card(f, recent), i // 4, i % 4)
            for c in range(4):
                grid.setColumnStretch(c, 1)
            self.lay.addLayout(grid)
            self.lay.addSpacing(8)
        if playlists:
            self.lay.addWidget(label("Albums and playlists", "Section"))
            grid = QGridLayout()
            grid.setSpacing(14)
            for i, (name, tracks, ic) in enumerate(playlists[:15]):
                grid.addWidget(self._playlist_card(name, tracks), i // 5, i % 5)
            for c in range(5):
                grid.setColumnStretch(c, 1)
            self.lay.addLayout(grid)
        self.lay.addStretch()

    def _recent_card(self, f, context):
        c = Card()
        h = QHBoxLayout(c)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(14)
        cover = QLabel()
        cover.setFixedSize(52, 52)
        cover.setPixmap(rounded(self.ctx.covers.local(f, 52), 52, 8))
        t = QVBoxLayout()
        t.setSpacing(2)
        t.addStretch()
        a = label(self._elide(f["title"], 22))
        a.setStyleSheet("font-weight:600;")
        b = label(self._elide(f["artist"], 26), "Muted")
        t.addWidget(a)
        t.addWidget(b)
        t.addStretch()
        h.addWidget(cover)
        h.addLayout(t, 1)
        c.card_clicked.connect(lambda f=f, ctxl=context: self.play_track.emit(f, ctxl))
        return c

    def _playlist_card(self, name, tracks):
        c = Card()
        v = QVBoxLayout(c)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(4)
        cover = QLabel()
        cover.setAlignment(Qt.AlignCenter)
        pm = self.ctx.covers.local(tracks[0] if tracks else None, 150)
        cover.setPixmap(rounded(pm, 150, 10))
        cover.setFixedHeight(154)
        v.addWidget(cover, 0, Qt.AlignHCenter)
        v.addSpacing(6)
        n = label(self._elide(name, 20))
        n.setStyleSheet("font-weight:600;")
        v.addWidget(n)
        v.addWidget(label(plural(len(tracks)), "Muted"))
        c.card_clicked.connect(lambda name=name: self.open_playlist.emit(name))
        return c

    @staticmethod
    def _elide(t, n):
        return t if len(t) <= n else t[: n - 1] + "…"


# ============================================================ search
class SearchPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("Page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 8, 22, 0)
        lay.setSpacing(8)
        self.title = label("Search", "Title")
        lay.addWidget(self.title)
        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        self.tabs = []
        self.group = QButtonGroup(self)
        for i, name in enumerate(("Library", "Catalog", "YouTube")):
            b = QPushButton(name)
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, i=i: self.stack.setCurrentIndex(i))
            self.group.addButton(b)
            self.tabs.append(b)
            tabs.addWidget(b)
        tabs.addStretch()
        lay.addLayout(tabs)
        self.msg = label("", "Muted", True)
        lay.addWidget(self.msg)
        self.stack = QStackedWidget()
        self.l_lib = TrackList(ctx, "lib")
        self.l_cat = TrackList(ctx, "search")
        self.l_yt = TrackList(ctx, "search")
        for l in (self.l_lib, self.l_cat, self.l_yt):
            self.stack.addWidget(l)
        lay.addWidget(self.stack, 1)
        self.tabs[1].setChecked(True)
        self.stack.setCurrentIndex(1)

    def begin(self, q):
        self.title.setText("Results for “%s”" % q)
        self.msg.setText("Searching...")
        self.l_lib.set_items([])
        self.l_cat.set_items([])
        self.l_yt.set_items([])
        self.tabs[0].setText("Library")
        self.tabs[1].setText("Catalog")
        self.tabs[2].setText("YouTube")

    def set_local(self, tracks):
        self.l_lib.set_items(tracks)
        self.tabs[0].setText("Library (%d)" % len(tracks))

    def set_catalog(self, items, error):
        self.l_cat.set_items(items)
        self.tabs[1].setText("Catalog (%d)" % len(items))
        self._msg(items, error, "catalog")

    def set_youtube(self, items, error):
        self.l_yt.set_items(items)
        self.tabs[2].setText("YouTube (%d)" % len(items))
        self._msg(items, error, "YouTube")

    def _msg(self, items, error, name):
        if error and not items:
            self.msg.setText("Could not search %s: %s" % (name, str(error)[:200]))
            self.msg.setObjectName("Error")
        else:
            self.msg.setText("")
            self.msg.setObjectName("Muted")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)

    def show_tab(self, i):
        self.tabs[i].setChecked(True)
        self.stack.setCurrentIndex(i)


# ============================================================ downloads
STATE_LABEL = {"prepared": "ready to download", "queued": "queued", "converting": "converting",
                 "done": "done ✓", "cancelled": "cancelled"}


class DownloadsPage(QWidget):
    _link_ready = Signal(object, str, str)
    toast = Signal(str)

    def __init__(self, ctx, manager):
        super().__init__()
        self.setObjectName("Page")
        self.ctx, self.m = ctx, manager
        self.lines = {}
        self._updating = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 8, 34, 14)
        lay.setSpacing(10)
        lay.addWidget(label("Downloads", "Title"))
        lay.addWidget(label("Paste the link to a song or a YouTube playlist (public or unlisted).", "Muted"))
        h = QHBoxLayout()
        self.link = QLineEdit()
        self.link.setPlaceholderText("https://www.youtube.com/...")
        self.link.returnPressed.connect(self.load_link)
        self.b_load = QPushButton("Load")
        self.b_load.clicked.connect(self.load_link)
        h.addWidget(self.link, 1)
        h.addWidget(self.b_load)
        lay.addLayout(h)
        self.msg = label("", "Muted", True)
        lay.addWidget(self.msg)
        b = QHBoxLayout()
        self.b_download = QPushButton("  Download all")
        self.b_download.setObjectName("Primary")
        self.b_download.setIcon(icon("download", COLORS["on_accent"], 18))
        self.b_download.clicked.connect(self.download_prepared)
        b_cancel = QPushButton("Cancel all")
        b_cancel.clicked.connect(self.m.cancel)
        b_clear = QPushButton("Clear completed")
        b_clear.clicked.connect(self.clear_all)
        b_rem = QPushButton("Remove selected")
        b_rem.clicked.connect(self.remove_item)
        b_err = QPushButton("Open errors folder")
        b_err.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.DIR_ERRORS)))
        for w in (self.b_download, b_cancel, b_clear, b_rem):
            b.addWidget(w)
        b.addStretch()
        b.addWidget(b_err)
        lay.addLayout(b)
        self.tab = QTableWidget(0, 3)
        self.tab.setHorizontalHeaderLabels(["Song (double-click to edit)", "Source", "Status"])
        self.tab.verticalHeader().hide()
        self.tab.setAlternatingRowColors(True)
        self.tab.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tab.setShowGrid(False)
        self.tab.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.tab.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tab.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tab.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.tab.setColumnWidth(1, 150)
        self.tab.setColumnWidth(2, 290)
        self.tab.verticalHeader().setDefaultSectionSize(38)
        self.tab.itemChanged.connect(self._edited)
        lay.addWidget(self.tab, 1)
        self._link_ready.connect(self._receive_link)
        self.m.item_changed.connect(self.update_item)

    # ---- table
    def _state_text(self, it):
        e = it["state"]
        if e == "downloading":
            return "downloading %d%%" % it.get("progress", 0)
        if e in ("searching", "waiting", "exists", "error"):
            return it.get("note") or e
        return STATE_LABEL.get(e, e)

    def update_item(self, i):
        it = self.m.items.get(i)
        if it is None:
            return
        self._updating = True
        try:
            if i not in self.lines:
                r = self.tab.rowCount()
                self.tab.insertRow(r)
                self.lines[i] = r
                for c in range(3):
                    self.tab.setItem(r, c, QTableWidgetItem())
                self.tab.item(r, 0).setData(Qt.UserRole, i)
            r = self.lines[i]
            name = file_name(it["artist"], it["title"])
            it0, it1, it2 = self.tab.item(r, 0), self.tab.item(r, 1), self.tab.item(r, 2)
            if it0.text() != name:
                it0.setText(name)
            it1.setText(it["source"] or ("catalog" if it["kind"] == "catalog" else "YouTube"))
            it2.setText(self._state_text(it))
            editable = it["state"] == "prepared"
            it0.setFlags((it0.flags() | Qt.ItemIsEditable) if editable else (it0.flags() & ~Qt.ItemIsEditable))
            it1.setFlags(it1.flags() & ~Qt.ItemIsEditable)
            it2.setFlags(it2.flags() & ~Qt.ItemIsEditable)
            color = None
            if it["state"] == "error":
                color = QColor("#ff7b80")
            elif it["state"] == "prepared" and (it["source"] in ("channel (check)", "video title")):
                color = QColor(COLORS["warning"])
            for c in range(3):
                self.tab.item(r, c).setForeground(QBrush(color if color else QColor(COLORS["text"])))
        finally:
            self._updating = False

    def rebuild(self):
        self.tab.setRowCount(0)
        self.lines = {}
        for i in self.m.order:
            self.update_item(i)

    def _edited(self, item):
        if self._updating or item.column() != 0:
            return
        i = item.data(Qt.UserRole)
        it = self.m.items.get(i)
        if not it or it["state"] != "prepared":
            return
        txt = item.text().strip()
        if " - " in txt:
            it["artist"], it["title"] = [x.strip() for x in txt.split(" - ", 1)]
        else:
            it["artist"], it["title"] = "", txt
        it["manual"] = True
        it["source"] = "manual"
        self.update_item(i)

    def download_prepared(self):
        ids = [i for i in self.m.order if self.m.items[i]["state"] == "prepared"]
        if not ids:
            self.toast.emit("There are no songs ready. Load a link first.")
            return
        self.m.enqueue(ids)

    def clear_all(self):
        self.m.clear_finished()
        self.rebuild()

    def remove_item(self):
        lines = sorted({ix.row() for ix in self.tab.selectedIndexes()}, reverse=True)
        for r in lines:
            i = self.tab.item(r, 0).data(Qt.UserRole)
            self.m.remove_item(i)
        self.rebuild()

    # ---- load link
    def load_link(self):
        url = self.link.text().strip()
        if not url:
            return
        try:
            import yt_dlp  # noqa: F401
        except Exception:
            self.msg.setText("yt-dlp is not installed. Go to Settings and click Update.")
            return
        mode = link_mode(url)
        if mode == "ambiguous":
            cx = QMessageBox(self)
            cx.setWindowTitle("Playlist or song?")
            cx.setText("This link is for a song inside a playlist.")
            bp = cx.addButton("Whole playlist", QMessageBox.AcceptRole)
            bv = cx.addButton("Just this song", QMessageBox.AcceptRole)
            cx.addButton("Cancel", QMessageBox.RejectRole)
            cx.exec_()
            if cx.clickedButton() == bp:
                mode = "playlist"
            elif cx.clickedButton() == bv:
                mode = "video"
            else:
                return
        self.b_load.setEnabled(False)
        self.msg.setText("Reading the link...")
        threading.Thread(target=self._read_link, args=(url, mode), daemon=True).start()

    def _read_link(self, url, mode):
        try:
            import yt_dlp
            base = {"quiet": True, "no_warnings": True, "socket_timeout": 25}
            j = deps.js_runtimes()
            if j:
                base["js_runtimes"] = j
            items, playlist_name = [], ""
            if mode == "playlist":
                o = dict(base, noplaylist=False, extract_flat="in_playlist", skip_download=True)
                with yt_dlp.YoutubeDL(o) as ydl:
                    info = ydl.extract_info(url, download=False)
                playlist_name = info.get("title") or "Playlist"
                for e in info.get("entries") or []:
                    if not e or not e.get("id"):
                        continue
                    a, t, source = split_info(e)
                    items.append({"url": "https://www.youtube.com/watch?v=%s" % e["id"], "artist": a, "title": t,
                                  "source": source, "dur": e.get("duration") or 0})
                if not items:
                    raise RuntimeError("No songs found. Is the playlist public or unlisted?")
            else:
                o = dict(base, noplaylist=True, skip_download=True)
                with yt_dlp.YoutubeDL(o) as ydl:
                    info = ydl.extract_info(url, download=False)
                if info.get("_type") == "playlist" and info.get("entries"):
                    info = list(info["entries"])[0]
                a, t, source = split_info(info)
                items.append({"url": info.get("webpage_url") or url, "artist": a, "title": t, "source": source,
                              "dur": info.get("duration") or 0, "cover_url": info.get("thumbnail") or ""})
            self._link_ready.emit(items, playlist_name, "")
        except Exception as e:
            file = deps.write_error("load", url, traceback.format_exc())
            self._link_ready.emit([], "", "%s\n(details in %s)" % (str(e)[-300:], file))

    def _receive_link(self, items, playlist_name, error):
        self.b_load.setEnabled(True)
        if error:
            self.msg.setText("Error reading the link: " + error)
            return
        folder = safe_folder(playlist_name) if playlist_name else ""
        for d in items:
            self.m.create(kind="link", url=d["url"], artist=d["artist"], title=d["title"], source=d["source"],
                         dur=d["dur"], folder=folder, cover_url=d.get("cover_url", ""))
        if playlist_name:
            self.msg.setText("Playlist “%s”: %d songs, they will be saved in the folder “%s”. Check the names and click "
                             "Download all." % (playlist_name, len(items), folder))
        else:
            self.msg.setText("Song loaded. Check the name and click Download all.")
        self.link.clear()


# ============================================================ settings
class SettingsPage(QWidget):
    _log = Signal(str)
    _done_sig = Signal(object, str)
    request_scan = Signal()
    ask_restart = Signal()
    options_changed = Signal()

    COLOR_CHOICES = (("#22d760", "Green"), ("#3b9cff", "Blue"), ("#a66bff", "Purple"), ("#ff5fa2", "Pink"),
             ("#ff8a3d", "Orange"), ("#ff4d4d", "Red"), ("#18d1c4", "Teal"))

    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 8, 34, 14)
        lay.setSpacing(10)
        lay.addWidget(label("Settings", "Title"))
        self.info = label("", "Muted", True)
        lay.addWidget(self.info)
        b = QHBoxLayout()
        self.b_update = QPushButton("  Update / install everything")
        self.b_update.setObjectName("Primary")
        self.b_update.setIcon(icon("download", COLORS["on_accent"], 18))
        self.b_update.clicked.connect(self.refresh)
        b_m = QPushButton("Open music folder")
        b_m.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.DIR_MUSIC)))
        b_e = QPushButton("Open errors folder")
        b_e.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.DIR_ERRORS)))
        b_s = QPushButton("Rescan library")
        b_s.clicked.connect(self.request_scan.emit)
        for w in (self.b_update, b_m, b_e, b_s):
            b.addWidget(w)
        b.addStretch()
        lay.addLayout(b)
        self._build_options(lay)
        lay.addWidget(label("The Update button installs what is missing (deno, ffmpeg) and updates yt-dlp, which is what "
                             "usually breaks when YouTube changes. Everything stays inside the app folder.", "Muted", True))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        lay.addWidget(self.log, 1)
        self._log.connect(lambda t: self.log.appendPlainText(t))
        self._done_sig.connect(self._finished)
        self.update_info()

    # ---- options
    def _build_options(self, lay):
        lay.addWidget(label("Your music", "Section"))
        l1 = QHBoxLayout()
        b_folder = QPushButton("Choose music folder...")
        b_folder.clicked.connect(self.choose_folder)
        b_default = QPushButton("Use the default folder")
        b_default.clicked.connect(self.default_folder)
        l1.addWidget(b_folder)
        l1.addWidget(b_default)
        l1.addStretch()
        lay.addLayout(l1)
        lay.addWidget(label("Appearance", "Section"))
        l2 = QHBoxLayout()
        l2.addWidget(label("Accent color:", "Muted"))
        for hexa, name in self.COLOR_CHOICES:
            b = QPushButton()
            b.setFixedSize(26, 26)
            b.setToolTip(name)
            b.setCursor(Qt.PointingHandCursor)
            border = "2px solid #ffffff" if hexa.lower() == COLORS["accent"].lower() else "2px solid transparent"
            b.setStyleSheet("QPushButton{background:%s;border:%s;border-radius:13px;padding:0;}" % (hexa, border))
            b.clicked.connect(lambda _=False, h=hexa: self.change_color(h))
            l2.addWidget(b)
        b_other = QPushButton("Other color...")
        b_other.clicked.connect(self.other_color)
        l2.addWidget(b_other)
        l2.addStretch()
        lay.addLayout(l2)
        lay.addWidget(label("Window", "Section"))
        self.c_background = QCheckBox("When the window is closed, keep playing in the background (icon near the clock, where the Quit button is)")
        self.c_background.setChecked(bool(self.ctx.state.d.get("background", True)))
        self.c_background.toggled.connect(lambda v: self._option("background", v))
        self.c_notice = QCheckBox("Show a notice in the corner of the screen when the song changes while the app is hidden")
        self.c_notice.setChecked(bool(self.ctx.state.d.get("notify_track", True)))
        self.c_notice.toggled.connect(lambda v: self._option("notify_track", v))
        lay.addWidget(self.c_background)
        lay.addWidget(self.c_notice)
        b_shortcut = QPushButton("Create a shortcut to open the app with one click")
        b_shortcut.clicked.connect(self.make_shortcut)
        lay.addWidget(b_shortcut, 0, Qt.AlignLeft)

    def _option(self, track_key, value):
        self.ctx.state.d[track_key] = bool(value)
        self.ctx.state.save()
        self.options_changed.emit()

    def _ask_restart(self, reason):
        r = QMessageBox.question(self, "Restart the app?", reason + "\n\nRestart now? The music resumes where it stopped.")
        if r == QMessageBox.Yes:
            self.ask_restart.emit()

    def choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose your music folder", paths.DIR_MUSIC)
        if not d:
            return
        if not os.access(d, os.R_OK | os.W_OK):
            QMessageBox.warning(self, "Folder without permission", "Cannot read and write in this folder. Choose another one.")
            return
        cfg = paths.read_config()
        cfg["music_folder"] = d
        if not paths.save_config(cfg):
            QMessageBox.warning(self, "Error", "Could not save the configuration.")
            return
        self._ask_restart("New music folder:\n%s\n\nSongs downloaded from now on will also go there. "
                             "Favorites and created playlists only reappear for songs that have the same path inside the folder." % d)

    def default_folder(self):
        cfg = paths.read_config()
        cfg.pop("music_folder", None)
        paths.save_config(cfg)
        self._ask_restart("Going back to the default folder:\n%s" % os.path.join(paths.DIR_APP, "Music"))

    def change_color(self, hexa):
        cfg = paths.read_config()
        cfg["accent"] = hexa
        paths.save_config(cfg)
        self._ask_restart("The accent color was changed.")

    def other_color(self):
        c = QColorDialog.getColor(QColor(COLORS["accent"]), self, "Choose the accent color")
        if c.isValid():
            self.change_color(c.name())

    def make_shortcut(self):
        try:
            made = create_shortcut()
        except Exception:
            file = deps.write_error("shortcut", "create", traceback.format_exc())
            QMessageBox.warning(self, "Could not create the shortcut", "The error was saved in:\n" + file)
            return
        if made:
            QMessageBox.information(self, "Shortcut created", "Created:\n" + "\n".join(made) +
                                    "\n\nIf the file manager asks, mark the shortcut as trusted (Allow execution).")
        else:
            QMessageBox.warning(self, "Shortcut", "Could not write the shortcut.")

    def update_info(self):
        missing = deps.requirements()
        lines = [
            "yt-dlp: %s   |   PyQt5: %s   |   pygame: %s" % (deps.package_version("yt-dlp"),
                                                          deps.package_version("PyQt5"),
                                                          deps.package_version("pygame")),
            "ffmpeg: %s   |   JavaScript: %s" % ("ok" if deps.ffmpeg_dir() else "MISSING",
                                                  ", ".join(deps.js_runtimes()) or "MISSING"),
            "Music: %s" % paths.DIR_MUSIC,
            "Errors: %s" % paths.DIR_ERRORS,
        ]
        if missing:
            lines.append("Missing: %s. Click Update / install everything." % ", ".join(missing))
        self.info.setText("\n".join(lines))

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.b_update.setEnabled(False)
        self.log.clear()
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        res = deps.update_all(lambda t: self._log.emit(t))
        file = ""
        if any(not ok for _n, ok, _d in res):
            detail = "\n\n".join("== %s ==\n%s" % (n, d) for n, ok, d in res if not ok)
            file = deps.write_error("update", "installation", detail)
        self._done_sig.emit(res, file)

    def _finished(self, res, file):
        self.busy = False
        self.b_update.setEnabled(True)
        self.update_info()
        lines = ["%s %s" % ("OK  " if ok else "ERROR", n) for n, ok, _d in res]
        if file:
            QMessageBox.warning(self, "Update finished with errors",
                                "\n".join(lines) + "\n\nThe error was saved in:\n%s\n\nSend this file for analysis." % file)
        else:
            QMessageBox.information(self, "Done", "\n".join(lines) + "\n\nThe app will restart to use the new versions.")
            os.execv(sys.executable, [sys.executable] + sys.argv)
