"""Concept ships, for Ship sales' Concept page: every ship RSI or UEX calls a concept, with what's
known about it.

Data: your game's test builds (gamefiles: a concept with files of its own in the PTU that LIVE doesn't
have is on its way). RSI's ship matrix (public, no sign-in): how far along each one is ("Hull concept complete"), its
description, focus, size, mass, crew and cargo, and its pledge page. UEX (via fleet.load): concepts the
matrix doesn't list (modules, vehicles), the pledge price and whether RSI sells it now. fleet.json: which
you own."""

import html
import json
import re
import urllib.request

import fleet
import gamefiles
import gamelog
from itemfinder import STATIC_MAX_AGE, _cached

RSI = "https://robertsspaceindustries.com"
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


def merge(vehicles, pledge, matrix, owned, test=None):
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
    for e in out:   # in a test build: the first channel with its files (PTU before EPTU)
        e["test"] = next((ch for ch, files in (test or {}).items() if gamefiles.in_build(e["name"], files)), "")
    return out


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
        log = gamelog.find_game_log({})
        test = gamefiles.new_in_test(log.parent.parent) if log else {}
    except Exception:   # no game, or a Data.p4k that can't be read: no column to fill
        test = {}
    return merge(f["vehicles"], f["pledge"], matrix, owned, test)
