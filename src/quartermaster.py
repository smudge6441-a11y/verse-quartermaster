#!/usr/bin/env python3
"""Verse Quartermaster: your fleet, ship sales and rentals, trading and other careers, an item finder,
crafting and Wikelo's trades for Star Citizen, one tab each.

It runs as a small web server on this PC (server.py) and shows its page in an app window of a Chromium
browser (Chrome, Chromium, Edge or Brave, Flatpak ones too, or else your default browser): a window of its own, with no tabs or address bar. Closing the
window leaves it running, so refinery alerts and the parts that follow the game carry on; the Quit button on the
page stops it. Running it again while it's running just opens the window again.

  quartermaster.py [--port N] [--no-window | --background]
  quartermaster.py --screen [FLIGHT | NAV | MISSIONS | COMBAT | MINING | SALVAGE | NEXT | QUIT]
  quartermaster.py --terminal
  quartermaster.py --setup
  quartermaster.py --version

--no-window starts the server only and prints its address (for testing, or to open it in any browser).
--background starts it with no window, for starting at login: it follows the game (game_companion.py),
and running it again the usual way opens the window. Does nothing if it's already running.
--screen opens the cockpit data screen (screen.py) full screen on a small monitor, starting the app without
its main window if it isn't running. With a page name it only switches the screen to that page (the Stream
Deck's keys); QUIT closes it.
--terminal takes a screenshot of the commodity terminal you're at and reads its prices (terminal_shot.py).
--setup fetches the optional parts it can and says what else is missing (parts.py)."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import server   # noqa: E402

LOG = os.path.expanduser("~/.cache/sc-planner/quartermaster.log")
PORT_FILE = os.path.expanduser("~/.cache/sc-planner/port")     # where the app that's running is


def running():
    """The address of a Verse Quartermaster already running here, or None. It's on 47841, or on another port
    when something else has that one."""
    ports = [47841, 47842, 47843]
    try:
        with open(PORT_FILE) as f:
            ports.insert(0, int(f.read()))
    except (OSError, ValueError):
        pass
    for port in dict.fromkeys(ports):
        url = f"http://127.0.0.1:{port}/"
        try:
            with urllib.request.urlopen(url + "api/hello", timeout=1.5) as r:
                if json.load(r).get("app") == server.APP_ID:
                    return url
        except Exception:
            pass
    return None


def remember(port):
    """Keep the port for running(), above."""
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(PORT_FILE), exist_ok=True)
        with open(PORT_FILE, "w") as f:
            f.write(str(port))


def browser():
    """Edge, Chrome or another Chromium browser, installed or from Flatpak."""
    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
                 "brave-browser", "brave", "chromium", "chromium-browser"):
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
            subprocess.Popen([exe, f"--app={url}", "--window-size=1800,1050", "--no-first-run",
                              "--no-default-browser-check"], close_fds=True)
            return
        except OSError:
            pass
    webbrowser.open_new_tab(url)


def screen_command(args):
    """--screen with a page name, NEXT or QUIT: tell the screen and stop. True if it was one of those."""
    i = args.index("--screen")
    cmd = args[i + 1].upper() if i + 1 < len(args) and not args[i + 1].startswith("--") else ""
    if not cmd:
        return False
    if cmd == "QUIT":
        import screen_window
        screen_window.close()
        return True
    import screen
    with open(screen.CMD_FILE, "w") as f:      # the screen picks it up on its next draw
        f.write(cmd)
    return True


def renew_parts():
    """Python was updated: get its DracoPy again, so ships stay 3D (only if --setup got it before)."""
    try:
        import parts
        if parts.renew():
            import holo
            holo.DracoPy = parts.draco()
    except Exception as e:
        print(f"parts: {e}", flush=True)


def main():
    args = sys.argv[1:]
    if "--version" in args:
        print(server.VERSION)       # an update has to say this before it's kept (updates.py)
        return
    if "--setup" in args:
        import parts
        sys.exit(parts.setup())
    if "--terminal" in args:
        import terminal_shot
        sys.exit(0 if terminal_shot.take(running()) else 1)
    port = int(args[args.index("--port") + 1]) if "--port" in args else 0
    show_screen = "--screen" in args
    if show_screen:
        if screen_command(args):
            return
        url = running()
        if url:
            import screen_window
            print(screen_window.open_screen(url, wait=True), flush=True)
            return
    window = not {"--no-window", "--background", "--updated"} & set(args) and not show_screen
    updated = "--updated" in args        # started by the version before this one (updates.restart)
    background = "--background" in args or updated
    if background and not updated and running():
        return      # already running: nothing to do at login
    if sys.stderr is None:
        # started with no console: keep errors in a log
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
    httpd, url = server.serve(port)
    if not port:
        remember(httpd.server_address[1])

    def show():
        open_window(url)

    threading.Thread(target=renew_parts, daemon=True, name="parts").start()
    import screen_window
    httpd.app.companion.open_window = show     # opens the window when the game starts, if turned on
    httpd.app.companion.open_screen = lambda: screen_window.open_screen(url)   # and the data screen
    if window:
        show()
    if show_screen:
        print(screen_window.open_screen(url), flush=True)
    elif not background:
        print(f"Verse Quartermaster: {url}", flush=True)
    try:
        server.wait_quit(httpd)
    except KeyboardInterrupt:
        pass
    httpd.shutdown()
    if httpd.app.restart:
        httpd.server_close()
        import updates
        updates.restart(httpd.server_address[1])


if __name__ == "__main__":
    main()
