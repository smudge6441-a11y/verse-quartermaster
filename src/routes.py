"""Trade route finder: every buy-here, sell-there pair for one commodity, sized to
the ship's cargo, the budget and the stock/demand reported at each end."""

import time

import stock
from dataclasses import dataclass, field

SORTS = {"profit": "Most profit per trip",
         "per_gm": "Most profit per Gm flown",
         "roi": "Best return on investment"}
LOADING = {"any": "Any loading",
           "buy": "Auto-load where I buy",
           "both": "Auto-load at both ends"}


@dataclass
class Options:
    scu: int = 0
    boxes: list = field(default_factory=list)   # box sizes the ship takes, [] = any
    budget: int = 0                             # 0 = no limit
    system: str = ""                            # system trips start in, "" = any
    same_system: bool = True
    start: list = field(default_factory=list)   # terminal ids at the station I'm at, [] = anywhere
    loading: str = "any"
    illegal: bool = False
    volatile: bool = False
    max_age_days: float = 14
    stocked: bool = False                       # only from places reported at least half full
    careful: bool = False                       # count on less of the stock the older its report is
    sort: str = "profit"
    limit: int = 300


@dataclass
class Route:
    commodity: dict
    origin: dict
    dest: dict
    buy: dict           # price row at origin
    sell: dict          # price row at destination
    scu: int
    profit: float
    distance: float     # Gm, None if unknown
    limited_by: str     # what capped the SCU: cargo, budget, stock, demand
    then: object = None  # best Route out of the destination

    @property
    def investment(self):
        return self.scu * self.buy["buy"]

    @property
    def per_scu(self):
        return self.sell["sell"] - self.buy["buy"]

    @property
    def roi(self):
        return self.profit / self.investment if self.investment else 0

    @property
    def per_gm(self):
        # Same-orbit hops still cost a takeoff, landing and loading: count them as 10 Gm
        return self.profit / max(self.distance, 10) if self.distance is not None else None

    @property
    def oldest(self):
        return min(self.buy["updated"], self.sell["updated"])


def _box_ok(t, boxes):
    """The ship can take at least one box size the terminal hands out."""
    return not boxes or not t["max_box"] or min(boxes) <= t["max_box"]


def _sort_key(sort):
    if sort == "per_gm":
        return lambda r: (r.per_gm is not None, r.per_gm or 0, r.profit)
    if sort == "roi":
        return lambda r: (r.roi, r.profit)
    return lambda r: (r.profit, -(r.distance if r.distance is not None else 1e9))


def _all(d, o):
    """Every route anywhere that passes the filters, and the best one out of each terminal."""
    cutoff = time.time() - o.max_age_days * 86400 if o.max_age_days else 0
    if not o.scu:
        return [], {}   # no hold to fill (no ship picked): no routes, and nothing to carry on with

    buys, sells, marked = [], {}, stock.marks()
    for p in d.prices:
        if p["updated"] < cutoff:
            continue
        c, t = d.commodities[p["commodity"]], d.terminals[p["terminal"]]
        if (c["illegal"] and not o.illegal) or (c["volatile"] and not o.volatile) or not _box_ok(t, o.boxes):
            continue
        # Stock 0 is out of stock: UEX only reports 0 SCU with its "out of stock" level
        if (p["buy"] > 0 and p["stock"] > 0 and (o.loading == "any" or t["auto_load"]) and not stock.empty(p, marked)
                and not (o.stocked and 0 < (p.get("level") or 0) < stock.GOOD)):
            buys.append(p)
        if p["sell"] > 0 and (o.loading != "both" or t["auto_load"]):
            sells.setdefault(p["commodity"], []).append(p)

    routes = []
    for b in buys:
        origin = d.terminals[b["terminal"]]
        for s in sells.get(b["commodity"], ()):
            if s["terminal"] == b["terminal"] or s["sell"] <= b["buy"]:
                continue
            dest = d.terminals[s["terminal"]]
            if o.same_system and dest["system"] != origin["system"]:
                continue
            caps = [(o.scu, "cargo")]
            if o.budget:
                caps.append((o.budget // b["buy"], "budget"))
            caps.append((stock.count_on(b) if o.careful else b["stock"], "stock"))
            if s["demand"] > 0:
                caps.append((s["demand"], "demand"))
            scu, why = min(caps, key=lambda c: c[0])
            if int(scu) <= 0:
                continue
            routes.append(Route(d.commodities[b["commodity"]], origin, dest, b, s, int(scu),
                                int(scu) * (s["sell"] - b["buy"]),
                                d.distance(b["terminal"], s["terminal"]), why))

    key = _sort_key(o.sort)
    best_from = {}
    for r in routes:
        cur = best_from.get(r.buy["terminal"])
        if cur is None or key(r) > key(cur):
            best_from[r.buy["terminal"]] = r
    return routes, best_from


def find(d, o):
    """Routes for options o, best first, each with its best follow-on trip."""
    routes, best_from = _all(d, o)
    # The system filter picks where trips start ("same system" decides where they end);
    # follow-on trips can start wherever the first one ends
    if o.start:
        routes = [r for r in routes if r.buy["terminal"] in o.start]
    elif o.system:
        routes = [r for r in routes if r.origin["system"] == o.system]
    routes.sort(key=_sort_key(o.sort), reverse=True)
    routes = routes[:o.limit]
    for r in routes:
        r.then = best_from.get(r.sell["terminal"])
    return routes


@dataclass
class Sale:
    dest: dict
    row: dict           # price row where it's sold
    scu: int            # SCU they'll take
    value: float        # aUEC for those SCU
    distance: float     # Gm from where I am, None if unknown or nowhere picked
    then: object = None  # best Route out of there


def sell(d, o, commodity, scu):
    """Where to sell scu of commodity (id) I'm carrying, best price first. Uses the
    trade filters for prices, loading, boxes and system, but not the illegal or
    volatile ones: if it's in the hold it has to go somewhere."""
    cutoff = time.time() - o.max_age_days * 86400 if o.max_age_days else 0
    here = o.start
    system = d.terminals[here[0]]["system"] if here else o.system
    _, best_from = _all(d, o)
    out = []
    for p in d.prices:
        if p["commodity"] != commodity or p["sell"] <= 0 or p["updated"] < cutoff:
            continue
        t = d.terminals[p["terminal"]]
        if not _box_ok(t, o.boxes) or (o.loading == "both" and not t["auto_load"]):
            continue
        if o.same_system and system and t["system"] != system:
            continue
        take = min(scu, p["demand"]) if p["demand"] > 0 else scu
        dists = [x for x in (d.distance(h, p["terminal"]) for h in here) if x is not None]
        out.append(Sale(t, p, take, take * p["sell"], min(dists) if dists else None,
                        best_from.get(p["terminal"])))
    out.sort(key=lambda s: (s.value, -(s.distance if s.distance is not None else 1e9)), reverse=True)
    return out
