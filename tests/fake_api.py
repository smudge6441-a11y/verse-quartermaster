"""A made-up copy of the UEX, SC Trade Tools, Star Citizen Wiki, starcitizen.tools and Loot Verse APIs,
small but shaped like the real ones, so the whole app can run and be tested offline.

    import fake_api; fake_api.install()     # before the app downloads anything

Numbers are invented: they only need to make every tab show something."""

import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

NOW = int(time.time())
DAY = 86400

SYSTEMS = [{"id": 68, "name": "Stanton"}, {"id": 64, "name": "Pyro"}]
# id, name, system, planet, moon, station/city, orbit, auto-load, types
TERMINALS = [
    (1, "Admin - Port Tressler", "Stanton", "microTech", "", "Port Tressler", 10, True, "commodity"),
    (2, "TDD - Area18", "Stanton", "ArcCorp", "", "Area18", 20, False, "commodity"),
    (3, "Admin - Everus Harbor", "Stanton", "Hurston", "", "Everus Harbor", 30, True, "commodity"),
    (4, "Shubin Mining SCD-1", "Stanton", "Hurston", "Aberdeen", "", 31, False, "commodity_raw"),
    (5, "Ruin Station Trade", "Pyro", "Pyro V", "", "Ruin Station", 40, False, "commodity"),
    (6, "Cousin Crow's Custom Crafts", "Stanton", "Hurston", "", "Lorville", 30, False, "item"),
    (7, "Dumper's Depot - Area18", "Stanton", "ArcCorp", "", "Area18", 20, False, "item"),
    (8, "Astro Armada - Area18", "Stanton", "ArcCorp", "", "Area18", 20, False, "vehicle"),
    (9, "New Deal - Lorville", "Stanton", "Hurston", "", "Lorville", 30, False, "vehicle"),
    (10, "Platinum Bay - Ruin Station", "Pyro", "Pyro V", "", "Ruin Station", 40, False, "item"),
    (11, "Refinement Processing - Everus Harbor", "Stanton", "Hurston", "", "Everus Harbor", 30, False, "refinery"),
]
COMMODITIES = [
    (1, "Agricium", False, False), (2, "Laranite", False, False), (3, "Medical Supplies", False, False),
    (4, "Widow", True, False), (5, "Quantainium", False, True), (63, "Recycled Material Composite", False, False),
    (19, "Construction Materials", False, False), (20, "Carinite", False, False), (21, "Carinite (Ore)", False, False),
    (30, "Titanium", False, False), (31, "Titanium (Ore)", False, False), (22, "Quantainium (Raw)", False, False),
    (23, "Hadanite", False, False), (183, "Construction Material Salvage", False, False),
]
# raw commodity → refined one (and back), as UEX's id_parent links them both ways
PARENT = {21: 20, 20: 21, 31: 30, 30: 31, 22: 5, 5: 22, 183: 19}
RAW = {21, 31, 22, 23, 183}
REFINED = {20, 30, 5, 19}
STRATA_KEY = "celd_testkey123456"
STRATA_ORES = [  # id, name, category, tier, signature, instability, resistance, [(location, share)]
    ("quantainium_raw", "Quantainium (Raw)", "ship", "legendary", 3170, 1000, 0.95, [("aaronhalo", 0.05), ("lyria", 0.12)]),
    ("titanium_ore", "Titanium (Ore)", "ship", "uncommon", 3855, 0, 0.1, [("aaronhalo", 0.4), ("lyria", 0.3), ("cl_1", 0.5), ("cl_2", 0.5)]),
    ("minableelement_fps_hadanite", "Hadanite (Raw)", "fps", None, 3000, 200, 0, [("aberdeen_caves", 0.4)]),
    ("minableelement_groundvehicle_carinite", "Carinite (Raw)", "ground_vehicle", None, 4000, 300, 0.5, [("lyria", 0.2)]),
]
STRATA_LOCS = [("aaronhalo", "Aaron Halo", "Stanton", "asteroid_field", "space"), ("lyria", "Lyria", "Stanton", "moon", "surface"),
               ("aberdeen_caves", "Aberdeen Caves (Rich)", "Stanton", "dungeon", "cave"),
               ("cl_1", "Cluster AAA-111", "Pyro", "asteroid_cluster", "space"), ("cl_2", "Cluster BBB-222", "Pyro", "asteroid_cluster", "space")]


def strata(path, req):
    auth = req.get_header("Authorization") if isinstance(req, urllib.request.Request) else ""
    if auth != f"Bearer {STRATA_KEY}":
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"Invalid API key"}'))
    att = "Data from celd.space / Strata Mining Tools"
    if path.endswith("/ores"):
        return {"ores": [{"id": i, "name": n, "slug": n.split()[0].lower(), "tier": t, "category": c, "scanSignature": s,
                          "instability": ins, "resistance": r} for i, n, c, t, s, ins, r, _w in STRATA_ORES],
                "count": len(STRATA_ORES), "attribution": att}
    if path.endswith("/locations"):
        return {"locations": [{"id": i, "name": n, "slug": i, "system": s, "type": t} for i, n, s, t, _g in STRATA_LOCS],
                "count": len(STRATA_LOCS), "attribution": att}
    m = re.search(r"/ore-locations/(\w+)$", path)
    if m:
        o = next(x for x in STRATA_ORES if x[0] == m.group(1))
        res = {"space": [], "surface": [], "cave": [], "exploration": []}
        for loc, share in o[7]:
            i, n, s, t, g = next(x for x in STRATA_LOCS if x[0] == loc)
            res[g].append({"locationId": i, "location": n, "system": s, "rankPct": 100, "rank": 1, "n": 10,
                           "concentration": share, "tier": 5, "tierName": "Major"})
        return {"ore": {"id": o[0], "name": o[1]}, "sort": "rank", "tierLegend": {}, "results": res, "attribution": att}
    raise ValueError(f"fake Strata has no {path}")
# id, name, maker, scu, crew, pad, concept, roles, slug, boxes, loaners
VEHICLES = [
    (101, "Cutlass Black", "Drake Interplanetary", 46, "1-3", "S", False, ["is_cargo", "is_military"], "cutlass-black", "1,2,4,8", ""),
    (102, "C2 Hercules Starlifter", "Crusader Industries", 696, "2-3", "L", False, ["is_cargo"], "c2-hercules", "1,2,4,8,16,32", ""),
    (103, "Vulture", "Drake Interplanetary", 12, "1", "S", False, ["is_salvage"], "vulture", "", ""),
    (104, "Reclaimer", "Aegis Dynamics", 420, "5", "L", False, ["is_salvage"], "reclaimer", "", ""),
    (105, "Gladius", "Aegis Dynamics", 0, "1", "S", False, ["is_military"], "gladius", "", ""),
    (106, "Carrack", "Anvil Aerospace", 456, "4-6", "L", False, ["is_exploration"], "carrack", "1,2,4,8,16", ""),
    (107, "Odin", "Aegis Dynamics", 0, "20", "XL", True, ["is_military"], "odin", "", "105"),
    (108, "Hammerhead", "Aegis Dynamics", 40, "6", "L", False, ["is_military"], "hammerhead", "1,2", ""),
    (109, "Avenger Titan", "Aegis Dynamics", 8, "1", "S", False, ["is_cargo", "is_starter"], "avenger-titan", "1,2", ""),
    (110, "Dragonfly Black", "Drake Interplanetary", 0, "2", "XS", False, ["is_racing"], "dragonfly-black", "", ""),
    (111, "Cutlass Black Best In Show Edition", "Drake Interplanetary", 46, "1-3", "S", False, ["is_cargo", "is_military"], "cutlass-black-bis", "1,2,4,8", ""),
]
PLEDGE = {101: (110, 100, True), 102: (400, 0, True), 103: (175, 155, True), 104: (400, 0, False), 105: (90, 0, True),
          106: (600, 550, True), 107: (950, 0, False), 108: (725, 0, True), 109: (55, 50, True)}

CATEGORIES = [{"id": 20, "section": "Systems", "name": "Coolers"}, {"id": 21, "section": "Systems", "name": "Shields"},
              {"id": 25, "section": "Armor", "name": "Helmets"}, {"id": 26, "section": "Personal Weapons", "name": "Rifles"},
              {"id": 27, "section": "Commodities", "name": "Minerals"}, {"id": 32, "section": "Vehicle Weapons", "name": "Guns"}]

# Ship parts for the loadout tab: (uuid, name, type, sub_type, size, grade, class, stats, category)
PARTS = [
    ("g-cf337", "CF-337 Panther Repeater", "WeaponGun", "Gun", 3, "", "", dict(kind="Laser", alpha=89, dps=1100, sustained=900, rpm=750, speed=1800, spread=0.2, range=1600), 32),
    ("g-m6a", "M6A Cannon", "WeaponGun", "Gun", 3, "", "", dict(kind="Laser", alpha=380, dps=760, sustained=700, rpm=120, speed=2100, spread=0.1, range=2500), 32),
    ("g-tarantula", "Tarantula GT-870 Mark 3", "WeaponGun", "Gun", 3, "", "", dict(kind="Ballistic", alpha=210, dps=1250, sustained=1100, rpm=360, speed=1300, spread=0.3, range=2000), 32),
    ("g-stock", "Badger Repeater", "WeaponGun", "Gun", 3, "", "", dict(kind="Laser", alpha=50, dps=600, sustained=500, rpm=700, speed=1700, spread=0.3, range=1500), 32),
    ("s-stock", "Palisade", "Shield", "", 1, "C", "Civilian", dict(hp=2500, regen=200, delay=5), 21),
    ("s-fr66", "FR-66", "Shield", "", 1, "A", "Military", dict(hp=4200, regen=300, delay=4), 21),
    ("s-mirage", "Mirage", "Shield", "", 1, "B", "Stealth", dict(hp=3200, regen=260, delay=5), 21),
    ("c-stock", "Bracer", "Cooler", "", 1, "C", "Civilian", dict(cooling=20), 20),
    ("c-zero", "ZeroRush", "Cooler", "", 1, "B", "Industrial", dict(cooling=28), 20),
    ("p-stock", "Regulus", "PowerPlant", "", 1, "C", "Civilian", dict(power=18), 20),
    ("p-jsr", "JS-300", "PowerPlant", "", 1, "A", "Competition", dict(power=24), 20),
    ("q-stock", "Atlas", "QuantumDrive", "", 1, "C", "Civilian", dict(speed=200e6, cooldown=10), 20),
    ("q-xl1", "XL-1", "QuantumDrive", "", 1, "A", "Competition", dict(speed=280e6, cooldown=8), 20),
    ("m-ignite", "Ignite II Missile", "Missile", "Missile", 2, "", "", dict(damage=2800, signal="IR", lock=6000), 32),
    ("m-arrester", "Arrester III Missile", "Missile", "Missile", 3, "", "", dict(damage=6800, signal="CS", lock=8000), 32),
    ("r-stock", "MSD-322 Missile Rack", "MissileLauncher", "MissileRack", 3, "", "", {}, 32),
]
ITEM_SHOP = {"g-cf337": [(7, 51500), (10, 49000)], "g-m6a": [(7, 70000)], "g-tarantula": [(6, 64000)],
             "s-mirage": [(7, 31000)], "c-zero": [(6, 15000)], "p-jsr": [(6, 41000)], "q-xl1": [(7, 88000)],
             "m-ignite": [(6, 1700)], "m-arrester": [(7, 5200)]}
GEAR = [  # personal items: (id, name, category, [(terminal, buy, sell)])
    (501, "Arden-SL Helmet", 25, [(7, 9800, 0)]),
    (502, "FS-9 LMG", 26, [(7, 5300, 1200), (10, 6100, 0)]),
    (503, "Bracer Helmet Grey", 25, []),
    (504, "Killshot Rifle", 26, []),
]


def wiki_item(p):
    uuid, name, t, sub, size, grade, cls, st, _cat = p
    it = {"uuid": uuid, "name": name, "class_name": name.replace(" ", "_"), "type": t, "sub_type": sub, "size": size,
          "grade": grade, "class": cls, "manufacturer": {"name": "Behring"}, "ports": [], "tags": [], "required_tags": []}
    if t == "WeaponGun":
        it["vehicle_weapon"] = {"damage": {"alpha": {"physical" if st["kind"] == "Ballistic" else "energy": st["alpha"]},
                                           "burst": st["dps"], "sustained_60s": st["sustained"]},
                                "range": st["range"], "ammunition": {"speed": st["speed"]}, "spread": {"max": st["spread"]},
                                "rpm": st["rpm"], "type": st["kind"]}
    elif t == "Missile":
        it["missile"] = {"damage_map": {"physical": st["damage"]}, "signal_type": st["signal"], "lock_range_max": st["lock"]}
    elif t == "Shield":
        it["shield"] = {"max_health": st["hp"], "regen_rate": st["regen"], "regen_delay": {"damage": st["delay"]}}
    elif t == "PowerPlant":
        it["power_plant"] = {"power_segment_generation": st["power"]}
    elif t == "Cooler":
        it["cooler"] = {"coolant_segment_generation": st["cooling"]}
    elif t == "QuantumDrive":
        it["quantum_drive"] = {"standard_jump": {"drive_speed": st["speed"], "cooldown_time": st["cooldown"]}}
    elif t == "MissileLauncher":
        it["ports"] = [{"name": f"missile_0{i}", "type": "Missile", "sub_type": "Missile", "sizes": {"min": 2, "max": 2},
                        "editable": True, "compatible_types": [{"type": "Missile", "sub_types": []}],
                        "equipped_item": {"uuid": "m-ignite", "name": "Ignite II Missile", "type": "Missile"}}
                       for i in range(1, 5)]
    if t in ("Shield", "PowerPlant", "Cooler", "QuantumDrive"):
        it["resource_network"] = {"usage": {"power": {"min": 1, "max": 3}, "coolant": {"min": 1, "max": 2}},
                                  "generation": {"power": st.get("power", 0), "coolant": st.get("cooling", 0)}}
        it["emission"] = {"em_max": 1200 + size * 100, "ir": 800}
    return it


def port(name, t, size, equipped, sub="", editable=True, kids=()):
    eq = next((p for p in PARTS if p[0] == equipped), None)
    return {"name": name, "type": t, "sub_type": sub, "sizes": {"min": size, "max": size}, "editable": editable,
            "compatible_types": [{"type": t, "sub_types": []}], "port_tags": [], "required_tags": [],
            "equipped_item": {"uuid": equipped, "name": eq[1] if eq else "", "type": t, "sub_type": sub} if eq else None,
            "ports": list(kids)}


def wiki_vehicle(uuid, name, maker, cls, full=False):
    v = {"uuid": uuid, "name": name, "game_name": f"{maker.split()[0]} {name}", "class_name": cls,
         "manufacturer": {"name": maker}, "version": "4.3.2-LIVE.10000000", "is_spaceship": True, "size_class": 2,
         "agility": {"pitch": 70, "yaw": 60}, "port_tags": [],
         "power": {"used_segments_grouped": {"weapons": 6, "shields": 4}},
         "cooling": {"used_segments_shields_grouped": {"weapons": 3, "shields": 3}},
         "cargo_grids": CARGO_GRIDS.get(cls, [])}
    if full:
        v["ports"] = [port("hardpoint_weapon_left", "WeaponGun", 3, "g-stock"),
                      port("hardpoint_weapon_right", "WeaponGun", 3, "g-stock"),
                      port("hardpoint_missile_rack", "MissileLauncher", 3, "r-stock", "MissileRack",
                           kids=wiki_item(next(p for p in PARTS if p[0] == "r-stock"))["ports"]),
                      port("hardpoint_shield_generator", "Shield", 1, "s-stock"),
                      port("hardpoint_power_plant", "PowerPlant", 1, "p-stock"),
                      port("hardpoint_cooler", "Cooler", 1, "c-stock"),
                      port("hardpoint_quantum_drive", "QuantumDrive", 1, "q-stock")]
    return v


def _cg(w, l, h, scu, box, mx):
    return {"width": w, "length": l, "height": h, "scu": scu, "max_scu_box": box, "external": False,
            "max_size": {"x": mx[0], "y": mx[1], "z": mx[2]}}


# Cargo grids as the real Wiki has them (4.x)
CARGO_GRIDS = {"DRAK_Cutlass_Black": [_cg(5, 6.25, 2.5, 40, 2, (2.5, 1.25, 1.25)), _cg(1.25, 3.75, 2.5, 6, 1, (1.25, 1.25, 1.25))],
               "CRUS_Starlifter_C2": [_cg(10, 18.75, 5, 480, 32, (10, 10, 2.5)), _cg(7.5, 11.25, 5, 216, 32, (7.5, 10, 2.5))]}

WIKI_SHIPS = [("v-gladius", "Gladius", "Aegis Dynamics", "AEGS_Gladius"),
              ("v-gladius-pir", "Gladius Pirate Edition", "Aegis Dynamics", "AEGS_Gladius_Pirate"),
              ("v-cutlass", "Cutlass Black", "Drake Interplanetary", "DRAK_Cutlass_Black"),
              ("v-buccaneer", "Buccaneer", "Drake Interplanetary", "DRAK_Buccaneer"),
              ("v-c2", "C2 Hercules Starlifter", "Crusader Industries", "CRUS_Starlifter_C2")]

BLUEPRINTS = [("bp-arden", "Arden-SL Helmet", "Armor", "Helmet", False, 240, [(None, 2, "Titanium Plate"), (0.4, None, "Carinite")]),
              ("bp-fs9", "FS-9 LMG", "Personal Weapon", "LMG", False, 600, [(1.2, None, "Titanium"), (0.5, None, "Laranite")]),
              ("bp-bracer", "Bracer Helmet Grey", "Armor", "Helmet", True, 120, [(0.2, None, "Titanium")]),
              ("bp-killshot", "Killshot Rifle", "Personal Weapon", "Rifle", False, 900, [(2, None, "Agricium")])]
MISSIONS = [  # uuid, title, giver, scope, systems, illegal, pay, pay_max, rank, rep, once, shared, debug, blueprints
    ("ms-1", "Eliminate [TARGET]", "Crusader Security", "Bounty Hunting", ["Stanton"], False, 32000, 0, "Junior", 2500, False, True, "BH_Stanton_CDS_VLRT", ["bp-arden", "bp-fs9"]),
    ("ms-2", "Senior Rank - Large Cargo Haul", "Covalex", "Hauling", [], False, 98000, 140000, "", 0, False, False, "Covalex_Stanton_Haul_L", []),
    ("ms-3", "Clear out the outpost", "Headhunters", "Mercenary", ["Pyro"], True, 54000, 0, "Trainee", 0, False, True, "HH_Pyro_RegionB_Clear", ["bp-killshot", "bp-fs9"]),
    ("ms-4", "Deliver medical supplies", "Covalex", "Delivery", ["Stanton"], False, 12500, 0, "Senior", 9000, False, False, "Covalex_Stanton_Deliver", []),
    ("ms-5", "Investigate the wreck", "Shubin Interstellar", "Investigation", ["Stanton"], False, 0, 0, "", 0, True, False, "Shubin_Stanton_Wreck", ["bp-arden"]),
]
# Wikelo's trades: (uuid, title, mission type, released, rep, [(reward uuid, name)], [(need, amount, scu)])
WIKELO = [
    ("wk-1", "Now make Polaris. Short Time Deal.", "Wikelo - Vehicles", True, 1000, [("wr-polaris", "RSI Polaris Wikelo Special")],
     [("Wikelo Favor", 50, None), ("Polaris Bit", 15, None), ("Arden-SL Helmet", 2, None)]),
    ("wk-2", "Want Polaris? Need something special.", "Wikelo - Other Items", True, 0, [("wr-bit", "Polaris Bit")],
     [("Quantainium", None, 24)]),
    ("wk-3", "Armor with horn and string", "Wikelo - Other Items", True, 25, [("wr-ana", "Ana Core Endro"), ("wr-ana2", "Ana Arms Endro")],
     [("Unobtainium Horn", 3, None)]),
    ("wk-4", "Not out yet", "Wikelo - Vehicles", False, 0, [("wr-x", "Secret Ship")], [("Wikelo Favor", 1, None)]),
]
WIKELO_TYPES = {"wr-bit": "Misc", "wr-ana": "Char_Armor_Torso", "wr-ana2": "Char_Armor_Arms"}

POOLS = {"ms-1": [{"drop_chance": 1, "items": ["bp-arden", "bp-fs9", "bp-x1", "bp-x2"]}],
         "ms-3": [{"drop_chance": 0.5, "items": ["bp-killshot"]}, {"drop_chance": 1, "items": ["bp-fs9", "bp-x3"]}],
         "ms-5": [{"drop_chance": 1, "items": ["bp-arden"]}]}

PACKS_WIKITEXT = """== Packages ==
{| class="wikitable"
|-
| [[Aegis Odin Pack|Odin Pack]]
| $1,200.00
|
* [[Odin]]
* [[Gladius]]
|-
| Fighter Duo
| $180
|
* [[Gladius]]
* [[Avenger Titan]]
|}
== Discontinued ==
{| class="wikitable"
|-
| Old Pack
| $50
|
* [[Gladius]]
|}
"""

LOOT = {"version": "4.3.2", "date": "2026-10-30",
        "places": [{"name": "Shubin Mining Facility SMO-10", "where": "Lyria", "sys": "Stanton", "sites": 1},
                   {"name": "Ruin Station", "where": "Pyro V", "sys": "Pyro", "sites": 1},
                   {"name": "Derelict settlement", "where": "", "sys": "", "sites": 6}],
        "labels": ["Weapon crate", "Armor locker", "Small box"],
        "items": {"Arden-SL Helmet": {"n": 2, "rows": [[0, 4, 0.52, 0.17, [1]], [2, 9, 0.21, 0.04, [2]]]},
                  "FS-9 LMG": {"n": 2, "rows": [[1, 6, 0.33, 0.08, [0]], [0, 2, 0.12, 0.06, [0]]]},
                  "Carinite": {"n": 1, "rows": [[0, 3, 0.4, 0.15, [2]]]}}}


def _page(rows, url, size=200):
    m = re.search(r"page(?:%5B|\[)number(?:%5D|\])=(\d+)", url)
    n = int(m.group(1)) if m else 1
    last = max(1, -(-len(rows) // size))
    return {"data": rows[(n - 1) * size: n * size], "meta": {"last_page": last}}


# RSI's Ship Matrix (the fleet's flight-ready check)
MATRIX = [("Hammerhead", "Aegis Dynamics", "flight-ready"), ("Polaris", "Roberts Space Industries", "flight-ready"),
          ("Odin", "Aegis Dynamics", "in-concept"), ("Starfarer Mk II", "MISC", "in-concept")]


def rsi(u, path, req):
    if path.endswith("/ship-matrix/index"):
        return {"data": [{"name": n, "manufacturer": {"name": mk, "code": mk[:4].upper()}, "production_status": st,
                          "production_note": "Hull concept complete" if st == "in-concept" else "None", "type": "combat",
                          "focus": "Gunship", "size": "large", "url": f"/pledge/ships/{n.lower()}",
                          "description": f"The {n}, a test ship.", "length": "120", "beam": "60", "height": "20",
                          "mass": "250000", "min_crew": "4", "max_crew": "9", "cargocapacity": "300",
                          "time_modified.unfiltered": "2026-11-01 10:00:00"} for n, mk, st in MATRIX]}
    raise ValueError(f"fake RSI has no {path}")


REPORTS = []         # what's been sent to the pretend UEX: (method, path, body)


def uex_reports(path, req):
    """UEX's data_submit and the rest: takes the keys "good-token" and "good-secret"."""
    head = {k.lower(): v for k, v in req.header_items()}
    body = json.loads(req.data) if req.data else None
    REPORTS.append((req.get_method(), path, body))
    if head.get("secret-key") not in ("good-secret", "no-runner"):
        return {"status": "invalid_secret_key"}
    if path.endswith("/user/"):
        return {"status": "ok", "data": {"username": "x", "is_datarunner": int(head["secret-key"] == "good-secret"), "is_datarunner_banned": 0}}
    if head.get("authorization") != "Bearer good-token":
        return {"status": "not_allowed", "http_code": 403, "message": "Sorry."}
    if path.endswith("/data_submit"):
        if not body.get("screenshot"):
            return {"status": "screenshot_required"}
        return {"status": "ok", "data": {"ids_reports": ["77" if body["is_production"] else "0"], "date_added": body["date_added"]}}
    if "/data_info/id/" in path:
        return {"status": "ok", "data": [{"id": 77, "is_owner": 0, "status": "declined", "date_added": 1}, {"id": 77, "is_owner": 1, "status": "pending", "date_added": 2}]}
    return {"status": "ok", "data": []}


def respond(url, req=None):
    if "exec.xyxyll.com" in url:        # the Executive Hangar timer: an opening 100 minutes ago
        opened = time.strftime("%Y-%m-%dT%H:%M:%S.000+00:00", time.gmtime(time.time() - 6000))
        return f"const CYCLE_DRIFT_MS = 279;\nconst INITIAL_OPEN_TIME = new Date('{opened}');"
    u = urllib.parse.unquote(url)
    path = urllib.parse.urlparse(u).path
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
    if "uexcorp.uk" in u:          # reports to UEX (uex_report.py)
        return uex_reports(path, req)
    if "uexcorp.space" in u:
        ep = path.rsplit("/", 1)[-1]
        if ep == "terminals":
            return {"data": [{"id": i, "name": n, "displayname": n, "type": typ, "is_available_live": 1,
                              "star_system_name": s, "planet_name": pl, "moon_name": mo, "space_station_name": st if "Port" in st or "Harbor" in st or "Station" in st else "",
                              "city_name": st if st in ("Area18", "Lorville") else "", "id_orbit": orb, "is_auto_load": int(al),
                              "has_freight_elevator": 1, "has_loading_dock": 0, "has_docking_port": 0, "max_container_size": 32}
                             for i, n, s, pl, mo, st, orb, al, typ in TERMINALS]}
        if ep == "commodities":
            return {"data": [{"id": i, "name": n, "code": n[:4].upper(), "kind": "Metal", "is_available_live": 1,
                              "is_illegal": int(il), "is_volatile_qt": int(vo), "id_parent": PARENT.get(i, 0),
                              "is_raw": int(i in RAW), "is_refined": int(i in REFINED), "is_mineral": int(i in RAW | REFINED),
                              "ids_moons": "1" if i in (21, 2) else "", "ids_planets": "", "ids_poi": "2" if i == 21 else ""}
                             for i, n, il, vo in COMMODITIES]}
        if ep in ("moons", "planets", "poi"):
            return {"data": {"moons": [{"id": 1, "name": "Aberdeen"}], "planets": [{"id": 1, "name": "Hurston"}],
                             "poi": [{"id": 2, "name": "Shubin SCD-1"}]}[ep]}
        if ep == "vehicles":
            return {"data": [dict({"id": i, "name": n, "name_full": f"{mk.split()[0]} {n}", "slug": sl, "company_name": mk,
                                   "scu": scu, "crew": crew, "pad_type": pad, "is_concept": int(con),
                                   "container_sizes": boxes, "ids_vehicles_loaners": lo, "is_ground_vehicle": 0},
                                  **{r: 1 for r in roles})
                             for i, n, mk, scu, crew, pad, con, roles, sl, boxes, lo in VEHICLES]}
        if ep == "vehicles_prices":
            return {"data": [{"id_vehicle": k, "price": p, "price_warbond": w, "currency": "USD", "on_sale": int(s),
                              "on_sale_warbond": int(bool(w))} for k, (p, w, s) in PLEDGE.items()]}
        if ep == "vehicles_purchases_prices_all":
            return {"data": [{"id_vehicle": v, "vehicle_name": n, "id_terminal": t, "price_buy": p, "date_modified": NOW - d * DAY}
                             for v, n, t, p, d in [(101, "Cutlass Black", 8, 1385000, 2), (101, "Cutlass Black", 9, 1420000, 70),
                                                   (105, "Gladius", 8, 1130000, 5), (109, "Avenger Titan", 9, 790000, 1),
                                                   (103, "Vulture", 9, 2180000, 3)]]}
        if ep == "vehicles_rentals_prices_all":
            return {"data": [{"id_vehicle": v, "vehicle_name": n, "id_terminal": t, "price_rent": p, "date_modified": NOW - DAY}
                             for v, n, t, p in [(101, "Cutlass Black", 8, 48000), (105, "Gladius", 8, 39000), (103, "Vulture", 9, 76000)]]}
        if ep == "commodities_prices_all":
            rows = []
            for cid, buys, sells in [(1, {1: 25.1, 4: 24.0}, {2: 27.9, 3: 28.4, 5: 31.0}), (2, {4: 27.0}, {1: 31.2, 3: 30.1}),
                                     (3, {2: 17.5}, {3: 19.9, 1: 19.2}), (4, {5: 3600}, {2: 4200}),
                                     (5, {4: 80}, {1: 92, 2: 96}), (30, {2: 8.2, 3: 8.0}, {1: 9.7}), (20, {2: 22}, {}), (19, {}, {1: 13000, 3: 12500})]:
                for t, p in buys.items():
                    rows.append({"id_commodity": cid, "id_terminal": t, "price_buy": p, "price_sell": 0, "scu_buy": 2400,
                                 "scu_sell": 0, "date_modified": NOW - (t % 3) * DAY})
                for t, p in sells.items():
                    rows.append({"id_commodity": cid, "id_terminal": t, "price_buy": 0, "price_sell": p, "scu_buy": 0,
                                 "scu_sell": 300 if t == 3 else 5000, "date_modified": NOW - (t % 4) * DAY})
            return {"data": rows}
        if ep == "commodities_raw_prices_all":
            return {"data": [{"id_commodity": c, "id_terminal": t, "price_sell": p, "price_buy": 0,
                              "date_modified": NOW - DAY} for c, t, p in [(21, 4, 6.5), (31, 4, 2.1), (22, 4, 30), (23, 4, 9000)]]}
        if ep == "refineries_yields":
            return {"data": [{"id_commodity": c, "id_terminal": t, "value": v, "terminal_name": n, "star_system_name": s,
                              "date_modified": NOW - 2 * DAY}
                             for c, t, v, n, s in [(22, 1, 5, "Admin - Port Tressler", "Stanton"),
                                                   (22, 5, -3, "Ruin Station Trade", "Pyro"),
                                                   (31, 3, 9, "Admin - Everus Harbor", "Stanton"),
                                                   (31, 1, 9, "Admin - Port Tressler", "Stanton"),
                                                   (183, 1, 4, "Admin - Port Tressler", "Stanton"),
                                                   (183, 5, 8, "Ruin Station Trade", "Pyro")]]}
        if ep == "commodities_routes":
            return {"data": [{"id_orbit_origin": a, "id_orbit_destination": b, "distance": d}
                             for a, b, d in [(10, 20, 41.3), (10, 30, 33.9), (20, 30, 29.7), (30, 31, 0.6), (10, 31, 34.1),
                                             (20, 31, 30.0), (40, 10, None)]]}
        if ep == "commodities_prices":
            cid = int(q["id_commodity"][0])
            return {"data": [{"terminal_name": n, "id_terminal": t, "star_system_name": s, "moon_name": m,
                              "price_sell": p * (1 if cid == 63 else 1.4), "scu_sell": 4000, "date_modified": NOW - d * DAY}
                             for n, t, s, m, p, d in [("Admin - Port Tressler", 201, "Stanton", "", 182, 1),
                                                      ("TDD - Area18", 202, "Stanton", "", 175, 40),
                                                      ("Ruin Station Trade", 203, "Pyro", "", 210, 3)]]}
        if ep == "items_prices_all":
            rows = []
            for p in PARTS:
                for t, price in ITEM_SHOP.get(p[0], []):
                    rows.append({"item_uuid": p[0], "item_name": p[1], "id_item": 900 + PARTS.index(p), "id_category": p[8],
                                 "id_terminal": t, "terminal_name": next(x[1] for x in TERMINALS if x[0] == t),
                                 "price_buy": price, "price_sell": 0, "date_modified": NOW - DAY * (2 if t == 7 else 80)})
            for i, n, cat, shops in GEAR:
                for t, b, s in shops:
                    rows.append({"item_uuid": f"gear-{i}", "item_name": n, "id_item": i, "id_category": cat, "id_terminal": t,
                                 "terminal_name": "", "price_buy": b, "price_sell": s, "date_modified": NOW - 3 * DAY})
            return {"data": rows}
        if ep == "categories":
            return {"data": CATEGORIES}
        if ep == "star_systems":
            return {"data": SYSTEMS}
        if ep == "marketplace_listings":
            op = (q.get("operation") or [""])[0]
            rows = [
                dict(id=1, type="item", operation="sell", title="Arden-SL Helmet", id_item=501, id_category=25, price="8500",
                     user_username="Starfarer", in_stock=3, date_added=NOW - 3600, slug="arden-sl-helmet-1", unit="unit"),
                dict(id=2, type="item", operation="buy", title="WTB Arden-SL Helmet x5", id_item=501, id_category=25,
                     price="15000", user_username="Kilo", in_stock=5, date_added=NOW - 7200, slug="wtb-arden-2", unit="unit"),
                dict(id=3, type="item", operation="buy", title="Carinite", id_item=0, id_category=27, price="900",
                     user_username="Ore_Baron", in_stock=200, date_added=NOW - 2 * DAY, slug="carinite-3", unit="SCU",
                     quality=750),
                dict(id=4, type="item", operation="buy", title="FS-9 LMG", id_item=502, id_category=26, price="9000",
                     user_username="Gunny", in_stock=2, date_added=NOW - 5000, slug="fs9-4", unit="unit"),
                dict(id=5, type="item", operation="buy", title="Killshot Rifle", id_item=0, id_category=26,
                     price="48000", user_username="Sniper", in_stock=1, date_added=NOW - 9000, slug="killshot-5", unit="unit",
                     source="crafted", quality=800),
                dict(id=6, type="item", operation="buy", title="WTS Bracer Helmet Grey", id_item=0, id_category=25,
                     price="999999999999", user_username="Troll", in_stock=1, date_added=NOW - 400, slug="troll-6", unit="unit"),
            ]
            for r in rows:
                r.setdefault("currency", "UEC")
                r.setdefault("location", "Area18")
                r.setdefault("id_star_system", 68)
                r.setdefault("description", "Meet at the hangar")
            return {"data": [r for r in rows if not op or r["operation"] == op]}
        raise ValueError(f"fake UEX has no {ep}")
    if "robertsspaceindustries.com" in u:
        return rsi(u, path, req)
    if "sc-trade.tools" in u:
        return {"content": [], "page": {"totalPages": 1}}
    if "celd.space" in u:
        return strata(path, req)
    if "star-citizen.wiki" in u:
        if re.search(r"/vehicles/[\w-]+$", path):
            vid = path.rsplit("/", 1)[-1]
            s = next(s for s in WIKI_SHIPS if s[0] == vid)
            return {"data": wiki_vehicle(*s, full=True)}
        if path.endswith("/vehicles"):
            return _page([wiki_vehicle(*s) for s in WIKI_SHIPS], u, 50)
        if re.search(r"/items/[\w-]+$", path):
            if path.rsplit("/", 1)[-1] in WIKELO_TYPES:
                return {"data": {"type": WIKELO_TYPES[path.rsplit("/", 1)[-1]]}}
            raise ValueError("not on the fake wiki")
        if path.endswith("/items"):
            if "is_lootable" in u:
                return _page([{"name": "Arden-SL Helmet", "rarity": "Rare"}, {"name": "FS-9 LMG", "rarity": ""},
                              {"name": "Medpen", "rarity": "Common"}], u)
            t = re.search(r"filter\[type\]=(\w+)", u).group(1)
            return _page([wiki_item(p) for p in PARTS if p[2] == t], u)
        if path.endswith("/blueprints"):
            return _page([{"uuid": u_, "output_name": n, "output": {"type_label": t, "sub_type": st},
                           "is_available_by_default": d, "craft_time_seconds": tm, "game_version": "4.3.2",
                           "ingredients": [{"quantity_scu": a, "quantity": b, "name": nm} for a, b, nm in ing],
                           "dismantle_returns": [{"quantity_scu": a / 2, "name": nm} for a, b, nm in ing if a]}
                          for u_, n, t, st, d, tm, ing in BLUEPRINTS], u)
        if re.search(r"/missions/wk-\d+$", path):
            w = next(w for w in WIKELO if w[0] == path.rsplit("/", 1)[-1])
            return {"data": {"mission_type": w[2], "reward_items": [{"name": n, "uuid": ru, "amount": 1} for ru, n in w[5]],
                             "reputation_amount": w[4] or None, "once_only": False, "game_version": "4.3.2-LIVE.10000000",
                             "description": "Wikelo make for you. Bring things.",
                             "hauling_orders": [{"name": n, "max_amount": a, "max_scu": sc} for n, a, sc in w[6]]}}
        if path.endswith("/missions") and "mission_giver" in u:
            return _page([{"uuid": w[0], "title": w[1], "mission_giver": "Wikelo", "released": w[3], "not_for_release": not w[3],
                           "hauling_summary": [{"name": n, "max_amount": a} for n, a, _ in w[6]]} for w in WIKELO], u)
        if re.search(r"/missions/[\w-]+$", path):
            mid = path.rsplit("/", 1)[-1]
            return {"data": {"blueprints": [{"drop_chance": p["drop_chance"],
                                             "items": [{"blueprint_link": f"https://api.star-citizen.wiki/api/v2/blueprints/{i}"}
                                                       for i in p["items"]]} for p in POOLS.get(mid, [])]}}
        if path.endswith("/missions"):
            out = []
            for (uid, t, g, sc, sy, il, pay, pmax, rank, rep, once, sh, dbg, bps) in MISSIONS:
                if "has_blueprints" in u and not bps:
                    continue
                out.append({"uuid": uid, "title": t, "mission_giver": g, "reward_scope": sc, "star_systems": sy,
                            "illegal": il, "reward_min": pay, "reward_max": pmax, "reward_currency": "UEC",
                            "min_standing_name": rank, "min_standing": {"min_reputation": rep}, "once_only": once,
                            "shareable": sh, "debug_name": dbg, "released": True, "faction": {"name": g},
                            "description": "Head out and get it done.\\nWatch for <EM4>hostiles</EM4>.",
                            "has_combat": sc in ("Bounty Hunting", "Mercenary"), "cooldown_seconds": 900 if once else 0,
                            "time_to_complete_minutes": 30, "hauling_summary": [{"name": "Medical Supplies"}] if "Haul" in t else [],
                            "blueprints": [{"link": f"https://api.star-citizen.wiki/api/v2/blueprints/{b}"} for b in bps]})
            return _page(out, u)
        raise ValueError(f"fake wiki has no {path}")
    if "api.github.com" in u:
        return {"tag_name": "v9.9.9", "body": "## New\n\n- **A made-up version** with\n  a wrapped line.\n", "assets": []}
    if "fleetyards.net" in u:
        # The Hammerhead comes with a Gladius (made up); every other ship with nothing
        if path.endswith("/snub-crafts"):
            return ([{"name": "Gladius", "manufacturer": {"name": "Aegis Dynamics"}}]
                    if path.endswith("/aegs-hammerhead/snub-crafts") else [])
        if path.endswith("/models"):
            name = (q.get("q[nameCont]") or [""])[0]
            return {"items": [{"slug": "aegs-hammerhead", "name": "Hammerhead"}] if name == "Hammerhead" else []}
        raise ValueError(f"fake Fleetyards has no {path}")
    if "starcitizen.tools" in u:
        return {"parse": {"wikitext": {"*": PACKS_WIKITEXT}}}
    raise ValueError(f"fake API: no {url}")


class _Resp(io.BytesIO):
    pass


def fake_urlopen(req, timeout=None):
    url = req.full_url if isinstance(req, urllib.request.Request) else req
    if "127.0.0.1" in url or "localhost" in url:
        return _real(req, timeout=timeout)
    d = respond(url, req)
    return _Resp(d.encode() if isinstance(d, str) else json.dumps(d).encode())


_real = urllib.request.urlopen


def install():
    urllib.request.urlopen = fake_urlopen
    import lootplaces
    lootplaces.fetch = lambda channel="LIVE": LOOT
