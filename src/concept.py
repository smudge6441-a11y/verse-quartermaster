"""Concept ships, for Ship sales' Concept page: every ship RSI or UEX calls a concept, with what's
known about it.

Data: your game's test builds (gamefiles: a concept with files of its own in the PTU that LIVE doesn't
have is on its way). RSI's ship matrix (public, no sign-in): how far along each one is ("Hull concept complete"), its
description, focus, size, mass, crew and cargo, and its pledge page. UEX (via fleet.load): concepts the
matrix doesn't list (modules, vehicles), the pledge price and whether RSI sells it now. fleet.json: which
you own."""

import html
import json
import os
import re
import unicodedata
import urllib.request

import fleet
import gamefiles
import gamelog
import owned_blueprints
from itemfinder import STATIC_MAX_AGE, _cached

RSI = "https://robertsspaceindustries.com"
# Named in the game's files but only ever flown by NPCs (or not ships at all): left out
NPC_ONLY = ("vanduul", "bengal", "kingship", "pirate", "inmate", "advocacy", "command module", "mining bot",
            "pdc monitor", "coming soon", "radar dish", "mining laser")
# Special editions of ships UEX lists under another name ("2951 BIS", "CitizenCon 2948 Edition"): left out
EDITION = re.compile(r"\b(?:bis|best in show|citizencon|edition)\b", re.I)
# Matrix names that aren't in UEX's name for the same ship (as fleet.norm() makes them)
MATRIX_NAMES = {"genesis": "Genesis Starliner"}
STAGES = {"in-concept": "In concept", "in-production": "In production", "flight-ready": "Flight ready"}


def _matrix():
    """RSI's ship matrix, the ships that aren't flight ready, with the fields shown here."""
    req = urllib.request.Request(fleet.RSI_MATRIX, headers={"User-Agent": "starcitizen-quartermaster/2.0",
                                                            "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        ships = json.load(r)["data"]
    out = []
    for s in ships:
        if s.get("production_status") == "flight-ready":
            continue
        m = s.get("manufacturer") or {}
        out.append({
            "name": html.unescape(s.get("name") or "").strip(), "maker": html.unescape(m.get("name") or ""),
            "stage": s.get("production_status") or "", "note": html.unescape(s.get("production_note") or ""),
            "focus": html.unescape(s.get("focus") or ""), "type": s.get("type") or "", "size": s.get("size") or "",
            "description": html.unescape(re.sub(r"\s+", " ", s.get("description") or "")).strip(),
            "length": _num(s.get("length")), "beam": _num(s.get("beam")), "height": _num(s.get("height")),
            "mass": _num(s.get("mass")), "scm": _num(s.get("scm_speed")),
            "crew_min": _num(s.get("min_crew")), "crew_max": _num(s.get("max_crew")),
            "cargo": _num(s.get("cargocapacity")), "url": RSI + s["url"] if s.get("url") else "",
            "updated": (s.get("time_modified.unfiltered") or "")[:10],
        })
    return out


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0
    return int(f) if f == int(f) else f


def merge(vehicles, pledge, matrix, owned, test=None, named=None):
    """One list: each matrix concept with UEX's ship it matches (for price and role), then UEX's concepts
    the matrix doesn't list."""
    match = fleet.Matcher(vehicles)
    out, used = [], set()
    for s in matrix:
        name = MATRIX_NAMES.get(fleet.norm(s["name"]), s["name"])
        vid = match(f"{s['maker']} {name}") or match(name)
        v = vehicles.get(vid) if vid else None
        if v:
            used.add(vid)
        out.append(_entry(s, vid if v else "", v, pledge, owned))
    for vid, v in vehicles.items():
        if v["concept"] and vid not in used:
            out.append(_entry(None, vid, v, pledge, owned))
    out += unannounced(vehicles, named or {}, {fleet.norm(e["name"]) for e in out}, match)
    for e in out:   # in a test build: the first channel with its files (PTU before EPTU), or only named there
        e["test"] = next((ch for ch, files in (test or {}).items() if gamefiles.in_build(e["name"], files)), "")
        if not e["test"] and e.get("named") and "LIVE" not in e["named"]:
            e["test"] = e["named"][0]
    return out


def unannounced(vehicles, named, have, match):
    """Ships the game's files name ({name: channels}) that UEX and the matrix don't: ones not announced
    yet (Constellation Mk V Aquila) and Wikelo's specials still only in a test build (in LIVE, he
    trades them now, so they're no concept). Special editions
    of ships UEX lists, NPC-only craft and things that aren't ships are left out."""
    makers = {v["name"].split()[0].lower() for v in vehicles.values() if v.get("name")}
    uex = [_plain(v["name"]) for v in vehicles.values() if v.get("name")]
    out = []
    for name, chans in sorted(named.items()):
        low, key = name.lower(), fleet.norm(name)
        if name.split()[0].lower() not in makers or key in have:
            continue
        wikelo = "wikelo" in low
        if wikelo and "LIVE" in chans:     # Wikelo trades it now: not a concept any more
            continue
        # A ship UEX lists (Gatac Hyūn), or the family name of ones it does ("Aegis Idris": Idris-M, Idris-P)
        known = any(u.startswith(_plain(name)) for u in uex) or match(name)
        if not wikelo and (known or EDITION.search(name) or any(w in low for w in NPC_ONLY)):
            continue
        have.add(key)
        where = " and ".join(chans)
        e = _entry(None, "", None, {}, {})
        e.update(id="game:" + key, name=name, maker=name.split()[0], in_matrix=False, named=chans,
                 stage="Wikelo special" if wikelo else "Not announced",
                 note=("Wikelo trades it for items: see the Wikelo tab" if wikelo else
                       f"Named in the game's files ({where}); RSI hasn't announced it and UEX doesn't list it"))
        out.append(e)
    return out


def game_root():
    """The folder with the game's LIVE, PTU... folders: where blueprints are read from (VQ_GAME_DIR,
    Smart Citizen's note, the usual install), else the game log's drive search."""
    dirs = owned_blueprints.game_dirs()
    if dirs or os.environ.get("VQ_GAME_DIR"):
        return os.path.dirname(dirs[0]) if dirs else None
    log = gamelog.find_game_log({})
    return log.parent.parent if log else None


def _plain(s):
    """A name to compare by: no accents (Hyūn), lower case, letters and digits only."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _entry(s, vid, v, pledge, owned):
    p = pledge.get(vid) or {}
    s = s or {}
    v = v or {}
    crew = (f"{s['crew_min']}–{s['crew_max']}" if s.get("crew_max") and s["crew_max"] != s.get("crew_min")
            else str(s["crew_min"]) if s.get("crew_min") else str(v.get("crew") or "").replace(",", "–"))
    return {
        "id": vid or "rsi:" + fleet.norm(s.get("name", "")),
        "name": v.get("name") or f"{s.get('maker', '').split()[0] if s.get('maker') else ''} {s.get('name', '')}".strip(),
        "maker": v.get("maker") or s.get("maker", ""),
        "role": s.get("focus") or ", ".join(r for r in v.get("roles", []) if r != "ground vehicle").capitalize(),
        "size": v.get("size") or (s.get("size") or "").capitalize(),
        "cargo": s.get("cargo") or v.get("scu") or 0, "crew": crew,
        "price": p.get("price") or 0, "warbond": p.get("warbond") or 0, "on_sale": bool(p.get("on_sale")),
        "stage": STAGES.get(s.get("stage"), "Concept"), "note": s.get("note", ""),
        "in_matrix": bool(s), "description": s.get("description", ""), "url": s.get("url", ""),
        "length": s.get("length", 0), "beam": s.get("beam", 0), "height": s.get("height", 0),
        "mass": s.get("mass", 0), "scm": s.get("scm", 0), "updated": s.get("updated", ""),
        "owned": owned.get(vid, 0) if vid else 0,
    }


def load(force=False, progress=None):
    f = fleet.load(force, progress)
    matrix = _cached("concept_rsi_matrix.json", STATIC_MAX_AGE, _matrix, force, progress, "RSI ship matrix")
    owned = {}
    for s in fleet.load_fleet()[0]:
        if s.get("vehicle"):
            owned[s["vehicle"]] = owned.get(s["vehicle"], 0) + 1
    try:
        root = game_root()
        test = gamefiles.new_in_test(root) if root else {}
        named = gamefiles.named(root) if root else {}
    except Exception:   # no game, or a Data.p4k that can't be read: no column to fill
        test, named = {}, {}
    return merge(f["vehicles"], f["pledge"], matrix, owned, test, named)
