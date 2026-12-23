"""UI entry point."""
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QPalette
from PyQt5.QtWidgets import QApplication

from .ui_base import COLORS, QSS


def dark_palette():
    p = QPalette()
    palette_map = {
        QPalette.Window: "#15161a", QPalette.WindowText: COLORS["text"], QPalette.Base: "#1a1b1e",
        QPalette.AlternateBase: "#141518", QPalette.Text: COLORS["text"], QPalette.Button: "#1d1e22",
        QPalette.ButtonText: COLORS["text"], QPalette.Highlight: COLORS["accent2"], QPalette.HighlightedText: "#ffffff",
        QPalette.ToolTipBase: "#1b1c20", QPalette.ToolTipText: COLORS["text"], QPalette.PlaceholderText: COLORS["muted"],
    }
    for role, color in palette_map.items():
        p.setColor(role, QColor(color))
    return p


def create_app(argv):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(argv)
    app.setApplicationName("Play")
    app.setQuitOnLastWindowClosed(False)  # closing the window hides it to the tray; the app decides when to quit
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    f = QFont()
    f.setPixelSize(14)
    app.setFont(f)
    app.setStyleSheet(QSS)
    return app


def _install_error_hook():
    """PyQt5 aborts the program on unhandled errors; here they are written to a file in the Errors folder."""
    import traceback
    from . import deps

    seen = set()

    def hook(kind, value, tb):
        track_key = (kind.__name__, str(value)[:80])
        if track_key in seen:  # the same error repeated does not fill up the folder
            return
        seen.add(track_key)
        text_value = "".join(traceback.format_exception(kind, value, tb))
        try:
            deps.write_error("interface", kind.__name__, text_value)
        except Exception:
            pass
        sys.stderr.write(text_value)

    sys.excepthook = hook


def main():
    _install_error_hook()
    app = create_app(sys.argv)
    from .window import MainWindow
    j = MainWindow()
    j.show()
    sys.exit(app.exec_())
