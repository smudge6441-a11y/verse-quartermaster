#!/usr/bin/env python3
"""Verse Quartermaster: your fleet, a CCU planner, ship sales and rentals, ship loadouts, trading, ways to
make money, an item finder and crafting for Star Citizen, one tab each.

It runs as a small web server on this PC (server.py) and shows its page in an app window of Microsoft Edge
(or Chrome, or else your default browser): a window of its own, with no tabs or address bar. Closing the
window leaves it running, so sale alerts and the parts that follow the game carry on; the Quit button on the
page stops it. Running it again while it's running just opens the window again.

  quartermaster.py [--port N] [--no-window | --background]

--no-window starts the server only and prints its address (for testing, or to open it in any browser).
--background starts it with no window, for starting at login: it follows the game (game_companion.py),
and running it again the usual way opens the window. Does nothing if it's already running."""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import server   # noqa: E402

if os.name == "nt":
    import win_window
    LOG = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "sc-planner", "quartermaster.log")
else:
    LOG = os.path.expanduser("~/.cache/sc-planner/quartermaster.log")


def running(port=47841):
    """The address of a Verse Quartermaster already running here, or None."""
    url = f"http://127.0.0.1:{port}/"
    try:
        with urllib.request.urlopen(url + "api/hello", timeout=1.5) as r:
            if json.load(r).get("app") == server.APP_ID:
                return url
    except Exception:
        pass
    return None


def browser():
    """Edge, else Chrome or another Chromium browser."""
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            for root in roots:
                if root and os.path.isfile(os.path.join(root, rel)):
                    return os.path.join(root, rel)
        return None
    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    # Flatpak browsers (Bazzite installs apps this way): their launchers take the same flags
    for app in ("com.microsoft.Edge", "com.google.Chrome", "com.brave.Browser", "org.chromium.Chromium"):
        for d in ("/var/lib/flatpak/exports/bin", os.path.expanduser("~/.local/share/flatpak/exports/bin")):
            p = os.path.join(d, app)
            if os.path.isfile(p):
                return p
    return None


def open_window(url):
    """The page in an app window of the browser: no tabs or address bar, so it looks like an app of its own."""
    exe = browser()
    if exe:
        try:
            flags = 0x08000000 if os.name == "nt" else 0       # CREATE_NO_WINDOW: no console flashes up
            subprocess.Popen([exe, f"--app={url}", "--window-size=1800,1050", "--no-first-run",
                              "--no-default-browser-check"], creationflags=flags, close_fds=True)
            return
        except OSError:
            pass
    webbrowser.open_new_tab(url)


def main():
    args = sys.argv[1:]
    port = int(args[args.index("--port") + 1]) if "--port" in args else 0
    window = "--no-window" not in args and "--background" not in args
    background = "--background" in args
    if background and (running() or (os.name == "nt" and not win_window.only_copy())):
        return      # already running: nothing to do at login
    if getattr(sys, "frozen", False) or sys.stderr is None:
        # The Windows exe has no console: keep errors in a log next to the settings
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            sys.stdout = sys.stderr = open(LOG, "w", encoding="utf-8", buffering=1)
        except OSError:
            pass
    if window and not port:
        url = running()
        if url:
            open_window(url)
            return
        if os.name == "nt" and not win_window.only_copy():
            for _ in range(60):      # another copy is still starting: open its window rather than run a second one
                url = running()
                if url:
                    open_window(url)
                    return
                time.sleep(0.5)
            return
    httpd, url = server.serve(port)
    watching = []

    def show():
        if os.name == "nt" and not watching:   # the window's own taskbar icon, once
            watching.append(win_window.start())
        open_window(url)

    httpd.app.companion.open_window = show     # opens the window when the game starts, if turned on
    if window:
        show()
    elif not background:
        print(f"Verse Quartermaster: {url}", flush=True)
    try:
        server.wait_quit(httpd)
    except KeyboardInterrupt:
        pass
    httpd.shutdown()


if __name__ == "__main__":
    main()
