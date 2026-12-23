"""Main window: navigation, player bar, menus and wiring between the modules."""
import os
import sys
import threading
import traceback

from PyQt5.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, QUrl, pyqtSignal as Signal
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QKeySequence
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QShortcut, QButtonGroup, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import search, deps, paths
from .audio import Player
from .library import Library
from .downloads import ACTIVE, DownloadManager
from .state import State
from .extras import TrackNotice, create_shortcut, app_icon
from .naming import track_key, format_time, split_info
from .ui_base import (COLORS, Covers, Context, ClickSlider, draw_cover, icon, icon_pixmap)
from .ui_pages import (SearchPage, SettingsPage, DownloadsPage, HomePage, ListPage, rounded, plural, label)


class MainWindow(QMainWindow):
    _catalog_ready = Signal(str, object, object)
    _yt_ready = Signal(str, object, object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Play")
        self.resize(1280, 780)
        self.setMinimumSize(1100, 680)

        self.state = State()
        self.covers = Covers()
        self.library = Library()
        self.player = Player(self.state.d.get("volume", 70))
        self.player.shuffle = bool(self.state.d.get("shuffle"))
        self.player.repeat = int(self.state.d.get("repeat", 0))
        self._track_keys = set()
        self._active_keys = set()
        self.downloads = DownloadManager(have_it=lambda a, t: track_key(a, t) in self._track_keys)
        self.ctx = Context(self.covers, self.state, self.player, self.library, self.downloads)
        self.ctx.downloads_status = self._download_status
        self.current_playlist = None
        self._current_query = ""
        self._muted_volume = 70
        self._quitting = False
        self._restored = False
        self._restoring = False
        self.setWindowIcon(app_icon())

        self._build()
        self._connect_signals()
        self._build_tray()
        self.notice = TrackNotice()
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(15000)
        self._save_timer.timeout.connect(self._save_session)
        self.player.state_changed.connect(lambda t: self._save_timer.start() if t else self._save_timer.stop())
        self.library.scan()
        self.go("home")
        QTimer.singleShot(900, self._check_requirements)
        QTimer.singleShot(1500, self._shortcut_first_run)

    # ================================================================ construction
    def _build(self):
        root_dir = QWidget()
        root_dir.setObjectName("Root")
        self.setCentralWidget(root_dir)
        col = QVBoxLayout(root_dir)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        col.addLayout(body, 1)
        body.addWidget(self._build_sidebar())
        right_col = QVBoxLayout()
        right_col.setSpacing(0)
        right_col.addWidget(self._build_top())
        self.stack = QStackedWidget()
        self.p_home = HomePage(self.ctx)
        self.p_search = SearchPage(self.ctx)
        self.p_library = ListPage(self.ctx)
        self.p_playlist = ListPage(self.ctx)
        self.p_downloads = DownloadsPage(self.ctx, self.downloads)
        self.p_settings = SettingsPage(self.ctx)
        for p in (self.p_home, self.p_search, self.p_library, self.p_playlist, self.p_downloads, self.p_settings):
            self.stack.addWidget(p)
        right_col.addWidget(self.stack, 1)
        body.addLayout(right_col, 1)
        col.addWidget(self._build_bar())

        self.toast_lbl = QLabel("", root_dir)
        self.toast_lbl.setObjectName("Toast")
        self.toast_lbl.hide()
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.toast_lbl.hide)

    def _build_sidebar(self):
        sb = QWidget()
        sb.setObjectName("Sidebar")
        sb.setFixedWidth(232)
        v = QVBoxLayout(sb)
        v.setContentsMargins(0, 22, 0, 12)
        v.setSpacing(0)
        logo = QLabel()
        logo.setPixmap(icon_pixmap("logo", COLORS["accent"], 30))
        logo.setContentsMargins(22, 0, 0, 0)
        v.addWidget(logo)
        v.addSpacing(26)
        self.nav = {}
        for track_key_, text_value, ic in (("home", "Home", "home"), ("search", "Search", "search"),
                                  ("library", "Library", "library"), ("downloads", "Downloads", "download"),
                                  ("config", "Settings", "settings")):
            b = QPushButton("   " + text_value)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setIcon(icon(ic, COLORS["muted"], 20))
            b.setIconSize(QSize(20, 20))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=track_key_: self.go(c))
            v.addWidget(b)
            self.nav[track_key_] = (b, ic)
        v.addSpacing(16)
        self.playlist_list = QListWidget()
        self.playlist_list.setObjectName("Playlists")
        self.playlist_list.setIconSize(QSize(16, 16))
        self.playlist_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.playlist_list.itemClicked.connect(self._playlist_clicked)
        self.playlist_list.customContextMenuRequested.connect(self._playlist_menu)
        v.addWidget(self.playlist_list, 1)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#1d1e22; margin: 0 16px;")
        v.addWidget(line)
        new_btn = QPushButton("   New playlist")
        new_btn.setObjectName("Nav")
        new_btn.setIcon(icon("add", COLORS["muted"], 20))
        new_btn.setCursor(Qt.PointingHandCursor)
        new_btn.clicked.connect(self.new_playlist)
        v.addWidget(new_btn)
        return sb

    def _build_top(self):
        w = QWidget()
        w.setObjectName("Page")
        w.setFixedHeight(78)
        h = QHBoxLayout(w)
        h.setContentsMargins(34, 20, 34, 12)
        self.field = QLineEdit()
        self.field.setPlaceholderText("Search songs, artists...")
        self.field.setMaximumWidth(520)
        self.field.addAction(icon("search", COLORS["muted"], 18), QLineEdit.LeadingPosition)
        self.field.setClearButtonEnabled(True)
        self.field.returnPressed.connect(lambda: self.run_search(self.field.text()))
        h.addWidget(self.field, 1)
        h.addStretch(1)
        self.chip = QPushButton()
        self.chip.setObjectName("Chip")
        self.chip.setIcon(icon("download", COLORS["accent"], 16))
        self.chip.setCursor(Qt.PointingHandCursor)
        self.chip.clicked.connect(lambda: self.go("downloads"))
        self.chip.hide()
        h.addWidget(self.chip)
        return w

    def _icon_btn(self, name, size=22, hint=""):
        b = QPushButton()
        b.setObjectName("Icon")
        b.setIcon(icon(name, COLORS["text"], size))
        b.setIconSize(QSize(size, size))
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(hint)
        b.setFixedSize(size + 14, size + 14)
        return b

    def _build_bar(self):
        bar = QWidget()
        bar.setObjectName("Bar")
        bar.setFixedHeight(92)
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 8, 20, 8)
        # left
        left_part = QHBoxLayout()
        left_part.setSpacing(12)
        self.b_cover = QLabel()
        self.b_cover.setFixedSize(56, 56)
        self.b_cover.setPixmap(rounded(self.covers.placeholder(56), 56, 8))
        tv = QVBoxLayout()
        tv.setSpacing(2)
        tv.addStretch()
        self.b_title = QLabel("Nothing playing")
        self.b_title.setStyleSheet("font-weight:600;")
        self.b_artist = label("", "Muted")
        tv.addWidget(self.b_title)
        tv.addWidget(self.b_artist)
        tv.addStretch()
        self.b_fav = self._icon_btn("heart_o", 20, "Favorite")
        left_part.addWidget(self.b_cover)
        left_part.addLayout(tv)
        left_part.addWidget(self.b_fav)
        left_panel = QWidget()
        left_panel.setFixedWidth(330)
        left_panel.setLayout(left_part)
        left_part.setContentsMargins(0, 0, 0, 0)
        h.addWidget(left_panel)
        # center
        cen = QVBoxLayout()
        cen.setSpacing(4)
        ctrl = QHBoxLayout()
        ctrl.setSpacing(10)
        ctrl.addStretch()
        self.b_shuffle = self._icon_btn("shuffle", 20, "Shuffle")
        self.b_prev = self._icon_btn("prev", 24, "Previous")
        self.b_play = QPushButton()
        self.b_play.setFixedSize(44, 44)
        self.b_play.setCursor(Qt.PointingHandCursor)
        self.b_play.setStyleSheet("QPushButton{background:%s;border:none;border-radius:22px;}"
                                  "QPushButton:hover{background:%s;}" % (COLORS["accent"], COLORS["accent_hover"]))
        self.b_play.setIconSize(QSize(24, 24))
        self.b_next = self._icon_btn("next", 24, "Next")
        self.b_repeat = self._icon_btn("repeat", 20, "Repeat")
        for w in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            ctrl.addWidget(w)
        ctrl.addStretch()
        prog = QHBoxLayout()
        prog.setSpacing(10)
        self.t_current = label("0:00", "Muted")
        self.t_total = label("0:00", "Muted")
        self.t_current.setFixedWidth(40)
        self.t_current.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.prog = ClickSlider()
        self.prog.setRange(0, 1)
        prog.addWidget(self.t_current)
        prog.addWidget(self.prog, 1)
        prog.addWidget(self.t_total)
        cen.addLayout(ctrl)
        cen.addLayout(prog)
        h.addLayout(cen, 1)
        # right
        dir_ = QHBoxLayout()
        dir_.setSpacing(6)
        dir_.addStretch()
        self.b_vol = self._icon_btn("volume", 20, "Volume")
        self.vol = ClickSlider()
        self.vol.setRange(0, 100)
        self.vol.setValue(int(self.state.d.get("volume", 70)))
        self.vol.setFixedWidth(110)
        self.b_queue = self._icon_btn("queue", 20, "Play queue")
        dir_.addWidget(self.b_vol)
        dir_.addWidget(self.vol)
        dir_.addWidget(self.b_queue)
        right_panel = QWidget()
        right_panel.setFixedWidth(280)
        right_panel.setLayout(dir_)
        dir_.setContentsMargins(0, 0, 0, 0)
        h.addWidget(right_panel)
        self._update_bar_icons()
        return bar

    # ================================================================ connections
    def _connect_signals(self):
        r = self.player
        r.track_changed.connect(self._track_changed)
        r.state_changed.connect(lambda _t: self._update_bar_icons())
        r.position.connect(self._position)
        r.error.connect(lambda m: self.toast(m))
        r.queue_changed.connect(self._queue_changed)
        self.b_play.clicked.connect(r.toggle)
        self.b_next.clicked.connect(r.next_track)
        self.b_prev.clicked.connect(r.previous)
        self.b_shuffle.clicked.connect(self._toggle_shuffle)
        self.b_repeat.clicked.connect(self._toggle_repeat)
        self.b_fav.clicked.connect(self._current_fav)
        self.b_queue.clicked.connect(self._show_queue)
        self.b_vol.clicked.connect(self._mute)
        self.vol.valueChanged.connect(self._volume)
        self.prog.moving.connect(lambda v: self.t_current.setText(format_time(v / 1000)))
        self.prog.released.connect(r.seek)

        self.library.updated.connect(self._library_updated)
        self.library.progress.connect(lambda t: self.toast(t))
        self.downloads.item_changed.connect(self._download_changed)
        self.downloads.done.connect(self._download_done)
        self.downloads.notice.connect(self.toast)
        self.covers.loaded.connect(self._repaint)
        self.p_downloads.toast.connect(self.toast)
        self.p_settings.request_scan.connect(self.library.scan)

        self.p_home.play_track.connect(lambda f, lst: self._play_track_at(f, lst))
        self.p_home.open_playlist.connect(self.open_playlist)
        self.p_library.play_all.connect(lambda a: self._play_all(self.p_library, a))
        self.p_playlist.play_all.connect(lambda a: self._play_all(self.p_playlist, a))
        for items_list, where in ((self.p_library.items_list, "bib"), (self.p_playlist.items_list, "pl"), (self.p_search.l_lib, "search")):
            items_list.play.connect(lambda row, l=items_list: self.player.play_list(l.track_model.items, row))
            items_list.action.connect(lambda row, l=items_list: self._fav_line(l, row))
            items_list.menu.connect(lambda row, pos, l=items_list, o=where: self._library_menu(l, row, pos, o))
        for items_list, kind in ((self.p_search.l_cat, "cat"), (self.p_search.l_yt, "yt")):
            items_list.play.connect(lambda row, l=items_list, t=kind: self._search_action(l, row, t))
            items_list.action.connect(lambda row, l=items_list, t=kind: self._search_action(l, row, t))
            items_list.menu.connect(lambda row, pos, l=items_list, t=kind: self._search_menu(l, row, pos, t))
        self._catalog_ready.connect(self._receive_catalog)
        self._yt_ready.connect(self._receive_youtube)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=r.next_track)
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=r.previous)
        # space bar = play/pause (text fields still type normally)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.player.toggle)
        self.p_settings.ask_restart.connect(self.restart)
        self.p_settings.options_changed.connect(self._options_changed)

    def _focus_search(self):
        self.field.setFocus()
        self.field.selectAll()

    # ================================================================ navigation
    def go(self, name):
        page = {"home": self.p_home, "search": self.p_search, "library": self.p_library,
                  "downloads": self.p_downloads, "config": self.p_settings, "playlist": self.p_playlist}[name]
        self.stack.setCurrentWidget(page)
        for k, (b, ic) in self.nav.items():
            active = (k == name)
            b.setChecked(active)
            b.setIcon(icon(ic, COLORS["accent"] if active else COLORS["muted"], 20))
        if name != "playlist":
            self.playlist_list.clearSelection()
        if name == "home":
            self.update_home()
        elif name == "library":
            self.show_library()
        elif name == "config":
            self.p_settings.update_info()

    def show_library(self):
        f = self.library.all_tracks()
        self.p_library.set_items("Library", plural(len(f)), f,
                           "No songs yet.\nDownload from the Search or Downloads tab, or put mp3 files in:\n%s" % paths.DIR_MUSIC)

    def _playlist_tracks(self, kind, name):
        if kind == "fav":
            return self.library.by_rel(self.state.d["favorites"])
        if kind == "folder":
            return self.library.folders().get(name, [])
        return self.library.by_rel(self.state.d["playlists"].get(name, []))

    def open_playlist(self, name, kind=None):
        if kind is None:
            kind = "fav" if name == "Favorites" else ("mine" if name in self.state.d["playlists"] else "folder")
        self.current_playlist = (kind, name)
        f = self._playlist_tracks(kind, name)
        sub = plural(len(f)) + ("  •  folder on this computer" if kind == "folder" else "")
        self.p_playlist.set_items(name, sub, f, "This playlist is empty.\nUse the three dots on a song and choose “Add to playlist”."
                          if kind == "mine" else "No songs here yet.")
        self.go("playlist")
        for i in range(self.playlist_list.count()):
            it = self.playlist_list.item(i)
            if it.data(Qt.UserRole) == (kind, name):
                self.playlist_list.setCurrentItem(it)

    def _playlist_clicked(self, item):
        kind, name = item.data(Qt.UserRole)
        self.open_playlist(name, kind)

    def update_sidebar(self):
        self.playlist_list.clear()

        def header(text_value):
            it = QListWidgetItem(text_value)
            it.setFlags(Qt.NoItemFlags)
            f = QFont()
            f.setPixelSize(11)
            f.setBold(True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
            it.setFont(f)
            it.setForeground(QColor(COLORS["muted"]))
            self.playlist_list.addItem(it)

        def line(kind, name):
            it = QListWidgetItem(icon("heart" if kind == "fav" else ("folder" if kind == "folder" else "queue"), COLORS["muted"], 16), "  " + name)
            it.setData(Qt.UserRole, (kind, name))
            self.playlist_list.addItem(it)

        header("PLAYLISTS")
        line("fav", "Favorites")
        for n in sorted(self.state.d["playlists"], key=str.lower):
            line("mine", n)
        folders = sorted(self.library.folders(), key=str.lower)
        if folders:
            header("ALBUMS")
            for n in folders:
                line("folder", n)

    def _playlist_menu(self, pos):
        it = self.playlist_list.itemAt(pos)
        if not it:
            return
        kind, name = it.data(Qt.UserRole)
        if kind != "mine":
            return
        m = QMenu(self)
        a = m.addAction("Delete playlist “%s”" % name)
        if m.exec_(self.playlist_list.mapToGlobal(pos)) == a:
            if QMessageBox.question(self, "Delete playlist", "Delete the playlist “%s”? The songs are not deleted." % name) == QMessageBox.Yes:
                self.state.delete_playlist(name)
                self.update_sidebar()
                self.go("home")

    def new_playlist(self, _=False, add_rel=None):
        name, ok = QInputDialog.getText(self, "New playlist", "Playlist name:")
        if not ok or not name.strip():
            return None
        if not self.state.new_playlist(name):
            self.toast("A playlist with that name already exists.")
            return None
        name = name.strip()
        if add_rel:
            self.state.add_to_playlist(name, add_rel)
        self.update_sidebar()
        self.toast("Playlist “%s” created." % name)
        return name

    def update_home(self):
        rec = self.library.by_rel(self.state.d["recent"])[:8]
        pls = []
        fav = self.library.by_rel(self.state.d["favorites"])
        if fav:
            pls.append(("Favorites", fav, "heart"))
        for n, f in sorted(self.library.folders().items()):
            pls.append((n, f, "folder"))
        for n in sorted(self.state.d["playlists"]):
            pls.append((n, self.library.by_rel(self.state.d["playlists"][n]), "queue"))
        if not rec and self.library.tracks:
            rec = self.library.all_tracks()[:8]
        self.p_home.refresh(rec, pls)

    def _update_visible(self):
        current = self.stack.currentWidget()
        if current is self.p_home:
            self.update_home()
        elif current is self.p_library:
            self.show_library()
        elif current is self.p_playlist and self.current_playlist:
            self.open_playlist(self.current_playlist[1], self.current_playlist[0])

    def _library_updated(self):
        if not self._restored and not self.library.scanning:
            self._restored = True
            self._restore_session()
        self._track_keys = self.library.track_keys()
        self.update_sidebar()
        self._update_visible()
        # mark already-downloaded results in search
        for items_list in (self.p_search.l_cat,):
            for it in items_list.track_model.items:
                it["in_library"] = track_key(it["artist"], it["title"]) in self._track_keys
            items_list.viewport().update()

    # ================================================================ playback
    def _play_track_at(self, f, items_list):
        items_list = list(items_list)
        idx = next((i for i, x in enumerate(items_list) if x.get("rel") == f.get("rel")), 0)
        self.player.play_list(items_list, idx)

    def _play_all(self, page, shuffle):
        items = page.items_list.track_model.items
        if not items:
            return
        self.player.set_shuffle(shuffle)
        self._update_bar_icons()
        self.player.play_list(items, 0)

    def _track_changed(self, f):
        self.b_title.setText(self._short(f.get("title", ""), 30))
        self.b_artist.setText(self._short(f.get("artist", ""), 34))
        self.b_cover.setPixmap(rounded(self.covers.local(f, 56), 56, 8))
        self.prog.setRange(0, max(1, int((f.get("dur") or 0) * 1000)))
        self.t_total.setText(format_time(f.get("dur") or 0))
        self.setWindowTitle("%s - %s" % (f.get("artist", ""), f.get("title", "")) if f.get("artist") else f.get("title", ""))
        if self._restoring:
            self._update_bar_icons()
            return
        if f.get("rel"):
            self.state.register_recent(f["rel"])
        self._update_bar_icons()
        self._repaint()
        if self.stack.currentWidget() is self.p_home:
            self.update_home()
        if getattr(self, "tray", None):
            self.tray.setToolTip("%s - %s" % (f.get("artist", ""), f.get("title", "")))
        if (self.state.d.get("notify_track", True) and not self.isActiveWindow()
                and (self.isHidden() or self.isMinimized() or not self.isActiveWindow())):
            self.notice.display(f.get("title", ""), f.get("artist", ""), rounded(self.covers.local(f, 60), 60, 8))

    @staticmethod
    def _short(t, n):
        return t if len(t) <= n else t[: n - 1] + "…"

    def _position(self, ms, total):
        if not self.prog.dragging:
            if self.prog.maximum() != max(1, total):
                self.prog.setRange(0, max(1, total))
            self.prog.setValue(min(ms, max(1, total)))
            self.t_current.setText(format_time(ms / 1000))

    def _update_bar_icons(self):
        r = self.player
        self.b_play.setIcon(icon("pause" if r.playing else "play", COLORS["on_accent"], 24))
        self.b_shuffle.setIcon(icon("shuffle", COLORS["accent"] if r.shuffle else COLORS["muted"], 20))
        self.b_repeat.setIcon(icon("repeat_one" if r.repeat == 2 else "repeat", COLORS["accent"] if r.repeat else COLORS["muted"], 20))
        rel = r.current.get("rel") if r.current else None
        fav = bool(rel and self.state.is_favorite(rel))
        self.b_fav.setIcon(icon("heart" if fav else "heart_o", COLORS["accent"] if fav else COLORS["muted"], 20))
        v = self.vol.value()
        self.b_vol.setIcon(icon("volume_off" if v == 0 else ("volume_low" if v < 40 else "volume"), COLORS["muted"], 20))
        self._repaint()

    def _repaint(self):
        for l in (self.p_library.items_list, self.p_playlist.items_list, self.p_search.l_lib, self.p_search.l_cat, self.p_search.l_yt):
            l.viewport().update()

    def _toggle_shuffle(self):
        self.player.set_shuffle(not self.player.shuffle)
        self._update_bar_icons()

    def _toggle_repeat(self):
        self.player.set_repeat(self.player.repeat + 1)
        self._update_bar_icons()
        self.toast(["Repeat: off", "Repeat: all", "Repeat: this song"][self.player.repeat])

    def _volume(self, v):
        self.player.set_volume(v)
        self._update_bar_icons()

    def _mute(self):
        if self.vol.value() > 0:
            self._muted_volume = self.vol.value()
            self.vol.setValue(0)
        else:
            self.vol.setValue(self._muted_volume or 70)

    def _current_fav(self):
        rel = self.player.current.get("rel") if self.player.current else None
        if rel:
            self.state.toggle_favorite(rel)
            self._update_bar_icons()
            self._update_visible()

    def _fav_line(self, items_list, row):
        it = items_list.item(row)
        if it and it.get("rel"):
            self.state.toggle_favorite(it["rel"])
            self._update_bar_icons()
            if self.current_playlist and self.current_playlist[0] == "fav" and self.stack.currentWidget() is self.p_playlist:
                self._update_visible()

    def _queue_changed(self):
        if getattr(self, "_queue_dlg", None) and self._queue_dlg.isVisible():
            self._fill_queue()

    def _show_queue(self):
        d = QDialog(self, Qt.Popup)
        d.setFixedSize(380, 420)
        v = QVBoxLayout(d)
        v.addWidget(label("Play queue", "Section"))
        self._queue_list = QListWidget()
        self._queue_list.setDragDropMode(QAbstractItemView.InternalMove)
        self._queue_list.setDefaultDropAction(Qt.MoveAction)
        self._queue_list.model().rowsMoved.connect(self._queue_moved)
        v.addWidget(self._queue_list, 1)
        v.addWidget(label("Drag to reorder. Double-click to play.", "Muted"))
        self._queue_dlg = d
        self._fill_queue()
        self._queue_list.itemDoubleClicked.connect(lambda it: (self.player.skip_to(self._queue_list.row(it))))
        p = self.b_queue.mapToGlobal(QPoint(0, 0))
        d.move(p.x() + self.b_queue.width() - 380, p.y() - 430)
        d.show()

    def _queue_moved(self, _parent, home, _done_sig, _dest, dest_line):
        final_idx = dest_line - 1 if dest_line > home else dest_line
        self.player.move_item(home, final_idx)
        QTimer.singleShot(0, self._fill_queue)

    def _fill_queue(self):
        self._queue_list.clear()
        for i, f in enumerate(self.player.tracks_in_order()):
            mark = "▶  " if i == self.player.pos else "     "
            self._queue_list.addItem("%s%s — %s" % (mark, f.get("title", ""), f.get("artist", "")))
        if 0 <= self.player.pos < self._queue_list.count():
            self._queue_list.setCurrentRow(self.player.pos)

    # ================================================================ menus
    def _library_menu(self, items_list, row, pos, where):
        it = items_list.item(row)
        if not it:
            return
        m = QMenu(self)
        act_play = m.addAction("Play now")
        act_next = m.addAction("Play next")
        act_queue = m.addAction("Add to queue")
        m.addSeparator()
        fav = self.state.is_favorite(it["rel"])
        act_fav = m.addAction("Remove from favorites" if fav else "Favorite")
        sub = m.addMenu("Add to playlist")
        playlist_actions = {}
        for name in sorted(self.state.d["playlists"]):
            playlist_actions[sub.addAction(name)] = name
        if playlist_actions:
            sub.addSeparator()
        act_new = sub.addAction("New playlist...")
        act_rem = None
        if where == "pl" and self.current_playlist and self.current_playlist[0] == "mine":
            act_rem = m.addAction("Remove from this playlist")
        m.addSeparator()
        act_folder = m.addAction("Open file location")
        act_del = m.addAction("Delete file from computer...")
        esc = m.exec_(pos)
        if esc is None:
            return
        if esc == act_play:
            self.player.play_list(items_list.track_model.items, row)
        elif esc == act_next:
            self.player.play_next(it)
            self.toast("Will play next.")
        elif esc == act_queue:
            self.player.add_to_queue(it)
            self.toast("Added to queue.")
        elif esc == act_fav:
            self.state.toggle_favorite(it["rel"])
            self._update_bar_icons()
            self._update_visible()
        elif esc in playlist_actions:
            self.state.add_to_playlist(playlist_actions[esc], it["rel"])
            self.toast("Added to playlist “%s”." % playlist_actions[esc])
        elif esc == act_new:
            name = self.new_playlist(add_rel=it["rel"])
            if name:
                self.toast("Added to playlist “%s”." % name)
        elif act_rem is not None and esc == act_rem:
            self.state.remove_from_playlist(self.current_playlist[1], it["rel"])
            self._update_visible()
        elif esc == act_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(it["path"])))
        elif esc == act_del:
            self._delete(it)

    def _delete(self, it):
        if self.player.current.get("rel") == it["rel"]:
            self.toast("This song is playing. Stop it before deleting.")
            return
        r = QMessageBox.question(self, "Delete file", "Delete from this computer?\n\n%s - %s\n\nThis cannot be undone." % (it["artist"], it["title"]))
        if r != QMessageBox.Yes:
            return
        try:
            os.remove(it["path"])
        except OSError as e:
            self.toast("Could not delete: %s" % e)
            return
        self.state.forget(it["rel"])
        self.library.remove_item(it["rel"])
        self.toast("File deleted.")

    def _search_menu(self, items_list, row, pos, kind):
        it = items_list.item(row)
        if not it:
            return
        m = QMenu(self)
        in_lib = it.get("in_library")
        act_download = m.addAction("Play (already in library)" if in_lib else "Download")
        act_copy = act_open = None
        if kind == "yt":
            act_copy = m.addAction("Copy link")
            act_open = m.addAction("Open in browser")
        else:
            act_copy = m.addAction("Copy name")
            if it.get("link"):
                act_open = m.addAction("Open in %s" % it.get("source", "site"))
        esc = m.exec_(pos)
        if esc is None:
            return
        if esc == act_download:
            self._search_action(items_list, row, kind)
        elif esc == act_copy:
            QGuiApplication.clipboard().setText(it["url"] if kind == "yt" else "%s - %s" % (it["artist"], it["title"]))
            self.toast("Copied.")
        elif esc == act_open:
            QDesktopServices.openUrl(QUrl(it["url"] if kind == "yt" else it["link"]))

    def _search_action(self, items_list, row, kind):
        it = items_list.item(row)
        if not it:
            return
        if kind == "cat":
            k = track_key(it["artist"], it["title"])
            if it.get("in_library") or k in self._track_keys:
                f = next((x for x in self.library.tracks.values() if track_key(x["artist"], x["title"]) == k), None)
                if f:
                    self.player.play_list([f], 0)
                    return
            if k in self._active_keys:
                self.toast("Already in the download queue.")
                return
            i = self.downloads.create(kind="catalog", artist=it["artist"], title=it["title"], album=it.get("album", ""),
                                     cover_url=it.get("cover_url", ""), dur=it.get("dur", 0), source=it.get("source", "catalog"))
            name = "%s - %s" % (it["artist"], it["title"])
        else:
            a, t, source = split_info({"title": it["title"], "channel": it.get("channel", "")})
            k = track_key(a, t)
            if k in self._track_keys:
                self.toast("This song seems to be in the library already.")
                return
            if k in self._active_keys:
                self.toast("Already in the download queue.")
                return
            i = self.downloads.create(kind="link", url=it["url"], artist=a, title=t, source=source, dur=it.get("dur", 0))
            name = "%s - %s" % (a, t) if a else t
        self.downloads.enqueue([i])
        self.toast("Added to download queue: %s" % name)

    # ================================================================ search
    def run_search(self, text_value):
        text_value = text_value.strip()
        if not text_value:
            return
        self._current_query = text_value
        self.p_search.begin(text_value)
        local = self.library.search_tracks(text_value)
        self.p_search.set_local(local)
        self.p_search.show_tab(0 if local else 1)
        self.go("search")
        threading.Thread(target=self._catalog_thread, args=(text_value,), daemon=True).start()
        threading.Thread(target=self._youtube_thread, args=(text_value,), daemon=True).start()

    def _catalog_thread(self, q):
        try:
            items, error = search.search_catalog(q)
        except Exception as e:
            items, error = [], str(e)
        self._catalog_ready.emit(q, items, error)

    def _youtube_thread(self, q):
        try:
            items, error = search.search_youtube(q, 15), None
        except Exception as e:
            deps.write_error("search_youtube", q, traceback.format_exc())
            items, error = [], str(e)
        self._yt_ready.emit(q, items, error)

    def _receive_catalog(self, q, items, error):
        if q != self._current_query:
            return
        for it in items:
            it["in_library"] = track_key(it["artist"], it["title"]) in self._track_keys
        self.p_search.set_catalog(items, error)
        if error and not items:
            deps.write_error("search_catalog", q, str(error))

    def _receive_youtube(self, q, items, error):
        if q != self._current_query:
            return
        self.p_search.set_youtube(items, error)

    # ================================================================ downloads
    def _download_status(self, it):
        return "queued" if track_key(it.get("artist", ""), it.get("title", "")) in self._active_keys else ""

    def _download_changed(self, i):
        self._active_keys = {track_key(x["artist"], x["title"]) for x in self.downloads.items.values() if x["state"] in ACTIVE}
        n = self.downloads.active_items()
        if n:
            self.chip.setText("  %d download%s" % (n, "" if n == 1 else "s"))
            self.chip.show()
        else:
            self.chip.hide()
        self.p_search.l_cat.viewport().update()

    def _download_done(self, filepath):
        f = self.library.add(filepath)
        if f:
            self.toast("Downloaded: %s - %s" % (f["artist"], f["title"]))

    # ================================================================ utilities
    def toast(self, msg):
        self.toast_lbl.setText(msg)
        self.toast_lbl.adjustSize()
        root_dir = self.centralWidget()
        self.toast_lbl.move((root_dir.width() - self.toast_lbl.width()) // 2, root_dir.height() - 92 - self.toast_lbl.height() - 16)
        self.toast_lbl.show()
        self.toast_lbl.raise_()
        self.toast_timer.start(3200)

    def _check_requirements(self):
        missing = deps.requirements()
        if missing:
            r = QMessageBox.question(self, "Install what is missing?",
                                     "Missing: %s\n\nInstall now? Requires internet. Everything stays inside the app folder." % ", ".join(missing))
            if r == QMessageBox.Yes:
                self.go("config")
                self.p_settings.refresh()

    # ================================================================ resume, tray, quit
    def _save_session(self):
        r = self.player
        tracks = r.tracks_in_order()
        rels = [f.get("rel") for f in tracks]
        if r.current and r.current.get("rel") and all(rels) and 0 <= r.pos < len(rels):
            if len(rels) > 600:  # huge queue: keep only a window around the current track
                a = max(0, r.pos - 100)
                rels, pos = rels[a:a + 600], r.pos - a
            else:
                pos = r.pos
            self.state.d["resume"] = {"queued": rels, "pos": pos, "ms": int(r.position_ms())}
        self.state.d["volume"] = self.vol.value()
        self.state.d["shuffle"] = r.shuffle
        self.state.d["repeat"] = r.repeat
        self.state.save()

    def _restore_session(self):
        d = self.state.d.get("resume")
        if not d or self.player.current:
            return
        try:
            tracks, pos = [], int(d.get("pos", 0))
            current_rel = d["queued"][pos] if 0 <= pos < len(d["queued"]) else None
            for i, rel in enumerate(d["queued"]):
                f = self.library.tracks.get(rel)
                if f:
                    tracks.append(f)
                elif i < pos:
                    pos -= 1
            idx = next((i for i, f in enumerate(tracks) if f["rel"] == current_rel), None)
            if idx is None:
                return
            self._restoring = True
            try:
                self.player.restore(tracks, idx, int(d.get("ms", 0)))
            finally:
                self._restoring = False
        except Exception:
            deps.write_error("resume", "restore", traceback.format_exc())

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        t = QSystemTrayIcon(app_icon(), self)
        t.setToolTip("Play")
        m = QMenu()
        m.addAction("Open Play", self._show_window)
        m.addSeparator()
        m.addAction("Play / Pause", self.player.toggle)
        m.addAction("Next", self.player.next_track)
        m.addAction("Previous", self.player.previous)
        m.addSeparator()
        m.addAction("Quit", self.quit_app)
        t.setContextMenu(m)
        t.activated.connect(lambda reason: self._toggle_window() if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self._tray_menu = m
        t.show()
        self.tray = t

    def _tray_active(self):
        return bool(self.tray and self.tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable())

    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _toggle_window(self):
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            self.hide()
        else:
            self._show_window()

    def _options_changed(self):
        pass

    def quit_app(self):
        self._quitting = True
        self.close()

    def _shutdown(self):
        self._save_session()
        self.player.stop()
        if self.tray:
            self.tray.hide()
        self.notice.hide()

    def restart(self):
        self._shutdown()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    def _shortcut_first_run(self):
        if self.state.d.get("shortcut_created"):
            return
        self.state.d["shortcut_created"] = True
        self.state.save()
        try:
            made = create_shortcut()
            if made:
                self.toast("Created the “Play” shortcut (menu and desktop).")
        except Exception:
            deps.write_error("shortcut", "create", traceback.format_exc())

    def closeEvent(self, e):
        if not self._quitting and self.state.d.get("background", True) and self._tray_active():
            self._save_session()
            e.ignore()
            self.hide()
            if not self.state.d.get("tray_hint"):
                self.state.d["tray_hint"] = True
                self.state.save()
                self.tray.showMessage("Play", "Still playing in the background. To quit completely, use the tray icon and choose Quit.",
                                      QSystemTrayIcon.Information, 5000)
            return
        self._shutdown()
        e.accept()
        QApplication.instance().quit()
