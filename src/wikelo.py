"""Wikelo's trades: every contract Wikelo offers at his Emporium, what it gives and what it asks
for, from the Star Citizen Wiki API (missions with Wikelo as the giver, from the game files).

The Wiki's list gives each contract's hand-in list with amounts; its own page gives the reward
and what kind of contract it is ("Wikelo - Vehicles"). Armour, weapons and the rest are told apart
by the reward item's type. The game files don't say which reputation rank a contract needs (the
Wiki leaves it empty), so that isn't shown. Kept in the cache for a few days."""

import re
import urllib.error

from crafting import WIKI, _get, _pages, description, title
from itemfinder import _cached

MAX_AGE = 3 * 24 * 3600
KINDS = ["Ships & vehicles", "Armour", "Weapons", "Other"]


def _kind(mission_type, reward_types, names):
    if "vehicle" in (mission_type or "").lower():
        return "Ships & vehicles"
    if any(t.startswith("Char_Armor") or t.startswith("Armor") for t in reward_types):
        return "Armour"
    if any(t.startswith("WeaponPersonal") for t in reward_types):
        return "Weapons"
    if not reward_types and any(re.search(r"\b(core|arms|legs|helmet|backpack)\b", n, re.I) for n in names):
        return "Armour"
    return "Other"


def _need(h):
    amount = h.get("max_amount") or h.get("min_amount")
    scu = h.get("max_scu") or h.get("min_scu")
    return {"name": h.get("name") or "?", "amount": amount or (None if scu else 1), "scu": scu}


def fetch(progress=None):
    ms = [m for m in _pages("missions?filter%5Bmission_giver%5D=Wikelo", progress, "Wikelo's contracts")
          if m.get("released") and not m.get("not_for_release") and "UNINITIALIZED" not in (m.get("title") or "")]
    types = {}
    out = []
    for i, m in enumerate(ms):
        if progress:
            progress(f"Downloading Wikelo's contracts from the Star Citizen Wiki ({i + 1}/{len(ms)})")
        try:
            full = _get(f"{WIKI}/missions/{m['uuid']}")["data"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise                   # the Wiki is having trouble: _cached keeps the last full list
            full = {}
        rewards = full.get("reward_items") or []
        if not rewards:
            continue                    # the intro ("Wikelo Arrive to System") gives nothing
        for r in rewards:
            u = r.get("uuid")
            if u and u not in types:
                try:
                    types[u] = _get(f"{WIKI}/items/{u}")["data"].get("type") or ""
                except Exception:
                    types[u] = ""       # ships aren't in the Wiki's item list
        needs = [_need(h) for h in (full.get("hauling_orders") or m.get("hauling_summary") or [])]
        out.append({"uuid": m["uuid"], "title": title(m), "description": description(full or m),
                    "type": (full.get("mission_type") or "").replace("Wikelo - ", ""),
                    "kind": _kind(full.get("mission_type"), [types.get(r.get("uuid"), "") for r in rewards],
                                  [r.get("name") or "" for r in rewards]),
                    "rewards": [{"name": r.get("name") or "?", "amount": r.get("amount") or 1} for r in rewards],
                    "needs": needs, "rep": full.get("reputation_amount") or 0,
                    "once": bool(full.get("once_only") if full else m.get("once_only")),
                    "version": full.get("game_version") or m.get("game_version") or ""})
    return out


def load(force=False, progress=None):
    return _cached("wikelo.json", MAX_AGE, lambda: fetch(progress), force, progress, "Wikelo's contracts")
