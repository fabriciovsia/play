# Play

A simple, lightweight music player for Linux that can also **search for and download** music from YouTube (a single song or a whole playlist), saved as `Artist - Title.mp3` with cover art and tags. Built with Python and PyQt5 (Qt 5), so it also runs on older computers whose CPUs lack SSE4.2.

## Screenshots

![Search](screenshots/search.jpg)
![Settings](screenshots/settings.jpg)
![Downloads](screenshots/downloads.jpg)

## Features

- Plays mp3, flac, ogg and wav, with queue, shuffle, repeat, favorites and your own playlists.
- Searches the catalog (Deezer / iTunes) and YouTube. Every result has a **⋮** menu with **Download**.
- Downloads a single song or a full playlist, no login needed. Downloads run one at a time and back off automatically when YouTube rate-limits you. The same song is never downloaded twice.
- Resumes where you left off (song, position and queue) the next time you open it.
- Closing the window keeps the music playing in the background (system tray icon with Open, Play/Pause, Next, Previous and Quit).
- Optional notice in the corner of the screen when the song changes while the app is hidden.
- Drag songs in the queue to reorder them.
- Settings: choose your music folder, pick an accent color, create a one-click launcher.

## Requirements

- Linux with Python 3.9 or newer
- System libraries (Debian, Ubuntu, Mint, antiX):

```bash
sudo apt install python3-pip libxcb-xinerama0 libxkbcommon-x11-0
```

## Install and run

**Easiest:** on first launch the app installs everything it is missing by itself, inside the `PlayData/libs` folder (no `sudo`, no system-wide changes):

```bash
git clone <REPOSITORY-URL>
cd <REPOSITORY-FOLDER>
python3 play.py
```

**Manual, with a virtual environment** (recommended if you prefer `pip`):

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python3 play.py
```

> Qt is pinned to PyQt5 5.15.11 / Qt 5.15.2 on x86_64: the newest Qt 5 build (5.15.19) failed to start on some machines.

> On Debian 12+ and derivatives, a plain `pip install -r requirements.txt` fails with `externally-managed-environment` (PEP 668). Use the virtual environment above, or just run `python3 play.py`.

After the first run, open Play from the launcher it creates in your applications menu and on your desktop (you can recreate it in **Settings**). If your file manager opens the launcher in a text editor, set it to run executables on double-click, or mark the launcher as trusted.

Downloading music also needs **ffmpeg** and a JavaScript runtime (deno or node). **Settings → Update / install everything** downloads ffmpeg and deno into the app folder and updates yt-dlp, which tends to need updating whenever YouTube changes.

## Where things are stored

Everything lives next to `play.py`, in `PlayData/`:

| Path | Contents |
|---|---|
| `Music/` | your music (the folder can be changed in Settings) |
| `Errors/` | one `.txt` per error, with versions and details, handy for bug reports |
| `libs/`, `tools/`, `cache/` | internal use |
| `config.json`, `state.json` | accent color, music folder, favorites, playlists and resume data |

## Project layout

```
play.py              launcher (installs dependencies on first run)
player_app/
  app.py             application setup and error hook
  window.py          main window, sidebar, player bar, tray icon
  ui_base.py         theme, icons, track list widgets
  ui_pages.py        Home, Search, Library, Downloads and Settings pages
  audio.py           playback engine (pygame), queue, shuffle, repeat
  library.py         music library scanning, tags and thumbnails
  search.py          Deezer / iTunes / YouTube search and best-match scoring
  downloads.py       download queue (yt-dlp + ffmpeg), retries and tagging
  deps.py            dependency installer and error reports
  state.py           saved state (favorites, playlists, resume)
  paths.py, naming.py, extras.py
```

## Troubleshooting

- **It does not open:** run `python3 play.py` in a terminal and read the message. A summary is also written to `PlayData/Errors`.
- **No tray icon:** your desktop needs a system tray. Without one, closing the window quits the app normally.
- **HTTP 429 / "Sign in to confirm" while downloading:** YouTube is rate-limiting you. The app waits and retries; run **Update / install everything** if it persists.