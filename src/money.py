"""Careers tab: ways to earn aUEC, one page each.

- Salvage: pick a salvage ship and what you scrape (RMC from hulls, construction materials
  from structural salvage) and see every place that buys it, with your aUEC per load and per hour
- Ship cargo layout: type in the hauling contracts on offer (pay, SCU, minutes a trip) and compare them
  by aUEC per hour and per SCU for your ship's hold
- UEX buy orders: what players on UEX's marketplace want to buy, and where to loot it, which shop
  sells it for less, or whether you craft or mine it (buyorders.py)

Data: UEX (salvage sell prices, player-reported, so each shows its age; ships; landing pads)."""

import html

from crafting import _get
from itemfinder import PRICE_MAX_AGE, STATIC_MAX_AGE, UEX, _cached
import fleet

# UEX commodity ids for what salvage gives you
# Salvage buffer ("hull munching capacity") per salvage ship, SCU, from the 4.10.3 patch notes;
# keys as fleet.norm() makes UEX names, matching special editions too ("Reclaimer Best In Show")
SALVAGE_BUFFER = {"aegisreclaimer": 448, "argomoth": 240, "drakevulture": 16, "miscfortune": 14, "rsisalvation": 8}


def salvage_buffer(v):
    n = fleet.norm(v.get("name"))
    return next((b for k, b in SALVAGE_BUFFER.items() if n.startswith(k)), 0)


def salvage_load(v):
    """SCU a salvage run brings back: the ship's cargo plus its salvage buffer."""
    return (v.get("scu") or 0) + salvage_buffer(v)


def fill_guess(load):
    """A first guess at minutes to fill a load, until you time your own."""
    return round(10 + load / 2.5)


MATERIALS = [("Recycled Material Composite (RMC): hull scraping", 63),
             ("Construction Materials (CMAT): structural salvage", 19)]


# Structural salvage comes off the wreck as raw construction material: a refinery turns it into Construction
# Materials (CMAT), the only form buyers take, and far less of it: nobody publishes the figures (UEX has no job
# reports for it), so these were measured on 14 Nov 2026 (4.10.2) at ARC-L4, which has no yield bonus for it:
# 672 SCU of Construction Salvage (a Reclaimer's) by Dinyx Solventation, the high-yield method, gave 100.8 SCU
# (15%) for 5,375 aUEC (8 an SCU) in 45 hours. Put in what your own jobs give
REFINED = {19}              # UEX ids of salvage that's sold refined
REFINE_PCT, REFINE_COST = 15, 8         # %, aUEC per SCU of raw salvage


def refined_scu(raw, pct, bonus=0.0):
    """SCU of refined material from raw SCU: the method's yield, plus or minus the refinery's bonus (%)."""
    return raw * pct / 100 * (1 + bonus / 100)


# Landing pad sizes, smallest first (UEX's pad_type for ships, pad_types for places)
PAD_SIZES = ["XS", "S", "M", "L", "XL"]


def _landing():
    """How ships land where each terminal is: {terminal id: {"pads": [sizes] or None, "dock": bool}}.
    UEX keeps pad sizes on the station, outpost, city or point of interest, not the terminal, and
    has none for many places (None: not known)."""
    places = {}
    for ep, key in (("space_stations", "id_space_station"), ("outposts", "id_outpost"), ("cities", "id_city"),
                    ("poi", "id_poi")):
        for x in _get(f"{UEX}/{ep}")["data"]:
            pads = [p for p in str(x.get("pad_types") or "").replace(" ", "").split(",") if p in PAD_SIZES]
            places[(key, x["id"])] = {"pads": pads or None, "dock": bool(x.get("has_docking_port"))}
    out = {}
    for t in _get(f"{UEX}/terminals")["data"]:
        p = next((places[(k, t[k])] for k in ("id_space_station", "id_outpost", "id_city", "id_poi")
                  if t.get(k) and (k, t[k]) in places), {"pads": None, "dock": False})
        out[str(t["id"])] = {"pads": p["pads"], "dock": p["dock"] or bool(t.get("has_docking_port"))}
    return out


def lands(pad, where, mark=None):
    """Whether a ship needing a pad of size pad can land where: (True/False/None for not known, label).
    Large and capital ships can also dock at a docking port. mark is the smallest pad size the user
    found doesn't fit there: it wins over UEX."""
    if not pad or pad not in PAD_SIZES:
        return None, ""
    if mark in PAD_SIZES and PAD_SIZES.index(pad) >= PAD_SIZES.index(mark):
        return False, f"you marked it: no {mark} ships"
    if not where:
        return None, "not known"
    pads = where["pads"]
    big = [p for p in pads or [] if PAD_SIZES.index(p) >= PAD_SIZES.index(pad)]
    if big:         # a hangar or pad first: it's easier to unload in than at a docking port
        return True, f"{min(big, key=PAD_SIZES.index)} pad"
    if where["dock"] and PAD_SIZES.index(pad) >= PAD_SIZES.index("L"):
        return True, "docking port only"
    if pads is None:
        return (True, "docking port") if where["dock"] else (None, "not known")
    return False, f"pads up to {max(pads, key=PAD_SIZES.index)}" + ("" if where["dock"] else ", no docking port")


def _sell_prices(commodity):
    def fetch():
        return [{"place": html.unescape(r.get("terminal_name") or "?"), "terminal": str(r.get("id_terminal") or ""), "system": r.get("star_system_name") or "",
                 "near": r.get("moon_name") or r.get("planet_name") or "", "price": r.get("price_sell") or 0,
                 "demand": r.get("scu_sell") or 0, "updated": r.get("date_modified") or 0}
                for r in _get(f"{UEX}/commodities_prices?id_commodity={commodity}")["data"] if (r.get("price_sell") or 0) > 0]
    return fetch


def load(force=False, progress=None):
    vs = _cached(fleet.VEHICLES, STATIC_MAX_AGE, fleet._vehicles, force, progress, "UEX ships")
    sell = {str(c): _cached(f"money_sell2_{c}.json", PRICE_MAX_AGE, _sell_prices(c), force, progress,
                            "UEX salvage prices") for _l, c in MATERIALS}
    try:
        landing = _cached("money_landing.json", STATIC_MAX_AGE, _landing, force, progress, "UEX landing pads")
    except Exception:       # no pad sizes: every place shows as not known, none hidden
        landing = {}
    return {"vehicles": vs, "sell": sell, "landing": landing}


def per_hour(amount, minutes):
    return amount * 60 / minutes if minutes > 0 else 0
