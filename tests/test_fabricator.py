"""fabricator_scan: owned blueprints read off the in-game fabricator:  python tests/test_fabricator.py
fabricator_ocr.json holds what Windows' OCR read off a real kiosk (4.10.3, 5120x1440, a global.ini
modded with component tags like "[E-S1]"), misreadings and all, under the blueprint each one is."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
os.environ["VQ_FABRICATOR_JSON"] = os.path.join(tempfile.mkdtemp(prefix="vq-fab-test-"), "scan.json")
os.environ["VQ_SMARTCITIZEN_JSON"] = os.path.join(os.path.dirname(os.environ["VQ_FABRICATOR_JSON"]), "none.json")
os.environ["VQ_GAME_DIR"] = os.environ["LOCALAPPDATA"] = os.path.dirname(os.environ["VQ_FABRICATOR_JSON"])
import fabricator_scan as fs  # noqa: E402
import owned_blueprints as ob  # noqa: E402

FX = json.load(open(os.path.join(HERE, "fabricator_ocr.json"), encoding="utf-8"))
fails = 0
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


# Every reading matches the blueprint it was, never a near-twin (S1/S3, Sledge I/II/III, M7A/M8A…)
raws = [r for rs in FX["read"].values() for r in rs]
found, unmatched = fs.match(raws, FX["wiki"])
wrong = [(r, n, want) for want, rs in FX["read"].items() for r in rs for n, got in found.items() if r in got and n != want]
check(not wrong, f"readings match the right blueprint {wrong[:5]}")
check(set(found) == set(FX["read"]), f"every blueprint found ({len(found)} of {len(FX['read'])})")
check(not unmatched, f"no reading left over {unmatched}")
for raw, want in [("CE-SIJ Singe Cannon (Sl)", "Singe Cannon (S1)"), ("[E-S31 Singe Cannon 63)", "Singe Cannon (S3)"),
                  ("CP-S21 Sledge 11 Mass Driver Cannon", "Sledge II Mass Driver Cannon"),
                  ("[P-S31 Sledge Ill Mass Driver Cann�i�i", "Sledge III Mass Driver Cannon"),
                  ("PAB-I Arms", "PAB-1 Arms"), ("4 Defiance Helmet Tactical", "Defiance Helmet Tactical")]:
    f, _ = fs.match([raw], FX["wiki"])
    check(list(f) == [want], f"{raw!r} -> {list(f)}")
# Read in the 18:50 scan of 2026-11-15: the page counter, accents, glued tags, a scrap of UI text
for raw, want in [("Antium Core Jet 4/14", "Antium Core Jet"), ("CE-S21 Singe Cannon (S2) 10/14", "Singe Cannon (S2)"),
                  ("[IND-SIGIGuardian", "Guardian"), ("CIND-S1-&BIGuardian", "Guardian"),
                  ("[Ito-SOO) Défiant", "Defiant"), ("CSTH-SI-AI Spectre 9/14", "Spectre"),
                  ("Scalpel Sniper Rifle NTAINER", "Scalpel Sniper Rifle"),
                  ("- CCIV-S3-AJ 7CA", "7CA 'Nargun'")]:
    f, _ = fs.match([raw], FX["wiki"] + [want, "6CA 'Bila'", "7SA 'Concord'"])
    check(list(f) == [want], f"{raw!r} -> {list(f)}")
# A model code alone only counts when exactly one name starts with it
f, u = fs.match(["C54"], FX["wiki"] + ["C54 SMG", 'C54 "Scorched" SMG'])
check(not f and u == ["C54"], f"a code shared by several names isn't matched {list(f)}")
f, u = fs.match(["SELECT A BLUEPRINT TO FABRICATE", "Something Made Up 3000"], FX["wiki"])
check(not f and len(u) == 2, f"text that isn't a blueprint isn't matched {f}")


# The tooltip is found by its teal fill; the darker teal of a section header doesn't count
def shot(w, h, fills):
    px = bytearray(w * h * 4)
    for (x0, y0, x1, y1), (r, g, b) in fills:
        for y in range(y0, y1):
            for x in range(x0, x1):
                o = (y * w + x) * 4
                px[o:o + 4] = bytes((b, g, r, 255))
    return fs.Shot(w, h, bytes(px))


bg = ((0, 0, 600, 180), (24, 67, 64))
tip = ((20, 18, 374, 92), (2, 113, 106))
header = ((0, 140, 600, 165), (1, 96, 91))
check(fs.tooltip_box(shot(600, 180, [bg, tip])) == (20, 18, 374, 92), "tooltip found")
check(fs.tooltip_box(shot(600, 180, [bg, tip, header])) == (20, 18, 374, 92), "tooltip found beside a section header")
check(fs.tooltip_box(shot(600, 180, [bg, header])) is None, "a section header alone isn't a tooltip")
check(fs.tooltip_box(shot(600, 180, [bg, ((200, 100, 560, 170), (2, 113, 106))])) is None,
      "teal far from the cursor isn't the tooltip")

# How far the grid scrolled is told from row profiles (a page can hold more rows than show)
import random  # noqa: E402
random.seed(4)
tall = [random.uniform(20, 200) for _ in range(600)]
view = lambda top: tall[top:top + 217]
check(fs.scroll_shift(view(0), view(0)) == 0, "a grid that didn't scroll: shift 0")
check(fs.scroll_shift(view(0), view(37)) == 37, f"a scroll of 37 rows {fs.scroll_shift(view(0), view(37))}")
check(fs.scroll_shift(view(0), view(150)) == 150, "a scroll of most of the grid")
check(fs.scroll_shift(view(0), view(300)) is None, "a scroll past the whole grid can't be lined up")
check(fs.row_profile(shot(4, 2, [((0, 0, 4, 1), (0, 100, 0)), ((0, 1, 4, 2), (0, 50, 0))])) == [100, 50],
      "row profile is each row's brightness")

# The saved scan is the third owned source
with open(os.environ["VQ_FABRICATOR_JSON"], "w", encoding="utf-8") as fh:
    json.dump({"scanned": "2026-11-15 13:02", "pages": 14, "names": ["BR-2 Shotgun Magazine (12 cap)", "PAB-1 Arms"]}, fh)
owned, counts = ob.owned()
check(counts[ob.FABRICATOR] == 2 and ob.norm("BR-2 Shotgun Magazine (12 cap)") in owned,
      f"fabricator scan counts as owned {counts}")
check(ob.where({ob.FABRICATOR}) == "on your fabricator", ob.where({ob.FABRICATOR}))
check(ob.where({ob.FABRICATOR, ob.GAME_LOGS}) == "received in game, from your logs and on your fabricator",
      ob.where({ob.FABRICATOR, ob.GAME_LOGS}))
os.remove(os.environ["VQ_FABRICATOR_JSON"])
check(ob.owned()[1][ob.FABRICATOR] is None, "no scan yet: no fabricator source")

# A full scan replaces the last one; one that stopped partway only adds to it
fs.save({"PAB-1 Arms": ["PAB-I Arms"], "Torrez": ["Torrez"]}, [], 14)
d = fs.save({"Ezra": ["Ezra"]}, ["junk"], 3, partial=True)
check(d["names"] == ["Ezra", "PAB-1 Arms", "Torrez"] and d.get("partial") and d["read"]["PAB-1 Arms"] == ["PAB-I Arms"],
      f"a partial scan adds to the last one {d['names']}")
d = fs.save({"Ezra": ["Ezra"]}, [], 14)
check(d["names"] == ["Ezra"] and "partial" not in d, f"a full scan replaces it {d['names']}")
os.remove(os.environ["VQ_FABRICATOR_JSON"])

# Many OCR reads in a row never trip over a screenshot Windows still holds (OSError 22 stopped a scan)
if sys.platform == "win32":
    ocr = fs.Ocr()
    try:
        blank = fs.Shot(64, 32, bytes(64 * 32 * 4))
        ok = all(ocr.read(blank) == [] for _ in range(30))
        left = len(os.listdir(ocr.dir))
    except Exception as e:
        ok, left = False, repr(e)
    finally:
        ocr.close()
    check(ok and isinstance(left, int) and left <= 6, f"30 OCR reads in a row, old screenshots tidied ({left} left)")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
