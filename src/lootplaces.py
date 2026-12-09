"""Where loot spawns, from Loot Verse (loot-verse.com), a fan tool built from the game
files with StarBreaker. Its page carries the whole data pack as one JSON literal; this
works out, for each item, every named place with a loot spot that can hold it, how
many spots and the chance per spot, the same way the site does (itemSources and
placeOdds in its script). Only spots the game files tie to a place are counted.

    d = lootplaces.parse(html)            # compact, for the cache
    places, total = lootplaces.rows(d, "MedPen (Hemozal)")"""

import json
import re
import urllib.request

URL = "https://loot-verse.com/"
UNPLACED = "Caves, wrecks and mission sites"
MAX_ROWS = 50                   # places kept per item in each system, best chance first
CONTENT = {
    "Component": "Ship component", "Weapons": "Weapon", "Armour": "Armor", "Armour > Arms": "Arm armor",
    "Armour > Core": "Core armor", "Armour > Legs": "Leg armor", "Armour > Helmet": "Helmet",
    "Armour > Backpack": "Backpack", "Medical": "Medical", "Generic": "Mixed loot", "Food": "Food and drink",
    "Harvestables": "Harvestable", "Mining": "Mining gear", "Repair": "Repair gear", "Personal": "Personal items",
    "Specific > WeaponsRack": "Weapon rack", "Specific > Keycard": "Keycard", "Specific > Datapad": "Datapad",
    "Specific > MissionItem": "Mission item",
}


def fetch(channel="LIVE"):
    req = urllib.request.Request(URL, headers={"User-Agent": "starcitizen-quartermaster/1.1"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return parse(r.read().decode("utf-8"), channel)


def pack(html):
    i = html.find("const PACK = ")
    if i < 0:
        raise ValueError("Loot Verse's page has changed: no data pack")
    return json.JSONDecoder().raw_decode(html, i + len("const PACK = "))[0]


def _spot_label(c):
    def tag(p):
        return next((t[len(p) + 3:] for t in c.get("t") or [] if t.startswith(p + " > ")), "")
    content = tag("LootContents")
    if not content:
        return {"All spawn points": "any spawn spot", "Default": "other spawn spots"}.get(c["n"], c["n"])
    k = max((k for k in CONTENT if content == k or content.startswith(k + " > ")), key=len, default=None)
    name = CONTENT[k] if k else content.split(" > ")[-1].replace("_", " ")
    size, rar = tag("LootSize"), tag("LootRarity")
    if k == "Component":
        return (f"ship component spot, {({'Small': 'S1', 'Medium': 'S2', 'Large': 'S3'}).get(size, size or 'S1')} "
                f"{({'Common': 'grade C', 'Uncommon': 'grade B', 'Rare': 'grade A'}).get(rar, rar or 'grade C')}")
    return f"{name.lower()} spot" + (f", {size.lower()}" if size else "") + (f", {rar.lower()} tier" if rar else "")


def places_for(d):
    """{item name: [{"name", "where", "sys", "sites", "spots", "chance", "best", "in"}]} for one channel."""
    presets, socpaks = d["presets"], d["socpaks"]
    item_dists = [[] for _ in d["items"]]
    for di, f in enumerate(d["dists"]):
        for j in range(0, len(f), 2):
            if f[j] < len(item_dists):
                item_dists[f[j]].append((di, f[j + 1], j // 2))
    dist_use = [[] for _ in d["dists"]]
    for pi, pr in enumerate(presets):
        for ci, c in enumerate(pr["c"]):
            for e in c["e"]:
                dist_use[e[2]].append((pi, ci, e))
    cfg_socs = {}
    for si, s in enumerate(socpaks):
        for pi, ci, n in s["s"]:
            cfg_socs.setdefault((pi, ci), []).append((si, n))

    places = []
    for li, path in enumerate(d["locs"]):
        places.append({"name": path[-1], "where": " > ".join(path[1:-1]), "sys": path[0],
                       "sites": (d.get("ln") or [])[li] if li < len(d.get("ln") or []) else 1})
    soc_places = [[] for _ in socpaks]
    for si, s in enumerate(socpaks):
        soc_places[si] = list(s["l"])
    unplaced = {}
    for si, s in enumerate(socpaks):
        if not s["l"]:
            if s["g"] not in unplaced:
                unplaced[s["g"]] = len(places)
                places.append({"name": s["g"], "where": UNPLACED, "sys": "", "sites": 0})
            soc_places[si] = [unplaced[s["g"]]]

    out, labels = {}, {}
    for i, it in enumerate(d["items"]):
        q, looks = {}, {}
        for di, p, pos in item_dists[i]:
            for pi, ci, e in dist_use[di]:
                if not cfg_socs.get((pi, ci)):
                    continue                    # spots no place uses (unconfirmed on the site)
                how, pick = e[1], e[3]
                crate = d["fills"][e[6]][pos] / 1e6 if how == 2 and e[6] >= 0 else None
                if crate == 0:
                    continue
                odds = pick if how != 2 else crate if crate is not None else p
                chance = pick * odds if how == 2 else odds
                q[(pi, ci)] = min(1.0, q.get((pi, ci), 0) + chance)
                c = d["crates"][e[4]] if how == 2 and e[4] is not None and e[4] >= 0 else None
                cont = " | ".join(x for x in d["ctx"][e[0]].split(" | ")[1:] if not x.startswith("table:"))
                label = (" ".join(x for x in (c[1], c[0]) if x).lower() if c
                         else re.sub(r"\s*\[[^\]]*\]", "", cont).lower() if how == 2 and cont
                         else _spot_label(presets[pi]["c"][ci]))
                looks.setdefault((pi, ci), set()).add(label)
        if not q:
            continue
        res = {}
        for key, qq in q.items():
            for si, n in cfg_socs[key]:
                for k in soc_places[si]:
                    r = res.setdefault(k, {"spots": 0, "miss": 1.0, "best": 0.0, "in": {}})
                    r["spots"] += n
                    r["miss"] *= (1 - qq) ** n
                    r["best"] = max(r["best"], qq)
                    for lb in looks[key]:
                        r["in"][lb] = r["in"].get(lb, 0) + n
        rows = []
        for k, r in res.items():
            kinds = sorted(r["in"], key=lambda lb: -r["in"][lb])[:3]
            rows.append([k, r["spots"], round(1 - r["miss"], 4), round(r["best"], 4),
                         [labels.setdefault(lb, len(labels)) for lb in kinds]])
        rows.sort(key=lambda r: (-r[2], -r[3], places[r[0]]["name"]))
        e = out.setdefault(it[0], {"n": 0, "rows": []})
        e["n"] += len(rows)
        kept, per_sys = [], {}
        for r in sorted(e["rows"] + rows, key=lambda r: (-r[2], -r[3])):
            s = places[r[0]]["sys"]
            per_sys[s] = per_sys.get(s, 0) + 1
            if per_sys[s] <= MAX_ROWS:
                kept.append(r)
        e["rows"] = kept
    return out, places, sorted(labels, key=labels.get)


def parse(html, channel="LIVE"):
    """{"version", "date", "places": [place], "labels": [str], "items": {name: {"n": places in all,
    "rows": [[place index, spots, chance any spot has it, best chance per spot, [label index]]]}}}"""
    p = pack(html)
    chans = p.get("channels") or [{"id": "", "data": p}]
    ch = next((c for c in chans if c.get("id") == channel), chans[0])
    items, places, labels = places_for(ch["data"])
    return {"version": ch.get("version") or "", "date": ch.get("date") or "", "places": places,
            "labels": labels, "items": items}


def rows(d, name):
    """An item's places, best chance first, as dicts."""
    e = (d or {}).get("items", {}).get(name)
    if not e:
        return [], 0
    return [dict(d["places"][k], spots=n, chance=c, best=b, kinds=[d["labels"][x] for x in ks])
            for k, n, c, b, ks in e["rows"]], e["n"]
