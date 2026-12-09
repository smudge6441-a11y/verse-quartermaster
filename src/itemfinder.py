"""Item finder tab: search any item (armor, clothing, weapons and attachments, ship
parts, food, ships) and see every way to get it:

- In-game shops: UEX shop prices (items_prices_all, vehicles_purchases_prices_all,
  vehicles_rentals_prices_all), reported by players but for NPC shop terminals.
  Commodities and harvestables (commodities_prices_all, commodities_raw_prices_all)
  are in too, priced per SCU: most are only bought by shops, not sold
- Player market: UEX's player-to-player marketplace: its 500 newest posts of each kind
  (selling, wanting to buy) and the 500 newest of all
- Loot: the Star Citizen Wiki's list of lootable items, and where they spawn from
  Loot Verse (lootplaces.py): every place with a loot spot for the item, how many
  spots and the chance
- Crafting: the blueprint and the missions that unlock it, from the Crafting tab

Cached in the sc-planner cache: shop prices 6 h, player market 15 min, shops and
categories a day, the loot list and loot spots a week."""

import html
import os
import re
import time

import crafting
import lootplaces
import netcache
from crafting import AMBER, BLUE, CACHE, DIM, GREEN, _esc, _get, _read, _write, matches

UEX = "https://api.uexcorp.space/2.0"
WIKI = "https://api.star-citizen.wiki/api/v2"
PRICE_MAX_AGE = 6 * 3600
MARKET_MAX_AGE = 15 * 60
STATIC_MAX_AGE = 24 * 3600
LOOT_MAX_AGE = 7 * 24 * 3600
MARKET = "finder_market2.json"


def _cached(name, max_age, fetch, force, progress=None, label=""):
    path = os.path.join(CACHE, name)
    d = _read(path)
    try:
        if d and not force and time.time() - os.path.getmtime(path) < max_age:
            return d["data"]
    except OSError:
        pass
    if d and not force and netcache.take_saved():
        return d["data"]
    try:
        if progress:
            progress(f"Downloading {label}")
        data = fetch()
    except Exception:
        if d:
            return d["data"]          # offline: the last download
        raise
    _write(path, {"data": data})
    return data


def _terminals():
    out = {}
    for t in _get(f"{UEX}/terminals")["data"]:
        place = (t.get("city_name") or t.get("space_station_name") or t.get("outpost_name")
                 or t.get("moon_name") or t.get("orbit_name") or "")
        out[str(t["id"])] = {"name": html.unescape(t.get("displayname") or t.get("name") or "?"),
                             "system": t.get("star_system_name") or "",
                             "near": t.get("moon_name") or t.get("planet_name") or "", "place": place}
    return out


def _categories():
    return {str(c["id"]): f"{c.get('section') or ''} · {c.get('name') or ''}".strip(" ·")
            for c in _get(f"{UEX}/categories")["data"]}


def _systems():
    return {str(s["id"]): s.get("name") or "" for s in _get(f"{UEX}/star_systems")["data"]}


def _prices():
    rows = [{"item": html.unescape(r.get("item_name") or "?"), "id": r.get("id_item") or 0, "cat": str(r.get("id_category") or ""),
             "terminal": str(r.get("id_terminal")), "buy": r.get("price_buy") or 0,
             "sell": r.get("price_sell") or 0, "updated": r.get("date_modified") or 0}
            for r in _get(f"{UEX}/items_prices_all")["data"]
            if (r.get("price_buy") or 0) > 0 or (r.get("price_sell") or 0) > 0]
    rows += [{"item": html.unescape(r.get("vehicle_name") or "?"), "id": 0, "cat": "ship-buy", "terminal": str(r.get("id_terminal")),
              "buy": r.get("price_buy") or 0, "sell": 0, "updated": r.get("date_modified") or 0}
             for r in _get(f"{UEX}/vehicles_purchases_prices_all")["data"] if (r.get("price_buy") or 0) > 0]
    rows += [{"item": html.unescape(r.get("vehicle_name") or "?"), "id": 0, "cat": "ship-rent", "terminal": str(r.get("id_terminal")),
              "buy": r.get("price_rent") or 0, "sell": 0, "updated": r.get("date_modified") or 0}
             for r in _get(f"{UEX}/vehicles_rentals_prices_all")["data"] if (r.get("price_rent") or 0) > 0]
    # Trade terminals: ores, harvestables and other cargo. UEX keeps these apart from items
    for api in ("commodities_prices_all", "commodities_raw_prices_all"):
        rows += [{"item": html.unescape(r.get("commodity_name") or "?"), "id": 0, "cat": "commodity",
                  "terminal": str(r.get("id_terminal")), "buy": r.get("price_buy") or 0,
                  "sell": r.get("price_sell") or 0, "updated": r.get("date_modified") or 0, "per": "SCU"}
                 for r in _get(f"{UEX}/{api}")["data"]
                 if (r.get("price_buy") or 0) > 0 or (r.get("price_sell") or 0) > 0]
    return rows


def _market():
    seen, out = set(), []
    # Each call gives the 500 newest: buy posts would otherwise be crowded out by sell ones
    rows = [r for q in ("?operation=sell", "?operation=buy", "") for r in _get(f"{UEX}/marketplace_listings{q}")["data"]]
    for r in rows:
        if r.get("id") in seen or r.get("type") != "item" or r.get("is_sold_out"):
            continue
        seen.add(r.get("id"))
        try:
            price = float(r.get("price") or 0)
        except ValueError:
            price = 0
        out.append({"title": html.unescape(r.get("title") or "?"), "id": r.get("id_item") or 0,
                    "cat": str(r.get("id_category") or ""), "op": r.get("operation") or "",
                    "price": price, "currency": r.get("currency") or "UEC",
                    "location": r.get("location") or "", "system": str(r.get("id_star_system") or ""),
                    "user": r.get("user_username") or r.get("user_name") or "",
                    "stock": r.get("in_stock") or 0, "added": r.get("date_added") or 0,
                    "slug": r.get("slug") or "", "unit": r.get("unit") or "unit", "quality": r.get("quality") or 0,
                    "source": r.get("source") or "", "about": html.unescape(r.get("description") or "")})
    return out


def _lootable(progress=None):
    """Names of lootable items from the Wiki, with rarity where it gives one."""
    out, page = {}, 1
    while True:
        if progress:
            progress(f"Downloading the Wiki's lootable items (page {page})")
        d = _get(f"{WIKI}/items?filter%5Bis_lootable%5D=1&page%5Bsize%5D=200&page%5Bnumber%5D={page}")
        for it in d.get("data") or []:
            if it.get("name"):
                out[it["name"]] = it.get("rarity") or ""
        if page >= ((d.get("meta") or {}).get("last_page") or 1):
            return out
        page += 1


def key(s):
    # The sources disagree on quote marks: Deadrig "Noxious" Shotgun and Deadrig 'Noxious' Shotgun
    return " ".join((s or "").lower().replace("’", "'").replace('"', "'").split())


def load(force=False, progress=None):
    terms = _cached("finder_terminals.json", STATIC_MAX_AGE, _terminals, force, progress, "UEX shops")
    cats = _cached("finder_categories.json", STATIC_MAX_AGE, _categories, force, progress, "UEX categories")
    cats.update({"ship-buy": "Ships · buy", "ship-rent": "Ships · rent (per day)"})
    systems = _cached("finder_systems.json", STATIC_MAX_AGE, _systems, force, progress, "UEX star systems")
    rows = _cached("finder_prices2.json", PRICE_MAX_AGE, _prices, force, progress, "UEX shop prices (about 6 MB)")
    market = _cached(MARKET, MARKET_MAX_AGE, _market, force, progress, "UEX player market")
    try:
        loot = _cached("finder_loot.json", LOOT_MAX_AGE, lambda: _lootable(progress), force, progress,
                       "the Wiki's lootable items")
    except Exception:
        loot = {}
    try:
        spots = _cached("finder_lootspots.json", LOOT_MAX_AGE, lootplaces.fetch, force, progress,
                        "Loot Verse's loot spots (about 10 MB, then worked out here)")
    except Exception:
        spots = None
    try:
        craft = crafting.load(progress=progress)
    except Exception:
        craft = None

    items = {}          # name key -> {"name", "cat", "shops": [], "market": []}

    def entry(name, cat):
        e = items.setdefault(key(name), {"name": name, "cat": cat, "shops": [], "market": []})
        if cat and not e["cat"]:
            e["cat"] = cat
        return e

    names = {}          # UEX item id -> name, so market posts use the shop name
    for r in rows:
        t = terms.get(r["terminal"])
        if not t:
            continue
        if r["id"]:
            names[r["id"]] = r["item"]
        entry(r["item"], cats.get(r["cat"], ""))["shops"].append(dict(r, shop=t))
    for r in market:
        name = names.get(r["id"]) or r["title"]
        entry(name, cats.get(r["cat"], ""))["market"].append(dict(r, system=systems.get(r["system"], "")))
    for e in items.values():
        if not e["cat"] and any(r.get("per") for r in e["shops"]):
            e["cat"] = "Commodities · Commodities"      # no market post to say Harvestables or the like
        e["shops"].sort(key=lambda r: (r["buy"] <= 0, r["buy"]))
        e["market"].sort(key=lambda r: (r["op"] != "sell", r["price"]))

    bps = {}
    if craft:
        for b in craft["blueprints"].values():
            k = key(b["name"])
            ms = {craft["missions"][m["m"]]["debug"]: craft["missions"][m["m"]] for m in b["missions"]}
            bps[k] = {"name": b["name"], "default": b["default"], "category": b["category"], "missions": len(ms),
                      "ingredients": b["ingredients"], "events": b.get("events") or [],
                      "from": sorted({(m["giver"], m["title"], ", ".join(m["systems"])) for m in ms.values()})}
    for name, rarity in loot.items():
        items.setdefault(key(name), {"name": name, "cat": "", "shops": [], "market": []})
    for k, b in bps.items():
        if b["missions"] or b["default"] or b["events"]:
            e = items.setdefault(k, {"name": b["name"], "cat": "", "shops": [], "market": []})
            e["cat"] = e["cat"] or b["category"]      # craft-only items: the blueprint's category
    loot_keys = {key(n): r for n, r in loot.items()}
    spot_keys = {key(n): n for n in (spots or {}).get("items", {})}
    for k, n in spot_keys.items():
        if k not in items and not re.fullmatch(r"[A-Z][a-z0-9 ]*\d[a-z0-9 ]*", n):    # not "Dmc gloves 01 01"
            items[k] = {"name": n, "cat": "", "shops": [], "market": []}
    for k, e in items.items():
        e["loot"] = loot_keys.get(k)           # None = not lootable, "" = lootable, no rarity
        e["spots"] = spot_keys.get(k)          # its name in Loot Verse, if it spawns anywhere
        if e["spots"] and e["loot"] is None:
            e["loot"] = ""
        e["craft"] = bps.get(k)
    # names, cats and systems let the Make money tab join a fresh download of the market to these items
    return {"items": items, "loot_known": bool(loot), "spots": spots, "craft_patch": craft["version"] if craft else "",
            "market": market, "names": names, "cats": cats, "systems": systems}


def listing_url(r):
    return f"https://uexcorp.space/marketplace/item/info/{r['slug']}"


def age(ts):
    days = (time.time() - ts) / 86400 if ts else None
    if days is None:
        return ""
    if days < 1:
        return f"{days * 24:.0f} h ago" if days * 24 >= 1 else "just now"
    return f"{days:.0f} d ago"


def money(v):
    return f"{v:,.0f} aUEC"


def pct(p):
    v = p * 100
    return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%" if v >= 1 else f"{v:.2f}%" if v >= 0.01 else "<0.01%"
