"""Checks hangarmanager.py's LevelDB and Snappy reading and its import on a made-up store:
python tests/test_hangarmanager.py"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)

import fake_hangar      # noqa: E402
import hangarmanager as hm      # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
    print(("ok   " if cond else "FAIL ") + what)


for data in (b"", b"a", b"abcdefgh" * 20 + b"xyz", bytes(range(256)) * 3, b"x" * 70000):
    check(hm.snappy(fake_hangar.snappy(data)) == data, f"snappy round trip, {len(data)} bytes")
# A 1-byte-offset copy that overlaps itself: "ab" then copy 6 from 2 back → "abababab"
check(hm.snappy(bytes([8, 1 << 2]) + b"ab" + bytes([((6 - 4) << 2) | 1, 2])) == b"abababab", "snappy overlapping copy")
long = bytes(range(200))
check(hm.snappy(fake_hangar.varint(200) + bytes([60 << 2, 199]) + long) == long, "snappy long literal (1 length byte)")
check(hm.snappy(fake_hangar.varint(300) + bytes([61 << 2]) + (299).to_bytes(2, "little") + bytes(300)) == bytes(300),
      "snappy long literal (2 length bytes)")

base = tempfile.mkdtemp(prefix="vq-hm-")
check(hm.stores(base) == [], "no browser, no store")
try:
    hm.find(base)
    check(False, "not found raises")
except hm.NotFound as e:
    check("Hangar Manager" in str(e), "not found says what to do")

folder = fake_hangar.edge_folder(base)
fake_hangar.write(folder)
kv = hm.read_store(folder)
check(kv.get(b"settings.theme") == b'"rsi"', "value read from the table")
check(b"stale.key" not in kv, "a key deleted in the log is gone")
check(b'"version": 3' in kv[b"hangar.snapshot"] and b"Cutlass" in kv[b"hangar.snapshot"], "newer log value wins over the table")

browser, profile, _f, hangar, bb = hm.find(base)
check((browser, profile) == ("Edge", "Default"), f"found in {browser} {profile}")
x = hm.read(hangar, bb)
names = [s["name"] for s in x["ships"]]
check(names == ["Cutlass Black", "Gladius", "Avenger Titan", "Zorblax 9000", "Hammerhead", "Dragonfly Star Kitten Edition"], f"ships {names}")
cut = x["ships"][0]
check(cut["insurance"] == "LTI" and cut["cost"] == "$110.00 USD" and cut["maker"] == "Drake Interplanetary"
      and cut["date"] == "2023-11-05" and cut["pledge_id"] == "111", f"ship fields {cut}")
check(x["ships"][1]["insurance"] == "120 months", "best insurance of a package")
check([s["source"] for s in x["ships"]] == ["Pledge"] * 4 + ["Gift / reward"] * 2, "a $0 pledge is a gift or reward")
kinds = [(b["type"], b.get("active", False), b["value"]) for b in x["buyback"]]
check(kinds == [("upgrade", True, 490.0), ("upgrade", False, 0.0), ("ship", False, 175.0)], f"CCUs and buy-back {kinds}")
check(x["synced"] == "2026-11-07T09:30:00.000Z", "synced time")

# Hangar Manager 1.2.0 on keeps them under new keys: a fresh install has only those
base12 = tempfile.mkdtemp(prefix="vq-hm12-")
fake_hangar.write(fake_hangar.edge_folder(base12), keys=("hangar.items", "buyback.items"))
try:
    _b, _p, _f, h12, bb12 = hm.find(base12)
    x12 = hm.read(h12, bb12)
    check([s["name"] for s in x12["ships"]] == names and len(x12["buyback"]) == 3, "1.2.0's hangar.items and buyback.items read")
except hm.NotFound:
    check(False, "1.2.0's hangar.items found")
other12 = os.path.join(os.path.dirname(fake_hangar.edge_folder(base12)), "abcdefabcdefabcdefabcdefabcdefab")
fake_hangar.write(other12, keys=("hangar.items", "buyback.items"))
check(len(hm.stores(base12)) == 2, "unpacked 1.2.0 copy found by hangar.items")

# An unpacked copy of the extension has another id: found by its contents
other = os.path.join(os.path.dirname(folder), "abcdefabcdefabcdefabcdefabcdefab")
fake_hangar.write(other)
check(len(hm.stores(base)) == 2, "unpacked copy found too")

# The store's packs: none until the extension has read them, then the newest snapshot
check(hm.store_packs(base) is None, "no packs snapshot: none")
pack = {"id": "1", "name": "Black Magic Ship Pack", "kind": "pack", "url": "/pledge/Packs/Black-Magic", "warbond": True,
        "price": 1225, "localPrice": {"cents": 110250, "currency": "GBP"}, "ships": ["Guardian", "Polaris", "Sabre"]}
fake_hangar.write(other, packs={"version": 1, "fetchedAt": "2026-11-09T16:00:00.000Z",
                                "packs": [dict(pack, concierge=True), dict(pack, name="Pirate Aggressor Pack", unlocked=True), dict(pack, name="No USD", price=None), dict(pack, name="Game only", ships=[])]})
read, packs = hm.store_packs(base)
check(read.startswith("2026-11-09") and [p["name"] for p in packs] == ["Black Magic Ship Pack", "Pirate Aggressor Pack"], f"store packs {packs}")
check(packs[0]["price"] == 1225.0 and packs[0]["warbond"] and packs[0]["concierge"]
      and packs[0]["where"] == "RSI store · ship packs · Concierge only"
      and not packs[0]["unlocked"] and packs[1]["unlocked"]
      and packs[1]["where"] == "RSI store · ship packs · Unlocked for your account"
      and packs[0]["url"].endswith("/pledge/Packs/Black-Magic"), f"pack fields {packs[0]}")

print("\n" + ("\n".join("FAILED: " + f for f in fails) if fails else "All passed."))
sys.exit(1 if fails else 0)
