"""Reads a commodity terminal's shop list from a screenshot (see terminal_shot.py): each commodity
with its price per SCU, the SCU shown and the stock level. Tesseract finds the SHOP INVENTORY panel, the picture is
cut down to it, and the panel is read again larger. The cut is also what goes to UEX: the balance and your own cargo
are outside it. Lines cut off by the top or bottom of the list are left out: scroll and take another."""
import difflib
import os
import re
import subprocess

import parts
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
                           env=parts.tess_env(), preexec_fn=lambda: os.nice(15))
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace")


def _like(a, b):
    return difflib.SequenceMatcher(None, a.upper(), b).ratio()


def _heading(lines):
    """The SHOP INVENTORY line: (x, y, width), or None."""
    best = max(((_like(t, "SHOP INVENTORY"), x, y, x2 - x) for x, y, x2, _h, t in lines), default=(0,))
    return best[1:] if best[0] > 0.8 else None


# Pyro's orange terminals are seen from the side, so the list leans. The game fixes the camera there: the panel's corners
# (top left, bottom left, bottom right, top right) and the middle of its heading, in px from the middle of a 1440 px high screen
LEANING = ((379, -442), (436, 540), (1094, 540), (952, -442))
LEANING_HEAD = (493, -404)


def _straight(img, x, y, w):
    """The leaning panel cut out and pulled square, or None if the heading (x, y, w) isn't where a leaning one has it."""
    from PIL import Image
    r, _g, b = img.crop((round(x), round(y), round(x + w), round(y + .1 * w))).resize((1, 1), Image.BOX).getpixel((0, 0))
    dx, dy = x + w / 2 - img.width / 2, y + .04 * w - img.height / 2
    k = (dx * LEANING_HEAD[0] + dy * LEANING_HEAD[1]) / (LEANING_HEAD[0] ** 2 + LEANING_HEAD[1] ** 2)
    if r < b * 1.5 or k <= 0 or max(abs(dx - k * LEANING_HEAD[0]), abs(dy - k * LEANING_HEAD[1])) > 40 * k:
        return None
    quad = [v for cx, cy in LEANING for v in (img.width / 2 + cx * k, img.height / 2 + cy * k)]
    return img.transform((round(620 * k), round(1080 * k)), Image.QUAD, quad, Image.BICUBIC)


def panel(img):
    """The shop's side of the terminal, cut out of a screenshot, or None when there's no terminal in it."""
    from PIL import ImageOps
    img = img.convert("RGB")
    grey = ImageOps.invert(img.convert("L"))
    for scale, src in ((1, grey), (1.6, grey), (1, None)):      # last, the brightened picture
        g = src or _bright(img)
        g = g if scale == 1 else g.resize((round(img.width * scale), round(img.height * scale)))
        if h := _heading(tsv_lines(_tesseract(g, 11))):
            x, y, w = (v / scale for v in h)
            if cut := _straight(img, x, y, w):
                return cut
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


def _height(img, box):
    """How tall the marks in a price line are, as a share of the box: a line cut off by the edge of the list is short."""
    strip = _strip(img, box)
    tall, start = [], None
    for x in range(strip.width + 1):
        on = x < strip.width and max(strip.crop((x, 0, x + 1, strip.height)).tobytes()) > 120
        if on and start is None:
            start = x
        elif not on and start is not None:
            rows = [y for y in range(strip.height) if max(strip.crop((start, y, x, y + 1)).tobytes()) > 120]
            tall.append((rows[-1] - rows[0] + 1) / strip.height)
            start = None
    return sorted(tall)[len(tall) // 2] if tall else 0


def _whole(rows):
    """rows without the lines cut off by the edge of the list, where 150,000 can be read as 1 and both ways of reading it
    agree: the ones clearly shorter than the others, or than any whole line when it's the only one."""
    tall = sorted(r["tall"] for r in rows)
    least = max(.48, .85 * tall[len(tall) // 2]) if tall else 0
    return [r for r in rows if r["tall"] >= least]


def _cells(img, box):
    """Pyro's price line cut into its digits, for each number of digits it could be: [(fit, [cell, ...])], best first.
    Every digit is as wide as the next in that font, so the places follow from the aUEC sign and the end of "/SCU"."""
    from PIL import Image
    strip = _strip(img, box)
    ink = [max(strip.crop((x, 0, x + 1, strip.height)).tobytes()) > 120 for x in range(strip.width)]
    if True not in ink:
        return []
    x0 = ink.index(True)
    sign = ink.index(False, x0) - x0 if False in ink[x0:] else 0
    x1 = strip.width - ink[::-1].index(True)
    out = []
    for n in range(1, 7):
        comma = n > 3
        pitch = (x1 - x0) / (n + 5.2 + .37 * comma)
        end = x1 - 3.73 * pitch          # where "/SCU" starts
        cells, tall = [], True              # tall: whole digits, not cut off by the edge of the list
        for k in range(n, 0, -1):
            right = end - (k - 1) * pitch - (.37 * pitch if comma and k > 3 else 0)
            c = strip.crop((round(right - pitch), 0, round(right), strip.height))
            rows = [max(c.crop((round(.15 * pitch), y, round(.85 * pitch), y + 1)).tobytes()) > 110 for y in range(c.height)]
            if True not in rows:
                break
            tall = tall and c.height - rows[::-1].index(True) - rows.index(True) > 1.1 * pitch
            cells.append(c.crop((0, rows.index(True), c.width, c.height - rows[::-1].index(True))).resize((10, 14), Image.BOX))
        if len(cells) == n and tall:
            out.append((abs(sign / pitch - 1.2), cells))
    return sorted(out, key=lambda o: o[0])


# The digits of Pyro's price font as _cells cuts them, 10x14 shades of grey (0-f), averaged from screenshots
DIGITS = {
          "0": "38aaaaaa738dc9889dd79e92113be99e92112ae99e92112ae99ea3112ae99ea3112ae9"
               "9da2112ae99da2112ae99da2112ae99da2112ae98ea3112aea7dd9888cd837aaaaab83",
          "1": "6aaaa83111588bec41221117dc41122117dc41121117dc41121116dc51121116dc5112"
               "1116dc51121116dc51221216dc56851116dc5ad81116dc6bd8477addacd86aaabbbbb6",
          "2": "7aaaaaaa845888889cd81111213ae91111112be91111112be91222213be94889889dd8"
               "9dcaaaaa959ea42333229e921111119ea31111119ea32222219ec98988856aaaaaaaa6",
          "3": "8baaaaaa84699999add72222214ce81111114ce81111114ce81123325ce81259a9ade7"
               "1148889de71122223ce81111113be91111113be92222224be96aa999ade87aaaaaaa94",
          "4": "7b61111111ae821111119e921111129e921111129e921244219e9214aa419e9115cd51"
               "9eb769dd846bbbbbddb6234447cd73111115cc51221115cc51112114cd611222138941",
          "5": "149aaaaa9517dda9998517db31222217db31111216db31111216dc42222216dda99985"
               "138999add91222223be91111112be83431112be87c94223be85beb999de9159aaaaba6",
          "6": "27a82122217dd8212212aea3122222ae92111112ae92121112aeb8777763aedbbbbdc7"
               "aea5445be99e92112ae99ea3112ae9aea2112ae9aea3113ae99ec9889ce959aaaaaba5",
          "7": "6aaaaaaa94aec9889dd77b72224bd82321113be82112213be82222138dc6212138dc62"
               "21129dd7222215dd82122216dc41121216dc41122216dc51122116dd51122114aa4121",
          "8": "27aaaaa9624ceb99beb45ce6117dc55ce6117ec44ce7117ec53ce9227ec54dec98bec6"
               "7edcbbced79eb4445ce89e92112be89ea3112be99eb3213be98ed9889de849aaaaaa95",
          "9": "6abaaaaa84beb8879de7be81113ae8ce82113ae8ce71213ae8ce61113ae8be73335be8"
               "9dcbbbbdd83566667ce811111129e921112129e92111214ae91211129dd61211139a62"}


def _orange_price(img, box):
    """(price, sure) from a Pyro terminal's price line, by the shapes of its digits (Tesseract misreads that font), or None."""
    cells = _cells(img, box)
    if not cells:
        return None
    text, sure = "", cells[0][0] < .08
    for cell in cells[0][1]:
        seen = cell.tobytes()
        off = sorted((sum((a - int(b, 16) * 17) ** 2 for a, b in zip(seen, shape)), n) for n, shape in DIGITS.items())
        text += off[0][1]
        sure = sure and off[1][0] > 1.5 * off[0][0] and off[0][0] < 60 ** 2 * len(seen)
    return (int(text), sure) if text[0] != "0" else None


def _name(text, names):
    """The commodity a line names, or None."""
    t = re.sub(r"[^A-Z0-9 ()'-]", "", text.upper()).strip()
    if len(t) < 3:
        return None
    if t in names:
        return names[t]
    near = difflib.get_close_matches(t, names, 1, 0.8)
    return names[near[0]] if near else None


def _two_lines(big, line, lines, names, u):
    """(the commodity named by a line, or by it and the one under it: "Ship Ammunition -" "Size 5", and its lowest line)."""
    text = re.sub(r"^\W*(\w{1,2}\W+)?(?=\w{3})", "", line[4])      # the picture beside it can come out as a letter or two
    under = min((ln for ln in lines if line[0] - 25 * u < ln[0] < line[0] + (25 if text == line[4] else 200) * u and 50 * u < ln[1] - line[1] < 125 * u), key=lambda ln: ln[1], default=None)
    if under:
        if re.search(r"-\s*$", text) or re.match("size", under[4], re.I):       # sizes differ by one digit: no guessing
            x, y, x2, h, _t = under
            size = _twice(_strip(big, (x - 14 * u, y - 10 * u, x2 + 14 * u, y + h + 10 * u)), r"size ?(\d)\b")
            return names.get(f"{text.upper().rstrip(' -')} - SIZE {size[0]}") if size and size[1] else None, under
        if (n := _name(f"{text} {under[4]}", names)) and len(n[1]) > len(text) + 3:
            return n, under
    return _name(text, names), line


def _rows(big, lines, names, at, rows, orange):
    """Add the commodities among lines to rows ({id: row}); returns how many it couldn't read whole. orange: a Pyro
    terminal, with its lines further apart."""
    (hx, hy, u), missed, split = at, 0, []
    for ln in lines:            # a long name can run up to the stock: one line for each again
        x, y, x2, h, t = ln
        m = re.match(r"(.*[A-Za-z]{3})\W*?(\d[\d,.OoIl]*\s*[S5$]C[UO])\s*$", t)
        if m and "/" not in t and x < hx + 420 * u and x2 > hx + 1000 * u:
            touching = t[m.end(1)] != " "          # start further in, or the name's last letter is read as a digit
            cut = x2 - (len(m[2]) - (.8 if touching else .2)) * (x2 - x) / len(t)
            split += [(x, y, cut, h, m[1]), (cut, y, x2, h, m[2])]
        else:
            split.append(ln)
    lines = split
    for x, y, x2, h, t in lines:
        m = re.search(r"([\d,.OoIl]+)\s*[S5$]C[UO]\s*$", t)
        if not m or "/" in t or x < hx + 850 * u or y < hy + 250 * u:
            continue
        left = [(abs(ln[1] - y), ln) for ln in lines if ln[0] < hx + 420 * u and hx + (70 if orange else 50) * u < ln[0] and (-105 if orange else -75) * u < ln[1] - y < 25 * u]
        found = next(((n, low) for _d, ln in sorted(left) if (n := (two := _two_lines(big, ln, lines, names, u))[0]) for low in two[1:]), None)
        if not found:
            missed += 1
            continue
        (cid, name), at = found
        if cid in rows:
            continue
        scu = _twice(_strip(big, (x - 14 * u, y - 5 * u, x2 + 10 * u, y + h + 10 * u)), r"([\d,.OoIl]+)\s*[S5$]C[UO]")
        # (read together with the bar beside it, the level starts higher up)
        below = " ".join(ln[4] for ln in lines if ln[0] < hx + 420 * u and 25 * u < ln[1] - at[1] < (140 if orange else 115) * u).lower()
        level = next((n for word, n in LEVELS if word in below), 0)
        box = (x2 - 330 * u, y + h + 18 * u, x2 + 12 * u, y + h + (105 if orange else 72) * u)
        price = (_orange_price if orange else _price)(big, box)
        if not price or not scu:
            missed += 1
            continue
        rows[cid] = {"id_commodity": int(cid), "name": name, "price": price[0], "sure": price[1] and scu[1], "scu": scu[0],
                     "level": level if scu[0] else 1, "y": y, "tall": 1 if orange else _height(big, box)}      # (_cells looks for itself)
    return missed


def read(img, commodities):
    """What a panel() lists: {"side": "buy" or "sell" (yours: buy = the shop sells it), "rows": [{"id_commodity",
    "name", "price", "sure" (both ways of reading its numbers agreed), "scu", "level"}], "missed": lines it couldn't read whole}. commodities: {id: name}."""
    from PIL import Image, ImageOps
    img = img.convert("RGB")
    names = {n.upper(): (k, n) for k, n in commodities.items()}
    first = None
    for scale in (1, 1.5, 2):
        look = _bright(img if scale == 1 else img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS))
        if first := _heading(tsv_lines(_tesseract(look, 11))):
            first = tuple(v / scale for v in first)
            break
    if not first:
        return {"side": "", "rows": [], "missed": 0}
    up = HEAD / first[2]
    big = img.resize((round(img.width * up), round(img.height * up)), Image.LANCZOS)
    lines = tsv_lines(_tesseract(_bright(big), 11))
    hx, hy, hw = _heading(lines) or tuple(v * up for v in first)
    u = hw / HEAD
    r, _g, b = big.crop((round(hx), round(hy), round(hx + hw), round(hy + 45 * u))).resize((1, 1), Image.BOX).getpixel((0, 0))
    orange = r > b * 1.5
    # the open tab is the lit one
    top = 130 if orange else 105
    def lit(x0, x1):
        c = big.crop((round(hx + x0 * u), round(hy + top * u), round(hx + x1 * u), round(hy + (top + 17) * u))).resize((1, 1), Image.BOX).convert("RGB")
        return c.getpixel((0, 0))[0 if orange else 2]
    buy, market = lit(180, 330), lit(850, 1010)
    side = "" if abs(buy - market) < 12 else "buy" if buy > market else "sell"
    rows, missed = {}, []
    # the brightened picture shows dim lines, the plain one is better for some of the others
    for lines in (lines, tsv_lines(_tesseract(ImageOps.invert(big.convert("L")), 11))):
        n = _rows(big, lines, names, (hx, hy, u), rows, orange)
        if orange:              # a long name runs into the stock there, and the line isn't seen: its price still is
            n = max(n, sum(bool(re.search(r"\d ?/ ?[S5$]C", ln[4])) for ln in lines) - len(rows))
        missed.append(n)
    whole = _whole(rows.values())
    return {"side": side, "rows": [{k: v for k, v in r.items() if k not in ("y", "tall")} for r in sorted(whole, key=lambda r: r["y"])],
            "missed": min(missed) + len(rows) - len(whole)}
