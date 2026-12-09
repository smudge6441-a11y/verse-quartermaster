"""Ship loadout calculator: a ship's hardpoints with what's fitted in each, the parts that fit each
one, and what a build adds up to (DPS, missiles, shields, power, cooling, signature, quantum speed,
cost) next to the stock ship. Ships and parts come from the Star Citizen Wiki API (from the game
files, as Erkul's are), shop prices from UEX (loadout_data.py).

A build is the ship's stock loadout plus changes: {hardpoint path: item uuid, or "" for empty}.
A path is the port names from the ship down ("hardpoint_weapon_left/hardpoint_class_2"). A part
swapped in brings its own ports (a gimbal brings its gun port), so changes under a swapped part
are dropped when that part changes again."""

from dataclasses import dataclass, field

PILOT_MOUNTS = ("GunTurret", "BallTurret", "CanardTurret")      # gimbals, chin/ball and nose turrets
CREW_TURRETS = ("MannedTurret", "RemoteTurret", "TopTurret", "PDCTurret")
COMPONENTS = {"Shield": "Shields", "PowerPlant": "Power plants", "Cooler": "Coolers",
              "QuantumDrive": "Quantum drive", "Radar": "Radar"}
GROUPS = ["Pilot weapons", "Turrets", "Point defence", "Missiles"] + list(COMPONENTS.values())
EMPTY, STOCK = "__empty__", "__stock__"


def tidy(name):
    n = name.lower().replace("pdc", "PDC")
    for junk in ("hardpoint_", "hardpoint", "$slot_", "_attach"):
        n = n.replace(junk, " ")
    n = " ".join(n.replace("_", " ").split())
    return (n[:1].upper() + n[1:]) or name


def counted(names):
    out = {}
    for n in names:
        out[n] = out.get(n, 0) + 1
    return [f"{c}× {n}" if c > 1 else n for n, c in out.items()]


@dataclass
class Node:
    path: str
    label: str
    kind: str                   # gun (a gun or a pilot mount), rack, missiles, comp, turret, pdc
    group: str
    port: dict | None
    item: dict | None           # fitted now
    stock: dict | None          # fitted on the stock ship (None under a part you swapped in)
    editable: bool
    changed: bool               # differs from stock here or above
    kids: list = field(default_factory=list)
    ports: list = field(default_factory=list)       # missiles: [(path, port, item)] of the rack's missile ports

    @property
    def size(self):
        p = self.port or (self.ports[0][1] if self.ports else None)
        return p["max"] if p else 0


class Build:
    def __init__(self, data, ship, changes=None):
        self.d, self.ship = data, ship
        self.ch = dict(changes or {})
        self._tags = None
        self.nodes = self._walk(ship["ports"], "", False, "Pilot weapons")

    # ---------------------------------------------------------- fitting

    def item(self, uuid):
        return self.d.items.get(uuid) if uuid else None

    def stand_in(self, port):
        """The fitted part the Wiki's item lists don't have (a turret housing, a built-in rack)."""
        if not port["equipped"]:
            return None
        return self.item(port["equipped"]) or {"uuid": port["equipped"], "name": port["equipped_name"] or "?",
                                               "type": port["equipped_type"] or "", "sub_type": port["equipped_sub_type"] or "",
                                               "size": port["max"], "stats": {}, "ports": [], "grade": "", "class": ""}

    def current(self, port, path, under_change):
        """(fitted item, its ports, changed here or above)."""
        if path in self.ch:
            it = self.item(self.ch[path])
            return it, (it or {}).get("ports") or [], True
        it = self.stand_in(port)
        # Under a swapped-in part, its ports come with that part's default fittings
        return it, port["ports"], under_change

    def ship_tags(self):
        """Tags the ship satisfies. The Wiki's ship-level tags are incomplete, so also accept the
        ports' tags and the tags its stock parts need."""
        if self._tags is None:
            tags = set(self.ship["port_tags"])

            def walk(ports):
                for p in ports:
                    tags.update(p["port_tags"])
                    it = self.item(p["equipped"])
                    if it:
                        tags.update(it["required_tags"])
                    walk(p["ports"])
            walk(self.ship["ports"])
            self._tags = tags
            self._cls = set(self.ship["class_name"].lower().split("_"))
        return self._tags

    def fits(self, port, item):
        types = [t for t, _ in port["compat"]] + [port["type"]]
        if item["type"] not in types:
            return False
        subs = [s for s in next((s for t, s in port["compat"] if t == item["type"]), []) if not s.startswith("$")]
        if subs and item["sub_type"] not in subs and item["sub_type"] not in ("", "UNDEFINED"):
            return False
        if not (port["min"] <= item["size"] <= max(port["max"], port["min"])):
            return False
        tags = self.ship_tags()
        return all(t in port["port_tags"] or t in port["required_tags"] or t in tags
                   or set(t.lower().split("_")) <= self._cls for t in item["required_tags"])

    # ---------------------------------------------------------- the ship's hardpoints

    @staticmethod
    def pilot_mount(port, item):
        subs = {port["sub_type"], port["equipped_sub_type"], (item or {}).get("sub_type")}
        takes = any(t == "Turret" and set(s) & set(PILOT_MOUNTS) for t, s in port["compat"])
        return (port["type"] == "Turret" and bool(subs & set(PILOT_MOUNTS))) or takes

    @staticmethod
    def crew_turret(port):
        names = " ".join(filter(None, [port["equipped_name"], port["name"]])).lower()
        return (port["type"] == "TurretBase" or port["sub_type"] in CREW_TURRETS
                or port["equipped_sub_type"] in CREW_TURRETS or "remote turret" in names or "manned turret" in names)

    def _walk(self, ports, prefix, under_change, gun_group, label_prefix=""):
        out = []
        for p in ports:
            path = f"{prefix}/{p['name']}" if prefix else p["name"]
            it, kids_ports, changed = self.current(p, path, under_change)
            stock = None if under_change else self.stand_in(p)
            label = label_prefix + tidy(p["name"])
            t = p["type"] or (it or {}).get("type", "")
            if "PDCTurret" in (p["sub_type"], p["equipped_sub_type"]):
                guns = self._walk(kids_ports, path, changed, "Point defence", "")
                out.append(Node(path, label, "pdc", "Point defence", p, it, stock, False, changed,
                                kids=[g for g in guns if g.kind == "gun"]))
                continue
            if self.crew_turret(p):
                kids = self._walk(kids_ports, path, changed, "Turrets", "")
                if kids:
                    out.append(Node(path, label, "turret", "Turrets", p, it, stock, False, changed, kids=kids))
                continue
            gun_here = t == "WeaponGun" or (it or {}).get("type") == "WeaponGun"
            if gun_here or self.pilot_mount(p, it):
                takes_gun = "WeaponGun" in [c for c, _ in p["compat"]] or p["type"] == "WeaponGun"
                editable = p["editable"] or (self.pilot_mount(p, it) and takes_gun)
                kids = [n for n in self._walk(kids_ports, path, changed, gun_group) if n.kind == "gun"]
                out.append(Node(path, label, "gun", gun_group, p, it, stock, editable, changed, kids=kids))
                continue
            if t == "Turret":
                out += self._walk(kids_ports, path, changed, gun_group, label_prefix)
                continue
            if t == "MissileLauncher":
                ms = []
                for c in kids_ports:
                    if c["type"] == "Missile":
                        cp = f"{path}/{c['name']}"
                        mi, _, _ = self.current(c, cp, changed)
                        ms.append((cp, c, mi))
                node = Node(path, label, "rack", "Missiles", p, it, stock, p["editable"], changed)
                if ms:
                    stock_ms = [] if changed else [self.stand_in(c) for _, c, _ in ms]
                    node.kids = [Node(path + "/*", "Missiles", "missiles", "Missiles", None, None,
                                      stock_ms[0] if stock_ms else None,
                                      any(c["editable"] for _, c, _ in ms) or p["editable"],
                                      changed or any(cp in self.ch for cp, _, _ in ms), ports=ms)]
                out.append(node)
                continue
            if t in COMPONENTS:
                out.append(Node(path, label, "comp", COMPONENTS[t], p, it, stock, p["editable"], changed))
                continue
            out += self._walk(kids_ports, path, changed, gun_group, label_prefix)
        return out

    def all_nodes(self):
        def walk(ns):
            for n in ns:
                yield n
                yield from walk(n.kids)
        return list(walk(self.nodes))

    def find(self, path):
        return next((n for n in self.all_nodes() if n.path == path), None)

    # ---------------------------------------------------------- changing parts

    def candidates(self, node):
        """Parts that fit a hardpoint, one of each (the Wiki has event copies of some)."""
        if node.kind == "missiles":
            port = node.ports[0][1]
            ok = lambda it: it["type"] == "Missile" and self.fits(port, it)
        elif node.kind == "rack":
            port = node.port
            ok = lambda it: it["type"] == "MissileLauncher" and it["sub_type"] == "MissileRack" and self.fits(port, it)
        elif node.kind == "gun":
            port = node.port
            subs = set(next((s for t, s in port["compat"] if t == "Turret"), None) or ["GunTurret"]) & set(PILOT_MOUNTS)
            ok = lambda it: ((it["type"] == "WeaponGun" and not it["stats"].get("rocket"))
                             or (it["type"] == "Turret" and it["sub_type"] in subs)) and self.fits(port, it)
        elif node.kind == "comp":
            port = node.port
            ok = lambda it: it["type"] == port["type"] and self.fits(port, it)
        else:
            return []
        best = {}
        for it in self.d.items.values():
            if not ok(it):
                continue
            k = (it["name"], it["type"], it["size"], it["grade"])
            have = best.get(k)
            if have is None or self._rank(it) < self._rank(have):
                best[k] = it
        return list(best.values())

    def _rank(self, it):
        return (0 if self.d.listings.get(it["uuid"]) else 1, len(it["class_name"]))

    def set(self, path, uuid):
        """Fit a part (uuid), EMPTY, or STOCK. Returns the new changes."""
        ch = dict(self.ch)
        node = self.find(path)
        if node is None or not node.editable:
            return ch
        if uuid not in (STOCK, EMPTY) and uuid not in {c["uuid"] for c in self.candidates(node)}:
            return ch                   # doesn't fit here
        paths = [cp for cp, _, _ in node.ports] if node.kind == "missiles" else [path]
        for p in paths:
            for k in [k for k in ch if k.startswith(p + "/")]:
                del ch[k]               # what was under the old part goes with it
            if uuid == STOCK:
                ch.pop(p, None)
            else:
                ch[p] = "" if uuid == EMPTY else uuid
        # A change back to what the stock ship has isn't a change
        stock = Build(self.d, self.ship)
        for p in paths:
            sn = stock.find(p) if p in ch else None
            if sn and sn.item and ch[p] == sn.item["uuid"]:
                del ch[p]
            elif p in ch and not ch[p] and sn and sn.item is None:
                del ch[p]
        if node.kind == "missiles":
            for cp, port, _ in node.ports:
                if cp in ch and port["equipped"] == ch[cp]:
                    del ch[cp]
        return ch

    # ---------------------------------------------------------- what it adds up to

    def fitted(self, node):
        """The parts on a hardpoint: missiles' each, a mount's own plus its guns."""
        if node.kind == "missiles":
            return [it for _, _, it in node.ports if it]
        return [node.item] if node.item else []

    def totals(self):
        t = {"dps": 0.0, "sustained": 0.0, "alpha": 0.0, "t_dps": 0.0, "t_alpha": 0.0, "missiles": 0, "m_damage": 0.0,
             "shield_hp": 0.0, "shield_regen": 0.0, "qt": 0.0, "power_gen": 0.0, "cool_gen": 0.0,
             "power_use": 0.0, "cool_use": 0.0, "em": 0.0, "ir": 0.0}
        comps = []
        for n in self.all_nodes():
            for it in self.fitted(n):
                s = it.get("stats") or {}
                if it["type"] == "WeaponGun":
                    if n.group == "Pilot weapons":
                        t["dps"] += s.get("dps", 0)
                        t["sustained"] += s.get("sustained", 0)
                        t["alpha"] += s.get("alpha", 0)
                    elif n.group == "Turrets":
                        t["t_dps"] += s.get("dps", 0)
                        t["t_alpha"] += s.get("alpha", 0)
                elif it["type"] == "Missile":
                    t["missiles"] += 1
                    t["m_damage"] += s.get("damage", 0)
                elif it["type"] in COMPONENTS:
                    comps.append(it)
        for it in comps:
            s = it.get("stats") or {}
            if it["type"] == "Shield":
                t["shield_hp"] += s.get("hp", 0)
                t["shield_regen"] += s.get("regen", 0)
            if it["type"] == "QuantumDrive":
                t["qt"] = max(t["qt"], s.get("speed", 0))
            if it["type"] == "PowerPlant":
                t["power_gen"] += s.get("power_gen") or s.get("power", 0)
            if it["type"] == "Cooler":
                t["cool_gen"] += s.get("cool_gen") or s.get("cooling", 0)
            if it["type"] != "QuantumDrive":          # off in combat
                t["em"] += s.get("em", 0)
                t["ir"] += s.get("ir", 0)
        # Combat power and coolant: the ship's own use by group, with shields, coolers and radar
        # counted from the parts fitted now
        pw, cl = self.ship.get("power_used") or {}, self.ship.get("cool_used") or {}
        swapped = ("Shield", "Cooler", "Radar")
        users = [it.get("stats") or {} for it in comps if it["type"] in swapped]
        t["power_use"] = (sum(v for k, v in pw.items() if k not in swapped + ("QuantumDrive",))
                          + sum((s.get("power_use") or [0, 0])[1] for s in users))
        t["cool_use"] = (sum(v for k, v in cl.items() if k not in swapped + ("PowerPlant", "QuantumDrive"))
                         + sum((s.get("cool_use") or [0, 0])[1] for s in users))
        t["has_power"] = bool(pw)
        return t

    def to_buy(self, listing):
        """[(item, cheapest listing or None)] for every part that isn't on the stock ship."""
        out = []
        for n in self.all_nodes():
            if not n.changed or n.kind in ("turret", "pdc"):
                continue
            if n.kind == "missiles":
                for cp, _, it in n.ports:
                    if it and (cp in self.ch or self._under_change(cp)):
                        out.append((it, listing(it)))
                continue
            if n.item and (n.path in self.ch or self._under_change(n.path)):
                out.append((n.item, listing(n.item)))
        return out

    def _under_change(self, path):
        return any(path.startswith(k + "/") for k in self.ch)
