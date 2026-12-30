"""refscreen: refinery work orders read from screenshots:  python tests/test_refscreen.py
refinery_ocr.json is what Windows' OCR read (text and where) from six real screenshots at ARC-L4 (4.10.2,
5120x1440): one work order, the SETUP page beside one, and two orders side by side, misreadings and all."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import refscreen as rs  # noqa: E402

SHOTS = {k: [tuple(ln) for ln in v] for k, v in json.load(open(os.path.join(HERE, "refinery_ocr.json"), encoding="utf-8")).items()}
REFS = {"242": {"name": "MIC-L1 Shallow Frontier Station", "system": "Stanton", "place": "MIC-L1 Shallow Frontier Station"},
        "250": {"name": "ARC-L4 Faint Glen Station", "system": "Stanton", "place": "ARC-L4 Faint Glen Station"},
        "788": {"name": "Refinement Center - Levski", "system": "Nyx", "place": "Levski"},
        "459": {"name": "Refinement Processing - MIC-L2", "system": "Stanton", "place": "MIC-L2 Long Forest Station"}}
MATS = [("19", "Construction Materials"), ("5", "Quantainium"), ("27", "Gold"), ("31", "Taranite"), ("9", "Corundum"),
        ("30", "Titanium"), ("29", "Tungsten"), ("28", "Quartz")]
H = 3600
WANT = {  # screenshot: [(cSCU yielded / 100, time left)] per work order
    "Screenshot 2026-11-14 113529.png": [(105.6, 46 * H + 54 * 60)],          # yield on the name's line
    "ScreenShot-2026-11-14_11-35-18-6CE.jpg": [(105.6, 46 * H + 54 * 60)],    # DONE (4) not read
    "ScreenShot-2026-11-14_12-54-41-543.jpg": [(105.6, 45 * H + 35 * 60)],    # SETUP beside: raw "CONSTRUCTION S."
    "ScreenShot-2026-11-14_12-54-43-BA8.jpg": [(105.6, 45 * H + 35 * 60)],
    "ScreenShot-2026-11-14_12-57-02-AA2.jpg": [(105.6, 45 * H + 33 * 60), (100.8, 44 * H + 47 * 60)],  # no YIELD read
    "ScreenShot-2026-11-14_12-57-03-EF2.jpg": [(105.6, 45 * H + 33 * 60), (100.8, 44 * H + 47 * 60)],
    # two orders and a filled-in SETUP (its YIELD read, unlike 12:54's); TO DO of the second misread "779B"
    "ScreenShot-2026-11-14_23-05-37-7A4.jpg": [(105.6, 35 * H + 24 * 60), (100.8, 34 * H + 39 * 60),
                                               (70.4, 35 * H + 12 * 60)],
    "Screenshot_20261220_163007.png": [(103.2, 45 * H + 51 * 60)],      # 5.0 at MIC-L1, read by Tesseract
    # Levski (4.10.3): the rows' numbers too small to read, so each column's big YIELD total is the order's
    "ScreenShot-2026-11-15_15-13-55-A89.jpg": [(106.69, 4 * H + 5 * 60), (103.65, None)],
    "ScreenShot-2026-11-15_15-14-38-22E.jpg": [(106.72, None), (103.68, None)],     # no time read; order 2 COMPLETED
}
fails = 0


def check(cond, what):
    global fails
    fails += not cond
    print(("ok   " if cond else "FAIL ") + what)


for shot, want in WANT.items():
    got = rs.parse(SHOTS[shot], REFS, MATS)
    seen = [(o["items"][0]["scu"], o["left"]) for o in got]
    place = ("788", "Refinement Center - Levski") if "2026-11-15" in shot else \
        ("242", "MIC-L1 Shallow Frontier Station") if "20261220" in shot else ("250", "ARC-L4 Faint Glen Station")
    check(seen == want and all((o["refinery"], o["where"]) == place
                               and [i["mat"] for i in o["items"]] == ["19"] for o in got), f"{shot}: {seen}")
*_, setup = rs.parse(SHOTS["ScreenShot-2026-11-14_23-05-37-7A4.jpg"], REFS, MATS)
check(setup.get("setup") and setup["cost"] == 2815 and setup["method"] == "Dinyx Solventation",
      f"SETUP: cost and method ({setup.get('cost')}, {setup.get('method')!r})")
check(not any(o.get("setup") for o in rs.parse(SHOTS["ScreenShot-2026-11-14_12-54-41-543.jpg"], REFS, MATS)),
      "SETUP with no yield read: no order")
check(rs._raw_to_refined("GOLD (ORE)", {rs._norm(n): (m, n) for m, n in MATS}) == ("27", "Gold")
      and rs._raw_to_refined("CONSTRUCTION Pl", {rs._norm(n): (m, n) for m, n in MATS})[1] == "Construction Materials",
      "raw materials to what they refine into")
sjobs = []
j, what = rs.upsert(sjobs, setup, 5000.0, "s1")
check(what == "added" and j["cost"] == 2815 and j["note"].endswith("(setup)"), "a SETUP order: added with its cost")
confirmed = dict(setup, setup=False, cost=0, method="", left=setup["left"] - 600)
j, what = rs.upsert(sjobs, confirmed, 5300.0, "s2")
check(what == "updated" and j["id"] == "s1" and j["ready"] == 5300 + confirmed["left"] and j["cost"] == 2815,
      "then its PROCESSING column: same job, its time, the cost kept")
check(rs.upsert(sjobs, setup, 5400.0, "s3")[1] == "same" and len(sjobs) == 1, "an old SETUP shot again: nothing new")
check(rs.parse([(0, 0, 100, 10, "MOBIGLAS"), (0, 20, 100, 10, "Gold 1200")], REFS, MATS) == [], "not a refinery screen")
check(rs._seconds("2d 3h") == 51 * H and rs._seconds("12m") == 720 and rs._seconds("45h 33m") == 45 * H + 33 * 60,
      "the time formats")
check(rs._number("102S0") == 10250 and rs._number("4") == 4 and rs._number("C4-90") is None, "numbers as the OCR reads them")

o1, o2 = rs.parse(SHOTS["ScreenShot-2026-11-14_12-57-03-EF2.jpg"], REFS, MATS)
jobs = [{"id": "lev", "refinery": "", "where": "Levski", "done": False, "ready": 0, "cost": 0,
         "items": [{"mat": "19", "name": "Construction Materials", "scu": 0}]},
        {"id": "arc", "refinery": "", "where": "ARC-L4", "done": False, "ready": 0, "cost": 0,
         "items": [{"mat": "19", "name": "Construction Materials", "scu": 105.6}]}]
j, what = rs.upsert(jobs, o1, 1000.0, "new1")
check(what == "updated" and j["id"] == "arc" and j["ready"] == 1000 + o1["left"], "first order: the ARC-L4 job typed in")
j, what = rs.upsert(jobs, o2, 1000.0, "new2")
check(what == "added" and j["id"] == "new2" and len(jobs) == 3, "second order: a new job, not the first one again")
check([rs.upsert(jobs, o, 1030.0, "x")[1] for o in (o1, o2)] == ["same", "same"] and len(jobs) == 3,
      "the same screenshot again: nothing new")
lev = dict(o1, refinery="788", where="Levski", items=[{"mat": "19", "name": "Construction Materials", "scu": 90.0}])
j, what = rs.upsert(jobs, lev, 2000.0, "new3")
check(what == "updated" and j["id"] == "lev" and j["items"][0]["scu"] == 90.0, "a job typed in without its amount: filled in")

# Levski at 5120x1440: the rows are too small to read, and the big YIELD total under each column is only what's
# been refined so far (order 1: 10671.78 of 11664 cSCU). read() reads the rows again at 3x (refinery_zoom.json is
# what the OCR made of each strip): 116.64 SCU, which sold as 117. Order 2 is COMPLETE, so its total is its yield
ZOOMS = json.load(open(os.path.join(HERE, "refinery_zoom.json"), encoding="utf-8"))


def read(shot):
    z = ZOOMS[shot]
    return rs.read(shot, REFS, MATS, lines=SHOTS[shot],
                   zoom=lambda c, s: [tuple(ln) for ln in z[",".join(map(str, c)) + "@" + str(s)]])


lev = [o for o in rs.parse(SHOTS["ScreenShot-2026-11-15_15-13-55-A89.jpg"], REFS, MATS)]
check([o.get("partial") for o in lev] == [True, True], "a column's total while it runs: partial")
check([o.get("partial") for o in rs.parse(SHOTS["ScreenShot-2026-11-15_15-14-38-22E.jpg"], REFS, MATS)]
      == [True, None], "WORK ORDER COMPLETE: its total is its yield")
for shot in ("ScreenShot-2026-11-15_15-13-55-A89.jpg", "ScreenShot-2026-11-15_15-14-38-22E.jpg"):
    seen = [(o["items"][0]["scu"], o.get("partial")) for o in read(shot)]
    check(seen == [(116.64, None), (103.68, None)], f"{shot} read again at 3x: {seen}")

# Two Levski jobs typed in without amounts, then the two shots a minute apart: each order fills in its own job,
# and the second shot finds them the same
ljobs = [{"id": i, "where": w, "items": [{"mat": "19", "name": "Construction Materials", "scu": 0.0}], "done": False,
          "ready": 0} for i, w in (("a", "Levski"), ("b", "levski"))]
got = [(j["id"], what, j["items"][0]["scu"]) for t, s in ((1000.0, "ScreenShot-2026-11-15_15-13-55-A89.jpg"),
                                                         (1043.0, "ScreenShot-2026-11-15_15-14-38-22E.jpg"))
       for o in read(s) for j, what in [rs.upsert(ljobs, o, t, "new")]]
check(got[:2] == [("a", "updated", 116.64), ("b", "updated", 103.68)] and [g[0] for g in got[2:]] == ["a", "b"]
      and len(ljobs) == 2, f"two shots of the same orders: the same jobs {got}")

# A partial amount (the zoomed read failed) grows into the full one: the same job, filled in, never a second
pjobs = []
part = dict(lev[0], left=None)
j1, w1 = rs.upsert(pjobs, part, 1000.0, "p")
full = dict(part, partial=None, items=[{"mat": "19", "name": "Construction Materials", "scu": 116.64}])
j2, w2 = rs.upsert(pjobs, full, 2000.0, "q")
check((w1, w2, len(pjobs), j2["items"][0]["scu"], j2["items"][0].get("partial")) == ("added", "updated", 1, 116.64, None),
      f"partial then full: one job {pjobs}")
j3, w3 = rs.upsert(pjobs, part, 3000.0, "r")
check(w3 == "same" and j3["items"][0]["scu"] == 116.64, "an old partial shot again: the full amount stays")

check(rs._station([(0, 0, 9, 9, t) for t in ("REFINEMENT CENTER", "PROCESSING", "Gold (Ore)")], REFS) == ("", ""),
      "the PROCESSING title doesn't name a station")
GATES = {"1": {"name": "Pyro Gateway", "system": "Stanton"}, "2": {"name": "Pyro Gateway", "system": "Nyx"}}


def settled(tid, here):
    o = {"refinery": tid, "where": GATES.get(tid, {}).get("name", "")}
    rs.settle(o, GATES, here)
    return o["refinery"]


check([settled("1", ["Nyx System", "Nyx"]), settled("1", ["Stanton System"]), settled("1", []),
       settled("", ["Nyx System", "Nyx", "Pyro Gateway"]), settled("", ["Nyx System", "Nyx"])] == ["2", "1", "1", "2", ""],
      "the game's location picks between two gateways, and fills in a station that wasn't read")

# A finished order (no time) to the left of a running one, both with the same material: two orders
two = rs._processing([(100, 100, 300, 20, "Gold"), (320, 100, 380, 20, "5000"),
                      (900, 100, 1100, 20, "Gold"), (1120, 100, 1180, 20, "7000"), (1200, 300, 1300, 20, "2h 10m")], REFS, MATS)
check([(o["items"][0]["scu"], o["left"]) for o in two] == [(50.0, None), (70.0, 2 * H + 600)],
      f"a finished order beside a running one stays its own: {two}")

# The same materials and amounts, ready half an hour apart: two jobs. Seen again a little later: the same two
gold = {"refinery": "250", "where": "ARC-L4", "items": [{"mat": "27", "name": "Gold", "scu": 50.0}]}
twin = []
got = [rs.upsert(twin, dict(gold, left=left), t, i)[1] for i, (t, left) in
       enumerate(((1000.0, 3600), (1000.0, 5400), (1060.0, 3540), (1060.0, 5340)))]
check(got == ["added", "added", "same", "same"] and len(twin) == 2, f"twin orders with their own times: {got}")
late = []
rs.upsert(late, dict(gold, left=None), 1000.0, "n")
check(rs.upsert(late, dict(gold, left=3600), 1010.0, "m")[1] == "updated" and len(late) == 1, "a time read later: the same job")
gates = [{"id": "g", "refinery": "1", "where": "Pyro Gateway", "done": False, "ready": 0, "items": gold["items"]}]
check(rs.upsert(gates, dict(gold, refinery="2", where="Pyro Gateway", left=60), 1.0, "h")[1] == "added",
      "two gateways with one name: not the same refinery")
blank = [{"id": "g", "refinery": "", "where": "Levski", "done": False, "ready": 0, "items": gold["items"]}]
check(rs.upsert(blank, dict(gold, refinery="", where="", left=60), 1.0, "h")[1] == "added", "a station not read matches no other")

check([rs._seconds(t) for t in ("lh 59m", "Ih 5m", "1h Om", "ld 3h", "l2h 1Om", "Im", "m", "", "SMALL HM")]
      == [H + 59 * 60, H + 5 * 60, H, 27 * H, 12 * H + 600, None, None, None, None], "times with l for 1 and O for 0")

# Two numbers read of a row's three, the second over half the first: TO DO and DONE, or YIELD and TO DO
for nums, want in ((("6000", "4000"), (60.0, True)), (("10560", "10556"), (105.6, None)), (("9000", "1000"), (100.0, None))):
    o, = rs._processing([(100, 100, 300, 20, "Gold"), (320, 100, 380, 20, nums[0]), (400, 100, 460, 20, nums[1])], REFS, MATS)
    it = o["items"][0]
    check((it["scu"], it.get("partial")) == want, f"{nums} read of a row: {it}")
_, col = rs._setup([(700, 10, 1000, 20, "SETUP"), (200, 10, 500, 20, "PROCESSING")], MATS)
check(col == (500, 1030), f"SETUP beside one order: its column {col}")

# Read screenshots again: what's listed stays, collected or with its amount put right by hand
listed = [{"id": "k", "refinery": "250", "where": "ARC-L4", "done": True, "ready": 4600.0,
           "items": [{"mat": "27", "name": "Gold", "scu": 48.0}]}]
check(rs.known(listed, dict(gold, left=3600), 1000.0) is listed[0], "a collected job is known again")
check(rs.known(listed, dict(gold, left=9000), 1000.0) is None, "one ready at another time isn't")
check(rs.known(listed, dict(gold, refinery="1", left=3600), 1000.0) is None, "nor one at another refinery")
check(rs._number("1056010258") is None and rs._number("10560") == 10560, "two columns read as one number: no number")

# The reading itself: a picture drawn from one screenshot's text, read back by Tesseract (skipped without it)
if rs.scan_reader.why_not() is None or rs.scan_reader.tesseract():
    import tempfile
    from PIL import Image, ImageDraw, ImageFont
    shot = "ScreenShot-2026-11-14_12-57-03-EF2.jpg"
    img = Image.new("RGB", (max(ln[2] for ln in SHOTS[shot]) + 80, max(ln[1] for ln in SHOTS[shot]) + 120), (14, 20, 28))
    for x, y, _x2, h, t in SHOTS[shot]:
        ImageDraw.Draw(img).text((x, y - h * 0.35), t, font=ImageFont.load_default(max(9, int(h * 1.3))), fill=(190, 225, 240))
    with tempfile.TemporaryDirectory() as tmp:
        img.save(os.path.join(tmp, "shot.png"))
        seen = [(o["where"], o["items"][0]["scu"], o["left"]) for o in rs.read(os.path.join(tmp, "shot.png"), REFS, MATS)]
    check(seen == [("ARC-L4 Faint Glen Station", *w) for w in WANT[shot]], f"drawn and read with Tesseract: {seen}")
sys.exit(1 if fails else 0)
