"""The cargo run you've picked to fly, and the route to its next stop.

You pick a run on the Trade routes page ("Fly this run"); the Stream Deck's CARGO ROUTE key then asks HCS (a
VoiceAttack profile) to set a course: to where you buy the cargo, then, once you've been there or bought it, to
where you sell it, and round again. HCS works the game's star map with key presses, so only the key in the game does
it, never a click in Quartermaster's window. It clears the route you had.

HCS takes places by name: SAME and OTHER have those that buy or sell cargo. A place in neither can't be
routed to: the gateways aren't, as HCS has one name for both ends."""
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

import voiceattack

FILE = os.path.expanduser("~/.local/share/sc-planner/game/cargo-run.json")
BEFORE_S = 1800     # cargo bought this long before you picked the run is the run's too
AGAIN_S = 20        # HCS takes about 17 s: a second press before that is ignored

# the same name in HCS as in the trade data (a Lagrange station there without its "HUR-L2")
SAME = {
    "Ambitious Dream Station", "Ashland", "Baijini Point", "Beautiful Glen Station", "Brio's Breaker Yard",
    "Bueno Ravine", "Canard View", "Chawla's Beach", "Checkmate Station", "Endgame", "Endless Odyssey Station",
    "Everus Harbor", "Faint Glen Station", "Faithful Dream Station", "Fallow Field", "Gaslight",
    "Green Glade Station", "High Course Station", "Jackson's Swap", "Last Landings", "Levski",
    "Lively Pathway Station", "Long Forest Station", "Lorville", "Megumi Refueling", "Melodic Fields Station",
    "Modern Express Station", "Modern Icarus Station", "New Babbage", "Orbituary", "Orison", "Patch City",
    "People's Service Station Alpha", "People's Service Station Delta", "People's Service Station Lambda",
    "People's Service Station Theta", "Port Tressler", "Rat's Nest", "Rayari Deltana Research Outpost",
    "Red Crossroads Station", "Ruin Station", "Rustville", "Sacren's Plot", "Seer's Canyon", "Seraphim Station",
    "Shallow Fields Station", "Shallow Frontier Station", "Shepherd's Rest", "Starlight Service Station",
    "Sunset Mesa", "Terra Mills HydroFarm", "Thundering Express Station", "Wide Forest Station",
    "Yellow Core Station",
}
# and those it calls something else
OTHER = {
    "ArcCorp Mining Area 045": "ArcCorp Mining Area zero four five",
    "ArcCorp Mining Area 048": "ArcCorp Mining Area zero four eight",
    "ArcCorp Mining Area 056": "ArcCorp Mining Area zero five six",
    "ArcCorp Mining Area 061": "ArcCorp Mining Area zero six one",
    "ArcCorp Mining Area 141": "ArcCorp Mining Area one four one",
    "ArcCorp Mining Area 157": "ArcCorp Mining Area one five seven",
    "Area 18": "Area18",
    "Deakins Research": "Deakins Research Outpost",
    "Devlin Scrap & Salvage": "Devlin Scrap and Salvage",
    "Dudley & Daughters": "Dudley and Daughters",
    "HDMS-Anderson": "Anderson",
    "HDMS-Bezdek": "Bezdek",
    "HDMS-Edmond": "Edmond",
    "HDMS-Hadley": "Hadley",
    "HDMS-Hahn": "Mining Station Hahn",
    "HDMS-Lathan": "Lathan",
    "HDMS-Norgaard": "Norgaard",
    "HDMS-Oparei": "Oparei",
    "HDMS-Perlman": "Perlman",
    "HDMS-Pinewood": "Pinewood",
    "HDMS-Ryder": "Ryder",
    "HDMS-Stanhope": "Stanhope",
    "HDMS-Thedus": "Thedus",
    "HDMS-Woodruff": "Woodruff",
    "Hickes Research": "Hickes Research Outpost",
    "Rayari Anvik Research Outpost": "Rayari Anvik",
    "Rayari Cantwell Research Outpost": "Rayari Cantwell",
    "Rayari Kaltag Research Outpost": "Rayari Kaltag",
    "Rayari McGrath Research Outpost": "Rayari McGrath",
    "Reclamation & Disposal Orinth": "Reclamation and Disposal Orinth",
    "Rod's Fuel 'N Supplies": "Rod's Fuel N Supplies",
    "Samson & Son's Salvage Center": "Samson and Son's Salvage Center",
    "Shubin Mining Facility SAL-2": "Shubin Mining Facility S A L two",
    "Shubin Mining Facility SAL-5": "Shubin Mining Facility S A L five",
    "Shubin Mining Facility SCD-1": "Shubin Mining Facility S C D one",
    "Shubin Mining Facility SM0-10": "Shubin Mining Facility S M zero ten",
    "Shubin Mining Facility SM0-13": "Shubin Mining Facility S M zero thirteen",
    "Shubin Mining Facility SM0-18": "Shubin Mining Facility S M zero eighteen",
    "Shubin Mining Facility SM0-22": "Shubin Mining Facility S M zero twenty two",
    "The Golden Riviera": "Golden Riviera",
}

_lock = threading.RLock()
_run = None             # None: not read yet; {} for no run


def hcs_name(place):
    """What HCS calls a place, or None if it doesn't know it."""
    bare = re.sub(r"^[A-Z]{3}-L\d ", "", place or "")
    if bare == "Area18":
        return bare
    return OTHER.get(place) or (bare if bare in SAME else None)


def same_place(a, b):
    """The game, its log and the trade data write places differently: "HUR L2", "HUR-L2 Faithful Dream Station"."""
    if not a or not b:
        return False
    ca, cb = (re.match(r"(HUR|CRU|ARC|MIC)[- ]?L(\d)\b", x, re.I) for x in (a, b))
    if ca and cb:
        return ca[0].upper().replace(" ", "-") == cb[0].upper().replace(" ", "-")
    a, b = (re.sub(r"^the |[^a-z0-9]", "", re.sub(r"^[a-z]{3}[- ]l\d ", "", x.lower())) for x in (a, b))
    return bool(a) and a == b


def _save():
    try:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(_run, f, indent=1)
        os.replace(FILE + ".tmp", FILE)
    except OSError:
        pass


def current():
    """The run, or None: {commodity, commodity_id, scu, buy, sell, cost, profit, next ("buy" or "sell"), chosen, sent}."""
    global _run
    with _lock:
        if _run is None:
            try:
                with open(FILE, encoding="utf-8") as f:
                    _run = json.load(f)
                if not (isinstance(_run, dict) and _run.get("next") in ("buy", "sell") and _run.get("buy") and _run.get("sell")):
                    _run = {}
            except (OSError, ValueError):
                _run = {}
        return dict(_run) if _run else None


def choose(route):
    """Fly this one (a routes.Route)."""
    global _run
    with _lock:
        _run = {"commodity": route.commodity["name"], "commodity_id": str(route.buy.get("commodity", "")), "scu": route.scu,
                "buy": route.origin["place"], "sell": route.dest["place"], "cost": route.investment, "profit": route.profit,
                "next": "buy", "chosen": time.time(), "since": time.time() - BEFORE_S, "picked": time.time(), "sent": 0}
        _save()
        return dict(_run)


def clear():
    global _run
    with _lock:
        _run = {}
        _save()


def see(place, lots=(), trades=(), jumping=False):
    """You're at place, holding these lots (game_live.cargo_lots) after these trades (cargo_trades), in a quantum jump or
    not: on to the next stop if this one's done, and the sales go on the record."""
    with _lock:
        r = current()
        if not r:
            return
        was = dict(_run)
        got, sold = held(r, lots), _record(r, trades)
        done = same_place(place, r[r["next"]])
        if r["next"] == "buy" and not done:
            done = got > 0
        elif r["next"] == "sell" and not done:
            done = sold and not got         # sold it, wherever that was
        if done:
            _run["next"] = "sell" if r["next"] == "buy" else "buy"
            if r["next"] == "sell":     # cargo from the last round doesn't count for the next one
                _run.update(chosen=time.time(), since=time.time(), last=_since(r), picked=_picked(r))
            for k in ("at", "left"):
                _run.pop(k, None)
        if _run["next"] == "sell":
            if got and not _run.get("at"):
                _run["at"] = _bought_at(r, lots) or (place if _named(place) else r["buy"])
            # the game doesn't say when cargo you bought is loaded: it's taken as aboard once you've jumped away with it
            if jumping or same_place(place, r["sell"]):
                _run["left"] = True
        if _run != was:
            _save()


def _named(place):
    return bool(place) and place != "Quantum travel" and not place.endswith(" space")


def _since(r):
    return r.get("since", r["chosen"] - BEFORE_S)


def _picked(r):
    return r.get("picked", r["chosen"])


def _mine(r, rows):
    return [x for x in rows if r["commodity_id"] and str(x.get("commodity_id", "")) == r["commodity_id"]]


def held(r, lots, since=None):
    """SCU of the run's cargo you've bought and not sold yet, by the cargo record."""
    since = _since(r) if since is None else since
    return round(sum(l.get("scu") or 0 for l in _mine(r, lots) if _when(l.get("bought")) > since))


def _bought_at(r, lots):
    """Where the run's cargo was bought, if the record has more than the system."""
    return next((l["where"] for l in _mine(r, lots) if _when(l.get("bought")) > _since(r)
                 and l.get("where") not in (None, "", "Stanton", "Pyro", "Nyx")), None)


def job(here=None, lots=()):
    """The run as hauls.Hauls.list() has a contract, for the HAULING page, or None. "run" tells them apart."""
    r = current()
    if not r:
        return None
    scu, loaded = held(r, lots), r["next"] == "sell" and bool(r.get("left"))
    if r["next"] == "buy" and not scu and "last" in r and same_place(here, r["sell"]):
        scu = held(r, lots, r["last"])      # you're there, and it isn't sold yet
        loaded = scu > 0
    start = r.get("at") or r["buy"]
    drop = {"item": r["commodity"], "scu": scu or r["scu"], "to": r["sell"], "from": [] if loaded else [start], "parts": False,
            "loaded": loaded, "begun": set(), "in": 0, "started": False, "got": 0, "about": False, "done": False, "lost": False}
    return {"title": "Cargo run", "run": True, "bought": scu > 0, "from": [start], "picked": (int(loaded), 1), "drops": [drop]}


# what the runs made, for the HAULING page's totals: {"time|guid" of a sale: {"at", "channel", "round", "earned"}}
SALES = os.path.expanduser("~/.local/share/sc-planner/game/cargo-sales.json")
SALES_KEPT = 500
_sales = None


def _read_sales():
    global _sales
    if _sales is None:
        try:
            with open(SALES, encoding="utf-8") as f:
                _sales = json.load(f)
        except (OSError, ValueError):
            _sales = {}
        if not isinstance(_sales, dict):
            _sales = {}
    return _sales


def _record(r, trades):
    """Put the sales of the run's cargo since you picked it on the record, less what that cargo cost. True if there's a
    new one. The cargo record can still correct a sale's SCU, or take it back if the shop turned it down."""
    global _sales
    if not trades:
        return False
    new, scu, cost, start, sold, channel = {}, 0, 0, "", False, None
    ours = [t for t in _mine(r, trades) if _when(t["time"]) > _picked(r) - BEFORE_S]       # not cargo lost or left long ago
    for t in sorted(ours, key=lambda t: (t.get("channel", "LIVE"), t["time"])):
        if t.get("channel", "LIVE") != channel:
            scu, cost, start, sold, channel = 0, 0, "", False, t.get("channel", "LIVE")
        if t["side"] == "buy":
            if sold:                    # the first buy after a sale starts another round
                scu, cost, start, sold = 0, 0, "", False
            scu, cost, start = scu + t["scu"], cost + t["scu"] * t["unit"], start or t["time"]
            continue
        sold = True
        if _when(t["time"]) > _picked(r):
            each = cost / scu if scu else r["cost"] / r["scu"] if r["scu"] else 0
            new[f"{t['time']}|{t.get('guid', '')}"] = {
                "at": _when(t["time"]), "channel": channel, "commodity": r["commodity_id"],
                "round": f"{r['commodity_id']}|{start or _picked(r)}", "earned": round((t.get("paid") or t["scu"] * t["unit"]) - each * t["scu"])}
    old, first = _read_sales(), min(_when(t["time"]) for t in trades)
    keep = {k: s for k, s in old.items() if k in new or s["commodity"] != r["commodity_id"] or s["at"] <= max(_picked(r), first)}
    now = dict(sorted({**keep, **new}.items())[-SALES_KEPT:])
    fresh = any(k not in old for k in new)
    if now != old:
        _sales = now
        try:
            with open(SALES + ".tmp", "w", encoding="utf-8") as f:
                json.dump(now, f, indent=1)
            os.replace(SALES + ".tmp", SALES)
        except OSError:
            pass
    return fresh


def totals(channel, since):
    """(loads sold, what they made after paying for the cargo) on your runs since then. channel: as in the cargo record."""
    with _lock:
        mine = [s for s in _read_sales().values() if s["channel"] == channel and s["at"] >= since]
    return len({s["round"] for s in mine}), sum(s["earned"] for s in mine)


def _when(iso):
    """A time from the cargo record (UTC, as Game.log writes it) as epoch seconds; 0 if there's none."""
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return 0


def go(busy=None, run=voiceattack.run_now):
    """The CARGO ROUTE key: ask HCS for a route to the next stop. (did it, what to say). busy: why it can't now."""
    with _lock:
        r = current()
        if not r:
            return False, "No cargo run picked: choose one on Trade routes and press Fly this run"
        place = r[r["next"]]
        if busy:
            return False, busy
        if time.time() - r["sent"] < AGAIN_S:
            return False, f"Already setting the route to {place}"
        name = hcs_name(place)
        if not name:
            return False, f"HCS doesn't know {place}: set this one on the star map"
        if not run(f"set a course to {name}"):
            return False, "VoiceAttack isn't running"
        _run["sent"] = time.time()
        _save()
        return True, f"Setting a route to {place}"
