"""Crafting tab: every blueprint in the current patch, searchable, with the missions
that can reward it and the chance per completion.

Data: the Star Citizen Wiki API (api.star-citizen.wiki), which is extracted from the
game files. At start only the two lists are fetched (blueprints, and the missions that
reward blueprints: about 13 requests, cached for a day). A mission's reward pools, which
the odds need, come from its own page; those are fetched only for the missions of the
blueprint you pick, and kept for the rest of the patch."""

import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
import threading

import netcache


def _tmp(path):
    """A temp name for writing path: one per thread, so two tabs saving the same cache file at once don't clash."""
    return f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"


BASE = CACHE = os.path.expanduser("~/.cache/sc-planner")
WIKI = "https://api.star-citizen.wiki/api/v2"
GREEN, AMBER, RED, BLUE, DIM = "green", "amber", "red", "blue", "dim"   # row colours, drawn by the web page
LIST_MAX_AGE = 24 * 3600
CACHE_VERSION = 5

# Blueprints that come from events, not from mission reward pools. The Wiki leaves these
# with no unlocking missions, so without this list they look like they have no source.
# Add new ones here as you find them: exact blueprint name (as in the Crafting tab) -> where from.
EVENT_BLUEPRINTS = {
    "NDB-26 Repeater": "Return of Xenothreat (Foxwell Enforcement), event performance reward",
    "NDB-28 Repeater": "Return of Xenothreat (Foxwell Enforcement), event performance reward",
    "NDB-30 Repeater": "Return of Xenothreat (Foxwell Enforcement), reward at 100% event performance",
}


def _with_events(d):
    """Mark each blueprint with the events that give it (b["events"], a list of descriptions)."""
    if d:
        ev = {k.casefold(): v for k, v in EVENT_BLUEPRINTS.items()}
        for b in d["blueprints"].values():
            src = ev.get(b["name"].casefold())
            b["events"] = [src] if src else []
    return d


def _get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "verse-quartermaster/1.0",
                                               "Accept": "application/json"})
    with netcache.slot(url), (netcache.wiki_open if url.startswith(WIKI) else urllib.request.urlopen)(req, timeout=timeout) as r:
        return json.load(r)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if d.get("v") == CACHE_VERSION else None
    except (OSError, ValueError):
        return None


def _write(path, d):
    os.makedirs(CACHE, exist_ok=True)
    with open(tmp := _tmp(path), "w", encoding="utf-8") as f:
        json.dump(dict(d, v=CACHE_VERSION), f)
    os.replace(tmp, path)


def _pages(path, progress=None, label=""):
    out, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        d = _get(f"{WIKI}/{path}{sep}page%5Bsize%5D=200&page%5Bnumber%5D={page}")
        out += d.get("data") or []
        last = (d.get("meta") or {}).get("last_page") or 1
        if progress:
            progress(f"Downloading {label} from the Star Citizen Wiki ({page}/{last})")
        if page >= last:
            return out
        page += 1


def category(b):
    o = b.get("output") or {}
    t, sub = o.get("type_label") or "", o.get("sub_type") or ""
    if sub and sub != "UNDEFINED" and sub.lower() not in t.lower():
        return f"{t} · {sub.lower()}"
    return t or "Other"


def ingredients(b):
    out = []
    for i in b.get("ingredients") or []:
        if i.get("quantity_scu") is not None:
            out.append(f"{i['quantity_scu']:g} SCU {i.get('name') or '?'}")
        else:
            out.append(f"{i.get('quantity') or 0:g}× {i.get('name') or '?'}")
    return out


def returns(b):
    """What dismantling the item gives back: [[material, SCU]], the most first."""
    out = [[r["name"], r["quantity_scu"]] for r in b.get("dismantle_returns") or []
           if r.get("name") and r.get("quantity_scu")]
    return sorted(out, key=lambda r: -r[1])


def title(m):
    """Mission titles carry tokens the game fills in: '[TARGET] needs stomping'."""
    return re.sub(r"\[([A-Z_]+)\]", lambda x: f"‹{x.group(1).lower().replace('_', ' ')}›", m.get("title") or "?")


def description(m):
    """Game text uses literal '\\n' and <EM4>…</EM4> highlight tags."""
    s = (m.get("description") or "").replace("\\n", "\n")
    return re.sub(r"</?EM\d*>", "", s).strip()


SYSTEMS = ("Stanton", "Pyro", "Nyx")


def systems(m):
    """Where the mission is offered. Most have no system list, but their internal
    name says which ('InterSec_Nyx_TSG_…', 'HH_Pyro_RegionB_…')."""
    out = [s if isinstance(s, str) else (s.get("name") or "") for s in m.get("star_systems") or []]
    if not out:
        out = [s for s in SYSTEMS if re.search(rf"(^|_){s}(\d|_|$)", m.get("debug_name") or "", re.I)]
    return [s for s in out if s]


def _uuid(link):
    return (link or "").rstrip("/").rsplit("/", 1)[-1]


def _build(progress=None):
    bps = _pages("blueprints", progress, "blueprints")
    ms = _pages("missions?filter%5Bhas_blueprints%5D=1&include=blueprints", progress, "blueprint missions")
    out_b = {b["uuid"]: {"name": b.get("output_name") or b.get("key") or "?", "category": category(b),
                         "default": bool(b.get("is_available_by_default")),
                         "time": b.get("craft_time_seconds") or 0, "ingredients": ingredients(b),
                         "returns": returns(b),
                         "missions": []}
             for b in bps}
    missions = []
    for m in ms:
        if not m.get("released") or m.get("not_for_release"):
            continue
        rank = m.get("min_standing_name") or ""
        idx = len(missions)
        missions.append({"uuid": m["uuid"], "title": title(m), "giver": m.get("mission_giver") or "",
                         "type": m.get("reward_scope") or "", "systems": systems(m),
                         "illegal": bool(m.get("illegal")), "pay": m.get("reward_min") or 0,
                         "rank": "" if "PLACEHOLDER" in rank else rank, "once": bool(m.get("once_only")),
                         "shared": bool(m.get("shareable")), "debug": m.get("debug_name") or "",
                         "description": description(m)})
        for it in m.get("blueprints") or []:
            b = out_b.get(_uuid(it.get("link")))
            if b is not None and not any(e["m"] == idx for e in b["missions"]):
                b["missions"].append({"m": idx})
    version = next((b.get("game_version") for b in bps if b.get("game_version")), "")
    return {"version": version, "blueprints": out_b, "missions": missions}


def load(force=False, progress=None):
    path = os.path.join(CACHE, "craft-wiki2.json")
    d = _read(path)
    try:
        if d and not force and time.time() - os.path.getmtime(path) < LIST_MAX_AGE:
            return _with_events(d)
    except OSError:
        pass
    if d and not force and netcache.take_saved():
        return _with_events(d)
    try:
        d = _build(progress)
    except Exception:
        if d:
            return _with_events(d)      # offline: the last download
        raise
    _write(path, d)
    return _with_events(d)


def pools_path(version):
    return os.path.join(CACHE, f"craft-pools-{re.sub(r'[^A-Za-z0-9.-]', '_', version)}.json")


def fetch_pools(uuids, version):
    """Reward pools of these missions: {uuid: [{"chance", "items": [blueprint uuid]}]}.
    Kept per patch, so each mission's page is fetched once."""
    path = pools_path(version)
    have = (_read(path) or {}).get("data") or {}
    todo = [u for u in uuids if u not in have]

    def one(u):
        try:
            d = _get(f"{WIKI}/missions/{u}", timeout=60)["data"]
        except Exception:
            return u, None
        return u, [{"chance": p.get("drop_chance") if p.get("drop_chance") is not None else 1,
                    "items": [_uuid(i.get("blueprint_link")) for i in p.get("items") or []]}
                   for p in d.get("blueprints") or [] if isinstance(p, dict) and "items" in p]

    if todo:
        with ThreadPoolExecutor(4) as ex:
            for u, pools in ex.map(one, todo):
                if pools is not None:
                    have[u] = pools
        _write(path, {"data": have})
    return {u: have[u] for u in uuids if u in have}


def odds(pools, bp):
    """(chance per completion, pool size) of blueprint bp from a mission's pools. Each
    pool that pays out gives one of its blueprints; the Wiki lists them unweighted
    (every pool in the game files weighs its blueprints the same)."""
    miss, size = 1.0, 0
    for p in pools:
        if bp in p["items"]:
            miss *= 1 - p["chance"] / len(p["items"])
            size = size or len(p["items"])
    return 1 - miss, size


def matches(words, text):
    """Every search word starts a word in text: "arden" finds Arden-SL Helmet, not
    Warden Backpack; "fs-9" and "p4" still work."""
    text = text.lower()
    return all(re.search(r"(^|[^a-z0-9])" + re.escape(w), text) for w in words)


def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
