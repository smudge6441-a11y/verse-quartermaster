"""Refinery jobs from screenshots: Tesseract reads a screenshot of a refinery terminal's work order, and the job
goes on the Refinery jobs page without typing it in. The game doesn't log refinery work orders or send them in its
telemetry, so the screen is the only place they show.

Read from the work order (PROCESSING) screen: the refinery's station, each material with the cSCU it yields,
and the time remaining. The input and cost aren't on that screen. A screenshot taken on the SETUP screen, before
Confirm, adds that order too, with its cost and method: if you then cancel it, delete the job."""

import difflib
import io
import os
import re
import subprocess

import parts
import scan_reader
from refinery import METHODS

IMAGES = (".png", ".jpg", ".jpeg", ".bmp")
MOST = 10_000_000  # cSCU: anything over 100,000 SCU is two columns' numbers read as one
TALL = 2600        # a screenshot is read at this height, which makes the terminal's small text about 30 px tall
_SC = os.path.expanduser("~/Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen")
FOLDERS = [os.path.join(_SC, "LIVE", "screenshots"), os.path.join(_SC, "LIVE", "ScreenShots"),
           os.path.join(_SC, "PTU", "screenshots"), os.path.join(_SC, "PTU", "ScreenShots"),
           os.path.join(_SC, "HOTFIX", "screenshots"), os.path.join(_SC, "HOTFIX", "ScreenShots"),
           os.path.expanduser("~/Pictures/Screenshots")]      # the last is Spectacle's


def ocr(path, crop=None, scale=1):
    """The lines of text Tesseract reads in an image, each (x, y, right edge, height, text); [] if it can't.
    With crop (x, y, width, height), just that part, scaled up by scale; its lines are in the crop's own pixels
    (scaled): zoomed() puts them back in the screenshot's."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    exe = scan_reader.tesseract()
    if not exe:
        return []
    try:
        with Image.open(path) as im:
            img = im.convert("L")
    except OSError:
        return []
    if crop:
        x, y, w, h = (int(v) for v in crop)
        img = img.crop((x, y, x + w, y + h))
        up = max(1, min(3, 12000 / (max(img.size) * scale)))
    else:
        up = min(TALL / img.height, 12000 / img.width)
        scale = 1
    img = img.resize((round(img.width * scale * up), round(img.height * scale * up)), Image.LANCZOS)
    # Take away the background: the glow on the terminal's glass hides the station's name otherwise
    img = ImageChops.subtract(img, img.filter(ImageFilter.BoxBlur(77)))
    img = ImageOps.invert(ImageOps.autocontrast(img, cutoff=(0, 1)))
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    try:       # one thread at the lowest priority: the game is running
        r = subprocess.run(["nice", "-n", "19", exe, "stdin", "stdout", "--psm", "11", "tsv"], input=buf.getvalue(),
                           env=parts.tess_env(), capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return []
    return [(round(a / up), round(b / up), round(c / up), max(1, round(d / up)), t)
            for a, b, c, d, t in tsv_lines(r.stdout.decode("utf-8", "replace"))]


def tsv_lines(tsv):
    """Tesseract's words as lines (x, y, right edge, height, text). A gap wider than the text is tall by half
    again splits a line: the terminal's columns sit side by side."""
    rows = {}
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        x, y, w, h = (int(v) for v in f[6:10])
        rows.setdefault(tuple(f[1:5]), []).append((x, y, x + w, h, f[11].strip()))
    out = []
    for words in rows.values():
        cur = None
        for x, y, x2, h, t in sorted(words):
            if cur and x - cur[2] <= 1.5 * max(h, cur[3]):
                bottom = max(cur[1] + cur[3], y + h)
                top = min(cur[1], y)
                cur = [cur[0], top, x2, bottom - top, cur[4] + " " + t]
                continue
            if cur:
                out.append(tuple(cur))
            cur = [x, y, x2, h, t]
        out.append(tuple(cur))
    return sorted(out, key=lambda ln: (ln[1], ln[0]))


def folders():
    """Where screenshots land: the game's own folders and the desktop's. Each once, if it's there."""
    seen, keep = set(), []
    for d in FOLDERS:
        n = os.path.realpath(d)
        if n not in seen and os.path.isdir(d):
            seen.add(n)
            keep.append(d)
    return keep


def new_images(dirs, since):
    """[(mtime, path)] of images in dirs newer than since, oldest first."""
    out = []
    for d in dirs:
        try:
            for e in os.scandir(d):
                if e.is_file() and e.name.lower().endswith(IMAGES):
                    t = e.stat().st_mtime
                    if t > since:
                        out.append((t, e.path))
        except OSError:
            continue
    return sorted(out)


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


# Two-part times may have the OCR's slips in them ("lh 59m" for 1h 59m)
TIME = re.compile(r"\b([\dlIOo]+)\s*d\s*([\dlIOo]+)\s*h\b|\b([\dlIOo]+)\s*h\s*([\dlIOo]+)\s*m\b|^\s*(\d+)\s*m\s*$")


def _seconds(text):
    """Seconds in a time the refinery shows ("46h 54m", "2d 3h", "12m"), or None."""
    m = TIME.search(text)
    if not m:
        return None
    d, dh, h, hm, mins = (int(g.translate(str.maketrans("lIOo", "1100"))) if g else 0 for g in m.groups())
    return (d * 24 + dh + h) * 3600 + (hm + mins) * 60


def _number(text):
    """A whole number as the OCR reads it, with its usual slips (S for 5, O for 0, l for 1): int or None."""
    t = text.strip().replace(",", "")
    if not re.fullmatch(r"[\dSOoIl]+", t) or not re.search(r"\d", t):
        return None
    n = int(t.translate(str.maketrans("SOoIl", "50011")))
    return n if n < MOST else None


def _station(lines, refineries):
    """The UEX refinery terminal id whose station the screen names: (id, name) or ("", "")."""
    # Words on every refinery's screen never name the station: "PROCESSING" is in "Refinement Processing - MIC-L2"
    def short(t):       # "Station" is on every screen too ("STATION PROFILE")
        return re.sub(r"station$", "", _norm(t))

    head = [short(ln[4]) for ln in lines
            if not re.search(r"REFINERY SYSTEM|REFINEMENT|PROCESSING|PROFILE|MODULE|USER|FUNDS", ln[4], re.I)]
    best, score = ("", ""), (0.0, 0)
    for tid, r in refineries.items():
        name = re.sub(r"^Refinement (Center|Processing)\s*-\s*", "", r.get("name") or "", flags=re.I)
        for c in {short(r.get("place") or ""), short(name)} - {""}:
            for n in head:
                if len(n) < 4:
                    continue
                whole = c in n or (n in c and len(n) >= 5)
                # the longest name found wins a tie
                s = (1.0 if whole else difflib.SequenceMatcher(None, c, n).ratio(), min(len(c), len(n)))
                if s > score:
                    best, score = (tid, r.get("name") or r.get("place")), s
    return best if score[0] >= 0.75 else ("", "")


def settle(order, refineries, here):
    """Use where the game says you are (names from the system down) for what the screen leaves open: the same
    gateway name is in two systems, and a station's name may not have been read. The order is changed."""
    here = [n for n in here or [] if n]
    if not here:
        return
    system = here[0].removesuffix(" System")
    local = {k: r for k, r in refineries.items() if r.get("system") == system}
    r = refineries.get(order["refinery"])
    if r and order["refinery"] not in local:
        tid = next((k for k, o in local.items() if o.get("name") == r.get("name")), None)
        if tid:
            order["refinery"] = tid
    elif not r:
        order["refinery"], order["where"] = _station([(0, 0, 1, 1, n) for n in here[1:]], local)


# The rows' header on a PROCESSING column: "MATERIALS YIELDED (CSCU)", read as "TERLALS YIELDED CCSCU)" and the like
ROWS_HEAD = re.compile(r"^[A-Za-z].{6,}[(C]\s*c?scu", re.I)
TOTAL = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*.?scu\W?\s*$", re.I)    # a column's big total: "10671.78cscu"
ZOOM = 3


def rows_strip(lines):
    """The part of the screen holding the work orders' material rows (x, y, width, height), or None: from the rows'
    headers down to the columns' big YIELD totals, across every PROCESSING column."""
    heads = [ln for ln in lines if ROWS_HEAD.match(ln[4])]
    if not heads:
        return None
    xs = sorted(h[0] for h in heads)
    step = min((b - a for a, b in zip(xs, xs[1:]) if b - a > 100), default=500)
    x0, x1 = xs[0] - 20, xs[-1] + step
    y0 = min(h[1] for h in heads) - 10
    foot = [ln[1] for ln in lines if ln[1] > y0 + 30 and x0 <= ln[0] <= x1 and TOTAL.match(ln[4])]
    y1 = min(foot) - 5 if foot else y0 + 250
    return (x0, y0, x1 - x0, y1 - y0)


def zoomed(lines, crop, scale, zlines):
    """lines with the crop's part swapped for zlines (that part read again, scaled up), in the screenshot's pixels.
    Words the OCR split on one row ("CONSTRUCTION" | "MATERIALS 11664") are joined back into one line."""
    cx, cy, cw, ch = crop
    back = [(round(cx + x / scale), round(cy + y / scale), round(cx + x2 / scale), max(1, round(h / scale)), t)
            for x, y, x2, h, t in zlines]
    joined = []
    for ln in sorted(back, key=lambda ln: ln[0]):
        for i, j in enumerate(joined):
            if abs((j[1] + j[3] / 2) - (ln[1] + ln[3] / 2)) <= max(j[3], ln[3]) * 0.5 \
                    and 0 <= ln[0] - j[2] <= max(j[3], ln[3]) * 1.2:
                joined[i] = (j[0], min(j[1], ln[1]), ln[2], max(j[3], ln[3]), j[4] + " " + ln[4])
                break
        else:
            joined.append(ln)
    keep = [ln for ln in lines if not (cx <= ln[0] and ln[2] <= cx + cw and cy <= ln[1] and ln[1] + ln[3] <= cy + ch)]
    return keep + joined


def read(path, refineries, materials, lines=None, zoom=None):
    """parse() for a screenshot file. When a work order's rows were too small to read (a wide screen), its yield
    would only be what's been refined so far: the rows are read again, scaled up, and that's used if it's better.
    lines and zoom (crop, scale) -> zoomed lines stand in for the OCR (the tests)."""
    lines = ocr(path) if lines is None else lines
    orders = parse(lines, refineries, materials)
    if not any(o.get("partial") for o in orders):
        return orders
    strip = rows_strip(lines)
    if not strip:
        return orders
    # What the OCR makes of small text changes with the exact strip, so a few heights are tried: just the first
    # rows, a little more, then all of it. Each order takes the first full reading it gets
    x, y, w, h = strip
    for crop in dict.fromkeys((x, y, w, min(hh, h)) for hh in (120, 60, h)):
        scale = round(min(ZOOM, 9999 / max(crop[2], crop[3])), 3)
        zlines = zoom(crop, scale) if zoom else ocr(path, crop, scale)
        better = parse(zoomed(lines, crop, scale, zlines), refineries, materials) if zlines else []
        if len(better) != len(orders):
            continue
        for i, (o, b) in enumerate(zip(orders, better)):
            if o.get("partial") and not b.get("partial"):
                orders[i] = dict(b, left=b["left"] if b["left"] is not None else o["left"])
        if not any(o.get("partial") for o in orders):
            break
    return orders


def parse(lines, refineries, materials):
    """The refinery work orders on a screenshot, from its text and where each piece is: [] if it isn't a
    refinery's screen. Each: {"refinery": UEX terminal id or "", "where", "items": [{"mat", "name", "scu"}],
    "left": seconds or None}. The screen has a column for each work order: a refined material's name, the cSCU
    it yields just to its right, and the column's TIME REMAINING below. A filled-in SETUP column (an order not
    confirmed yet) comes last, with "setup": True and its "cost" and "method" too (see _setup)."""
    if lines and isinstance(lines[0], str):       # text alone: one column, in reading order
        lines = [(0, i * 10, 100, 8, t) for i, t in enumerate(lines)]
    text = " ".join(ln[4] for ln in lines).upper()
    if not ("REFINERY" in text and ("REFINEMENT" in text or "WORK ORDER" in text)):
        return []
    setup, col = _setup(lines, materials)
    if col:
        lines = [ln for ln in lines if not (col[0] <= ln[0] and ln[2] <= col[1])]
    out = _processing(lines, refineries, materials)
    if setup:
        tid, where = _station(lines, refineries)
        out.append(dict(setup, refinery=tid, where=where))
    return out


def _raw_to_refined(raw, names):
    """The refined material a SETUP row's raw material becomes: "GOLD (ORE)" -> Gold, "CONSTRUCTION Pl" (cut
    short) -> Construction Materials. The longest shared start wins, if it's a clear winner of 4 letters or more."""
    r = _norm(re.sub(r"\((ore|raw)\)?", "", raw, flags=re.I))
    scored = sorted(((len(os.path.commonprefix([r, n])), n) for n in names), reverse=True)
    if not scored or scored[0][0] < 4 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return names[scored[0][1]]


def _setup(lines, materials):
    """The SETUP column's order, if it's filled in: ({"items", "left", "cost", "method", "setup": True}, (left x,
    right x)), or (None, (left x, right x)) when it's empty, or (None, None) with no SETUP column. Its rows are raw
    materials, with the cSCU they yield under YIELD; PROCESSING TIME and TOTAL COST are at its foot."""
    head = next((ln for ln in lines if ln[4].strip().upper() == "SETUP"), None)
    if not head:
        return None, None
    # The column ends at the SETUP title's right edge and is as wide as the gap between two columns' titles
    procs = sorted(ln[2] for ln in lines if ln[4].strip().upper() == "PROCESSING" and abs(ln[1] - head[1]) < 40)
    width = procs[1] - procs[0] if len(procs) > 1 else (abs(head[2] - procs[0]) or 500 if procs else 500)
    col = (head[2] - width, head[2] + 30)
    mine = [ln for ln in lines if col[0] <= ln[0] and ln[2] <= col[1]]
    sel = next((ln for ln in mine if "MATERIALS SELECTED" in ln[4].upper()), None)
    # the YIELD heading, or its share of a run-together "QTY YIELD"
    yld = next(((x2 - (x2 - x) * 5 // len(t.strip()), y, x2, h, "YIELD") for x, y, x2, h, t in mine
                if sel and t.strip().upper().endswith("YIELD") and abs(y - sel[1]) < 15), None)
    foot = next((ln for ln in mine if "TOTAL COST" in ln[4].upper()), None)
    if not (sel and yld):
        return None, col
    bottom = foot[1] if foot else 10 ** 6
    names = {_norm(n): (mid, n) for mid, n in materials}
    items = {}
    for x, y, x2, h, t in mine:
        if not (sel[1] + sel[3] < y < bottom) or not re.match(r"^\s*[A-Za-z]{3}", t) or x > yld[0]:
            continue
        hit = _raw_to_refined(t, names)
        # its yield: the number under YIELD on the same row
        n = next((_number(lt) for lx, ly, lx2, lh, lt in mine if yld[0] - 10 <= (lx + lx2) / 2 <= yld[2] + 10
                  and abs((ly + lh / 2) - (y + h / 2)) <= max(h, lh) * 0.7 and _number(lt)), None)
        if hit and n:
            it = items.setdefault(hit[0], {"mat": hit[0], "name": hit[1], "scu": 0})
            it["scu"] = round(it["scu"] + n / 100, 2)
    if not items:
        return None, col
    below = lambda word: [ln for ln in mine if foot and ln[1] >= foot[1] - 5 and word(ln[4])]  # noqa: E731
    times = below(lambda t: _seconds(t) is not None)
    costs = below(lambda t: re.fullmatch(r"[\d,]+(\.\d+)?", t.strip()) is not None)
    method = next((m for ln in mine for m in METHODS if _norm(m) == _norm(ln[4])
                   or difflib.SequenceMatcher(None, _norm(m), _norm(ln[4])).ratio() > 0.85), "")
    return {"items": list(items.values()), "left": _seconds(times[0][4]) if times else None,
            "cost": round(float(costs[0][4].replace(",", ""))) if costs else 0, "method": method,
            "setup": True}, col


def _processing(lines, refineries, materials):
    """The confirmed work orders: the PROCESSING columns (see parse)."""
    names = {_norm(n): (mid, n) for mid, n in materials}
    found = []          # (x, y, h, mat, name, cSCU, partial)
    for x, y, x2, h, t in lines:
        # A letter the OCR can't place comes out as junk ("MATEF�ALS"): a letter it is, so the name goes on
        t = re.sub(r"[^\x20-\x7e]", "x", t)
        t = re.sub(r"^[^A-Za-z]{1,3}\s+(?=[A-Za-z]{4})", "", t)     # the row's icon, read as "@" or the like
        # The name (letters and spaces, as long as it goes), then maybe the cSCU it yields on the same line
        m = re.match(r"^\s*([A-Za-z][A-Za-z ()'.-]*[A-Za-z)])(?:\s+(\d[\dSOoIl,]+))?", t)
        if not m:
            continue
        # Close enough for the OCR's slips ("MATERmLS"), not so close that the SETUP column's raw "CONSTRUCTION S..."
        # (salvage, cut short) passes for the refined Construction Materials
        hit = difflib.get_close_matches(_norm(m.group(1)), list(names), n=1, cutoff=0.85)
        if not hit:
            continue
        mid, name = names[hit[0]]
        # The row's numbers left to right: YIELD, TO DO, DONE. The OCR sometimes runs the yield into the name and
        # drops it, but the yield is always TO DO + DONE, so two numbers alone are those
        nums = [_number(m.group(2))] if m.group(2) and _number(m.group(2)) is not None else []
        nums_on_name = bool(nums)
        nums += [_number(lt) for lx, ly, _lx2, lh, lt in sorted(lines)
                 if lx >= x2 - 5 and lx - x2 < (x2 - x) * 1.2 and _number(lt) is not None
                 and abs((ly + lh / 2) - (y + h / 2)) <= max(h, lh) * 0.7]
        # Two numbers: YIELD and TO DO are close (TO DO only goes down as the job runs), TO DO and DONE aren't
        # until the job is half done, so a second number under half the first is DONE
        # A number on the name's own line is the YIELD itself, whatever else was (mis)read beside it
        two_done = not nums_on_name and len(nums) == 2 and (nums[1] < nums[0] * 0.5 or nums[1] > nums[0])
        n = 0 if not nums else nums[0] + nums[1] if two_done else nums[0]
        # A second number between half and nearly all of the first could be either. The yield is at least the first,
        # so it's marked partial, and read() looks again closer up
        unsure = not nums_on_name and len(nums) == 2 and nums[0] * 0.5 <= nums[1] < nums[0] * 0.95
        found.append((x, y, h, mid, name, n, unsure))
    # On a wide screen the row's numbers are often too small to read, but the column's big YIELD total
    # ("10671.78 cSCU", read as "10671.78cscu" or "10368escu") is. That total is what's been refined SO FAR (the
    # row's DONE), not what the order will yield, so it's only the full yield once the order is COMPLETED. It's
    # used, marked partial, when the column has only that one material (the material line nearest above and to
    # its left), and read() then tries the rows again scaled up
    totals = [(x, y, float(m.group(1).replace(",", ""))) for x, y, _x2, _h, t in lines if (m := TOTAL.match(t))]
    for tx, ty, val in totals:
        if val >= MOST:
            continue
        above = [f for f in found if f[1] < ty and f[0] <= tx]
        if not above:
            continue
        owner = max(above, key=lambda f: f[0])
        column = [f for f in above if abs(f[0] - owner[0]) < 150]
        # a finished order ("WORK ORDER COMPLETE", "02 // RESULTS" below its total) has refined it all
        done = any(ly > ty and abs(lx - owner[0]) < 300 and re.search(r"COMPLETE|RESULTS", lt, re.I)
                   for lx, ly, _lx2, _lh, lt in lines)
        if len(column) == 1 and not owner[5]:
            found[found.index(owner)] = owner[:5] + (val, not done)
    found = [f for f in found if f[5]]
    if not found:
        return []
    # Each work order's column has its own TIME REMAINING below its materials, at the column's right edge: a
    # material goes with the first one that ends to its right, and before the next column of materials starts, so
    # orders side by side stay apart, with a finished one (no time) among them too
    times = [(x2, y, _seconds(t)) for _x, y, x2, _h, t in lines if _seconds(t) is not None]
    orders = {}
    for f in sorted(found):
        after = min((g[0] for g in found if g[0] > f[0] + 150), default=float("inf"))
        right = [t for t in times if t[1] > f[1] and f[0] < t[0] < after]
        # No time read for it (a COMPLETED order has none, and the OCR misses some): its column is the material
        # lines starting near its own
        key = min(right, key=lambda t: t[0]) if right else \
            next((k for k, fs in orders.items() if k[0] == "col" and abs(fs[0][0] - f[0]) < 150), ("col", f[0]))
        orders.setdefault(key, []).append(f)
    tid, where = _station(lines, refineries)
    out = []
    for key, fs in sorted(orders.items(), key=lambda kv: kv[1][0][0]):
        items = {}
        for _x, _y, _h, mid, name, n, part in fs:
            items.setdefault(mid, dict({"mat": mid, "name": name, "scu": round(n / 100, 2)},
                                       **({"partial": True} if part else {})))
        order = {"refinery": tid, "where": where, "items": list(items.values()),
                 "left": None if key[0] == "col" else key[2]}
        if any(it.get("partial") for it in order["items"]):
            order["partial"] = True
        out.append(order)
    return out


PAID_WITHIN = 180       # seconds before the screenshot that the job's payment is looked for


def paid(jobs, job, changes, shot_time):
    """What a job just added from a screenshot cost: the one spend in the minutes before it that isn't another
    job's. Sets its cost and returns True; with no spend, or several, it's left for the user to fill in."""
    if job.get("cost"):
        return False
    used = {j.get("paid_at") for j in jobs}
    near = [c for c in changes if c[1] < 0 and shot_time - PAID_WITHIN <= c[0] <= shot_time and c[0] not in used]
    if len(near) != 1:
        return False
    job["cost"], job["paid_at"] = -near[0][1], near[0][0]
    return True


SAME_JOB = 600          # seconds two readings of one job's ready time can be apart


def known(jobs, order, shot_time):
    """The job, collected or not, an order is when its screenshot is read again: the same refinery and materials,
    ready at the same time. The amounts don't count: they may have been put right by hand since. Or None."""
    if order["left"] is None:
        return None
    mats, ready = {it["mat"] or it["name"] for it in order["items"]}, shot_time + order["left"]
    return next((j for j in jobs if abs(j.get("ready", 0) - ready) <= SAME_JOB
                 and {it.get("mat") or it["name"] for it in j["items"]} == mats
                 and (not order["refinery"] or not j.get("refinery") or j["refinery"] == order["refinery"])), None)


def upsert(jobs, order, shot_time, new_id):
    """Adds the order to jobs, or updates the job it is: one not collected at the same refinery with the same
    materials, where each amount matches or wasn't known. Returns (job, "added" / "updated" / "same")."""
    ready = shot_time + order["left"] if order["left"] is not None else None
    want = {it["mat"] or it["name"]: it for it in order["items"]}

    def same_place(j):
        if order["refinery"] and j.get("refinery"):
            return j["refinery"] == order["refinery"]      # two gateways can share a name
        a, b = _norm(j.get("where", "")), _norm(order["where"])
        return bool(a and b and (a in b or b in a))

    def other_time(j):
        """A job from a screenshot that's ready at quite another time: another job, though the amounts match.
        Not if its time wasn't read then (it's "ready" from the start), or was a SETUP screen's estimate."""
        return ready is not None and not order.get("setup") and j.get("note") == "From a screenshot" \
            and j.get("ready") != j.get("start") and abs(j.get("ready", 0) - ready) > SAME_JOB

    for j in jobs:
        if j.get("done") or not same_place(j) or other_time(j):
            continue
        have = {it.get("mat") or it["name"]: it for it in j["items"]}
        if set(have) != set(want) and have:
            continue
        # Within 0.5% is the same (the OCR's slips). An amount marked partial (refined so far, from a wide screen's
        # column total) only grows: a bigger reading later, or the full yield, is the same job
        def near(a, b):
            return abs(a - b) <= max(0.01, 0.005 * max(a, b))

        def same(old, new):
            return near(old["scu"], new["scu"]) or (old.get("partial") and new["scu"] >= old["scu"] - 0.01) \
                or (new.get("partial") and new["scu"] <= old["scu"] + 0.01)
        if any(have.get(k) and have[k]["scu"] and not same(have[k], it) for k, it in want.items()):
            continue
        fill = {k: order[k] for k in ("cost", "method") if order.get(k) and not j.get(k)}
        # a SETUP shot's time runs from before Confirm: it never moves a job already listed
        late = bool(order.get("setup"))
        # a partial reading never overwrites a full one
        want = {k: have[k] if it.get("partial") and have.get(k) and have[k]["scu"] and not have[k].get("partial")
                else it for k, it in want.items()}
        changed = (not have or any(not have[k]["scu"] or have[k]["scu"] != it["scu"]
                                     or bool(have[k].get("partial")) != bool(it.get("partial"))
                                     for k, it in want.items()) or fill
                   or (ready is not None and not late and abs(j.get("ready", 0) - ready) > 120))
        if not changed:
            return j, "same"
        j["items"] = list(want.values())
        j.update(fill)
        if ready is not None and not late:
            j["ready"] = ready
        return j, "updated"
    job = {"id": new_id, "refinery": order["refinery"], "where": order["where"], "system": "",
           "method": order.get("method", ""), "items": list(want.values()), "cost": order.get("cost", 0),
           "note": "From a screenshot" + (" (setup)" if order.get("setup") else ""),
           "start": shot_time, "done": False, "ready": ready if ready is not None else shot_time}
    jobs.append(job)
    return job, "added"
