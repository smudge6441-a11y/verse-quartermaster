"""The hauling contracts you're on, from Game.log: what goes from where to where, and which part is done.

The game logs a contract's title when you accept it ("... Cargo Haul - Place A at ... > Place B above ..."), each
objective's text ("Deliver 0/91 SCU of Silicon to Port Tressler"), and when an objective is done. Its objectives are
called pickup_<id>_<n> and dropoff_<id>_<n>, so loaded and delivered can be told apart.

Accept several and only the one you're tracking has its objectives' text logged. The others' places come from their
titles and their cargo from the game's name for the contract; their SCU isn't known until you track them, when the
telemetry says it. Nor does it log the SCU as you unload, or what a contract pays before it's paid."""
import copy
import functools
import heapq
import json
import os
import re

from cargo_run import same_place

OBJECTIVE = re.compile(r"^(pickup|dropoff)_(.+)$")
CRATES = (32, 24, 16, 8, 4, 2, 1)       # SCU
# the game's own wordings (HaulCargo_obj_* and hauling_* in its global.ini)
DELIVER = (re.compile(r"^Deliver (?P<got>[\d,]+)/(?P<scu>[\d,]+) SCU of (?P<item>.+?) to (?P<to>.+?)\.?$", re.I),
           re.compile(r"^Deliver (?P<item>.+?) to (?P<to>.+?): (?P<got>[\d,]+)/(?P<scu>[\d,]+) SCU$", re.I))
COLLECT = re.compile(r"^Collect (?P<item>.+?) from (?P<at>.+?)\.?$", re.I)
# HaulCargo_AToB_Processed_PressurizedIce_Stanton_SmallGrade: the cargo is the part before the system
CARGO = re.compile(r"_([A-Za-z]+)_(?:Stanton|Pyro|Nyx)\d*(?:_|$)")
# ships too long to land with cargo aboard, and the stations with a loading dock for them (UEX, 2026-12-23)
DOCK_SHIPS = ("Hull C", "Hull D", "Hull E")
DOCKS = ("Baijini Point", "Everus Harbor", "Port Tressler", "Seraphim Station", "Terra Gateway", "Pyro Gateway", "Nyx Gateway",
         "Stanton Gateway", "Checkmate", "Orbituary", "Ruin Station", "Megumi Refueling", "Gaslight", "Levski")
PAID_S = 15         # "Awarded" comes within a second of the contract's end, and doesn't say which it's for


def number(s):
    return int(s.replace(",", ""))


def deliver(text):
    """{"got", "scu", "item", "to"} from a delivery objective's text, or None."""
    m = next((m for r in DELIVER if (m := r.match(text or ""))), None)
    return m and {"got": number(m["got"]), "scu": number(m["scu"]), "item": m["item"], "to": place(m["to"])}


def place(text):
    """A place without where it is: "Port Tressler above microTech" -> "Port Tressler"."""
    return re.split(r" (?:at|above|on|in|near|orbiting) (?!the )|(?: at the L\d )", text.strip(), maxsplit=1)[0].strip()


def vague(at):
    """True for "Pyro System": an objective in another system can say no more than that, where the title has the station."""
    return bool(at) and at.endswith(" System")


def bare(title):
    """A title without the tags on its end: "[BP?] [50-4,000 Rep]"."""
    return re.sub(r"(\s*\[[^\]]*\])+$", "", re.sub(r"</?EM\d>", "", title or "")).strip()


def origins(title):
    """Where a contract's cargo is picked up, from its title: [] if it doesn't say."""
    title = bare(title)
    if " > " in title:
        return [place(p) for p in title.split(" > ")[0].rsplit(" - ", 1)[-1].split(", ")]
    m = re.search(r" - from (.+)$", title)
    return [place(m[1])] if m else []


def goals(title):
    """Where it goes, from its title: [] if it doesn't say."""
    title = bare(title)
    if " > " in title:
        return [place(p) for p in title.split(" > ", 1)[1].split(", ")]
    m = re.search(r" - to (.+)$", title)
    return [place(m[1])] if m else []


def cargo(contract):
    """The cargo in the game's name for a contract ("Pressurized Ice"), or "Cargo"."""
    m = CARGO.search(contract or "")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m[1]) if m else "Cargo"


def by_hand(at):
    """True if there's no loading dock there, so cargo isn't loaded for you. False if the place isn't known."""
    if not at or vague(at):
        return False
    at = re.sub(r"\s*\(.*\)$", "", at)
    return not any(same_place(at, d) or same_place(at.removesuffix(" Station"), d) for d in DOCKS)


def needs_dock(ship):
    return (ship or "").endswith(DOCK_SHIPS)


def no_dock(ship, at):
    """True if the ship has to load at a dock and there isn't one there."""
    return needs_dock(ship) and by_hand(at)


def no_autoload(job):
    """The places a contract still has to load or deliver at that have no loading dock, whatever ship you're in. Not for
    a cargo run: you picked where that goes yourself."""
    if job.get("run"):
        return []
    return list(dict.fromkeys(at for d in job["drops"] if not d["done"] and not d["lost"] for at in (*d["from"], d["to"]) if by_hand(at)))


def nth(places, key, count):
    """The place for objective <id>_<n>: titles list them in that order."""
    if len(places) == 1:
        return places[0]
    n = key.rsplit("_", 1)[-1]
    return places[int(n)] if len(places) == count and n.isdigit() and int(n) < count else None


class Memory:
    """The totals in a file, one for each channel (LIVE, HOTFIX...), as a new game log starts empty. The game drops your
    contracts when you leave it, so those are only kept for when Quartermaster restarts: for the SCU it had learned."""
    FOLDER = os.path.expanduser("~/.local/share/sc-planner/game")
    GAP_S = 12 * 3600       # away for longer than this: a new day, so the totals start again

    def __init__(self):
        self.saved = None
        self.since = None       # when the first session these totals count started

    def file(self, channel):
        return os.path.join(self.FOLDER, f"hauls-{re.sub(r'[^A-Za-z0-9-]', '', channel) or 'LIVE'}.json")

    def read(self, channel):
        try:
            with open(self.file(channel), encoding="utf-8") as f:
                d = json.load(f)
            return d if all(k in d for k in ("start", "last", "base", "now", "active")) else None
        except (OSError, ValueError, TypeError):
            return None

    def recall(self, channel, start):
        """For the log that started then: (the totals before it, what was known of its own contracts)."""
        d = self.read(channel)
        go_on = d and (d["start"] == start or d["last"] <= start < d["last"] + self.GAP_S)
        self.since = d.get("since", d["start"]) if go_on else start
        if d and d["start"] == start:       # the same log again: Quartermaster restarted, not the game
            return d["base"], d["active"]
        return (d["now"] if d and d["last"] <= start < d["last"] + self.GAP_S else [0, 0]), {}

    def save(self, channel, start, last, hauls):
        if hauls.base is None or not start:
            return
        now = [hauls.done, hauls.earned]
        if self.saved and self.saved[0] == (channel, start, now, hauls.active) and last - self.saved[1] < 60:
            return
        old = None if self.saved else self.read(channel)
        if old and old["start"] > start:        # an older log than the one it's from
            return
        path = self.file(channel)
        try:
            os.makedirs(self.FOLDER, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"start": start, "since": self.since or start, "last": last, "base": hauls.base, "now": now, "active": hauls.active}, f)
            os.replace(path + ".tmp", path)
            self.saved = copy.deepcopy((channel, start, now, hauls.active)), last
        except OSError:
            pass


def crossed(scu, crates):
    """About how much of a load is aboard after that many crates, the biggest first. The game tells of each crate but not
    its size, and of the last one as the load being done: 263 SCU took 10 and the end, 2,113 took 66 and the end (5.0,
    December 2026). A contract with smaller crates has more of them: it's never all aboard before the game says so."""
    sizes, left = [], scu
    for size in CRATES:
        sizes += [size] * (left // size)
        left %= size
    return sum(sizes[:-1][:crates])


class Hauls:
    def __init__(self):
        self.base = None        # [delivered, earned] before this session, once it's been looked up
        self.known = {}         # this session's contracts as they were known before Quartermaster restarted
        self.titles = {}        # mission id -> title: every contract, as only its objectives tell it's a haul
        self.active = {}        # mission id -> {"title", "drops": {key: drop}, "picks": {key: {"done", "at", "item"}}}
        self.done = 0
        self.earned = 0
        self._unpaid = []       # when each haul that ended still waits for its "Awarded"

    def recall(self, base, known):
        """Go on from the totals before this session."""
        self.base, self.known = list(base), known
        self.done, self.earned = base

    def _haul(self, mid):
        return self.active.setdefault(mid, {"title": self.titles.get(mid, ""), "contract": "", "drops": {}, "picks": {}})

    def accepted(self, mid, title):
        self.titles[mid] = title
        if mid in self.active:
            self.active[mid]["title"] = title

    def marker(self, mid, objective, contract=""):
        """A marker was made for an objective: all there is on a pickup, or on a contract you aren't tracking."""
        m = OBJECTIVE.match(objective)
        if not m:
            return
        h = self._haul(mid)
        h["contract"] = contract or h["contract"]
        if m[1] == "pickup":
            h["picks"].setdefault(m[2], {"done": False, "started": False, "crates": 0, "at": None})
        else:
            was = ((self.known.get(mid) or {}).get("drops") or {}).get(m[2]) or {}
            h["drops"].setdefault(m[2], {**{k: was.get(k) for k in ("scu", "item", "to")}, "got": 0, "done": False, "started": False, "crates": 0})

    def objective(self, mid, objective, text):
        """A new objective's text."""
        m, d, c = OBJECTIVE.match(objective), deliver(text), COLLECT.match(text)
        if d and (m or mid in self.active):
            key = m[2] if m else objective
            old = self._haul(mid)["drops"].get(key)
            self._haul(mid)["drops"][key] = {**d, "lost": bool(old and old.get("lost")), "got": max(d["got"], old["got"] if old else 0), "done": bool(old and old["done"]), "started": bool(old and old["started"]), "crates": old.get("crates", 0) if old else 0}
        elif m and m[1] == "pickup" and c:
            self.marker(mid, objective)
            self.active[mid]["picks"][m[2]]["at"] = place(c["at"])

    def tracked(self, mid, title, text):
        """The contract you're tracking, from the telemetry: its SCU, which counts up as you unload."""
        now = deliver(text)
        if not now:
            return
        same = [self.active[mid]] if mid in self.active else [h for h in self.active.values() if bare(h["title"]) == bare(title)]
        drops = [(h, k, d) for h in same for k, d in h["drops"].items() if not d["done"]]
        fits = [d for _, _, d in drops if (d["scu"], d["item"], d["to"]) == (now["scu"], now["item"], now["to"])]
        fits = fits or [d for h, k, d in drops if d["scu"] is None and (vague(now["to"]) or nth(goals(h["title"]), k, len(h["drops"])) in (None, now["to"]))]
        if fits:
            if now["got"] > fits[0]["got"]:         # it's going across, so it wasn't lost
                fits[0]["lost"] = False
            fits[0].update(now, got=max(now["got"], fits[0]["got"]))

    def started(self, mid, objective):
        """Some of it has been loaded or delivered: the game updates an objective as each lot goes across."""
        m, h = OBJECTIVE.match(objective), self.active.get(mid)
        for what in (h["picks"], h["drops"]) if m and h else ():
            if what is h["picks" if m[1] == "pickup" else "drops"] and m[2] in what:
                what[m[2]]["started"] = True
                what[m[2]]["crates"] = what[m[2]].get("crates", 0) + 1

    def _picks(self, h, key):
        """The pickups that feed a drop. As many of them as drops: one each. Else one feeds several, or several one."""
        return {key: h["picks"][key]} if key in h["picks"] and len(h["picks"]) == len(h["drops"]) else h["picks"]

    def wrecked(self):
        """The ship you were flying was destroyed, and what was aboard with it."""
        for h in self.active.values():
            for key, d in h["drops"].items():
                if not d["done"] and (d["got"] or d["started"] or any(p["done"] or p["started"] for p in self._picks(h, key).values())):
                    d["lost"] = True

    def completed(self, mid, objective):
        m, h = OBJECTIVE.match(objective), self.active.get(mid)
        if not m or not h:
            return
        if m[1] == "pickup":
            self.marker(mid, objective)
            h["picks"][m[2]]["done"] = True
        elif m[2] in h["drops"]:
            h["drops"][m[2]]["done"] = True

    def ended(self, mid, complete, when):
        self.titles.pop(mid, None)
        h = self.active.pop(mid, None)
        if h and h["drops"] and complete:
            self.done += 1
            self._unpaid.append(when or 0)

    def awarded(self, amount, when):
        self._unpaid = [t for t in self._unpaid if (when or 0) - t <= PAID_S]
        if self._unpaid:
            self._unpaid.pop(0)
            self.earned += amount

    def list(self):
        """[{"title", "from": [places], "picked": (done, of), "drops": [{"item", "scu" (None: not known), "got", "to", "from":
        [places still to pick up at], "loaded", "begun": {places where loading was started and not finished}, "in": about how much of it is in by then, "started" (delivering was), "about": "got" is only about right, "done", "lost" (with the ship)}]}], in the order accepted. A place is None if it isn't known."""
        out = []
        for h in self.active.values():
            picks, start, drops = h["picks"], origins(h["title"]), []
            ats = {k: p["at"] or nth(start, k, len(picks)) for k, p in picks.items()}
            for key, d in h["drops"].items():
                mine = self._picks(h, key)
                loaded = d["done"] or d["got"] > 0 or d["started"] or bool(mine) and all(p["done"] for p in mine.values())
                begun = {ats[k] for k, p in mine.items() if p["started"] and not p["done"]}
                left = list(dict.fromkeys(ats[k] for k, p in mine.items() if not p["done"])) if mine else [start[0] if len(start) == 1 else None]
                # one pickup for this drop alone: its crates are this drop's
                own = len(mine) == 1 and (len(h["drops"]) == 1 or len(picks) == len(h["drops"]))
                part = crossed(d["scu"], next(iter(mine.values()))["crates"]) if own and begun and d["scu"] and not loaded else 0
                # off the ship: what the telemetry says of the contract you're tracking, else its crates
                off = crossed(d["scu"], d.get("crates", 0)) if d["scu"] and not d["done"] else 0
                to = nth(goals(h["title"]), key, len(h["drops"])) if not d["to"] or vague(d["to"]) else None
                drops.append({"item": d["item"] or cargo(h["contract"]), "scu": d["scu"], "to": to or d["to"],
                              "from": [] if loaded else left, "parts": len(mine) > 1, "loaded": loaded, "begun": begun, "in": part, "started": d["started"] and not d["done"],
                              "got": (d["scu"] or 0) if d["done"] else min(max(d["got"], off), d["scu"] or 0), "about": off > d["got"], "done": d["done"], "lost": bool(d.get("lost")) and not d["done"]})
            if drops:
                out.append({"title": h["title"], "from": start or [None], "picked": (sum(p["done"] for p in picks.values()), len(picks)), "drops": drops})
        return out


def _left(hauls, loaded):
    going = [d for h in hauls for d in h["drops"] if not d["done"] and not d["lost"]]
    ds, part = [d for d in going if d["loaded"] == loaded], sum(d.get("in", 0) for d in going)
    return sum(d["scu"] - d["got"] for d in ds if d["scu"]) + (part if loaded else -part), any(d["scu"] is None for d in ds)


def aboard(hauls):
    """(SCU, True if there's more whose SCU isn't known)."""
    return _left(hauls, True)


def to_load(hauls):
    return _left(hauls, False)


def loading(hauls):
    """Whether a load is part way in, so aboard() and to_load() are only about right."""
    return any(d.get("in") or d.get("about") for h in hauls for d in h["drops"] if not d["done"] and not d["lost"])


def words(cargo):
    """{item: {"scu", "more", "part", "begun"}} as text: "13 Silicon, 40+ Tin, ? Carbon, part of 13 Iron (not finished), ~64 Copper left"."""
    return ", ".join(("part of " if c["part"] else "") + (f"{'~' if c.get('about') else ''}{c['scu']:,}{'+' if c['more'] else ''}" if c["scu"] else "?") + f" {item}" + (" left" if c.get("about") else " (not finished)" if c["begun"] else "") for item, c in cargo.items())


@functools.lru_cache(maxsize=64)
def _order(legs, start):
    """The places to fly to, by number, for the fewest stops, then the earliest deliveries. legs: ((places to load at), where
    it goes) for each drop. Everything that can be done at a place is done there. start: where you are, or None."""
    def visit(state, p):
        left = tuple(None if leg is None else (leg[0] - {p}, leg[1]) for leg in state)
        now = tuple(None if leg and leg[1] == p and not leg[0] else leg for leg in left)
        return now, sum(a is not None and b is None for a, b in zip(left, now))

    first, path = tuple((frozenset(a), b) for a, b in legs), ()
    if start is not None and visit(first, start)[0] != first:
        first, path = visit(first, start)[0], (start,)
    places = sorted({p for a, b in legs for p in (*a, b)})
    heap, seen = [(len(path), 0, path, first)], set()
    while heap:
        n, late, path, state = heapq.heappop(heap)
        if not any(state):
            return path
        if len(seen) > 3000:        # far more contracts than anyone takes: the best next stop each time, from here
            heap = []
        elif state in seen:
            continue
        seen.add(state)
        for p in places:
            new, dropped = visit(state, p)
            if new != state:
                # what's still to deliver waits for this stop too
                heapq.heappush(heap, (n + 1, late + dropped * (n + 1), path + (p,), new))
    return path


def now(todo, here=None):
    """What to do about the first of stops(), in capitals: go there, or get on with it. If you're at one that comes later,
    it says so: parked at stop 3, it's easy to think that's the one to do (2026-12-23)."""
    if todo[0]["here"]:
        return "YOU'RE HERE: " + " AND ".join(k.upper() for k in ("drop", "load") if todo[0][k]) + " NOW"
    later = here and next((s["place"] for s in todo[1:] if s["place"] and same_place(s["place"], here)), None)
    return f"FLY TO  ·  NOTHING TO DO AT {later.upper()} YET" if later else "FLY TO"


def stops(hauls, here=None):
    """[{"place", "here", "load", "drop", "contracts": how many have something there}], load and drop as words() takes them:
    where to go, in order, for the fewest stops. Where you are is first, if there's something to do there, and a place you
    go back to is in it twice. How far apart they are isn't known. place is None for one the game doesn't name."""
    names = []

    def index(name):
        for i, n in enumerate(names):
            if n == name or same_place(n, name):
                return i
        names.append(name)
        return len(names) - 1

    legs = [(h, d, {index(at): at for at in d["from"]}, index(d["to"])) for h in hauls for d in h["drops"] if not d["done"] and not d["lost"]]
    start = next((i for i, n in enumerate(names) if same_place(n, here)), None)
    out, left = [], [set(at) for _, _, at, _ in legs]
    for p in _order(tuple((tuple(sorted(at)), to) for _, _, at, to in legs), start):
        s, jobs = {"place": names[p], "here": not out and p == start, "load": {}, "drop": {}}, []
        for i, (h, d, at, to) in enumerate(legs):
            what = []
            if p in (left[i] or ()):
                left[i].discard(p)
                what.append(("load", d["parts"], at[p] in d["begun"]))
            if to == p and left[i] is not None and not left[i]:
                left[i] = None
                what.append(("drop", False, d["started"]))
            for kind, part, begun in what:
                c = s[kind].setdefault(d["item"], {"scu": 0, "more": False, "part": False, "begun": False})
                part_in = d.get("in", 0) if kind == "load" else 0
                c["scu"] += (d["scu"] or 0) - d["got"] - part_in
                c["about"] = c.get("about", False) or bool(part_in or kind == "drop" and d.get("about"))
                c["more"] |= d["scu"] is None
                c["part"] |= part
                c["begun"] |= begun
            if what and not h.get("run") and not any(j is h for j in jobs):
                jobs.append(h)
        out.append({**s, "contracts": len(jobs)})
    return out
