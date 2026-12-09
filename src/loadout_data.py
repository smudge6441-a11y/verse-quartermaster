"""Data for the Ship loadout tab: ships and items from the Star Citizen Wiki API
(api.star-citizen.wiki, extracted from the game files like Erkul's data) and shop
prices from UEX (api.uexcorp.space). Everything is cached in ~/.cache/sc-loadout."""

import json
import os
import time
import urllib.parse
import urllib.request
import threading

import netcache


def _tmp(path):
    """A temp name for writing path: one per thread, so two tabs saving the same cache file at once don't clash."""
    return f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"


if os.name == "nt":
    CACHE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "sc-loadout", "cache")
else:
    CACHE = os.path.expanduser("~/.cache/sc-loadout")
WIKI = "https://api.star-citizen.wiki/api/v2"
UEX = "https://api.uexcorp.space/2.0"
WIKI_MAX_AGE = 24 * 3600
UEX_MAX_AGE = 6 * 3600
CACHE_VERSION = 7

# Item types the planner uses, by Wiki item type
ITEM_TYPES = ["WeaponGun", "Turret", "MissileLauncher", "Missile",
              "Shield", "PowerPlant", "Cooler", "QuantumDrive", "Radar"]
# UEX item categories for ship parts. Shop items in these that the Wiki's type
# lists leave out (e.g. Hornet Mk II nose/ball turrets) are fetched one by one.
UEX_SHIP_CATEGORIES = {19, 21, 22, 23, 32, 33, 34, 35, 83}


def _get(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "sc-loadout/1.0",
                                               "Accept": "application/json"})
    with netcache.slot(url), urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _wiki_all(path, params, progress=None, label=""):
    """All pages of a Wiki list endpoint."""
    out, page = [], 1
    while True:
        q = dict(params, **{"page[size]": 50 if path == "vehicles" else 200,
                            "page[number]": page})
        d = _get(f"{WIKI}/{path}?{urllib.parse.urlencode(q)}")
        out += d.get("data") or []
        last = (d.get("meta") or {}).get("last_page") or 1
        if progress:
            progress(f"Downloading {label} ({page}/{last})")
        if page >= last:
            return out
        page += 1


def _cached(name, max_age, fetch, force=False):
    path = os.path.join(CACHE, name)
    try:
        if not force:
            with open(path) as f:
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
            with open(path) as f:
                return json.load(f)["data"]
        except (OSError, ValueError, KeyError):
            raise e from None      # the download's error, not the missing cache's
    os.makedirs(CACHE, exist_ok=True)
    with open(tmp := _tmp(path), "w") as f:
        json.dump({"v": CACHE_VERSION, "data": data}, f)
    os.replace(tmp, path)
    return data


def cache_age(name):
    try:
        return time.time() - os.path.getmtime(os.path.join(CACHE, name))
    except OSError:
        return None


# ---------------------------------------------------------------- normalising

def _port(p):
    return {
        "name": p.get("name") or "",
        "type": p.get("type") or "",
        "sub_type": p.get("sub_type") or "",
        "min": (p.get("sizes") or {}).get("min") or 0,
        "max": (p.get("sizes") or {}).get("max") or 0,
        "editable": bool(p.get("editable")),
        "compat": [(c.get("type"), c.get("sub_types") or [])
                   for c in p.get("compatible_types") or []],
        "port_tags": p.get("port_tags") or [],
        "required_tags": p.get("required_tags") or [],
        "equipped": p.get("equipped_item_uuid") or
                    (p.get("equipped_item") or {}).get("uuid"),
        "equipped_name": (p.get("equipped_item") or {}).get("name"),
        "equipped_type": (p.get("equipped_item") or {}).get("type"),
        "equipped_sub_type": (p.get("equipped_item") or {}).get("sub_type"),
        "ports": [_port(c) for c in p.get("ports") or []],
    }


def _sum_damage(d):
    """Hull damage from a damage-type map: distortion and stun don't hurt hulls."""
    d = d or {}
    return sum(v or 0 for k, v in d.items() if k.lower() not in ("distortion", "stun"))


def _item(it):
    t = it.get("type") or ""
    s = {}
    if t == "WeaponGun":
        vw = it.get("vehicle_weapon") or {}
        dmg = vw.get("damage") or {}
        alpha_map = dmg.get("alpha") or {}
        s = {"alpha": round(_sum_damage(alpha_map) if alpha_map else (dmg.get("alpha_total") or 0), 1),
             "alpha_map": {k: v for k, v in alpha_map.items() if v},
             "dps": dmg.get("burst") or 0,
             "sustained": dmg.get("sustained_60s") or 0,
             "range": vw.get("range") or 0,
             "speed": (vw.get("ammunition") or {}).get("speed") or 0,
             "spread": (vw.get("spread") or {}).get("max") or 0,
             "rpm": vw.get("rpm") or 0,
             "kind": vw.get("type") or "",
             "rocket": (it.get("classification") or "").endswith("Rocket")}
    elif t == "Missile":
        m = it.get("missile") or {}
        s = {"damage": round(_sum_damage(m.get("damage_map")) if m.get("damage_map")
                             else (m.get("damage_total") or 0), 1),
             "signal": m.get("signal_type") or "",
             "lock_range": m.get("lock_range_max") or 0}
    elif t == "Shield":
        sh = it.get("shield") or {}
        s = {"hp": sh.get("max_health") or 0, "regen": sh.get("regen_rate") or 0,
             "delay": (sh.get("regen_delay") or {}).get("damage") or 0}
    elif t == "PowerPlant":
        s = {"power": (it.get("power_plant") or {}).get("power_segment_generation") or 0}
    elif t == "Cooler":
        s = {"cooling": (it.get("cooler") or {}).get("coolant_segment_generation") or 0}
    elif t == "QuantumDrive":
        q = it.get("quantum_drive") or {}
        sj = q.get("standard_jump") or {}
        s = {"speed": sj.get("drive_speed") or 0, "cooldown": sj.get("cooldown_time") or 0}
    elif t == "Radar":
        a = (it.get("radar") or {}).get("aim_assist") or {}
        s = {"assist": a.get("distance_max_assignment") or 0}
    if t in ("Shield", "PowerPlant", "Cooler", "QuantumDrive", "Radar"):
        rn = it.get("resource_network") or {}
        use, gen, em = rn.get("usage") or {}, rn.get("generation") or {}, it.get("emission") or {}
        s.update(power_use=[(use.get("power") or {}).get(k) or 0 for k in ("min", "max")],
                 cool_use=[(use.get("coolant") or {}).get(k) or 0 for k in ("min", "max")],
                 power_gen=gen.get("power") or 0, cool_gen=gen.get("coolant") or 0,
                 em=em.get("em_max") or 0, ir=em.get("ir") or 0)
    man = it.get("manufacturer")
    return {
        "uuid": it.get("uuid"),
        "name": it.get("name") or "?",
        "class_name": it.get("class_name") or "",
        "type": t,
        "sub_type": it.get("sub_type") or "",
        "size": it.get("size") or 0,
        "grade": it.get("grade") or "",
        "class": it.get("class") or "",
        "manufacturer": (man or {}).get("name", "") if isinstance(man, dict) else (man or ""),
        "tags": it.get("tags") or [],
        "required_tags": it.get("required_tags") or [],
        "ports": [_port(p) for p in it.get("ports") or []],
        "stats": s,
    }


def _vehicle(v):
    return {
        "uuid": v.get("uuid"),
        "name": v.get("name") or "?",
        "game_name": v.get("game_name") or v.get("name") or "?",
        "class_name": v.get("class_name") or "",
        "manufacturer": ((v.get("manufacturer") or {}).get("name", "")
                         if isinstance(v.get("manufacturer"), dict) else ""),
        "version": v.get("version") or "",
        "port_tags": v.get("port_tags") or [],
        "is_spaceship": bool(v.get("is_spaceship")),
        "size_class": v.get("size_class") or 0,
        "agility": {k: (v.get("agility") or {}).get(k) or 0 for k in ("pitch", "yaw")},
        # Combat-mode (shields on, quantum off) power and coolant use by group
        "power_used": (v.get("power") or {}).get("used_segments_grouped") or {},
        "cool_used": (v.get("cooling") or {}).get("used_segments_shields_grouped") or {},
        "ports": [_port(p) for p in v.get("ports") or []],
    }


# Short brand names used at the start of in-game ship names
BRAND_ALIASES = {"misc": "Musashi Industrial and Starflight Concern",
                 "rsi": "Roberts Space Industries", "c.o.": "Consolidated Outland",
                 "cnou": "Consolidated Outland"}


def _fix_manufacturers(vehicles):
    """The Wiki files some ships under the wrong maker (Argo ATLS IKTI as Banu
    Souli or Unknown, Vanduul Scythe as Esperia). The in-game name starts with
    the real brand, so use that when it names a known manufacturer."""
    known = {v["manufacturer"] for v in vehicles if v["manufacturer"] and v["manufacturer"] != "Unknown"}
    by_word = {m.split()[0].lower(): m for m in known}
    by_word.update({k: v for k, v in BRAND_ALIASES.items() if v in known})
    for v in vehicles:
        words = v["game_name"].split()
        if not words:
            continue
        first = words[0].lower()
        # "Grey's Market" vs "Greycat": match the whole name first
        brand = next((m for m in known if v["game_name"].startswith(m + " ")), None) or by_word.get(first)
        if brand and brand != v["manufacturer"]:
            v["manufacturer"] = brand
        elif not v["manufacturer"]:
            v["manufacturer"] = "Unknown"


# ---------------------------------------------------------------- loading

class Data:
    def __init__(self):
        self.vehicles = []
        self.items = {}        # uuid -> item
        self.listings = {}     # uuid -> [shop listing]
        self.version = ""

    def load(self, force=False, progress=None):
        def vehicles():
            vs = _wiki_all("vehicles", {}, progress, "ships")
            # The list leaves out nested ports (guns in gimbals, missiles in racks),
            # so only the ship index comes from here; ship() fetches the full ship
            return [dict(_vehicle(v), ports=[]) for v in vs
                    if not (v.get("class_name") or "").endswith("_Display")]

        def items():
            out = []
            for t in ITEM_TYPES:
                out += [_item(i) for i in _wiki_all("items", {"filter[type]": t},
                                                    progress, f"{t} items")]
            return out

        def terminals():
            if progress:
                progress("Downloading UEX shop list")
            return {str(t["id"]): {"name": t.get("name") or "",
                                   "system": t.get("star_system_name") or "",
                                   "planet": t.get("planet_name") or "",
                                   "place": (t.get("city_name") or t.get("space_station_name")
                                             or t.get("outpost_name") or t.get("moon_name")
                                             or t.get("orbit_name") or "")}
                    for t in _get(f"{UEX}/terminals")["data"]}

        def prices():
            if progress:
                progress("Downloading UEX shop prices")
            return [{"uuid": r["item_uuid"], "price": r["price_buy"], "cat": r.get("id_category"),
                     "name": r.get("item_name") or "",
                     "terminal": str(r.get("id_terminal")), "terminal_name": r.get("terminal_name") or "",
                     "updated": r.get("date_modified") or 0}
                    for r in _get(f"{UEX}/items_prices_all")["data"]
                    if (r.get("price_buy") or 0) > 0 and r.get("item_uuid")]

        self._force = force
        self.vehicles = _cached("vehicles.json", WIKI_MAX_AGE, vehicles, force)
        _fix_manufacturers(self.vehicles)
        self.vehicles.sort(key=lambda v: (v["manufacturer"], v["name"]))
        self.items = {i["uuid"]: i for i in _cached("items.json", WIKI_MAX_AGE, items, force)}
        terms = _cached("uex_terminals.json", WIKI_MAX_AGE, terminals, force)
        rows = _cached("uex_prices.json", UEX_MAX_AGE, prices, force)
        self._add_missing(rows, force, progress)
        self.listings = {}
        for r in rows:
            t = terms.get(r["terminal"], {})
            r = dict(r, system=t.get("system", ""), place=t.get("place", ""),
                     planet=t.get("planet", ""))
            self.listings.setdefault(r["uuid"], []).append(r)
        self._fix_variant_listings()
        for ls in self.listings.values():
            ls.sort(key=lambda r: r["price"])
        self.version = next((v["version"] for v in self.vehicles if v["version"]), "")
        if progress:
            progress("")
        return self

    def _add_missing(self, rows, force, progress):
        missing = sorted({r["uuid"] for r in rows
                          if r.get("cat") in UEX_SHIP_CATEGORIES and r["uuid"] not in self.items})
        path = os.path.join(CACHE, "items_extra.json")
        try:
            with open(path) as f:
                extra = json.load(f)
            if extra.get("v") != CACHE_VERSION or (force or (
                    time.time() - os.path.getmtime(path) > WIKI_MAX_AGE and not netcache.take_saved())):
                extra = {"v": CACHE_VERSION, "data": {}}
        except (OSError, ValueError):
            extra = {"v": CACHE_VERSION, "data": {}}
        changed = False
        for n, uuid in enumerate(missing):
            if uuid in extra["data"]:
                continue
            if not force and netcache.take_saved():
                break
            if progress:
                progress(f"Downloading extra shop items ({n + 1}/{len(missing)})")
            try:
                extra["data"][uuid] = _item(_get(f"{WIKI}/items/{uuid}")["data"])
            except Exception:
                extra["data"][uuid] = None     # not on the Wiki; don't retry until refresh
            changed = True
        if changed:
            os.makedirs(CACHE, exist_ok=True)
            with open(path, "w") as f:
                json.dump(extra, f)
        for uuid, it in extra["data"].items():
            if it and it.get("type") in ITEM_TYPES:
                self.items.setdefault(uuid, it)

    def _fix_variant_listings(self):
        """UEX sometimes files a shop price under an event copy of an item with the
        same name (e.g. MISL_S02_CS_FSKI_Tempest_CitCon, 10x the damage). Shops sell
        the standard item, so move such listings to it."""
        by_name = {}
        for it in self.items.values():
            by_name.setdefault((it["name"], it["type"]), []).append(it)
        for uuid in list(self.listings):
            it = self.items.get(uuid)
            if not it:
                continue
            base = [b for b in by_name.get((it["name"], it["type"]), [])
                    if b is not it and b["class_name"]
                    and it["class_name"].startswith(b["class_name"] + "_")]
            if base:
                b = min(base, key=lambda b: len(b["class_name"]))
                self.listings.setdefault(b["uuid"], []).extend(self.listings.pop(uuid))

    def ship(self, v):
        """Full ship with every nested hardpoint, cached per ship."""
        full = _cached(f"ship-{v['uuid']}.json", WIKI_MAX_AGE,
                       lambda: _vehicle(_get(f"{WIKI}/vehicles/{v['uuid']}")["data"]),
                       getattr(self, "_force", False))
        return dict(v, ports=full["ports"], port_tags=full["port_tags"],
                    size_class=full.get("size_class", 0), agility=full.get("agility") or {},
                    power_used=full.get("power_used") or {}, cool_used=full.get("cool_used") or {})

    def systems(self):
        return sorted({r["system"] for ls in self.listings.values() for r in ls if r["system"]})
