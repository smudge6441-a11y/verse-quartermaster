"""What every tab's web view shares: rows and tables sent to the page as JSON, background
loading jobs, and the settings file.

A view does what a tab's Qt widget used to: it keeps the tab's data and settings, and on each
change in the page (a control's new value, a row picked) works out what to show. The page
draws it: tables and trees (Row), HTML for the detail panes, and the controls' options and values."""

import contextlib
import json
import os
import shutil
import threading
import time
import traceback

import netcache

CONFIG = os.path.expanduser("~/.config/sc-planner/config.json")


class Config(dict):
    """A settings file (the old Qt apps' own config.json), saved on every change."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self._lock = threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                self.update(json.load(f))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):      # damaged: kept beside it, as the next save writes over it
            with contextlib.suppress(OSError):
                shutil.copy2(path, path + ".bad")

    def save(self):
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(dict(self), f, indent=2)
                os.replace(self.path + ".tmp", self.path)
            except OSError:
                pass            # settings are a convenience: never fail a page over them


class Row:
    """A table or tree row: its cells' text, and per column a sort key, colour, tooltip,
    right alignment and bold. id is what the page sends back when the row is picked."""

    __slots__ = ("c", "k", "fg", "tip", "r", "b", "kids", "id", "open", "span", "cls", "ship")

    def __init__(self, cells, id=None):
        self.c = ["" if x is None else str(x) for x in cells]
        self.k, self.fg, self.tip = {}, {}, {}
        self.r, self.b = set(), set()
        self.kids = []
        self.id = id
        self.open = None        # None: the table's default; True/False: expanded or not
        self.span = False       # first cell spans the row (a heading)
        self.cls = ""           # extra CSS class: "best", "dim"
        self.ship = None        # My fleet: the UEX ship, for its hangar card's hologram

    def key(self, col, v):
        self.k[col] = v
        return self

    def color(self, col, c):
        if c:
            self.fg[col] = c
        return self

    def tooltip(self, col, text):
        if text:
            self.tip[col] = text
        return self

    def right(self, *cols):
        self.r.update(cols)
        return self

    def bold(self, *cols):
        self.b.update(cols or range(len(self.c)))
        return self

    def add(self, row):
        self.kids.append(row)
        return row

    def json(self):
        d = {"c": self.c}
        if self.ship:
            d["ship"] = self.ship
        if self.k:
            d["k"] = {str(c): v for c, v in self.k.items()}
        if self.fg:
            d["fg"] = {str(c): v for c, v in self.fg.items()}
        if self.tip:
            d["tip"] = {str(c): v for c, v in self.tip.items()}
        if self.r:
            d["r"] = sorted(self.r)
        if self.b:
            d["b"] = sorted(self.b)
        if self.kids:
            d["kids"] = [k.json() for k in self.kids]
        if self.id is not None:
            d["id"] = self.id
        if self.open is not None:
            d["open"] = self.open
        if self.span:
            d["span"] = True
        if self.cls:
            d["cls"] = self.cls
        return d


def table(cols, rows, sort=None, tips=None, tree=False, stretch=0, open_all=False, open_first=0, sortable=True,
          selected=None, multi=False, empty=""):
    """A table for the page. sort is (column, "asc" or "desc"): the order it starts in, until the
    user clicks a heading. A tree's groups start closed unless open_all, the first open_first of
    them, or a row's own open say otherwise."""
    return {"cols": cols, "rows": [r.json() for r in rows], "sort": list(sort) if sort else None,
            "tips": {str(k): v for k, v in (tips or {}).items()}, "tree": tree, "stretch": stretch,
            "open_all": open_all, "open_first": open_first, "sortable": sortable, "selected": selected,
            "multi": multi, "empty": empty}


def options(pairs, value=None):
    """A drop-down's choices: [(value, label)] or [(value, label, disabled)]."""
    out = {"options": [[str(p[0]), p[1]] + ([True] if len(p) > 2 and p[2] else []) for p in pairs]}
    if value is not None:
        out["value"] = str(value)
    return out


SEPARATOR = ("__sep__", "──────────", True)

# Last words that make a ship a paint or special edition of another: the same ship in play
LIVERY = {"edition", "renegade", "vindicator", "emerald", "expedition"}


def liveries(names):
    """{edition name: base name} for names that are another listed ship plus livery words
    ("Drake Caterpillar Pirate Edition" -> "Drake Caterpillar"). Ship pickers outside My fleet
    show only the base ship, as it plays the same."""
    names = set(names)
    out = {}
    for n in names:
        w = n.split()
        if len(w) > 2 and w[-1].lower() in LIVERY:
            base = next((" ".join(w[:k]) for k in range(len(w) - 1, 1, -1) if " ".join(w[:k]) in names), None)
            if base:
                out[n] = base
    return out


class Job:
    """Loads a tab's data in the background, the way each Qt tab's Loader thread did. The page
    polls status() for the progress text and, when ver changes, asks the tab to fill again."""

    def __init__(self, name, fn):
        self.name, self.fn = name, fn
        self.data, self.err, self.msg = None, "", ""
        self.busy, self.ver = False, 0
        self.stale = False      # data is saved data that's out of date, and newer is on its way (or couldn't be had)
        self._next = None       # a start() asked for while busy: run when this one is done
        self._lock = threading.Lock()
        self.done = []          # called with the data each time it loads

    def start(self, force=False, *args):
        with self._lock:
            if self.busy:
                self._next = (force,) + args
                return
            self.busy, self.err = True, ""
            self.msg = "Loading…"
        threading.Thread(target=self._run, args=(force,) + args, daemon=True, name=f"load-{self.name}").start()

    def _run(self, force, *args):
        # The first load: saved data at once, whatever its age, then again for anything out of date
        if self.data is None and not force:
            try:
                with netcache.saved_first() as saved:
                    d = self.fn(False, self._progress, *args)
                more, err = saved["stale"], ""
            except Exception as e:
                d, more, err = None, saved["stale"], str(e) or e.__class__.__name__
                traceback.print_exc()
            if not more:
                return self._finish(d, err)
            if d is not None:
                with self._lock:
                    self.data, self.stale = d, True
                    self.ver += 1
                self._tell(d)
        try:
            d, err = self.fn(force, self._progress, *args), ""
        except Exception as e:      # network down and no cache
            d, err = None, str(e) or e.__class__.__name__
            traceback.print_exc()
        self._finish(d, err)

    def _finish(self, d, err):
        with self._lock:
            if d is not None:
                self.data, self.stale = d, False
            self.err, self.busy, self.msg = err, False, ""
            self.ver += 1
            again, self._next = self._next, None
        if d is not None:
            self._tell(d)
        if again:
            self.start(*again)

    def _tell(self, d):
        for f in self.done:
            try:
                f(d)
            except Exception:
                traceback.print_exc()

    def _progress(self, msg):
        self.msg = msg or self.msg

    def status(self):
        return {"busy": self.busy, "msg": self.msg, "err": self.err, "ver": self.ver, "ready": self.data is not None}


class View:
    """One tab. The page calls do_<action>(p) with p the tab's controls' values (and, for a picked
    row, "table" and "id"); each returns a dict the page applies: controls, tables, html, text,
    tips, show, labels, page, select, message."""

    name = ""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.jobs = []

    def save(self):
        self.cfg.save()

    def status(self):
        busy = [j for j in self.jobs if j.busy]
        err = next((j.err for j in self.jobs if j.err), "")
        return {"busy": bool(busy), "msg": busy[0].msg if busy else "", "err": err,
                "ver": sum(j.ver for j in self.jobs) + getattr(self, "extra_ver", 0),
                "ready": all(j.data is not None for j in self.jobs)}

    def controls(self):
        return {}

    def waiting(self, what):
        """The status line while the tab's data isn't there: progress, or why the download failed."""
        failed = next((j for j in self.jobs if j.err and j.data is None and not j.busy), None)
        if failed:
            return {"text": {"status": f"Couldn't download {what}: {failed.err}. Check your connection, then Refresh."}}
        busy = next((j for j in self.jobs if j.busy), None)
        return {"text": {"status": (busy.msg if busy else "") or f"Loading {what}…"}}

    def call(self, action, p):
        fn = getattr(self, "do_" + action, None)
        if not fn and action in ("pick", "poll"):
            return {}           # nothing to show for a picked row in this tab
        if not fn:
            raise KeyError(f"{self.name} has no action {action}")
        with self.lock:
            return fn(p or {}) or {}


def merge(a, b):
    """Two replies in one: b's tables, html and controls added to a's."""
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            a[k].update(v)
        else:
            a[k] = v
    return a


def num(v, default=0):
    try:
        return float(str(v).replace(",", "").strip() or default)
    except (TypeError, ValueError):
        return default


def now():
    return time.time()
