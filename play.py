#!/usr/bin/env python3
"""Play: listen to, search for and download music (YouTube) in a single app.

Usage:
    sudo apt install python3-pip libxcb-xinerama0 libxkbcommon-x11-0   (once)
    python3 play.py

The first time, it installs whatever is missing (Qt, audio, yt-dlp, deno, ffmpeg) on its own, inside
the "PlayData" folder next to this file. Music goes in PlayData/Music and errors
in PlayData/Errors.

Use only for content you have the right to download.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from player_app import deps, paths  # noqa: E402  (does not depend on Qt)


def install_and_restart():
    print("First run: installing what is missing (this may take a few minutes)...\n")
    res = deps.update_all(lambda t: print("  " + t))
    failures = [(n, d) for n, ok, d in res if not ok]
    if failures:
        file = deps.write_error("update", "installation", "\n\n".join("== %s ==\n%s" % f for f in failures))
        print("\nSomething failed. The details were saved to:\n  %s\nSend that file in for analysis." % file)
        for n, d in failures:
            print("\n- %s:\n%s" % (n, d.splitlines()[0]))
        sys.exit(1)
    print("\nDone! Restarting...\n")
    os.execv(sys.executable, [sys.executable] + sys.argv)


def warn_system_libraries():
    try:
        import ctypes.util
        if ctypes.util.find_library("xcb-xinerama") is None:
            print("WARNING: a system library that Qt needs is missing. If the window does not open, run:\n"
                  "  sudo apt install libxcb-xinerama0 libxkbcommon-x11-0\n")
    except Exception:
        pass


if __name__ == "__main__":
    if deps.missing_modules():
        install_and_restart()
    warn_system_libraries()
    try:
        from player_app.app import main
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        text_value = traceback.format_exc()
        sys.stderr.write(text_value)
        file = deps.write_error("startup", "open_app", text_value)
        try:  # if the app was opened by clicking, there is no terminal: show a small dialog
            import tkinter
            from tkinter import messagebox
            root_dir = tkinter.Tk()
            root_dir.withdraw()
            messagebox.showerror("Play", "Could not open the app.\n\nThe error was saved to:\n%s" % file)
        except Exception:
            pass
        sys.exit(1)
