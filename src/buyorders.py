"""UEX buy orders page of the Careers tab: what players on UEX's marketplace want to buy,
and how you'd get it for them: where it can be looted, which shop sells it for less
than they pay, whether it's craftable, or mined. For a craftable item it shows what the
blueprint needs and where to get each material: the cheapest trade terminal selling it,
where its ore is mined, and where it's looted.

It uses the Item finder's data (shops, loot spots, crafting), passed in when that tab
loads, and downloads only the market posts again on Refresh. Materials come from UEX
(commodities with where their ore is found, and commodity prices). Posts are player-written:
some prices are typos or jokes, and some "buy" posts are really selling, so those are
marked odd and hidden unless you ask for them."""

import re
import statistics
import time

import lootplaces
from crafting import _esc, _get, matches
from itemfinder import (AMBER, DIM, GREEN, MARKET, MARKET_MAX_AGE, PRICE_MAX_AGE, STATIC_MAX_AGE, UEX, _cached,
                        _market, _terminals, age, key, listing_url, money, pct)

WAYS = [("Any way to get it", ""), ("Lootable", "loot"), ("Sold in shops for less", "shop"),
        ("Craftable", "craft"), ("Mined or harvested", "mine"), ("Not known", "none")]
ODD_PRICE = 1e9                 # per unit; nobody pays this for one item
SELL_POST = re.compile(r"^\s*(wts|selling|for sale|want(ing)? to sell)\b", re.I)
QUALITY = re.compile(r"\bq\s*\d{3,4}\b|\bquality\b|\d{3,4}\s*q\b", re.I)
AMOUNT = re.compile(r"([\d.]+)(?: SCU|×) (.+)")
WANT = re.compile(r"^\s*(wtb|buying|want(ing)? to buy|looking for|lf|need)\b[:\s-]*|\b\d+\s*x\b|\bx\s*\d+\b", re.I)


def orders(d, market):
    """Buy posts joined to the Item finder's items: [{"post", "name", "cat", "e" (item or None),
    "ways", "shop", "profit", "odd"}]."""
    items, names, cats, systems = d["items"], d["names"], d["cats"], d["systems"]
    out = []
    for r in market:
        if r["op"] != "buy":
            continue
        k = key(names.get(r["id"]) or r["title"])
        e = items.get(k) or items.get(key(WANT.sub(" ", r["title"])))
        cat = (e and e["cat"]) or cats.get(r["cat"], "")
        # Crafted gear has a quality; a shop's or a looted one won't do for a buyer who asks for one
        crafted = not cat.startswith("Commodities") and (r["source"] == "crafted" or r["quality"]
                                                         or QUALITY.search(r["title"]))
        ways = []
        if e and e["loot"] is not None and not crafted:
            ways.append("loot")
        buys = [s for s in (e["shops"] if e and not crafted else []) if s["buy"] > 0 and not s.get("per")]
        shop = min(buys, key=lambda s: s["buy"]) if buys else None
        if shop and shop["buy"] < r["price"]:
            ways.append("shop")
        if e and e["craft"] and (e["craft"]["missions"] or e["craft"]["default"] or e["craft"].get("events")):
            ways.append("craft")
        if cat.startswith("Commodities"):
            ways.append("mine")
        per_unit = r["unit"] == "unit"
        out.append({"post": dict(r, system=systems.get(r["system"], "")), "name": e["name"] if e else r["title"],
                    "cat": cat, "e": e, "ways": ways, "shop": shop, "crafted": bool(crafted),
                    "profit": r["price"] - shop["buy"] if shop and per_unit and r["price"] else None, "odd": ""})
    # Odd posts: a price far above what the shops or the other buyers of the item pay, or a sell post
    by_item = {}
    for o in out:
        if o["post"]["price"] and o["post"]["unit"] == "unit":
            by_item.setdefault(key(o["name"]), []).append(o["post"]["price"])
    for o in out:
        p = o["post"]
        others = by_item.get(key(o["name"]), [])
        if SELL_POST.match(p["title"]):
            o["odd"] = "looks like a sell post, filed as wanting to buy"
        elif p["unit"] == "unit" and p["price"] >= ODD_PRICE:
            o["odd"] = "price is far too high to be real"
        elif p["unit"] == "unit" and o["shop"] and p["price"] > 50 * o["shop"]["buy"] and p["price"] > 1e6:
            o["odd"] = f"over 50 times the shop price ({money(o['shop']['buy'])})"
        elif p["unit"] == "unit" and len(others) >= 3 and p["price"] > 20 * statistics.median(others):
            o["odd"] = f"over 20 times what other buyers offer ({money(statistics.median(others))})"
    return out


def _ids(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _commodities():
    return {str(c["id"]): {"name": c.get("name") or "", "parent": str(c.get("id_parent") or ""),
                           "where": {k: _ids(c.get(f"ids_{k}")) for k in ("moons", "planets", "poi")}}
            for c in _get(f"{UEX}/commodities")["data"]}


def _places():
    return {k: {str(r["id"]): r.get("name") or "" for r in _get(f"{UEX}/{k}")["data"]} for k in ("moons", "planets", "poi")}


def _buy_prices():
    """Where each commodity can be bought: {commodity id: [[price per SCU, terminal id, updated]]}, cheapest first."""
    out = {}
    for r in _get(f"{UEX}/commodities_prices_all")["data"]:
        if (r.get("price_buy") or 0) > 0:
            out.setdefault(str(r["id_commodity"]), []).append([r["price_buy"], str(r["id_terminal"]),
                                                              r.get("date_modified") or 0])
    return {c: sorted(rs)[:10] for c, rs in out.items()}


def load_materials():
    return {"commodities": _cached("orders_commodities.json", STATIC_MAX_AGE, _commodities, False),
            "places": _cached("orders_places.json", STATIC_MAX_AGE, _places, False),
            "terminals": _cached("finder_terminals.json", STATIC_MAX_AGE, _terminals, False),
            "buy": _cached("orders_commodity_buy.json", PRICE_MAX_AGE, _buy_prices, False)}


def materials(m, spots, ingredients):
    """What a blueprint needs and where to get each: [{"name", "amount", "scu", "buy", "mine", "loot"}].
    A refined material is mined as its ore, so the ore's places count too."""
    by_name = {key(c["name"]): cid for cid, c in m["commodities"].items()}
    out = []
    for text in ingredients:
        a = AMOUNT.match(text)
        amount, name = (float(a.group(1)), a.group(2)) if a else (0, text)
        cid = by_name.get(key(name))
        related = []
        if cid:
            related = [cid, m["commodities"][cid]["parent"]] + [i for i, c in m["commodities"].items()
                                                                 if c["parent"] == cid]
        mine = []
        for i in dict.fromkeys(r for r in related if r in m["commodities"]):
            for kind in ("moons", "planets", "poi"):
                mine += [m["places"][kind].get(x, "") for x in m["commodities"][i]["where"][kind]]
        buy = None
        for price, tid, updated in m["buy"].get(cid) or [] if cid else []:
            if tid in m["terminals"]:
                buy = {"price": price, "shop": m["terminals"][tid], "updated": updated}
                break
        loot = lootplaces.rows(spots, name)[0] if spots else []
        out.append({"name": name, "amount": amount, "scu": "SCU" in text, "buy": buy,
                    "mine": sorted({x for x in mine if x}), "loot": max(loot, key=lambda r: r["chance"], default=None)})
    return out
