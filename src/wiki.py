"""The Star Citizen Wiki API (api.star-citizen.wiki, read from the game files), with a cache in
~/.cache/sc-loadout (the folder's name is from the Ship loadout tab this came from). Used for the
ships' cargo grids (cargo.py)."""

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


CACHE = os.path.expanduser("~/.cache/sc-loadout")
WIKI = "https://api.star-citizen.wiki/api/v2"
WIKI_MAX_AGE = 24 * 3600
CACHE_VERSION = 7


def _get(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "verse-quartermaster/1.0",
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
