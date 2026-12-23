"""Library: reads the songs in the folder, with tags and covers (cached thumbnails)."""
import hashlib
import json
import os
import re
import threading

from PyQt5.QtCore import QObject, Qt, pyqtSignal as Signal
from PyQt5.QtGui import QImage

from . import paths
from .naming import track_key

EXTS = {".mp3", ".flac", ".ogg", ".wav"}  # formats the audio engine can play


def _first_item(value_list):
    if not value_list:
        return ""
    v = value_list[0]
    return str(v).strip()


def _mp3_tags(filepath):
    from mutagen.mp3 import MP3
    a = MP3(filepath)
    t = a.tags
    title = artist = album = ""
    cover = None
    if t is not None:
        title = _first_item(t.get("TIT2").text) if t.get("TIT2") else ""
        artist = _first_item(t.get("TPE1").text) if t.get("TPE1") else ""
        album = _first_item(t.get("TALB").text) if t.get("TALB") else ""
        apics = t.getall("APIC")
        if apics:
            cover = apics[0].data
    return title, artist, album, a.info.length, cover


def _other_tags(filepath):
    import mutagen
    a = mutagen.File(filepath)
    if a is None:
        return "", "", "", 0, None
    dur = getattr(a.info, "length", 0) or 0
    title = artist = album = ""
    cover = None
    try:
        e = mutagen.File(filepath, easy=True)
        if e is not None and e.tags:
            title = _first_item(e.tags.get("title"))
            artist = _first_item(e.tags.get("artist"))
            album = _first_item(e.tags.get("album"))
    except Exception:
        pass
    pics = getattr(a, "pictures", None)  # FLAC
    if pics:
        cover = pics[0].data
    return title, artist, album, dur, cover


def make_thumbnail(payload, dest):
    img = QImage.fromData(payload)
    if img.isNull():
        return False
    side = min(img.width(), img.height())
    img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
    img = img.scaled(240, 240, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return img.save(dest, "JPG", 88)


def filename(filepath):
    base = os.path.splitext(os.path.basename(filepath))[0]
    if " - " in base:
        a, t = base.split(" - ", 1)
        return a.strip(), t.strip()
    return "", base.strip()


def read_track(filepath, index_data=None):
    """Returns a track dict or None. 'index_data' is the on-disk cache."""
    try:
        st = os.stat(filepath)
    except OSError:
        return None
    rel = os.path.relpath(filepath, paths.DIR_MUSIC).replace(os.sep, "/")
    if index_data is not None:
        c = index_data.get(rel)
        if c and c.get("mtime") == st.st_mtime and c.get("size") == st.st_size:
            if not c.get("cover") or os.path.exists(os.path.join(paths.DIR_COVERS, c["cover"])):
                return dict(c, path=filepath, rel=rel)
    try:
        if filepath.lower().endswith(".mp3"):
            title, artist, album, dur, cover = _mp3_tags(filepath)
        else:
            title, artist, album, dur, cover = _other_tags(filepath)
    except Exception:
        title = artist = album = ""
        dur, cover = 0, None
    act_name, t_name = filename(filepath)
    title = title or t_name
    artist = artist or act_name
    cover_name = ""
    if cover:
        cover_name = hashlib.sha1(("%s%s%s" % (rel, st.st_mtime, st.st_size)).encode()).hexdigest()[:20] + ".jpg"
        if not make_thumbnail(cover, os.path.join(paths.DIR_COVERS, cover_name)):
            cover_name = ""
    folder = rel.split("/")[0] if "/" in rel else ""
    return {
        "path": filepath, "rel": rel, "title": title, "artist": artist, "album": album,
        "dur": float(dur or 0), "cover": cover_name, "folder": folder,
        "mtime": st.st_mtime, "size": st.st_size,
    }


class Library(QObject):
    updated = Signal()
    progress = Signal(str)
    _result = Signal(object)

    def __init__(self):
        super().__init__()
        self.tracks = {}   # rel -> dict
        self.scanning = False
        self._result.connect(self._receive)

    # ---- reading
    def scan(self):
        if self.scanning:
            return
        self.scanning = True
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            index_data = {}
            try:
                with open(paths.INDEX_FILE, encoding="utf-8") as f:
                    index_data = json.load(f)
            except Exception:
                pass
            files = []
            for root_dir, _dirs, names in os.walk(paths.DIR_MUSIC):
                for n in names:
                    if os.path.splitext(n)[1].lower() in EXTS:
                        files.append(os.path.join(root_dir, n))
            res = {}
            for i, p in enumerate(sorted(files), 1):
                f = read_track(p, index_data)
                if f:
                    res[f["rel"]] = f
                if i % 20 == 0:
                    self.progress.emit("Reading the library... %d/%d" % (i, len(files)))
            try:
                with open(paths.INDEX_FILE, "w", encoding="utf-8") as fo:
                    json.dump({k: {x: y for x, y in v.items() if x not in ("path", "rel")} for k, v in res.items()}, fo)
            except OSError:
                pass
            self._result.emit(res)
        except Exception:
            self._result.emit({})

    def _receive(self, res):
        self.tracks = res
        self.scanning = False
        self.updated.emit()

    def add(self, filepath):
        f = read_track(filepath)
        if f:
            self.tracks[f["rel"]] = f
            self.updated.emit()
        return f

    def remove_item(self, rel):
        self.tracks.pop(rel, None)
        self.updated.emit()

    # ---- queries
    def all_tracks(self):
        return sorted(self.tracks.values(), key=lambda f: (f["artist"].lower(), f["title"].lower()))

    def track_keys(self):
        return {track_key(f["artist"], f["title"]) for f in self.tracks.values()}

    def by_rel(self, rels):
        return [self.tracks[r] for r in rels if r in self.tracks]

    def folders(self):
        """Playlists coming from folders: name -> list of tracks."""
        d = {}
        for f in self.all_tracks():
            if f["folder"]:
                d.setdefault(f["folder"], []).append(f)
        return d

    def search_tracks(self, text_value):
        parts = [p for p in re.split(r"\s+", text_value.lower().strip()) if p]
        if not parts:
            return []
        res = []
        for f in self.all_tracks():
            target = (f["artist"] + " " + f["title"] + " " + f["album"]).lower()
            if all(p in target for p in parts):
                res.append(f)
        return res
