"""Ships tab: every ship you can buy or rent in game, grouped by the shop that has it.
Two pages, For sale and Rentals; search a ship to see every shop with it.

Data: UEX (api.uexcorp.space): vehicles_purchases_prices_all, vehicles_rentals_prices_all,
vehicles (maker, role, cargo, crew) and terminals. Prices are reported by players, so
each shows its age. Cached in the sc-planner cache: prices 6 h, ships and shops a day."""

import html
import time

from crafting import AMBER, DIM, GREEN, _get, matches
from ship_modules import with_module
from itemfinder import PRICE_MAX_AGE, STATIC_MAX_AGE, UEX, _cached, _terminals, age, money

# UEX role flags, most telling first; a ship shows the first two it has
ROLES = [("is_cargo", "cargo"), ("is_mining", "mining"), ("is_salvage", "salvage"), ("is_refinery", "refining"),
         ("is_medical", "medical"), ("is_refuel", "refuel"), ("is_repair", "repair"), ("is_exploration", "exploration"),
         ("is_passenger", "passenger"), ("is_racing", "racing"), ("is_bomber", "bomber"), ("is_stealth", "stealth"),
         ("is_interdiction", "interdiction"), ("is_scanning", "scanning"), ("is_construction", "construction"),
         ("is_military", "military"), ("is_starter", "starter"), ("is_ground_vehicle", "ground vehicle")]


def _vehicles():
    return {str(v["id"]): {"name": html.unescape(v.get("name_full") or v.get("name") or "?"),
                           "short": html.unescape(v.get("name") or ""), "maker": html.unescape(v.get("company_name") or ""), "scu": v.get("scu") or 0, "crew": v.get("crew") or "",
                           "role": ", ".join(label for k, label in ROLES if v.get(k))[:40] or
                                   ("ground vehicle" if v.get("is_ground_vehicle") else "")}
            for v in _get(f"{UEX}/vehicles")["data"]}


def _listings():
    buy = [{"vehicle": str(r.get("id_vehicle")), "terminal": str(r.get("id_terminal")),
            "price": r.get("price_buy") or 0, "updated": r.get("date_modified") or 0}
           for r in _get(f"{UEX}/vehicles_purchases_prices_all")["data"] if (r.get("price_buy") or 0) > 0]
    rent = [{"vehicle": str(r.get("id_vehicle")), "terminal": str(r.get("id_terminal")),
             "price": r.get("price_rent") or 0, "updated": r.get("date_modified") or 0}
            for r in _get(f"{UEX}/vehicles_rentals_prices_all")["data"] if (r.get("price_rent") or 0) > 0]
    return {"buy": buy, "rent": rent}


# In-game prices UEX hasn't got yet: (UEX vehicle id, UEX shop terminal id or a KNOWN_SHOPS key, aUEC).
# Only used for a ship UEX lists no shop for, so UEX's own reports take over as soon as it has one.
# Shops from the 4.10.3 LIVE patch notes ("Ships on Sale for aUEC"); prices from PTU
KNOWN_SOURCE = ("Shop from the 4.10.3 patch notes; price from 4.10.3 PTU (ggwtb.com, 8 Nov 2026), "
                "not seen on LIVE yet: check the shop's terminal")
# Ship shops UEX doesn't list yet
KNOWN_SHOPS = {
    "rundown": {"name": "Rundown Station", "system": "Pyro", "near": "", "place": "Rundown Station"},
}
KNOWN_SEEN = 1794096000         # 2026-11-08
KNOWN_BUY = [
    ("230", "791", 41_773_280),     # Drake Ironclad: Teach's Ship Shop, Levski
    ("283", "148", 7_980_000),      # Origin M80: Astro Armada, Area18
    ("287", "148", 9_436_328),      # Gatac Tyilui: Astro Armada, Area18
    ("284", "149", 1_058_400),      # MISC Starlite: New Deal, Lorville
    ("284", "791", 1_058_400),      # MISC Starlite: Teach's Ship Shop, Levski
    ("285", "149", 37_001_732),     # Aegis Tiburon: New Deal, Lorville
    ("282", "791", 637_875),        # Drake Pitbull: Teach's Ship Shop, Levski
    ("289", "rundown", 3_174_188),  # Grey's Market Basher: Rundown Station, Pyro
    ("231", "rundown", 42_880_220), # Drake Ironclad Assault: Rundown Station, Pyro
    ("282", "rundown", 605_982),    # Drake Pitbull: Rundown Station, Pyro
]


def with_known(ls):
    """UEX's ship listings plus KNOWN_BUY for ships UEX has no shop for."""
    have = {r["vehicle"] for r in ls["buy"]}
    known = [{"vehicle": v, "terminal": t, "price": p, "updated": KNOWN_SEEN, "note": KNOWN_SOURCE}
             for v, t, p in KNOWN_BUY if v not in have]
    return dict(ls, buy=ls["buy"] + known)


def load(force=False, progress=None):
    terms = _cached("finder_terminals.json", STATIC_MAX_AGE, _terminals, force, progress, "UEX shops")
    ships = _cached("ships_vehicles.json", STATIC_MAX_AGE, _vehicles, force, progress, "UEX ships")
    ls = with_known(_cached("ships_prices.json", PRICE_MAX_AGE, _listings, force, progress, "UEX ship prices"))
    out = {}
    for kind in ("buy", "rent"):
        shops = terms | KNOWN_SHOPS
        out[kind] = [dict(r, ship=with_module(ships[r["vehicle"]], []), shop=shops[r["terminal"]])
                     for r in ls[kind] if r["vehicle"] in ships and r["terminal"] in shops]
    return out
