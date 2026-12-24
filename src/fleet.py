"""Fleet tab: the ships you own, from your RSI hangar or bought in game. Import your hangar from the
Hangar Manager browser extension (hangarmanager.py), by hand or by itself whenever it saves a newer
one, or add ships by hand, and see each one's role, size, cargo and
crew, its insurance and pledge, whether it's flyable this patch (and its loaners if not) and
what it costs in the pledge store and in game.

Data: UEX (api.uexcorp.space): vehicles (maker, role, size, concept or flyable, loaners; a ship
RSI's ship matrix calls flight-ready, or one in FLYABLE_NOW, is flyable whatever UEX says; a ship UEX
doesn't have yet comes from that matrix),
vehicles_prices (pledge store) and vehicles_purchases_prices_all (in-game shops); what the pledge
store sells now from RSI's own upgrade tool. Your fleet is
kept in fleet.json next to the app's cache, not in the cache, so a refresh never loses it."""

import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

from crafting import AMBER, CACHE, DIM, GREEN, _get, matches
from itemfinder import PRICE_MAX_AGE, STATIC_MAX_AGE, UEX, _cached, _read, money
from ships import ROLES, _listings, with_known
import threading


def _tmp(path):
    """A temp name for writing path: one per thread, so two tabs saving the same cache file at once don't clash."""
    return f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"


# Next to the settings, not in the cache: the cache folder is one that may get cleared
FLEET = os.path.expanduser("~/.config/sc-planner/fleet.json")
PADS = {"XS": "Snub", "S": "Small", "M": "Medium", "L": "Large", "XL": "Capital"}
SIZE_ORDER = {"Snub": 0, "Small": 1, "Medium": 2, "Large": 3, "Capital": 4, "Vehicle": -1}
INSURANCE = ["LTI", "120 months", "72 months", "24 months", "12 months", "6 months", "3 months", "None"]
SOURCES = ["Pledge", "Bought in game", "Gift / reward"]
VEHICLES = "fleet_ships2.json"      # UEX ships and the few only RSI lists, shared with the Careers tab


def norm(s):
    return re.sub(r"[^a-z0-9]", "", html.unescape(s or "").lower())


def words(s):
    return frozenset(re.findall(r"[a-z0-9]+", html.unescape(s or "").lower()))


def _vehicles():
    out = {}
    for v in _get(f"{UEX}/vehicles")["data"]:
        roles = [label for k, label in ROLES if v.get(k)]
        out[str(v["id"])] = {
            "name": html.unescape(v.get("name_full") or v.get("name") or "?"),
            "short": html.unescape(v.get("name") or ""), "slug": v.get("slug") or "", "maker": html.unescape(v.get("company_name") or ""),
            "scu": v.get("scu") or 0, "crew": v.get("crew") or "", "roles": roles,
            "size": "Vehicle" if v.get("is_ground_vehicle") else PADS.get(v.get("pad_type") or "", ""),
            "concept": bool(v.get("is_concept")), "salvage": bool(v.get("is_salvage")),
            "loaners": [x for x in str(v.get("ids_vehicles_loaners") or "").split(",") if x.strip()],
        }
    try:
        out.update(only_rsi(out, _rsi_matrix()))
    except Exception:   # RSI unreachable: the ones found last time
        old = (_read(os.path.join(CACHE, VEHICLES)) or {}).get("data") or {}
        out.update({vid: v for vid, v in old.items() if vid.startswith(RSI_ID) and not Matcher(out)(v["name"])})
    return out


RSI_ID = "rsi-"         # ids of the ships that come from RSI's ship matrix, not UEX


def only_rsi(vehicles, matrix):
    """RSI's ships that UEX doesn't have (the Greycat MFC for weeks after it came out), as UEX's are kept.
    One is left out if any UEX ship's name holds all its words: RSI's "Nova" is UEX's "Tumbril Nova Tank"."""
    match, have, out = Matcher(vehicles), [words(v["name"]) for v in vehicles.values()], {}
    for s in matrix:
        name = html.unescape(s.get("name") or "").strip()
        need = store_key(name) or words(name)
        if not name or not s.get("id") or match(name) or any(need <= h for h in have):
            continue
        ready = s.get("production_status") == "flight-ready"
        # RSI doesn't say what's a ground vehicle, but a finished one has no flight speed
        ground = ready and not float(s.get("scm_speed") or 0)
        maker = html.unescape((s.get("manufacturer") or {}).get("name") or "")
        focus = html.unescape(s.get("focus") or "").lower()
        out[f"{RSI_ID}{s['id']}"] = {
            "name": f"{maker.split()[0]} {name}" if maker else name, "short": name, "slug": "", "maker": maker,
            "scu": int(float(s.get("cargocapacity") or 0)), "crew": str(s.get("max_crew") or ""),
            "roles": ([focus] if focus else []) + (["ground vehicle"] if ground else []),
            "size": "Vehicle" if ground else {"snub": "Snub", "small": "Small", "medium": "Medium", "large": "Large",
                                              "capital": "Capital"}.get((s.get("size") or "").lower(), ""),
            "concept": not ready, "salvage": False, "loaners": []}
    return out


def _pledge_prices():
    """USD store prices (UEX has a row per store currency), and whether the ship and its warbond
    are on sale now."""
    out = {}
    for r in _get(f"{UEX}/vehicles_prices")["data"]:
        if r.get("price") and r.get("currency", "USD") == "USD":
            out[str(r.get("id_vehicle"))] = {"price": r["price"], "warbond": r.get("price_warbond") or 0,
                                             "on_sale": bool(r.get("on_sale")),
                                             "on_sale_warbond": bool(r.get("on_sale_warbond"))}
    return out


RSI_UPGRADES = "https://robertsspaceindustries.com/pledge-store/api/upgrade/graphql"
# Words one of UEX and RSI puts in a ship's name and the other leaves out
NAME_FILLER = {"starlifter", "starfighter", "starliner", "edition", "rescue", "tank", "star", "runner", "anvil", "argo"}


def store_key(name):
    return frozenset(words(name) - NAME_FILLER)


def _rsi_store():
    """What RSI's pledge store sells now (public, no sign-in): {name key: sale}. Prices, warbonds and what a
    CCU can upgrade into from its upgrade tool; whether a ship can be bought on its own from the store's
    ship list, as its "Available for purchase" filter shows it (the upgrade tool lists nearly every ship)."""
    body = json.dumps({"query": "query { ships { id name msrp skus { title price available } } }"}).encode()
    ships = _rsi_upgrade_tool(body)["ships"]
    offered = _rsi_upgrades(ships)
    return with_sale({" ".join(sorted(store_key(s["name"]))): dict(store_sale(s), upgrade_to=s["id"] in offered)
                      for s in ships}, _rsi_for_sale())


def _rsi_upgrade_tool(body):
    req = urllib.request.Request(RSI_UPGRADES, data=body, headers={
        "Content-Type": "application/json", "User-Agent": "verse-quartermaster/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["data"]


def _rsi_upgrades(ships):
    """The ids of the ships RSI has an upgrade to now: what it offers the cheapest ship. The full list's SKUs
    don't say: a Hull C has one marked available while no ship can be upgraded to it."""
    low = min((s for s in ships if s.get("msrp")), key=lambda s: s["msrp"])
    body = json.dumps({"query": "query($id: Int) { to(from: $id) { ships { id } } }", "variables": {"id": low["id"]}}).encode()
    offered = {s["id"] for s in _rsi_upgrade_tool(body)["to"]["ships"]}
    if not offered:
        raise ValueError("RSI's upgrade tool listed no upgrades")
    return offered


RSI_GRAPHQL = "https://robertsspaceindustries.com/graphql"
SHIP_LIST = """query GetShipList($query: SearchQuery!, $storeFront: String = "pledge") {
  store(name: $storeFront, browse: true) { search(query: $query) { count totalCount
    resources { ... on RSIShip { name msrp } } } } }"""


def _rsi_for_sale():
    """The ships RSI's store sells on their own now (its ship list, "Available for purchase"): {name: price}."""
    names, page = {}, 1
    while True:
        body = json.dumps([{"operationName": "GetShipList", "query": SHIP_LIST, "variables": {
            "storeFront": "pledge", "query": {"page": page, "limit": 100, "sort": {"field": "name", "direction": "asc"},
                                              "ships": {"filters": {"sale": [True]}, "all": False}}}}]).encode()
        req = urllib.request.Request(RSI_GRAPHQL, data=body, headers={
            "Content-Type": "application/json", "User-Agent": "verse-quartermaster/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            s = json.load(r)[0]["data"]["store"]["search"]
        got = {html.unescape(x["name"]): (x.get("msrp") or 0) / 100 for x in s["resources"] if x and x.get("name")}
        names.update(got)
        if not got or len(names) >= (s.get("totalCount") or 0) or page >= 20:
            break
        page += 1
    if not names:
        raise ValueError("RSI's store listed no ships for sale")
    return names


def with_sale(store, for_sale):
    """The upgrade tool's ships, on sale when the store's list ({name: price}) sells them on their own, and
    a warbond on sale only then too. upgrade_to, whether there's an upgrade to it now, is the upgrade tool's to
    say. A ship the list sells that the upgrade tool doesn't have (the PTV) is added at the list's price."""
    keys = {" ".join(sorted(store_key(n))): price for n, price in for_sale.items()}
    out = {k: dict(s, upgrade_to=s.get("upgrade_to", s["on_sale"]), on_sale=k in keys,
                   on_sale_warbond=s["on_sale_warbond"] and k in keys) for k, s in store.items()}
    for k, price in keys.items():
        out.setdefault(k, {"price": price, "on_sale": True, "upgrade_to": False, "warbond": 0, "on_sale_warbond": False})
    return out


def store_sale(ship):
    """One ship of RSI's upgrade tool: {price, on_sale, warbond, on_sale_warbond}. The tool lists every SKU
    you can upgrade into, older ones at their old prices too (a $350 Hull C, a $150 Constellation Taurus
    beside the $200 one), so price alone says nothing. A ship is on sale when a non-warbond SKU is at its
    full price, and has a warbond on sale only when a SKU titled Warbond (or BIS Warbond) is under it.
    Subscriber editions aren't ship pledges anyone can buy, so they count for nothing. An upgrade-only SKU
    at full price ("Aegis Reclaimer Best in Show Edition Upgrade") can't be bought on its own, but a store
    CCU can upgrade into it: upgrade_to."""
    msrp = (ship.get("msrp") or 0) / 100
    std, wb, up = [], [], []
    for k in ship.get("skus") or []:
        title = (k.get("title") or "").lower()
        if not k.get("available") or not k.get("price") or "subscriber" in title:
            continue
        (up if "upgrade" in title else wb if "warbond" in title else std).append(k["price"] / 100)
    warbond = min((p for p in wb if p < msrp), default=0)
    return {"price": msrp, "on_sale": msrp in std, "upgrade_to": msrp in std + up, "warbond": warbond,
            "on_sale_warbond": bool(warbond)}


def _store_keys(v):
    """A UEX ship's name keys as RSI's store may write it: full, short, and without the maker."""
    name = v.get("name") or ""
    first = name.split(" ", 1)[1] if " " in name else name
    return [" ".join(sorted(store_key(n))) for n in (name, v.get("short") or "", first) if n]


def store_matcher(vehicles):
    """Finds the UEX ship for a ship name as RSI's store writes it ("C2 Hercules", "Ares Ion"): id or ""."""
    keys = {}
    for vid, v in vehicles.items():
        for k in _store_keys(v):
            keys.setdefault(k, vid)
    sets = [(frozenset(k.split()), vid) for k, vid in keys.items()]

    def match(n):
        k = store_key(n)
        return keys.get(" ".join(sorted(k)), "") or only_one(vid for have, vid in sets if lengthened(k, have))
    return match


def _shorter_in_store(keys, store):
    """The one store entry whose name words are all in one of keys, or None when none or several are."""
    found = {k for k in store for key in keys if lengthened(frozenset(k.split()), frozenset(key.split()))}
    return store[found.pop()] if len(found) == 1 else None


def with_store(pledge, vehicles, store):
    """UEX's pledge prices with RSI's own on-sale state: a ship RSI doesn't list isn't on sale."""
    out = {}
    pledge = {**{vid: {"price": 0, "warbond": 0} for vid in vehicles if vid.startswith(RSI_ID)}, **pledge}
    for vid, p in pledge.items():
        name = (vehicles.get(vid) or {}).get("name") or p.get("name") or ""
        # UEX's full names lead with the maker ("Aegis Reclaimer", "RSI Scorpius"); RSI's don't
        keys = _store_keys(dict(vehicles.get(vid) or {}, name=name))
        s = next((store[k] for k in keys if k in store), None)
        if s is None:           # RSI kept a shorter name than UEX ("Centurion" for UEX's "HM6 Centurion")
            s = _shorter_in_store(keys, store)
        out[vid] = dict(p, on_sale=bool(s and s["on_sale"]), on_sale_warbond=bool(s and s["on_sale_warbond"]),
                        upgrade_to=bool(s and s.get("upgrade_to", s["on_sale"])),
                        price=(s and s["price"]) or p["price"], warbond=(s and s["warbond"]) or p["warbond"])
    return out


RSI_MATRIX = "https://robertsspaceindustries.com/ship-matrix/index"
# Flyable in game before UEX or RSI's ship matrix says so (UEX names, as norm() makes them).
# Once a source catches up an entry here does nothing, so they can stay
FLYABLE_NOW = {
    "rsigalaxy",        # 4.10.3; the matrix still says in-concept
}


def _rsi_matrix():
    """RSI's ship matrix (public, no sign-in): every ship it lists."""
    req = urllib.request.Request(RSI_MATRIX, headers={"User-Agent": "verse-quartermaster/1.0",
                                                      "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["data"]


def _rsi_flight_ready():
    """Names of the ships RSI's ship matrix calls flight-ready."""
    return sorted(html.unescape(s["name"]) for s in _rsi_matrix() if s.get("production_status") == "flight-ready")


def with_flyable(vehicles, ready):
    """UEX's ships with the concept flag dropped where RSI or FLYABLE_NOW know better.
    UEX is slow to mark a concept flyable (ATLS IKTI and Galaxy in 4.10.3)."""
    match = Matcher(vehicles)
    flyable = {match(n) for n in ready} | {vid for vid, v in vehicles.items() if norm(v["name"]) in FLYABLE_NOW}
    return {vid: dict(v, concept=False) if v["concept"] and vid in flyable else v for vid, v in vehicles.items()}


def load(force=False, progress=None):
    vs = _cached(VEHICLES, STATIC_MAX_AGE, _vehicles, force, progress, "UEX ships")
    try:
        ready = _cached("fleet_rsi_matrix.json", STATIC_MAX_AGE, _rsi_flight_ready, force, progress, "RSI ship matrix")
    except Exception:   # RSI unreachable: UEX's concept flags, plus FLYABLE_NOW
        ready = []
    vs = with_flyable(vs, ready)
    pledge = _cached("fleet_pledge_usd.json", STATIC_MAX_AGE, _pledge_prices, force, progress, "UEX pledge prices")
    try:    # Which ships are on sale changes often, so RSI's own store is asked every 6 hours (store5: upgrades as offered)
        store = _cached("fleet_rsi_store5.json", PRICE_MAX_AGE, _rsi_store, force, progress, "RSI pledge store")
        pledge = with_store(pledge, vs, store)
    except Exception:   # RSI unreachable: fall back to UEX's (older) on-sale flags
        pass
    ls = with_known(_cached("ships_prices.json", PRICE_MAX_AGE, _listings, force, progress, "UEX ship prices"))
    ingame = {}
    for r in ls["buy"]:
        ingame[r["vehicle"]] = min(ingame.get(r["vehicle"], r["price"]), r["price"])
    return {"vehicles": vs, "pledge": pledge, "ingame": ingame}


# Special editions UEX doesn't list, as the ship they're a livery of (names as norm() makes them)
EDITIONS = {
    "dragonflystarkitten": "Dragonfly Black",      # 2017 referral reward: a Dragonfly in Star Kitten pink
}


# RSI hangar names that aren't UEX's name for the same ship (as norm() makes them): matched to
# UEX's ship and shown under UEX's name. The 600i's hangar entry is named after its module.
RSI_NAMES = {
    "600iexplorationmodule": "Origin 600i Explorer",
    "600itouringmodule": "Origin 600i Touring",
}


def edition(name):
    """Whether name is one of EDITIONS: it keeps its own name in the fleet, with its base ship's stats."""
    n = norm(name)
    return any(e in n for e in EDITIONS)


class Matcher:
    """Finds the UEX ship for a name from the RSI hangar ("Cutlass Black", "Drake Cutlass Black",
    "Carrack Expedition w/C8X"): an exact name first, then the longest UEX name inside it, then
    the UEX name with the most words that are all in it ("Pisces C8X Expedition")."""

    def __init__(self, vehicles):
        self.exact = {}
        for vid, v in vehicles.items():
            for n in (v["name"], v["short"], f"{v['maker'].split()[0] if v['maker'] else ''} {v['short']}"):
                self.exact.setdefault(norm(n), vid)
        self.by_len = sorted(((norm(v["short"]), vid) for vid, v in vehicles.items() if len(norm(v["short"])) >= 3),
                             key=lambda x: -len(x[0]))
        self.by_words = sorted(((words(v["short"]), vid) for vid, v in vehicles.items() if words(v["short"])),
                               key=lambda x: -len(x[0]))
        self.slugs = {norm(v["slug"]): vid for vid, v in vehicles.items() if v.get("slug")}

    def __call__(self, name, slug=""):
        if norm(slug) in self.slugs:
            return self.slugs[norm(slug)]
        n = norm(name)
        for rsi, uex in RSI_NAMES.items():
            if rsi in n:
                return self.exact.get(norm(uex), "")
        for edition, base in EDITIONS.items():
            if edition in n:
                return self(base)
        if n in self.exact:
            return self.exact[n]
        for short, vid in self.by_len:
            if short in n:
                return vid
        ws = words(name)
        for need, vid in self.by_words:
            if need <= ws:
                return vid
        return only_one(vid for have, vid in self.by_words if lengthened(ws, have))


def lengthened(short, long):
    """Whether long is short with only model codes added ("HM6 Centurion" for "Centurion"): word sets.
    Not "Caterpillar Pirate Edition" for "Caterpillar", or an Endeavor's pods for the Endeavor."""
    extra = long - short
    return bool(short) and short <= long and bool(extra) and all(re.search(r"\d", w) for w in extra)


def only_one(vids):
    """The one id in vids, or "" when there are none or several. For a name UEX has since lengthened
    ("Centurion" is now "HM6 Centurion"): taken only when no other ship's name holds those words too."""
    found = set(vids)
    return found.pop() if len(found) == 1 else ""


def _ship(name, maker="", slug="", nickname="", insurance="", warbond=False, pledge="", pledge_id="", cost="", date=""):
    return {"name": name or "?", "maker": maker, "slug": slug, "nickname": nickname, "insurance": insurance,
            "warbond": warbond, "pledge": pledge, "pledge_id": pledge_id, "cost": cost, "date": date}


def best_insurance(titles):
    """'Lifetime Insurance', '120 Month Insurance', … → the best of them: 'LTI' or '120 months'."""
    if any("lifetime" in t.lower() for t in titles):
        return "LTI"
    months = [int(m.group(1)) for t in titles for m in [re.search(r"(\d+)\s*month", t, re.I)] if m]
    return f"{max(months)} months" if months else ""


def dollars(s):
    m = re.search(r"[\d,]+(?:\.\d+)?", str(s or ""))
    return float(m.group().replace(",", "")) if m else 0.0


def load_fleet():
    """Your ships (imported from Hangar Manager, or added by hand)."""
    try:
        with open(FLEET, encoding="utf-8") as f:
            return json.load(f).get("ships", [])
    except (OSError, ValueError):
        return []


def load_modules():
    """Your ship modules and add-ons (from a Hangar Manager import); None if no import has kept them yet."""
    try:
        with open(FLEET, encoding="utf-8") as f:
            return json.load(f).get("modules")
    except (OSError, ValueError):
        return []


def save_fleet(ships, modules=None):
    """modules None keeps the ones saved."""
    if modules is None:
        modules = load_modules() or []
    os.makedirs(os.path.dirname(FLEET), exist_ok=True)
    with open(tmp := _tmp(FLEET), "w", encoding="utf-8") as f:
        json.dump({"ships": ships, "modules": modules}, f, indent=1)
    os.replace(tmp, FLEET)


# Vehicles a ship comes with (the 600i's G12, a Constellation's P-52 Merlin): RSI's hangar doesn't list them
# as items, so they're read from Fleetyards' "snub crafts" of each ship you own, a day at a time
FLEETYARDS = "https://api.fleetyards.net/v1"
INCLUDED = "fleet_fy_included.json"
_included_lock = threading.Lock()


def _fy(path):
    req = urllib.request.Request(f"{FLEETYARDS}/{path}", headers={"User-Agent": "verse-quartermaster/1.0",
                                                                    "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _fy_slug(name):
    """Fleetyards' slug for a ship name ("600i Explorer" → "orig-600i-explorer"), or "" if none is that name."""
    q = urllib.parse.quote(name)
    items = _fy(f"models?perPage=24&q%5BnameCont%5D={q}").get("items") or []
    want = norm(name)
    for i in items:
        if want in (norm(i.get("name") or ""), norm(i.get("rsiName") or "")):
            return i.get("slug") or ""
    return ""


def _fy_crafts(slug):
    return [{"name": c.get("name") or "?", "maker": (c.get("manufacturer") or {}).get("name") or ""}
            for c in _fy(f"models/{slug}/snub-crafts") if isinstance(c, dict)]


def included(ships):
    """[(name, fleetyards slug or "")] → {name: [{name, maker}]}: the vehicles each ship comes with.
    Cached a day; a ship Fleetyards can't be asked about now keeps its last answer, or none."""
    path = os.path.join(CACHE, INCLUDED)
    with _included_lock:
        try:
            with open(path, encoding="utf-8") as f:
                cache = json.load(f)
        except (OSError, ValueError):
            cache = {}
        slugs, crafts = cache.setdefault("slugs", {}), cache.setdefault("crafts", {})
        now, out, dirty = time.time(), {}, False
        for name, slug in ships:
            try:
                if not slug:
                    s = slugs.get(name)
                    if not s or now - s["t"] > STATIC_MAX_AGE:
                        slugs[name], dirty = {"slug": _fy_slug(name), "t": now}, True
                    slug = slugs[name]["slug"]
                if not slug:
                    continue
                c = crafts.get(slug)
                if not c or now - c["t"] > STATIC_MAX_AGE:
                    crafts[slug], dirty = {"crafts": _fy_crafts(slug), "t": now}, True
            except Exception:
                pass                    # offline or Fleetyards down: the last answer, if any
            if slug and slug in crafts:
                out[name] = crafts[slug]["crafts"]
        if dirty:
            os.makedirs(CACHE, exist_ok=True)
            tmp = _tmp(path)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cache, f)
            os.replace(tmp, path)
        return out
