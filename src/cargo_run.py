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
                "next": "buy", "chosen": time.time(), "sent": 0}
        _save()
        return dict(_run)


def clear():
    global _run
    with _lock:
        _run = {}
        _save()


def see(place, lots=()):
    """You're at place, holding these lots (game_live.cargo_lots): on to the next stop if this one's done."""
    with _lock:
        r = current()
        if not r:
            return
        done = same_place(place, r[r["next"]])
        if r["next"] == "buy" and not done:
            done = any(r["commodity_id"] and str(l.get("commodity_id", "")) == r["commodity_id"]
                       and _when(l.get("bought")) > r["chosen"] for l in lots)
        if done:
            _run["next"] = "sell" if r["next"] == "buy" else "buy"
            _run["chosen"] = time.time() if r["next"] == "sell" else r["chosen"]       # cargo from the last round doesn't count
            _save()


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
