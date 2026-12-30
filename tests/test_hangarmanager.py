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

browser, profile, _f, hangar = hm.find(base)
check((browser, profile) == ("Edge", "Default"), f"found in {browser} {profile}")
x = hm.read(hangar)
names = [s["name"] for s in x["ships"]]
check(names == ["Cutlass Black", "Gladius", "Avenger Titan", "Zorblax 9000", "Hammerhead", "Dragonfly Star Kitten Edition"], f"ships {names}")
cut = x["ships"][0]
check(cut["insurance"] == "LTI" and cut["cost"] == "$110.00 USD" and cut["maker"] == "Drake Interplanetary"
      and cut["date"] == "2023-11-05" and cut["pledge_id"] == "111", f"ship fields {cut}")
check(x["ships"][1]["insurance"] == "120 months", "best insurance of a package")
check([s["source"] for s in x["ships"]] == ["Pledge"] * 4 + ["Gift / reward"] * 2, "a $0 pledge is a gift or reward")
check(not any("Upgrade" in s["pledge"] for s in x["ships"]), "a CCU in the hangar isn't a ship")
check(x["checked"] == x["synced"], "no check time kept: the synced time")
check(hm._checked({b"hangar.items.meta": b'{"checkedAt": 1797590574002.0}'}).startswith("2026-12-18T10:42:54"),
      "when the extension last checked RSI")
check(hm._checked({b"hangar.items.meta": b'"odd"'}) == "", "odd check time ignored")
check(x["synced"] == x["stamp"] == "2026-11-07T09:30:00.000Z", "synced time")

# Hangar Manager 1.2.0 on keeps them under new keys: a fresh install has only those
base12 = tempfile.mkdtemp(prefix="vq-hm12-")
fake_hangar.write(fake_hangar.edge_folder(base12), keys=("hangar.items", "buyback.items"))
try:
    _b, _p, _f, h12 = hm.find(base12)
    x12 = hm.read(h12)
    check([s["name"] for s in x12["ships"]] == names, "1.2.0's hangar.items read")
except hm.NotFound:
    check(False, "1.2.0's hangar.items found")
other12 = os.path.join(os.path.dirname(fake_hangar.edge_folder(base12)), "abcdefabcdefabcdefabcdefabcdefab")
fake_hangar.write(other12, keys=("hangar.items", "buyback.items"))
check(len(hm.stores(base12)) == 1, "other extensions aren't looked in unless asked")
check(len(hm.stores(base12, others=True)) == 2, "unpacked 1.2.0 copy found by hangar.items")

# An unpacked copy of the extension has another id: found by its contents
other = os.path.join(os.path.dirname(folder), "abcdefabcdefabcdefabcdefabcdefab")
fake_hangar.write(other)
check(len(hm.stores(base, others=True)) == 2, "unpacked copy found too")

print("\n" + ("\n".join("FAILED: " + f for f in fails) if fails else "All passed."))
sys.exit(1 if fails else 0)
