"""Download manager.

Safe and fast strategy:
- ONE download at a time (does not overload YouTube), with a short, variable pause between songs.
- Conversion to mp3 runs in another thread while the next download is already in progress.
- A single YouTube request per song (extracts and downloads in one go).
- If YouTube rate-limits ("429", "confirm you're not a bot"), it waits longer each time and slows down.
"""
import os
import queue
import random
import shutil
import subprocess
import threading
import time
import traceback
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal as Signal

from . import search, deps, paths
from .naming import file_name, safe_folder, split_info

ACTIVE = ("queued", "searching", "downloading", "waiting", "converting")
RATE_LIMIT_WAITS = (60, 180, 420)   # seconds, when YouTube rate-limits
NETWORK_WAITS = (8, 25, 60)


class Cancelled(Exception):
    pass


def rank_items(text_value):
    t = text_value.lower()
    if any(k in t for k in ("video unavailable", "private video", "this video is not available",
                            "has been removed", "blocked it in your country", "not available in your country",
                            "members-only", "join this channel", "this video is private", "premieres in",
                            "confirm your age", "age-restricted", "inappropriate for some users")):
        return "unavailable"
    if any(k in t for k in ("429", "too many requests", "sign in to confirm", "not a bot", "rate limit",
                            "rate-limit", "try again later")):
        return "rate_limit"
    if any(k in t for k in ("timed out", "timeout", "connection", "temporary failure", "unable to download",
                            "http error 5", "http error 403", "network", "incomplete read", "name resolution")):
        return "network"
    return "other"


def _url_bytes(url, timeout=25):
    req = urllib.request.Request(url, headers=deps.UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class DownloadManager(QObject):
    item_changed = Signal(int)
    done = Signal(str)
    notice = Signal(str)

    def __init__(self, have_it=None):
        super().__init__()
        self.items = {}
        self.order = []
        self._next = 1
        self.q_download = queue.Queue()
        self.q_convert = queue.Queue()
        self.generation = 0
        self.factor = 1.0
        self.have_it = have_it or (lambda a, t: False)
        self._threads = False
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- API
    def create(self, **fields):
        with self._lock:
            i = self._next
            self._next += 1
        it = {"id": i, "kind": "link", "url": "", "artist": "", "title": "", "album": "", "cover_url": "",
              "dur": 0, "folder": "", "state": "prepared", "note": "", "progress": 0, "source": "", "manual": False}
        it.update(fields)
        self.items[i] = it
        self.order.append(i)
        self.item_changed.emit(i)
        return i

    def enqueue(self, ids):
        self._start_threads()
        for i in ids:
            it = self.items.get(i)
            if it and it["state"] in ("prepared", "error", "cancelled"):
                it["gen"] = self.generation
                self._set(it, "queued", note="", progress=0)
                self.q_download.put(i)

    def cancel(self):
        self.generation += 1
        for it in self.items.values():
            if it["state"] in ("queued", "searching", "downloading", "waiting"):
                self._set(it, "cancelled", note="")

    def clear_finished(self):
        end = ("done", "exists", "cancelled")
        self.order = [i for i in self.order if self.items[i]["state"] not in end]
        self.items = {i: self.items[i] for i in self.order}

    def remove_item(self, i):
        it = self.items.get(i)
        if it and it["state"] not in ACTIVE:
            self.order.remove(i)
            self.items.pop(i, None)

    def active_items(self):
        return sum(1 for it in self.items.values() if it["state"] in ACTIVE)

    # ---------------------------------------------------------------- internals
    def _set(self, it, state=None, **fields):
        if state:
            it["state"] = state
        it.update(fields)
        self.item_changed.emit(it["id"])

    def _start_threads(self):
        if self._threads:
            return
        self._threads = True
        threading.Thread(target=self._download_loop, daemon=True).start()
        threading.Thread(target=self._convert_loop, daemon=True).start()

    def _cancelled(self, it):
        return it.get("gen", 0) < self.generation

    def _sleep(self, seconds, it=None, label=""):
        end = time.time() + seconds
        while time.time() < end:
            if it is not None and self._cancelled(it):
                raise Cancelled()
            if it is not None and label:
                self._set(it, "waiting", note="%s %ds" % (label, int(end - time.time())))
            time.sleep(0.5)

    def _pause_between_songs(self):
        if self.q_download.empty():
            return
        seconds = random.uniform(1.2, 2.8) * self.factor
        end = time.time() + seconds
        while time.time() < end:
            if self.q_download.empty():
                return
            time.sleep(0.3)

    # ---------------------------------------------------------------- download
    def _download_loop(self):
        while True:
            i = self.q_download.get()
            it = self.items.get(i)
            if not it or it["state"] != "queued" or self._cancelled(it):
                continue
            try:
                self._process(it)
            except Cancelled:
                self._set(it, "cancelled", note="")
            except Exception:
                self._fail(it, traceback.format_exc(), "unexpected error")
            self._pause_between_songs()

    def _fail(self, it, detail, note):
        file = deps.write_error("download", "%s - %s" % (it["artist"], it["title"]),
                               "URL: %s\nType: %s\n\n%s" % (it["url"], it["kind"], detail))
        self._set(it, "error", note="%s (see Errors)" % note, error_file=file)

    def _dest_dir(self, it):
        return os.path.join(paths.DIR_MUSIC, it["folder"]) if it["folder"] else paths.DIR_MUSIC

    def _final_path(self, it):
        return os.path.join(self._dest_dir(it), file_name(it["artist"], it["title"]) + ".mp3")

    def _process(self, it):
        # 1) already exists?
        if it["kind"] == "catalog" and self.have_it(it["artist"], it["title"]):
            self._set(it, "exists", note="already in the library")
            return
        if os.path.exists(self._final_path(it)):
            self._set(it, "exists", note="already exists in the folder")
            return

        # 2) find the video (catalog items)
        if it["kind"] == "catalog" and not it["url"]:
            self._set(it, "searching", note="searching on YouTube")
            entry = None
            for attempt in range(3):
                try:
                    entry, points = search.pick_video(it["artist"], it["title"], it["dur"])
                    break
                except Exception as e:
                    kind = rank_items(str(e))
                    if kind in ("rate_limit", "network") and attempt < 2:
                        self._sleep(NETWORK_WAITS[attempt], it, "searching again in")
                        continue
                    raise
            if self._cancelled(it):
                raise Cancelled()
            if not entry:
                self._fail(it, "No reliable version found on YouTube for:\n%s - %s" % (it["artist"], it["title"]),
                             "could not find a reliable version")
                return
            it["url"] = entry["url"]

        # 3) extract + download in a single request, with smart waiting
        info = self._download_with_wait(it)
        if info is None:
            return
        raw = None
        try:
            raw = info["requested_downloads"][0]["filepath"]
        except Exception:
            pass
        if not raw or not os.path.exists(raw):
            prefix = "%d_" % it["id"]
            found = [f for f in os.listdir(paths.DIR_TMP) if f.startswith(prefix) and not f.endswith((".part", ".mp3", ".jpg"))]
            raw = os.path.join(paths.DIR_TMP, found[0]) if found else None
        if not raw:
            self._fail(it, "The downloaded file was not found in %s" % paths.DIR_TMP, "file not found")
            return

        # 4) final name (links use the video's data, unless you edited it)
        if it["kind"] == "link" and not it["manual"]:
            a, t, source = split_info(info)
            if t:
                it["artist"], it["title"], it["source"] = a, t, source
        if not it["cover_url"]:
            it["cover_url"] = info.get("thumbnail") or ""
        if os.path.exists(self._final_path(it)):
            self._clean_tmp(raw)
            self._set(it, "exists", note="already exists in the folder")
            return
        self._set(it, "converting", note="", progress=100)
        self.q_convert.put((it["id"], raw))
        self.factor = max(1.0, self.factor * 0.9)

    def _download_with_wait(self, it):
        import yt_dlp
        last_emit = [0.0]

        def hook(d):
            if self._cancelled(it):
                raise Cancelled()
            if d.get("status") == "downloading" and time.time() - last_emit[0] > 0.4:
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if total:
                    self._set(it, progress=int(d.get("downloaded_bytes", 0) * 100 / total))
                    last_emit[0] = time.time()

        opts = {
            "quiet": True, "no_warnings": True, "noplaylist": True, "noprogress": True,
            "format": "bestaudio/best",
            "outtmpl": os.path.join(paths.DIR_TMP, "%d_%%(id)s.%%(ext)s" % it["id"]),
            "retries": 5, "fragment_retries": 5, "socket_timeout": 30,
            "progress_hooks": [hook],
        }
        j = deps.js_runtimes()
        if j:
            opts["js_runtimes"] = j
        f = deps.ffmpeg_dir()
        if f:
            opts["ffmpeg_location"] = f

        limit_attempts = network_attempts = 0
        while True:
            self._set(it, "downloading", note="", progress=0)
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    return ydl.extract_info(it["url"], download=True)
            except Cancelled:
                raise
            except Exception as e:
                if self._cancelled(it):
                    raise Cancelled()
                text_value = str(e)
                kind = rank_items(text_value)
                if kind == "unavailable":
                    self._fail(it, text_value, "video unavailable")
                    return None
                if kind == "rate_limit" and limit_attempts < len(RATE_LIMIT_WAITS):
                    self.factor = min(8.0, self.factor * 2)
                    self.notice.emit("YouTube asked us to slow down. Waiting %ds and slowing the downloads."
                                    % RATE_LIMIT_WAITS[limit_attempts])
                    self._sleep(RATE_LIMIT_WAITS[limit_attempts], it, "YouTube rate-limited, retrying in")
                    limit_attempts += 1
                    continue
                if kind == "network" and network_attempts < len(NETWORK_WAITS):
                    self._sleep(NETWORK_WAITS[network_attempts], it, "network failure, retrying in")
                    network_attempts += 1
                    continue
                self._fail(it, text_value + "\n\n" + traceback.format_exc(), "failed")
                return None

    # ---------------------------------------------------------------- convert
    def _clean_tmp(self, raw):
        try:
            if raw and os.path.exists(raw):
                os.remove(raw)
        except OSError:
            pass

    def _convert_loop(self):
        while True:
            i, raw = self.q_convert.get()
            it = self.items.get(i)
            if not it:
                continue
            try:
                self._convert(it, raw)
            except Exception:
                self._fail(it, traceback.format_exc(), "conversion error")
            finally:
                self._clean_tmp(raw)

    def _cover_jpg(self, url, base):
        """Downloads the cover and returns the bytes of a square 600x600 JPG (or None)."""
        if not url:
            return None
        ff = shutil.which("ffmpeg")
        if not ff:
            return None
        try:
            raw_data = _url_bytes(url)
            ent, out_path = base + "_cover_in", base + "_cover.jpg"
            with open(ent, "wb") as f:
                f.write(raw_data)
            r = subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", ent, "-frames:v", "1",
                                "-vf", "crop='min(iw,ih)':'min(iw,ih)',scale=600:600", "-q:v", "3", out_path],
                               capture_output=True, timeout=60)
            payload = open(out_path, "rb").read() if r.returncode == 0 and os.path.exists(out_path) else None
            for p in (ent, out_path):
                if os.path.exists(p):
                    os.remove(p)
            return payload
        except Exception:
            return None

    def _convert(self, it, raw):
        ff = shutil.which("ffmpeg")
        if not ff:
            self._fail(it, "ffmpeg not found.", "ffmpeg is missing")
            return
        dest = self._final_path(it)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            self._set(it, "exists", note="already exists in the folder")
            return
        base = os.path.join(paths.DIR_TMP, str(it["id"]))
        tmp_mp3 = base + ".mp3"
        r = subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", raw, "-vn", "-map_metadata", "-1",
                            "-c:a", "libmp3lame", "-b:a", "192k", tmp_mp3], capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not os.path.exists(tmp_mp3):
            self._fail(it, "ffmpeg failed:\n" + (r.stderr or "")[-3000:], "conversion error")
            return
        cover = self._cover_jpg(it["cover_url"], base)
        self._write_tags(tmp_mp3, it, cover)
        shutil.move(tmp_mp3, dest)
        self._set(it, "done", note="", progress=100)
        self.done.emit(dest)

    def _write_tags(self, filepath, it, cover):
        try:
            from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, ID3NoHeaderError
            try:
                tags = ID3(filepath)
            except ID3NoHeaderError:
                tags = ID3()
            tags.delall("TIT2"); tags.delall("TPE1"); tags.delall("TALB"); tags.delall("APIC")
            tags.add(TIT2(encoding=3, text=it["title"]))
            if it["artist"]:
                tags.add(TPE1(encoding=3, text=it["artist"]))
            if it["album"]:
                tags.add(TALB(encoding=3, text=it["album"]))
            if cover:
                tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover))
            tags.save(filepath, v2_version=3)
        except Exception:
            pass
