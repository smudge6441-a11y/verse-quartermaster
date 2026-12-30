"""What you're wearing and carrying, for the data screen's On foot page.

Game.log says it: a line for each thing as it's attached to you, with the game's name for it and the port it went on
(sclog.GameState.gear keeps them). The names people know, and what the armour stands up to, come from the Star Citizen
Wiki's API, one request for each thing, kept in ~/.cache/sc-planner/gear.json. Until one has arrived, the game's name is
made readable instead."""
import os
import re
import threading
import time

from crafting import CACHE, WIKI, _get, _read, _write

FILE = os.path.join(CACHE, "gear.json")
AGAIN = 6 * 3600            # s before asking again for one the Wiki didn't give
PIECES = {"Armor_Helmet": "helmet", "Armor_Torso": "torso", "Armor_Arms": "arms", "Armor_Legs": "legs", "backpack": "backpack"}
SUIT = "Armor_Undersuit"
HANDS = ("weapon_attach_hand_right", "weapon_attach_hand_left")
SLOTS = (("wep_stocked_3", "1"), ("wep_stocked_2", "2"), ("wep_sidearm", "Side"), ("utility_attach_1", "Tool"))

_lock = threading.Lock()
_known = None               # class -> {"name", "kind", "temp", "less", "scu"} or {"tried": when}
_asked = set()


def facts(item):
    """What the page needs from the Wiki's entry for an item."""
    said = {d.get("name"): d.get("value") or "" for d in item.get("description_data") or [] if isinstance(d, dict)}
    out = {"name": item.get("name") or "", "kind": item.get("sub_type_label") or "", "maker": (item.get("manufacturer") or {}).get("name") or ""}
    if m := re.search(r"(-?\d+)\s*/\s*(-?\d+)", said.get("Temp. Rating", "")):
        out["temp"] = [int(m.group(1)), int(m.group(2))]
    if m := re.search(r"(\d+)\s*%", said.get("Damage Reduction", "")):
        out["less"] = int(m.group(1))
    if m := re.search(r"([\d.]+)\s*(K?)\s*[µu]SCU", said.get("Carrying Capacity", "")):
        out["scu"] = float(m.group(1)) * (1000 if m.group(2) else 1) / 1e6
    return out


def plain(cls):
    """A readable name from the game's own: volt_rifle_energy_01 -> "Volt rifle energy"."""
    words = [w for w in cls.split("_") if w and not re.fullmatch(r"\d+|tint\d+|msn|rwd\d+", w)]
    if len(words) > 2 and len(words[0]) <= 4:      # the maker's code
        words = words[1:]
    return " ".join(words).capitalize() or cls


def _fetch(todo):
    for cls in todo:
        try:
            got = facts(_get(f"{WIKI}/items/{cls}", timeout=30)["data"])
        except Exception:       # not in the Wiki, or offline: tried again later
            got = {"tried": time.time()}
        with _lock:
            _known[cls] = got
    with _lock:
        _asked.difference_update(todo)
        _write(FILE, {"items": {k: v for k, v in _known.items() if v.get("name")}})


def look_up(classes):
    """{class: its facts} for the ones known now; the rest are fetched in the background."""
    global _known
    with _lock:
        if _known is None:
            _known = dict((_read(FILE) or {}).get("items") or {})
        todo = [c for c in classes if re.fullmatch(r"[A-Za-z0-9_]+", c) and c not in _asked
                and not (_known.get(c) or {}).get("name") and time.time() - (_known.get(c) or {}).get("tried", 0) > AGAIN]
        _asked.update(todo)
        out = {c: _known.get(c) or {} for c in classes}
    if todo:
        threading.Thread(target=_fetch, args=(todo,), daemon=True, name="gear").start()
    return out


def gun_of(cls):
    """The gun a magazine is for, as far as the names tell: volt_rifle_energy_01_mag -> volt_rifle_energy_01."""
    return re.sub(r"_mag(_.*)?$", "", cls)


def worn(items):
    """What's on you, from {item id: (class, port)}: {"pieces": {piece: facts}, "suit": facts, "guns": [(slot, name, mags)],
    "mags", "grenades", "pens", "temp": (low, high) or None, "less": % or None, "set": name, "kind"}, or None if the log hasn't said."""
    if not items:
        return None
    by_port = {port: cls for cls, port in items.values()}
    show = [c for p, c in by_port.items() if p in PIECES or p == SUIT or p in HANDS or p in dict(SLOTS)]
    known = look_up(show)

    def about(cls):
        f = known.get(cls) or {}
        return f | {"name": f.get("name") or plain(cls), "class": cls}
    pieces = {PIECES[p]: about(c) for p, c in by_port.items() if p in PIECES}
    suit = about(by_port[SUIT]) if SUIT in by_port else None
    mags = [c for c, p in items.values() if re.fullmatch(r"magazine_attach_\d+", p)]
    guns = [(slot, about(by_port[p])["name"], sum(by_port[p].startswith(gun_of(m)) for m in mags)) for p, slot in (*((h, "Hand") for h in HANDS), *SLOTS) if p in by_port]
    core = pieces.get("torso") or suit or {}
    names = [p["name"] for k, p in pieces.items() if k != "helmet"] or [p["name"] for p in pieces.values()]
    wear = {p: d["class"] for p, d in pieces.items()} | ({"undersuit": suit["class"]} if suit else {})
    return {"wear": wear, "pieces": pieces, "suit": suit, "guns": guns, "mags": len(mags),
            "grenades": sum(p.startswith("grenade_attach") for _, p in items.values()), "pens": sum(p.startswith("medPen_attach") for _, p in items.values()),
            "temp": core.get("temp"), "less": core.get("less"), "kind": (pieces.get("torso") or {}).get("kind") or "", "set": set_name(names) or (suit or {}).get("name", ""),
            "scu": sum(p.get("scu") or 0 for p in (*pieces.values(), suit or {}))}


PART_WORDS = {"helmet", "core", "arms", "legs", "backpack", "torso", "undersuit"}


def set_name(names):
    """The name the pieces share: Palatino Core Derivation, Palatino Legs Derivation -> Palatino Derivation. "Mixed armour" if none."""
    if not names:
        return ""
    words = [[w for w in n.split() if w.lower() not in PART_WORDS] for n in names]
    same = [w for w in words[0] if all(w in other for other in words[1:])]
    return " ".join(same) or "Mixed armour"
