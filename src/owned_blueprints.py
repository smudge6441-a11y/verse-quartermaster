"""Blueprints you own, from three places, all read-only:

- Smart Citizen (Osiris DevWorks): the list you mark there. It keeps it as a JSON list of
  item display names in its Qt settings, which on Windows are the registry value
  HKCU\\Software\\Osiris DevWorks\\Smart Citizen\\owned_items.
- The game's own logs: each blueprint you receive writes a line to Game.log like
    <2026-03-26T17:15:41.684Z> [Notice] <SHUDEvent_OnNotification> Added notification
    "Received Blueprint: Defiance Helmet Tactical: " [23] to queue. ...
  and old logs pile up in logbackups\\ until the game deletes them. Every name seen is
  remembered in blueprints-from-logs.json, so a blueprint stays owned after its log is gone.
- The in-game fabricator, read off the screen by fabricator_scan when you ask for a scan. It's the
  only complete list: mission rewards can grant blueprints with no "Received Blueprint" line (the
  BR-2 Shotgun's magazine comes with the shotgun). The last scan is kept in
  blueprints-from-fabricator.json.

Ownership itself is kept on CIG's servers, not in the game files, so these are the only
local records (besides what the fabricator shows). Names are the game's own (global.ini), the same ones the Star Citizen Wiki
gives as a blueprint's output name, so they're matched by name (see norm).

For the tests: VQ_SMARTCITIZEN_JSON, if set, is a file holding Smart Citizen's list instead
of the registry, VQ_GAME_DIR is the game folder (the one with Game.log) to read, and
VQ_FABRICATOR_JSON a fabricator scan file."""

import json
import os
import re
import threading
import unicodedata

from crafting import BASE

SC_KEY = r"Software\Osiris DevWorks\Smart Citizen"
DEFAULT_GAME = r"C:\Program Files\Roberts Space Industries\StarCitizen\LIVE"
# Linux: the LUG Helper's Wine prefix
LINUX_GAME = os.path.expanduser("~/Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE")
MEMORY = os.path.join(BASE, "blueprints-from-logs.json")
SMART_CITIZEN, GAME_LOGS, FABRICATOR = "Smart Citizen", "game logs", "fabricator"

_EVENT = re.compile(rb"<(\d{4}-\d\d-\d\dT[\d:.]+Z)>[^\n]*?<SHUDEvent_OnNotification> Added notification "
                    rb'"Received Blueprint: ([^\n]*?): " \[')
_lock = threading.Lock()
_memory = None          # {"names": {name: first seen}, "files": {path: [mtime, size]}}


# A component tag that a modded global.ini (Smart Citizen's Tag Builder and the like) puts on a
# name, so it shows up in Game.log too: "STH/1/B VaporBlock", "[MIL-S1-A] Norfield", "Norfield [MIL-S1-A]"
# Round brackets are left alone: real names use them ("Singe Cannon (S1)", "FS-9 Magazine (75 cap)").
_TAG = re.compile(r"^\s*(?:\[[^\]]{1,16}\]|[A-Za-z]{2,5}[/-]S?\d[/-][A-Za-z])\s+|\s+\[[^\]]{1,16}\]\s*$")


def untag(name):
    return _TAG.sub("", name or "", count=2).strip()


def norm(name):
    s = unicodedata.normalize("NFKC", untag(name))
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    return re.sub(r"\s+", " ", s).strip().lower()


def _sc_value(name):
    if os.name != "nt":
        return _wine_value(name)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SC_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except (ImportError, OSError):
        return None


# Linux: Smart Citizen runs in the game's Wine prefix (docs/LINUX.md of smart-citizen-linux), where
# HKEY_CURRENT_USER is the text file user.reg. Only string values are read (REG_SZ, REG_EXPAND_SZ).
WINE_PREFIX = os.environ.get("VQ_WINEPREFIX") or os.path.expanduser("~/Games/star-citizen")
_REG_ESC = re.compile(r'\\(x[0-9a-fA-F]{1,4}|.)')


def _reg_unescape(s):
    def one(m):
        c = m.group(1)
        if c[0] == "x" and len(c) > 1:
            return chr(int(c[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t", "0": "\0"}.get(c, c)
    return _REG_ESC.sub(one, s)


def _wine_value(name, prefix=None):
    path = os.path.join(prefix or WINE_PREFIX, "user.reg")
    head = "[" + SC_KEY.replace("\\", "\\\\") + "]"
    want = '"' + name + '"='
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            inside = False
            for line in f:
                if line.startswith("["):
                    inside = line.split("]", 1)[0] + "]" == head
                elif inside and line.startswith(want):
                    v = line[len(want):].rstrip("\n")
                    if v.startswith("str(2):"):
                        v = v[len("str(2):"):]
                    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
                        v = _reg_unescape(v[1:-1])
                        return _unix_path(v) if name == "sc_install_root" else v
                    return None
    except OSError:
        pass
    return None


def _unix_path(win, prefix=None):
    """A Windows path in the prefix (C:\\Program Files\\...) as its Linux path."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", win)
    if not m:
        return win
    drive = os.path.join(prefix or WINE_PREFIX, "dosdevices", m[1].lower() + ":")
    return os.path.join(os.path.realpath(drive), *[p for p in re.split(r"[\\/]", m[2]) if p])


def smart_citizen():
    """Names marked as owned in Smart Citizen, or None if it isn't installed or has
    never saved an owned list."""
    path = os.environ.get("VQ_SMARTCITIZEN_JSON")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            raw = None
    else:
        raw = _sc_value("owned_items")
    if not isinstance(raw, str):
        return None
    try:
        names = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(names, list):
        return None
    return {n.strip() for n in names if isinstance(n, str) and n.strip()}


def game_dirs():
    """The LIVE folders to look in: VQ_GAME_DIR, else where Smart Citizen says the game is,
    else the default install. (PTU blueprints don't carry over, so LIVE only.)"""
    if os.environ.get("VQ_GAME_DIR"):
        return [os.environ["VQ_GAME_DIR"]]
    out = []
    root = _sc_value("sc_install_root")
    if isinstance(root, str) and root:
        out.append(os.path.join(root, "LIVE"))
    out.append(DEFAULT_GAME if os.name == "nt" else LINUX_GAME)
    return [d for d in dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in out) if os.path.isdir(d)]


def _log_files():
    for d in game_dirs():
        yield os.path.join(d, "Game.log")
        logs = os.path.join(d, "logbackups")
        try:
            names = os.listdir(logs)
        except OSError:
            continue
        for n in names:
            if n.lower().endswith(".log"):
                yield os.path.join(logs, n)


def _load_memory():
    try:
        with open(MEMORY, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d.get("names"), dict) and isinstance(d.get("files"), dict):
            return d
    except (OSError, ValueError, AttributeError):
        pass
    return {"names": {}, "files": {}}


def game_logs():
    """Every blueprint name the game's logs have ever shown as received (remembered across
    deleted logs), or None if no game folder was found. Only new or changed log files are
    read again."""
    global _memory
    with _lock:
        if _memory is None:
            _memory = _load_memory()
        files = []
        for p in _log_files():
            try:
                st = os.stat(p)
            except OSError:
                continue
            files.append((p, [st.st_mtime, st.st_size]))
        if not files and not _memory["names"]:
            return None
        changed = False
        for p, stamp in files:
            if _memory["files"].get(p) == stamp:
                continue
            try:
                with open(p, "rb") as f:
                    text = f.read()
            except OSError:
                continue
            for ts, raw in _EVENT.findall(text):
                name = raw.decode("utf-8", "replace").strip()
                ts = ts.decode()
                if name and (name not in _memory["names"] or ts < _memory["names"][name]):
                    _memory["names"][name] = ts
            _memory["files"][p] = stamp
            changed = True
        if changed:
            # Forget stamps of logs the game has deleted; their blueprints stay in "names"
            alive = {p for p, _ in files}
            _memory["files"] = {p: s for p, s in _memory["files"].items() if p in alive}
            try:
                os.makedirs(BASE, exist_ok=True)
                tmp = f"{MEMORY}.{os.getpid()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(_memory, f)
                os.replace(tmp, MEMORY)
            except OSError:
                pass
        return set(_memory["names"])


def rescan_logs():
    """Read every game log again from scratch (Game.log and logbackups), for the Scan game logs
    button. Returns (all names, names that are new, number of log files read), or None when
    no game folder was found. Names already remembered stay, even if their log is gone."""
    global _memory
    with _lock:
        if _memory is None:
            _memory = _load_memory()
        before = set(_memory["names"])
        _memory["files"] = {}      # forget what was read, so every log is read again
    names = game_logs()
    if names is None:
        return None
    with _lock:
        n_files = len(_memory["files"])
    return names, sorted(names - before, key=str.lower), n_files


def fabricator():
    """Names from the last fabricator scan, or None if there's never been one."""
    import fabricator_scan
    d = fabricator_scan.load()
    return None if d is None else {n for n in d["names"] if isinstance(n, str) and n.strip()}


def owned():
    """{normalised name: set of sources it came from}, and {source: how many names},
    with None for a source that isn't there (Smart Citizen not installed, no game found)."""
    out, counts = {}, {}
    for source, names in ((SMART_CITIZEN, smart_citizen()), (GAME_LOGS, game_logs()), (FABRICATOR, fabricator())):
        counts[source] = None if names is None else len({norm(n) for n in names})
        for n in names or ():
            out.setdefault(norm(n), set()).add(source)
    return out, counts


def where(sources):
    """Where an owned blueprint was seen: 'marked in Smart Citizen', 'received in game, from your
    logs', 'on your fabricator', or several of them joined with "and"."""
    bits = (["marked in Smart Citizen"] if SMART_CITIZEN in sources else []) + \
           (["received in game, from your logs"] if GAME_LOGS in sources else []) + \
           (["on your fabricator"] if FABRICATOR in sources else [])
    return " and ".join(bits)
