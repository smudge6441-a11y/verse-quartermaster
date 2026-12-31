"""More of the data screen's pages, laid out like the ones in screen_pages.py: On foot (your armour), the map, Blueprints,
the rock you're looking at, the Logbook, the Executive Hangar's clock, a page of your own, and the menu of them all.

They're drawn for the 1024x600 screen. A wide, short monitor shows the ones it has no layout for made to fit (Edge.shrunk)."""
import json
import math
import os
import re
import threading
import time
from datetime import datetime

import armour
import crafting
import gamelog
import gear
import hangar_clock
import hauls
import mining
import rockbreak
from screen_pages import (AMBER, BG, DIM, EDGE, FAINT, GAP, GREEN, MK, ON, ON2, ONTRACK, PANEL2, PURPLE, RED, TALL, TEXT, TRACK, WIDE, X0, Y0,
                          fit, fmt_auec, glass, level_col, measure, wrap)

HERE = os.path.dirname(os.path.abspath(__file__))
R, B = X0 + WIDE, Y0 + TALL
PIECES = ("backpack", "undersuit", "legs", "torso", "arms", "helmet")       # as they're laid over each other, the furthest first
SUIT_W, SUIT_H, SUIT_FRAMES = 300, 420, 25
PLANETS = {"Hurston": "HUR", "Crusader": "CRU", "ArcCorp": "ARC", "microTech": "MIC"}
MOST = 4            # blueprints on the page
# (what it's called on the picker, the function that draws it): what a space on My page can hold
SPACES = {"speed": "Speed", "levels": "Shields and hull", "fuel": "Fuel", "altitude": "Altitude", "weapons": "Weapons", "stop": "Next stop", "contract": "Contract",
          "refinery": "Refinery", "vitals": "Suit and body", "place": "Where you are", "events": "What happened", "hangar": "Executive Hangar"}
MINE = ["speed", "levels", "stop", "refinery"]


class More:
    # ---------- on foot ----------
    def page_suit(self):
        sn = self.snap
        return self.foot_page(sn) if sn else self.no_telemetry()

    def foot_page(self, sn):
        """You on the left, your armour in the middle, what you carry on the right."""
        warn, hp = self.foot_warnings(sn), sn["hp"]
        g = gear.worn(self.state.gear)
        self.panel(X0, Y0, 300, 180, kind="bad" if any(c == RED for _, c in warn) else "warn" if warn else "hero")
        self.t(X0 + 14, Y0 + 9, "Health", "b16", ON2)
        self.big(X0 + 14, Y0 + 42, "--" if hp is None else f"{hp * 100:.0f}", "b72", ON, "%", "b22", ON2)
        self.bar(X0 + 14, Y0 + 112, 272, 18, hp, ON, ONTRACK)
        self.t(X0 + 14, Y0 + 141, warn[0][0] if warn else "All good", "b22", ON, width=272)
        if sn["loco"] in ("EVA", "SEATED"):
            self.t(X0 + 286, Y0 + 9, self.standing(sn), "b16", ON2, anchor="ne")
        tw, hr = (300 - GAP) / 2, sn["heart"] or 0
        pct = lambda f: "--" if f is None else f"{f * 100:.0f}"      # noqa: E731
        for i, (lab, v, unit, f, col) in enumerate((
                ("Oxygen", pct(sn["o2"]), "%", sn["o2"], DIM if sn["o2"] is None else MK if sn["o2"] > 0.3 else RED),
                ("Heart", f"{hr:.0f}" if hr else "--", "bpm", None, RED if hr > 140 else AMBER if hr > 110 else GREEN if hr else DIM),
                ("Food", pct(sn["food"]), "%", sn["food"], level_col(sn["food"])), ("Water", pct(sn["water"]), "%", sn["water"], level_col(sn["water"])))):
            self.tile(X0 + i % 2 * (tw + GAP), Y0 + 187 + i // 2 * 115, tw, 108, lab, v, unit, col, f)
        self.foot_here(X0, Y0 + 417, 300, 133, sn)
        self.armour_panel(X0 + 307, Y0, 330, TALL, sn, g)
        self.carry_panels(X0 + 644, Y0, 364, g)
        self.foot_small_contract(X0 + 644, Y0 + 417, 364, 133, sn["contract"])

    def foot_here(self, x, y, w, h, sn):
        place, _ = self.where()
        self.panel(x, y, w, h)
        self.t(x + 14, y + 8, place or "Place not known", fit(place or "", "b18 b16", w - 28), TEXT, width=w - 28)
        arm = self.state.armistice if sn["armistice"] is None else sn["armistice"]
        tx = x + 14
        if arm is not None:
            tx += self.tag(tx, y + 41, "Armistice" if arm else "Weapons free", GREEN if arm else RED) + 6
        if sn["crimestat"]:
            self.tag(tx, y + 41, f"CrimeStat {sn['crimestat']:g}", RED)
        air, rad = sn["breathable"], sn["rad"] or 0
        self.t(x + 14, y + 80, "Air", "r16", DIM)
        self.t(x + w - 14, y + 80, "Safe" if air else "Not safe", "b16", GREEN if air else AMBER, anchor="ne")
        self.t(x + 14, y + 104, "Radiation", "r16", DIM)
        self.t(x + w - 14, y + 104, f"{rad:.1f} R/s" if rad else "None", "b16", RED if rad > 1 else AMBER if rad else TEXT, anchor="ne")

    def armour_panel(self, x, y, w, h, sn, g):
        """The figure, with only the armour you have on, turning slowly; and how the suit stands up to the weather."""
        self.panel(x, y, w, h, (g and g["set"]) or "Your suit", right=(g or {}).get("kind") or "")
        on = set(g["pieces"]) if g else set()
        note, col = (("Not in the game's log yet", DIM) if not g else ("All 5 pieces on", GREEN) if len(on) == 5 else
                     ("No armour on", AMBER) if not on else ("Missing: " + ", ".join(p for p in ("helmet", "torso", "arms", "legs", "backpack") if p not in on), AMBER))
        self.t(x + 14, y + 38, note, fit(note, "b15 b14", w - 28), col, width=w - 28)
        self.figure(x + w / 2, y + 254, on, g and g["wear"])
        et, temp = sn["ext_temp"], (g or {}).get("temp")
        by = y + h - 52
        if not temp:
            self.t(x + 14, y + h - 74, "Outside", "b16", DIM)
            return self.t(x + w - 14, y + h - 80, "--" if et is None else f"{et:.0f} °C", "b22", TEXT, anchor="ne")
        self.t(x + 14, y + h - 98, "Outside, and what the suit takes", "b15", DIM)
        lo, hi = temp
        a, b, x0, bw = min(lo - 50, -120), max(hi + 50, 150), x + 34, w - 68

        def at(v):
            return x0 + bw * (max(a, min(b, v)) - a) / (b - a)
        self.rect(x0, by, x0 + bw, by + 12, TRACK)
        self.rect(at(lo), by, at(hi), by + 12, glass(GREEN, 0.55))
        self.t(at(lo), by - 20, f"{lo}°", "b14", DIM, anchor="n")
        self.t(at(hi), by - 20, f"{hi}°", "b14", DIM, anchor="n")
        if et is not None:
            col = TEXT if lo <= et <= hi else RED
            self.poly([at(et), by + 14, at(et) - 8, by + 27, at(et) + 8, by + 27], col)
            self.t(max(x0, min(x0 + bw, at(et))), by + 29, f"{et:.0f}°", "b15", col, anchor="n")

    def figure(self, cx, cy, on, wear=None, high=374):
        """You in what you're wearing, over a ring of light: the armour itself from your copy of the game (armour.py). Without
        that, or while it's being drawn, the app's own figure with these pieces on."""
        wide = high * SUIT_W / SUIT_H
        foot = cy + high * 0.452
        for r, a in ((1.0, .9), (.78, .35)):
            rx, ry = wide * .40 * r, wide * .085 * r
            self.poly([q for i in range(40) for q in (cx + rx * math.cos(i * math.pi / 20), foot + ry * math.sin(i * math.pi / 20))], glass(MK, .07), glass(MK, a), 2)
        real = self.cfg.get("game_armour", True) and armour.ready(wear)
        if real:
            self.out.append(["img", round(cx), round(cy), round(wide), high, f"/api/screen/armour?k={real}&w={SUIT_W}", SUIT_FRAMES, 0, "turn"])
            return
        for p in PIECES:
            if p == "undersuit" or p in on:
                self.out.append(["img", round(cx), round(cy), round(wide), high, f"suit/{p}.webp?w={SUIT_W}&v=1", SUIT_FRAMES, 0, "turn"])

    def carry_panels(self, x, y, w, g):
        guns = g["guns"] if g else []
        self.panel(x, y, w, 214, "Carrying")
        rows = [(name, TEXT, f"{n} mag{'' if n == 1 else 's'}" if n else "", GREEN if n > 1 else AMBER, slot) for slot, name, n in guns]
        if rows:
            self.rows(x + 14, y + 38, w - 28, 170, rows, high=42, lead=48)
        else:
            self.t(x + 14, y + 44, "No weapons" if g else "Shows once you've spawned", "r16", DIM)
        tw = (w - 2 * GAP) / 3
        for i, (lab, k) in enumerate((("Magazines", "mags"), ("Grenades", "grenades"), ("MedPens", "pens"))):
            n = g[k] if g else None
            self.tile(x + i * (tw + GAP), y + 221, tw, 91, lab, "--" if n is None else str(n), color=DIM if not n else AMBER if k == "pens" and n < 2 else TEXT)
        self.panel(x, y + 319, w, 91, "Protection")
        less = g and g["less"]
        if less:
            self.t(x + 14, y + 362, [(f"{less}%", "b31", MK), ("  less damage", "b16", DIM)], "b31")
        else:
            self.t(x + 14, y + 366, "Not known", "b22", DIM)

    def foot_small_contract(self, x, y, w, h, c):
        s = self.state
        if not c:
            self.panel(x, y, w, h, "Contracts", right=f"{len(s.contracts)} active" if s.contracts else None)
            text = s.objective or next(iter(s.contracts.values()), "") or "No contract yet"
            for i, ln in enumerate(wrap(text, "b18", w - 28)):
                self.t(x + 14, y + 44 + i * 25, ln, "b18", TEXT if s.contracts or s.objective else DIM, width=w - 28)
            return
        left, col = self.contract_left(c)
        self.panel(x, y, w, h, "Tracked contract", right=left, right_col=DIM if col == TEXT else col)
        self.t(x + 14, y + 42, c["title"], fit(c["title"], "b19 b16", w - 28), TEXT, width=w - 28)
        if c["total"]:
            frac, text = self.contract_bar(c)
            self.bar(x + 14, y + 80, w - 28, 14, frac, MK)
            self.t(x + 14, y + 102, text, "r16", DIM)
        elif c["objective"]:
            self.t(x + 14, y + 80, c["objective"], "r16", DIM, width=w - 28)

    # ---------- the map ----------
    _places = None

    @classmethod
    def places(cls):
        """{name: (group, x, y)} for Stanton, in Gm from the star, seen from above (the Jump planner's)."""
        if cls._places is None:
            with open(os.path.join(HERE, "web", "pjump.json"), encoding="utf-8") as f:
                cls._places = {a["name"]: (a["group"], a["x"] / 1e9, a["y"] / 1e9) for a in json.load(f)["anchors"]}
        return cls._places

    @classmethod
    def spot(cls, *names):
        """The first of these places the map has, as its name there: "MIC-L1 Shallow Frontier Station" is MIC-L1."""
        P = cls.places()
        for n in filter(None, names):
            hit = next((p for p in P if n.lower() == p.lower()), None) or next((p for p in P if re.search(rf"\b{re.escape(p)}\b", n, re.I)), None)
            if hit:
                return hit
        return None

    def see_spot(self):
        """Where you are on the map, kept through a quantum jump (the game stops saying while you're in one)."""
        if self.jump and self.jump["state"] == "TRAVELING":
            return
        names = [n for n in (self.snap or {}).get("where") or [] if n][::-1]
        found = self.spot(*(names or [self.state.location]))
        if found or self.where()[1] != "Stanton":
            self.at_spot = found

    def page_nav(self):
        if self.where()[1] != "Stanton":        # the positions of the other systems' planets aren't known
            return super().page_nav()
        r, w = self.route(), 700
        self.map_panel(X0, Y0, w, TALL, r)
        x, w = X0 + 707, 301
        self.trip_panel(x, Y0, w, 250, r)
        run, note = self.cargo_now()
        self.map_zone(x, Y0 + 257, w, 142)
        y = Y0 + 406
        if run or note:
            return self.cargo_panel(x, y, w, 144, run, note)
        qt = r["qt"]
        col = DIM if qt is None else RED if qt <= 0.2 else PURPLE
        self.panel(x, y, w, 144, "Quantum fuel")
        self.big(x + 14, y + 46, "No data" if qt is None else f"{qt * 100:.0f}", "b22" if qt is None else "b46", col, "" if qt is None else "%", "b18")
        self.bar(x + 14, y + 93, w - 28, 12, qt, col)
        self.t(x + 14, y + 114, r["jumps"], "r15", DIM, width=w - 28)

    def map_panel(self, x, y, w, h, r):
        self.panel(x, y, w, h, "Stanton", right="Seen from above")
        P, k = self.places(), (h / 2 - 32) / 46
        cx, cy = x + w / 2 - 20, y + h / 2 + 16

        def at(n):
            return cx + P[n][1] * k, cy - P[n][2] * k

        def ring(px, py, rad, col, lw=1):
            self.poly([q for i in range(72) for q in (px + rad * math.cos(i * math.pi / 36), py + rad * math.sin(i * math.pi / 36))], "", col, lw)

        def dot(px, py, rad, col):
            self.poly([q for i in range(20) for q in (px + rad * math.cos(i * math.pi / 10), py + rad * math.sin(i * math.pi / 10))], col, BG, 2)
        for n in PLANETS:
            ring(cx, cy, math.hypot(P[n][1], P[n][2]) * k, EDGE)
        ring(cx, cy, 20.5 * k, glass(AMBER, .22), 9)
        self.t(cx - 20.5 * k * .72, cy + 20.5 * k * .72 + 6, "Aaron Halo", "r14", AMBER, anchor="ne")
        dot(cx, cy, 9, MK)
        for n, (group, *_) in P.items():
            if group == "Lagrange points":
                dot(*at(n), 4, FAINT)
        dest = self.spot(r["dest"]) if r["going"] else None
        here, frac = self.at_spot, r["frac"] if r["going"] else 0
        me = at(here) if here else None
        near = {}
        if dest:
            b = at(dest)
            if me and math.dist(me, b) > 3:
                a, me = me, (me[0] + (b[0] - me[0]) * frac, me[1] + (b[1] - me[1]) * frac)
                self.line([*a, *me], glass(MK, .35), 4)
                d = math.dist(me, b)
                ux, uy, s = (b[0] - me[0]) / d, (b[1] - me[1]) / d, 0
                while s < d:
                    e = min(d, s + 10)
                    self.line([me[0] + ux * s, me[1] + uy * s, me[0] + ux * e, me[1] + uy * e], MK, 4)
                    s = e + 7
            ring(*b, 19, MK, 3)
            near = {dest}
            if P[dest][0] == "Lagrange points":
                dot(*b, 6, MK)
                self.t(b[0] + 26, b[1] - 10, dest, "b17", MK)
        for n in PLANETS:
            lit = dest and math.dist(at(n), at(dest)) < 4
            dot(*at(n), 8, MK if lit else TEXT)
            left = n == "Crusader"
            self.t(at(n)[0] + (-14 if left else 26 if lit else 14), at(n)[1] - (30 if left else 10), n, "b17", MK if lit else TEXT, anchor="ne" if left else "nw")
        if me:
            ang = math.atan2(at(dest)[1] - me[1], at(dest)[0] - me[0]) if dest and math.dist(me, at(dest)) > 3 else -math.pi / 2
            if frac or not near:
                self.poly([q for s, a in ((1.4, 0), (1, 2.5), (.35, math.pi), (1, -2.5)) for q in (me[0] + 13 * s * math.cos(ang + a), me[1] + 13 * s * math.sin(ang + a))], TEXT, BG, 2)
            else:
                ring(*me, 14, TEXT, 3)
            self.t(me[0] - 16, me[1] + 12, "You", "b16", TEXT, anchor="ne")
        else:
            self.t(x + w - 14, y + h - 30, "The game hasn't said where you are", "r15", DIM, anchor="ne")
        self.t(x + 14, y + h - 30, "Small dots are the rest stops", "r15", DIM)

    def trip_panel(self, x, y, w, h, r):
        wide = w - 28
        self.panel(x, y, w, h, kind="hero")
        name = r["dest"] if r["going"] else r["place"]
        self.t(x + 14, y + 9, "To" if r["going"] else "You're at", "b16", ON2)
        self.t(x + 14, y + 30, name, fit(name, "b28 b22 b18", wide), ON, width=wide)
        if not r["going"]:
            self.t(x + 14, y + 100, r["drive"][0] if r["drive"] else r["note"], "b22", ON, width=wide)
            if r["drive"]:
                self.bar(x + 14, y + 138, wide, 16, r["drive"][1], ON, ONTRACK)
            return self.t(x + 14, y + h - 36, "Set a course on the star map", "b16", ON2)
        if r["text"]:
            font = fit(r["text"], "b88 b72", wide - measure(r["unit"], "b18") - 10)
            self.big(x + 14, y + 92, r["text"], font, ON, r["unit"], "b18", ON2)
        else:
            self.t(x + 14, y + 104, r["title"], "b38", ON, width=wide)
        self.bar(x + 14, y + 178, wide, 16, r["frac"], ON, ONTRACK)
        self.t(x + 14, y + 209, r["right"] or r["left"], "b18", ON, width=wide)

    def map_zone(self, x, y, w, h):
        s = self.state
        self.panel(x, y, w, h, "Zone")
        no = ("Not known", DIM)
        for i, (lab, (v, col)) in enumerate((
                ("Weapons", {True: ("Armistice", GREEN), False: ("Free", RED), None: no}[s.armistice]),
                ("Law", ("None", RED) if s.jurisdiction == "Ungoverned" else (s.jurisdiction, TEXT) if s.jurisdiction else no),
                ("Comms", {True: ("Online", GREEN), False: ("No array", AMBER), None: no}[s.monitored]))):
            self.t(x + 14, y + 43 + i * 31, lab, "r16", DIM)
            self.t(x + w - 14, y + 43 + i * 31, v, fit(v, "b16 b14", w - 100), col, anchor="ne")

    # ---------- blueprints ----------
    def ore_facts(self):
        """{ore: [signature, [where, the likeliest first]]} from the Mining tab's data."""
        d = self.read_json(os.path.join(crafting.CACHE, "mining_strata.json")) or {}
        stamp = id(d)
        if getattr(self, "_ores", (None,))[0] != stamp:
            out = {}
            for o in (d.get("data") or d).get("ores") or []:
                f = out.setdefault(mining.base(o.get("name")), [None, []])
                f[0] = f[0] or o.get("sig")
                f[1] += o.get("where") or []
            for f in out.values():
                f[1].sort(key=lambda w: (-(w.get("share") or 0), -(w.get("rank") or 0)))
            self._ores = stamp, out
        return self._ores[1]

    @staticmethod
    def need(text):
        """("Agricium", "0.64 SCU") from "0.64 SCU Agricium", ("Hadanite", "13") from "13x Hadanite"."""
        m = re.match(r"([\d.,]+)( SCU|×)\s*(.+)", text)
        return (m.group(3), m.group(1) + (" SCU" if "SCU" in m.group(2) else "")) if m else (text, "")

    def wanted(self):
        """The blueprints picked on the Crafting page: [(name, what kind, [(ore, how much, got it)])]."""
        want = [n for n in self.cfg.get("craft_want") or [] if isinstance(n, str)][:MOST]
        if not want:
            return []
        d = (self.read_json(os.path.join(crafting.CACHE, "craft-wiki2.json")) or {}).get("blueprints") or {}
        by, got = {b["name"]: b for b in d.values()}, self.cfg.get("craft_got") or {}
        return [(n, by[n]["category"], [(o, q, o in (got.get(n) or [])) for o, q in map(self.need, by[n]["ingredients"])]) for n in want if n in by]

    def mine_next(self, jobs):
        """(ore, how many blueprints want it, where, its signature): the one the most of them still need."""
        count = {}
        for _, _, parts in jobs:
            for ore, _, got in parts:
                if not got:
                    count[ore] = count.get(ore, 0) + 1
        if not count:
            return None
        facts, system = self.ore_facts(), self.where()[1]

        def place(ore):
            rows = (facts.get(mining.base(ore)) or [None, []])[1]
            return next((w for w in rows if w.get("system") == system), rows[0] if rows else None)
        ore = max(count, key=lambda o: (count[o], bool(place(o)), (place(o) or {}).get("system") == system))
        return ore, count[ore], place(ore), (facts.get(mining.base(ore)) or [None])[0]

    def page_blueprints(self):
        jobs = self.wanted()
        if not jobs:
            return self.message("No blueprints picked", "In Quartermaster, open Items & crafting, then Crafting",
                                "Pick a blueprint and press Show on data screen (up to 4)")
        nxt = self.mine_next(jobs)
        self.panel(X0, Y0, WIDE, 150, kind="hero")
        if nxt:
            ore, n, place, sig = nxt
            self.t(X0 + 14, Y0 + 9, "Get next", "b16", ON2)
            self.t(X0 + 14, Y0 + 28, ore, fit(ore, "b58 b46 b34", 390), ON, width=390)
            self.t(X0 + 14, Y0 + 113, f"Needed for {n} of your blueprints" if n > 1 else "Needed for 1 of your blueprints", "b17", ON2)
            name = re.sub(r"^([A-Z]{3}-L\d)\b.*", r"\1", (place or {}).get("name") or "")
            for x, w, a, b, c in ((X0 + 424, 330, "Best place", name or "Not known", (place or {}).get("system", "")), (X0 + 774, 220, "Scans as", f"{sig:,}" if sig else "Not known", "")):
                self.t(x, Y0 + 32, a, "b16", ON2)
                self.t(x, Y0 + 56, b, fit(b, "b31 b26 b20", w), ON, width=w)
                self.t(x, Y0 + 99, c, "b16", ON2)
        else:
            self.t(X0 + 14, Y0 + 9, "Nothing left to get", "b16", ON2)
            self.t(X0 + 14, Y0 + 40, "Ready to make", "b58", ON)
        w, h = (WIDE - GAP) / 2, (TALL - 157 - GAP) / 2
        for i in range(MOST):
            x, y = X0 + i % 2 * (w + GAP), Y0 + 157 + i // 2 * (h + GAP)
            if i >= len(jobs):
                self.panel(x, y, w, h)
                self.t(x + w / 2, y + h / 2, "Room for another blueprint", "r16", FAINT, anchor="center")
                continue
            name, kind, parts = jobs[i]
            done = sum(g for *_, g in parts)
            ready = done == len(parts)
            right = "Ready to make" if ready else f"{done} of {len(parts)}"
            self.panel(x, y, w, h)
            self.t(x + 14, y + 10, name, fit(name, "b22 b18 b16", w - 44 - measure(right, "b16")), TEXT, width=w - 44 - measure(right, "b16"))
            self.t(x + w - 14, y + 13, right, "b16", GREEN if ready else DIM, anchor="ne")
            self.t(x + 14, y + 39, kind.replace(" · ", ", "), "r15", DIM, width=w - 28)
            high = min(42, (h - 70) / max(len(parts), 1))
            for j, (ore, much, got) in enumerate(parts):
                yy = y + 64 + j * high
                self.line([x + 14, yy, x + w - 14, yy], EDGE)
                ty = yy + high / 2 - 10
                b = min(22, high - 6)
                self.rect(x + 15, yy + (high - b) / 2, x + 15 + b, yy + (high + b) / 2, GREEN if got else "", GREEN if got else FAINT, 2)
                self.t(x + 48, ty, ore, "b16", GREEN if got else TEXT, width=w - 180)
                self.t(x + w - 14, ty, "Got it" if got else much, "b16", GREEN if got else DIM, anchor="ne")
                self.button(x, yy, w, high, f"got:{i}:{j}")

    def tap_got(self, i, j):
        jobs = self.wanted()
        name, _, parts = jobs[i]
        ore = parts[j][0]
        all_ = dict(self.cfg.get("craft_got") or {})
        mine = [o for o in all_.get(name) or [] if o != ore] + ([] if parts[j][2] else [ore])
        self.cfg["craft_got"] = {k: v for k, v in (all_ | {name: mine}).items() if v}
        self.cfg.save()

    # ---------- mining: the rock you're looking at ----------
    KEYS = "789456123"

    def page_mining(self):
        sc = self.scans()
        _, status, scol = self.scan_status(sc)
        prices = self.prices.get(fresh=True)[0]
        reads = sorted((sc or {}).get("readings") or [], key=lambda r: -(self.scan_value(r, prices)[0] or 0))
        self.remember_scans(reads, prices)
        rock, which = self.rock_typed, rockbreak.laser(self.cfg.get("mining_laser") or "")[0]
        self.rock_hero(X0, Y0, WIDE, 236, reads, prices, rock, which)
        y, h = Y0 + 243, TALL - 243
        self.in_view(X0, y, 380, h, reads, prices, status, scol)
        if self.typing:
            return self.keypad(X0 + 387, y, 621, h)
        x, w = X0 + 387, 300
        self.panel(x, y, w, h, "The rock", right="Tap to type")
        for i, (key, lab, unit) in enumerate((("mass", "Mass", ""), ("res", "Resistance", "%"))):
            yy, v = y + 42 + i * 82, rock.get(key)
            self.rect(x + 14, yy, x + w - 14, yy + 74, PANEL2)
            self.t(x + 26, yy + 9, lab, "b16", DIM)
            if key == "res" and v is not None and rock.get("counted"):
                self.t(x + w - 26, yy + 9, "coloured", "r14", DIM, anchor="ne")
            self.t(x + 26, yy + 32, "Tap to type it" if v is None else f"{v:,g}{unit}", "b18" if v is None else "b28", DIM if v is None else TEXT)
            self.button(x + 14, yy, w - 28, 74, f"type:{key}")
        self.rect(x + 14, y + 212, x + w - 14, y + h - 14, PANEL2)
        self.t(x + w / 2, y + 253, "New rock", "b22", TEXT if rock else FAINT, anchor="center")
        self.button(x + 14, y + 212, w - 28, h - 226, "rock:new")
        x, w = X0 + 694, 314
        _, size, least, most, change = rockbreak.laser(which)
        self.panel(x, y, w, h, "Your laser", right="Tap to change")
        self.t(x + 14, y + 44, which, "b28", TEXT)
        self.rows(x + 14, y + 84, w - 28, 96, [("Size", DIM, str(size), TEXT, ""), ("Power", DIM, f"{least:,.0f} to {most:,.0f}", TEXT, ""),
                                               ("Rock's resistance", DIM, f"{change:+d}%" if change else "No change", GREEN if change < 0 else AMBER if change > 0 else TEXT, "")], high=32)
        self.button(x, y, w, 186, "laser:next")
        ready = sum(k[0] <= time.time() for k in self.refinery_jobs())
        self.line([x + 14, y + 190, x + w - 14, y + 190], EDGE)
        self.t(x + 14, y + 200, "Refinery", "b16", DIM)
        jobs = self.refinery_jobs()
        text, col = (f"{ready} ready", GREEN) if ready else self.refinery_left(jobs[0][0]) if jobs else ("No jobs", DIM)
        self.t(x + w - 14, y + 200, text, "b16", col, anchor="ne")
        for i, ln in enumerate(("Modules and gadgets aren't counted,", "so with them it's easier than this")):
            self.t(x + 14, y + h - 62 + i * 22, ln, "r15", DIM, width=w - 28)

    def rock_hero(self, x, y, w, h, reads, prices, rock, which):
        label = self.scan_label(reads[0])[0] if reads else ""
        val, where = self.scan_value(reads[0], prices) if reads else (0, None)
        if rock.get("mass") is None or rock.get("res") is None:
            self.panel(x, y, w, h, kind="hero")
            self.t(x + 14, y + 9, "Best in view" if len(reads) > 1 else "In view" if reads else "Can your laser break it?", "b16", ON2)
            text = label or "Type in the rock"
            self.t(x + 14, y + 34, text, fit(text, "b58 b46 b34", w - 28), ON, width=w - 28)
            if val:
                self.big(x + 14, y + 124, f"{val:,.0f}", "b46", ON, "per SCU", "b18", ON2)
                self.t(x + w - 14, y + 134, f"Best at {where}", "b18", ON, anchor="ne", width=560)
            return self.t(x + 14, y + h - 40, "Tap Mass and Resistance and type what your scanner says, to see if it breaks", "b16", ON2, width=w - 28)
        v = rockbreak.verdict(rock["mass"], rock["res"], which, rock.get("counted"))
        close = v["can"] and v["set"] > 90
        self.panel(x, y, w, h, kind="bad" if not v["can"] else "warn" if close else "hero")
        self.t(x + 14, y + 9, label or f"{which}, on its own", "b16", ON2, width=600)
        self.t(x + 14, y + 32, "Too tough" if not v["can"] else "Only just" if close else "You can break it", "b58", ON)
        times = v["need"] / rockbreak.laser(which)[3]
        note = ("Nothing gets through that much resistance" if v["need"] == float("inf") else f"It takes {math.ceil(times)} of these lasers together") if not v["can"] else (
            "Even its lowest setting is enough: watch the charge" if v["set"] < v["least"] else "Go over this slowly, and back off if the charge races")
        self.t(x + 14, y + 116, note, "b18", ON2, width=w - 270)
        text = "--" if v["set"] > 9999 else f"{math.ceil(max(v['set'], v['least'])):,}"
        self.t(x + w - 14, y + 14, "Set the laser to at least" if v["can"] else "It would need", "b16", ON2, anchor="ne")
        self.big(x + w - 20, y + 52, text, fit(text, "b104 b80", 230), ON, "%", "b26", ON2, anchor="ne")
        bx, bw, by = x + 14, w - 28, y + 156
        frac = min(v["set"], 100) / 100
        self.rect(bx, by, bx + bw, by + 34, ONTRACK)
        if v["can"]:
            self.rect(bx + bw * frac, by, bx + bw, by + 34, glass(ON, 0.75))
            self.rect(bx + bw * frac - 3, by - 8, bx + bw * frac + 3, by + 42, ON)
        self.t(bx, y + 205, "Nothing happens" if v["can"] and frac > .15 else "", "b15", ON2)
        self.t(bx + bw, y + 205, "Charges faster" if v["can"] else "Full power isn't enough", "b15", ON2, anchor="ne")

    def in_view(self, x, y, w, h, reads, prices, status, col):
        """What the scan reader sees, the dearest first; else what it saw earlier."""
        self.panel(x, y, w, h, "In view" if reads else "Scanned", right=status if measure(status, "b15") < w - 120 else "", right_col=col)
        rows = [(self.scan_label(r)[0], self.scan_label(r)[1], f"{v:,.0f}" if (v := self.scan_value(r, prices)[0]) else "", TEXT, "") for r in reads]
        if not rows:
            seen = sorted(self._scan_log.values(), key=lambda k: (-k["rank"], -k["value"], -k["last"]))
            rows = [(k["label"], k["colour"], f"{k['value']:,.0f}" if k["value"] else self.hhmm(k["last"]), DIM, "") for k in seen]
        if rows:
            self.rows(x + 14, y + 40, w - 28, h - 80, rows, high=44)
            self.t(x + 14, y + h - 30, "aUEC per SCU, at the best place to sell", "r15", DIM)
        else:
            for i, ln in enumerate(wrap("Ping, then look at the rocks: what they're worth shows here" if self.scans() else "Turn on Scan reading at the top of Verse Quartermaster", "r16", w - 28)):
                self.t(x + 14, y + 46 + i * 24, ln, "r16", DIM)

    def keypad(self, x, y, w, h):
        what, so_far = self.typing
        res = what == "res"
        self.panel(x, y, w, h, "Resistance, in %" if res else "Mass", right="As your scanner shows it")
        left = 250
        self.rect(x + 14, y + 42, x + left, y + 110, TRACK)
        self.t(x + left - 14, y + 56, so_far or "0", fit(so_far, "b34 b26", left - 40), TEXT if so_far else FAINT, anchor="ne")
        keys = [("OK", "type:ok", MK)] if not res else [("White number", "type:ok", MK), ("Coloured number", "type:counted", MK)]
        kh = 50
        for i, (text, act, col) in enumerate([*keys, ("Cancel", "type:cancel", "")]):
            yy = y + 120 + i * (kh + 7)
            self.rect(x + 14, yy, x + left, yy + kh, col if col and so_far else PANEL2)
            self.t(x + 14 + (left - 14) / 2, yy + kh / 2, text, "b18", ON if col and so_far else TEXT, anchor="center")
            self.button(x + 14, yy, left - 14, kh, act)
        gx, cw, ch = x + left + 14, (w - left - 28 - 2 * GAP) / 3, (h - 42 - 14 - 3 * GAP) / 4
        for i, k in enumerate([*self.KEYS, ".", "0", "Back"]):
            kx, ky = gx + i % 3 * (cw + GAP), y + 42 + i // 3 * (ch + GAP)
            self.rect(kx, ky, kx + cw, ky + ch, PANEL2)
            self.t(kx + cw / 2, ky + ch / 2, k, "b26" if len(k) == 1 else "b18", TEXT, anchor="center")
            self.button(kx, ky, cw, ch, f"type:{k}")

    def tap_type(self, k):
        if k in ("mass", "res"):
            self.typing = k, ""
            return
        if not self.typing:
            return
        what, text = self.typing
        if k in ("ok", "counted"):
            try:
                v = float(text)
            except ValueError:
                return
            self.rock_typed = self.rock_typed | {what: v} | ({"counted": k == "counted"} if what == "res" else {})
            # the other one next, if it isn't in yet
            self.typing = ("res", "") if what == "mass" and self.rock_typed.get("res") is None else None
        elif k == "cancel":
            self.typing = None
        elif k == "Back":
            self.typing = what, text[:-1]
        elif len(k) == 1 and (k.isdigit() or k == "." and "." not in text) and len(text) < 8:
            self.typing = what, text + k

    # ---------- the logbook ----------
    def money_days(self, days=7):
        """What came in on each of the last days, the oldest first: [(midnight, aUEC)]; and this session's changes."""
        changes = self.read_json(str(gamelog.SPENDS_FILE)) or []
        t = time.localtime()
        out = []
        for back in range(days - 1, -1, -1):
            a = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - back, 0, 0, 0, 0, 0, -1))
            b = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - back + 1, 0, 0, 0, 0, 0, -1))
            out.append((a, sum(c[1] for c in changes if a <= c[0] < b and c[1] > 0)))
        start = self.state.session_start or time.time()
        return out, [c for c in changes if c[0] >= start]

    def page_logbook(self):
        s, st = self.state, self.game_stats() or {}
        days, changes = self.money_days()
        secs = max(0, self.now() - s.session_start) if s.session_start else 0
        made = max(sum(c[1] for c in changes if c[1] > 0), st.get("session_income") or 0)
        self.panel(X0, Y0, 520, 210, kind="hero")
        self.t(X0 + 14, Y0 + 9, "Made this session", "b16", ON2)
        text = fmt_auec(made)
        self.big(X0 + 14, Y0 + 50, text, fit(text, "b92 b72", 400), ON, "aUEC", "b22", ON2)
        self.t(X0 + 14, Y0 + 138, f"{secs // 3600:.0f} h {secs % 3600 // 60:.0f} min in the game" if secs else "Not in the game", "b18", ON)
        self.t(X0 + 14, Y0 + 168, f"{fmt_auec(made / secs * 3600)} an hour" if made and secs > 600 else "", "b16", ON2)
        soft = min((v for _, v, _ in self.landings), default=None)
        jumps = max(s.qt_jumps, self.jumps)
        deaths = st.get("session_deaths") if st.get("session_start") and s.session_start and abs(st["session_start"] - s.session_start) < 2 else None
        tw = (WIDE - 527 - 2 * GAP) / 3
        for i, (a, v, unit, col) in enumerate((("Kills", s.kills, "", RED), ("Deaths", deaths, "", AMBER), ("Contracts", s.contracts_done, "", GREEN), ("Jumps", jumps, "", TEXT),
                                               ("Landings", len(self.landings), "", TEXT), ("Softest", None if soft is None else f"{soft:.1f}", "m/s", GREEN))):
            self.tile(X0 + 527 + i % 3 * (tw + GAP), Y0 + i // 3 * 108.5, tw, 101.5, a, "--" if v is None else str(v), unit if v is not None else "", col if v else DIM)
        y = Y0 + 217
        total, most = sum(v for _, v in days), max(v for _, v in days) or 1
        self.panel(X0, y, 520, 333, "Money in, last 7 days", right=f"{fmt_auec(total)} in all", right_col=MK)
        for i, (day, v) in enumerate(days):
            bx, bh, now = X0 + 24 + i * 70, 200 * v / most, i == len(days) - 1
            self.rect(bx, y + 285 - max(bh, 3), bx + 52, y + 285, MK if now else FAINT)
            text = f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1e3:.0f}K" if v >= 1000 else f"{v:.0f}"
            self.t(bx + 26, y + 263 - bh, text, "b15", TEXT if now else DIM, anchor="n")
            self.t(bx + 26, y + 295, "Today" if now else time.strftime("%a", time.localtime(day)), "b15", TEXT if now else DIM, anchor="n")
        self.log_list(X0 + 527, y, WIDE - 527, 333, changes)

    def log_list(self, x, y, w, h, changes):
        """What's happened this session, with the money in among it, the newest first."""
        rows = [(ts or 0, text, {"kill": RED, "lost": AMBER, "crime": RED, "fail": AMBER, "med": AMBER}.get(kind, TEXT), "", DIM) for ts, kind, text in self.state.events]
        rows += [(ts, "Money in" if v > 0 else "Money out", TEXT if v > 0 else DIM, f"{'+' if v > 0 else '-'}{fmt_auec(abs(v))}", GREEN if v > 0 else DIM) for ts, v, *_ in changes if abs(v) >= 1000]
        rows += [(ts, f"Landed{f' at {place}' if place else ''}", TEXT, f"{v:.1f} m/s", GREEN if v < 2 else TEXT) for ts, v, place in self.landings]
        rows.sort(key=lambda r: -r[0])
        self.panel(x, y, w, h, "What happened")
        if not rows:
            return self.t(x + 14, y + 44, "Nothing yet", "r16", DIM)
        self.rows(x + 14, y + 40, w - 28, h - 46, [(text, col, right, rcol, self.hhmm(ts)) for ts, text, col, right, rcol in rows[:7]], high=41, lead=56)

    # ---------- the Executive Hangar ----------
    def hangar_now(self):
        """The clock, and how long ago you set it, or None if it's by the timer site. What you set counts for 12 hours, or until
        the timer has been matched to the game since."""
        self.hangar_sync()
        c, site, now = self.cfg.get("exec_hangar") or {}, self.cfg.get("exec_site") or {}, time.time()
        age = now - c.get("set", 0) if isinstance(c.get("start"), (int, float)) else None
        if site and (age is None or age > hangar_clock.STALE or site["first"] > c.get("set", 0)):
            return hangar_clock.at(hangar_clock.site_start(site, now), now), None
        return (hangar_clock.at(c["start"], now), age) if age is not None else (None, None)

    def hangar_sync(self):
        """Read the timer site again if it's time to, in the background."""
        if time.time() < getattr(self, "_hangar_next", 0):
            return
        self._hangar_next = time.time() + hangar_clock.RETRY

        def work():
            try:
                self.cfg["exec_site"] = hangar_clock.fetch(time.time()) | {"read": time.time()}
                self._hangar_next = time.time() + hangar_clock.AGAIN
                self.cfg.save()
            except (OSError, ValueError) as e:
                print(f"hangar timer: {e}", flush=True)
        threading.Thread(target=work, daemon=True, name="hangar-timer").start()

    @staticmethod
    def hm(sec):
        m = math.ceil(sec / 60)
        return (f"{m // 60}:{m % 60:02d}", "hours") if m >= 60 else (f"{m}", "min")

    def page_hangar(self):
        c, age = self.hangar_now()
        self.panel(X0, Y0, WIDE, 300, kind="hero")
        if c:
            text, unit = self.hm(c["left"])
            self.t(X0 + 14, Y0 + 9, "Executive Hangars shut in" if c["open"] else "Executive Hangars open in", "b18", ON2)
            self.big(X0 + 14, Y0 + 56, text, "b140", ON, unit, "b28", ON2)
            self.t(R - 14, Y0 + 50, "Open now" if c["open"] else f"Open at {self.hhmm(c['opens'])}", "b34", ON, anchor="ne")
            self.t(R - 14, Y0 + 98, f"Shut at {self.hhmm(c['shuts'])}", "b22", ON2, anchor="ne")
        else:
            self.t(X0 + 14, Y0 + 9, "Executive Hangars", "b18", ON2)
            self.t(X0 + 14, Y0 + 50, "Set the clock", "b72", ON)
            self.t(X0 + 14, Y0 + 142, "Watch the five lights by the hangar door, and tap below as one turns green", "b18", ON)
        for i in range(5):
            x = X0 + 14 + i * 197
            self.rect(x, Y0 + 196, x + 186, Y0 + 250, ON)
            green, left = c["lights"][i] if c else (None, None)
            self.poly([q for k in range(20) for q in (x + 34 + 15 * math.cos(k * math.pi / 10), Y0 + 223 + 15 * math.sin(k * math.pi / 10))], FAINT if green is None else GREEN if green else RED)
            text = f"Light {i + 1}" if green is None else " ".join(self.hm(left)).replace("hours", "h") if left else "Green"
            self.t(x + 60, Y0 + 213, text, "b17", GREEN if green else TEXT)
        self.t(X0 + 14, Y0 + 266, "The lights now, and how long until each one changes" if c else "The same time for every Executive Hangar", "b15", ON2)
        y, h = Y0 + 307, TALL - 307
        got = self.cfg.get("exec_boards") or []
        self.panel(X0, y, 560, h, "Compboards", right=f"{len(got)} of {hangar_clock.BOARDS}")
        for i in range(1, hangar_clock.BOARDS + 1):
            have, x = i in got, X0 + 14 + (i - 1) * 77
            self.rect(x, y + 46, x + 68, y + 136, GREEN if have else PANEL2, "" if have else EDGE, 2)
            self.t(x + 34, y + 82, i, "b31", ON if have else DIM, anchor="center")
            self.t(x + 34, y + 116, "Got it" if have else "Need", "b14", ON if have else DIM, anchor="center")
            self.button(x, y + 40, 72, 100, f"board:{i}")
        miss = [str(i) for i in range(1, hangar_clock.BOARDS + 1) if i not in got]
        text = "You have all seven" if not miss else "You need all seven" if not got else "Still need " + " and ".join(([", ".join(miss[:-1])] if miss[:-1] else []) + miss[-1:])
        self.t(X0 + 14, y + 160, text, "b19", TEXT if miss else GREEN)
        self.t(X0 + 14, y + 194, "Tap a board when you find it", "r16", DIM)
        if got:
            self.rect(X0 + 426, y + 160, X0 + 546, y + 214, PANEL2)
            self.t(X0 + 486, y + 187, "Clear", "b18", TEXT, anchor="center")
            self.button(X0 + 426, y + 154, 124, 66, "board:clear")
        x = X0 + 567
        site = self.cfg.get("exec_site") or {}
        self.panel(x, y, 441, h, "Set the clock" if age is not None or not c else "Set it yourself")
        self.t(x + 14, y + 42, "Tap how many are green, as one turns", "r16", DIM)
        for i in range(1, 6):
            bx = x + 14 + (i - 1) * 84
            self.rect(bx, y + 76, bx + 76, y + 146, PANEL2)
            self.t(bx + 38, y + 111, i, "b31", TEXT, anchor="center")
            self.button(bx - 2, y + 70, 80, 82, f"light:{i}")
        if c and age is None:
            seen = datetime.fromtimestamp(site["first"])
            self.t(x + 14, y + 166, f"Set by Xyxyll's timer, checked {self.length(max(0, time.time() - site.get('read', 0)))} ago", "b16", GREEN)
            self.t(x + 14, y + 200, f"They last matched it to the game on {seen.day} {seen:%B}", "r15", DIM)
        else:
            if c:
                old = age > hangar_clock.STALE
                self.t(x + 14, y + 166, f"Set {self.length(age)} ago" + (", so set it again if you can" if old else ""), "b16", AMBER if old else GREEN)
            self.t(x + 14, y + 200, "Times worked out by players, not by the game", "r15", DIM)
            if c and site:
                self.rect(x + 331, y + 160, x + 427, y + 194, PANEL2)
                self.t(x + 379, y + 177, "Use timer", "b17", TEXT, anchor="center")
                self.button(x + 325, y + 152, 108, 50, "light:site")

    @staticmethod
    def length(sec):
        m = int(sec // 60)
        return "less than a minute" if not m else f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m < 1440 else f"{m // 1440} day{'s' if m >= 2880 else ''}"

    # ---------- a page of your own ----------
    def spaces(self):
        have = [k for k in self.cfg.get("screen_mine") or [] if k in SPACES]
        return (have + [k for k in MINE if k not in have])[:4] if len(have) < 4 else have[:4]

    def page_mypage(self):
        if self.choosing is not None:
            return self.choose_space()
        w, h = (WIDE - GAP) / 2, (TALL - GAP) / 2
        for i, k in enumerate(self.spaces()):
            x, y = X0 + i % 2 * (w + GAP), Y0 + i // 2 * (h + GAP)
            getattr(self, "space_" + k)(x, y, w, h, i == 0)
            self.rect(x + w - 104, y + h - 40, x + w - 8, y + h - 8, PANEL2, EDGE, 2)
            self.t(x + w - 56, y + h - 24, "Change", "b15", DIM, anchor="center")
            self.button(x + w - 120, y + h - 56, 120, 56, f"space:{i}")

    def choose_space(self):
        now = self.spaces()
        w, h = (WIDE - 3 * GAP) / 4, (TALL - 62 - 3 * GAP) / 3
        self.panel(X0, Y0, WIDE, 62, kind="hero")
        self.t(X0 + WIDE / 2, Y0 + 31, f"What goes {('top left', 'top right', 'bottom left', 'bottom right')[self.choosing]}?", "b26", ON, anchor="center")
        for i, (k, name) in enumerate(SPACES.items()):
            x, y = X0 + i % 4 * (w + GAP), Y0 + 62 + GAP + i // 4 * (h + GAP)
            mine = k == now[self.choosing]
            self.panel(x, y, w, h, kind="next" if mine else None)
            self.t(x + w / 2, y + h / 2 - (10 if k in now else 0), name, fit(name, "b22 b19 b16", w - 24), ON if mine else TEXT, anchor="center")
            if k in now:
                self.t(x + w / 2, y + h / 2 + 22, "Here now" if mine else "On the page: they swap", "r15", ON2 if mine else DIM, anchor="center")
            self.button(x, y, w, h, f"put:{k}")

    def tap_put(self, k):
        i, now = self.choosing, self.spaces()
        if i is None or k not in SPACES:
            return
        if k in now:
            now[now.index(k)] = now[i]
        now[i] = k
        self.cfg["screen_mine"], self.choosing = now, None
        self.cfg.save()

    def no_ship(self, x, y, w, h, title, hero):
        self.panel(x, y, w, h, title, kind="hero" if hero else None)
        self.t(x + 14, y + 52, "Shows when you're in a ship", "b19", ON2 if hero else DIM)

    def space_speed(self, x, y, w, h, hero):
        sh = self.snap and self.snap["ship"]
        if not sh:
            return self.no_ship(x, y, w, h, "Speed", hero)
        c, c2 = (ON, ON2) if hero else (TEXT, DIM)
        _, top, words = self.speeds(sh["speed"], self.model())
        text = f"{sh['speed']:,.0f}"
        self.panel(x, y, w, h, kind="hero" if hero else None)
        self.t(x + 14, y + 9, "Boosting" if sh["boosting"] else "Speed", "b16", c2)
        self.big(x + 14, y + 52, text, fit(text, "b140 b104", w - 90), c, "m/s", "b26", c2)
        self.bar(x + 14, y + 176, w - 28, 24, sh["speed"] / top, c if hero else MK, ONTRACK if hero else TRACK)
        self.t(x + 14, y + h - 40, words, "b17", c2, width=w - 140)

    def space_levels(self, x, y, w, h, hero):
        sh = self.snap and self.snap["ship"]
        if not sh:
            return self.no_ship(x, y, w, h, "Shields and hull", False)
        self.panel(x, y, w, h, "Shields and hull")
        for i, (lab, frac, none) in enumerate(self.levels(sh)):
            yy, col = y + 40 + i * 92, level_col(frac)
            text = none if frac is None else self.level_text(lab, frac)
            self.t(x + 14, yy + 14, lab, "b18", DIM)
            self.big(x + w - 14, yy + 6, text, "b46" if frac is not None else "b26", col, anchor="ne")
            self.bar(x + 14, yy + 56, w - 28, 16, frac, col)

    def space_fuel(self, x, y, w, h, hero):
        sh = self.snap and self.snap["ship"]
        if not sh:
            return self.no_ship(x, y, w, h, "Fuel", False)
        self.panel(x, y, w, h, "Fuel")
        for i, (lab, frac, col) in enumerate(self.fuels(sh)):
            yy = y + 44 + i * 58
            self.t(x + 14, yy, lab, "b17", DIM)
            self.t(x + w - 14, yy - 4, "No data" if frac is None else f"{frac * 100:.0f}%", "b22", DIM if frac is None else col, anchor="ne")
            self.bar(x + 14, yy + 28, w - 28, 14, frac, col)

    def space_altitude(self, x, y, w, h, hero):
        sh = self.snap and self.snap["ship"]
        if not sh:
            return self.no_ship(x, y, w, h, "Altitude", hero)
        a, (way, rate), (c, c2) = self.altitude(sh), self.climb(sh), (ON, ON2) if hero else (TEXT, DIM)
        self.panel(x, y, w, h, kind="hero" if hero else None)
        self.t(x + 14, y + 9, "Altitude" if a else "Out in space", "b16", c2)
        text = a[0] if a else "--"
        self.big(x + 14, y + 56, text, fit(text, "b104 b80 b66", w - 80), c, a[1] if a else "", "b26", c2)
        self.t(x + 14, y + 164, f"{rate} m/s, {way}" if way != "level" else "Level", "b22", c)
        self.t(x + 14, y + h - 40, f"Above the {a[2]}" if a and a[2] == "ground" else "Above sea level" if a else "", "b16", c2)

    def space_weapons(self, x, y, w, h, hero):
        sh = self.snap and self.snap["ship"]
        return self.weapons_panel(x, y, w, h, sh) if sh else self.no_ship(x, y, w, h, "Weapons", False)

    def haul_todo(self):
        """The stops still to make on the hauling contracts, in order."""
        return hauls.stops(self.haul_jobs(), self.where()[0])

    def space_stop(self, x, y, w, h, hero):
        todo = self.haul_todo()
        c, c2 = (ON, ON2) if hero else (TEXT, DIM)
        self.panel(x, y, w, h, "Next stop", kind="hero" if hero else None, right="Hauling")
        if not todo:
            return self.t(x + 14, y + 52, "No hauling contracts", "b19", c2)
        st, more = todo[0], todo[1:]
        name = st["place"] or "See the contract"
        self.t(x + 14, y + 44, name, fit(name, "b34 b28 b22", w - 28), c, width=w - 28)
        yy = y + 100
        for word, goods, col in (("Drop", st["drop"], GREEN), ("Load", st["load"], AMBER)):
            if goods:
                self.t(x + 14, yy, [(f"{word} ", "b18", c if hero else col), (hauls.words(goods), "r18", c)], "b18", width=w - 28)
                yy += 30
        if more:
            self.t(x + 14, y + h - 40, f"Then {more[0]['place'] or 'the next stop'}" + (f", and {len(more) - 1} more" if more[1:] else ""), "r16", c2, width=w - 140)

    def space_contract(self, x, y, w, h, hero):
        self.foot_contract(x, y, w, h - 44, self.snap and self.snap["contract"])
        self.rect(x, y + h - 46, x + w, y + h, "panel")

    def space_refinery(self, x, y, w, h, hero):
        self.refinery_panel(x, y, w, h)

    def space_vitals(self, x, y, w, h, hero):
        sn = self.snap
        self.panel(x, y, w, h, "Suit and body")
        if not sn:
            return self.t(x + 14, y + 52, "No game data", "b19", DIM)
        pct = lambda f: "--" if f is None else f"{f * 100:.0f}%"      # noqa: E731
        for i, (lab, f, col) in enumerate((("Health", sn["hp"], level_col(sn["hp"])), ("Oxygen", sn["o2"], level_col(sn["o2"])), ("Food", sn["food"], level_col(sn["food"])), ("Water", sn["water"], level_col(sn["water"])))):
            yy = y + 42 + i * 44
            self.t(x + 14, yy, lab, "b17", DIM)
            self.bar(x + 100, yy + 5, w - 190, 14, f, col)
            self.t(x + w - 14, yy - 1, pct(f), "b18", col, anchor="ne")

    def space_place(self, x, y, w, h, hero):
        place, system = self.where()
        c, c2 = (ON, ON2) if hero else (TEXT, DIM)
        self.panel(x, y, w, h, "Where you are", kind="hero" if hero else None)
        self.t(x + 14, y + 46, place or "Not known", fit(place or "", "b38 b28 b22", w - 28), c, width=w - 28)
        self.t(x + 14, y + 98, f"{system} system" if system and system not in (place or "") else "", "b17", c2)
        s = self.state
        for i, (lab, v) in enumerate((("Weapons", {True: "Armistice", False: "Free", None: "Not known"}[s.armistice]), ("Law", s.jurisdiction or "Not known"))):
            self.t(x + 14, y + 142 + i * 32, lab, "r17", c2)
            self.t(x + 130, y + 142 + i * 32, v, "b17", c, width=w - 150)

    def space_events(self, x, y, w, h, hero):
        self.panel(x, y, w, h, "What happened")
        self.events(x + 14, y + 38, w - 28, h - 86, self.state.events)

    def space_hangar(self, x, y, w, h, hero):
        c, _ = self.hangar_now()
        a, b = (ON, ON2) if hero else (TEXT, DIM)
        self.panel(x, y, w, h, "Executive Hangar", kind="hero" if hero else None)
        if not c:
            return self.t(x + 14, y + 52, "Set the clock on its page", "b19", b)
        text, unit = self.hm(c["left"])
        self.t(x + 14, y + 46, "Shuts in" if c["open"] else "Opens in", "b18", b)
        self.big(x + 14, y + 86, text, "b104", GREEN if c["open"] and not hero else a, unit, "b26", b)
        self.t(x + 14, y + h - 42, f"Shut at {self.hhmm(c['shuts'])}" if c["open"] else f"Open at {self.hhmm(c['opens'])}", "b18", a)

    # ---------- the menu ----------
    def hint(self, p):
        """What's waiting on a page, in a few words, and its colour."""
        s, sn = self.state, self.snap
        sh = sn and sn["ship"]
        if p == "FLIGHT":
            return (f"{sh['speed']:,.0f} m/s", TEXT) if sh else ("On foot", DIM) if sn else ("No game data", DIM)
        if p == "NAV":
            r = self.route()
            return ((r["dest"] + (f", {r['text']}" if r["unit"] == "to go" else "")), MK) if r["going"] else (r["place"], TEXT if self.where()[0] else DIM)
        if p == "MISSIONS":
            return (f"{len(s.contracts)} active", TEXT) if s.contracts else ("No contracts", DIM)
        if p == "HAULING":
            n = len(self.haul_todo())
            return (f"{n} stop{'' if n == 1 else 's'} left", MK) if n else ("No cargo to move", DIM)
        if p == "COMBAT":
            return ("Under fire", RED) if self.under_fire() else (f"{s.kills} kill{'' if s.kills == 1 else 's'}", TEXT) if s.kills else ("All clear", DIM)
        if p == "MINING":
            jobs = self.refinery_jobs()
            ready = sum(j[0] <= time.time() for j in jobs)
            return (f"{ready} refined", GREEN) if ready else (f"{len(jobs)} refining", TEXT) if jobs else ("Rocks", DIM)
        if p == "SALVAGE":
            return (f"{len(s.salvage)} claim{'' if len(s.salvage) == 1 else 's'}", MK) if s.salvage else ("No claim", DIM)
        if p == "CONTROLS":
            return ("Ship buttons", TEXT if sh else DIM)
        if p == "SUIT":
            w = self.foot_warnings(sn) if sn else []
            return (w[0][0], w[0][1]) if w else ("All good", GREEN) if sn else ("No game data", DIM)
        if p == "BLUEPRINTS":
            jobs = self.wanted()
            ready = sum(all(g for *_, g in parts) for *_, parts in jobs)
            return (f"{ready} ready to make", GREEN) if ready else (f"{len(jobs)} picked", TEXT) if jobs else ("None picked", DIM)
        if p == "HANGAR":
            c, _ = self.hangar_now()
            return (("Open now", GREEN) if c["open"] else ("Opens in " + " ".join(self.hm(c["left"])).replace("hours", "h"), MK)) if c else ("Clock not set", DIM)
        if p == "LOGBOOK":
            made = max(sum(c[1] for c in self.money_days(1)[1] if c[1] > 0), (self.game_stats() or {}).get("session_income") or 0)
            return (f"{fmt_auec(made)} made", TEXT) if made else ("Your session", DIM)
        return "Your four panels", DIM

    def page_menu(self):
        import screen
        rows = (screen.PAGES[:4], screen.PAGES[4:8], screen.PAGES[8:])
        h, y = (TALL - 2 * GAP) / 3, Y0
        for row in rows:
            w = (WIDE - (len(row) - 1) * GAP) / len(row)
            for i, p in enumerate(row):
                x, on = X0 + i * (w + GAP), p == self.before
                name = screen.NAMES[p]
                note, col = self.hint(p)
                self.panel(x, y, w, h, kind="hero" if on else None)
                self.t(x + 16, y + 50, name, fit(name, "b31 b28 b24", w - 28), ON if on else TEXT)
                self.t(x + 16, y + h - 46, note, fit(note, "b17 b15 b14", w - 28), ON2 if on else col, width=w - 28)
                self.button(x, y, w, h, f"page:{p}")
            y += h + GAP

    # ---------- taps on these pages ----------
    TAPS = {"BLUEPRINTS": ("got",), "MINING": ("type", "rock", "laser"), "HANGAR": ("board", "light"), "MYPAGE": ("space", "put")}

    def tap_more(self, what):
        """A tap on one of these pages: "got:0:1", "board:3"... Anything that isn't on the page now does nothing."""
        kind, *rest = what.split(":")
        if kind not in self.TAPS.get(self.page, ()) or not rest:
            return {"ok": False}
        a = rest[0]
        try:
            if kind == "got":
                if min(int(a), int(rest[1])) < 0:
                    return {"ok": False}
                self.tap_got(int(a), int(rest[1]))
            elif kind == "type":
                self.tap_type(a)
            elif kind == "rock":
                self.rock_typed, self.typing = {}, None
            elif kind == "laser":
                names = [x[0] for x in rockbreak.LASERS]
                sh = self.snap and self.snap["ship"]
                size = next((n for k, n in rockbreak.SHIPS.items() if sh and k in sh["class"].lower()), None)
                fits = [x[0] for x in rockbreak.LASERS if not size or x[1] == size]
                now = rockbreak.laser(self.cfg.get("mining_laser") or "")[0]
                self.cfg["mining_laser"] = fits[(fits.index(now) + 1) % len(fits)] if now in fits else fits[0] if fits else names[0]
                self.cfg.save()
            elif kind == "board":
                got = [b for b in self.cfg.get("exec_boards") or [] if b in range(1, hangar_clock.BOARDS + 1)]
                n = None if a == "clear" else int(a)
                self.cfg["exec_boards"] = [] if n is None else [b for b in got if b != n] if n in got else sorted(got + [n]) if 1 <= n <= hangar_clock.BOARDS else got
                self.cfg.save()
            elif kind == "light" and a == "site":       # back to the timer site's time
                self.cfg["exec_hangar"] = {}
                self.cfg.save()
            elif kind == "light":
                if not 1 <= int(a) <= 5:
                    return {"ok": False}
                self.cfg["exec_hangar"] = {"start": hangar_clock.began(int(a), time.time()), "set": time.time()}
                self.cfg.save()
            elif kind == "space":
                self.choosing = int(a) if int(a) in range(4) else None
            elif kind == "put":
                self.tap_put(a)
        except (ValueError, IndexError):
            return {"ok": False}
        return {"ok": True}
