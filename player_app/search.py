"""Search: catalog (Deezer, then iTunes) and YouTube; picking the right video version."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .naming import norm

UA = {"User-Agent": "Play/1.0 (personal use)"}
CATALOG_JUNK = re.compile(
    r"karaoke|karaokê|tribute|made famous|originally performed|backing track|lullaby|8-bit|"
    r"piano version|cover version|in the style of|as made famous|instrumental version|ringtone",
    re.I,
)


def _http_json(url, timeout=12):
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 * (i + 1))
                continue
            raise
        except Exception as e:
            last = e
            time.sleep(1)
    raise last


def _filter(results, query):
    if CATALOG_JUNK.search(query):
        return results
    seen, output = set(), []
    for r in results:
        if CATALOG_JUNK.search(r["artist"] + " " + r["album"] + " " + r["title"]):
            continue
        k = norm(r["artist"]) + "|" + norm(r["title"])
        if k in seen:
            continue
        seen.add(k)
        output.append(r)
    return output


def search_deezer(q, limit=30):
    payload = _http_json("https://api.deezer.com/search?q=%s&limit=%d" % (urllib.parse.quote(q), limit))
    if "error" in payload:
        raise RuntimeError("Deezer: %s" % payload["error"])
    res = []
    for d in payload.get("data", []):
        alb = d.get("album") or {}
        res.append({
            "title": d.get("title", ""), "artist": (d.get("artist") or {}).get("name", ""),
            "album": alb.get("title", ""), "dur": d.get("duration", 0),
            "cover_small": alb.get("cover_medium", ""), "cover_url": alb.get("cover_xl") or alb.get("cover_big", ""),
            "link": d.get("link", ""), "source": "Deezer",
        })
    return res


def search_itunes(q, limit=30):
    payload = _http_json("https://itunes.apple.com/search?term=%s&media=music&entity=song&limit=%d"
                       % (urllib.parse.quote(q), limit))
    res = []
    for d in payload.get("results", []):
        art = d.get("artworkUrl100", "")
        res.append({
            "title": d.get("trackName", ""), "artist": d.get("artistName", ""),
            "album": d.get("collectionName", ""), "dur": (d.get("trackTimeMillis") or 0) // 1000,
            "cover_small": art.replace("100x100", "300x300"), "cover_url": art.replace("100x100", "1000x1000"),
            "link": d.get("trackViewUrl", ""), "source": "iTunes",
        })
    return res


def search_catalog(q):
    """Returns (list, error_or_None). Tries Deezer, then iTunes."""
    errors = []
    for fn in (search_deezer, search_itunes):
        try:
            r = _filter(fn(q), q)
            if r:
                return r, None
        except Exception as e:
            errors.append("%s: %s" % (fn.__name__, e))
    return [], ("; ".join(errors) if errors else None)


# ------------------------------------------------------------ YouTube
def _flat_options():
    from . import deps
    o = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "socket_timeout": 20}
    j = deps.js_runtimes()
    if j:
        o["js_runtimes"] = j
    return o


def search_youtube(q, limit=15):
    """List of videos (dicts) for the free-text search."""
    import yt_dlp
    with yt_dlp.YoutubeDL(_flat_options()) as ydl:
        info = ydl.extract_info("ytsearch%d:%s" % (limit, q), download=False)
    res = []
    for e in (info.get("entries") or []):
        if not e or not e.get("id"):
            continue
        res.append({
            "id": e["id"], "title": e.get("title", ""), "channel": e.get("channel") or e.get("uploader") or "",
            "dur": e.get("duration") or 0,
            "cover_small": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % e["id"],
            "url": "https://www.youtube.com/watch?v=%s" % e["id"], "source": "YouTube",
        })
    return res


PENALTIES = (
    (r"karaoke|karaokê|instrumental|backing track", -6),
    (r"slowed|reverb|sped up|nightcore|8d audio|bass boost|mashup", -6),
    (r"reaction|tutorial|lesson|how to|aula|review|lyrics? video explained", -6),
    (r"\bcover\b|cover by|piano version|guitar version|violin|acoustic cover", -4),
    (r"\blive\b|ao vivo|concert|\bshow\b|performance|session", -3),
    (r"\bremix\b", -3),
)


def score(entry, artist, title, dur_s, wants_tracks=""):
    t = entry["title"].lower()
    c = entry["channel"].lower()
    nt, na = norm(title), norm(artist)
    name_video, name_channel = norm(entry["title"]), norm(entry["channel"])
    p = 0
    if nt and nt in name_video:
        p += 4
    if na and (na in name_video or na in name_channel):
        p += 3
    if c.endswith("- topic"):
        p += 4
    if "vevo" in c or "official" in c:
        p += 1
    if "official audio" in t or "audio oficial" in t:
        p += 1
    d = entry.get("dur") or 0
    if dur_s and d:
        diff = abs(d - dur_s)
        p += 3 if diff <= 3 else 2 if diff <= 8 else 0 if diff <= 20 else -4 if diff <= 60 else -8
    for default, pen in PENALTIES:
        if re.search(default, t) and not re.search(default, wants_tracks.lower()):
            p += pen
    return p


def pick_video(artist, title, dur_s):
    """Searches YouTube and returns (entry, points) for the best version, or (None, 0)."""
    q = "%s - %s" % (artist, title)
    cands = search_youtube(q, 8)
    if not cands:
        return None, 0
    rank = sorted(((score(e, artist, title, dur_s, q), e) for e in cands), key=lambda x: -x[0])
    points, best = rank[0]
    if points < 4:
        return None, points
    return best, points
