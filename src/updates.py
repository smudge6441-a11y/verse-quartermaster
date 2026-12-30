"""New versions from the GitHub releases page: a look once a day, and the one-file app swapped for the new one when you
press Update.

Looking tells GitHub the app's name and nothing about you, and Updates… turns it off. A download is only kept if it's the file
GitHub has listed (size and SHA-256) and it starts on this PC. The version before it stays beside it, ending .old.pyz.
Run from the source, the app only says there's a new version: git pull is yours to do."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

REPO = "smudge6441-a11y/verse-quartermaster"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
FILES = f"https://github.com/{REPO}/releases/download/"
PAGE = f"https://github.com/{REPO}/releases"
NAME = "verse-quartermaster.pyz"
PART = ".vq-update-"
SEEN = os.path.expanduser("~/.cache/sc-planner/update.json")       # what the last look found
LOOK_S, RETRY_S = 86400, 3600
LIMIT = 30_000_000
PYZ = None          # the one-file app this is running from (set by packaging/launcher.py); None from the source

_lock = threading.Lock()
_done = False       # the new version is in and this one is about to stop


class Failed(Exception):
    """The update didn't happen; the message is for the user."""


def number(tag):
    """"v1.3.0" as (1, 3, 0), or () for a tag that isn't a plain version."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(tag or ""))
    return tuple(map(int, m.groups())) if m else ()


def _get(url, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "verse-quartermaster"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("far bigger than it should be")
    return data


def look():
    """Ask GitHub for the newest release and keep the answer. Raises if it can't."""
    d = json.loads(_get(API))
    if not number(d.get("tag_name")):
        raise ValueError(f"a release called {d.get('tag_name')!r}")
    a = next((a for a in d.get("assets") or [] if a.get("name") == NAME), {})
    sha = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest") or ""))
    url = str(a.get("browser_download_url") or "")
    out = {"at": time.time(), "version": ".".join(map(str, number(d["tag_name"]))), "notes": str(d.get("body") or "")[:20000],
           "url": url if url.startswith(FILES) else "", "sha": sha[1] if sha else "", "size": int(a.get("size") or 0)}
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(SEEN), exist_ok=True)
        with open(SEEN + ".tmp", "w", encoding="utf-8") as f:
            json.dump(out, f)
        os.replace(SEEN + ".tmp", SEEN)
    return out


def seen():
    try:
        with open(SEEN, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and number(d.get("version")) else {}
    except (OSError, ValueError):
        return {}


def keep_looking(on, stop):
    """Look once a day while on() says to, until stop (an Event) is set."""
    failed = 0
    while True:
        now = time.time()
        if on() and not 0 <= now - seen().get("at", 0) < LOOK_S and now - failed >= RETRY_S:
            try:
                look()
            except Exception as e:
                failed = now
                print(f"updates: {e}", flush=True)
        if stop.wait(60):
            return


def state(current):
    """What the page shows: the newest version seen, whether it's newer than this one, and if it can be put in from here."""
    d = seen()
    new = number(d.get("version")) > number(current)
    return {"current": current, "version": d.get("version", ""), "new": new, "source": not PYZ, "notes": d.get("notes", "") if new else "",
            "at": d.get("at", 0), "can": bool(new and PYZ and d.get("url") and d.get("sha")), "page": PAGE}


def _starts(path, version):
    """Whether that file runs here and says it's that version."""
    try:
        r = subprocess.run([sys.executable, path, "--version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout.strip() == version


def install(current, busy=lambda: ""):
    """Download the new version, check it and put it where this one is. Returns its number; Failed if it can't, with
    this version left as it was. busy() says why now is a bad time, or "": asked first, and again before the swap."""
    global _done
    if not PYZ:
        raise Failed("This copy runs from the source, so update it with git pull.")
    if not _lock.acquire(blocking=False):
        raise Failed("It's already updating.")
    part = None
    try:
        if _done:       # a second go would put the new version where the old one is kept
            raise Failed("The new version is already in. Verse Quartermaster is restarting.")
        if why := busy():
            raise Failed(why)
        try:
            d = look()          # now, not what yesterday's look said
        except Exception as e:
            raise Failed(f"Couldn't reach GitHub: {e}") from e
        if not number(d["version"]) > number(current):
            raise Failed("You already have the newest version.")
        if not (d["url"] and d["sha"]):
            raise Failed("That release has no file this can check. Get it from the releases page.")
        try:
            data = _get(d["url"], LIMIT)
        except Exception as e:
            raise Failed(f"The download failed: {e}") from e
        if len(data) != d["size"] or hashlib.sha256(data).hexdigest() != d["sha"]:
            raise Failed("The download isn't the file GitHub has listed, so it wasn't kept. Try again later.")
        me = os.path.realpath(PYZ)
        try:
            for name in os.listdir(os.path.dirname(me)):      # left by an update that was cut short
                if name.startswith(PART) and name.endswith(".pyz"):
                    os.remove(os.path.join(os.path.dirname(me), name))
            fd, part = tempfile.mkstemp(dir=os.path.dirname(me), prefix=PART, suffix=".pyz")
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            shutil.copymode(me, part)
            if not _starts(part, d["version"]):
                raise Failed("The new version doesn't start on this PC, so you still have the old one. Please open an issue on GitHub.")
            if why := busy():
                raise Failed(why)
            old = me.removesuffix(".pyz") + ".old.pyz"
            shutil.copy2(me, old + ".tmp")
            os.replace(old + ".tmp", old)
            os.replace(part, me)
            part, _done = None, True
        except OSError as e:
            raise Failed(f"Couldn't write to {os.path.dirname(me)}: {e.strerror or e}") from e
        return d["version"]
    finally:
        if part:
            with contextlib.suppress(OSError):
                os.remove(part)
        _lock.release()


def restart(port):
    """Become the new version, on the same port so the page that's open carries on. Doesn't return."""
    sys.stdout and sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, PYZ, "--updated", "--port", str(port)])
