"""App folders and environment setup. Import this first."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # folder that contains play.py
DIR_APP = os.path.join(ROOT, "PlayData")
CONFIG_FILE = os.path.join(DIR_APP, "config.json")


def read_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_config(d):
    try:
        os.makedirs(DIR_APP, exist_ok=True)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CONFIG_FILE)
        return True
    except OSError:
        return False


CONFIG = read_config()
_folder = os.path.expanduser(str(CONFIG.get("music_folder") or ""))
DIR_MUSIC = _folder if (_folder and os.path.isdir(_folder)) else os.path.join(DIR_APP, "Music")
DIR_ERRORS = os.path.join(DIR_APP, "Errors")
DIR_LIBS = os.path.join(DIR_APP, "libs")
DIR_TOOLS = os.path.join(DIR_APP, "tools")
DIR_TMP = os.path.join(DIR_APP, "tmp")
DIR_CACHE = os.path.join(DIR_APP, "cache")
DIR_COVERS = os.path.join(DIR_CACHE, "covers")
DIR_WEB = os.path.join(DIR_CACHE, "web")
STATE_FILE = os.path.join(DIR_APP, "state.json")
INDEX_FILE = os.path.join(DIR_CACHE, "index.json")

for _d in (DIR_APP, DIR_MUSIC, DIR_ERRORS, DIR_LIBS, DIR_TOOLS, DIR_TMP, DIR_COVERS, DIR_WEB):
    os.makedirs(_d, exist_ok=True)

if DIR_LIBS not in sys.path:
    sys.path.insert(0, DIR_LIBS)
os.environ["PATH"] = os.pathsep.join(
    [DIR_TOOLS, os.path.expanduser("~/.deno/bin"), os.path.expanduser("~/.local/bin"), os.environ.get("PATH", "")]
)
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
