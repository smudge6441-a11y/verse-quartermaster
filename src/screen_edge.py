"""The data screen on a wide, short monitor: a Corsair Xeneon Edge (2560x720), with pages of its own.

Laid out like screen_pages.py, and with its panels, on a 2048x576 grid that the page draws at 1.25 times the size: the
Edge's dots are smaller than a 7" screen's, so text comes out as big as it does there. There's room for tabs along the
top (the Edge is a touch screen) and for the ship's warning lights along the bottom of every page, so web/screen.js draws
those, and each page has what's between them.

What a page shows is worked out in screen_pages.py and screen.py, the same for both screens.
"""
import time

import hauls
from screen_pages import (AMBER, DIM, EDGE, GAP, GREEN, MK, ON, ON2, ONTRACK, PURPLE, RED, TEXT, TRACK, fit, level_col, measure,
                          size_of, wrap)

SCALE = 1.25
X, Y, W, H = 8, 55, 2032, 478       # the page, between the tabs and the bottom bar
SHIP = 1.05                         # the ship's size, the same on every page so that its picture is only made once


def across(x, w, *parts):
    """[(x, width)] for panels side by side: a number is that wide, None takes what's left."""
    left = w - GAP * (len(parts) - 1) - sum(p or 0 for p in parts)
    out = []
    for p in parts:
        p = left / parts.count(None) if p is None else p
        out.append((x, p))
        x += p + GAP
    return out


class Edge:
    def shrunk(self, name):
        """A page with no layout for this shape: the small screen's, made to fit and put in the middle."""
        x0, y0, w0, h0 = 8, 7, 1008, 550
        self.box, self.dots = (x0, y0, w0, h0), 1
        getattr(self, "page_" + name)()
        k = H / h0
        dx, dy = X + (W - w0 * k) / 2 - x0 * k, Y - y0 * k

        def pts(p):
            return [round(v * k + (dy if i % 2 else dx), 1) for i, v in enumerate(p)]

        def font(f):
            return f[0] + f"{size_of(f) * k:.1f}"
        out = []
        for it in self.out:
            it = list(it)
            if it[0] == "t":
                it[1:3] = pts(it[1:3])
                it[3] = [(a, font(f), c) for a, f, c in it[3]] if isinstance(it[3], list) else it[3]
                it[4], it[7] = font(it[4]), round(it[7] * k)
            elif it[0] == "r":
                it[1:5] = pts(it[1:5])
            elif it[0] in ("l", "p"):
                it[1] = pts(it[1])
            else:       # a panel, a picture or a button: where, and how big
                it[1:5] = pts(it[1:3]) + [round(v * k, 1) for v in it[3:5]]
            out.append(it)
        self.out = out

    # ---------- FLIGHT ----------
    def edge_flight(self):
        sn = self.snap
        if not sn:
            return self.no_telemetry()
        sh = sn["ship"]
        if not sh:
            return self.edge_foot(sn)
        if self.landing(sh):
            return self.edge_landing(sh)
        (x1, w1), (x2, w2), (x3, w3) = across(X, W, 656, None, 376)
        self.flight_middle(x1, Y, w1, H, sn, sh)
        self.edge_speed(x2, Y, w2, 181, sh)
        way, rate = self.climb(sh)
        hdg = round(sh["heading"]) % 360
        alt = self.altitude(sh)
        height, unit, note = (*alt[:2], "above the ground" if alt[2] == "ground" else "above sea level") if alt else ("--", "", "not known")
        for (x, w), (lab, val, unit, note, col) in zip(across(x2, w2, None, None, None, None), (
                ("Altitude", height, unit, note, TEXT if alt else DIM),
                ("Climb", rate, "m/s", way, TEXT),
                ("Heading", f"{hdg:03d}°", "", self.compass(hdg).lower(), TEXT),
                ("G-force", f"{sh['g']:.1f}", "G", f"peak {sh['g_max']:.1f}", RED if sh["g"] >= 8 else AMBER if sh["g"] >= 5 else TEXT))):
            self.number(x, Y + 188, w, 143, lab, val, unit, col, note=note)
        for (x, w), (lab, frac, col) in zip(across(x2, w2, None, None, None), self.fuels(sh)):
            self.number(x, Y + 338, w, 140, "Quantum fuel" if lab == "Quantum" else lab, "No data" if frac is None else f"{frac * 100:.0f}",
                        "" if frac is None else "%", DIM if frac is None else col if col in (RED, PURPLE) else TEXT, frac or 0, bar_col=col)
        self.weapons_panel(x3, Y, w3, 321, sh)
        self.cm_tiles(x3, Y + 328, w3, 150, sh)

    def number(self, x, y, w, h, label, value, unit="", color=TEXT, frac=None, note="", bar_col=None, fonts="b48 b40 b34 b28 b22"):
        """A tile with a bigger number than tile's, in the middle of it."""
        self.panel(x, y, w, h)
        self.t(x + 14, y + 9, label, "b16", DIM, width=w - 28)
        foot = 34 if frac is not None or note else 10
        font = fit(value, fonts, w - 28 - (measure(unit, "b18") + 9 if unit else 0))
        self.big(x + 14, y + 32 + (h - 32 - foot) / 2 - 0.36 * size_of(font), value, font, color, unit, "b18")
        if frac is not None:
            self.bar(x + 14, y + h - 27, w - 28, 12, frac, bar_col or color)
        elif note:
            self.t(x + 14, y + h - 31, note, "r15", DIM, width=w - 28)

    def edge_speed(self, x, y, w, h, sh):
        sp = sh["speed"]
        scm, top, words = self.speeds(sp, self.model())
        self.panel(x, y, w, h, kind="hero")
        self.t(x + 14, y + 9, "Boosting" if sh["boosting"] else "Speed", "b16", ON2)
        text = f"{sp:,.0f}"
        self.big(x + 14, y + 52, text, fit(text, "b140 b112", 400), ON, "m/s", "b26", ON2)
        bx, bw = x + 476, w - 490
        self.bar(bx, y + 36, bw, 36, sp / top, ON, ONTRACK)
        if scm and scm < top:             # SCM speed mark
            self.rect(bx + bw * scm / top - 2, y + 26, bx + bw * scm / top + 2, y + 82, ON)
        self.t(bx, y + 88, words, "b17", ON2, width=bw)
        for text, on in (("Coupled" if sh["coupled"] else "Decoupled", sh["coupled"]), ("G-safe" if sh["gsafe"] else "G-safe off", sh["gsafe"]),
                         ("Limiter" if sh["limiter"] else "Limiter off", sh["limiter"])):
            bx += self.set_tag(bx, y + 126, text, on) + 8

    def set_tag(self, x, y, text, on, h=36, font="b17"):
        """On a yellow panel: what's on, as yellow on black, and what's off, in an outline."""
        w = measure(text, font) + 24
        self.rect(x + (0 if on else 1), y + (0 if on else 1), x + w - (0 if on else 1), y + h - (0 if on else 1), ON if on else "", "" if on else ON2, 2)
        self.t(x + 12, y + h / 2 - size_of(font) * 0.61, text, font, MK if on else ON)
        return w

    def edge_landing(self, sh):
        """Coming in to land: the ship over the ground, the height as big as it goes, and how fast you're sinking."""
        (x1, w1), (x2, w2), (x3, w3) = across(X, W, 700, None, 600)
        a = self.approach(sh)
        alt, v, level, word = a["height"], -a["down"], a["level"], a["word"]
        self.landing_guide(x1, Y, w1, H, sh)

        self.panel(x2, Y, w2, H, kind=("hero", "warn", "bad")[level])
        self.t(x2 + 20, Y + 14, "Height under the gear" if a["known"] else "Height above the ground", "b18", ON2)
        text = f"{alt:,.1f}" if alt < 10 else f"{alt:,.0f}"
        self.big(x2 + 20, Y + 78, text, "b250", ON, "m", "b46", ON2)
        self.bar(x2 + 20, Y + 312, w2 - 40, 40, min(alt / 100, 1), ON, ONTRACK)
        self.t(x2 + 20, Y + 362, "0", "b16", ON2)
        self.t(x2 + w2 - 20, Y + 362, "100 m", "b16", ON2, anchor="ne")
        self.t(x2 + 20, Y + H - 74, word, "b46", ON)

        (xa, wa), (xb, wb) = across(x3, w3, None, None)
        high = (H - GAP) / 2
        self.number(xa, Y, wa, high, "Sinking" if v < -0.1 else "Climbing" if v > 0.1 else "Level", f"{abs(v):.1f}", "m/s", (GREEN, AMBER, RED)[level], fonts="b72 b60 b48 b40")
        self.number(xb, Y, wb, high, "Sliding", f"{a['drift']:.1f}", "m/s", (TEXT, AMBER, RED)[a["slide"]], fonts="b72 b60 b48 b40")
        for (x, w), (lab, frac, none) in zip(((xa, wa), (xb, wb)), self.levels(sh)):
            self.number(x, Y + high + GAP, w, high, lab, none if frac is None else self.level_text(lab, frac)[:-1], "" if frac is None else "%",
                        level_col(frac), frac or 0, fonts="b72 b60 b48 b40 b34")

    def level_text(self, lab, frac):
        return self.damage.left(frac) if lab == "Hull" else f"{frac * 100:.0f}%"

    def edge_foot(self, sn):
        """Your health and suit, what's outside, the contract, where you are and what's happened."""
        (x1, w1), (x2, w2), (x3, w3), (x4, w4) = across(X, W, 440, None, 420, 420)
        warn, hp = self.foot_warnings(sn), sn["hp"]
        self.panel(x1, Y, w1, H, kind="bad" if any(c == RED for _, c in warn) else "warn" if warn else "hero")
        self.t(x1 + 20, Y + 14, "Health", "b18", ON2)
        text = "--" if hp is None else f"{hp * 100:.0f}"
        self.big(x1 + 20, Y + 84, text, fit(text, "b210 b170", w1 - 90), ON, "%", "b40", ON2)
        self.bar(x1 + 20, Y + 278, w1 - 40, 36, hp, ON, ONTRACK)
        self.t(x1 + 20, Y + 332, self.standing(sn), "b18", ON2)
        for i, (text, _) in enumerate(warn[:3] or [("All good", None)]):
            self.t(x1 + 20, Y + H - 50 - 32 * (min(len(warn) or 1, 3) - 1 - i), text, "b28", ON, width=w1 - 40)
        self.vitals(x2, Y, w2, H, sn, big=True)
        self.outside(x3, Y, w3, 208, sn)
        self.foot_contract(x3, Y + 215, w3, 263, sn["contract"])
        self.foot_place(x4, Y, w4, 271, sn)
        self.recent(x4, Y + 278, w4, 200)

    def recent(self, x, y, w, h):
        self.panel(x, y, w, h, "Recent")
        self.events(x + 14, y + 38, w - 28, h - 46, self.state.events)

    # ---------- NAV ----------
    def edge_nav(self):
        self.edge_route(X, Y, W, 229)
        run, note = self.cargo_now()
        y, h = Y + 236, 242
        parts = across(X, W, 270, 320, 460, None) if run or note else across(X, W, 270, 320, None)
        self.zone_panel(parts[0][0], y, h)
        r, (x, w) = self.route(), parts[1]
        self.panel(x, y, w, h, "Quantum fuel")
        qt = r["qt"]
        col = DIM if qt is None else RED if qt <= 0.2 else PURPLE
        self.big(x + 14, y + 72, "No data" if qt is None else f"{qt * 100:.0f}", "b34" if qt is None else "b88", col, "" if qt is None else "%", "b26")
        self.bar(x + 14, y + 162, w - 28, 18, qt, col)
        self.t(x + 14, y + 200, r["jumps"], "r16", DIM, width=w - 28)
        if run or note:
            self.cargo_panel(*parts[2][:1], y, parts[2][1], h, run, note)
        self.recent(parts[-1][0], y, parts[-1][1], h)

    def edge_route(self, x, y, w, h):
        """Where from, how long there is to go, and where to, side by side."""
        r = self.route()
        self.panel(x, y, w, h, kind="hero")
        if not r["going"]:
            place, system = r["place"], r["system"]
            self.t(x + 20, y + 14, "You're at", "b18", ON2)
            self.t(x + 20, y + 46, place, fit(place, "b84 b72 b58 b46", 1240), ON, width=1240)
            self.t(x + 20, y + h - 58, f"{system} system" if system and system not in place else "", "b26", ON2)
            bx, bw = x + 1310, w - 1330
            self.t(bx, y + 62, r["drive"][0] if r["drive"] else r["note"], "b34", ON, width=bw)
            if r["drive"]:
                self.bar(bx, y + 124, bw, 24, r["drive"][1], ON, ONTRACK)
            return self.t(bx, y + h - 54, r["jumps"], "b20", ON2)
        side, mid = 520, x + w / 2
        for bx, label, text, anchor in ((x + 20, "From", r["start"], "nw"), (x + w - 20, "To", r["dest"], "ne")):
            if text:
                lines = wrap(text, "b34", side - 20)
                top = y + h / 2 - 21 * len(lines) - 12
                self.t(bx, top - 14, label, "b18", ON2, anchor=anchor)
                for i, ln in enumerate(lines):
                    self.t(bx, top + 10 + i * 42, ln, "b34", ON, anchor=anchor, width=side - 20)
        if r["text"]:
            tw = measure(r["text"], "b120") + 9 + measure(r["unit"], "b28")
            self.big(mid - tw / 2, y + 26, r["text"], "b120", ON, r["unit"], "b28", ON2)
        else:
            self.t(mid, y + 70, r["title"], "b72", ON, anchor="center")
        tx, tw = x + side + 40, w - 2 * side - 80
        self.way(tx, y + 146, tw, 18, r["frac"])
        self.t(tx, y + 184, r["left"], "b18", ON2)
        self.t(tx + tw, y + 184, r["right"], "b18", ON2, anchor="ne")

    # ---------- MISSIONS ----------
    def edge_missions(self):
        (x1, w1), (x2, w2), (x3, w3) = across(X, W, 1072, None, 250)
        self.mission_hero(x1, Y, w1, 300)
        self.active_contracts(x1, Y + 307, w1, 171)
        run, note = self.cargo_now()
        h = H - 160 if run or note else H
        self.mission_log(x2, Y, w2, h)
        if run or note:
            self.cargo_panel(x2, Y + h + GAP, w2, 153, run, note)
        high = (H - 2 * GAP) / 3
        for i, (lab, n, col) in enumerate(self.mission_tally()):
            self.number(x3, Y + i * (high + GAP), w3, high, lab, n, "", col, note="this session")

    # ---------- COMBAT ----------
    def edge_combat(self):
        s, sh, d, now = self.state, self.snap and self.snap["ship"], self.damage, time.time()
        (x1, w1), (x2, w2), (x3, w3), (x4, w4) = across(X, W, 480, None, 368, 500)
        law, law_col, cs = self.law()
        tally = [("Kills", f"{s.kills:,}", RED if s.kills else TEXT), ("Ships lost", f"{s.lost:,}", AMBER if s.lost else TEXT)]
        if sh:
            high = (H - GAP) / 2
            for i, (lab, frac, none) in enumerate(self.levels(sh)):
                y, col = Y + i * (high + GAP), level_col(frac)
                self.panel(x1, y, w1, high)
                self.t(x1 + 14, y + 9, [(lab, "b18", DIM)] + ([("  -" + d.pct(d.hit), "b18", RED)] if lab == "Hull" and d.recent(now) else []), "b18")
                text = none if frac is None else self.level_text(lab, frac)[:-1]
                font = "b46" if frac is None else fit(text, "b150 b130", w1 - 80)
                self.big(x1 + 14, y + 112 - 0.36 * size_of(font), text, font, col, "" if frac is None else "%", "b32")
                self.bar(x1 + 14, y + high - 42, w1 - 28, 26, frac, col)
            self.fight_panel(x2, Y, w2, H, sh, SHIP)
            self.cm_tiles(x3, Y, w3, 150, sh)
            self.weapons_panel(x3, Y + 157, w3, 321, sh)
        else:
            self.kill_tally(x1, Y, w1, H)
            self.law_panel(x2, Y, w2, H)
            high = (H - GAP) / 2
            self.number(x3, Y, w3, high, "Crimes", f"{len(s.crimes)}", "", RED if s.crimes else TEXT, note="this session", fonts="b72")
            self.number(x3, Y + high + GAP, w3, high, "CrimeStat", f"{cs:g}", "", RED if cs else TEXT, fonts="b72")
        for (x, w), (lab, v, col) in zip(across(x4, w4, None, None), tally):
            self.tile(x, Y, w, 110, lab, v, color=col)
        self.kill_feed(x4, Y + 117, w4, H - 117, list(s.feed_list)[-6:][::-1], law, law_col)

    # ---------- MINING ----------
    def edge_mining(self):
        sc = self.scans()
        reading, status, col = self.scan_status(sc)
        prices = self.prices.get(fresh=True)[0]
        reads = sorted((sc or {}).get("readings") or [], key=lambda r: -(self.scan_value(r, prices)[0] or 0))
        (x1, w1), (x2, w2), (x3, w3) = across(X, W, 600, None, 440)
        self.best_rock(x1, Y, w1, H, reads, prices, sc)
        if reads:
            cx, cy = x1 + w1 / 2, Y + 222
            def pts(*p):      # noqa: E306
                return [q for a, b in zip(p[::2], p[1::2]) for q in (cx + (a - 152) * 0.72, cy + (b - 111) * 0.72)]
            self.poly(pts(60, 150, 40, 95, 95, 35, 175, 20, 250, 65, 265, 140, 200, 200, 110, 202), ON)
            self.poly(pts(95, 35, 175, 20, 185, 110, 105, 105), "~on~mk~0.30")
            self.poly(pts(175, 20, 250, 65, 265, 140, 200, 200, 185, 110), "~on~mk~0.12")
        cells, high = across(x2, w2, None, None, None), (H - GAP) / 2
        if len(reads) < 2:
            self.panel(x2, Y, w2, high, "Other rocks")
            self.t(x2 + 14, Y + 42, "Nothing else in view" if reads else "Up to five more show here", "r16", DIM)
        for i in range(5):
            if len(reads) < 2 and i < 3:
                continue
            (x, w), y = cells[i % 3], Y + (i // 3) * (high + GAP)
            self.panel(x, y, w, high)
            if i + 1 < len(reads):
                self.rock(x, y, w, high, reads[i + 1], prices)
        (x, w), y = cells[2], Y + high + GAP
        self.panel(x, y, w, high, "Scan reader")
        self.rect(x + 1.5, y + 1.5, x + w - 1.5, y + high - 1.5, "", col, 3)
        for i, ln in enumerate(wrap(status, "b19", w - 28)):
            self.t(x + 14, y + 52 + i * 25, ln, "b19", col, width=w - 28)
        for i, ln in enumerate(wrap("Ping, then look at a rock to read it" if reading else "", "r16", w - 28)):
            self.t(x + 14, y + high - 58 + i * 22, ln, "r16", DIM, width=w - 28)
        self.remember_scans(reads, prices)
        self.refinery_panel(x3, Y, w3, high)
        self.scanned_panel(x3, Y + high + GAP, w3, high)

    # ---------- SALVAGE ----------
    def edge_salvage(self):
        (x1, w1), (x2, w2), (x3, w3), (x4, w4) = across(X, W, 880, None, 380, 360)
        self.claim_panel(x1, Y, w1, H)
        self.salvage_prices(x2, Y, w2, H, big=True)
        high = (H - GAP) / 2
        self.wreck_panel(x3, Y, w3, high)
        self.claims_panel(x3, Y + high + GAP, w3, high)
        self.refinery_panel(x4, Y, w4, H)

    # ---------- CONTROLS ----------
    def edge_controls(self):
        self.control_page(X, Y, W, H, 8)

    # ---------- HAULING ----------
    def edge_hauling(self):
        jobs, here = self.haul_jobs(), self.where()[0]
        ship, unsure = self.hold_panel(X, Y, W, jobs)
        todo = hauls.stops(jobs, here)
        gone = any(d["lost"] for h in jobs for d in h["drops"])
        note = self.haul_note(todo, ship, gone, unsure)
        y, h = Y + 127, 189
        if not todo:
            self.panel(X, y, W, h)
            self.t(X + 20, y + 24, "Cargo lost with the ship" if gone else "No hauling contracts", "b44", RED if gone else TEXT)
            self.t(X + 20, y + 92, "Abandon the contract, or take another" if gone else "Accept one, or press Fly this run on Trade routes", "r20", DIM)
        else:
            self.haul_next(X, y, 660, h, todo, ship, here)
            if note:
                self.t(X + 14, y + 104, note[0], "b17", "reddark" if note[1] == RED else ON2, width=632)
            rest = todo[1:]
            show = rest if len(rest) <= 5 else rest[:4]
            cells = across(X + 667, W - 667, *[None] * (len(show) + (len(rest) > len(show)) or 1))
            for i, ((x, w), st) in enumerate(zip(cells, show)):
                self.stop_card(x, y, w, h, i + 2, st, ship)
            if not rest or len(rest) > len(show):
                x, w = cells[-1]
                self.panel(x, y, w, h)
                self.t(x + w / 2, y + h / 2, f"and {len(rest) - len(show)} more" if rest else "Nothing after that: it's the last stop", "b22" if rest else "r20", DIM, anchor="center")
        # ---- the contracts: a row of up to five, or two rows ----
        y, h = Y + 323, 155
        if not jobs:
            self.panel(X, y, W, h, "Contracts")
            return self.t(X + 14, y + 42, "None", "r16", DIM)
        two = len(jobs) > 5
        show = jobs if len(jobs) <= 10 else jobs[:9]
        high = (h - GAP) / 2 if two else h
        cells = across(X, W, *[None] * (5 if two else max(3, len(jobs))))
        for i, job in enumerate(show):
            x, w = cells[i % 5]
            self.job_card(x, y + (i // 5) * (high + GAP), w, high, job, ship)
        for i in range(len(show), 10 if two else len(cells)):
            x, w = cells[i % 5]
            self.panel(x, y + (i // 5) * (high + GAP), w, high)
            if i == len(show) and len(jobs) > len(show):
                self.t(x + 14, y + (i // 5) * (high + GAP) + 26, f"and {len(jobs) - len(show)} more", "b17", DIM)

    def stop_card(self, x, y, w, h, n, st, ship):
        """A later stop: its number, the place, and what to do there."""
        self.panel(x, y, w, h)
        self.t(x + w - 14, y + 10, n, "b36", DIM, anchor="ne")
        notes = (["No loading dock"] if hauls.no_dock(ship, st["place"]) else []) + ([f"{st['contracts']} contracts"] if st["contracts"] > 1 else [])
        for i, k in enumerate(notes):
            self.t(x + 14, y + 11 + i * 19, k, "b14", RED if k.startswith("No") else DIM, width=w - 70)
        name = st["place"] or "See the contract"
        font = fit(name, "b22 b19", w - 28) if measure(name, "b19") <= w - 28 else "b17"
        for i, ln in enumerate(wrap(name, font, w - 28)):
            self.t(x + 14, y + 58 + i * 22, ln, font, TEXT, width=w - 28)
        jobs = [(word, col, st[k]) for k, word, col in (("drop", "Drop ", GREEN), ("load", "Load ", AMBER)) if st[k]]
        for i, (word, col, what) in enumerate(jobs):
            self.t(x + 14, y + h - 32 - 26 * (len(jobs) - 1 - i), [(word, "b17", col), (hauls.words(what), "r17", TEXT)], "r17", TEXT, width=w - 28)

    def job_card(self, x, y, w, h, job, ship):
        """A hauling contract: what, from where to where, and how it's going. All green once it's aboard."""
        what, state, col, way = self.job_line(job)
        self.panel(x, y, w, h)
        aboard = col == GREEN
        if aboard:
            self.rect(x, y, x + w, y + h, GREEN)
        ink, dim = (ON, ON) if aboard else (TEXT, DIM)
        if h < 100:
            sw = measure(state, "b15") + 12
            self.t(x + 14, y + 12, what, "b16", ink, width=w - 28 - sw)
            self.t(x + w - 14, y + 13, state, "b15", ON if aboard else col, anchor="ne")
            return self.t(x + 14, y + 39, self.way_runs(job, way, ship, "r15", "b15", aboard), "r15", dim, width=w - 28)
        if aboard:
            self.t(x + w - 14, y + 18, state, "b17", ON, anchor="ne")
        else:
            self.tag(x + w - 14, y + 14, state, col, h=30, anchor="ne")
        if hauls.no_autoload(job):
            self.t(x + 14, y + 18, "No autoload", "b17", ON if aboard else RED if hauls.needs_dock(ship) else AMBER)
        self.t(x + 14, y + 56, what, fit(what, "b24 b20 b17", w - 28), ink, width=w - 28)
        for i, ln in enumerate(wrap(way, "r17", w - 28)):
            self.t(x + 14, y + 92 + i * 23, ln, "r17", dim, width=w - 28)
