"""Terminals read from screenshots, and what's done with them: python tests/test_sightings.py"""
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime

HOME = os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"), os.path.dirname(os.path.abspath(__file__))]
import fake_api             # noqa: E402
fake_api.install()
from PIL import Image       # noqa: E402
import routes               # noqa: E402
import shop_reader          # noqa: E402
import sightings            # noqa: E402
import stock                # noqa: E402
import tradedata            # noqa: E402
import uex_report as uex    # noqa: E402
import web_apps             # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


now = time.time()
L3 = "HUR-L3 Thundering Express Station"
web_apps.extras.on = lambda: True      # sending to UEX is one of the extras
v = web_apps.TradeView()
v.cfg = type("Cfg", (dict,), {"save": lambda self: None})(scu=700, same_system=False, max_age_days=7, stocked=False)
d = v.job.data = tradedata.Data()
T = lambda title, place: {"name": place, "title": title, "place": place, "system": "Stanton", "planet": "", "moon": "", "auto_load": True, "max_box": 32, "orbit": title}  # noqa: E731
d.terminals = {"9": T("Ore Sales - HUR-L3", L3), "46": T("Admin - HUR-L3", L3), "50": T("Admin - ARC-L4", "ARC-L4 Faint Glen Station")}
C = lambda i, n: {"id": i, "name": n, "illegal": False, "volatile": False}      # noqa: E731
d.commodities = {"106": C("106", "Nitrogen"), "70": C("70", "Stims"), "11": C("11", "Beryl")}


def fresh():
    P = lambda c, t, buy, sell, scu, h: {"commodity": c, "terminal": t, "buy": buy, "sell": sell, "stock": scu, "demand": 0,  # noqa: E731
                                         "level": 5 if scu else 0, "source": "UEX", "updated": now - h * 3600}
    d.prices = [P("106", "46", 2561, 0, 1166, 18), P("70", "46", 0, 4900, 0, 18), P("11", "46", 0, 22000, 0, 18), P("106", "50", 0, 3900, 0, 20)]


fresh()
nitro = d.prices[0]
check([stock.count_on(dict(nitro, updated=now - h * 3600), now) for h in (0, 1, 13, 300)], [1166, 1166, 583, 233], "stock counts for less as its report gets older")
o = lambda **k: [r.scu for r in routes.find(d, routes.Options(scu=700, **k))]       # noqa: E731
check((o(), o(careful=True)[0] < 450), ([700], True), "Go easy on old stock plans a smaller run")

# two Pause screenshots, read (the reader is pretended here)
os.makedirs(uex.SHOTS)
names = []
for i, ago in enumerate((60, 50)):
    names.append(datetime.fromtimestamp(int(now) - ago).strftime("UEX_%Y%m%d_%H%M%S.png"))
    Image.new("RGB", (400, 200), (i * 90, 0, 0)).save(os.path.join(uex.SHOTS, names[-1]))
row = lambda i, n, p, scu, lv, sure=True: {"id_commodity": i, "name": n, "price": p, "sure": sure, "scu": scu, "level": lv}     # noqa: E731
reads = [{"side": "buy", "rows": [row(106, "Nitrogen", 2561, 1, 2)], "missed": 0},
         {"side": "sell", "rows": [row(70, "Stims", 9600, 0, 1, False), row(11, "Beryl", 19000, 0, 1)], "missed": 1}]
shop_reader.panel, real_panel = (lambda img: img.crop((0, 0, 100, 200))), shop_reader.panel
shop_reader.read, real_read = (lambda img, c: reads.pop(0)), shop_reader.read
rec = sightings.take(names[0], L3, {})
check((rec["place"], rec["at"], sightings.says(rec)), (L3, int(now) - 60, f"Read 1 price at {L3}. Send them from UEX… in Quartermaster."), "a screenshot is kept with where you were")
sightings.take(names[1], L3, {})
check(sightings.unread(), [], "each read once")
lst = sightings.lists()
check([(x["shots"], len(x["rows"]), x["missed"]) for x in lst], [(names, 3, 1)], "taken together, they're one report")
check(sightings.terminals(lst[0], d.terminals, d.prices), ["46", "9"], "from the terminal that trades it")

v.do_fill({})
p = {(x["terminal"], x["commodity"]): x for x in d.prices}
check((p["46", "106"]["stock"], p["46", "106"]["source"]), (1, "You"), "trade routes use the stock you saw")
check([r.scu for r in v.routes], [1], "so that run is down to what's there")
check((p["46", "11"]["sell"], p["46", "70"]["sell"]), (19000, 4900), "and the price, but not one it wasn't sure of")
check((p["46", "70"]["source"], now - p["46", "70"]["updated"] > 17 * 3600), ("UEX", True), "which keeps its old date")
newer = dict(nitro, updated=now + 5, stock=900, source="UEX")
d.prices[0] = newer
v.do_fill({})
check(newer["stock"], 900, "a newer report wins over it")

# the UEX… window
fresh()
v.do_fill({})       # your own sightings are in the prices by now
uex.save_keys("good-token", "good-secret")
r = v.do_uex_lists({})
check((r["has"], r["lists"][0]["terminals"], r["known"]["46"]["70"]), (True, ["46", "9"], [0, 4900]), "the window gets the lists, the terminal and the last reports")
rows = [dict(x, price=str(x["price"])) for x in r["lists"][0]["rows"]]
send = {"key": lst[0]["key"], "terminal": "46", "rows": rows}
fake_api.REPORTS.clear()
check((v.do_uex_list_send(send).get("ok"), uex.sent(), fake_api.REPORTS[-1][2]["is_production"]), (True, {}, 0), "a test, unless told otherwise")
fake_api.REPORTS.clear()
ask = v.do_uex_list_send(dict(send, test=False)).get("ask", "")
check(("Stims: 9,600, last reported 4,900" in ask, "Beryl" in ask, fake_api.REPORTS), (True, False, []), "asks about an odd price, and sends nothing")
rows[[x["id_commodity"] for x in rows].index(70)]["price"] = "5600"
check(v.do_uex_list_send(dict(send, test=False)).get("ok"), True, "put right, it goes")
body = fake_api.REPORTS[-1][2]
check((body["id_terminal"], len(body["prices"]), body["date_added"], next(x for x in body["prices"] if x["id_commodity"] == 106)),
      (46, 3, int(now) - 60, {"id_commodity": 106, "price_buy": 2561.0, "scu_buy": 1, "status_buy": 2, "is_missing": 0}), "one report with everything seen")
v.do_fill({})
check([(x["sell"], x["source"]) for x in d.prices if x["commodity"] == "70"], [(5600.0, "You")], "sent, so checked: trade routes use it")
key = v.do_uex_lists({})["lists"][0]["sent"]
check((bool(key), "already" in v.do_uex_list_send(dict(send, test=False))["message"]), (True, True), "marked as sent, and not sent twice")
reads.append({"side": "buy", "rows": [row(106, "Nitrogen", 2561, 40, 2)], "missed": 0})
later = datetime.fromtimestamp(int(now) + 90).strftime("UEX_%Y%m%d_%H%M%S.png")
Image.new("RGB", (400, 200)).save(os.path.join(uex.SHOTS, later))
sightings.take(later, L3, {})
check([(x["shots"], len(x["rows"])) for x in sightings.lists(now + 100)], [([later], 1), (names, 3)], "looking again after sending makes a new report")
check((v.do_uex_take_back({"trade": key}).get("ok"), uex.sent()), (True, {}), "taken back")
check("Tick at least" in v.do_uex_list_send(dict(send, rows=[]))["message"], True, "nothing ticked, nothing sent")
check("aren't on the list" in v.do_uex_list_send(dict(send, key="../x"))["message"], True, "only your own screenshots")

# Where I am now
frame = {"actor": {"state": {"location": {"hierarchy": [{"display_name": "Stanton System"}, {"display_name": L3}]}}}}
web_apps.LIVE.frame = lambda: frame
v.cfg["start"] = web_apps.HERE
v.do_fill({})
check((v.here()["terminals"], v.stations_now(), len(v.routes)), (["9", "46"], L3, 1), "I'm at follows you to a station")
frame["actor"]["state"]["location"]["hierarchy"].pop()
v.do_fill({})
check((v.here()["terminals"], len(v.routes)), ([], 1), "anywhere, out in space")
web_apps.LIVE.frame = lambda: None
check(v.here()["terminals"], [], "and with the game shut")

# a Pyro terminal's price, made up from its digits' shapes: the sign, 2 digits, a comma, 3 digits and "/SCU"
import shop_reader         # noqa: E402
from PIL import Image, ImageDraw        # noqa: E402
P = 27
strip = Image.new("L", (round(10.52 * P) + 40, 90), 20)
draw = ImageDraw.Draw(strip)
draw.rectangle((20, 25, 20 + 32, 55), outline=255, width=3)
right = 20 + 10.52 * P
for k, ch in zip((5, 4, 3, 2, 1), "36840"):
    glyph = Image.frombytes("L", (10, 14), bytes(int(c, 16) * 17 for c in shop_reader.DIGITS[ch])).resize((P, 36))
    strip.paste(glyph, (round(right - 3.73 * P - k * P - (.37 * P if k > 3 else 0)), 25))
draw.rectangle((round(right - 3.4 * P), 25, round(right) - 1, 60), outline=255, width=3)
check(shop_reader._orange_price(strip, (0, 0, *strip.size)), (36840, True), "a Pyro price, by its digits' shapes")

# --terminal, with a pretend screenshot tool
import terminal_shot        # noqa: E402
notes = []
terminal_shot.note = lambda *k: notes.append(k[:2])
os.makedirs(os.path.join(HOME, "bin"))
path, os.environ["PATH"] = os.environ["PATH"], os.path.join(HOME, "bin")
check((terminal_shot.take(None), "install spectacle, grim" in notes[-1][1]), (False, True), "no screenshot tool: it says which to install")
with open(os.path.join(HOME, "bin", "grim"), "w") as f:
    f.write("#!/bin/sh\necho x > \"$1\"\n")
os.chmod(f.name, 0o755)
before = set(os.listdir(uex.SHOTS))
check((terminal_shot.take(None), notes[-1][0], len(set(os.listdir(uex.SHOTS)) - before)), (True, "Terminal screenshot saved", 1), "the picture is kept when the app isn't running")
os.environ["PATH"] = path

# without the extras nothing goes to UEX, and the notes don't mention it
web_apps.extras.on = lambda: False
sent = len(fake_api.REPORTS)
check((all("extras" in v.call(f"uex_{k}", {})["message"] for k in ("form", "keys", "lists", "list_shot", "list_send", "shot", "send", "fate", "take_back")), len(fake_api.REPORTS)), (True, sent),
      "no extras: nothing sent to UEX")
check("UEX" in sightings.says({"side": "sell", "rows": [{"sure": True}], "place": L3}), False, "and its note doesn't mention it")
web_apps.extras.on = lambda: True

# the reader, on a drawn terminal
try:
    from PIL import ImageDraw, ImageFont
    face = subprocess.run(["fc-match", "-f", "%{file}", "monospace:bold"], capture_output=True, text=True).stdout or "DejaVuSansMono-Bold.ttf"
    font = lambda s: ImageFont.truetype(face, s)       # noqa: E731
    font(20)
except (OSError, ImportError):
    font = None
if font and shop_reader.scan_reader.tesseract():
    im = Image.new("RGB", (1600, 1100), (12, 14, 18))
    g = ImageDraw.Draw(im)
    text = lambda x, y, s, t, c=(225, 235, 240), a="la": g.text((x, y), t, c, font(s), a)      # noqa: E731
    text(900, 60, 18, "SHOP INVENTORY", (90, 200, 230))
    g.rectangle((895, 92, 1050, 135), fill=(40, 110, 140))
    text(918, 102, 18, "BUY")
    text(1075, 102, 18, "LOCAL MARKET VALUE")
    for y, n, s, pr, lv in ((210, "NITROGEN", "39", "2,561", "VERY LOW INVENTORY"), (380, "BERYL", "1,204", "19,000", "MAX INVENTORY")):
        text(985, y, 18, n, (90, 200, 230))
        text(985, y + 26, 13, lv, (60, 200, 120))
        text(1340, y - 4, 13, "SHOP QUANTITY", a="ra")
        text(1340, y + 16, 18, s + " SCU", a="ra")
        w = g.textlength(pr + "/SCU", font(14))
        g.ellipse((1340 - w - 13, y + 47, 1340 - w - 5, y + 55), outline=(225, 235, 240), width=2)
        text(1340, y + 43, 14, pr + "/SCU", a="ra")
    text(200, 300, 18, "CURRENT BALANCE 12,996,066")
    cut = real_panel(im)
    check(cut is not None and cut.width < 700, True, "the shop's panel is cut out")
    got = real_read(cut, {"106": "Nitrogen", "11": "Beryl"})
    check((got["side"], [(x["name"], x["price"], x["scu"], x["level"]) for x in got["rows"]]),
          ("buy", [("Nitrogen", 2561, 39, 2), ("Beryl", 19000, 1204, 7)]), "and read")
    check(real_panel(Image.new("RGB", (800, 600))), None, "no terminal, no panel")
else:
    print("skip the reader: no Tesseract or font here")

# Scans with no place join the ones just before or after them; a second reading doesn't lose the place
import json                 # noqa: E402
from unittest import mock   # noqa: E402
t0 = int(time.time()) - 3600


def group(*shots):
    """[(place, how many shots)] of the reports these make: (seconds after t0, place) each."""
    d = {f"s{i}.png": {"at": t0 + s, "place": place, "side": "sell", "missed": 0, "rows": [
        {"id_commodity": i, "name": str(i), "price": 1, "sure": True, "scu": 0, "level": 1}]} for i, (s, place) in enumerate(shots)}
    with mock.patch.object(sightings, "load", lambda: d):
        return [(x["place"], len(x["shots"])) for x in reversed(sightings.lists())]


check(group((0, "A"), (4, "A"), (10, "A"), (13, "")), [("A", 4)], "the last scan has no place: one report")
check(group((0, ""), (4, "A"), (8, "")), [("A", 3)], "nor the first: one report")
check(group((0, "A"), (600, "")), [("A", 1), ("", 1)], "ten minutes later it could be anywhere")
check(group((0, "A"), (30, "B")), [("A", 1), ("B", 1)], "two places stay two reports")
blank = "UEX_" + time.strftime("%Y%m%d_%H%M%S", time.localtime(t0)) + ".png"
Image.new("RGB", (80, 60)).save(os.path.join(uex.SHOTS, blank))
shop_reader.read = lambda img, c: {"side": "sell", "rows": [], "missed": 0}
sightings.take(blank, "A", {})
sightings.take(blank, "", {})
with open(sightings.FILE, encoding="utf-8") as f:
    check(json.load(f)[blank]["place"], "A", "read again by the window, it keeps its place")

# MIC-L1, 23 Dec 2026: a picture read into its name, and a bar read into its stock level
seen = [(121, 771, 752, 79, "& MEDICAL SUPPLIES"), (1058, 815, 1230, 42, "95 SCU"), (245, 842, 707, 44, "g VERY LOW INVENTORY"),
        (287, 1038, 429, 41, "SCRAP"), (247, 1079, 661, 71, "| MEDIUM INVENTORY"), (1030, 1080, 1233, 42, "806 SCU"),
        (289, 1303, 518, 42, "ASTATINE"), (1031, 1346, 1235, 42, "474 SCU"), (247, 1369, 592, 48, "g LOW INVENTORY")]
# a price line cut off by the bottom of the list (Everus Harbor, 24 Dec 2026: Dolivine at 150,000 read as 1, twice)
lines = [{"name": n, "tall": t} for n, t in (("Waste", .61), ("Stims", .6), ("Hydrogen", .59), ("Dolivine", .44))]
check([r["name"] for r in shop_reader._whole(lines)], ["Waste", "Stims", "Hydrogen"], "a cut-off line is left out")
check([r["tall"] for r in shop_reader._whole([{"tall": .5}] * 4)], [.5] * 4, "smaller writing isn't taken for cut off")
check(shop_reader._whole([{"tall": .44}]) + shop_reader._whole([]), [], "a cut-off line on its own is left out too")
bar = Image.new("RGB", (60, 50))
for x in (5, 20, 35):
    bar.paste((255, 255, 255), (x, 10, x + 8, 40))
check((shop_reader._height(bar, (0, 0, 60, 50)), shop_reader._height(bar, (0, 0, 60, 25))), (.6, .6), "a line's height is a share of its box")
check(shop_reader._height(Image.new("RGB", (60, 50)), (0, 0, 60, 50)), 0, "nothing there: no height")

with mock.patch.multiple(shop_reader, _twice=lambda *a: (9, True), _strip=lambda *a: None, _price=lambda *a: (5, True), _height=lambda *a: .6):
    got = {}
    missed = shop_reader._rows(None, seen, {n.upper(): (i, n) for i, n in enumerate(("Medical Supplies", "Scrap", "Astatine"))}, (50, 74, 471 / 440), got, False)
check((missed, [(r["name"], r["level"]) for r in got.values()]), (0, [("Medical Supplies", 2), ("Scrap", 4), ("Astatine", 3)]), "every line found, with its stock level")

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
