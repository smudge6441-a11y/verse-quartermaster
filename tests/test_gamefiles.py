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


def p4k(path, names, text=None):
    """A zip64 archive's file list as the game writes it: headers, names, a zip64 extra field;
    with text, the game's text file stored in it too."""
    cd, body = b"", b"\x00" * 100
    if text is not None:
        n, data = gamefiles.TEXT.encode(), text.encode("utf-8-sig")
        body = b"PK\x03\x04" + b"\x00" * 22 + struct.pack("<HH", len(n), 0) + n + data
        cd += (b"PK\x01\x02" + b"\x00" * 16 + struct.pack("<IIHHH", len(data), len(data), len(n), 12, 0)
               + b"\x00" * 8 + struct.pack("<I", 0xFFFFFFFF) + n + b"\x01\x00\x08\x00" + struct.pack("<Q", 0))
    for n in names:
        n = n.encode()
        cd += b"PK\x01\x02" + b"\x00" * 24 + struct.pack("<HHH", len(n), 12, 0) + b"\x00" * 12 + n + b"\x01\x00\x08\x00" + b"\xff" * 8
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

TEXT = """; made up
vehicle_NameRSI_Constellation_Mk5_Taurus=RSI Constellation Mk V Taurus
vehicle_NameRSI_Constellation_Mk5_Taurus_short=Mk V Taurus
vehicle_NameAEGS_Gladius=Aegis Gladius
vehicle_NameAEGS_Idris=Aegis Idris
vehicle_NameGAMA_Hyun=Gatac Hyun
vehicle_NameMISC_Raptor,P=MISC RAPTOR
vehicle_NameDRAK_Golem_Collector_Indust=Drake Golem Wikelo Work Special
vehicle_NameDRAK_Pitbull_Collector_Stealth,P=Drake Pitbull Wikelo Sneak Special
vehicle_NameCRUS_Starlifter_2951_BIS=Crusader C2 Hercules 2951 BIS
vehicle_NameVNCL_Cleaver=Vanduul Cleaver
vehicle_NameEA_GroundRadar=Radar Dish
"""
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    gamefiles.CACHE = str(root / "cache")
    p4k(root / "LIVE" / "Data.p4k", common, TEXT.replace("vehicle_NameMISC_Raptor,P=MISC RAPTOR\n", "").replace("vehicle_NameDRAK_Pitbull_Collector_Stealth,P=Drake Pitbull Wikelo Sneak Special\n", ""))
    p4k(root / "PTU" / "Data.p4k", common, TEXT)
    names = gamefiles.vehicle_names(root / "PTU" / "Data.p4k")
    check(names.get("MISC_Raptor") == "MISC RAPTOR" and "RSI_Constellation_Mk5_Taurus_short" not in names,
          f"the game's vehicle names, without short ones ({len(names)})")
    got = gamefiles.named(root)
    check(got["RSI Constellation Mk V Taurus"] == ["LIVE", "PTU"] and got["MISC RAPTOR"] == ["PTU"],
          "which builds name each")

    import concept  # noqa: E402
    import fleet  # noqa: E402
    vehicles = {str(i): {"name": n, "short": n.split(" ", 1)[1], "maker": n.split()[0], "concept": False}
                for i, n in enumerate(["Aegis Gladius", "Aegis Idris-M", "Gatac Hyūn", "Crusader C2 Hercules",
                                       "Drake Golem", "MISC Freelancer", "RSI Aurora", "Vanduul Scythe"])}
    out = {e["name"]: e for e in concept.unannounced(vehicles, got, set(), fleet.Matcher(vehicles))}
    check(set(out) == {"RSI Constellation Mk V Taurus", "MISC RAPTOR", "Drake Pitbull Wikelo Sneak Special"},
          f"unannounced, and Wikelo's PTU-only ones; not his LIVE ones, known ships, editions, NPC craft ({sorted(out)})")
    check(out["Drake Pitbull Wikelo Sneak Special"]["stage"] == "Wikelo special"
          and out["MISC RAPTOR"]["stage"] == "Not announced", "stages")
sys.exit(1 if fails else 0)
