"""Price check: hover over an item's name in game (inventory, a shop, a loot box), press the key (F8), and
its UEX prices show in the overlay box (scan_overlay.py): where it sells for the most, where it's cheapest
to buy, and the player market.

The game says nothing about items to other programs, so this reads the name off the screen: a picture
around the mouse pointer (the game window only, the overlay blanked), read with Windows' own OCR, and each
line (and each pair of lines, as long names wrap) matched against the item finder's names (itemfinder.py),
allowing for OCR's small misreadings. The line nearest the pointer wins a tie. The key is only watched
while Star Citizen is the window in front, and is left for the game too."""

import contextlib
import difflib
import re
import threading
import time

KEYS = {f"F{n}": 0x6F + n for n in range(1, 13)} | {"Insert": 0x2D, "Home": 0x24, "End": 0x23,
                                                   "PageUp": 0x21, "PageDown": 0x22, "Pause": 0x13}
SHOW_S = 12                 # how long the card stays up
POLL_S = 0.04
# The area read around the pointer, in px at 1440p (scaled with the window): item names sit on or
# beside it, and the inventory's item card opens to its right
BOX = (-380, -200, 760, 330)
CUTOFF = 0.82               # how alike a line and a name must be (difflib's ratio)
NEAR_PX = 60                # how much a perfect match is worth in px nearer the pointer


# Letters OCR swaps for each other, made one on both sides: Arc1ight Pisto| is Arclight Pistol
FOLD = str.maketrans({"1": "l", "|": "l", "0": "o"})


def norm(s):
    """Lower case letters and digits, single spaces, OCR's usual swaps folded: what's compared."""
    s = (s or "").lower().replace("’", "'").replace("'", "").translate(FOLD)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


class Matcher:
    """Item names (the item finder's) found from OCR lines."""

    def __init__(self, items):
        self.items = {}         # norm(name) -> entry
        for e in items.values():
            n = norm(e["name"])
            if len(n) >= 4 and (e["shops"] or e["market"]):     # only what has a price to show
                self.items.setdefault(n, e)
        self.words = {}         # word -> names with it, to compare a line with few names
        for n in self.items:
            for w in set(n.split()):
                if len(w) >= 3:
                    self.words.setdefault(w, set()).add(n)

    def match(self, text):
        """(score, entry) for the name most like text, or None."""
        n = norm(text)
        if len(n) < 4 or not re.search(r"[a-z]{3}", n):
            return None
        if n in self.items:
            return 1.0, self.items[n]
        near = set()
        for w in n.split():
            near |= self.words.get(w, set())
        if not near and len(n) >= 8:     # every word misread: any name about as long
            near = {c for c in self.items if abs(len(c) - len(n)) <= max(4, len(n) // 3)}
        best = None
        sm = difflib.SequenceMatcher(b=n, autojunk=False)
        for cand in near:
            if abs(len(cand) - len(n)) > max(4, len(n) // 3):
                continue
            sm.set_seq1(cand)
            if sm.real_quick_ratio() < CUTOFF or sm.quick_ratio() < CUTOFF:
                continue
            r = sm.ratio()
            if r >= CUTOFF and (best is None or r > best[0]):
                best = (r, cand)
        return (best[0], self.items[best[1]]) if best else None

    def best(self, lines):
        """lines: [(text, distance from the pointer)], top to bottom. The best (score, entry, distance)
        over each line and each pair of lines, or None."""
        cands = list(lines) + [(f"{a} {b}", min(da, db)) for (a, da), (b, db) in zip(lines, lines[1:])]
        # The name by the pointer wins: a near spelling right under it beats an exact name a row away
        found = None
        for text, dist in cands:
            m = self.match(text)
            if m and (found is None or dist - NEAR_PX * m[0] < found[2] - NEAR_PX * found[0]):
                found = (m[0], m[1], dist)
        return found


def card(entry):
    """What the overlay shows for an item: its name, category and the best prices."""
    shops = entry["shops"]
    per = next((r.get("per") for r in shops if r.get("per")), None)

    def where(r):
        s = r["shop"]
        return " · ".join(x for x in (s["name"], s.get("system")) if x)

    sells = sorted((r for r in shops if r["sell"] > 0), key=lambda r: -r["sell"])[:2]
    buys = sorted((r for r in shops if r["buy"] > 0), key=lambda r: r["buy"])[:2]
    offers = sorted((r for r in entry["market"] if r["op"] == "sell" and r["price"] > 0), key=lambda r: r["price"])
    wanted = sorted((r for r in entry["market"] if r["op"] == "buy" and r["price"] > 0), key=lambda r: -r["price"])
    market = []
    if offers:
        market.append(("Player sells from", offers[0]["price"], offers[0]["currency"], f"{len(offers)} post" + ("s" if len(offers) > 1 else "")))
    if wanted:
        market.append(("Player buys up to", wanted[0]["price"], wanted[0]["currency"], f"{len(wanted)} post" + ("s" if len(wanted) > 1 else "")))
    return {"name": entry["name"], "cat": (entry.get("cat") or "").split(" · ")[-1], "per": per,
            "sell": [(r["sell"], where(r)) for r in sells], "buy": [(r["buy"], where(r)) for r in buys],
            "market": market}


class PriceCheck:
    """Watches the key while the game is in front; on a press, reads around the pointer and sets the
    card. items: () -> the item finder's items, or None while they're loading. exclude: () -> screen
    rect to blank (the overlay) or None. show: (card dict) -> None."""

    def __init__(self, items, exclude, show, key="F8"):
        self.items = items
        self.exclude = exclude
        self.show = show
        self.vk = KEYS.get(key, KEYS["F8"])
        self.matcher = None
        self._matcher_of = None
        self.stop_event = threading.Event()
        self.busy = False
        threading.Thread(target=self._run, name="price-check", daemon=True).start()

    def stop(self):
        self.stop_event.set()

    def _run(self):
        import asyncio
        import ctypes
        from game_companion import ocr_engine, window_is_sc
        user32 = ctypes.windll.user32
        loop = asyncio.new_event_loop()
        engine = None
        down = False
        while not self.stop_event.wait(POLL_S):
            pressed = bool(user32.GetAsyncKeyState(self.vk) & 0x8000)
            if pressed and not down:
                hwnd = user32.GetForegroundWindow()
                if hwnd and window_is_sc(hwnd):
                    engine = engine or ocr_engine()
                    self.check(loop, engine, hwnd)
            down = pressed

    def _get_matcher(self):
        items = self.items()
        if items is None:
            return None
        if self._matcher_of is not items:      # the item finder reloaded its prices
            self.matcher, self._matcher_of = Matcher(items), items
        return self.matcher

    def check(self, loop, engine, hwnd):
        started = time.monotonic()
        matcher = self._get_matcher()
        if matcher is None:
            return self.show({"note": "Item prices are still loading…"})
        if engine is None:
            return self.show({"note": "Windows has no text reader (OCR) for your language"})
        self.show({"note": "Reading…"})
        try:
            img, cursor = self.grab(hwnd)
        except Exception as e:
            return self.show({"note": f"Couldn't read the screen ({e.__class__.__name__})"})
        if img is None:
            return self.show({"note": "Couldn't read the screen"})
        lines = self.read(loop, engine, img, cursor)
        found = matcher.best(lines)
        if not found:
            seen = next((t for t, _d in sorted(lines, key=lambda x: x[1]) if len(t) > 3), "")
            return self.show({"note": "No item name found by the pointer", "seen": seen[:40]})
        out = card(found[1])
        out["closest"] = found[0] < 1      # not read exactly: say so, so a near name can be spotted
        out["took"] = round(time.monotonic() - started, 1)
        self.show(out)

    def grab(self, hwnd):
        """(picture around the pointer inside the game window, pointer position in it), or (None, None)."""
        import ctypes
        from ctypes import wintypes
        from PIL import ImageDraw, ImageGrab
        user32 = ctypes.windll.user32
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        w, h = rect.right, rect.bottom
        if w < 100 or h < 100:
            return None, None
        s = h / 1440
        x0 = max(origin.x, pt.x + int(BOX[0] * s))
        y0 = max(origin.y, pt.y + int(BOX[1] * s))
        x1 = min(origin.x + w, pt.x + int(BOX[2] * s))
        y1 = min(origin.y + h, pt.y + int(BOX[3] * s))
        if x1 - x0 < 50 or y1 - y0 < 30:
            return None, None
        vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        img = ImageGrab.grab(bbox=(x0 - vx, y0 - vy, x1 - vx, y1 - vy), all_screens=True)
        if (r := self.exclude()):
            ImageDraw.Draw(img).rectangle((r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0), fill=(0, 0, 0))
        return img, (pt.x - x0, pt.y - y0)

    @staticmethod
    def read(loop, engine, img, cursor):
        """OCR lines as [(text, distance of its middle from the pointer)], top to bottom. The picture
        is read as it is and enlarged, as the game's small text reads better bigger."""
        from PIL import Image
        from game_companion import MiningScanner
        out = {}
        for scale in (1, 2):
            pic = img if scale == 1 else img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
            with contextlib.suppress(Exception):
                for line in MiningScanner._ocr(loop, engine, pic):
                    words = list(line.words)
                    if not words:
                        continue
                    xs = [w.bounding_rect.x for w in words] + [w.bounding_rect.x + w.bounding_rect.width for w in words]
                    ys = [w.bounding_rect.y + w.bounding_rect.height / 2 for w in words]
                    mx, my = (min(xs) + max(xs)) / 2 / scale, sum(ys) / len(ys) / scale
                    d = ((mx - cursor[0]) ** 2 + (my - cursor[1]) ** 2) ** 0.5
                    text = line.text.strip()
                    if text and (text not in out or d < out[text][1]):
                        out[text] = (my, d)
        return [(t, d) for t, (_y, d) in sorted(out.items(), key=lambda kv: kv[1][0])]
