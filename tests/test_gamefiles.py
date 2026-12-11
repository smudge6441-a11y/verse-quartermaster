"""gamefiles on small made-up Data.p4k files:  python tests/test_gamefiles.py"""
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import gamefiles  # noqa: E402

fails = 0


def check(cond, what):
    global fails
    fails += not cond
    print(("ok   " if cond else "FAIL ") + what)


def p4k(path, names):
    """A zip64 archive's file list as the game writes it: headers, names, a zip64 extra field."""
    cd = b""
    for n in names:
        n = n.encode()
        cd += b"PK\x01\x02" + b"\x00" * 24 + struct.pack("<HHH", len(n), 12, 0) + b"\x00" * 12 + n + b"\x01\x00\x08\x00" + b"\xff" * 8
    body = b"\x00" * 100
    off = len(body)
    end = b"PK\x06\x06" + struct.pack("<Q", 44) + b"\x00" * 28 + struct.pack("<QQ", len(cd), off)
    loc = b"PK\x06\x07" + b"\x00" * 4 + struct.pack("<Q", off + len(cd)) + b"\x00" * 4
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body + cd + end + loc)


common = [r"Data\Objects\Spaceships\Ships\AEGS\Gladius\aegs_gladius_%d.cga" % i for i in range(30)]
auxilia = [r"Data\Objects\Spaceships\Ships\ANVL\Auxilia\anvl_auxilia_part%d.cga" % i for i in range(25)]
holo = [r"Data\Objects\Spaceships\Ships\BANU\Holo\banu_merchantman_holo.cga"]
other = [r"Data\Textures\misc\auxilia_tile.dds"] * 20      # not a vehicle folder

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    p4k(root / "LIVE" / "Data.p4k", common + holo)
    p4k(root / "PTU" / "Data.p4k", common + holo + auxilia + other)
    gamefiles.CACHE = str(root / "cache")
    got = gamefiles.vehicle_files(root / "PTU" / "Data.p4k")
    check(len(got) == 30 + 1 + 25, f"vehicle files only, lower case ({len(got)})")
    gamefiles.CHUNK = 997       # names across chunk ends
    check(gamefiles.vehicle_files(root / "PTU" / "Data.p4k") == got, "the same read in small chunks")
    gamefiles.CHUNK = 64 << 20
    new = gamefiles.new_in_test(root)
    check(set(new) == {"PTU"} and len(new["PTU"]) == 25, "PTU has 25 vehicle files LIVE doesn't")
    check(gamefiles.in_build("Anvil Auxilia", new["PTU"]), "Auxilia: in the PTU")
    check(not gamefiles.in_build("Banu Merchantman", new["PTU"]), "Merchantman: a holo model in both isn't news")
    check(not gamefiles.in_build("Aegis Gladius", new["PTU"]), "Gladius: in LIVE too")
    check(os.path.exists(root / "cache" / "gamefiles-ptu.json"), "each build's list saved")
    check(gamefiles.new_in_test(root)["PTU"] == new["PTU"], "and read back the same")
    check(gamefiles.new_in_test(root / "nowhere") == {}, "no game: nothing")
sys.exit(1 if fails else 0)
