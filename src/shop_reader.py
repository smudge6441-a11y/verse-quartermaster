"""Reads a commodity terminal's shop list from a screenshot (see terminal_shot.py): each commodity
with its price per SCU, the SCU shown and the stock level. Tesseract finds the SHOP INVENTORY panel, the picture is
cut down to it, and the panel is read again larger. The cut is also what goes to UEX: the balance and your own cargo
are outside it. Lines cut off by the top or bottom of the list are left out: scroll and take another."""
import difflib
import os
import re
import subprocess

import scan_reader
from refscreen import tsv_lines

LOOKALIKE = str.maketrans("OoIl", "0011")
HEAD = 440              # the panel is read with its heading this many px wide
LEVELS = (("very low", 2), ("very high", 6), ("out of stock", 1), ("maximum", 7), ("max", 7), ("medium", 4), ("low", 3), ("high", 5))


def _tesseract(img, psm, *more):
    """TSV of an image, one thread at low priority: the game may be running."""
    import io
    exe = scan_reader.tesseract()
    if not exe:
        return ""
    buf = io.BytesIO()
    img.save(buf, "PNG")
    try:
        r = subprocess.run([exe, "-", "-", "--psm", str(psm), *more, "tsv"], input=buf.getvalue(), capture_output=True, timeout=40,
                           env=dict(os.environ, OMP_THREAD_LIMIT="1"), preexec_fn=lambda: os.nice(15))
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace")


def _like(a, b):
    return difflib.SequenceMatcher(None, a.upper(), b).ratio()


def _heading(lines):
    """The SHOP INVENTORY line: (x, y, width), or None."""
    best = max(((_like(t, "SHOP INVENTORY"), x, y, x2 - x) for x, y, x2, _h, t in lines), default=(0,))
    return best[1:] if best[0] > 0.8 else None


def panel(img):
    """The shop's side of the terminal, cut out of a screenshot, or None when there's no terminal in it."""
    from PIL import ImageOps
    grey = ImageOps.invert(img.convert("L"))
    for scale in (1, 1.6):
        g = grey if scale == 1 else grey.resize((round(img.width * scale), round(img.height * scale)))
        if h := _heading(tsv_lines(_tesseract(g, 11))):
            x, y, w = (v / scale for v in h)
            box = (x - .16 * w, y - .2 * w, x + 3.25 * w, y + 6.2 * w)
            return img.crop((max(0, round(box[0])), max(0, round(box[1])), min(img.width, round(box[2])), min(img.height, round(box[3]))))
    return None


def _number(text):
    t = re.sub(r"[^0-9]", "", text)
    return int(t) if t else None


def _bright(img):
    """Dark text on white, from the panel's light text on black. Its brightest colour counts, and dim text is lifted:
    the game greys the list when no ship is picked, or there's too little to buy."""
    from PIL import ImageChops, ImageOps
    r, g, b = img.convert("RGB").split()
    top = ImageChops.lighter(ImageChops.lighter(r, g), b)
    return ImageOps.invert(top.point([0 if v < 35 else min(255, round((v - 35) * 2.4)) for v in range(256)]))


def _twice(strip, pattern):
    """(the number pattern finds in a light-on-dark strip, whether both ways of reading it agreed), or None. It's read
    as a word and as a line, each at three sizes: a 5 can come out as a 9, and one digit as two."""
    from PIL import Image, ImageFilter, ImageOps
    seen = {8: [], 7: []}           # as one word, and as a line
    for scale, soft in ((2, 0), (1, 0), (3, 1.5)):
        im = ImageOps.invert(strip).resize((strip.width * scale, strip.height * scale), Image.LANCZOS)
        if soft:
            im = im.filter(ImageFilter.GaussianBlur(soft))
        for psm, got in seen.items():
            text = " ".join(ln[4] for ln in tsv_lines(_tesseract(ImageOps.expand(im, 20, 255), psm))).replace("@", "0")
            if (m := re.search(pattern, text, re.I)) and (n := _number(m[1].translate(LOOKALIKE))) is not None:
                got.append(n)
    every = seen[8] + seen[7]
    if not every:
        return None
    word, line = (max(got, key=got.count) if got else None for got in seen.values())
    return max(every, key=every.count), word == line        # all six vote; on a draw the words, which come first


def _strip(img, box):
    from PIL import ImageOps
    return ImageOps.autocontrast(img.crop(tuple(round(v) for v in box)).convert("L"))


def _price(img, box):
    """The number after the aUEC sign, as _twice gives it. Tesseract takes the sign for a digit, so the first mark in
    the line is left out."""
    strip = _strip(img, box)
    ink = [max(strip.crop((x, 0, x + 1, strip.height)).tobytes()) > 120 for x in range(strip.width)]
    marks, start = [], None
    for x, on in enumerate(ink + [False]):
        if on and start is None:
            start = x
        elif not on and start is not None:
            marks.append((start, x))
            start = None
    if len(marks) < 3:
        return None
    cut = strip.crop((max(0, (marks[0][1] + marks[1][0]) // 2), 0, strip.width, strip.height))
    got = _twice(cut, r"(\d{1,3}(?: ?[,.] ?\d{3})+|\d+)\s*/?\s*[S5$]")
    return got if got and got[0] else None


def _name(text, names):
    """The commodity a line names, or None."""
    t = re.sub(r"[^A-Z0-9 ()'-]", "", text.upper()).strip()
    if len(t) < 3:
        return None
    if t in names:
        return names[t]
    near = difflib.get_close_matches(t, names, 1, 0.8)
    return names[near[0]] if near else None


def _rows(big, lines, names, at, rows):
    """Add the commodities among lines to rows ({id: row}); returns how many it couldn't read whole."""
    (hx, hy, u), missed = at, 0
    for x, y, x2, h, t in lines:
        m = re.search(r"([\d,.OoIl]+)\s*[S5$]C[UO]\s*$", t)
        if not m or "/" in t or x < hx + 850 * u or y < hy + 250 * u:
            continue
        left = [(abs(ln[1] - y), ln) for ln in lines if ln[0] < hx + 420 * u and hx + 150 * u < ln[0] and -75 * u < ln[1] - y < 25 * u]
        found = next(((n, ln) for _d, ln in sorted(left) if (n := _name(ln[4], names))), None)
        if not found:
            missed += 1
            continue
        (cid, name), at = found
        if cid in rows:
            continue
        scu = _twice(_strip(big, (x - 14 * u, y - 5 * u, x2 + 10 * u, y + h + 10 * u)), r"([\d,.OoIl]+)\s*[S5$]C[UO]")
        below = " ".join(ln[4] for ln in lines if ln[0] < hx + 420 * u and 45 * u < ln[1] - at[1] < 115 * u).lower()
        level = next((n for word, n in LEVELS if word in below), 0)
        price = _price(big, (x2 - 330 * u, y + h + 18 * u, x2 + 12 * u, y + h + 72 * u))
        if not price or not scu:
            missed += 1
            continue
        rows[cid] = {"id_commodity": int(cid), "name": name, "price": price[0], "sure": price[1] and scu[1], "scu": scu[0],
                     "level": level if scu[0] else 1, "y": y}
    return missed


def read(img, commodities):
    """What a panel() lists: {"side": "buy" or "sell" (yours: buy = the shop sells it), "rows": [{"id_commodity",
    "name", "price", "sure" (both ways of reading its numbers agreed), "scu", "level"}], "missed": lines it couldn't read whole}. commodities: {id: name}."""
    from PIL import Image, ImageOps
    names = {n.upper(): (k, n) for k, n in commodities.items()}
    first = _heading(tsv_lines(_tesseract(_bright(img), 11)))
    if not first:
        return {"side": "", "rows": [], "missed": 0}
    up = HEAD / first[2]
    big = img.resize((round(img.width * up), round(img.height * up)), Image.LANCZOS)
    lines = tsv_lines(_tesseract(_bright(big), 11))
    hx, hy, hw = _heading(lines) or tuple(v * up for v in first)
    u = hw / HEAD
    # the open tab is the lit one
    def lit(x0, x1):
        c = big.crop((round(hx + x0 * u), round(hy + 105 * u), round(hx + x1 * u), round(hy + 122 * u))).resize((1, 1), Image.BOX).convert("RGB")
        return c.getpixel((0, 0))[2]
    buy, market = lit(180, 330), lit(850, 1010)
    side = "" if abs(buy - market) < 12 else "buy" if buy > market else "sell"
    rows, missed = {}, []
    # the brightened picture shows dim lines, the plain one is better for some of the others
    for lines in (lines, tsv_lines(_tesseract(ImageOps.invert(big.convert("L")), 11))):
        n = _rows(big, lines, names, (hx, hy, u), rows)
        missed.append(n)
    return {"side": side, "rows": [{k: v for k, v in r.items() if k != "y"} for r in sorted(rows.values(), key=lambda r: r["y"])],
            "missed": min(missed)}
