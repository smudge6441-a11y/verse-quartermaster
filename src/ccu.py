"""CCU planner tab: the cheapest way to a ship or a pack. A ship goes through ship upgrades (CCUs)
from one you have, counting the CCUs in your hangar and the CCUs and ships in your buy-back (from a
Hangar Manager import on the My fleet tab), pledge store CCUs at standalone prices and warbond CCUs
where the warbond price is known, against buying it outright. A pack is set against getting each of
its ships the cheapest way. Either can be paid for with new money, store credit, or credit from
melting pledges you own, and the plan with the least new money wins.

Store CCU prices follow RSI's rule: an upgrade from A to B costs B's price less A's standalone price,
and a warbond upgrade B's warbond price less A's. Warbonds are new money only; everything else can
be paid with store credit. Ship prices are UEX's copy of the pledge store (vehicles_prices), with
which ships and warbonds are on sale now from RSI's own upgrade tool (fleet.with_store); packs
are the Star Citizen Wiki's list of ship packages (starcitizen.tools), the discontinued ones left
out. What's on sale changes all the time, so it's a guide."""

import heapq
import html
import itertools
import json
import re
import urllib.parse
import urllib.request

import hangarmanager
from crafting import AMBER, DIM, GREEN
from fleet import Matcher, dollars, upgrade_ends
from itemfinder import STATIC_MAX_AGE, _cached

ANY = "any"         # From: whichever of your ships makes the cheapest plan
PACKS_PAGE = "https://starcitizen.tools/api.php?" + urllib.parse.urlencode(
    {"action": "parse", "page": "List_of_ship_packages", "prop": "wikitext", "format": "json"})
# Ships RSI doesn't sell on their own or let you upgrade into: you get them in a pack, or not at all
PACK_ONLY = re.compile(r"\b(Idris|Javelin|Odin)\b", re.I)
CASH_ONLY = {"Warbond CCU", "Buy (warbond)", "Buy pack (warbond)"}
PAY = [("New money", "cash"), ("Store credit, then new money", "credit"),
       ("Store credit and melting, then new money", "melt")]


# Data

def wiki_packs():
    """The Wiki's ship packages: [{name, price, ships (names), where}], discontinued ones left out."""
    req = urllib.request.Request(PACKS_PAGE, headers={"User-Agent": "starcitizen-quartermaster/1.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = json.load(r)["parse"]["wikitext"]["*"]
    out, section = [], ""
    for part in re.split(r"^(==+[^=\n]+==+)\s*$", text, flags=re.M):
        if re.match(r"==+", part):
            section = part.strip("= ")
            continue
        if "discontinued" in section.lower():
            continue
        for row in re.split(r"^\|-\s*$", part, flags=re.M)[1:]:
            cells = [c.strip() for c in re.split(r"^\|(?![-}])", row.split("|}")[0], flags=re.M)[1:]]
            if not cells or not cells[0]:
                continue
            price = next((dollars(m.group(1) or m.group(2)) for c in cells
                          for m in [re.search(r"\$\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*\$", c)] if m), 0)
            ships = [m.group(1).strip() for c in cells for line in c.splitlines()
                     for m in [re.fullmatch(r"\*?\s*\[\[([^\]|]+)(?:\|[^\]]*)?\]\]\s*", line.strip())] if m]
            name = html.unescape(re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", cells[0]))
            if price and ships:
                out.append({"name": name, "price": price, "ships": ships, "where": section})
    return out


def buyback_ship(name):
    """'Standalone Ships - Ironclad Assault - 2 Year' -> 'Ironclad Assault'; '' for packages."""
    if not re.match(r"Standalone Ships?\s*-", name or "", re.I):
        return ""
    n = re.sub(r"^Standalone Ships?\s*-\s*", "", name, flags=re.I)
    n = re.sub(r"\s+plus\s.*$", "", n, flags=re.I)
    for _ in range(2):
        n = re.sub(r"\s*-\s*(\d+ Years?.*|ILW|LTI|Imperator Subscribers)$", "", n, flags=re.I)
    return re.sub(r"\s+Warbond$", "", n, flags=re.I).strip()


def pool(buyback, match):
    """Your CCUs and buy-back ships as UEX ids: ([ccu], [ship]). Of several the same, the cheapest is kept."""
    ccus, ships = {}, {}
    for b in buyback:
        if b["type"] == "upgrade":
            f, t = upgrade_ends(b["name"])
            fv, tv = match(f) if f else "", match(t) if t else ""
            if not (fv and tv) or fv == tv:
                continue
            c = {"from": fv, "to": tv, "value": b["value"], "hangar": bool(b.get("active")), "name": b["name"]}
            key = (fv, tv, c["hangar"])
            if key not in ccus or c["value"] < ccus[key]["value"]:
                ccus[key] = c
        elif b["type"] == "ship":
            vid = match(buyback_ship(b["name"])) if buyback_ship(b["name"]) else ""
            if vid and (vid not in ships or b["value"] < ships[vid]["value"]):
                ships[vid] = {"vehicle": vid, "value": b["value"], "name": b["name"]}
    ccus = list(ccus.values())
    for i, c in enumerate(ccus):
        c["id"] = f"ccu{i}"
    return ccus, list(ships.values())


def meltable(ships, keep):
    """Pledges of yours that melt for store credit (what you paid): [{name, value, lti, ships}],
    leaving out any that hold a ship in keep, gifts and $0 pledges."""
    out = {}
    for e in ships:
        if e.get("included_with"):       # comes with a ship: no melt value of its own; keeping it keeps that pledge
            continue
        if not e.get("pledge_id") or e.get("source", "Pledge") != "Pledge":
            continue
        p = out.setdefault(e["pledge_id"], {"id": e["pledge_id"], "name": e.get("pledge") or e["name"],
                                            "value": dollars(e.get("cost")),
                                            "lti": False, "ships": [], "vehicles": set()})
        p["lti"] |= e.get("insurance") == "LTI"
        p["ships"].append(e["name"])
        p["vehicles"].add(e.get("vehicle"))
    for e in ships:
        if e.get("included_with") and e.get("pledge_id") in out:
            out[e["pledge_id"]]["vehicles"].add(e.get("vehicle"))
    return [p for p in out.values() if p["value"] > 0 and not p["vehicles"] & keep]


def choose_melts(pledges, need):
    """The pledges to melt for need in credit: fewest with LTI, then the least credit left over, then
    the fewest pledges. None if all of them aren't enough."""
    if need <= 0:
        return []
    if sum(p["value"] for p in pledges) < need - 0.005:
        return None
    if len(pledges) <= 16:
        best = None
        for n in range(1, len(pledges) + 1):
            for combo in itertools.combinations(pledges, n):
                total = sum(p["value"] for p in combo)
                if total >= need - 0.005:
                    key = (sum(p["lti"] for p in combo), round(total, 2), n)
                    if best is None or key < best[0]:
                        best = (key, list(combo))
        return best[1]
    # Many pledges: the biggest without LTI first, then the smallest that's still enough
    out = []
    for p in sorted(pledges, key=lambda p: (p["lti"], -p["value"])):
        if sum(x["value"] for x in out) >= need - 0.005:
            break
        out.append(p)
    return out


class Planner:
    """Cheapest routes over ships. A step is (how, from, to, cost, note, id); id is the CCU or buy-back
    ship it uses up, or ""."""

    def __init__(self, vehicles, pledge, ccus, bb_ships, warbond=True, buyback=True, on_sale=True,
                 pack_only=frozenset(), guess=frozenset()):
        """guess: ships not on sale now to plan for anyway, at their last store price, as if they were back
        on sale as a standard pledge (no warbond), so a plan can count on store credit for them."""
        self.v = vehicles
        self.guess = frozenset(guess)
        self.pack_only = pack_only
        self.price = {k: p["price"] for k, p in pledge.items() if p.get("price")}    # what a ship counts for
        # What you can buy or upgrade to: the ships on sale now, or every ship with a price, but never
        # one that only comes in packs
        self.sale = {k: p for k, p in self.price.items()
                     if (not on_sale or pledge[k].get("on_sale")) and k not in pack_only}
        # What a store CCU can upgrade into: also ships sold only as an upgrade now (a Best in Show
        # Edition Upgrade at full price). Without RSI's store, what's on sale
        self.up = {k: p for k, p in self.price.items()
                   if (not on_sale or pledge[k].get("upgrade_to", pledge[k].get("on_sale"))) and k not in pack_only}
        for k in self.guess:
            if k in self.price and k not in pack_only:
                self.sale.setdefault(k, self.price[k])
                self.up.setdefault(k, self.price[k])
        self.wb = {k: p["warbond"] for k, p in pledge.items()
                   if warbond and p.get("price") and 0 < (p.get("warbond") or 0) < p["price"]
                   and (not on_sale or p.get("on_sale_warbond")) and k not in pack_only}
        self.ccus = {}
        for c in ccus:
            if c["hangar"]:
                step = ("Your CCU", c["from"], c["to"], 0.0, c["name"], c["id"])
            elif buyback:
                diff = self.price.get(c["to"], 0) - self.price.get(c["from"], 0)
                cost = c["value"] or diff
                if cost <= 0:
                    continue
                step = ("Buy back CCU", c["from"], c["to"], float(cost),
                        c["name"] + ("" if c["value"] else "\nNo price in buy-back: counted at the store price"), c["id"])
            else:
                continue
            self.ccus.setdefault(c["from"], []).append(step)
        self.bb_ships = [s for s in bb_ships if s["value"] > 0] if buyback else []

    def store(self, vid):
        """Cheapest way to buy a ship in the store: (price, how)."""
        if vid in self.wb:
            return self.wb[vid], "Buy (warbond)"
        return self.sale.get(vid), "Buy (when on sale)" if vid in self.guess else "Buy"

    def fresh(self):
        """Starting points when you start from nothing: buy any ship, or buy one back."""
        src = {}
        for vid in set(self.sale) | set(self.wb):
            cost, how = self.store(vid)
            src[vid] = (float(cost), [(how, "", vid, float(cost), "Pledge store", "")])
        for s in self.bb_ships:
            if s["vehicle"] not in src or s["value"] < src[s["vehicle"]][0]:
                src[s["vehicle"]] = (float(s["value"]), [("Buy back", "", s["vehicle"], float(s["value"]), s["name"],
                                                          "bb" + s["vehicle"])])
        return src

    def edges(self, u, used):
        for step in self.ccus.get(u, []):
            if step[5] not in used:
                yield step
        pu = self.price.get(u)
        if not pu:
            return
        for vid, p in self.up.items():
            if p > pu:
                if vid in self.guess:
                    yield ("Store CCU (when on sale)", u, vid, float(p - pu),
                           "Not on sale now: at its last store price, for when it's back", "")
                else:
                    yield ("Store CCU", u, vid, float(p - pu), "", "")
        for vid, p in self.wb.items():
            if p > pu:
                yield ("Warbond CCU", u, vid, float(p - pu), "", "")

    def routes(self, sources, used=frozenset()):
        """Dijkstra from sources {vid: (cost, steps)}, skipping the CCUs and buy-back ships in used.
        Returns Routes: .get(vid) -> (cost, steps) or None, fewer steps on a tie."""
        dist, prev, done = {}, {}, set()
        for vid, (cost, steps) in sources.items():
            key = (round(cost, 2), len(steps))
            if not (steps and steps[0][5] in used) and (vid not in dist or key < dist[vid]):
                dist[vid], prev[vid] = key, (None, steps)
        heap = [(k, vid) for vid, k in dist.items()]
        heapq.heapify(heap)
        while heap:
            k, u = heapq.heappop(heap)
            if u in done or k != dist[u]:
                continue
            done.add(u)
            for step in self.edges(u, used):
                v = step[2]
                nk = (round(k[0] + step[3], 2), k[1] + 1)
                if v not in done and (v not in dist or nk < dist[v]):
                    dist[v], prev[v] = nk, (u, step)
                    heapq.heappush(heap, (nk, v))
        return Routes(dist, prev)

    def outright(self, vid):
        """Buying a ship with no upgrade: (cost, steps), at its last store price if it isn't on sale now."""
        cost, how = self.store(vid)
        if cost:
            return float(cost), [(how, "", vid, float(cost), "Pledge store", "")]
        if vid in self.price and vid not in self.pack_only:
            # Not sold alone now (often why a pack exists): its last store price
            return float(self.price[vid]), [("Not on sale", "", vid, float(self.price[vid]),
                                             "Not sold on its own now: counted at its last store price", "")]
        return None

    def value(self, vid):
        """What a ship of yours is worth in the store, given up when you upgrade it."""
        return float(self.price.get(vid, 0))

    def mine(self, starts, used=frozenset()):
        """Routes from any of your ships in starts, each costing nothing to start from."""
        return self.routes({s: (0.0, []) for s in starts}, used)

    def pack(self, ships, starts, fresh_ok=True):
        """Each ship of a pack the cheapest way: each of your ships in starts upgraded into at most one
        of them where that saves money after its own store value (the biggest saving first; one you
        already have counts as got), the rest from scratch
        (fresh_ok) or bought outright, with no CCU or buy-back ship counted twice: [(vid, cost, steps)]."""
        fresh = self.fresh() if fresh_ok else {}
        used, out, free, cache = set(), [None] * len(ships), list(starts), {}

        def route(src, vid):
            key = (src, frozenset(used))
            if key not in cache:
                cache[key] = self.routes(fresh if src is None else {src: (0.0, [])}, key[1])
            r = cache[key].get(vid)
            if r and src is not None and not r[1]:
                r = (0.0, [("You have one", src, vid, 0.0, "Already in your hangar", "")])
            return r

        def alone(vid):
            r, o = route(None, vid) if fresh_ok else None, self.outright(vid)
            return r if r and (not o or r[0] <= o[0]) else o

        def take(i, r):
            out[i] = (ships[i], r[0], r[1]) if r else (ships[i], None, [])
            used.update(s[5] for s in (r[1] if r else []) if s[5])

        left = set(range(len(ships)))
        while free and left:
            best = None
            for i in left:
                a = alone(ships[i])
                for o in free:
                    r = route(o, ships[i])
                    if not r:
                        continue
                    # Upgrading a ship of yours gives it up, so it costs its store value too
                    saving = (a[0] if a else 1e9) - r[0] - (0 if r[1][0][0] == "You have one" else self.value(o))
                    if saving > 0.005 and (best is None or saving > best[0]):
                        best = (saving, i, o, r)
            if not best:
                break
            _s, i, o, r = best
            take(i, r)
            left.discard(i)
            free.remove(o)
        for i in sorted(left, key=lambda i: -(alone(ships[i]) or (0,))[0]):
            take(i, alone(ships[i]))
        return out


class Routes:
    """Dijkstra's result: the cost and steps to each ship reached, rebuilt from the links back."""

    def __init__(self, dist, prev):
        self.dist, self.prev = dist, prev

    def get(self, vid):
        if vid not in self.dist:
            return None
        steps, v = [], vid
        while self.prev[v][0] is not None:
            v, step = self.prev[v]
            steps.append(step)
        return self.dist[vid][0], self.prev[v][1] + steps[::-1]


def split(steps):
    """(new money only, payable with store credit) for a list of steps."""
    cash = sum(s[3] for s in steps if s[0] in CASH_ONLY)
    return cash, sum(s[3] for s in steps) - cash


def load(force=False, progress=None):
    """The packs on sale: RSI's store as Hangar Manager last read it signed in, if it has; else the
    Wiki's ship packs, cached for a week."""
    try:
        rsi = hangarmanager.store_packs()
    except Exception:       # the extension's storage unreadable: the Wiki will do
        rsi = None
    if rsi and rsi[1]:
        return [dict(p, read=rsi[0][:10]) for p in rsi[1]]
    return _cached("ccu_packs.json", 7 * STATIC_MAX_AGE, wiki_packs, force, progress, "the Wiki's ship packs")
