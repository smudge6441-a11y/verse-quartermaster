"""Blueprints you own, from three places. The first two are only ever read:

- Smart Citizen (Osiris DevWorks): the list you mark there. It keeps it as a JSON list of
  item display names in its Qt settings, the registry value
  HKCU\\Software\\Osiris DevWorks\\Smart Citizen\\owned_items, which in the game's Wine prefix is
  the text file user.reg.
- The game's own logs: each blueprint you receive writes a line to Game.log like
    <2026-03-26T17:15:41.684Z> [Notice] <SHUDEvent_OnNotification> Added notification
    "Received Blueprint: Defiance Helmet Tactical: " [23] to queue. ...
  and old logs pile up in logbackups\\ until the game deletes them. Every name seen is
  remembered in blueprints-from-logs.json, so a blueprint stays owned after its log is gone.

- Your own ticks on the Crafting page, kept with the settings (config.json, "craft_mine"), for
  blueprints whose logs are gone.

Ownership itself is kept on CIG's servers, not in the game files, so these are the only
local records. Mission rewards can grant blueprints with no "Received Blueprint" line (the BR-2
Shotgun's magazine comes with the shotgun), so the logs can miss a few. Names are the game's own (global.ini), the same ones the Star Citizen Wiki
gives as a blueprint's output name, so they're matched by name (see norm).

For the tests: VQ_SMARTCITIZEN_JSON, if set, is a file holding Smart Citizen's list instead
of the registry, and VQ_GAME_DIR is the game folder (the one with Game.log) to read."""

import json
import os
import re
import threading
import unicodedata

import gamepath
from crafting import BASE

SC_KEY = r"Software\Osiris DevWorks\Smart Citizen"
MEMORY = os.path.join(BASE, "blueprints-from-logs.json")
SMART_CITIZEN, GAME_LOGS, TICKED = "Smart Citizen", "game logs", "ticked"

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
    return _wine_value(name)


# Smart Citizen runs in the game's Wine prefix (docs/LINUX.md of smart-citizen-linux), where
# HKEY_CURRENT_USER is the text file user.reg. Only string values are read (REG_SZ, REG_EXPAND_SZ).
WINE_PREFIX = gamepath.PREFIX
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


def install_dirs():
    """The game's own folders, with one in each for every channel (LIVE, PTU...): VQ_GAME_DIR's, else where Smart
    Citizen says the game is, and the default install."""
    if os.environ.get("VQ_GAME_DIR"):
        return [os.path.dirname(os.path.normpath(os.environ["VQ_GAME_DIR"]))]
    out = []
    root = _sc_value("sc_install_root")
    if isinstance(root, str) and root:
        out.append(root)
    out.append(gamepath.ROOT)
    return [d for d in dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in out) if os.path.isdir(d)]


def game_dirs():
    """The LIVE folders to look in. (PTU blueprints don't carry over, so LIVE only.)"""
    if os.environ.get("VQ_GAME_DIR"):
        return [os.environ["VQ_GAME_DIR"]]
    return [d for d in (os.path.join(root, "LIVE") for root in install_dirs()) if os.path.isdir(d)]


def _log_files():
    """The logs of LIVE, and of HOTFIX beside it, which shares its account."""
    live = game_dirs()
    for d in dict.fromkeys(live + [os.path.join(os.path.dirname(d), "HOTFIX") for d in live]):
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


def owned(ticked=()):
    """ticked: the names ticked on the Crafting page.
    {normalised name: set of sources it came from}, and {source: how many names},
    with None for a source that isn't there (Smart Citizen not installed, no game found)."""
    out, counts = {}, {}
    for source, names in ((SMART_CITIZEN, smart_citizen()), (GAME_LOGS, game_logs()), (TICKED, set(ticked))):
        counts[source] = None if names is None else len({norm(n) for n in names})
        for n in names or ():
            out.setdefault(norm(n), set()).add(source)
    return out, counts


def where(sources):
    """Where an owned blueprint was seen: 'marked in Smart Citizen', 'received in game, from your
    logs', 'ticked by you', or several joined with "and"."""
    bits = (["marked in Smart Citizen"] if SMART_CITIZEN in sources else []) + \
           (["received in game, from your logs"] if GAME_LOGS in sources else []) + \
           (["ticked by you"] if TICKED in sources else [])
    return " and ".join(bits)
