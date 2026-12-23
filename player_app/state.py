"""User state (favorites, recents, playlists, volume) stored as JSON."""
import json
import os

from . import paths

DEFAULTS = {"favorites": [], "recent": [], "playlists": {}, "volume": 70, "shuffle": False, "repeat": 0,
          "resume": None, "background": True, "notify_track": True, "shortcut_created": False}


class State:
    def __init__(self):
        self.d = json.loads(json.dumps(DEFAULTS))
        try:
            with open(paths.STATE_FILE, encoding="utf-8") as f:
                bytes_read = json.load(f)
            for k, v in bytes_read.items():
                self.d[k] = v
        except Exception:
            pass

    def save(self):
        try:
            tmp = paths.STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, paths.STATE_FILE)
        except OSError:
            pass

    # favorites
    def is_favorite(self, rel):
        return rel in self.d["favorites"]

    def toggle_favorite(self, rel):
        if rel in self.d["favorites"]:
            self.d["favorites"].remove(rel)
            res = False
        else:
            self.d["favorites"].append(rel)
            res = True
        self.save()
        return res

    # recents
    def register_recent(self, rel):
        r = self.d["recent"]
        if rel in r:
            r.remove(rel)
        r.insert(0, rel)
        del r[30:]
        self.save()

    # user playlists
    def new_playlist(self, name):
        name = name.strip()
        if not name or name in self.d["playlists"]:
            return False
        self.d["playlists"][name] = []
        self.save()
        return True

    def add_to_playlist(self, name, rel):
        items_list = self.d["playlists"].setdefault(name, [])
        if rel not in items_list:
            items_list.append(rel)
            self.save()

    def remove_from_playlist(self, name, rel):
        items_list = self.d["playlists"].get(name, [])
        if rel in items_list:
            items_list.remove(rel)
            self.save()

    def delete_playlist(self, name):
        self.d["playlists"].pop(name, None)
        self.save()

    def forget(self, rel):
        """Remove a deleted file from favorites, recents and playlists."""
        for lst in (self.d["favorites"], self.d["recent"], *self.d["playlists"].values()):
            while rel in lst:
                lst.remove(rel)
        self.save()
