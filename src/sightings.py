"""What you've seen at commodity terminals: each --terminal screenshot (terminal_shot.py) read by shop_reader, with where you
were. Trade routes use it over older reports, and the UEX… window sends it as a report once you've checked it.
The screenshot stays where it was; the cut-out shop panel is kept beside it, in SHOTS/Kiosk."""
import json
import os
import re
import threading
import time
from datetime import datetime

import shop_reader
import extras
import uex_report as uex

FILE = os.path.expanduser("~/.local/share/sc-planner/game/sightings.json")
KIOSK = os.path.join(uex.SHOTS, "Kiosk")
KEEP_S = 7 * 86400
TOGETHER_S = 1800       # screenshots of one place this close together make one report
SAME_VISIT_S = 120      # one with no place is from the same terminal as another this close to it

_lock = threading.RLock()


def load():
    """{screenshot's name: {"at", "place", "side", "rows", "missed"}}"""
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(FILE + ".tmp", FILE)


def mtime():
    try:
        return os.stat(FILE).st_mtime
    except OSError:
        return 0


def _taken(path):
    """When a screenshot was taken: from its name, or its file's time."""
    if m := re.search(r"_(\d{8}_\d{6})\.\w+$", path):
        try:
            return int(datetime.strptime(m[1], "%Y%m%d_%H%M%S").timestamp())
        except ValueError:
            pass
    return int(os.stat(path).st_mtime)


def kiosk(name):
    return os.path.join(KIOSK, os.path.splitext(os.path.basename(name))[0] + ".jpg")


def take(name, place, commodities):
    """Read SHOTS/name and keep what it says. Returns its record; "side" is "" when there's no shop list in it."""
    from PIL import Image
    name = os.path.basename(name)
    path = os.path.join(uex.SHOTS, name)
    with Image.open(path) as im:
        img = im.convert("RGB")
    got, cut = {"side": "", "rows": [], "missed": 0}, shop_reader.panel(img)
    if cut:
        got = shop_reader.read(cut, commodities)
        os.makedirs(KIOSK, exist_ok=True)
        cut.save(kiosk(name), "JPEG", quality=92)
    rec = {"at": _taken(path), "place": place or "", **got}
    with _lock:
        d = {k: r for k, r in load().items() if time.time() - r["at"] < KEEP_S}
        # the UEX… window reads it too when it's opened before this is done, not knowing the place
        rec["place"] = rec["place"] or d.get(name, {}).get("place", "")
        d[name] = rec
        _save(d)
    return rec


def unread(now=None):
    """Names of the last three days' screenshots that haven't been read."""
    import refscreen
    have = load()
    return [n for _t, p in refscreen.new_images([uex.SHOTS], (now or time.time()) - uex.KEEP_S) if (n := os.path.basename(p)) not in have]


def says(rec):
    """What a screenshot gave, for the desktop's note afterwards."""
    if not rec["side"]:
        return "No shop list found in it. Face the terminal, with the shop's list in view."
    n, unsure = len(rec["rows"]), sum(not r["sure"] for r in rec["rows"])
    return (f"Read {n} {'price' if n == 1 else 'prices'}" + (f" at {rec['place']}" if rec["place"] else "")
            + (f", {unsure} to check" if unsure else "") + (". Send them from UEX… in Quartermaster." if extras.on() else ". Your trade routes use them now."))


def lists(now=None):
    """The screenshots as reports, newest first: [{"key", "at", "place", "shots": [names], "missed", "rows": [{"id_commodity",
    "name", "side", "price", "sure", "scu", "level"}]}]. A commodity in two of them counts once, as last seen."""
    now, out, gone = now or time.time(), [], {r["at"] for r in uex.sent().values()}
    for name, r in sorted(load().items(), key=lambda kv: kv[1]["at"]):
        if not r["rows"] or now - r["at"] > uex.KEEP_S:
            continue
        last = out[-1] if out else None
        if last and r["at"] - last["last"] <= SAME_VISIT_S and not (last["place"] and r["place"]):
            place = last["place"] or r["place"]
            last["place"], r = place, dict(r, place=place)
        if not last or last["place"] != r["place"] or r["at"] - last["last"] > TOGETHER_S \
                or (last["at"] in gone and r["at"] - last["last"] > 60):       # that report has been sent: this is a new look
            last = {"key": name, "at": r["at"], "place": r["place"], "shots": [], "missed": 0, "rows": {}}
            out.append(last)
        last["last"] = r["at"]
        last["shots"].append(name)
        last["missed"] += r["missed"]
        for row in r["rows"]:
            k = (r["side"], row["id_commodity"])
            old = last["rows"].pop(k, None)
            sure = row["sure"] or bool(old and old["sure"] and old["price"] == row["price"])
            last["rows"][k] = dict(row, side=r["side"], sure=sure, at=r["at"])
    return [dict(x, rows=list(x["rows"].values())) for x in reversed(out)]


def terminals(lst, terminals, prices):
    """Ids of the terminals a list can be from, the one trading most of it first."""
    at = uex.terminals_at({"where": lst["place"]}, terminals)
    known = {(p["terminal"], p["commodity"]) for p in prices}
    return sorted(at, key=lambda t: -sum((t, str(r["id_commodity"])) in known for r in lst["rows"]))


def apply(d):
    """Put what you saw over older reports in d.prices. A price the reader wasn't sure of waits until you've checked it
    (checked()): the old one stays, with its own date."""
    rows = {(p["terminal"], p["commodity"]): p for p in d.prices}
    for lst in reversed(lists()):
        tid = next(iter(terminals(lst, d.terminals, d.prices)), None)
        for r in lst["rows"]:
            p = rows.get((tid, str(r["id_commodity"])))
            if not p or r["at"] <= p["updated"] or p[r["side"]] <= 0:
                continue
            p.setdefault("reported", [p["buy"], p["sell"]])        # what others said, for the UEX… window
            if r["side"] == "buy":
                p.update(stock=r["scu"], level=r["level"])
            else:
                p.update(sell_level=r["level"])
            if r["sure"]:
                p.update({r["side"]: r["price"], "updated": r["at"], "source": "You"})


def checked(names, rows):
    """You sent these lines, so you've checked them: they're what the terminal said."""
    right = {(r["side"], r["id_commodity"]): r for r in rows}
    with _lock:
        d = load()
        for n in names:
            for row in d.get(n, {}).get("rows", []):
                if r := right.get((d[n]["side"], row["id_commodity"])):
                    row.update(price=r["price"], scu=r["scu"], level=r["level"], sure=True)
        _save(d)


def picture(names):
    """The shop panels of these screenshots, side by side, as uex.picture gives them."""
    import tempfile
    from PIL import Image
    ims = [Image.open(kiosk(n)).convert("RGB") for n in names if os.path.exists(kiosk(n))]
    if not ims:
        return ""
    out, x = Image.new("RGB", (sum(i.width for i in ims), max(i.height for i in ims))), 0
    for i in ims:
        out.paste(i, (x, 0))
        x += i.width
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        out.save(f.name)
        return uex.picture(f.name)
