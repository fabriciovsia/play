"""File names, artist/title and link type."""
import re
import urllib.parse

INVALID = re.compile(r'[\\:*?"<>|]')
# Keywords that mark "noise" in YouTube titles. The Portuguese ones (oficial, clipe, ao vivo, letra,
# legendado, áudio, vídeo...) stay because real-world titles contain them; English ones sit beside them.
# "music video" and "lyric video" are already covered by "video"/"lyrics?".
JUNK = (r"official|oficial|video|v[ií]deo|lyrics?|letra|legendad[oa]|legenda|subtitled|audio|áudio|clip|clipe"
        r"|visuali[sz]er|live|ao vivo|remaster(?:ed)?|remasterizad[oa]|hd|uhd|hq|4k|1080p|720p|mv")


def norm(text_value):
    return re.sub(r"[^a-z0-9]", "", (text_value or "").lower())


def track_key(artist, title):
    return norm(artist) + "|" + norm(title)


def clean_title(t):
    t = (t or "").replace("_", " ")
    t = re.sub(r"\s[–—−]\s", " - ", t)
    t = re.sub(r"\s*[\[\(\{][^\]\)\}]*\b(?:%s)\b[^\]\)\}]*[\]\)\}]" % JUNK, "", t, flags=re.I)
    t = re.sub(r"\s*[|｜]\s*[^|｜]*\b(?:%s)\b.*$" % JUNK, "", t, flags=re.I)
    t = re.sub(r"\s+-\s+(?:official|oficial|lyrics?|audio|[aá]udio|video|v[ií]deo)\b.*$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" -|")


def file_name(artist, title):
    base = "%s - %s" % (artist, title) if artist else title
    base = base.replace("/", "-")
    base = INVALID.sub("", base)
    base = re.sub(r"\s+", " ", base).strip().rstrip(".").strip()
    return base[:180] or "music"


def safe_folder(name):
    n = INVALID.sub("", (name or "").replace("/", "-")).strip().rstrip(".")
    return n[:100] or "Playlist"


def split_info(info):
    """Work out (artist, title, source) from the video data."""
    artist = None
    artists = info.get("artists")
    if isinstance(artists, (list, tuple)) and artists:
        artist = str(artists[0]).strip()
    elif info.get("artist"):
        artist = str(info["artist"]).split(", ")[0].strip()
    track = info.get("track")
    if artist and track:
        return artist, clean_title(track), "track metadata"

    title = clean_title(info.get("title", ""))
    if " - " in title:
        left_part, dir_ = title.split(" - ", 1)
        if artist:
            return artist, dir_.strip(), "metadata + title"
        return left_part.strip(), dir_.strip(), "video title"
    if artist:
        return artist, title, "metadata + title"
    channel = info.get("channel") or info.get("uploader") or ""
    channel = re.sub(r"(?i)\s*-\s*topic$", "", channel)
    channel = re.sub(r"(?i)\s*vevo$", "", channel).strip()
    return channel, title, "channel (check)"


def link_mode(url):
    """'video', 'playlist' or 'ambiguous' (a video inside a playlist)."""
    p = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(p.query)
    items_list = q.get("list", [""])[0]
    has_video = "v" in q or p.netloc.endswith("youtu.be")
    if not items_list:
        return "video"
    if not has_video:
        return "playlist"
    if items_list.startswith(("RD", "UL")):  # YouTube automatic mix
        return "video"
    return "ambiguous"


def format_time(seconds):
    seconds = int(seconds or 0)
    return "%d:%02d" % (seconds // 60, seconds % 60)
