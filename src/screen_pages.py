"""The data screen's pages, drawn: the "Stores" look, black and safety yellow, in B612 (made for cockpit screens).

screen.py reads the game and works out what's going on; this lays each page out as a list of shapes and text on a
1024x600 grid, which web/screen.js draws. Colours are names ("mk" is the yellow; web/screen.css has them all) and
fonts are "b18" or "r16": bold or regular, and the size in pixels. Nothing is smaller than 14, to be read at a glance.

Each page has one yellow panel with the thing that page is for (a "hero"), and flat dark panels round it. A hero
turns orange or red when that thing is going wrong. Text on one is "on" and "on2", which are dark.
"""
import math
import re
import time
import zlib

import controls
import extras
import guns
import hauls
import holo
import sclog

X0, Y0, GAP = 8, 7, 7
WIDE, TALL = 1008, 550      # the page: from X0, Y0 down to the bottom bar

MK, TEXT, DIM, FAINT, EDGE = "mk", "text", "dim", "faint", "line"
PANEL, PANEL2, TRACK, BG = "panel", "panel2", "track", "bg"
GREEN, AMBER, RED, PURPLE = "green", "amber", "red", "purple"
ON, ON2, ONTRACK = "on", "on2", "ontrack"       # on a yellow, orange, red or white panel
KIND = {"kill": RED, "lost": AMBER, "crime": RED, "fail": AMBER, "med": AMBER}      # events that aren't plain white

# a scan's name -> what it sells as, where they differ
ORE_COMMODITY = {"Salvage panels": "Recycled Material Composite", "Quantanium": "Quantainium"}

THEME = ("#ffd21f", "#ff9430")      # the main colour and the warning one
HOLOGRAM = "#4fdcec"                # the ship's picture


def mix(a, b, t):
    """a colour t of the way from a to b (the page makes it with color-mix)."""
    return f"~{a}~{b}~{t:.2f}"


def glass(c, a):
    """a colour you can see through: a from 0 (clear) to 1 (solid)."""
    return f"%{a:.2f}%{c}"


def fmt_auec(v):
    """12087537 -> '12.09M', 543500 -> '543.5K', 61000 -> '61K'."""
    v = v or 0
    return f"{v / 1e6:.2f}M" if abs(v) >= 1e6 else f"{v / 1e3:.1f}K".replace(".0K", "K") if abs(v) >= 1e3 else f"{v:,.0f}"


def level_col(f):
    return DIM if f is None else GREEN if f > 0.6 else AMBER if f > 0.3 else RED


def light_col(state, blink):
    if state.startswith("MAJOR"):
        return RED if state.endswith("ON") or blink else FAINT
    if state.startswith("MINOR"):
        return AMBER if state.endswith("ON") or blink else FAINT
    return {"NOMINAL": GREEN, "OFF": FAINT}.get(state, FAINT)


# B612's letter widths, thousandths of the size, from the space to the tilde (bold and regular are the same)
WIDTHS = (350, 350, 400, 850, 550, 900, 700, 200, 450, 450, 550, 600, 250, 450, 300, 550, 650, 650, 650, 650, 650, 650, 650,
          650, 650, 650, 300, 250, 650, 500, 650, 550, 1000, 650, 650, 600, 650, 600, 550, 650, 700, 300, 450, 600, 550, 900,
          750, 800, 600, 800, 650, 550, 600, 700, 650, 950, 650, 600, 600, 450, 550, 500, 750, 550, 550, 525, 600, 500, 600,
          550, 400, 600, 600, 300, 300, 550, 350, 900, 600, 600, 600, 600, 400, 450, 400, 600, 550, 750, 550, 550, 500, 649,
          200, 600, 750)


def size_of(font):
    return float(font[1:])


def measure(text, font):
    """How wide the text is, in pixels."""
    return sum(WIDTHS[ord(ch) - 32] if 32 <= ord(ch) < 127 else 650 for ch in str(text)) * size_of(font) / 1000


def fit(text, fonts, width):
    """The first of the fonts the text fits in, else the last."""
    fonts = fonts.split()
    return next((f for f in fonts if measure(text, f) <= width), fonts[-1])


def wrap(text, font, width):
    """The text on two lines at most, broken at a space; the second is cut short by the page if it's too long."""
    if measure(text, font) <= width:
        return [text]
    words, line = text.split(" "), ""
    while words and measure(f"{line} {words[0]}".strip(), font) <= width:
        line = f"{line} {words.pop(0)}".strip()
    return [line, " ".join(words)] if line else [text]


def fmt_dist(m):
    """A distance the way the game writes it: 2.42 Gm, 240.1 Mm, 850 km."""
    for size, unit, places in ((1e9, "Gm", 2), (1e6, "Mm", 1), (1e3, "km", 0)):
        if m >= size:
            return f"{m / size:,.{places}f} {unit}"
    return f"{m:,.0f} m"


def nice(text):
    """The game's capitals as words: NINE TAILS -> Nine tails."""
    return text if text in ("UEE",) else text.capitalize()


class Pages:
    # ---------- drawing ----------
    def t(self, x, y, text, font="r16", fill=None, anchor="nw", width=None):
        """Text; text may be a list of runs [(text, font, colour)] drawn on one line."""
        self.out.append(["t", round(x), round(y), text if isinstance(text, list) else str(text), font, fill or TEXT,
                         anchor, round(width) if width else 0])

    def big(self, x, top, text, font, fill=TEXT, unit="", ufont="b16", ufill=None, anchor="nw"):
        """A big number, the top of its digits at top, and its unit on the same line. Returns where it ends."""
        size, w = size_of(font), measure(text, font)
        if anchor == "ne":
            x -= w + (measure(unit, ufont) + 6 if unit else 0)
        self.t(x, top - 0.25 * size, text, font, fill)
        if unit:
            self.t(x + w + 9, top + 0.715 * size - 0.965 * size_of(ufont), unit, ufont, ufill or DIM)
        return x + w

    def rect(self, x0, y0, x1, y1, fill="", outline="", width=1):
        self.out.append(["r", round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1), fill, outline, width])

    def line(self, pts, fill, width=1):
        self.out.append(["l", [round(p, 1) for p in pts], fill, width])

    def poly(self, pts, fill="", outline="", width=1, dash=None):
        self.out.append(["p", [round(p, 1) for p in pts], fill, outline, width, dash or 0])

    def panel(self, x, y, w, h, title=None, kind=None, right=None, right_col=None):
        """A flat panel. kind: "hero" (yellow), "warn" (orange), "bad" (red), "next" (white), or a plain dark one."""
        self.out.append(["panel", round(x, 1), round(y, 1), round(w, 1), round(h, 1), title or "", kind or "", right or "",
                         right_col or (ON2 if kind else DIM)])

    def tag(self, x, y, text, color, lit=True, h=28, w=0, anchor="nw", font="b15"):
        """A label on a block of colour (lit) or in an outline. Returns how wide it is."""
        w = w or measure(text, font) + 20
        x -= w if anchor == "ne" else 0
        self.rect(x + (0 if lit else 1), y + (0 if lit else 1), x + w - (0 if lit else 1), y + h - (0 if lit else 1), color if lit else "",
                  "" if lit else EDGE, 2)
        self.t(x + 10, y + h / 2 - size_of(font) * 0.61, text, font, ON if lit else color)
        return w

    def bar(self, x, y, w, h, frac, color, track=TRACK):
        self.rect(x, y, x + w, y + h, track)
        if frac:
            self.rect(x, y, x + w * max(0.0, min(1.0, frac)), y + h, color)

    def tile(self, x, y, w, h, label, value, unit="", color=TEXT, frac=None, note="", kind=None):
        """A small panel with one number: its name on top, the number at the bottom, over a bar or a note if there is one."""
        self.panel(x, y, w, h, kind=kind)
        if kind:
            color = ON
        self.t(x + 14, y + 9, label, "b16", ON2 if kind else DIM, width=w - 24)
        up = 24 if frac is not None else 27 if note else 0
        font = fit(value, "b31 b26 b22 b18", w - 28 - (measure(unit, "b15") + 6 if unit else 0))
        self.big(x + 14, y + h - 14 - up - 0.715 * size_of(font), value, font, color, unit, "b15", ON2 if kind else None)
        if frac is not None:
            self.bar(x + 14, y + h - 22, w - 28, 9, frac, color)
        elif note:
            self.t(x + 14, y + h - 28, note, "r14", ON2 if kind else DIM, width=w - 24)

    def rows(self, x, y, w, h, rows, high=38, lead=0):
        """Lines of a list, a rule between them: (what, its colour, right-hand text, its colour, what comes first).
        As many as there's room for in h; says how many more there are if they don't all fit."""
        room = max(1, int(h // min(high, 30)))
        high = min(high, h / min(max(len(rows), 1), room))
        for i, (text, col, right, rcol, first) in enumerate(rows[:room]):
            yy = y + i * high
            if i:
                self.line([x, yy, x + w, yy], EDGE)
            ty = yy + high / 2 - 9.7
            if i == room - 1 and len(rows) > room:
                return self.t(x, ty, f"and {len(rows) - i} more", "r16", DIM)
            if lead:
                self.t(x, ty, first, "b16", DIM)
            rw = measure(right, "b16") + 10 if right else 0
            self.t(x + lead, ty, text, fit(text, "b16 b15 b14", w - lead - rw), col, width=w - lead - rw)
            if right:
                self.t(x + w, ty, right, "b16", rcol, anchor="ne")

    def events(self, x, y, w, h, events):
        """What happened, newest first, with the time."""
        if not events:
            return self.t(x, y + 5, "Nothing yet", "r16", DIM)
        fits = max(1, int(h // 34))
        self.rows(x, y, w, h, [(text, KIND.get(kind, TEXT), "", DIM, self.hhmm(ts)) for ts, kind, text in list(events)[-fits:][::-1]],
                  lead=56)

    def hologram(self, m, size, x, y, shown=None):
        """The ship's hologram centred on x, y, if the page can have it; False if there's none to show. shown: draw it
        smaller than it's made, so that a page needn't have a picture of its own."""
        shown, size = shown or size, (round(size[0] * self.dots), round(size[1] * self.dots))
        m, frames = self.picture(m, size)
        if not frames:
            return False
        n = len(frames)
        self.out.append(["img", x, y, shown[0], shown[1], f"/api/screen/holo?w={size[0]}&h={size[1]}"
                         f"&k={self.picture_key(m)}{HOLOGRAM[1:]}&n={n}&v=s{holo.STYLE_VERSION}-{holo.TILT_VERSION}",
                         n, holo.BANK_DEG])
        return True

    @staticmethod
    def picture_key(m):
        return re.sub(r"[^A-Za-z0-9_]", "", m["id"] or m["name"])

    def shapes(self, m):
        """The pictures that would do for this ship now, the best first: opened out when it is, if there's one."""
        sh = self.snap and self.snap["ship"]
        opened = sh and (sh["shape"] in ("DEPLOYING", "DEPLOYED") or "_hull_" in f"_{m['id']}" and self.spindles_out(sh))
        out = self.ships.extended(m) if opened else None
        return [out, m] if out else [m]

    def spindles_out(self, sh):
        """Whether a Hull's spindles must be out: it's stopped in a loading area, or hauling cargo is aboard or going
        aboard. The game doesn't say so itself (nothing it sends changes on a Hull C, 5.0 on 2026-12-26)."""
        if self.state.loading_area and sh["speed"] < 20:
            return True
        return any((d["loaded"] or d["begun"]) and not d["done"] and not d["lost"] for h in self.haul_jobs() for d in h["drops"])

    def picture(self, m, size):
        """(ship, its frames) for the first of those that's been made; (m, None) while there's none."""
        for k in self.shapes(m) if m and self.ships else ():
            frames = self.ships.frames(k, HOLOGRAM, size)
            if frames:
                return k, frames
        return m, None

    def ship_glyph(self, cx, cy, sc):
        """A plain fighter from above, while there's no hologram."""
        half = [0, -40, 5.8, -20, 8, -3, 34, 10, 40.7, 23.5, 11.5, 21.3, 9.3, 35.4, 15.2, 42, 0, 42]
        right = [cx + v * sc if i % 2 == 0 else cy + v * sc for i, v in enumerate(half)]
        left = [2 * cx - v if i % 2 == 0 else v for i, v in enumerate(right)]
        self.poly(right + [q for i in range(len(left) - 2, -1, -2) for q in left[i:i + 2]], "hull", TEXT, 2)
        self.poly(right, glass(BG, 0.3))
        self.poly([cx, cy - 28 * sc, cx + 3.3 * sc, cy - 16 * sc, cx, cy - 6.6 * sc, cx - 3.3 * sc, cy - 16 * sc], MK)

    def ship(self, cx, cy, size, sh):
        """The ship you're in, over its projector and in its shields. size: 1 on FLIGHT, less where there's less room."""
        blink = int(time.time() * 2) % 2 == 0
        if not sh["shields_off"]:         # off (NAV mode): no shields at all
            self.shield_panels(cx, cy, sh["shields"], rx=214 * size, ry=214 * size, blink=blink)
        self.out.append(["ring", cx, round(cy + 34 * size), round(172 * size), round(172 * size * math.sin(self.SEEN)), HOLOGRAM])
        if not self.hologram(self.model(), tuple(round(v * size) for v in self.HOLO), cx, round(cy + 4 * size)):
            self.ship_glyph(cx, cy + 6 * size, 2.0 * size)

    HOLO = 336, 200                 # the ship's picture on FLIGHT, which the landing guide borrows
    dots = 1                        # the screen's own dots to one on the grid: pictures are made that size
    box = X0, Y0, WIDE, TALL        # where the page goes (screen_edge.py's is another shape)

    def message(self, title, *lines):
        """A page with nothing to show: what's missing, and what to do about it."""
        x, y, w, h = self.box
        self.panel(x, y, w, h)
        cx = x + w // 2
        self.rect(cx - 30, 176, cx + 30, 184, MK)
        self.t(cx, 226, title, fit(title, "b38 b30 b24", w - 68), TEXT, anchor="center")
        for i, text in enumerate(lines):
            self.t(cx, 282 + i * 32, text, "r18", DIM, anchor="center")

    SIDES = ("FRONT", "BACK", "LEFT", "RIGHT")       # the order the game sends them in (CIG's SDK)

    # The game's own shield picture: thick curved slabs of glass standing round the ship, seen from behind and above.
    # Measured off the game's MFD, in parts of the distance from the ship to a slab
    SEEN = math.radians(holo.LOW_DEG)      # how far above: the game's is 33 degrees, but they stand round the hologram

    LONG, HIGH, BOW, THICK, LEAN = 0.74, 0.233, 0.133, 0.045, 0.93     # half length, half height, curve, and how much it leans in below

    @classmethod
    def slab(cls, side):
        """One shield slab as its six faces, each [(x, y)] with y down, around the ship at 0, 0."""
        wide = side in ("FRONT", "BACK")

        def at(t, up, out):             # t along the slab (-1 to 1), up or down, the outer face or the inner one
            lean = 1 if up else cls.LEAN
            away = ((1.07 if wide else 1) - cls.BOW * t * t - (0 if out else cls.THICK)) * lean
            along = cls.LONG * t * lean
            x, z = {"FRONT": (along, away), "BACK": (along, -away), "LEFT": (-away, along), "RIGHT": (away, along)}[side]
            h = cls.HIGH * (1 - 0.13 * max(0, (abs(t) - 0.955) / 0.045)) * (1 if up else -1)      # clipped corners
            near = 22 / (22 + z * math.cos(cls.SEEN) - h * math.sin(cls.SEEN))
            return x * near, -(z * math.sin(cls.SEEN) + h * math.cos(cls.SEEN)) * near
        ts = [-1, -.955, -.85, -.7, -.5, -.3, -.1, .1, .3, .5, .7, .85, .955, 1]

        def edge(up, out):
            return [at(t, up, out) for t in ts]
        return ([edge(True, o) + edge(False, o)[::-1] for o in (True, False)]            # the outer and inner faces
                + [edge(u, True) + edge(u, False)[::-1] for u in (True, False)]          # the top and bottom rims
                + [[at(t, True, True), at(t, True, False), at(t, False, False), at(t, False, True)] for t in (-1, 1)])

    def shield_panels(self, cx, cy, faces, rx=137, ry=112, blink=False):
        """The shields as the game draws them: a slab in front, behind and to each side, fainter as the face gets
        weaker, bright red when it's failing. One face (small ships) lights all four."""
        if faces is None:
            vals = [None] * 4
        elif len(faces) == 1:
            vals = faces * 4
        elif len(faces) == 2:
            vals = [faces[0], faces[1], None, None]     # front and back
        else:
            vals = (list(faces) + [None] * 4)[:4]
        for name, v in zip(self.SIDES, vals):
            polys = [[q for x, y in f for q in (cx + x * rx, cy + y * ry)] for f in self.slab(name)]
            if v is None:
                self.poly(polys[0], "", FAINT, 1, dash=(2, 4))
                continue
            v = max(0.0, min(1.0, v))
            side = 1.7 if name in ("LEFT", "RIGHT") else 0.5       # seen edge on, the side ones are brighter
            if v <= 0.3:         # failing: bright red, and pulsing once it's nearly gone
                col, fill = RED, 0.12 if v <= 0.15 and blink else 0.34
            else:
                col, fill = HOLOGRAM, (0.03 + 0.11 * v) * side
            for i, f in enumerate(polys):
                self.poly(f, glass(col, fill if i < 2 else fill * 0.7), glass(col, min(1, 0.12 + fill * 2)), 1)

    # ---------- FLIGHT ----------
    def page_flight(self):
        sn = self.snap
        if sn and sn["ship"]:
            return self.flight_ship(sn, sn["ship"])
        return self.foot_page(sn) if sn else self.no_telemetry()        # screen_more.py

    def flight_ship(self, sn, sh):
        """Speed and fuel on the left, your ship in the middle, what you can fire on the right with the G-force and
        heading under it, and a row of lamps for the systems. Coming in to land (gear down and low), the speed gives way to the height."""
        x, w, top, step, thick = X0, 270, 265, 61, 14
        height = self.altitude(sh)
        if self.landing(sh):
            self.flight_landing(x, Y0, w, top, sh)
        elif height and not sh["landed"]:         # over a planet or a moon: how high, between the speed and the fuel
            top, step, thick = 222, 44, 10
            self.flight_speed(x, Y0, w, top, sh, self.model())
            self.flight_altitude(x, Y0 + top + GAP, w, 92, sh, height)
            top += 99
        else:
            self.flight_speed(x, Y0, w, top, sh, self.model())

        y = Y0 + top + GAP
        self.panel(x, y, w, 503 - top - GAP, "Fuel")
        for i, (lab, frac, col) in enumerate(self.fuels(sh)):
            yy = y + (42 if step == 61 else 36) + i * step
            self.t(x + 14, yy, lab, "r16", TEXT)
            self.t(x + w - 14, yy, "No data" if frac is None else f"{frac * 100:.0f}%", "b16", DIM if frac is None else RED if col == RED else TEXT, anchor="ne")
            self.bar(x + 14, yy + (25 if step == 61 else 22), w - 28, thick, frac, col)

        if self.landing(sh):
            self.landing_guide(X0 + 277, Y0, 466, 503, sh)
        else:
            self.flight_middle(X0 + 277, Y0, 466, 503, sn, sh)

        x, w = X0 + 750, 258
        self.weapons_panel(x, Y0, w, 265, sh)
        tw, g = (w - GAP) / 2, sh["g"]
        self.tile(x, Y0 + 272, tw, 112, "G-force", f"{g:.1f}", "G", RED if g >= 8 else AMBER if g >= 5 else TEXT, note=f"Peak {sh['g_max']:.1f}")
        self.tile(x + tw + GAP, Y0 + 272, tw, 112, "Heading", f"{round(sh['heading']) % 360:03d}°", note=self.compass(sh["heading"]))
        self.cm_tiles(x, Y0 + 391, w, 112, sh)
        self.lamps(X0, Y0 + 510, WIDE, 40, sh)

    @staticmethod
    def compass(deg):
        return ("North", "North-east", "East", "South-east", "South", "South-west", "West", "North-west")[round(deg / 45) % 8]

    @staticmethod
    def fuels(sh):
        """(name, how full, colour) for each tank: red when it's low."""
        return [(lab, frac, RED if lab != "Boost" and frac is not None and frac <= 0.2 else col) for lab, frac, col in (
            ("Hydrogen", sh["h2"], MK), ("Quantum", sh["qt"], PURPLE), ("Boost", sh["boost"], AMBER if sh["boosting"] else MK))]

    def weapons_panel(self, x, y, w, h, sh):
        """Your guns and missiles, the same one once, and whether they're ready."""
        self.panel(x, y, w, h, "Weapons", right=nice(sh["preset"]) if sh["preset"].isupper() else sh["preset"] or None)
        groups = {}
        for nm, pw, ready in sh["weapons"]:
            groups.setdefault(guns.name(nm), []).append((pw, ready))
        rows = []
        for nm, each in groups.items():
            n, ready, on = len(each), sum(r for _, r in each), sum(p for p, _ in each)
            word, col = (("Ready", GREEN) if ready == n else (f"{ready} of {n}", AMBER) if ready else ("Powered", AMBER) if on else ("Off", DIM))
            count, room = f"{n}x " if n > 1 else "", w - 38 - measure(word, "b16")
            if measure(count + nm, "b14") > room:        # too long: without its model code (CF-337 Panther Repeater)
                nm = re.sub(r"^[A-Z0-9]*-?\w*\d\w* (?=\w)", "", nm)
            rows.append((count + nm, TEXT, word, col, ""))
        if rows:
            self.rows(x + 14, y + 40, w - 28, h - 50, rows, high=40)
        else:
            self.t(x + 14, y + 44, "No weapon data", "r16", DIM)

    def cm_tiles(self, x, y, w, h, sh):
        """The countermeasures left; red when one's out."""
        cm = list((sh["cm"] or {}).items())[:2] or [("Decoy", None), ("Noise", None)]
        tw = (w - GAP * (len(cm) - 1)) / len(cm)
        for i, (k, v) in enumerate(cm):
            self.tile(x + i * (tw + GAP), y, tw, h, nice(k), "--" if v is None else v or "None", color=DIM if v is None else TEXT, kind="bad" if v == 0 else None)

    def flight_middle(self, x, y, w, h, sn, sh):
        """Your ship: its name, what it's set to, its shields and hull."""
        self.panel(x, y, w, h)
        m = self.model()
        if m:
            model, maker = m["name"], m["maker"]
            spec = [m["focus"], f"{m['length']:g} m" if m["length"] else ""]
        else:
            name, _ = sclog.pretty_class(sh["class"] or sh["name"])
            maker, _, model = name.partition(" ")
            spec = []
        mine, doing = self.own_name(sh["class"] or sh["name"]), self.mode_name(sn)
        mode = {"QUANTUM": "Quantum"}.get(doing) or sh["mode"].replace("_", " ")
        mode = " ".join(p if p in ("SCM", "NAV") else nice(p) for p in mode.split()) + (" ready" if sh["spooled"] and mode.startswith("NAV") else "")
        self.t(x + w - 14, y + 14, mode, "b16", DIM, anchor="ne")
        title = mine or model or maker
        self.t(x + 14, y + 8, title, fit(title, "b26 b22 b18", w - 44 - measure(mode, "b16")), TEXT, width=w - 44 - measure(mode, "b16"))
        self.t(x + 14, y + 42, ", ".join(p for p in (f"{maker} {model}" if mine else sh["maker"] or maker, *spec) if p), "r15", DIM, width=w - 28)
        tx = x + 14
        for on, text, col in ((sh["landed"], "Landed", GREEN),
                              (sh["gear"] in ("DEPLOYED", "DEPLOYING", "RETRACTING"), {"DEPLOYING": "Gear going down", "RETRACTING": "Gear coming up"}.get(sh["gear"], "Gear down"), AMBER),
                              (sh["lights_on"], "Lights on", MK)):
            if on:
                tx += self.tag(tx, y + 68, text, col, h=26, font="b14") + 6
        self.ship(x + w / 2, y + 262, 1, sh)
        self.level_bars(x, y, w, h, sh)

    def level_bars(self, x, y, w, h, sh):
        """The shields and the hull, side by side along the bottom of a panel."""
        hit = self.damage.recent(time.time())
        bw = (w - 28 - 18) / 2
        for i, (lab, frac, none) in enumerate(self.levels(sh)):
            bx, col = x + 14 + i * (bw + 18), level_col(frac)
            text = none if frac is None else self.damage.left(frac) if lab == "Hull" else f"{frac * 100:.0f}%"
            self.t(bx, y + h - 55, [(lab, "b16", DIM)] + ([(" -" + self.damage.pct(self.damage.hit), "b16", RED)] if lab == "Hull" and hit else []), "b16")
            self.big(bx + bw, y + h - 61, text, fit(text, "b34 b26", bw - 62 - (54 if hit and i else 0)) if frac is not None else "b22", col, anchor="ne")
            self.bar(bx, y + h - 28, bw, 14, frac, col)

    @staticmethod
    def levels(sh):
        """(name, how much is left or None, what to say if there's no number) for the shields and the hull."""
        return (("Shields", None if sh["shields"] is None or sh["shields_off"] else sh["shield_level"], "Off" if sh["shields_off"] else "No data"),
                ("Hull", sh["hull"], "No data"))

    @staticmethod
    def speeds(sp, m):
        """(SCM speed, what the bar reads to, words for under it) for the ship you're in at this speed."""
        scm, boost, vmax = (m["scm"], m["boost"], m["max"]) if m else (None, None, None)
        if scm and boost and sp <= boost * 1.05:
            return scm, boost, f"SCM {scm:,.0f}, boost {boost:,.0f}"
        if vmax and sp <= vmax * 1.05:
            return scm, vmax, f"SCM {scm:,.0f}, top {vmax:,.0f}" if scm else f"Top {vmax:,.0f}"
        top = 300 if sp <= 300 else 1500 if sp <= 1500 else math.ceil(sp / 1000) * 1000
        return scm, top, f"0 to {top:,.0f} m/s"

    @staticmethod
    def altitude(sh):
        """(height, its unit, what it's above), or None out in space. The ground if the radar can see it."""
        alt, above = (sh["ralt"], "ground") if sh["ralt"] is not None else (sh["alt"], "sea level")
        if alt is None or alt == 0 and sh["ralt"] is None:        # in space the game sends exactly 0
            return None
        return (f"{alt / 1000:,.1f}", "km", above) if alt >= 100000 else (f"{alt:,.0f}", "m", above)

    @staticmethod
    def climb(sh):
        """(which way, m/s) you're going up or down."""
        v = sh["vsi"]
        return "climbing" if v > 0.5 else "sinking" if v < -0.5 else "level", f"{v:+,.0f}" if abs(v) > 0.5 else "0"

    def flight_altitude(self, x, y, w, h, sh, height):
        way, rate = self.climb(sh)
        self.panel(x, y, w, h)
        self.t(x + 14, y + 9, "Altitude" if height[2] == "ground" else "Above sea level", "b16", DIM)
        self.t(x + w - 14, y + 9, "Level" if way == "level" else f"{rate} m/s", "b16", DIM if way == "level" else TEXT, anchor="ne")
        self.big(x + 14, y + 43, height[0], fit(height[0], "b46 b38", w - 70), TEXT, height[1], "b18")

    def flight_speed(self, x, y, w, h, sh, m):
        sp = sh["speed"]
        scm, top, words = self.speeds(sp, m)
        self.panel(x, y, w, h, kind="hero")
        self.t(x + 14, y + 9, "Boosting" if sh["boosting"] else "Speed", "b16", ON2)
        text = f"{sp:,.0f}"
        font = fit(text, "b92 b72 b58 b46", w - 28 - 48)
        up = 0 if h > 240 else 14        # less room when the altitude is under it
        self.big(x + 14, y + 46 - up / 4 + (66 - 0.715 * size_of(font)) / 2, text, font, ON, "m/s", "b20", ON2)
        self.bar(x + 14, y + 138 - up, w - 28, 20, sp / top, ON, ONTRACK)
        if scm and scm < top:             # SCM speed mark
            sx = x + 14 + (w - 28) * scm / top
            self.rect(sx - 2, y + 130 - up, sx + 2, y + 166 - up, ON)
        self.t(x + 14, y + 174 - up * 1.6, words, "b16", ON2, width=w - 28)
        self.t(x + 14, y + h - (58 if not up else 48), "Coupled" if sh["coupled"] else "Decoupled", "b16", ON if not sh["coupled"] else ON2)
        on = [n for n, v in (("G-safe", sh["gsafe"]), ("limiter", sh["limiter"])) if v]
        text = " and ".join(on) + " on" if on else "G-safe and limiter off"
        self.t(x + 14, y + h - (33 if not up else 26), text[0].upper() + text[1:], "b16", ON2, width=w - 28)

    def flight_landing(self, x, y, w, h, sh):
        """Height over the ground and how fast it's changing: orange over 5 m/s down, red over 10 when low."""
        a = self.approach(sh)
        alt, v = a["height"], -a["down"]
        self.panel(x, y, w, h, kind=("hero", "warn", "bad")[a["level"]])
        self.t(x + 14, y + 9, "Under the gear" if a["known"] else "Height", "b16", ON2)
        text = f"{alt:,.1f}" if alt < 10 else f"{alt:,.0f}"
        self.big(x + 14, y + 46, text, "b92", ON, "m", "b22", ON2)
        self.bar(x + 14, y + 138, w - 28, 20, min(alt / 100, 1), ON, ONTRACK)      # the last 100 m
        self.t(x + 14, y + 172, a["word"], "b26", ON)
        self.t(x + 14, y + h - 56, f"{'Sinking' if v < -0.1 else 'Climbing'} {abs(v):.1f} m/s" if abs(v) > 0.1 else "Level", "b16", ON)
        self.t(x + 14, y + h - 32, f"Sliding {a['drift']:.1f} m/s" if a["drift"] > 0.5 else "Not sliding", "b16", ON if a["slide"] else ON2)

    HEIGHTS = (0, 10, 25, 50, 100, 250, 500)        # marked on the guide's scale

    def landing_guide(self, x, y, w, h, sh, big=1.0):
        """Coming in to land, drawn: your ship over the ground, coming down a scale that opens out as you get low, with
        a mark for where you'll be in 3 seconds. big: how much bigger than on the small screen."""
        a = self.approach(sh)
        col = (MK, AMBER, RED)[a["level"]]
        self.panel(x, y, w, h, "Landing", right={"DEPLOYING": "Gear going down"}.get(sh["gear"], "Gear down"))
        top, floor = y + 62 * big, y + h - 122          # the scale, 500 m down to the ground
        back, front, mid = floor - 34 * big, floor + 40, x + w / 2 + 22
        half, far = w / 2 - 30, (w / 2 - 30) * 0.62

        def at(m):
            return floor - (floor - top) * math.sqrt(max(0.0, min(m, 500.0)) / 500)

        # the ground, going away from you, with a pad on it in the colour of how it's going
        self.poly([mid - far, back, mid + far, back, mid + half, front, mid - half, front], TRACK, EDGE, 2)
        for k in (-0.6, -0.2, 0.2, 0.6):
            self.line([mid + far * k, back, mid + half * k, front], EDGE)
        pad, pb, pf = 92 * big, floor - 20 * big, floor + 24
        self.poly([mid - pad * 0.8, pb, mid + pad * 0.8, pb, mid + pad * 1.15, pf, mid - pad * 1.15, pf], glass(col, 0.2), col, 3)
        # its shadow: smaller and clearer the lower you are
        now = at(a["height"])
        near = 1 - (floor - now) / (floor - top)
        r = (74 - 34 * near) * big
        self.poly([q for i in range(16) for q in (mid + r * math.cos(i * math.pi / 8), floor + 2 + r * 0.24 * math.sin(i * math.pi / 8))],
                  glass(BG, 0.25 + 0.5 * near))
        # the scale
        sx = x + 58
        self.line([sx, top, sx, floor], EDGE, 3)
        for m in self.HEIGHTS:
            self.line([sx - 7, at(m), sx, at(m)], DIM, 2)
            if m != 10 or big > 1:
                self.t(sx - 12, at(m) - 9, str(m), "b14", DIM, anchor="ne")
        soon = at(max(0.0, a["height"] - a["down"] * 3))
        if abs(soon - now) > 3:
            self.line([sx + 2, now, sx + 2, soon], col, 5)
            self.line([sx - 9, soon, sx + 14, soon], col, 3)
        self.poly([sx + 2, now, sx + 18, now - 9, sx + 18, now + 9], TEXT)
        # the ship, on the ground at 0
        shown = round(self.HOLO[0] * 0.62 * big), round(self.HOLO[1] * 0.62 * big)
        sy = min(max(now - 46 * big, y + 40 + shown[1] / 2), floor - 40 * big)
        if sy + shown[1] / 2 < floor:
            self.line([mid, sy + shown[1] / 2, mid, floor], glass(col, 0.6), 2)
        if not self.hologram(self.model(), self.HOLO, mid, round(sy), shown):
            self.ship_glyph(mid, sy, 1.15 * big)
        # in words: how long, and what to do about a slide
        secs = a["secs"]
        text = "On the ground" if a["height"] < 0.3 else f"Down in {secs:.0f} s" if secs and secs < 90 else ""
        if text:
            self.t(x + w - 14, y + 42, text, "b18", TEXT, anchor="ne")
        if a["slide"]:
            self.t(x + w - 14, y + 66, f"Sliding {a['drift']:.0f} m/s", "b16", col, anchor="ne")
        self.level_bars(x, y, w, h, sh)

    @staticmethod
    def lamp_list(sh):
        """Power and warning light together, one lamp per system: [(name, colour, whether it's a warning)]. Green when
        it's switched on, dark when it's off, orange or red for trouble."""
        pw, blink, out = sh["power"] or {}, int(time.time() * 2) % 2 == 0, []
        for light, power, nm in (("pwr", "powerplants", "Power"), ("wpn", "weapons", "Weapons"), ("thr", "engines", "Thrust"),
                                 ("shld", "shield_generators", "Shields"), ("cool", "coolers", "Cooling"), ("radr", "sensors", "Radar"),
                                 ("qdrv", None, "Quantum"), (None, "life_support", "Life"), (None, "gravity_generators", "Gravity"),
                                 ("prox", None, "Nearby"), ("hit", None, "Hit"), ("misl", None, "Missile")):
            st = sh["lights"].get(light, "UNSPECIFIED") if light else "UNSPECIFIED"
            bad = st.startswith(("MINOR", "MAJOR"))
            col = light_col(st, blink) if bad else GREEN if pw.get(power) or (not power and st == "NOMINAL" and light == "qdrv") else FAINT
            out.append((nm, col, bad and col != FAINT))
        return out

    def lamps(self, x, y, w, h, sh):
        all_ = self.lamp_list(sh)
        lw = (w - 4 * (len(all_) - 1)) / len(all_)
        for i, (nm, col, lit) in enumerate(all_):
            x0 = x + i * (lw + 4)
            self.rect(x0, y, x0 + lw, y + h, col if lit else PANEL)
            self.t(x0 + lw / 2, y + h / 2, nm, "b14", ON if lit else DIM if col == FAINT else col, anchor="center")

    # ---------- CONTROLS ----------
    def button(self, x, y, w, h, what):
        """Where a tap does something: web/screen.js sends what (or turns to a page, for "page:NAV")."""
        self.out.append(["btn", round(x), round(y), round(w), round(h), what])

    def page_controls(self):
        self.control_page(X0, Y0, WIDE, TALL, 4, pages=True)

    def control_page(self, x, y, w, h, cols, pages=False):
        """Buttons for the ship's systems, each with what it's set to now, under a bar that locks them. pages: with a
        way to the pages before and after, where the screen has no tabs (a tap at the side is a button here)."""
        sh, t, panel = self.snap and self.snap["ship"], time.monotonic(), self.controls
        if not sh:
            return self.control_none(pages)
        is_open, high = panel.open(t), 62
        bx, bw = x, w
        if pages:
            bx, bw = x + 157, w - 314
            self.page_keys(y, high)
        self.panel(bx, y, bw, high, kind="hero" if is_open else None)
        self.t(bx + bw / 2, y + 23, "Unlocked" if is_open else "Locked", "b22", ON if is_open else TEXT, anchor="center")
        self.t(bx + bw / 2, y + 46, f"Tap here to lock, or wait {panel.left(t)} s" if is_open else "Tap here to use the buttons", "b15",
               ON2 if is_open else DIM, anchor="center")
        self.button(bx, y, bw, high, "lock" if is_open else "unlock")
        rows = math.ceil(len(controls.ALL) / cols)
        cw, ch = (w - GAP * (cols - 1)) / cols, (h - high - GAP * rows) / rows
        for i, c in enumerate(controls.ALL):
            self.control(x + i % cols * (cw + GAP), y + high + GAP + i // cols * (ch + GAP), cw, ch, c, sh, t, is_open)

    def page_keys(self, y, h):
        """The pages either side of this one, as two buttons."""
        import screen
        i = screen.PAGES.index(self.page)
        for x, p, text in ((X0, screen.PAGES[i - 1], "< {}"), (X0 + WIDE - 150, screen.PAGES[(i + 1) % len(screen.PAGES)], "{} >")):
            self.panel(x, y, 150, h)
            self.t(x + 75, y + h / 2 + 1, text.format(nice(p)), "b18", TEXT, anchor="center")
            self.button(x, y, 150, h, f"page:{p}")

    def control_none(self, pages):
        """No ship to control, and why."""
        if self.snap:
            self.message("Take a seat in your ship", "Its buttons show here once you're in it")
        else:
            self.no_telemetry()
        if pages:
            self.page_keys(Y0 + TALL - 80, 66)

    def control(self, x, y, w, h, c, sh, t, is_open):
        """One button: its name, what it's set to, and what a tap does."""
        st, action = controls.now(c, sh)
        said, sure = self.controls.answer(c.key, t), self.controls.waiting(action, t)
        kind = "warn" if sure else None
        self.panel(x, y, w, h, kind=kind)
        push = c.state is None
        value = c.words[0] if push or st is True else c.words[1] if st is False else st or "Not on this ship"
        col = ON if sure else FAINT if not (st or push or st is False) else AMBER if isinstance(st, str) else GREEN if st else TEXT
        self.t(x + 14, y + 11, c.name, "b16", ON2 if sure else DIM, width=w - 28)
        self.t(x + 14, y + h / 2 - 13, value, fit(value, "b26 b22 b18", w - 28), col, width=w - 28)
        if sure:
            note, ncol = "Tap again if you're sure", ON
        elif said:
            note, ncol = said[1], GREEN if said[2] else AMBER
        elif not action or not is_open:
            note, ncol = "", DIM
        else:
            note, ncol = "Tap to send" if push else f"Tap for {c.words[1 if st else 0]}", DIM
        self.t(x + 14, y + h - 27, note, "b15", ncol, width=w - 28)
        if st is True and not sure:
            self.rect(x, y, x + 5, y + h, GREEN)
        if action and is_open:
            self.button(x, y, w, h, action)

    # ---------- FLIGHT, on foot ----------
    def no_telemetry(self):
        """FLIGHT with nothing from the game: why, and what to do."""
        s = self.state
        if self.tlm_status() == "WAITING":
            return self.message("Waiting for the game's telemetry", "Navigation, missions and combat still work from the game's log")
        if self.tail.ok and s.last_ts and time.time() - s.last_ts < 120:
            return self.message("The game isn't sending telemetry", "Turn on Game Telemetry in the game's settings (it needs Star Citizen 5.0)",
                                "Navigation, missions and combat still work from the game's log")
        return self.message("Star Citizen isn't running", "Your flight data shows here once you're in the game")

    @staticmethod
    def standing(sn):
        return {"EVA": "Floating (EVA)", "SEATED": "Seated"}.get(sn["loco"], "On foot")

    def vitals(self, x, y, w, h, sn, big=False):
        """Your suit and body, as six tiles."""
        tw, th = (w - 2 * GAP) / 3, (h - GAP) / 2
        hr, bt, dr = sn["heart"] or 0, sn["temp"], sn["drunk"] or 0
        pct = lambda f: "--" if f is None else f"{f * 100:.0f}"      # noqa: E731
        for i, (lab, val, unit, frac, col) in enumerate((
                ("Oxygen", pct(sn["o2"]), "%", sn["o2"], DIM if sn["o2"] is None else MK if sn["o2"] > 0.3 else RED),
                ("Heart", f"{hr:.0f}" if hr else "--", "bpm", None, RED if hr > 140 else AMBER if hr > 110 else GREEN if hr else DIM),
                ("Body", f"{bt:.1f}" if bt is not None else "--", "°C", None, DIM if bt is None else RED if bt < 34 or bt > 40 else AMBER if bt < 35.5 or bt > 38 else GREEN),
                ("Food", pct(sn["food"]), "%", sn["food"], level_col(sn["food"])),
                ("Water", pct(sn["water"]), "%", sn["water"], level_col(sn["water"])),
                ("Drunk", f"Level {dr}" if dr else "No", "", None, AMBER if dr else GREEN))):
            (self.number if big else self.tile)(x + (i % 3) * (tw + GAP), y + (i // 3) * (th + GAP), tw, th, lab, val, unit, col, frac)

    def outside(self, x, y, w, h, sn):
        """The air, and what else is round you."""
        et, pr, gr, rad = sn["ext_temp"], sn["pressure"], sn["grav"], sn["rad"] or 0
        air = sn["breathable"]
        self.panel(x, y, w, h, "Outside")
        self.rows(x + 14, y + 40, w - 28, h - 50, [
            ("Air", DIM, "Safe" if air else "Not safe", GREEN if air else AMBER, ""),
            ("Temperature", DIM, f"{et:.0f} °C" if et is not None else "--", TEXT if et is None else RED if et < -40 or et > 60 else AMBER if et < 0 or et > 40 else TEXT, ""),
            ("Gravity", DIM, f"{gr:.2f} G" if gr is not None else "--", AMBER if (gr or 0) >= 1.6 else TEXT, ""),
            ("Pressure", DIM, f"{pr * 1013:,.0f} hPa" if pr is not None else "--", TEXT, ""),
            ("Radiation", DIM, f"{rad:.1f} R/s" if rad else "None", RED if rad > 1 else AMBER if rad else TEXT, "")], high=44)

    def foot_contract(self, x, y, w, h, c):
        """The contract you're tracking, else what Game.log has."""
        s, wide = self.state, w - 28
        if c:
            left, col = self.contract_left(c)
            self.panel(x, y, w, h, "Tracked contract", right=left, right_col=DIM if col == TEXT else col)
            yy = y + 42
            for ln in wrap(c["title"], "b19", wide):
                self.t(x + 14, yy, ln, "b19", TEXT, width=wide)
                yy += 25
            if c["giver"]:
                self.t(x + 14, yy, c["giver"], "r16", DIM, width=wide)
                yy += 24
            for ln in wrap(c["objective"], "b16", wide) if c["objective"] else ():
                self.t(x + 14, yy + 6, ln, "b16", MK, width=wide)
                yy += 22
            if c["total"]:
                frac, text = self.contract_bar(c)
                self.bar(x + 14, y + h - 54, wide, 16, frac, MK)
                self.t(x + 14, y + h - 32, text, "r16", DIM)
            return
        self.panel(x, y, w, h, "Contracts", right=f"{len(s.contracts)} active" if s.contracts else None)
        yy = y + 42
        if s.objective:
            for ln in wrap(s.objective, "b19", wide):
                self.t(x + 14, yy, ln, "b19", TEXT, width=wide)
                yy += 25
            yy += 10
        if s.contracts:
            self.rows(x + 14, yy, wide, y + h - 10 - yy, [(n, TEXT, "", DIM, "") for n in s.contracts.values()])
        elif not s.objective:
            self.t(x + 14, yy, "No contract yet", "b19", DIM)
            self.t(x + 14, yy + 28, "Accept one and it shows here", "r16", DIM)

    def foot_place(self, x, y, w, h, sn):
        """Where you are, the law there, and your money."""
        s, st, wide = self.state, self.game_stats() or {}, w - 28
        place, system = self.where()
        self.panel(x, y, w, h)
        name = place or "Place not known"
        self.t(x + 14, y + 8, name, fit(name, "b22 b19 b16", wide), TEXT, width=wide)
        above = [p for p in self.trail(sn).split(" > ") if p and p != place]
        self.t(x + 14, y + 38, ", ".join(above) or system or "", "r16", DIM, width=wide)
        tx, arm = x + 14, s.armistice if sn["armistice"] is None else sn["armistice"]
        if arm is not None:
            tx += self.tag(tx, y + 68, "Armistice" if arm else "Weapons free", GREEN if arm else RED) + 6
        cs = sn["crimestat"]                # from the telemetry (5.0), else how often Game.log saw it go up
        n = s.crimestat_ups if cs is None else cs
        if n:
            self.tag(tx, y + 68, f"CrimeStat {n:g}", RED)
        elif s.jurisdiction and s.jurisdiction != name:
            law = "No law here" if s.jurisdiction == "Ungoverned" else f"{s.jurisdiction} law"
            if measure(law, "b15") + 20 <= x + w - 14 - tx:
                self.tag(tx, y + 68, law, TEXT, False)
        tally = [f"{st[k]:,} {one if st[k] == 1 else many}" for k, one, many in (("deaths", "death", "deaths"), ("crimes", "crime", "crimes")) if st.get(k)]
        if tally:
            self.t(x + 14, y + 114, ", ".join(tally) + (" on the test server" if st.get("test") else " this patch"), "r16", DIM, width=wide)
        if st.get("spent"):
            self.t(x + 14, y + 137, f"{fmt_auec(st['spent'])} spent", "r16", DIM, width=wide)
        bal = sn["uec"] or st.get("balance")
        text = f"{bal:,}" if bal else "--"
        self.big(x + 14, y + h - 64, text, fit(text, "b30 b26 b22", wide - 50), MK if bal else DIM, "aUEC")
        made = [f"{fmt_auec(st['session_income'])} made"] if st.get("session_income") else []
        if st.get("rate"):
            made.append(f"{fmt_auec(st['rate'])} an hour")
        self.t(x + 14, y + h - 33, ", ".join(made) or "Nothing made yet this session", "r16", DIM, width=wide)

    # ---------- NAV ----------
    def page_nav(self):
        s, y = self.state, Y0 + 297
        self.nav_route(X0, Y0, WIDE, 290)
        run, note = self.cargo_now()
        self.zone_panel(X0, y, 253)
        x = X0 + 277
        if run or note:
            self.cargo_panel(x, y, 362, 253, run, note)
            x += 369
        w = X0 + WIDE - x
        self.panel(x, y, w, 253, "Recent")
        self.events(x + 14, y + 38, w - 28, 208, s.events)

    def zone_panel(self, x, y, h):
        """The rules where you are, and the server you're on. 270 wide."""
        s = self.state
        self.panel(x, y, 270, h, "Zone")
        arm = {True: ("Armistice", GREEN), False: ("Weapons free", RED), None: ("Weapons: not known", None)}[s.armistice]
        com = {True: ("Comms online", GREEN), False: ("No comms array", AMBER), None: ("Comms: not known", None)}[s.monitored]
        law = ("No law here", RED) if s.jurisdiction == "Ungoverned" else (f"{s.jurisdiction} law" if s.jurisdiction else "Law: not known", None)
        for i, (text, col) in enumerate((arm, com, law)):
            self.tag(x + 14, y + 42 + i * 46, text, col or (TEXT if "not known" not in text else DIM), bool(col), h=39, w=242, font=fit(text, "b17 b15 b14", 222))
        si = sclog.shard_info(s.shard)
        if si:      # region and server, decoded from the id; the game gives no player counts
            self.t(x + 14, y + 186, f"{si['region']} {si['zone']}, server {si['server']}", "b15", DIM, width=242)
            self.t(x + 14, y + 208, f"Joined {self.ago(s.shard_time)}" if s.shard_time else "", "r15", DIM, width=242)
        else:
            self.t(x + 14, y + 186, s.shard or "", "r15", DIM, width=242)

    def route(self):
        """Where you're going and how it's going, for NAV. going: False when you're not on the way anywhere."""
        s = self.state
        ship = self.snap and self.snap["ship"]
        q, j = ship and ship["quantum"], self.jump
        if j and j["state"] == "ARRIVED" and s.qt_state == "PLOTTED" and (s.qt_time or 0) > j["time"]:
            j = None               # a route plotted since then, from Game.log
        dest = j["dest"] if j else s.qt_dest
        state, when = (j["state"], j["time"]) if j else (s.qt_state, s.qt_time)
        place, system = self.where()
        place, n = place or "Place not known", max(s.qt_jumps, self.jumps)
        qt = ship["qt"] if ship else None
        out = {"going": False, "place": place, "system": system, "qt": qt, "jumps": f"{n} jump{'' if n == 1 else 's'} this session",
               "fuel": "" if qt is None else f"Quantum fuel {qt * 100:.0f}%" + (", low" if qt <= 0.2 else "")}
        if not state or state == "ARRIVED":
            cool, drive = q and (q["state"] == "COOLDOWN" or ship["mode"].startswith("NAV") and q["spool"] < 1), None
            if cool or q and q["calib"] > 0:       # what the quantum drive is doing, and how far through it is
                frac = q["spool"] if cool else q["calib"]
                drive = ("Quantum drive cooling down" if q["state"] == "COOLDOWN" else "Quantum drive spooling") if cool else "Lining up" if frac < 0.995 else "Lined up", frac
            return out | {"drive": drive, "note": f"Arrived {self.ago(when)}" if state else "No route set"}
        start, frac = (j or {}).get("from") or place, 0.0
        text, unit, left, right = "", "", "In quantum" if state == "TRAVELING" else f"Route set {self.ago(when)}", ""
        if state == "TRAVELING" and q:
            eta = max(0, math.ceil(q["eta"]))
            text, unit = f"{eta // 60}:{eta % 60:02d}", "to go"
            frac, left, right = 1 - q["dist"] / j["start"] if j and j["start"] else 0.0, "In quantum", f"{fmt_dist(q['dist'])} left"
        elif q and (q["state"] == "ALIGNING" or q["calib"] > 0):
            text, unit, left, right = f"{q['calib'] * 100:.0f}", "% lined up", "Hold it steady" if q["calib"] < 0.995 else "Ready to jump", fmt_dist(q["dist"]) if q["dist"] else ""
        elif q and ship["mode"].startswith("NAV") and q["spool"] < 1:
            text, unit, left = f"{q['spool'] * 100:.0f}", "% spooled", "Quantum drive spooling"
        return out | {"going": True, "dest": dest or "Your route", "start": "" if start == "Quantum travel" else start, "text": text, "unit": unit,
                      "frac": max(0.0, min(1.0, frac)), "left": left, "right": right, "title": "On the way" if state == "TRAVELING" else "Route set"}

    def way(self, x, y, w, h, frac):
        """How far along you are: a bar, with an arrow for you."""
        self.bar(x, y, w, h, frac, ON, ONTRACK)
        ax, mid = x + 14 + (w - 63) * frac, y + h / 2
        self.poly([ax, mid - 17, ax + 58, mid, ax, mid + 17, ax + 12, mid], ON)

    def nav_route(self, x, y, w, h):
        """Where you're going, and how long there is to go. With no route, where you are."""
        r = self.route()
        self.panel(x, y, w, h, kind="hero")
        if not r["going"]:
            place, system = r["place"], r["system"]
            self.t(x + 14, y + 9, "You're at", "b16", ON2)
            self.t(x + 14, y + 42, place, fit(place, "b72 b58 b46 b34", w - 28), ON, width=w - 28)
            self.t(x + 14, y + 140, f"{system} system" if system and system not in place else "", "b22", ON2)
            if r["drive"]:
                self.t(x + 14, y + 190, r["drive"][0], "b18", ON)
                self.bar(x + 14, y + 218, w - 28, 16, r["drive"][1], ON, ONTRACK)
            else:
                self.t(x + 14, y + 200, r["note"], "b26", ON)
            self.t(x + 14, y + h - 35, r["jumps"], "b17", ON2)
            return self.t(x + w - 14, y + h - 35, r["fuel"], "b17", ON2, anchor="ne")
        half = w / 2 - 30
        if r["start"]:
            self.t(x + 14, y + 9, "From", "b16", ON2)
            self.t(x + 14, y + 29, r["start"], fit(r["start"], "b32 b26 b22", half), ON, width=half)
        self.t(x + w - 14, y + 9, "To", "b16", ON2, anchor="ne")
        self.t(x + w - 14, y + 29, r["dest"], fit(r["dest"], "b32 b26 b22", half), ON, anchor="ne", width=half)
        if r["text"]:
            tw = measure(r["text"], "b104") + 6 + measure(r["unit"], "b22")
            self.big(x + (w - tw) / 2, y + 98, r["text"], "b104", ON, r["unit"], "b22", ON2)
        else:
            self.t(x + w / 2, y + 134, r["title"], "b58", ON, anchor="center")
        self.way(x + 14, y + 212, w - 28, 16, r["frac"])
        self.t(x + 14, y + h - 35, r["left"], "b17", ON2)
        self.t(x + w / 2, y + h - 35, r["fuel"], "b17", ON2, anchor="n")
        self.t(x + w - 14, y + h - 35, r["right"], "b17", ON2, anchor="ne")

    def cargo_panel(self, x, y, w, h, r, note):
        """The cargo run you're flying: what, and both stops with the next one marked. h: 130 or more."""
        self.panel(x, y, w, h, "Cargo run", right=f"{fmt_auec(r['profit'])} profit" if r else None)
        ask = "CARGO ROUTE key sets the course" if extras.on() else "Set the course on the star map"
        text, col = (ask, DIM) if not note else (note[2], MK if note[1] else AMBER)
        small = h < 200
        if r:
            what = f"{r['scu']:,} SCU {r['commodity']}"
            self.t(x + 14, y + 38, what, fit(what, "b19 b16", w - 28), TEXT, width=w - 28)
            for i, (stop, word) in enumerate((("buy", "Buy"), ("sell", "Sell"))):
                yy, on = y + (62 + i * 25 if small else 78 + i * 52), r["next"] == stop
                tw = self.tag(x + 14, yy + (0 if small else 5), word, MK if on else DIM, on, h=23 if small else 32, w=54, font="b14" if small else "b15")
                self.t(x + 24 + tw, yy + (2 if small else 10), r[stop], fit(r[stop], "b16 b15 b14" if small else "b18 b16 b14", w - 38 - tw), TEXT if on else DIM, width=w - 38 - tw)
        if not small or note:
            lines = [text] if small else wrap(text, "r15", w - 28)
            for i, ln in enumerate(lines):
                self.t(x + 14, y + h - 10 - 20 * (len(lines) - i), ln, "r15", col, width=w - 28)

    def mission_hero(self, x, y, w, h):
        """The contract you're tracking, else what Game.log says you're on."""
        s, c = self.state, self.snap and self.snap["contract"]
        if c:       # the one you're tracking, from the telemetry (5.0)
            left, col = self.contract_left(c)
            self.panel(x, y, w, h, kind="bad" if col == RED else "warn" if col == AMBER else "hero")
            self.t(x + 14, y + 9, ", ".join(p for p in (c["giver"], c["title"] if c["objective"] else "") if p) or "Tracked contract", "b16", ON2, width=w - 130)
            text = c["objective"] or c["title"]
            font = fit(text, "b44 b38", w - 28)
            lines = [text] if measure(text, font) <= w - 28 else wrap(text, "b34", w - 28)
            for i, ln in enumerate(lines):
                self.t(x + 14, y + 34 + i * 44, ln, font if len(lines) == 1 else "b34", ON, width=w - 28)
            bw = w - 28
            if left:
                n, unit = re.match(r"([\d:]*)\s*(.*)", left).groups()
                font = "b88" if len(n) < 4 else "b72"
                if n:
                    tw = measure(n, font) + 6 + measure(unit, "b18")
                    self.big(x + w - 14 - tw, y + h - 18 - 0.715 * size_of(font), n, font, ON, unit, "b18", ON)
                else:
                    tw = measure(unit, "b32")
                    self.t(x + w - 14 - tw, y + h - 52, unit, "b32", ON)
                bw -= tw + 34
            if c["total"]:
                frac, text = self.contract_bar(c)
                n, _, unit = text.partition(" ")
                self.big(x + 14, y + h - 92, n, "b50", ON, unit, "b18", ON2)
                self.bar(x + 14, y + h - 40, bw, 22, frac, ON, ONTRACK)
        else:
            some = s.objective or s.contracts
            self.panel(x, y, w, h, kind="hero" if some else None)
            text = s.objective or (f"{len(s.contracts)} contract{'s' if len(s.contracts) > 1 else ''} active" if some else "No contract yet")
            self.t(x + 14, y + 9, "Current objective" if s.objective else "Missions", "b16", ON2 if some else DIM)
            lines = [text] if measure(text, "b44") <= w - 28 else wrap(text, "b38", w - 28)
            for i, ln in enumerate(lines):
                self.t(x + 14, y + 36 + i * 48, ln, "b44" if len(lines) == 1 else "b38", ON if some else TEXT, width=w - 28)
            self.t(x + 14, y + h - 36, f"Set {self.ago(s.objective_time)}" if s.objective else "Track one in the game to see how it's going" if some else "Accept one and it shows here",
                   "b18", ON2 if some else DIM)

    def active_contracts(self, x, y, w, h):
        s = self.state
        self.panel(x, y, w, h, "Active contracts", right=str(len(s.contracts)) if s.contracts else None)
        if s.contracts:
            self.rows(x + 14, y + 38, w - 28, h - 44, [(n, TEXT, "", DIM, "") for n in list(s.contracts.values())[::-1]])
        else:
            self.t(x + 14, y + 42, "None", "r16", DIM)

    def mission_tally(self):
        s = self.state
        return [(lab, f"{n:,}", col if n else TEXT) for lab, n, col in (
            ("Done", s.contracts_done, GREEN), ("Failed", s.contracts_failed, AMBER), ("Objectives", s.objectives_done, TEXT))]

    def mission_log(self, x, y, w, h):
        self.panel(x, y, w, h, "Mission log")
        self.events(x + 14, y + 38, w - 28, h - 46, [e for e in self.state.events if e[1] in ("mission", "fail", "obj")])

    def page_missions(self):
        x, y2, half = X0, Y0 + 287, (WIDE - GAP) / 2
        self.mission_hero(x, Y0, WIDE, 280)
        self.active_contracts(x, y2, half, 156)
        tw = (half - 2 * GAP) / 3
        for i, (lab, n, col) in enumerate(self.mission_tally()):
            self.tile(x + i * (tw + GAP), y2 + 163, tw, 100, lab, n, color=col)
        x2, h2 = x + half + GAP, 263
        run, note = self.cargo_now()
        if run or note:
            self.cargo_panel(x2, y2, half, 126 if not note else 146, run, note)
            top = 133 if not note else 153
            y2, h2 = y2 + top, h2 - top
        self.mission_log(x2, y2, half, h2)

    # ---------- HAULING ----------
    def hold_panel(self, x0, y, w, jobs):
        """The hold as crates, and what's in it. Returns (the ship, whether some of the cargo's size isn't known). 120 high."""
        s, (room, ship) = self.state, self.hold()
        (on, on_more), (load, load_more) = hauls.aboard(jobs), hauls.to_load(jobs)
        about = "~" if hauls.loading(jobs) else ""
        scus = lambda n, more: (f"{about}{n:,}+" if n else "?") if more else f"{about if n else ''}{n:,}"      # noqa: E731
        over = room and on + load > room
        self.panel(x0, y, w, 120, kind="warn" if over else "hero")
        full = max(room, on + load) or 46
        n = min(full, 46 if w < 1500 else 96)
        n += n % 2
        cols, a = n // 2, min(n, math.ceil(on / full * n))
        b = a + math.ceil(load / full * n)
        cw = (w - 28 - 3 * (cols - 1)) / cols
        for i in range(n):
            cx, cy = x0 + 14 + (i % cols) * (cw + 3), y + 14 + (i // cols) * 29
            if i < a:
                self.rect(cx, cy, cx + cw, cy + 26, ON)
            else:
                self.rect(cx + 1, cy + 1, cx + cw - 1, cy + 25, "" if i < b else ONTRACK, ON if i < b else "", 2)
        parts = [(scus(on, on_more), "aboard"), (scus(load, load_more), "to load")]
        parts.append((f"{on + load - room:,}", "SCU too much") if over else (f"{room:,}", f"SCU {ship}") if room else ("", "Hold size not known"))
        parts += [(f"{s.hauls.done + self.run_totals[0]:,}", "delivered"), (f"{s.hauls.earned + self.run_totals[1]:,}", "earned")]
        wide = [measure(v, "b21") + 6 + measure(k, "b16") for v, k in parts]
        gap, x = (w - 28 - sum(wide)) / (len(parts) - 1), x0 + 14
        for (v, k), pw in zip(parts, wide):
            self.big(x, y + 89, v, "b21", ON, k, "b16", ON2)
            x += pw + gap
        return ship, on_more or load_more

    def page_hauling(self):
        jobs, here = self.haul_jobs(), self.where()[0]
        ship, unsure = self.hold_panel(X0, Y0, WIDE, jobs)
        # ---- where to go, in order ----
        todo = hauls.stops(jobs, here)
        gone = any(d["lost"] for h in jobs for d in h["drops"])
        y, w, x2, w2 = Y0 + 127, 651, X0 + 658, 350
        if not todo:
            self.panel(X0, y, w, 423)
            self.t(X0 + 14, y + 12, "Cargo lost with the ship" if gone else "No hauling contracts", "b32", RED if gone else TEXT)
            self.t(X0 + 14, y + 62, "Abandon the contract, or take another" if gone else "Accept one, or press Fly this run on Trade routes", "r18", DIM)
        else:
            self.haul_next(X0, y, w, 122, todo, ship, here)
            self.panel(X0, y + 129, w, 294, "Then", right=f"{len(todo) - 1} more" if len(todo) > 1 else None)
            if len(todo) == 1:
                self.t(X0 + 14, y + 171, "Nothing: that's the last stop", "r16", DIM)
            rows = 5 if len(todo) <= 6 else 4
            for i, st in enumerate(todo[1:rows + 1]):
                yy = y + 168 + i * 50
                if i:
                    self.line([X0 + 14, yy - 3, X0 + w - 14, yy - 3], EDGE)
                self.t(X0 + 14, yy + 1, str(i + 2), "b16", DIM)
                notes = (["No loading dock"] if hauls.no_dock(ship, st["place"]) else []) + ([f"{st['contracts']} contracts"] if st["contracts"] > 1 else [])
                nw = sum(measure(k, "b14") + 14 for k in notes)
                self.t(X0 + 40, yy + 1, st["place"] or "See the contract", "b16", TEXT, width=w - 60 - nw)
                rx = X0 + w - 14
                for k in notes:
                    self.t(rx, yy + 2, k, "b14", RED if k.startswith("No") else DIM, anchor="ne")
                    rx -= measure(k, "b14") + 14
                self.t(X0 + 40, yy + 22, self.stop_runs(st, "r15", "b15", DIM), "r15", DIM, width=w - 60)
            if len(todo) - 1 > rows:
                self.t(X0 + 40, y + 174 + rows * 50, f"and {len(todo) - 1 - rows} more", "r16", DIM)
        self.haul_contracts(x2, y, w2, 423, jobs, todo, ship, gone, unsure)

    @staticmethod
    def stop_runs(st, font, bold, col, dark=False):
        """What to do at a stop, as runs of text: Drop 24 Titanium, Load 16 Quartz."""
        runs = []
        for what, word, wc in (("drop", "Drop ", GREEN), ("load", "Load ", AMBER)):
            if st[what]:
                runs += [("   " if runs else "", font, col), (word, bold, col if dark else wc), (hauls.words(st[what]), font, col)]
        return runs

    def haul_next(self, x, y, w, h, todo, ship, here):
        """The stop to do now, in white."""
        st = todo[0]
        self.panel(x, y, w, h, kind="next")
        if st["here"]:
            text = "You're here: " + " and ".join(k for k in ("drop", "load") if st[k]) + " now"
        else:
            later = here and next((k["place"] for k in todo[1:] if k["place"] and hauls.same_place(k["place"], here)), None)
            text = "1. Fly here next" + (f" (nothing to do at {later} yet)" if later else "")
        rx = x + w - 124
        for k in (["No loading dock"] if hauls.no_dock(ship, st["place"]) else []) + ([f"{st['contracts']} contracts"] if st["contracts"] > 1 else []):
            self.t(rx, y + 9, k, "b16", "reddark" if k.startswith("No") else ON2, anchor="ne")
            rx -= measure(k, "b16") + 16
        self.t(x + 14, y + 9, text, "b16", ON2, width=rx - x - 20)
        name = st["place"] or "See the contract"
        self.t(x + 14, y + 28, name, fit(name, "b44 b36 b28 b22", w - 28), ON, width=w - 28)
        runs = self.stop_runs(st, "b19", "b19", ON, dark=True)
        if sum(measure(r[0], r[1]) for r in runs) > w - 28:
            runs = self.stop_runs(st, "b15", "b15", ON, dark=True)
        self.t(x + 14, y + h - 35, runs, "b19", ON, width=w - 28)

    def haul_contracts(self, x, y, w, h, jobs, todo, ship, gone, unsure):
        self.panel(x, y, w, h, "Contracts and cargo run" if any(c.get("run") for c in jobs) else "Contracts", right=str(len(jobs)) if jobs else None)
        if not jobs:
            self.t(x + 14, y + 42, "None", "r16", DIM)
        rows = 6 if len(jobs) <= 6 else 5
        for i, c in enumerate(jobs[:rows]):
            yy, (what, state, col, way) = y + 40 + i * 54, self.job_line(c)
            aboard = col == GREEN           # aboard, or being delivered: all of it on green
            if aboard:
                self.rect(x + 6, yy - 3, x + w - 6, yy + 46, GREEN)
            elif i:
                self.line([x + 14, yy - 4, x + w - 14, yy - 4], EDGE)
            sw = measure(state, "b15") + 12
            self.t(x + 14, yy, what, "b16", ON if aboard else TEXT, width=w - 28 - sw)
            self.t(x + w - 14, yy + 1, state, "b15", ON if aboard else col, anchor="ne")
            self.t(x + 14, yy + 23, self.way_runs(c, way, ship, "r15", "b15", aboard), "r15", ON if aboard else DIM, width=w - 28)
        if len(jobs) > rows:
            self.t(x + 14, y + 42 + rows * 54, f"and {len(jobs) - rows} more", "r16", DIM)
        note = self.haul_note(todo, ship, gone, unsure)
        if note:
            self.t(x + 14, y + h - 31, note[0], fit(note[0], "b15 b14", w - 28), note[1], width=w - 28)

    @staticmethod
    def way_runs(c, way, ship, font, bold, aboard):
        """From where to where, after a flag if somewhere on it has no autoload: red if your ship can't do without."""
        flag = [("No autoload   ", bold, ON if aboard else RED if hauls.needs_dock(ship) else AMBER)] if hauls.no_autoload(c) else []
        return flag + [(way, font, ON if aboard else DIM)]

    @staticmethod
    def job_line(c):
        """A hauling contract in a few words: (what, how it's going, its colour, from where to where)."""
        scus = lambda n, more: (f"{n:,}+" if n else "?") if more else f"{n:,}"      # noqa: E731
        ds = c["drops"]
        loaded, got, scu = sum(d["loaded"] for d in ds), sum(d["got"] for d in ds), sum(d["scu"] or 0 for d in ds)
        n, (picked, picks) = scus(scu, any(d["scu"] is None for d in ds)), c["picked"]
        done, part = sum(d["done"] for d in ds), sum(d.get("in", 0) for d in ds)
        state, col = (("Lost", RED) if any(d["lost"] for d in ds) else (f"{'~' if any(d.get('about') for d in ds) else ''}{got:,} of {n}", GREEN) if got else (f"{done} of {len(ds)} dropped", GREEN) if done
                      else ("Part dropped", GREEN) if any(d["started"] for d in ds) else ("Aboard", GREEN) if loaded == len(ds)
                      else (f"{picked} of {picks} loaded", AMBER) if picked else (f"~{part:,} of {n}", AMBER) if part else ("Part loaded", AMBER) if any(d["begun"] for d in ds) else ("Bought, to load" if c.get("bought") else "To load", AMBER))
        items, tos = list(dict.fromkeys(d["item"] for d in ds)), list(dict.fromkeys(d["to"] or "?" for d in ds))
        return (f"{n + ' SCU ' if scu else ''}{items[0] if len(items) == 1 else f'{len(items)} kinds'}", state, col,
                f"{' / '.join(p or '?' for p in c['from'])} to {tos[0] if len(tos) == 1 else f'{len(tos)} places'}")

    @staticmethod
    def haul_note(todo, ship, gone, unsure):
        """(what to watch out for with these contracts, its colour), or None."""
        if gone:
            return "Lost with the ship: abandon that contract", RED
        if any(hauls.no_dock(ship, st["place"]) for st in todo):
            return f"The {ship} can't load at every stop", RED
        if any(st["here"] and st["contracts"] > 1 for st in todo):
            # Cargo Services has finished one contract and left the other (5.0 HOTFIX, Hull C, 2026-12-23)
            return "Check each contract is done before you go", AMBER
        if unsure:
            return "?: track the contract to see its SCU", DIM
        return None

    # ---------- COMBAT ----------
    def page_combat(self):
        s, sh, d, now = self.state, self.snap and self.snap["ship"], self.damage, time.time()
        y2 = Y0 + 278
        law, law_col, cs = self.law()
        tiles = [("Kills", s.kills, RED if s.kills else TEXT), ("Lost", s.lost, AMBER if s.lost else TEXT)]
        if sh and self.snap["turret"]:
            self.gun_panel(X0, Y0, 527, 271, sh)
            self.fight_panel(X0 + 534, Y0, WIDE - 534, 271, sh, 0.62)
            tiles = [(lab, none if frac is None else self.level_text(lab, frac), level_col(frac)) for lab, frac, none in self.levels(sh)] + tiles
        elif sh:
            for i, (lab, frac, none) in enumerate(self.levels(sh)):
                x, col = X0 + i * 267, level_col(frac)
                self.panel(x, Y0, 260, 271)
                self.t(x + 14, Y0 + 9, [(lab, "b16", DIM)] + ([("  -" + d.pct(d.hit), "b16", RED)] if lab == "Hull" and d.recent(now) else []), "b16")
                text = none if frac is None else d.left(frac)[:-1] if lab == "Hull" else f"{frac * 100:.0f}"
                font = "b46" if frac is None else fit(text, "b104 b88 b72", 204)
                self.big(x + 14, Y0 + 125 - 0.36 * size_of(font), text, font, col, "" if frac is None else "%", "b26")
                self.bar(x + 14, Y0 + 237, 232, 20, frac, col)
            self.fight_panel(X0 + 534, Y0, WIDE - 534, 271, sh, 0.62)
            cm = list((sh["cm"] or {}).items())[:2] or [("Decoy", None), ("Noise", None)]
            tiles += [(nice(k), "--" if v is None else v or "None", RED if v == 0 else TEXT if v else DIM) for k, v in cm]
        else:
            self.kill_tally(X0, Y0, 527, 271)
            self.law_panel(X0 + 534, Y0, WIDE - 534, 271)
            tiles += [("Crimes", len(s.crimes), RED if s.crimes else TEXT), ("CrimeStat", f"{cs:g}", RED if cs else TEXT)]
        tiles += [("", "", TEXT)] * (4 - len(tiles))
        for i, (lab, v, col) in enumerate(tiles):
            self.tile(X0 + (i % 2) * 138.5, y2 + (i // 2) * 139.5, 131.5, 132.5, lab, f"{v:,}" if isinstance(v, int) else v, color=col)
        self.kill_feed(X0 + 277, y2, WIDE - 277, 272, list(s.feed_list)[-5:][::-1], law, law_col)

    def law(self):
        """(your CrimeStat, or whether weapons are allowed here, its colour, the CrimeStat itself)."""
        arm, cs = self.state.armistice, (self.snap or {}).get("crimestat")
        cs = self.state.crimestat_ups if cs is None else cs
        return (f"CrimeStat {cs:g}" if cs else {True: "Armistice", False: "Weapons free", None: None}[arm], RED if cs or arm is False else GREEN, cs)

    def fight_panel(self, x, y, w, h, sh, size):
        """Your ship in its shields, whether you're being shot at and what it's cost you."""
        d, now = self.damage, time.time()
        fight = d.last and now - d.last < d.QUIET
        self.panel(x, y, w, h)
        title, col = self.threat(sh, fight)
        self.t(x + 14, y + 8, title, "b26", col)
        self.t(x + w - 14, y + 14, f"Hit {self.since(now - d.last)}" if d.last else "Not hit yet", "b16", DIM, anchor="ne")
        self.ship(x + w / 2, y + (141 if h < 400 else h / 2 + 10), size, sh)
        if d.last:
            low = "" if d.low is None else f"shields down to {d.low * 100:.0f}%"
            lost = f"{d.pct(d.lost)} hull lost" if d.lost else "No hull lost"
            self.t(x + 14, y + h - 29, ("" if fight else "Last fight: ") + ", ".join(p for p in (lost.lower() if not fight else lost, low) if p), "b15", RED if d.lost and fight else DIM, width=w - 28)

    def threat(self, sh, fight):
        """(the worst thing going on, its colour): a missile, shots and the side they come from, or being targeted."""
        lit = {k for k, st in sh["lights"].items() if st.startswith(("MINOR", "MAJOR"))}
        side = self.damage.from_side(time.time())
        if "misl" in lit:
            return "Missile", RED
        if side:
            return {"FRONT": "Hit from the front", "BACK": "Hit from behind"}.get(side, f"Hit from the {side.lower()}"), RED
        return ("Under fire", RED) if fight else ("Targeted", AMBER) if "radr" in lit else ("Clear", TEXT)

    def gun_panel(self, x, y, w, h, sh):
        """In a turret: whether its guns will fire, big enough to see without looking away for long, and which they are."""
        each = sh["weapons"]
        n, ready, on = len(each), sum(r and p for _, p, r in each), sum(p for _, p, _ in each)
        word, col = (("No gun data", DIM) if not n else ("Ready", GREEN) if ready == n else (f"{ready} of {n} ready", AMBER) if ready
                     else ("Not ready", AMBER) if on else ("No power", RED))
        self.panel(x, y, w, h, self.snap["turret"])
        font = fit(word, "b88 b72 b46", w - 28)
        self.big(x + 14, y + 92 - 0.36 * size_of(font), word, font, col)
        groups = {}
        for nm, p, r in each:
            groups.setdefault(guns.name(nm), []).append(p and r)
        rows = [((f"{len(g)}x " if len(g) > 1 else "") + nm, TEXT, f"{sum(g)} of {len(g)}" if len(g) > 1 else "", GREEN if all(g) else AMBER, "")
                for nm, g in groups.items()]
        if rows:
            self.rows(x + 14, y + 150, w - 28, h - 160, rows, high=38)

    def law_panel(self, x, y, w, h):
        """On foot: your last kill and the law here."""
        s = self.state
        self.panel(x, y, w, h)
        self.t(x + 14, y + 8, "On foot" if self.snap else "No ship data", "b26", TEXT)
        last = next((f for f in reversed(s.feed_list) if f[1] == "you"), None)
        self.rows(x + 14, y + 56, w - 28, 200, [
            ("Last kill", DIM, self.ago(last[0]) if last else "None", TEXT, ""),
            ("Weapons", DIM, {True: "Not allowed here", False: "Allowed here", None: "Not known"}[s.armistice], {True: GREEN, False: RED, None: DIM}[s.armistice], ""),
            ("Law", DIM, s.jurisdiction or "Not known", RED if s.jurisdiction == "Ungoverned" else TEXT, ""),
            ("Last crime", DIM, s.crimes[-1][1] if s.crimes else "None", RED if s.crimes else GREEN, "")], high=48)

    def kill_tally(self, x, y, w, h):
        """On foot: who's been destroying ships near you."""
        s = self.state
        self.panel(x, y, w, h, "Kills near you", right=str(sum(s.tally.values())) if s.tally else None)
        top = sorted(s.tally.items(), key=lambda k: -k[1])[:int((h - 44) // 37)]
        if not top:
            self.t(x + 14, y + 42, "None yet", "r16", DIM)
        for i, (who, n) in enumerate(top):
            yy, you = y + 40 + i * 37, who == "You"
            self.t(x + 14, yy, who, "b16", RED if you else TEXT, width=w - 90)
            self.t(x + w - 14, yy, n, "b16", RED if you else TEXT, anchor="ne")
            self.bar(x + 14, yy + 23, w - 28, 5, n / top[0][1], RED if you else FAINT)

    def kill_feed(self, x, y, w, h, rows, law, law_col):
        """Ships destroyed near you, newest first, two lines each: who got what and whose side it was on,
        then the ship's role, size and what did it. Your kills in red, your own ships lost in orange,
        crashes with a nickname. Ships only: the game no longer logs deaths on foot."""
        self.panel(x, y, w, h, "Kill feed", right=law, right_col=law_col)
        if not rows:
            self.t(x + 14, y + 42, "Nothing destroyed near you yet", "r16", DIM)
        side_cols = {"PLAYER": MK, "CRIMINAL": RED, "PIRATE": RED, "NINE TAILS": RED, "VANDUUL": RED,
                     "CIVILIAN": GREEN, "SECURITY": GREEN, "UEE": GREEN}
        for i, (ts, kind, who, ship, info) in enumerate(rows):
            yy = y + 38 + i * 46
            if i:
                self.line([x + 14, yy - 2, x + w - 14, yy - 2], EDGE)
            self.t(x + 14, yy + 1, self.hhmm(ts), "b16", DIM)
            side = nice(info["side"])
            self.t(x + w - 14, yy + 2, side, "b15", side_cols.get(info["side"], DIM), anchor="ne")
            x0, room = x + 76, w - 90 - measure(side, "b15") - 14
            nick = self.nickname(ts, ship, who) if kind in ("lost", "crash") else ""
            col = {"you": RED, "lost": AMBER}.get(kind, TEXT)
            if kind in ("lost", "crash"):
                name = f"Your {ship}" if kind == "lost" else ship
                self.t(x0, yy + 1, [(name, "b16", col)] + ([(f"  {nick}", "r16", MK)] if nick else []), "b16", col, width=room)
            else:
                self.t(x0, yy + 1, [("You" if kind == "you" else who, "b16", col), (" destroyed ", "r16", DIM), (ship, "b16", TEXT)], "b16", col, width=room)
            how = who if kind in ("lost", "crash") else "" if info["cause"] == "Combat" else info["cause"]
            facts = [f for f in (self.ship_facts(info["class"], ship), f"By {how}" if kind == "lost" and how not in
                                 ("Destroyed", info["cause"]) else how, self.ago(ts)) if f]
            self.t(x0, yy + 22, ", ".join(facts), "r14", DIM, width=w - 100)

    def ship_facts(self, cls, name):
        """'Light Fighter · Small' for a ship in the feed, from the ship list ("" if it isn't there)."""
        if not self.ships or not self.ships.index:
            return ""
        if cls not in self._facts:
            # the game's RSI_Aurora_LN is RSI_Aurora_GS_LN in the list
            m = self.ships.find(cls, cls.replace("RSI_Aurora_", "RSI_Aurora_GS_"), name) or {}
            self._facts[cls] = ", ".join(x for x in (m.get("focus"), m.get("size")) if x)
        return self._facts[cls]

    # What the kill feed calls a ship that went without anyone's help, by how it went
    NICKNAMES = {
        "Collision": ("Lawn Dart", "Captain Crunch", "Gravity Tester", "Professional Pancake", "Insurance Claimant",
                      "Found The Ground", "Certified Crater", "Brakes Optional", "Bug On A Windscreen", "Parking Expert"),
        "Self-destruct": ("Rage Quitter", "Pressed The Wrong Button", "Own Worst Enemy"),
        "Out of bounds": ("Sat Nav Victim", "Took A Wrong Turn"),
        "Critical failure": ("Skipped The Service", "Warranty Expired"),
    }

    def nickname(self, ts, ship, how):
        """A funny name for a crash ("" if its cause has none); the same one every time that crash is drawn."""
        names = self.NICKNAMES.get(how)
        return names[zlib.crc32(f"{ts}{ship}".encode()) % len(names)] if names else ""

    RARITY_RANK = {"FFA630": 5, "C77DFF": 4, "4DA6FF": 3, "44FF44": 2, "C8D0DA": 1}

    SCAN_TYPES = {"Ship": "Ship mining", "Asteroid": "Asteroid", "ROC": "ROC mining", "FPS": "Hand mining",
                  "Salvage": "Salvage", "Harvestable": "Harvestable"}

    def scan_label(self, r):
        """(name, colour, kind of scan) for a reading."""
        names = r.get("names") or []
        if len(names) == 1:
            return names[0][0], "#" + names[0][1], self.SCAN_TYPES.get(names[0][2], names[0][2] or "")
        if names:
            return " / ".join(n[0] for n in names[:3]), AMBER, "Could be any of these"
        return "Unknown", DIM, "Not in the signature list"

    def scan_value(self, r, prices):
        """(best sell price per SCU, where) for a reading that names one thing, else (0, None)."""
        names = r.get("names") or []
        if len(names) != 1:
            return 0, None
        base = re.sub(r" x\d+$", "", names[0][0])
        return prices.get(ORE_COMMODITY.get(base, base).lower(), (0, None))

    def remember_scans(self, reads, prices):
        """Keep what's been scanned this session (while this page was open), by name."""
        now = time.time()
        for r in reads:
            if len(r.get("names") or []) != 1:   # unknown, or could be several things: not kept
                continue
            label, colour, _ = self.scan_label(r)
            base = re.sub(r" x\d+$", "", label)
            h = self._scan_log.setdefault(base, {"label": base, "colour": colour, "count": 0, "seen": set(), "last": now,
                                                 "rank": self.RARITY_RANK.get(colour.lstrip("#").upper(), 0),
                                                 "value": self.scan_value(r, prices)[0]})
            if r.get("total") not in h["seen"]:   # a new rock of this kind (a different total)
                h["seen"].add(r.get("total"))
                h["count"] += 1
            h["last"] = now

    def refinery_jobs(self):
        """The refinery jobs on Careers not collected yet: [(ready unix time, where, what)], soonest first."""
        out = []
        for j in self.cfg.get("refinery_jobs") or []:
            if not isinstance(j, dict) or j.get("done") or not isinstance(j.get("ready"), (int, float)):
                continue
            what = ", ".join(f"{it.get('name', '')} {it['scu']:g} SCU" if it.get("scu") else it.get("name", "")
                             for it in j.get("items") or [] if isinstance(it, dict))
            out.append((j["ready"], j.get("where") or j.get("refinery") or "", what))
        return sorted(out)

    @staticmethod
    def refinery_left(ready):
        """(text, colour) for a job's time left: Ready, "3 h 05 m" or "12 min"."""
        left = ready - time.time()
        if left <= 0:
            return "Ready", GREEN
        h, m = int(left // 3600), int(left % 3600 // 60)
        return (f"{h} h {m:02d} m" if h else f"{m} min"), TEXT

    # ---------- MINING ----------
    def scan_status(self, sc):
        """(is the scan reader reading, what to say about it, its colour)."""
        if sc is None:
            return False, "Scan reader is off", RED
        if sc.get("scanning") and sc.get("state") == "reading":
            return True, "Reading the screen", GREEN
        if not sc.get("available"):
            return False, f"Scanner not available: {sc.get('why') or ''}".rstrip(": "), AMBER
        return bool(sc.get("scanning")), "Waiting for Star Citizen to be in front", AMBER

    def price_note(self, age):
        """How old the prices are, and the colour to say it in."""
        if self.prices.updating:
            return "Updating prices", DIM
        if age is None:
            return "No prices", AMBER
        if age >= 86400:
            return f"Prices {age // 86400:.0f} day{'s' if age >= 2 * 86400 else ''} old", AMBER
        return (f"Prices {age // 3600:.0f} h old" if age >= 3600 else f"Prices {max(age // 60, 1):.0f} min old"), DIM

    def best_rock(self, x, y, w, h, reads, prices, sc):
        """The rock worth the most, or how to scan one."""
        old, old_col = self.price_note(self.prices.get(fresh=True)[1])
        if reads:
            r = reads[0]
            label, _, sub = self.scan_label(r)
            val, where = self.scan_value(r, prices)
            self.panel(x, y, w, h, kind="hero")
            self.t(x + 14, y + 9, "Best in view" if val and len(reads) > 1 else sub, "b16", ON2)
            font = fit(label, "b42 b34 b28", w - 28)
            for i, ln in enumerate(wrap(label, font, w - 28)):
                self.t(x + 14, y + 48 + i * size_of(font) * 1.15, ln, font, ON, width=w - 28)
            if val:
                text = f"{val:,.0f}"
                font = fit(text, "b92 b80 b66 b54", w - 112)
                self.big(x + 14, y + h - 77 - 0.715 * size_of(font), text, font, ON, "per SCU", "b18", ON2)
            else:
                self.t(x + 14, y + h - 122, "Could be any of these" if len(r.get("names") or []) > 1 else "No price for this", "b22", ON)
            self.t(x + 14, y + h - 56, f"Best at {where}" if val else "", "b17", ON, width=w - 28)
            self.t(x + 14, y + h - 32, f"RS {r.get('total', 0):,}. {old}", "b15", ON2, width=w - 28)
        else:
            self.panel(x, y, w, h, "Scan a rock")
            self.t(x + 14, y + 52, "No scans yet" if sc else "Scanner off", "b38", TEXT)
            hint = "Ping, then look at the rocks: what they're worth shows here" if sc else "Turn on Scan reading at the top of Verse Quartermaster"
            for i, ln in enumerate(wrap(hint, "r18", w - 28)):
                self.t(x + 14, y + 112 + i * 26, ln, "r18", DIM, width=w - 28)
            self.t(x + 14, y + h - 34, old, "b15", old_col)

    def rock(self, x, y, w, h, r, prices):
        """Another rock in view: what it is, and what it sells for."""
        label, colour, sub = self.scan_label(r)
        val, where = self.scan_value(r, prices)
        self.t(x + 14, y + 9, label, fit(label, "b19 b16 b14", w - 28), colour, width=w - 28)
        if val:
            self.big(x + 14, y + 62, f"{val:,.0f}", "b34", TEXT)
        else:
            self.t(x + 14, y + 56, "No price", "b22", DIM)
        self.t(x + 14, y + h - 32, where if val else nice(sub), "r15", DIM, width=w - 28)

    def scanned_panel(self, x, y, w, h, status=None, col=None):
        """What's been scanned this session, the rarest first."""
        hist = sorted(self._scan_log.values(), key=lambda k: (-k["rank"], -k["value"], -k["last"]))
        self.panel(x, y, w, h, "Scanned", right=status, right_col=col)
        if not hist:
            self.t(x + 14, y + 42, "Nothing scanned yet this session", "r16", DIM)
        else:
            self.rows(x + 14, y + 38, w - 28, h - 46, [(k["label"], k["colour"], (f"x{k['count']}   " if k["count"] > 1 else "") + self.hhmm(k["last"]), DIM, "") for k in hist])

    def refinery_panel(self, x, y, w, h):
        """The refinery jobs on Careers, the soonest first."""
        jobs = self.refinery_jobs()
        ready = sum(1 for k in jobs if k[0] <= time.time())
        self.panel(x, y, w, h, "Refinery", right=f"{ready} ready" if ready else str(len(jobs)) if jobs else None, right_col=GREEN if ready else DIM)
        if not jobs:
            self.t(x + 14, y + 42, "No refinery jobs", "r16", DIM)
            self.t(x + 14, y + 66, "Add them on Careers", "r15", DIM)
        fits = max(1, int((h - 44) // 48))
        for i, (when, where, what) in enumerate(jobs[:fits]):
            yy, (text, col) = y + 40 + i * 48, self.refinery_left(when)
            if i:
                self.line([x + 14, yy - 3, x + w - 14, yy - 3], EDGE)
            self.t(x + 14, yy, where or "Refinery", "b16", TEXT, width=w - 40 - measure(text, "b16"))
            self.t(x + w - 14, yy, text, "b16", col, anchor="ne")
            more = f"and {len(jobs) - fits} more after this" if i == fits - 1 and len(jobs) > fits else ""
            self.t(x + 14, yy + 21, more or what or "", "r14", DIM, width=w - 28)

    # ---------- SALVAGE ----------
    SALVAGE_GOODS = (("RMC", "Recycled Material Composite"), ("CMAT", "Construction Materials"))

    def page_salvage(self):
        """Salvage, from what the game reports: the claim you're working (Game.log), wreck scans (the scan
        reader, as on MINING), RMC and CMAT prices, and claims done this session.
        The game doesn't say how full the buffer is, whether the beam is firing or what's in the hold."""
        h, w = 296, 671
        self.claim_panel(X0, Y0, w, h)
        self.salvage_prices(X0 + w + GAP, Y0, WIDE - w - GAP, h)
        y, h2 = Y0 + h + GAP, TALL - h - GAP
        self.wreck_panel(X0, y, 292, h2)
        self.refinery_panel(X0 + 299, y, 366, h2)
        self.claims_panel(X0 + 672, y, 336, h2)

    def claim_panel(self, x, y, w, h):
        """The claim you're working and how far you've got, or that there isn't one."""
        s, sh = self.state, self.snap and self.snap["ship"]
        claims = list(s.salvage.values())
        cl = claims[-1] if claims else None
        self.panel(x, y, w, h, kind="hero" if cl else None)
        if not cl:
            self.t(x + 14, y + 9, "Salvage", "b16", DIM)
            self.t(x + 14, y + 36, "No salvage claim", "b44", TEXT)
            self.t(x + 14, y + 104, "Take a salvage rights contract and it shows here", "r18", DIM)
            if sh:
                lev = None if sh["shields_off"] else sh["shield_level"]
                bw = (w - 28 - 3 * 18) / 4
                for i, (lab, frac) in enumerate((("Hull", sh["hull"]), ("Shields", lev), ("Hydrogen", sh["h2"]), ("Quantum", sh["qt"]))):
                    bx = x + 14 + i * (bw + 18)
                    self.t(bx, y + h - 56, lab, "b15", DIM)
                    self.t(bx + bw, y + h - 56, "--" if frac is None else f"{math.floor(frac * 100 + 1e-6)}%", "b15", level_col(frac), anchor="ne")
                    self.bar(bx, y + h - 28, bw, 14, frac, level_col(frac))
        else:
            self.t(x + 14, y + 9, f"Claim {cl['claim']}" + (f", {len(claims)} open" if len(claims) > 1 else ""), "b16", ON2)
            font = fit(cl["wreck"], "b72 b58" if h > 400 else "b44 b36", w - 28)
            for i, ln in enumerate(wrap(cl["wreck"], font, w - 28)):
                self.t(x + 14, y + 32 + i * max(44, size_of(font) * 1.2), ln, font, ON, width=w - 28)
            locate, sw = cl["stage"] == "LOCATE", (w - 28 - 16) / 3
            for i, (name, note, done, now) in enumerate((("Accepted", self.hhmm(cl["accepted"]), True, False),
                                                         ("Locate it", cl["where"] or "Place comes next", not locate, locate),
                                                         ("Salvage it", "", False, not locate))):
                bx = x + 14 + i * (sw + 8)
                self.rect(bx, y + h - 86, bx + sw, y + h - 74, ON if done or now else ONTRACK)
                self.t(bx, y + h - 66, name, "b21", ON if now else ON2)
                self.t(bx, y + h - 38, note, "b15", ON if now else ON2, width=sw)

    def salvage_prices(self, x, y, w, h, big=False):
        """What RMC and CMAT sell for."""
        system, th = self.where()[1], (h - GAP) / 2
        self.prices.get(fresh=True)
        for i, (short, name) in enumerate(self.SALVAGE_GOODS):
            val, where, when, source = self.prices.best_now(name, system) or (0, None, 0, "")
            old = (time.time() - when) / 3600           # since it was reported, not since we downloaded it
            ago = f"{old / 24:.0f} days ago" if old >= 48 else f"{old:.0f} h ago" if old >= 1 else "just now"
            (self.number if big else self.tile)(x, y + i * (th + GAP), w, th, f"{short} per SCU", f"{val:,.0f}" if val else "No price", color=MK if val else DIM,
                      note=f"{where}, {'you, ' if source == 'You' else ''}{ago}" if where else "Updating prices" if self.prices.updating else "")

    def wreck_panel(self, x, y, w, h):
        """The wrecks in view, from the scan reader."""
        sc = self.scans()
        reads = [r for r in (sc or {}).get("readings") or []
                 if any((n[2] if len(n) > 2 else "") == "Salvage" for n in r.get("names") or [])]
        self._salvage_scans.update(r.get("total") for r in reads)
        seen = self._salvage_scans
        self.panel(x, y, w, h, "Wreck scans", right=f"{len(seen)} seen" if seen else None)
        if reads:
            self.rows(x + 14, y + 38, w - 28, h - 46, [(self.scan_label(r)[0], TEXT, "", DIM, f"{r.get('total', 0):,}") for r in reads], lead=74)
        else:
            _, status, col = self.scan_status(sc)
            for i, ln in enumerate(wrap("No wreck in view" if col == GREEN else status, "b16", w - 28)):
                self.t(x + 14, y + 42 + i * 21, ln, "b16", DIM if col == GREEN else col, width=w - 28)
            for i, ln in enumerate(wrap("Ping and look at a wreck", "r15", w - 28)):
                self.t(x + 14, y + 92 + i * 20, ln, "r15", DIM, width=w - 28)

    def claims_panel(self, x, y, w, h):
        """The claims finished this session."""
        s = self.state
        done = sorted(s.salvage_done, key=lambda d: -(d[0] or 0))
        took = [d[4] for d in done if d[4]]
        self.panel(x, y, w, h, "Claims done", right=f"{sum(took) / len(took):.0f} min each" if took else None)
        if done:
            self.rows(x + 14, y + 38, w - 28, h - 46, [(wreck, TEXT, f"{mins:.0f} min" if mins else "", GREEN, self.hhmm(ts)) for ts, _claim, wreck, _where, mins in done], lead=56)
        else:
            self.t(x + 14, y + 42, "None yet this session", "r16", DIM)
