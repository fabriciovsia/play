"""Dependency installation and checking. Does not import Qt."""
import datetime
import importlib.util
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import traceback
import urllib.request
import zipfile

from . import paths

UA = {"User-Agent": "Play/1.0"}


# ------------------------------------------------------------ errors to file
def now():
    return datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def safe(txt, limit=60):
    return re.sub(r"[^\w\- ]", "", txt or "", flags=re.U).strip().replace(" ", "_")[:limit] or "unnamed"


def package_version(name):
    try:
        import importlib.metadata as md
        return md.version(name)
    except Exception:
        return "not installed"


def write_error(kind, subject, details):
    """Creates a .txt in Errors/ and returns its path."""
    filepath = os.path.join(paths.DIR_ERRORS, "%s_%s_%s.txt" % (now(), kind, safe(subject)))
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("Type: %s\nSubject: %s\nDate: %s\n" % (kind, subject, datetime.datetime.now().isoformat()))
            f.write("yt-dlp: %s | PyQt5: %s | pygame: %s | Python: %s | System: %s %s\n" % (
                package_version("yt-dlp"), package_version("PyQt5"), package_version("pygame"),
                platform.python_version(), platform.system(), platform.machine()))
            f.write("ffmpeg: %s | JavaScript: %s\n\n" % (ffmpeg_dir() or "not found", list(js_runtimes()) or "not found"))
            f.write(details)
            f.write("\n")
    except OSError:
        pass
    return filepath


# ------------------------------------------------------------ checking
def _version(exe, args=("--version",)):
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=15)
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.stdout or r.stderr)
        if m:
            return tuple(int(x or 0) for x in m.groups())
    except Exception:
        pass
    return None


def js_runtimes():
    """JavaScript runtime accepted by yt-dlp (deno >= 2.3 or node >= 22)."""
    exe = shutil.which("deno")
    if exe:
        v = _version(exe)
        if v and v >= (2, 3):
            return {"deno": {"path": exe}}
    exe = shutil.which("node")
    if exe:
        v = _version(exe)
        if v and v >= (22, 0):
            return {"node": {"path": exe}}
    return {}


def ffmpeg_dir():
    a, b = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if a and b:
        return os.path.dirname(a)
    return None


def missing_modules():
    """Python modules the app needs in order to start."""
    requests = (("PyQt5", "PyQt5 (interface)"), ("pygame", "pygame (audio)"),
               ("mutagen", "mutagen (tags)"), ("yt_dlp", "yt-dlp"))
    return [name for mod, name in requests if importlib.util.find_spec(mod) is None]


def requirements():
    missing = missing_modules()
    if not ffmpeg_dir():
        missing.append("ffmpeg")
    if not js_runtimes():
        missing.append("deno")
    return missing


# ------------------------------------------------------------ installation
def _file():
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("aarch64", "arm64"):
        return "aarch64"
    raise RuntimeError("Unsupported architecture: %s" % m)


def download_file(url, dest, log):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        bytes_read, last = 0, 0
        while True:
            block = r.read(256 * 1024)
            if not block:
                break
            f.write(block)
            bytes_read += len(block)
            if total and time.time() - last > 0.5:
                log("   downloading... %d%%" % (bytes_read * 100 // total))
                last = time.time()


def _pip(package_lists, log):
    """package_lists: list of attempts; each one is a list of packages."""
    r = subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("pip is not installed. Run in a terminal:\n  sudo apt install python3-pip")
    output = ""
    for packages in package_lists:
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--target", paths.DIR_LIBS, *packages]
        r = subprocess.run(cmd, capture_output=True, text=True)
        output += "$ %s\n%s\n%s\n" % (" ".join(cmd), r.stdout[-2000:], r.stderr[-3000:])
        if r.returncode == 0:
            return
    raise RuntimeError("pip failed.\n" + output)


def install_ytdlp(log):
    _pip([["yt-dlp[default]", "yt-dlp-ejs"], ["yt-dlp", "yt-dlp-ejs"]], log)


# The newest Qt 5 wheel (5.15.19) failed to start on some machines (segfault / missing "xcb" platform plugin),
# while this older combination works. Wheels for Qt 5.15.2 only exist for x86_64, so other CPUs use the latest.
QT_PINNED = ["PyQt5==5.15.11", "PyQt5-Qt5==5.15.2"] if platform.machine() in ("x86_64", "AMD64") else None


def install_ui(log):
    qt_options = ([QT_PINNED] if QT_PINNED else []) + [["PyQt5"]]
    attempts = []
    for qt in qt_options:
        for audio in ("pygame", "pygame-ce"):
            attempts.append(qt + [audio, "mutagen"])
    _pip(attempts, log)


def install_deno(log):
    zip_path = os.path.join(paths.DIR_TOOLS, "deno.zip")
    url = "https://github.com/denoland/deno/releases/latest/download/deno-%s-unknown-linux-gnu.zip" % _file()
    download_file(url, zip_path, log)
    with zipfile.ZipFile(zip_path) as z:
        with z.open("deno") as src, open(os.path.join(paths.DIR_TOOLS, "deno"), "wb") as dst:
            shutil.copyfileobj(src, dst)
    os.remove(zip_path)
    exe = os.path.join(paths.DIR_TOOLS, "deno")
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if not _version(exe):
        raise RuntimeError("deno was downloaded but does not run on this system.")


def install_ffmpeg(log):
    name = "linux64" if _file() == "x86_64" else "linuxarm64"
    url = "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-%s-gpl.tar.xz" % name
    tar_path = os.path.join(paths.DIR_TOOLS, "ffmpeg.tar.xz")
    download_file(url, tar_path, log)
    found = 0
    with tarfile.open(tar_path, "r:xz") as t:
        for m in t.getmembers():
            base = os.path.basename(m.name)
            if m.isfile() and base in ("ffmpeg", "ffprobe") and "/bin/" in "/" + m.name:
                dest = os.path.join(paths.DIR_TOOLS, base)
                with t.extractfile(m) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(dest, 0o755)
                found += 1
    os.remove(tar_path)
    if found < 2:
        raise RuntimeError("Could not find ffmpeg and ffprobe inside the downloaded package.")


def update_all(log):
    """Installs what is missing and updates yt-dlp. Returns a list of (step, ok, detail)."""
    results = []

    def step(name, fn, needs=True):
        if not needs:
            results.append((name, True, "already installed"))
            log("%s: already installed" % name)
            return
        log("%s: installing/updating..." % name)
        try:
            fn(log)
            results.append((name, True, "ok"))
            log("%s: ok" % name)
        except Exception as e:
            results.append((name, False, "%s\n%s" % (e, traceback.format_exc())))
            log("%s: ERROR" % name)

    step("yt-dlp (always updated)", install_ytdlp)
    ui_missing = any(importlib.util.find_spec(m) is None for m in ("PyQt5", "pygame", "mutagen"))
    step("Interface, audio and tags (Qt, pygame, mutagen)", install_ui, needs=ui_missing)
    step("deno (JavaScript runtime)", install_deno, needs=not js_runtimes())
    step("ffmpeg (audio conversion)", install_ffmpeg, needs=not ffmpeg_dir())
    return results
