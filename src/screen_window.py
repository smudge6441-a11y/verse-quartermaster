"""The cockpit data screen's window: the /screen page in an app window of the browser, full screen on the
small monitor (a 1024x600 one if there is one, else the smallest of several; with one monitor it opens
as a normal 1024x600 window).

The window has its own browser profile, so it runs as a process of its own that can be found and closed
without touching other browser windows. On KDE Plasma a KWin script, run over D-Bus, puts it on the
small monitor."""
import contextlib
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import urllib.request

TITLE = "Quartermaster Data Screen"     # web/screen.html's <title>: what the KWin script looks for
CLASS = "vq-screen"
SIZE = (1024, 600)
STARTING = 45       # seconds a browser gets to show its page (a Flatpak one can be slow the first time)
QUIET = 90          # seconds without a word from the page before the window counts as gone

KWIN_JS = """
// put the data screen full screen on the small monitor
const want = workspace.screens.filter(s => s.geometry.width === %d && s.geometry.height === %d);
const small = workspace.screens.slice().sort((a, b) => a.geometry.width * a.geometry.height - b.geometry.width * b.geometry.height);
const target = want.length ? want[0] : (workspace.screens.length > 1 ? small[0] : null);
if (target) for (const w of workspace.windowList()) {
  if (w.normalWindow && w.caption === %s && !(w.fullScreen && w.output && w.output.name === target.name)) {
    w.fullScreen = false;
    workspace.sendClientToScreen(w, target);
    w.frameGeometry = { x: target.geometry.x, y: target.geometry.y, width: target.geometry.width, height: target.geometry.height };
    w.fullScreen = true;
  }
}
""" % (SIZE[0], SIZE[1], json.dumps(TITLE))


def profile_dir(exe):
    """The window's own browser profile. A Flatpak browser can only write in its own folder."""
    m = re.search(r"flatpak/exports/bin/([\w.]+)$", exe or "")
    if m:
        return os.path.expanduser(f"~/.var/app/{m[1]}/data/vq-screen")
    return os.path.expanduser("~/.local/share/sc-planner/screen-profile")


def profile_dirs():
    """Every place the window's own profile can be: profile_dir for each browser."""
    from quartermaster import browser
    dirs = {profile_dir(None)}
    with contextlib.suppress(Exception):
        dirs.add(profile_dir(browser()))
    root = os.path.expanduser("~/.var/app")
    with contextlib.suppress(OSError):
        dirs.update(os.path.join(root, app, "data", "vq-screen") for app in os.listdir(root))
    return dirs


def started_with(cmdline, want):
    """Whether a process's /proc cmdline (bytes) has one of the --user-data-dir= arguments in want.
    Chromium rewrites its command line as one string with spaces, so then each word counts too: without that
    only Flatpak's bwrap wrappers match, and stopping those leaves the browser open. Arguments that are
    still apart are compared whole, so a profile path with a space in it can't match part of another."""
    args = [a for a in cmdline.decode("utf-8", "replace").split("\0") if a]
    if want.intersection(args):
        return True
    return len(args) == 1 and bool(want.intersection(args[0].split(" ")))


def processes():
    """PIDs of the screen window's browser processes: yours, started with its own profile."""
    want = {f"--user-data-dir={d}" for d in profile_dirs()}
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            if os.stat(f"/proc/{pid}").st_uid != os.getuid():
                continue
            if started_with(open(f"/proc/{pid}/cmdline", "rb").read(), want):
                out.append(int(pid))
    return out


def is_open():
    return bool(processes())


def age(pid):
    """Seconds since a process started; 0 if it can't be told."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            start = int(f.read().rpartition(")")[2].split()[19]) / os.sysconf("SC_CLK_TCK")
        with open("/proc/uptime") as f:
            return max(0.0, float(f.read().split()[0]) - start)
    except (OSError, ValueError, IndexError):
        return 0.0


def showing(url, pids, wait=6):
    """Whether the browser processes are a working window: its page asks the app what to show all the time. After a
    crash or a restart of the desktop some can be left with no window, and they'd stop a new one from opening.
    One that has just started is given time to load. A covered window may ask only once a minute."""
    if max(map(age, pids), default=0) < STARTING:
        return True
    until = time.monotonic() + wait
    while True:
        try:
            with urllib.request.urlopen(url + "api/hello", timeout=3) as r:
                hello = json.load(r)
        except (OSError, ValueError):
            return True          # can't tell: leave it alone
        if "screen_seen" not in hello:
            return True          # an older version of the app is running
        if hello["screen_seen"] is not None:
            return hello["screen_seen"] < QUIET
        if time.monotonic() > until:
            return False
        time.sleep(0.5)          # the app has only just started: the window finds it again within seconds


def stop(pids):
    """Stop the screen's own browser processes: ask, then insist, so its profile is free for the next one."""
    for sig, wait in ((signal.SIGTERM, 3), (signal.SIGKILL, 2)):
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, sig)
        until = time.monotonic() + wait
        while (pids := processes()) and time.monotonic() < until:
            time.sleep(0.1)
        if not pids:
            return


def open_screen(url, wait=False):
    """Open the screen window for the app at url ("http://127.0.0.1:47841/"), unless it's open already.
    Returns what happened, for the log. wait: place the window before returning (a command that exits
    straight after), else in the background."""
    from quartermaster import browser
    left = ""
    if pids := processes():
        if showing(url, pids):
            return "data screen: already open"
        stop(pids)
        left = " (closed what was left of the last one)"
    exe = browser()
    if not exe:
        return "data screen: no Chromium-based browser (Edge, Chrome, Chromium or Brave) to open it in"
    args = [exe, f"--app={url}screen", f"--user-data-dir={profile_dir(exe)}", f"--class={CLASS}",
            f"--window-size={SIZE[0]},{SIZE[1]}", "--no-first-run", "--no-default-browser-check",
            "--disable-session-crashed-bubble", "--hide-crash-restore-bubble"]
    try:
        subprocess.Popen(args, close_fds=True, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return f"data screen: couldn't start the browser ({e})"
    if wait:
        _place_later()
    else:
        threading.Thread(target=_place_later, daemon=True).start()
    return "data screen: opened" + left


def _place_later():
    """Move the window once it exists and its title has loaded (a Flatpak browser can take a while): tries
    for half a minute. A window already full screen there is left alone."""
    for wait in (2, 2, 2, 3, 3, 4, 5, 6):
        time.sleep(wait)
        place()


def place():
    """Full screen on the small monitor, through KWin (KDE Plasma). Elsewhere it stays where it opened."""
    try:      # a private file of our own: never one someone else could have put there
        fd, path = tempfile.mkstemp(prefix="vq-screen-place-", suffix=".js")
        with os.fdopen(fd, "w") as f:
            f.write(KWIN_JS)
    except OSError:
        return

    def call(*a):
        return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin", *a],
                              capture_output=True, text=True, timeout=5).stdout
    try:
        call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", "vqscreenplace")
        out = call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.loadScript", path, "vqscreenplace")
        m = re.search(r"\d+", out)
        if m:
            call("--object-path", f"/Scripting/Script{m[0]}", "--method", "org.kde.kwin.Script.run")
            time.sleep(0.5)
        call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", "vqscreenplace")
    except (OSError, subprocess.SubprocessError):
        pass          # not KDE: the window stays as it opened
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def close():
    """Close the screen window if it's open. Returns what happened, for the log, or None."""
    pids = processes()
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    return "data screen" if pids else None
