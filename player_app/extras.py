"""Small pieces: app icon, click-to-open shortcut, new-track notice."""
import os
import subprocess
import sys

from PyQt5.QtCore import QPoint, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout

from . import paths
from .ui_base import COLORS, icon_pixmap


def app_icon():
    return QIcon(icon_pixmap("logo", COLORS["accent"], 64))


def _make_png(dest):
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, 256, 256), 52, 52)
    p.fillPath(path, QColor("#111214"))
    logo = icon_pixmap("logo", COLORS["accent"], 160, 1.0)
    p.drawPixmap(48, 48, logo)
    p.end()
    return pm.save(dest, "PNG")


def _desktop_folder():
    try:
        r = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=3)
        d = r.stdout.strip()
        if d and os.path.isdir(d) and d != os.path.expanduser("~"):
            return d
    except Exception:
        pass
    for name in ("Desktop", "Área de Trabalho", "Área de trabalho"):
        d = os.path.join(os.path.expanduser("~"), name)
        if os.path.isdir(d):
            return d
    return None


def create_shortcut():
    """Create the clickable shortcut (applications menu + desktop). Returns the list of locations created."""
    icon_png = os.path.join(paths.DIR_APP, "icon.png")
    _make_png(icon_png)
    script = os.path.join(paths.ROOT, "play.py")
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=Play\n"
        "Comment=Listen to, search and download music\n"
        'Exec="%s" "%s"\n'
        'Path=%s\n'
        "Icon=%s\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;Player;\n"
        "StartupNotify=false\n" % (sys.executable, script, paths.ROOT, icon_png)
    )
    dests = [os.path.join(os.path.expanduser("~/.local/share/applications"), "play.desktop")]
    area = _desktop_folder()
    if area:
        dests.append(os.path.join(area, "Play.desktop"))
    made = []
    for d in dests:
        try:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with open(d, "w", encoding="utf-8") as f:
                f.write(content)
            os.chmod(d, 0o755)
            made.append(d)
        except OSError:
            pass
    return made


class TrackNotice(QFrame):
    """Small window in the screen corner when the track changes and the app is hidden."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("TrackNotice")
        self.setFixedSize(340, 84)
        self.setStyleSheet("QFrame#TrackNotice{background:#1b1c20;border:1px solid #34363d;border-radius:14px;}")
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 10, 14, 10)
        h.setSpacing(12)
        self.cover = QLabel()
        self.cover.setFixedSize(60, 60)
        h.addWidget(self.cover)
        v = QVBoxLayout()
        v.setSpacing(2)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight:700;font-size:14px;")
        self.artist = QLabel()
        self.artist.setStyleSheet("color:%s;font-size:12px;" % COLORS["muted"])
        v.addStretch()
        v.addWidget(self.title)
        v.addWidget(self.artist)
        v.addStretch()
        h.addLayout(v, 1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def display(self, title, artist, pixmap):
        fm = self.title.fontMetrics()
        self.title.setText(fm.elidedText(title, Qt.ElideRight, 230))
        self.artist.setText(self.artist.fontMetrics().elidedText(artist, Qt.ElideRight, 230))
        self.cover.setPixmap(pixmap)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(QPoint(screen.right() - self.width() - 16, screen.top() + 16))
        self.show()
        self.timer.start(4000)

    def mousePressEvent(self, e):
        self.hide()
