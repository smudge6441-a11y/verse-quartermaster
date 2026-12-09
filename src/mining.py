"""Mining page of the Make money tab: what to mine, and where, for the most aUEC.

- What to mine: every ore, by what a SCU of it sells for: refined where it's refined (ship
  ores), raw where it's sold as it comes out of the rock (hand and ROC ores). With the best
  place to sell it, the refinery with the best yield bonus for it, and the best place to find it
- Where to mine: every place with ore, by how much the rocks there are worth. A place's worth
  is each of its ores' share of the rocks there times what that ore sells for, added up: aUEC
  per SCU of rock, as a rough guide. Rocks also hold inert material and sell for less than
  their best ore, so read it as a ranking, not your takings

Data:
- Strata (celd.space): the ores, their rarity, scan signature, instability and resistance, and
  every place each is found with its share of the rocks there, from the game files. Its API is
  free for non-commercial apps but needs a key: each user gets their own at
  https://strata.celd.space/api-keys and puts it in with "Strata key…". It must be credited
  ("data from celd.space") wherever its data is shown. Cached a week (it only changes with a patch)
- UEX: refined and raw ore sell prices, refinery yield bonuses (player-reported, so each shows
  its age), and, without a Strata key, where UEX says each ore is found (no ranking)"""

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import buyorders
from crafting import _get
from itemfinder import PRICE_MAX_AGE, STATIC_MAX_AGE, UEX, _cached, _terminals, key

STRATA = "https://strata.celd.space/api/public"
STRATA_SITE = "https://strata.celd.space/orefinder"
STRATA_KEYS = "https://strata.celd.space/api-keys"
STRATA_MAX_AGE = 7 * 86400
ATTRIBUTION = "Data from celd.space / Strata Mining Tools"
KINDS = [("ship", "Ship mining"), ("ground_vehicle", "ROC / ground vehicle"), ("fps", "By hand"), ("", "Any way")]
FRESH = 60 * 86400              # a price older than this is only used if there's no newer one
RARITY = {"common": 1, "uncommon": 2, "rare": 3, "epic": 4, "legendary": 5}


class BadKey(Exception):
    """Strata turned the API key down."""


def _strata(path, k, timeout=60):
    req = urllib.request.Request(f"{STRATA}/{path}", headers={
        "User-Agent": "starcitizen-quartermaster/2.0", "Accept": "application/json", "Authorization": f"Bearer {k}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise BadKey("Strata didn't accept your API key: check it on strata.celd.space/api-keys") from e
        if e.code == 429:
            raise RuntimeError("Strata says too many requests: wait a minute, then Refresh") from e
        raise


def check_key(k):
    """None if Strata takes the key, else why not."""
    try:
        _strata("ores", k, timeout=20)
        return None
    except BadKey as e:
        return str(e)
    except Exception as e:
        return f"Couldn't reach Strata to check the key: {e}"


def base(name):
    """'Quantainium (Raw)', 'Iron (Ore)', 'Hephaestanite (R)' → 'quantainium'."""
    return key(re.sub(r"\s*\([^)]*\)\s*$", "", name or ""))


def _strata_all(k, progress=None):
    ores = _strata("ores", k)
    locs = {x["id"]: {"name": x.get("name") or x["id"], "system": x.get("system") or "", "type": x.get("type") or ""}
            for x in _strata("locations", k).get("locations") or []}
    todo = ores.get("ores") or []
    done = [0]

    def where(o):
        d = _strata(f"ore-locations/{urllib.parse.quote(o['id'])}", k)
        done[0] += 1
        if progress:
            progress(f"Downloading where each ore is from Strata ({done[0]}/{len(todo)})")
        rows = []
        for group, rs in (d.get("results") or {}).items():
            for r in rs or []:
                rows.append({"id": r.get("locationId") or "", "name": r.get("location") or "",
                             "system": r.get("system") or "", "group": group, "share": r.get("concentration") or 0,
                             "tier": r.get("tierName") or "", "rank": r.get("rankPct") or 0})
        return {"id": o["id"], "name": o.get("name") or o["id"], "kind": o.get("category") or "",
                "rarity": o.get("tier") if isinstance(o.get("tier"), str) else "", "sig": o.get("scanSignature"),
                "instability": o.get("instability"), "resistance": o.get("resistance"), "where": rows}

    # 4 at a time: about 40 requests, well inside Strata's 120 a minute
    with ThreadPoolExecutor(4) as ex:
        out = list(ex.map(where, todo))
    return {"ores": out, "locations": locs, "attribution": ores.get("attribution") or ATTRIBUTION}


def _minerals():
    return [{"id": str(c["id"]), "name": c.get("name") or "", "parent": str(c.get("id_parent") or ""),
             "raw": bool(c.get("is_raw")), "refined": bool(c.get("is_refined")),
             "where": {k: buyorders._ids(c.get(f"ids_{k}")) for k in ("moons", "planets", "poi")}}
            for c in _get(f"{UEX}/commodities")["data"]]     # all: some ores (Carinite) aren't flagged as minerals


def _sells(endpoint):
    def fetch():
        out = {}
        for r in _get(f"{UEX}/{endpoint}")["data"]:
            if (r.get("price_sell") or 0) > 0:
                out.setdefault(str(r["id_commodity"]), []).append(
                    [r["price_sell"], str(r["id_terminal"]), r.get("date_modified") or 0, r.get("scu_sell") or 0])
        return {c: sorted(rs, reverse=True)[:60] for c, rs in out.items()}   # enough to find a buyer at each refinery
    return fetch


def _yields():
    out = {}
    for r in _get(f"{UEX}/refineries_yields")["data"]:
        out.setdefault(str(r["id_commodity"]), []).append(
            [r.get("value") or 0, str(r.get("id_terminal") or ""), r.get("terminal_name") or "",
             r.get("star_system_name") or "", r.get("date_modified") or 0])
    return {c: sorted(rs, reverse=True) for c, rs in out.items()}


def _refineries():
    """Every refinery terminal: {id: {"name", "system", "place"}}, as finder's terminals."""
    out = {}
    for t in _get(f"{UEX}/terminals")["data"]:
        if t.get("type") == "refinery" and t.get("is_available_live", 1):
            place = (t.get("city_name") or t.get("space_station_name") or t.get("outpost_name")
                     or t.get("moon_name") or t.get("orbit_name") or "")
            out[str(t["id"])] = {"name": html.unescape(t.get("displayname") or t.get("name") or "?"),
                                 "system": t.get("star_system_name") or "", "place": place}
    return out


def load_uex(force=False, progress=None):
    return {"minerals": _cached("mining_minerals.json", STATIC_MAX_AGE, _minerals, force, progress, "UEX ores"),
            "refined": _cached("mining_sell_refined.json", PRICE_MAX_AGE, _sells("commodities_prices_all"), force,
                               progress, "UEX ore prices"),
            "raw": _cached("mining_sell_raw.json", PRICE_MAX_AGE, _sells("commodities_raw_prices_all"), force,
                           progress, "UEX raw ore prices"),
            "yields": _cached("mining_yields.json", PRICE_MAX_AGE, _yields, force, progress, "UEX refinery yields"),
            "terminals": _cached("finder_terminals.json", STATIC_MAX_AGE, _terminals, force),
            "places": _cached("orders_places.json", STATIC_MAX_AGE, buyorders._places, force),
            "refineries": _cached("mining_refineries.json", STATIC_MAX_AGE, _refineries, force)}


def load_strata(k, force=False, progress=None):
    if not k:
        return {}
    return _cached("mining_strata.json", STRATA_MAX_AGE, lambda: _strata_all(k, progress), force, progress,
                   "ores from Strata")


def best_price(rows, terminals, system=""):
    """The best sell price, [price, terminal, updated, demand] with the terminal looked up, newest first if
    any are fresh. system: only terminals there."""
    ok = [r for r in rows or [] if r[1] in terminals and (not system or terminals[r[1]]["system"] == system)]
    fresh = [r for r in ok if time.time() - r[2] < FRESH]
    pick = max(fresh or ok, key=lambda r: r[0], default=None)
    return {"price": pick[0], "shop": terminals[pick[1]], "updated": pick[2], "demand": pick[3]} if pick else None


def ores(u, s, system=""):
    """Every ore: [{"name", "kind", "rarity", "sig", "instability", "resistance", "raw", "refined",
    "sell_raw", "sell_refined", "value", "how", "yields", "where", "places"}]. With Strata, its ores
    (one per way of mining it); without, UEX's raw ores."""
    terms = u["terminals"]
    by_base, by_name, any_base = {}, {}, {}
    for m in u["minerals"]:
        if m["raw"]:
            by_base.setdefault(base(m["name"]), m)
        by_name.setdefault(key(m["name"]), m)
        any_base.setdefault(base(m["name"]), m)
    by_id = {m["id"]: m for m in u["minerals"]}
    src = s.get("ores") if s else None
    if not src:
        src = [{"id": "", "name": m["name"], "kind": "", "rarity": "", "sig": None, "instability": None,
                "resistance": None, "where": None} for m in by_base.values()]
    out = []
    for o in src:
        raw = by_base.get(base(o["name"])) or by_name.get(key(o["name"])) or any_base.get(base(o["name"]))
        ref = by_id.get(raw["parent"]) if raw and raw["parent"] in by_id and by_id[raw["parent"]]["refined"] else None
        sell_ref = best_price(u["refined"].get(ref["id"]), terms, system) if ref else None
        sell_raw = best_price(u["raw"].get(raw["id"]) or u["refined"].get(raw["id"]), terms, system) if raw else None
        how, value = "", 0
        if sell_ref and (not sell_raw or sell_ref["price"] >= sell_raw["price"]):
            how, value = "refined", sell_ref["price"]
        elif sell_raw:
            how, value = "raw", sell_raw["price"]
        ys = [{"bonus": v, "shop": terms.get(t, {"name": n, "system": sy}), "updated": up}
              for v, t, n, sy, up in (u["yields"].get(raw["id"]) or [] if raw else [])
              if not system or sy == system]
        where = [w for w in o["where"] or [] if not system or w["system"] == system] if o["where"] is not None else None
        places = []
        if raw and where is None:
            for kind in ("moons", "planets", "poi"):
                places += [u["places"][kind].get(x, "") for x in raw["where"][kind]]
        out.append({"name": re.sub(r"\s*\((Raw|Ore|R)\)\s*$", "", o["name"]), "full": o["name"], "id": o["id"],
                    "kind": o["kind"], "rarity": o["rarity"], "sig": o["sig"], "instability": o["instability"],
                    "resistance": o["resistance"], "raw": raw, "refined": ref, "sell_raw": sell_raw,
                    "sell_refined": sell_ref, "value": value, "how": how, "yields": ys,
                    "where": sorted(where, key=lambda w: (-w["share"], -w["rank"])) if where is not None else None,
                    "places": sorted({p for p in places if p})})
    return out


def places(ore_rows, s):
    """Every place with ore, by worth: [{"name", "names", "system", "type", "worth", "ores": [(ore row, share)]}].
    worth = Σ share × value: aUEC per SCU of rock, roughly. Places with the same rocks in the same system
    and of the same type (Pyro's numbered asteroid clusters, say) are one row, with all their names."""
    locs = (s or {}).get("locations") or {}
    out = {}
    for o in ore_rows:
        for w in o["where"] or []:
            p = out.setdefault(w["id"], {"name": w["name"], "names": [w["name"]], "system": w["system"],
                                         "type": (locs.get(w["id"]) or {}).get("type") or w["group"],
                                         "worth": 0, "ores": []})
            p["ores"].append((o, w["share"]))
            p["worth"] += w["share"] * o["value"]
    same = {}
    for p in out.values():
        p["ores"].sort(key=lambda x: (-x[1] * (x[0]["value"] or 0), -x[1]))
        sig = (p["system"], p["type"], tuple(sorted((o["full"] + o["kind"], round(sh, 4)) for o, sh in p["ores"])))
        if sig in same:
            same[sig]["names"].append(p["name"])
        else:
            same[sig] = p
    for p in same.values():
        p["names"].sort(key=str.lower)
        p["name"] = p["names"][0] if len(p["names"]) == 1 else f"{p['names'][0]} and {len(p['names']) - 1} like it"
    return sorted(same.values(), key=lambda p: (-p["worth"], p["name"].lower()))


def kind_label(k):
    return {"ship": "ship", "ground_vehicle": "ROC", "fps": "hand"}.get(k, k.replace("_", " "))


def type_label(t):
    return {"asteroid_cluster": "asteroid cluster", "asteroid_field": "asteroid field", "lagrange_point": "Lagrange point",
            "dungeon": "cave", "exploration_region": "exploration region"}.get(t, t.replace("_", " "))
