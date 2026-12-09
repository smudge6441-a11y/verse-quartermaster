"""Your hangar from the Star Citizen Hangar Manager browser extension (by exrelax, MIT licence:
https://github.com/exrelax/star-citizen-hangar-manager).

The extension reads your pledges and buy-back from the RSI site while you're signed in, and keeps
them in the browser's extension storage (chrome.storage.local), under "hangar.items" and
"buyback.items" (1.2.0 on; "hangar.snapshot" and "buyback.snapshot" before, which 1.2.0 moves to the
new keys, so a fresh install only ever has the new ones). That storage is a LevelDB folder in the browser's profile:

    %LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\<profile>\\Local Extension Settings\\<extension id>

(Chrome and Brave the same, under their own folders). This reads it as it is on disk, read only,
with a small LevelDB and Snappy reader: the browser can stay open. It has no export of its own yet
(its issue #1), so this relies on how it stores its data: version 3 of its hangar snapshot and
version 1 of its buy-back one. A newer version is still read where its fields are the same, and
fails with a clear message where they aren't."""

import glob
import json
import os
import re
import struct

from fleet import _ship, best_insurance

EXTENSION_ID = "nofhjnkljndooegpllppamacogkikdjg"      # Chrome Web Store id; Edge installs from there too
SITE = "https://exrelax.github.io/star-citizen-hangar-manager/"
# The newest key first: Hangar Manager 1.2.0 renamed them, and moves the old ones across
HANGAR_KEYS, BUYBACK_KEYS = (b"hangar.items", b"hangar.snapshot"), (b"buyback.items", b"buyback.snapshot")
PACKS_KEY = b"packs.snapshot"     # the user's own build of the extension adds this (see store_packs)
# Profile roots: under %LOCALAPPDATA% on Windows (or a test's base), under ~ on Linux, where each
# browser can be a system package (~/.config) or a Flatpak (~/.var/app/<id>/config)
BROWSERS = [("Edge", ("Microsoft", "Edge", "User Data")), ("Chrome", ("Google", "Chrome", "User Data")),
            ("Brave", ("BraveSoftware", "Brave-Browser", "User Data"))]
LINUX_BROWSERS = [("Edge", ".config/microsoft-edge"),
                  ("Edge", ".var/app/com.microsoft.Edge/config/microsoft-edge"),
                  ("Chrome", ".config/google-chrome"),
                  ("Chrome", ".var/app/com.google.Chrome/config/google-chrome"),
                  ("Brave", ".config/BraveSoftware/Brave-Browser"),
                  ("Brave", ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser"),
                  ("Chromium", ".config/chromium"),
                  ("Chromium", ".var/app/org.chromium.Chromium/config/chromium")]


def _roots(base=None):
    """[(browser, profile root)] to look in."""
    base = base or os.environ.get("LOCALAPPDATA")
    if base or os.name == "nt":
        base = base or os.path.expanduser("~")
        return [(name, os.path.join(base, *rel)) for name, rel in BROWSERS]
    home = os.path.expanduser("~")
    return [(name, os.path.join(home, *rel.split("/"))) for name, rel in LINUX_BROWSERS]
HANGAR_VERSION = 3


class NotFound(Exception):
    """No browser has the extension's hangar."""


# ---------------------------------------------------------------- Snappy and LevelDB, read only

def _varint(b, i):
    shift = n = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 0x7F) << shift
        if c < 0x80:
            return n, i
        shift += 7


def snappy(b):
    """Snappy's raw format, decompressed."""
    size, i = _varint(b, 0)
    out = bytearray()
    while i < len(b):
        tag = b[i]
        i += 1
        kind = tag & 3
        if kind == 0:                                   # literal
            n = tag >> 2
            if n >= 60:
                extra = n - 59
                n = int.from_bytes(b[i:i + extra], "little")
                i += extra
            n += 1
            out += b[i:i + n]
            i += n
            continue
        if kind == 1:
            n, off = 4 + ((tag >> 2) & 7), ((tag >> 5) << 8) | b[i]
            i += 1
        elif kind == 2:
            n, off = (tag >> 2) + 1, int.from_bytes(b[i:i + 2], "little")
            i += 2
        else:
            n, off = (tag >> 2) + 1, int.from_bytes(b[i:i + 4], "little")
            i += 4
        if off <= 0 or off > len(out):
            raise ValueError("bad snappy data")
        for _ in range(n):                              # copies may overlap themselves
            out.append(out[-off])
    if len(out) != size:
        raise ValueError("bad snappy length")
    return bytes(out)


def _batch(rec, found):
    """A write batch from the log: seq (8), count (4), then put (1) / delete (0) entries."""
    seq = struct.unpack_from("<Q", rec, 0)[0]
    count = struct.unpack_from("<I", rec, 8)[0]
    i = 12
    for n in range(count):
        tag = rec[i]
        i += 1
        klen, i = _varint(rec, i)
        k = bytes(rec[i:i + klen])
        i += klen
        v = None
        if tag == 1:
            vlen, i = _varint(rec, i)
            v = bytes(rec[i:i + vlen])
            i += vlen
        _keep(found, k, seq + n, v)


def _keep(found, k, seq, v):
    if k not in found or found[k][0] < seq:
        found[k] = (seq, v)


def read_log(path, found):
    """A LevelDB write-ahead log: 32 KB blocks of records, a batch split over FIRST/MIDDLE/LAST."""
    with open(path, "rb") as f:
        data = f.read()
    rec, i = bytearray(), 0
    while i + 7 <= len(data):
        left = 32768 - i % 32768
        if left < 7:                                    # block trailer padding
            i += left
            continue
        length, kind = struct.unpack_from("<H", data, i + 4)[0], data[i + 6]
        body = data[i + 7:i + 7 + length]
        i += 7 + length
        if kind == 0 and length == 0:                   # preallocated, unwritten
            i += left - 7
            continue
        if kind == 1:
            rec = bytearray(body)
        elif kind == 2:
            rec = bytearray(body)
            continue
        elif kind == 3:
            rec += body
            continue
        elif kind == 4:
            rec += body
        else:
            continue
        try:
            _batch(rec, found)
        except (IndexError, struct.error):
            pass                                        # a batch cut off mid-write
        rec = bytearray()


def _block(data, off, size):
    raw, kind = data[off:off + size], data[off + size]
    return snappy(raw) if kind == 1 else bytes(raw)


def _entries(block):
    restarts = struct.unpack_from("<I", block, len(block) - 4)[0]
    end = len(block) - 4 - 4 * restarts
    i, key = 0, b""
    while i < end:
        shared, i = _varint(block, i)
        unshared, i = _varint(block, i)
        vlen, i = _varint(block, i)
        key = key[:shared] + block[i:i + unshared]
        i += unshared
        yield key, block[i:i + vlen]
        i += vlen


def read_table(path, found):
    """A LevelDB table (.ldb): the footer points at the index, the index at the data blocks."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 48:
        return
    foot = data[-48:]
    _meta_off, j = _varint(foot, 0)
    _meta_size, j = _varint(foot, j)
    idx_off, j = _varint(foot, j)
    idx_size, j = _varint(foot, j)
    for _k, handle in _entries(_block(data, idx_off, idx_size)):
        off, j = _varint(handle, 0)
        size, j = _varint(handle, j)
        for ikey, v in _entries(_block(data, off, size)):
            tag = struct.unpack_from("<Q", ikey, len(ikey) - 8)[0]
            _keep(found, ikey[:-8], tag >> 8, v if tag & 0xFF == 1 else None)


def read_store(folder):
    """Every key's newest value in a LevelDB folder: {key: value bytes}; deleted keys left out."""
    found = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.ldb")) + glob.glob(os.path.join(folder, "*.sst"))):
        try:
            read_table(path, found)
        except (OSError, ValueError, IndexError, struct.error):
            continue
    for path in sorted(glob.glob(os.path.join(folder, "*.log"))):
        try:
            read_log(path, found)
        except OSError:
            continue
    return {k: v for k, (_s, v) in found.items() if v is not None}


# ---------------------------------------------------------------- the extension's data

def stores(base=None):
    """The extension's storage folders: [(browser, profile, folder)], the store id's first, then any
    other extension folder holding a hangar (an unpacked copy has another id)."""
    out = []
    for name, root in _roots(base):
        for prof in sorted(glob.glob(os.path.join(root, "*", "Local Extension Settings"))):
            profile = os.path.basename(os.path.dirname(prof))
            mine = os.path.join(prof, EXTENSION_ID)
            if os.path.isdir(mine):
                out.append((name, profile, mine))
            for other in glob.glob(os.path.join(prof, "*")):
                if other != mine and _has_hangar(other):
                    out.append((name, profile, other))
    return out


def _has_hangar(folder):
    for path in glob.glob(os.path.join(folder, "*.log")) + glob.glob(os.path.join(folder, "*.ldb")):
        try:
            if os.path.getsize(path) < 64 * 1024 * 1024:
                with open(path, "rb") as f:
                    data = f.read()
                    if any(k in data for k in HANGAR_KEYS):
                        return True
        except OSError:
            pass
    return False


def stamp(folder):
    """When the folder last changed: its newest file's time."""
    try:
        return max((os.path.getmtime(os.path.join(folder, n)) for n in os.listdir(folder)), default=0)
    except OSError:
        return 0


def _json(v):
    # chrome.storage keeps each value as JSON text
    try:
        return json.loads(v.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _snapshot(kv, keys, check):
    """The first of keys (newest name first) holding a value that passes check, as JSON, else None."""
    for k in keys:
        v = _json(kv[k]) if k in kv else None
        if isinstance(v, dict) and check(v):
            return v
    return None


def find(base=None):
    """The newest hangar among the browsers: (browser, profile, folder, hangar, buyback). Raises NotFound."""
    found = []
    for browser, profile, folder in stores(base):
        kv = read_store(folder)
        hangar = _snapshot(kv, HANGAR_KEYS, lambda v: isinstance(v.get("pledges"), list))
        if hangar:
            bb = _snapshot(kv, BUYBACK_KEYS, lambda v: True)
            found.append((hangar.get("updatedAt") or hangar.get("syncedAt") or "", browser, profile, folder, hangar,
                          bb if isinstance(bb, dict) else None))
    if not found:
        raise NotFound("Hangar Manager hasn't saved your hangar in Edge, Chrome or Brave yet. Open "
                       "robertsspaceindustries.com/account/pledges while signed in, click Hangar Manager and "
                       "let it load your hangar, then import again.")
    _t, browser, profile, folder, hangar, bb = max(found, key=lambda x: x[0])
    return browser, profile, folder, hangar, bb


def store_packs(base=None):
    """The packs on sale in the pledge store, as the extension last read them signed in (only the
    local copy with fetch-packs.ts writes them): (fetchedAt, [{name, price, ships, where, warbond, concierge, unlocked, url}])
    or None. Packs without a USD price are left out."""
    best = None
    for _browser, _profile, folder in stores(base):
        kv = read_store(folder)
        s = _json(kv[PACKS_KEY]) if PACKS_KEY in kv else None
        if isinstance(s, dict) and isinstance(s.get("packs"), list) and (best is None or (s.get("fetchedAt") or "") > best[0]):
            best = (s.get("fetchedAt") or "", s["packs"])
    if not best:
        return None
    where = {"package": "RSI store · game packages", "pack": "RSI store · ship packs"}
    packs = [{"name": p.get("name") or "?", "price": float(p["price"]), "ships": [n for n in p.get("ships") or [] if n],
              "where": where.get(p.get("kind"), "RSI store") + (" · Concierge only" if p.get("concierge") else "")
                       + (" · Unlocked for your account" if p.get("unlocked") else ""),
              "warbond": bool(p.get("warbond")), "concierge": bool(p.get("concierge")), "unlocked": bool(p.get("unlocked")),
              "url": "https://robertsspaceindustries.com" + (p.get("url") or "")}
             for p in best[1] if isinstance(p, dict) and p.get("price") and p.get("ships")]
    return best[0], packs


def _date(s):
    return (s or "")[:10]


def read(hangar, buyback):
    """The extension's snapshots as an import: {"kind", "ships", "buyback", "synced"}."""
    if not isinstance(hangar.get("pledges"), list):
        raise ValueError(f"Hangar Manager's data has changed shape (version {hangar.get('version')}); "
                         "this version of Verse Quartermaster can't read it")
    ships, bb, mods = [], [], []
    links = hangar.get("shipLinks") if isinstance(hangar.get("shipLinks"), dict) else {}   # erkul and Fleetyards ids
    for p in hangar["pledges"]:
        if not isinstance(p, dict):
            continue
        name = p.get("name") or p.get("title") or ""
        value = float(p.get("valueUsd") or 0)
        if p.get("upgrade"):
            bb.append({"name": name, "type": "upgrade", "value": value, "date": _date(p.get("createdAt")),
                       "pledge_id": str(p.get("id") or ""), "url": "", "active": True})
            continue
        items = [i for i in p.get("items") or [] if isinstance(i, dict)]
        ins = best_insurance([i.get("title") or "" for i in items if (i.get("kind") or "").lower() == "insurance"
                              or "insurance" in (i.get("title") or "").lower()])
        common = dict(insurance=ins, pledge=name, pledge_id=str(p.get("id") or ""), cost=f"${value:,.2f} USD",
                      date=_date(p.get("createdAt")), warbond="warbond" in name.lower())
        # Nothing paid: a referral or event reward, a promo pack, a gift
        source = "Pledge" if value else "Gift / reward"
        mods.extend(_modules(name, items, value, common, source))
        found = False
        for i in items:
            if (i.get("kind") or "").lower() in ("ship", "vehicle", "ground vehicle"):
                title = i.get("title") or "?"
                ships.append(dict(_ship(title, i.get("manufacturer") or "", **common), source=source,
                                  fy=(links.get(title) or {}).get("fleetyards") or ""))
                found = True
        if not found and p.get("category") == "standalone_ship":
            # Some ship pledges leave the ship out of their items: "Constellation Mk V Centaurus and 2 items"
            n = re.sub(r"\s+and \d+ items?$", "", (p.get("contains") or "").replace("Contains:", "").strip())
            if n and not re.fullmatch(r"\d+ items?", n):
                ships.append(dict(_ship(n, **common), source=source))
    for p in (buyback or {}).get("pledges") or []:
        if not isinstance(p, dict):
            continue
        title = p.get("title") or ""
        is_ship = p.get("category") in ("standalone_ship", "game_package") or re.match(
            r"(standalone ships?|package)\b", title, re.I)
        # "price": USD, recorded by a Hangar Manager build that reads buy-back prices; missing otherwise
        price = p.get("price")
        bb.append({"name": title, "type": "upgrade" if p.get("isUpgrade") else "ship" if is_ship else "other",
                   "value": float(price) if isinstance(price, (int, float)) and price >= 0 else 0.0,
                   "date": _date(p.get("reclaimedAt")), "pledge_id": str(p.get("id") or ""), "url": ""})
    return {"kind": "Hangar Manager", "ships": ships, "buyback": bb, "modules": mods,
            "synced": hangar.get("updatedAt") or hangar.get("syncedAt") or ""}


def _modules(name, items, value, common, source):
    """A pledge's ship modules and add-ons: [{name, ship, value, in_pack, pledge...}]. An "Add-Ons - ..." pledge
    ("Add-Ons - Galaxy - Med Bay Module - 10 Year", an upgrade kit) is one, at what it cost; a module that comes
    in a bigger pledge ("Apollo Tier 2 Module Left" in the Industrial Pack) has no price of its own."""
    def ship_of(title):
        m = re.match(r"(.+?)\s+-\s+.*module", title, re.I) or re.match(r"(\S+(?:\s+\S+)?)\s+Tier\s+\d", title, re.I)
        return m.group(1).strip() if m else ""
    if re.match(r"Add-?Ons?\s*-", name, re.I):
        title = re.sub(r"^Add-?Ons?\s*-\s*", "", name, flags=re.I)
        title = re.sub(r"\s*-\s*(\d+ (?:Year|Month)s?|LTI)$", "", title, flags=re.I)
        kit = re.match(r"(.+?)\s+\S+\s+Upgrade Kit$", title, re.I)
        return [dict(common, name=title, ship=kit.group(1) if kit else ship_of(title), value=value, in_pack=False,
                     source=source)]
    return [dict(common, name=i.get("title") or "?", ship=ship_of(i.get("title") or ""), value=0.0, in_pack=True,
                 source=source)
            for i in items if (i.get("kind") or "").lower() == "component" and "module" in (i.get("title") or "").lower()]
