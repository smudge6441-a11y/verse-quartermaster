"""Data for the SC trade planner, merged from two community sources:

- UEX (api.uexcorp.space): commodities, terminals (with auto-load and box size
  flags), ships with cargo SCU, commodity prices and route distances.
- SC Trade Tools (sc-trade.tools): its free crowdsourced listings, uploaded by
  players with the SCTT companion app. Where it has a newer report for the same
  commodity at the same place, its price and stock win.

Everything is cached in ~/.cache/sc-trade."""

import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import threading

import netcache


def _tmp(path):
    """A temp name for writing path: one per thread, so two tabs saving the same cache file at once don't clash."""
    return f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"


CACHE = os.path.expanduser("~/.cache/sc-trade")
UEX = "https://api.uexcorp.space/2.0"
SCTT = "https://sc-trade.tools/api"
STATIC_MAX_AGE = 24 * 3600          # terminals, commodities, ships
PRICE_MAX_AGE = 30 * 60             # prices move as players trade
DISTANCE_MAX_AGE = 7 * 24 * 3600    # orbits don't move much
SCTT_DAYS = 14                      # crowdsourced reports older than this are skipped
OUTLIER = 3                         # prices this many times off the usual one are typos
CACHE_VERSION = 1
UA = {"User-Agent": "sc-trade/1.0", "Accept": "application/json"}


def _get(url, timeout=90):
    with netcache.slot(url), urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                                    timeout=timeout) as r:
        return json.load(r)


def _cached(name, max_age, fetch, force=False):
    path = os.path.join(CACHE, name)
    try:
        if not force:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            have = d.get("v") == CACHE_VERSION and "data" in d
            if have and (time.time() - os.path.getmtime(path) < max_age or netcache.take_saved()):
                return d["data"]
    except (OSError, ValueError):
        pass
    try:
        data = fetch()
    except Exception as e:
        # Offline or API down: fall back to an old cache if there is one
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)["data"]
        except (OSError, ValueError, KeyError):
            raise e from None      # the download's error, not the missing cache's
    os.makedirs(CACHE, exist_ok=True)
    with open(tmp := _tmp(path), "w", encoding="utf-8") as f:
        json.dump({"v": CACHE_VERSION, "data": data}, f)
    os.replace(tmp, path)
    return data


def cache_age(name):
    try:
        return time.time() - os.path.getmtime(os.path.join(CACHE, name))
    except OSError:
        return None


def key(s):
    """Loose name key: 'Grim HEX', 'grimhex' and 'Grim Hex' all match."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# ---------------------------------------------------------------- fetching

def _terminals():
    out = {}
    for t in _get(f"{UEX}/terminals")["data"]:
        if t.get("type") not in ("commodity", "commodity_raw") or not t.get("is_available_live"):
            continue
        place = (t.get("space_station_name") or t.get("city_name") or t.get("outpost_name")
                 or t.get("moon_name") or t.get("orbit_name") or "")
        out[str(t["id"])] = {
            "id": t["id"],
            "name": t.get("displayname") or t.get("nickname") or t.get("name") or "?",
            "title": t.get("name") or "",                 # "Admin - MIC-L1": which of a place's terminals it is
            "system": t.get("star_system_name") or "",
            "planet": t.get("planet_name") or "",
            "moon": t.get("moon_name") or "",
            "place": place,
            "orbit": t.get("id_orbit") or 0,
            "auto_load": bool(t.get("is_auto_load")),
            "freight_elevator": bool(t.get("has_freight_elevator")),
            "loading_dock": bool(t.get("has_loading_dock")),
            "docking_port": bool(t.get("has_docking_port")),
            "max_box": t.get("max_container_size") or 0,
            "player_owned": bool(t.get("is_player_owned")),
            "nqa": bool(t.get("is_nqa")),                 # no-questions-asked (pirate) terminal
        }
    return out


def _commodities():
    return {str(c["id"]): {"id": c["id"], "name": c.get("name") or "?", "code": c.get("code") or "",
                           "kind": c.get("kind") or "",
                           "illegal": bool(c.get("is_illegal")),
                           "volatile": bool(c.get("is_volatile_qt") or c.get("is_volatile_time")),
                           "explosive": bool(c.get("is_explosive"))}
            for c in _get(f"{UEX}/commodities")["data"] if c.get("is_available_live")}


def _ships():
    return sorted(({"name": v.get("name_full") or v.get("name") or "?", "scu": v.get("scu") or 0,
                    "boxes": [int(x) for x in (v.get("container_sizes") or "").split(",") if x.strip().isdigit()]}
                   for v in _get(f"{UEX}/vehicles")["data"]
                   if (v.get("scu") or 0) > 0 and not v.get("is_concept")),
                  key=lambda s: s["name"])


def _uex_prices():
    return [{"commodity": str(r["id_commodity"]), "terminal": str(r["id_terminal"]),
             "buy": r.get("price_buy") or 0, "sell": r.get("price_sell") or 0,
             # SCU you can buy there, and SCU the terminal will take (0 = not reported)
             "stock": r.get("scu_buy") or 0, "demand": r.get("scu_sell") or 0,
             "level": r.get("status_buy") or 0,       # how full its stock is, 1-7 (stock.LEVELS)
             "sell_level": r.get("status_sell") or 0,  # the same for what it buys: a full shop takes no more
             "updated": r.get("date_modified") or 0, "source": "UEX"}
            for r in _get(f"{UEX}/commodities_prices_all")["data"]]


def _sctt_listings(progress=None):
    """Newest crowdsourced SCTT reports, one per (location, action, commodity).
    The list comes newest first, so stop once a page is older than SCTT_DAYS."""
    cutoff, out, page = time.time() - SCTT_DAYS * 86400, {}, 0
    while True:
        if progress:
            progress(f"Downloading SC Trade Tools reports (page {page + 1})")
        d = _get(f"{SCTT}/crowdsource/commodity-listings?page={page}", timeout=60)
        rows = d.get("content") or []
        for r in rows:
            ts = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).timestamp()
            if ts < cutoff:
                continue
            k = (r["location"], r["transaction"], r["commodity"])
            if k not in out:
                out[k] = {"location": r["location"], "action": r["transaction"], "commodity": r["commodity"],
                          "price": r.get("price") or 0, "quantity": r.get("quantity") or 0,
                          "saturation": r.get("saturation"), "updated": ts}
        last = (d.get("page") or {}).get("totalPages") or 1
        page += 1
        if not rows or page >= last or min(
                datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).timestamp() for r in rows) < cutoff:
            return list(out.values())


def _distances(commodity_ids, progress=None):
    """Orbit-to-orbit distances in Gm, taken from UEX's per-commodity routes.
    Keyed 'orbitA-orbitB' with the smaller id first."""
    out, done = {}, [0]

    def one(cid):
        try:
            rows = _get(f"{UEX}/commodities_routes?id_commodity={cid}", timeout=60).get("data") or []
        except Exception:
            rows = []
        done[0] += 1
        if progress:
            progress(f"Downloading route distances ({done[0]}/{len(commodity_ids)})")
        return rows

    with ThreadPoolExecutor(6) as ex:
        for rows in ex.map(one, commodity_ids):
            for r in rows:
                a, b, dist = r.get("id_orbit_origin"), r.get("id_orbit_destination"), r.get("distance")
                if a and b and dist is not None:
                    out[f"{min(a, b)}-{max(a, b)}"] = float(dist)
    return out


# ---------------------------------------------------------------- loading

class Data:
    def __init__(self):
        self.terminals = {}     # id -> terminal
        self.commodities = {}   # id -> commodity
        self.ships = []
        self.prices = []        # merged price rows
        self.distances = {}
        self.sctt_used = 0      # SCTT reports that replaced or added a price
        self.sctt_error = ""
        self.outliers = []      # prices dropped as typos

    def load(self, force=False, progress=None, use_sctt=True):
        def say(m):
            if progress:
                progress(m)
        say("Downloading UEX terminals")
        self.terminals = _cached("terminals2.json", STATIC_MAX_AGE, _terminals, force)
        say("Downloading UEX commodities")
        self.commodities = _cached("commodities.json", STATIC_MAX_AGE, _commodities, force)
        say("Downloading UEX ships")
        self.ships = _cached("ships.json", STATIC_MAX_AGE, _ships, force)
        say("Downloading UEX prices")
        uex = _cached("uex_prices3.json", PRICE_MAX_AGE, _uex_prices, force)
        sctt = []
        if use_sctt:
            try:
                sctt = _cached("sctt_listings.json", PRICE_MAX_AGE, lambda: _sctt_listings(progress), force)
            except Exception as e:
                self.sctt_error = str(e)
        self.prices = self._merge(uex, sctt)
        buyable = sorted({int(r["commodity"]) for r in self.prices if r["buy"] > 0})
        self.distances = dict(_cached("distances.json", DISTANCE_MAX_AGE,
                                      lambda: _distances(buyable, progress), force))
        self._fill_distances(force, progress)
        say("")
        return self

    def _merge(self, uex, sctt):
        """UEX rows, with newer SCTT reports laid over them. SCTT names places as
        'stanton > crusader > seraphim station'; match on system + last part
        against the UEX station/city/outpost name, then the commodity name."""
        rows = {(r["commodity"], r["terminal"]): dict(r) for r in uex
                if r["terminal"] in self.terminals and r["commodity"] in self.commodities}
        by_place = {}
        for tid, t in self.terminals.items():
            by_place.setdefault((key(t["system"]), key(t["place"])), []).append(tid)
        by_name = {key(c["name"]): cid for cid, c in self.commodities.items()}
        used = 0
        for s in sctt:
            parts = [p.strip() for p in s["location"].split(">")]
            cid = by_name.get(key(s["commodity"]))
            if len(parts) < 2 or not cid:
                continue
            tids = by_place.get((key(parts[0]), key(parts[-1])))
            if not tids:
                continue
            # Several commodity terminals at one place: use the one UEX lists this commodity at
            tid = next((t for t in tids if (cid, t) in rows), tids[0])
            r = rows.get((cid, tid))
            if r is None:
                r = rows[(cid, tid)] = {"commodity": cid, "terminal": tid, "buy": 0, "sell": 0,
                                        "stock": 0, "demand": 0, "updated": 0, "source": "UEX"}
            # Compare with the UEX report, not an SCTT report for the other side laid on earlier
            if s["updated"] <= r.setdefault("uex_updated", r["updated"]):
                continue
            full = s.get("saturation")
            level = min(7, int(full * 7) + 1) if isinstance(full, (int, float)) else 0
            if s["action"] == "SELLS":           # shop sells to you
                r.update(buy=s["price"], stock=s["quantity"], level=level)
            else:                                # shop buys from you
                r.update(sell=s["price"], demand=s["quantity"], sell_level=level)
            r.update(updated=max(r["updated"], s["updated"]), source="SC Trade Tools")
            used += 1
        self.sctt_used = used
        return self._drop_outliers(list(rows.values()))

    def _drop_outliers(self, rows):
        """Typos like 85,500 for a 5,500 commodity would top every list. Zero out a
        buy or sell price more than OUTLIER x off the median of the other places'
        reports for that commodity (only with enough reports to judge)."""
        by = {}
        for r in rows:
            for side in ("buy", "sell"):
                if r[side] > 0:
                    by.setdefault((r["commodity"], side), []).append(r[side])
        med = {k: sorted(v)[len(v) // 2] for k, v in by.items() if len(v) >= 4}
        self.outliers = []
        for r in rows:
            for side in ("buy", "sell"):
                m = med.get((r["commodity"], side))
                if m and r[side] > 0 and not m / OUTLIER <= r[side] <= m * OUTLIER:
                    self.outliers.append((self.commodities[r["commodity"]]["name"],
                                          self.terminals[r["terminal"]]["name"], side, r[side], m, r["source"]))
                    r[side] = 0
        return rows

    def _fill_distances(self, force, progress):
        """Routes only cover pairs some commodity is traded between, so ask UEX for the
        rest one pair at a time (one terminal per orbit). Pairs UEX has no distance
        for are kept as None so they aren't asked again until the cache expires."""
        path = os.path.join(CACHE, "distances_extra.json")
        try:
            if force or (time.time() - os.path.getmtime(path) > DISTANCE_MAX_AGE and not netcache.take_saved()):
                raise OSError
            with open(path, encoding="utf-8") as f:
                extra = json.load(f)
        except (OSError, ValueError):
            extra = {}
        by_orbit = {}
        for tid, t in self.terminals.items():
            if t["orbit"]:
                by_orbit.setdefault(t["orbit"], tid)
        orbits = sorted(by_orbit)
        missing = [(a, b) for i, a in enumerate(orbits) for b in orbits[i + 1:]
                   if f"{a}-{b}" not in self.distances and f"{a}-{b}" not in extra]
        if missing and (force or not netcache.take_saved()):     # hundreds of requests: not before the page shows
            done = [0]

            def one(pair):
                a, b = pair
                try:
                    r = _get(f"{UEX}/terminals_distances?id_terminal_origin={by_orbit[a]}"
                             f"&id_terminal_destination={by_orbit[b]}", timeout=30)
                    dist = (r.get("data") or {}).get("distance")
                    dist = float(dist) if dist not in (None, "") else None
                except Exception:
                    return None          # network trouble: try again next start
                done[0] += 1
                if progress:
                    progress(f"Downloading distances ({done[0]}/{len(missing)})")
                return f"{a}-{b}", dist

            with ThreadPoolExecutor(6) as ex:
                for res in ex.map(one, missing):
                    if res:
                        extra[res[0]] = res[1]
            os.makedirs(CACHE, exist_ok=True)
            with open(tmp := _tmp(path), "w", encoding="utf-8") as f:
                json.dump(extra, f)
            os.replace(tmp, path)
        self.distances.update({k: v for k, v in extra.items() if v is not None})

    def distance(self, a, b):
        """Gm between two terminals, or None if neither source knows."""
        oa, ob = self.terminals[a]["orbit"], self.terminals[b]["orbit"]
        if not oa or not ob:
            return None
        if oa == ob:
            return 0.0
        return self.distances.get(f"{min(oa, ob)}-{max(oa, ob)}")

    def stations(self):
        """Places you can be at, keyed 'system|place', each with all its terminals
        (e.g. a station's commodity terminal and its Ore Sales terminal)."""
        out = {}
        for tid, t in self.terminals.items():
            st = out.setdefault(f"{t['system']}|{t['place'] or t['name']}",
                                {"name": t["place"] or t["name"], "system": t["system"],
                                 "near": t["moon"] or t["planet"], "terminals": []})
            st["terminals"].append(tid)
        return out

    def systems(self):
        return sorted({t["system"] for t in self.terminals.values() if t["system"]})
