"""A made-up Hangar Manager store: the LevelDB folder the browser extension keeps its hangar in,
written the way Chrome's LevelDB writes it (a table file with Snappy-compressed blocks, and a log),
so hangarmanager.py can be tested without a browser.

    fake_hangar.write(folder)       # the hangar in HANGAR / BUYBACK below"""

import json
import os
import struct

HANGAR = {"version": 3, "syncedAt": "2026-11-06T20:00:00.000Z", "updatedAt": "2026-11-07T09:30:00.000Z", "pledges": [
    {"id": 111, "name": "Standalone Ship - Cutlass Black - LTI", "title": "Cutlass Black", "value": "$110.00 USD",
     "valueUsd": 110, "createdAt": "2023-11-05", "category": "standalone_ship", "contains": "Cutlass Black",
     "items": [{"title": "Cutlass Black", "kind": "Ship", "manufacturer": "Drake Interplanetary", "manufacturerCode": "DRAK"},
               {"title": "Lifetime Insurance", "kind": "Insurance"}]},
    {"id": 112, "name": "Package - Fighter Duo", "title": "Package - Fighter Duo", "value": "$180.00 USD", "valueUsd": 180,
     "createdAt": "2024-01-10", "category": "game_package", "contains": "Gladius and 4 items",
     "items": [{"title": "Gladius", "kind": "Ship", "manufacturer": "Aegis Dynamics"},
               {"title": "Avenger Titan", "kind": "Ship", "manufacturer": "Aegis Dynamics"},
               {"title": "120 Month Insurance", "kind": "Insurance"}, {"title": "Star Citizen Digital Download", "kind": "Game"},
               {"title": "Gladius Tier 1 Module Left", "kind": "Component"}]},
    {"id": 119, "name": "Add-Ons - Carrack - Med Bay Module - 10 Year", "title": "Add-Ons", "value": "$90.00 USD",
     "valueUsd": 90, "createdAt": "2025-05-05", "contains": "Carrack - Med Bay Module",
     "items": [{"title": "Carrack - Med Bay Module", "kind": "Component"}, {"title": "120 Month Insurance", "kind": "Insurance"}]},
    {"id": 113, "name": "Upgrade - Cutlass Black to Carrack Standard Edition", "title": "Upgrade", "value": "$490.00 USD",
     "valueUsd": 490, "createdAt": "2024-06-01", "contains": "",
     "upgrade": {"matchItems": [{"id": 1, "name": "Cutlass Black"}], "targetItems": [{"id": 2, "name": "Carrack"}], "type": "R"},
     "items": []},
    {"id": 114, "name": "Standalone Ship - Mystery Ship", "title": "Mystery Ship", "value": "$20.00 USD", "valueUsd": 20,
     "createdAt": "2024-07-01", "category": "standalone_ship", "contains": "Zorblax 9000",
     "items": [{"title": "Zorblax 9000", "kind": "Ship", "manufacturer": "Unknown"}]},
    {"id": 117, "name": "Standalone Ship - Constellation Mk V Centaurus", "title": "Centaurus", "value": "$0.00 USD",
     "valueUsd": 0, "createdAt": "2024-08-01", "category": "standalone_ship",
     "contains": "Contains: Hammerhead and 2 items", "items": [{"title": "Shimmer Paint", "kind": "Skin"}]},
    {"id": 119, "name": "IAE 2955 Referral Bonus - Dragonfly Star Kitten Edition", "title": "Referral Bonus",
     "value": "$0.00 USD", "valueUsd": 0, "createdAt": "2025-11-20", "contains": "Dragonfly Star Kitten Edition",
     "items": [{"title": "Dragonfly Star Kitten Edition", "kind": "Ship", "manufacturer": "Drake Interplanetary"}]},
    {"id": 118, "name": "Paint - Blue Steel", "title": "Paint", "value": "$5.00 USD", "valueUsd": 5,
     "createdAt": "2024-09-01", "contains": "Blue Steel", "items": [{"title": "Blue Steel", "kind": "Skin"}]},
]}
BUYBACK = {"version": 1, "syncedAt": "2026-11-06T20:00:00.000Z", "pledges": [
    {"id": 115, "title": "Upgrade - Gladius to Hammerhead", "reclaimedAt": "2023-01-01", "contained": "Hammerhead",
     "isUpgrade": True, "upgrade": {"fromShipId": 1, "toShipId": 2, "toSkuId": 3}},
    {"id": 116, "title": "Standalone Ships - Vulture - 2 Year", "reclaimedAt": "2023-02-02", "contained": "Vulture",
     "isUpgrade": False, "category": "standalone_ship", "localPrice": {"cents": 15400, "currency": "GBP"}, "price": 175},
]}
OLD = {"version": 3, "syncedAt": "2025-01-01T00:00:00.000Z", "pledges": []}     # overwritten by the log


def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def snappy(data):
    """Snappy-compress: literals, plus one copy where the data repeats, so the reader's copies are tested."""
    out = bytearray(varint(len(data)))

    def literal(b):
        for i in range(0, len(b), 60):
            part = b[i:i + 60]
            out.append((len(part) - 1) << 2)
            out.extend(part)
    i = 0
    while i < len(data):
        # a 2-byte-offset copy (kind 2) of the bytes 8 back, where they repeat for 8+
        if i >= 8 and data[i:i + 8] == data[i - 8:i] and len(data) - i >= 8:
            out.append(((8 - 1) << 2) | 2)
            out.extend(struct.pack("<H", 8))
            i += 8
            continue
        j = i + 1
        while j < len(data) and not (j >= 8 and data[j:j + 8] == data[j - 8:j] and len(data) - j >= 8) and j - i < 60:
            j += 1
        literal(data[i:j])
        i = j
    return bytes(out)


def block(entries, compress):
    """A table block: no prefix sharing, one restart."""
    b = bytearray()
    for k, v in entries:
        b += varint(0) + varint(len(k)) + varint(len(v)) + k + v
    b += struct.pack("<II", 0, 1)
    raw = bytes(b)
    return (snappy(raw), 1) if compress else (raw, 0)


def write_table(path, kvs, seq):
    out = bytearray()

    def put(entries, compress):
        body, kind = block(entries, compress)
        off = len(out)
        out.extend(body + bytes([kind]) + b"\0\0\0\0")
        return varint(off) + varint(len(body))
    ikeys = [(k + struct.pack("<Q", ((seq + n) << 8) | 1), v) for n, (k, v) in enumerate(sorted(kvs.items()))]
    data = put(ikeys, True)
    meta = put([], False)
    index = put([(ikeys[-1][0], data)], False)
    footer = (meta + index).ljust(40, b"\0") + struct.pack("<Q", 0xdb4775248b80fb57)
    with open(path, "wb") as f:
        f.write(out + footer)


def write_log(path, kvs, seq, delete=()):
    batch = bytearray(struct.pack("<QI", seq, len(kvs) + len(delete)))
    for k, v in kvs.items():
        batch += b"\x01" + varint(len(k)) + k + varint(len(v)) + v
    for k in delete:
        batch += b"\x00" + varint(len(k)) + k
    out, rest, first = bytearray(), bytes(batch), True
    while True:                       # split over 32 KB blocks: FIRST, MIDDLE…, LAST (or FULL)
        left = 32768 - len(out) % 32768
        if left < 7:
            out += b"\0" * left
            continue
        part, rest = rest[:left - 7], rest[left - 7:]
        kind = (1 if not rest else 2) if first else (4 if not rest else 3)
        out += b"\0\0\0\0" + struct.pack("<H", len(part)) + bytes([kind]) + part
        first = False
        if not rest:
            break
    with open(path, "wb") as f:
        f.write(out)


def write(folder, hangar=HANGAR, buyback=BUYBACK, packs=None, keys=("hangar.snapshot", "buyback.snapshot")):
    """keys: where the extension keeps them; Hangar Manager 1.2.0 on uses ("hangar.items", "buyback.items")."""
    os.makedirs(folder, exist_ok=True)
    enc = lambda d: json.dumps(d).encode()
    # Older values in a table, newer ones in the log, as LevelDB keeps them
    write_table(os.path.join(folder, "000005.ldb"), {b"hangar.snapshot": enc(OLD), b"settings.theme": b'"rsi"',
                                                     b"stale.key": b'"x"'}, 10)
    log = {keys[0].encode(): enc(hangar), keys[1].encode(): enc(buyback)}
    if packs is not None:     # the pledge store's packs, as the user's own build of the extension keeps them
        log[b"packs.snapshot"] = enc(packs)
    write_log(os.path.join(folder, "000007.log"), log, 50, delete=[b"stale.key"])
    for name, text in (("CURRENT", "MANIFEST-000006\n"), ("LOCK", ""), ("MANIFEST-000006", "")):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)


def edge_folder(local_appdata):
    return os.path.join(local_appdata, "Microsoft", "Edge", "User Data", "Default", "Local Extension Settings",
                        "nofhjnkljndooegpllppamacogkikdjg")
