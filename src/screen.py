"""The cockpit data screen: a full-screen page (/screen) for a small monitor beside the game, such as a
7" 1024x600 one. It was the separate SC Data Screen; now Quartermaster serves it.

What it shows comes from what Quartermaster already reads:
  - the game's telemetry (game_live.LIVE, flattened by flight.snap): ship, shields, hull, speed, fuel,
    warning lights, weapons, suit vitals. Telemetry needs Star Citizen 5.0.
  - Game.log (sclog.py): location, quantum route, zones, contracts, kills, crimes, salvage claims.
  - the game companion's stats.json and scans.json (deaths, crimes and money for the patch; mining and
    salvage scan readings), the refinery jobs on the Careers tab, and the trade tab's prices.

The pages are drawn here as a list of shapes and text on a 1024x600 grid (["t", x, y, text, ...]: see
web/screen.js), so the layout is worked out in one place. Colours are names ("mk" is the main Aegis
colour, "red", "dim"...), which the page turns into the Aegis look.

Page commands: write FLIGHT, NAV, MISSIONS, COMBAT, MINING, SALVAGE, HAULING or NEXT into CMD_FILE (the
Stream Deck does), or POST /api/screen/page.
"""
import io
import json
import math
import os
import re
import threading
import time
import zlib

import cargo_run
import fleet
import flight
import game_live
import guns
import hauls
import holo
import oreprices
import sclog
import extras
import voiceattack

W, H = 1024, 600
TOP, TALL = 8, 550      # the pages: from here down to the bottom bar
PAGES = ["FLIGHT", "NAV", "MISSIONS", "COMBAT", "MINING", "SALVAGE", "HAULING"]
SCAN_PAGES = ("MINING", "SALVAGE")   # pages that keep the scan reader on and prices fresh
GAME_DIR = os.path.expanduser("~/.local/share/sc-planner/game")
GAME_STATS = os.path.join(GAME_DIR, "stats.json")
GAME_SCANS = os.path.join(GAME_DIR, "scans.json")
FLEET_SHIPS = os.path.join(os.path.expanduser("~/.cache/sc-planner"), fleet.VEHICLES)       # UEX's ships, as My fleet downloads them
SCAN_REQUEST = os.path.join(GAME_DIR, "scan-request")   # touched while MINING or SALVAGE is open
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~")
CMD_FILE = os.path.join(RUNTIME, "sc_datascreen_page.txt")   # the Stream Deck's page keys write here
SHOWN_FILE = os.path.join(RUNTIME, "sc_datascreen_shown.txt")  # the open page, for the Stream Deck to light its key
AFK_STATE = os.path.join(RUNTIME, "sc_afk.json")             # the Stream Deck's AFK key, while it's on
# a scan's name -> what it sells as, where they differ
ORE_COMMODITY = {"Salvage panels": "Recycled Material Composite", "Quantanium": "Quantainium"}

# Colours by name: web/screen.css has them. "mk" and "mk2" are the main and trim colours (AEGIS), the rest fixed.
MK, MK2, TEXT, DIM, FAINT, EDGE = "mk", "mk2", "text", "dim", "faint", "line"
PANEL, PANEL2, TRACK, BG = "panel", "panel2", "track", "bg"
GREEN, AMBER, RED, PURPLE, GOLD = "green", "amber", "red", "purple", "gold"
KIND = {"kill": (RED, "KILL"), "lost": (AMBER, "SHIP LOST"), "crime": (RED, "CRIME"), "mission": (GREEN, "CONTRACT"),
        "fail": (AMBER, "CONTRACT"), "obj": (MK, "OBJECTIVE"), "qt": (PURPLE, "QUANTUM"), "zone": (AMBER, "ZONE"),
        "loc": (MK, "LOCATION"), "ship": (MK, "VEHICLE"), "net": (DIM, "NETWORK"), "med": (AMBER, "MEDICAL"),
        "info": (DIM, "INFO")}
LIGHT_NAMES = {"pwr": "POWER", "wpn": "WEAPONS", "thr": "THRUST", "shld": "SHIELD", "cool": "COOLING",
               "qdrv": "QUANTUM", "radr": "RADAR", "prox": "PROXIMITY", "hit": "HIT", "misl": "MISSILE"}

AEGIS = ("#a8dcff", "#ff4d4d")      # the screen's main and trim colours, whatever you fly: ice blue and signal red


def mix(a, b, t):
    """a colour t of the way from a to b (the page makes it with color-mix)."""
    return f"~{a}~{b}~{t:.2f}"


def glass(c, a):
    """a colour you can see through: a from 0 (clear) to 1 (solid)."""
    return f"%{a:.2f}%{c}"


def fmt_auec(v):
    """12087537 -> '12.09M', 543500 -> '543.5k'."""
    v = v or 0
    return f"{v / 1e6:.2f}M" if abs(v) >= 1e6 else f"{v / 1e3:.1f}k" if abs(v) >= 1e3 else f"{v:,.0f}"


def level_col(f):
    return DIM if f is None else GREEN if f > 0.6 else AMBER if f > 0.3 else RED


def light_col(state, blink):
    if state.startswith("MAJOR"):
        return RED if state.endswith("ON") or blink else FAINT
    if state.startswith("MINOR"):
        return AMBER if state.endswith("ON") or blink else FAINT
    return {"NOMINAL": GREEN, "OFF": FAINT}.get(state, FAINT)


# rough text widths (px) for layout, close to the page's Barlow Semi Condensed
FONT_PX = {"xxs": 11, "xs": 12, "xsb": 12, "s": 15, "sb": 15, "m": 18.5, "mb": 18.5, "l": 26.5, "xl": 37, "xxl": 66,
           "huge": 85}


def measure(text, font):
    text = str(text)
    caps = sum(1 for ch in text if ch.isupper() or ch.isdigit())
    bold = font.endswith("b") or font in ("l", "xl", "xxl", "huge")
    return FONT_PX[font] * (caps * 0.56 + (len(text) - caps) * 0.47) * (1.04 if bold else 1)


def fmt_dist(m):
    """A distance the way the game writes it: 2.42 Gm, 240.1 Mm, 850 km."""
    for size, unit, places in ((1e9, "Gm", 2), (1e6, "Mm", 1), (1e3, "km", 0)):
        if m >= size:
            return f"{m / size:,.{places}f} {unit}"
    return f"{m:,.0f} m"


class Damage:
    """What this fight has cost the ship you're in: the hull lost, the lowest the shields got and the last hit.
    A fight starts with the first hit and is over after QUIET seconds without one; it stays on show until the next."""
    QUIET = 60
    FRESH = 5           # s a hull hit is called out for

    def __init__(self):
        self.ship = self.hull = None
        self.clear()

    def clear(self):
        self.last = self.hull_at = None     # when you were last hit, and the hull last lost some
        self.lost = self.hit = 0.0          # hull lost this fight, and by the latest hits
        self.low = None                     # the lowest the shields got (None: off, or not known)

    def see(self, sh, now):
        if not sh:
            self.ship = self.hull = None    # out of the seat: what's shown stays, the next look starts afresh
            return
        ship, hull = sh["class"] or sh["name"], sh["hull"]
        if ship != self.ship:
            if self.ship or self.last and now - self.last > self.QUIET:
                self.clear()
            self.ship, self.hull = ship, hull
        drop = self.hull - hull if hull is not None and self.hull is not None else 0.0
        if drop < 0.0002:       # the game's hull reading moves little: real fights cost an F8C 0.4%
            drop = 0.0
        if hull is not None and (drop or self.hull is None or hull > self.hull):
            self.hull = hull    # not for a smaller loss: those add up
        if drop or sh["lights"].get("hit", "").startswith(("MINOR", "MAJOR")):
            if self.last and now - self.last > self.QUIET:
                self.clear()
            self.last = now
        if drop:
            self.hit = drop + (self.hit if self.recent(now) else 0.0)
            self.lost += drop
            self.hull_at = now
        if self.last and now - self.last < self.QUIET and sh["shield_level"] is not None and not sh["shields_off"]:
            self.low = min(sh["shield_level"], 1.0 if self.low is None else self.low)

    def recent(self, now):
        return bool(self.hull_at and now - self.hull_at < self.FRESH)

    @staticmethod
    def pct(x):
        return f"{x * 100:.0f}%" if x >= 0.0995 else f"{max(x, 0.001) * 100:.1f}%"

    @staticmethod
    def left(x):
        """What's left of the hull, never rounded up: 99.6% isn't 100%."""
        return "100%" if x >= 1 else f"{math.floor(x * 1000 + 1e-6) / 10:.1f}%" if x >= 0.9 else f"{math.floor(x * 100 + 1e-6)}%"


class Screen:
    SINK_HOLD = 1.0     # s a landing warning stays after the sink rate is back under its limit

    def __init__(self, cfg, live):
        self.cfg = cfg
        self.live = live
        self.state = sclog.GameState()
        self.memory = hauls.Memory()
        self.state.recall = lambda start: self.memory.recall(self.tail.channel(), start)
        self.tail = None
        self.replay = None
        if os.environ.get("VQ_SCREEN_REPLAY"):       # a telemetry recording, for testing without the game
            self.replay = flight.Replay(os.environ["VQ_SCREEN_REPLAY"])
        self.page = cfg.get("screen_page") if cfg.get("screen_page") in PAGES else "FLIGHT"
        self.routes_called = None   # routes already passed on to VoiceAttack (None: not read the log yet)
        self.snap = None
        self.ships = None
        self.prices = oreprices.OrePrices()
        self._own = None, ""        # own_name's last answer
        self.jump = None            # the quantum jump from the telemetry: {dest, start (m), state, time}, kept once it's over
        self.jumps = 0
        self.gear = None            # the landing gear at the last look
        self.loco = None            # on foot, EVA or seated at the last look
        self.damage = Damage()
        self.run_note = None        # what the CARGO ROUTE key said, and when
        self._sink = {}             # when each landing warning (1 ease off, 2 too fast) was last called for
        self._facts = {}
        self._scan_log = {}
        self._salvage_scans = set()
        self._json = {}
        self._touched = 0.0
        self._lock = threading.Lock()
        self._png = {}

    # ---------- input ----------
    def set_page(self, p):
        p = (p or "").strip().upper()
        if p == "NEXT":
            p = PAGES[(PAGES.index(self.page) + 1) % len(PAGES)]
        if p in PAGES and p != self.page:
            self.page = p
            self.cfg["screen_page"] = p
            self.cfg.save()
        return self.page

    def tell_deck(self):
        """Say which page is showing. Written on every draw: an old file means the screen is closed."""
        try:
            with open(SHOWN_FILE + ".new", "w") as f:
                f.write(self.page)
            os.replace(SHOWN_FILE + ".new", SHOWN_FILE)
        except OSError:
            pass

    def check_cmd(self):
        """The Stream Deck's page keys drop the page name into CMD_FILE."""
        try:
            with open(CMD_FILE) as f:
                cmd = f.read()
            os.remove(CMD_FILE)
        except OSError:
            return
        self.set_page(cmd)

    # ---------- sources ----------
    def tele(self):
        return self.replay or self.live

    def tlm_status(self):
        if self.replay:
            return "REPLAY"
        t = self.live.tel
        return "LIVE" if self.snap else "WAITING" if t and t.connected_to else "OFF"

    def poll(self):
        if self.tail is None:
            self.tail = sclog.LogTail(game_live.current_log() or sclog.DEFAULT_LOG, self.state, follow=True)
        self.tail.poll()
        if self.routes_called is None:      # routes in the log from before we started aren't called out
            self.routes_called = self.state.routes_plotted
        self.call_out_route()
        if self.ships is None and holo.Image is not None:
            self.ships = holo.shared()
        self.snap = flight.snap(self.tele().frame())
        if self.snap and (c := self.snap["contract"]):
            self.state.hauls.tracked(c["id"], c["title"], c["objective"])
        self.memory.save(self.tail.channel(), self.state.session_start, self.state.last_ts or 0, self.state.hauls)
        self.see_jump()
        self.see_seat()
        self.damage.see(self.snap and self.snap["ship"], time.time())
        self.see_gear()
        cargo_run.see(self.where()[0], game_live.cargo_lots() if cargo_run.current() else ())
        if self.page in SCAN_PAGES and time.time() - self._touched > 3:   # keep the scan reader on
            self._touched = time.time()
            try:
                os.makedirs(GAME_DIR, exist_ok=True)
                open(SCAN_REQUEST, "w").close()
            except OSError:
                pass

    def where(self):
        """(place, system): from the telemetry when it says (5.0), else what Game.log said last."""
        s, names = self.state, [n for n in (self.snap or {}).get("where") or [] if n]
        if not names:
            return s.location, s.system
        system = names[0].removesuffix(" System")
        places = [n for n in names[1:] if n != system]       # the star has the system's name: not a place
        j = self.jump
        if j and j["state"] == "TRAVELING":
            return "Quantum travel", system
        if places:
            return places[-1], system
        if j and j["state"] == "ARRIVED" and j["dest"]:      # a station the game has no marker for
            return j["dest"], system
        return f"{system} space", system

    @staticmethod
    def trail(sn):
        """Where you are from the system down: "Stanton > microTech > New Babbage"."""
        names = [n.removesuffix(" System") for n in sn.get("where") or [] if n]
        return " > ".join(n for i, n in enumerate(names) if n not in names[:i])     # the star has the system's name

    def see_jump(self):
        """Follow a quantum jump in the telemetry. Game.log often doesn't say where you're going; 5.0's telemetry does,
        but forgets it on arrival."""
        q = self.snap and self.snap["ship"] and self.snap["ship"]["quantum"]
        if not q:
            return
        j = self.jump
        if q["state"] in ("ALIGNING", "TRAVELING"):
            if not j or j["state"] == "ARRIVED" or (q["dest"] and q["dest"] != j["dest"]):
                j = self.jump = {"dest": q["dest"], "start": 0.0, "state": "", "time": time.time()}
            if q["state"] == "TRAVELING" and j["state"] != "TRAVELING":
                self.jumps += 1
            j["state"] = q["state"]
            j["start"] = max(j["start"], q["dist"])
        elif j and j["state"] == "TRAVELING":
            j.update(state="ARRIVED", time=time.time())
        elif j and j["state"] == "ALIGNING":       # called off before it began
            self.jump = None

    def see_gear(self):
        """Gear going down in the air: you're landing, so turn to FLIGHT, which has the height. Once each time it
        goes down, so you can turn to another page after it."""
        sh = self.snap and self.snap["ship"]
        gear = sh["gear"] if sh else None
        if gear in ("DEPLOYING", "DEPLOYED") and self.gear in ("RETRACTED", "RETRACTING") and not sh["landed"]:
            self.set_page("FLIGHT")
        self.gear = gear

    def see_seat(self):
        """Getting out of a seat turns to FLIGHT, which shows your suit on foot and your ship once you sit down.
        Once each time, so you can turn to another page after it."""
        loco = self.snap and self.snap.get("loco")
        if loco in ("ON_FOOT", "EVA") and self.loco == "SEATED":
            self.set_page("FLIGHT")
        self.loco = loco

    def call_out_route(self):
        """A route plotted just now (not one read back from earlier in the log): VoiceAttack calls it out."""
        st = self.state
        if st.routes_plotted != self.routes_called:
            self.routes_called = st.routes_plotted
            if st.qt_dest and st.qt_time and abs(time.time() - st.qt_time) < 20 and extras.on():
                voiceattack.route_plotted(st.qt_dest)

    def read_json(self, path):
        """A JSON file, read again only when it changes; None if it's missing or bad."""
        try:
            mt = os.path.getmtime(path)
        except OSError:
            return None
        if path not in self._json or self._json[path][0] != mt:
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = None
            self._json[path] = (mt, data)
        return self._json[path][1]

    def afk(self):
        """The Stream Deck AFK key's state while it's on, else None."""
        st = self.read_json(AFK_STATE)
        if not isinstance(st, dict) or not st.get("pid"):
            return None
        if not os.path.exists(f"/proc/{int(st['pid'])}"):
            return None                     # left behind by one that stopped
        return st

    def game_stats(self):
        return self.read_json(GAME_STATS)

    def scans(self):
        """The scan reader's file, if it was written in the last 20 s (it's rewritten every 5 s while on)."""
        sc = self.read_json(GAME_SCANS)
        try:
            if time.time() - os.path.getmtime(GAME_SCANS) > 20:
                return None
        except OSError:
            return None
        return sc

    def model(self):
        """FleetYards' entry for the ship you're in (or were last in), or None."""
        if not self.ships:
            return None
        sh = self.snap and self.snap["ship"]
        if sh:
            return self.ships.find(sh["class"] or sh["name"])
        return self.ships.find(self.state.ship_class, self.state.ship)

    def own_name(self, cls):
        """The name you gave this ship in My fleet, or ""."""
        try:
            stamp = os.path.getmtime(fleet.FLEET), os.path.getmtime(FLEET_SHIPS)
        except OSError:
            return ""
        if (cls, stamp) != self._own[0]:
            vehicles = (self.read_json(FLEET_SHIPS) or {}).get("data") or {}
            self._own = (cls, stamp), game_live.own_name(cls, fleet.load_fleet(), vehicles)
        return self._own[1]

    def theme(self):
        """(main, trim) colours: always Aegis, whatever ship you're in."""
        return AEGIS

    def holo_png(self, w, h):
        """The hologram of the ship on screen, as PNG, at w x h in the screen's colour; None while it's
        being made (or if it can't be)."""
        m = self.model()
        if not (m and self.ships):
            return None
        accent = self.theme()[0]
        frames = self.ships.frames(m, accent, (w, h))
        if not frames:
            return None
        key = (m["id"] or m["name"], accent, w, h, len(frames))
        if key not in self._png:
            buf = io.BytesIO()
            strip = holo.Image.new("RGBA", (w * len(frames), h))     # every frame side by side; the page steps through them
            for i, f in enumerate(frames):
                strip.paste(f, (i * w, 0))
            strip.save(buf, "PNG")
            self._png = {key: buf.getvalue()}        # one at a time is enough
        return self._png[key]

    def cargo_route(self):
        """The Stream Deck's CARGO ROUTE key: a route to the run's next stop. NAV shows how it went."""
        if not extras.on():
            return {"ok": False, "note": "The CARGO ROUTE key is one of the extras, which are off"}
        with self._lock:
            self.poll()             # where you are may have changed
            busy = None
            if self.jump and self.jump["state"] == "TRAVELING":
                busy = "You're in a quantum jump: press it again once you're out"
            elif self.snap and not self.snap["ship"]:
                busy = "Take the pilot's seat first"
            ok, note = cargo_run.go(busy)
            self.run_note = (time.time(), ok, note)
            self.set_page("NAV")
        return {"ok": ok, "note": note}

    # ---------- time ----------
    def now(self):
        s = self.state
        live = s.last_ts and time.time() - s.last_ts < 1800
        return time.time() if live or not s.last_ts else s.last_ts

    def ago(self, ts):
        if not ts:
            return ""
        d = max(0, int(self.now() - ts))
        return f"{d}s ago" if d < 60 else f"{d // 60}m ago" if d < 3600 else f"{d // 3600}h {d % 3600 // 60}m ago"

    @staticmethod
    def hhmm(ts):
        return time.strftime("%H:%M", time.localtime(ts)) if ts else "--:--"

    # ---------- the snapshot the page draws ----------
    def snapshot(self):
        with self._lock:
            self.check_cmd()
            self.tell_deck()
            self.poll()
            self.out = []
            try:
                getattr(self, "page_" + self.page.lower())()
            except Exception as e:           # one page's bug shouldn't blank the screen
                self.out = []
                self.panel(10, TOP, 1004, TALL, "SCREEN ERROR", accent=RED)
                self.t(28, TOP + 42, f"{type(e).__name__}: {e}", "m", RED, width=960)
            return {"page": self.page, "pages": PAGES, "head": self.header(), "foot": self.footer(),
                    "theme": self.theme(), "alert": self.alert(), "draw": self.out}

    def header(self):
        s, sn = self.state, self.snap
        afk = self.afk()
        live = self.tail.ok and s.last_ts and time.time() - s.last_ts < 120
        ch = self.tail.channel()
        tst = self.tlm_status()
        return {"title": "SUIT" if self.page == "FLIGHT" and sn and not sn["ship"] else self.page,
                "afk": max(0, int(afk.get("next_tap", 0) - time.time())) if afk else None,
                "lights": [["LOG" if ch == "LIVE" else "LOG " + ch, GREEN if live else AMBER if self.tail.ok else RED],
                           ["TLM " + tst, {"LIVE": GREEN, "REPLAY": PURPLE, "WAITING": AMBER}.get(tst, RED)]]}

    def alert(self):
        """What the screen's edge flashes, on every page: "red" for a missile or a hit, "amber" for a missile
        warning that isn't major yet, else None."""
        sh = self.snap and self.snap["ship"]
        lights = sh["lights"] if sh else {}
        if any(lights.get(k, "").startswith("MAJOR") for k in ("misl", "hit")):
            return "red"
        return "amber" if lights.get("misl", "").startswith("MINOR") else None

    def footer(self):
        s, sn = self.state, self.snap
        if self.page == "FLIGHT" and sn:
            left = [(self.where()[0] or "Unknown location").upper(), MK, "loc"]
        else:
            warn = self.warnings()
            col = RED if warn and warn[0][1] == RED else AMBER if warn else GREEN
            left = [("WARNING: " + " · ".join(n for n, _ in warn)) if warn else "ALL SYSTEMS NOMINAL", col, "dot"]
        sess = "--:--:--"
        if s.session_start:
            d = int(self.now() - s.session_start)
            sess = f"{d // 3600:02d}:{d % 3600 // 60:02d}:{d % 60:02d}"
        si = sclog.shard_info(s.shard)
        shard = f"{si['region']} {si['zone']} · {si['server']}" if si else (s.shard or "--").replace("pub_", "")
        fps, ping = (sn["server_fps"], sn["ping"]) if sn else (None, None)
        if fps:       # how the server's doing (30 is as good as it gets); NAV has the whole shard
            first = [["SERVER", f"{fps:.0f} FPS", RED if fps < 10 else AMBER if fps < 20 else GREEN]]
            if si and self.page == "FLIGHT":      # which one you're on: "US East 110"
                first = [["SERVER", f"{si['short']} {si['server']}", TEXT], ["", *first[0][1:]]]
            if ping:
                first.append(["PING", f"{ping:.0f} ms", RED if ping > 250 else AMBER if ping > 150 else TEXT])
        else:
            first = [["SHARD", shard, TEXT]]
        return {"left": left, "parts": first + [["aUEC", f"{sn['uec']:,}" if sn and sn["uec"] else "--", TEXT],
                                                ["SESSION", sess, TEXT]]}

    def warnings(self):
        out = []
        sh = self.snap and self.snap["ship"]
        if sh:
            if self.damage.recent(time.time()):
                out.append((f"HULL HIT -{Damage.pct(self.damage.hit)}", RED))
            out += [(LIGHT_NAMES[k], RED) for k, st in sh["lights"].items() if st.startswith("MAJOR")]
            for k, nm in (("h2", "HYDROGEN"), ("qt", "QUANTUM FUEL")):
                if sh[k] is not None and sh[k] <= 0.2:
                    out.append((f"{nm} {'EMPTY' if sh[k] < 0.01 else 'LOW'}", RED if sh[k] <= 0.05 else AMBER))
            out += [(LIGHT_NAMES[k], AMBER) for k, st in sh["lights"].items() if st.startswith("MINOR")]
        elif self.snap:
            out = self.foot_warnings(self.snap)
        jobs = self.state.hauls.list()
        ship = self.hold()[1] if jobs else ""
        places = {d["to"]: 1 for h in jobs for d in h["drops"] if not d["done"] and not d["lost"]} | {at: 1 for h in jobs for d in h["drops"] if not d["lost"] for at in d["from"]}
        return out + [(f"NO LOADING DOCK AT {at.upper()}", AMBER) for at in places if hauls.no_dock(ship, at)][:1]

    @staticmethod
    def foot_warnings(sn):
        """What the visor would warn about on foot, worst first."""
        out = []
        hp, o2, food, water = sn["hp"], sn["o2"], sn["food"], sn["water"]
        if hp is not None and hp <= 0:
            out.append(("DOWNED", RED))
        elif hp is not None and hp < 0.3:
            out.append(("HEALTH LOW", RED))
        if o2 is not None and o2 < 0.25:
            out.append(("OXYGEN LOW", RED))
        bt = sn["temp"]
        if bt is not None and (bt < 34 or bt > 40):
            out.append(("TOO COLD" if bt < 34 else "OVERHEATING", RED))
        if (sn["rad"] or 0) > 0:
            out.append(("RADIATION", RED if sn["rad"] > 1 else AMBER))
        if food is not None and food < 0.25:
            out.append(("HUNGRY", AMBER))
        if water is not None and water < 0.25:
            out.append(("THIRSTY", AMBER))
        if bt is not None and 34 <= bt <= 40 and (bt < 35.5 or bt > 38):
            out.append(("COLD" if bt < 35.5 else "HOT", AMBER))
        if sn["drunk"]:
            out.append(("INTOXICATED", AMBER))
        return out

    # ---------- drawing ----------
    def t(self, x, y, text, font="m", fill=None, anchor="nw", width=None):
        """Text; text may be a list of runs [(text, font, colour)] drawn on one line."""
        self.out.append(["t", round(x), round(y), text if isinstance(text, list) else str(text), font, fill or TEXT,
                         anchor, round(width) if width else 0])

    def rect(self, x0, y0, x1, y1, fill="", outline="", width=1):
        self.out.append(["r", x0, y0, x1, y1, fill, outline, width])

    def line(self, pts, fill, width=1):
        self.out.append(["l", [round(p, 1) for p in pts], fill, width])

    def oval(self, x0, y0, x1, y1, fill="", outline=""):
        self.out.append(["o", x0, y0, x1, y1, fill, outline])

    def poly(self, pts, fill="", outline="", width=1, dash=None, smooth=False):
        self.out.append(["p", [round(p, 1) for p in pts], fill, outline, width, dash or 0])

    def panel(self, x, y, w, h, title=None, accent=None, right=None, right_col=None):
        self.out.append(["panel", x, y, w, h, title or "", accent or "", right or "", right_col or DIM])

    def chips(self, x, y, chips, anchor="nw"):
        """A row of chips [(text, colour, lit)] from x, y (anchor ne: ending at x)."""
        self.out.append(["chips", x, y, [[t, c, bool(lit)] for t, c, *lit in chips], anchor])

    def chip_w(self, text):
        return measure(text, "xsb") + 16

    def segbar(self, x, y, w, h, frac, color, n=24, gap=2):
        self.out.append(["seg", x, y, w, h, None if frac is None else max(0.0, min(1.0, frac)), color, n, gap])

    def bar_row(self, x, y, w, label, frac, color=None, text=None):
        color = color or level_col(frac)
        self.t(x, y, label, "xsb", DIM)
        self.t(x + w, y, text if text is not None else ("NO DATA" if frac is None else f"{frac * 100:.0f}%"),
               "xsb", color if frac is not None else DIM, anchor="ne")
        self.segbar(x, y + 16, w, 9, frac, color)

    def stat(self, x, y, label, value, color=None):
        self.t(x, y, label, "xsb", DIM)
        self.t(x, y + 14, value, "xl", color or TEXT)

    def status_tile(self, x, y, w, h, label, value, color):
        self.rect(x, y, x + w, y + h, PANEL2, EDGE)
        self.rect(x, y, x + 4, y + h, color)
        self.t(x + 14, y + 8, label, "xsb", DIM)
        self.t(x + 14, y + 24, value, "mb", color, width=w - 24)

    def arc_gauge(self, cx, cy, r, frac, color, width=12):
        self.out.append(["arc", cx, cy, r, max(0.0, min(1.0, frac or 0)), color, width])

    def hologram(self, m, size, x, y):
        """The ship's hologram centred on x, y, if the page can have it; False if there's none to show."""
        frames = m and self.ships and self.ships.frames(m, self.theme()[0], size)
        if not frames:
            return False
        n = len(frames)
        self.out.append(["img", x, y, size[0], size[1], f"/api/screen/holo?w={size[0]}&h={size[1]}"
                         f"&k={re.sub(r'[^A-Za-z0-9_]', '', m['id'] or m['name'])}{self.theme()[0][1:]}&n={n}&v=s{holo.STYLE_VERSION}",
                         n, holo.SWAY_SECONDS])
        return True

    def ship_glyph(self, cx, cy, sc, color, wire=False):
        """A plain fighter silhouette (top view), while there's no hologram."""
        body = [0, -40, 7, -18, 9, 4, 30, 16, 32, 24, 9, 22, 6, 34, -6, 34, -9, 22, -32, 24, -30, 16, -9, 4, -7, -18]
        pts = [cx + body[i] * sc if i % 2 == 0 else cy + body[i] * sc for i in range(len(body))]
        if not wire:
            self.poly(pts, PANEL2, color, 2)
            self.line([cx, cy - 30 * sc, cx, cy + 30 * sc], mix(BG, MK, 0.45))
            self.poly([cx - 4 * sc, cy - 20 * sc, cx + 4 * sc, cy - 20 * sc, cx, cy - 8 * sc], color)
            return
        pale = mix(TEXT, "white", 0.5)
        self.poly(pts, mix(PANEL2, MK, 0.12), mix(BG, MK, 0.6), 3)
        self.poly(pts, "", pale, 1)
        for seg in ((0, -36, 0, 32), (-9, 4, 9, 4), (-30, 18, -9, 12), (30, 18, 9, 12), (-7, -18, 7, -18),
                    (-6, 26, 6, 26), (-20, 14, -20, 22), (20, 14, 20, 22)):
            self.line([cx + seg[0] * sc, cy + seg[1] * sc, cx + seg[2] * sc, cy + seg[3] * sc], mix(BG, MK, 0.45))
        self.oval(cx - 5 * sc, cy - 26 * sc, cx + 5 * sc, cy - 12 * sc, mix(BG, MK, 0.25), pale)

    SIDES = ("FRONT", "BACK", "LEFT", "RIGHT")       # the order the game sends them in (CIG's SDK)
    # The game's own shield picture: thick curved slabs of glass standing round the ship, seen from behind and above.
    # Measured off the game's MFD, in parts of the distance from the ship to a slab
    SEEN = 0.568                    # how far above, in radians (33 degrees)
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
                col, fill = mix(TEXT, MK, 0.3), (0.05 + 0.17 * v) * side
            for i, f in enumerate(polys):
                self.poly(f, glass(col, fill if i < 2 else fill * 0.7), glass(col, min(1, fill * 1.3)), 1)

    def feed(self, x, y, w, rows, events, row_h=27):
        evs = list(events)[-rows:][::-1]
        if not evs:
            self.t(x, y + 4, "No events yet", "s", DIM)
        for i, (ts, kind, text) in enumerate(evs):
            col, lab = KIND.get(kind, (DIM, kind.upper()))
            yy = y + i * row_h
            self.t(x, yy, self.hhmm(ts), "s", DIM)
            self.rect(x + 50, yy + 3, x + 53, yy + 16, col)
            self.t(x + 62, yy + 2, lab, "xsb", col)
            self.t(x + 150, yy, text, "s", TEXT, width=w - 150)

    # ---------- FLIGHT ----------
    def page_flight(self):
        sn = self.snap
        if sn and sn["ship"]:
            return self.flight_ship(sn, sn["ship"])
        return self.flight_foot(sn)

    def flight_ship(self, sn, sh):
        """Speed and fuel on the left, your ship in the middle, what you can fire on the right, and a row of
        lamps for the systems. Coming in to land (gear down and low), the speed dial gives way to the height."""
        Y, blink, m = TOP, int(time.time() * 2) % 2 == 0, self.model()
        if self.landing(sh):
            self.flight_landing(10, Y, 250, 262, sh)
        else:
            self.flight_speed(10, Y, 250, 262, sh, m)

        self.panel(10, Y + 270, 250, 210, "FUEL")
        for i, (lab, frac, col) in enumerate((("HYDROGEN", sh["h2"], MK), ("QUANTUM FUEL", sh["qt"], PURPLE),
                                              ("BOOST", sh["boost"], AMBER if sh["boosting"] else MK))):
            low = lab != "BOOST" and frac is not None and frac <= 0.2
            self.bar_row(26, Y + 316 + i * 52, 218, lab, frac, RED if low else col)

        # ---- your ship ----
        self.panel(268, Y, 488, 480, "ACTIVE VEHICLE", right=self.mode_name(sn))
        if sh["mode"]:
            self.chips(282, Y + 40, [(sh["mode"] + (" SPOOLED" if sh["spooled"] else ""), MK)])
        chips = [c for c in (
            {"DEPLOYED": ("GEAR DOWN", AMBER), "DEPLOYING": ("GEAR ↓", AMBER), "RETRACTING": ("GEAR ↑", AMBER)}.get(sh["gear"]),
            ("LIGHTS", AMBER) if sh["lights_on"] else None, ("LANDED", GREEN) if sh["landed"] else None) if c]
        self.chips(744, Y + 40, chips, anchor="ne")
        cx, cy = 512, Y + 202
        if not sh["shields_off"]:         # off (NAV mode): no arcs at all
            self.shield_panels(cx, cy, sh["shields"], rx=206, ry=172, blink=blink)
        if not self.hologram(m, (310, 212), cx, cy + 10):
            self.ship_glyph(cx, cy + 10, 1.85, MK, wire=True)
        if m:
            model, maker = m["name"], m["maker"]
            spec = " · ".join(x for x in (m["focus"], f"{m['length']:g} m" if m["length"] else "") if x)
        else:
            name, _ = sclog.pretty_class(sh["class"] or sh["name"])
            maker, _, model = name.partition(" ")
            spec = ""
        mine = self.own_name(sh["class"] or sh["name"])
        under = f"{maker} {model}" if mine else (sh["maker"] or maker)
        self.t(cx, Y + 360, (mine or model or maker).upper(), "l", TEXT, anchor="center", width=450)
        self.t(cx, Y + 384, under.upper() + (f" · {spec.upper()}" if spec else ""), "xsb", MK,
               anchor="center", width=450)
        off = sh["shields"] is None or sh["shields_off"]
        for x, lab, frac, none in ((284, "SHIELDS", None if off else sh["shield_level"], "OFF" if sh["shields_off"] else "NO DATA"),
                                   (520, "HULL", sh["hull"], "NO DATA")):
            col = DIM if frac is None else level_col(frac)
            self.t(x, Y + 414, lab, "sb", DIM)
            if lab == "HULL" and self.damage.recent(time.time()):       # just lost some: by how much
                self.t(x + 52, Y + 414, "-" + Damage.pct(self.damage.hit), "sb", RED)
            self.t(x + 220, Y + (414 if frac is None else 408), none if frac is None else Damage.left(frac) if lab == "HULL" else f"{frac * 100:.0f}%", "sb" if frac is None else "l", col, anchor="ne")
            self.segbar(x, Y + 442, 220, 18, frac, col)

        # ---- weapons, the same gun once ----
        X = 764
        self.panel(X, Y, 250, 300, "WEAPONS", accent=RED, right=sh["preset"] or None)
        groups = {}
        for nm, pw, ready in sh["weapons"]:
            groups.setdefault(guns.name(nm), []).append((pw, ready))
        if not groups:
            self.t(X + 18, Y + 46, "No weapon data", "m", DIM)
        rows = list(groups.items())
        for i, (nm, each) in enumerate(rows[:5]):
            n, ready, on = len(each), sum(r for _, r in each), sum(p for p, _ in each)
            col = GREEN if ready == n else AMBER if on else FAINT
            y0 = Y + 38 + i * 50
            self.rect(X + 12, y0, X + 238, y0 + 44, PANEL2, EDGE)
            self.rect(X + 12, y0, X + 16, y0 + 44, col)
            self.t(X + 24, y0 + 4, (f"{n}x " if n > 1 else "") + nm, "s", TEXT, width=208)
            self.t(X + 24, y0 + 25, "READY" if ready == n else f"{ready} OF {n} READY" if ready else "POWERED" if on else "OFF", "xsb", col)
        if len(rows) > 5:
            self.t(X + 238, Y + 286, f"+{len(rows) - 5} more", "xxs", DIM, anchor="ne")

        self.panel(X, Y + 308, 250, 172, "COUNTERMEASURES")
        cm = sh["cm"] or {}
        if not cm:
            self.t(X + 18, Y + 354, "No data", "m", DIM)
        for i, (k, v) in enumerate(list(cm.items())[:2]):
            x0 = X + 12 + i * 115
            self.rect(x0, Y + 346, x0 + 111, Y + 468, mix(PANEL2, RED, 0.28) if not v else PANEL2, RED if not v else EDGE, 1 if v else 2)
            self.t(x0 + 55, Y + 396, v, "xxl", TEXT if v else RED, anchor="center")
            self.t(x0 + 55, Y + 450, k if v else f"NO {k}", "sb", DIM if v else "white", anchor="center")

        self.flight_systems(10, Y + 488, sh, blink)

    @staticmethod
    def mode_name(sn):
        """What you're doing, as the game has it (5.0): COMBAT, QUANTUM, MINING..."""
        op = (sn.get("operator") or "").replace("_NAVIGATION", "")
        return None if op in ("", "UNSPECIFIED", "INACTIVE") else op.replace("_", " ")

    @staticmethod
    def landing(sh):
        """Coming in to land, or just off the ground: gear down and under 500 m."""
        return sh["gear"] in ("DEPLOYED", "DEPLOYING") and not sh["landed"] and sh["ralt"] is not None and sh["ralt"] < 500

    def flight_speed(self, x, y, w, h, sh, m):
        self.panel(x, y, w, h, "VELOCITY")
        sp = sh["speed"]
        scm, boost, vmax = (m["scm"], m["boost"], m["max"]) if m else (None, None, None)
        if scm and boost and sp <= boost * 1.05:
            top = boost                   # the gauge reads to this ship's boosted SCM speed
        elif vmax and sp <= vmax * 1.05:
            top = vmax
        else:
            top = 300 if sp <= 300 else 1500 if sp <= 1500 else math.ceil(sp / 1000) * 1000
        gx, gy = x + w / 2, y + 134
        self.arc_gauge(gx, gy, 80, sp / top, AMBER if sh["boosting"] or (scm and sp > scm * 1.02) else MK)
        if scm and scm < top:             # SCM speed mark
            a = math.radians(225 - 270 * scm / top)
            self.line([gx + 70 * math.cos(a), gy - 70 * math.sin(a), gx + 96 * math.cos(a), gy - 96 * math.sin(a)], AMBER, 3)
        self.t(gx, gy - 6, f"{sp:,.0f}", "xxl" if sp < 999.5 else "xl", TEXT, anchor="center")
        self.t(gx, gy + 32, "m/s", "s", DIM, anchor="center")
        self.t(gx, gy + 72, f"SCM {scm:,.0f} · BST {boost:,.0f} · MAX {vmax:,.0f}" if scm and boost and vmax
               else f"0 – {top:,.0f} m/s", "xs", DIM, anchor="center")
        self.chips(x + 14, y + 230, [(lab, GREEN if on else FAINT) for lab, on in
                                     (("COUPLED", sh["coupled"]), ("LIMITER", sh["limiter"]), ("G-SAFE", sh["gsafe"]))])

    def sink_level(self, down, alt, now=None):
        """How bad the sink rate is: 0 good, 1 ease off, 2 too fast. A warning comes on at once and stays for
        SINK_HOLD seconds after the last time it was called for, so it doesn't flicker."""
        now = time.monotonic() if now is None else now
        level = 2 if down > 10 and alt < 100 else 1 if down > 5 else 0
        for lv in range(1, level + 1):
            self._sink[lv] = now
        return max((lv for lv, t in self._sink.items() if now - t <= self.SINK_HOLD), default=0)

    def flight_landing(self, x, y, w, h, sh):
        """Height over the ground and how fast it's changing: amber over 5 m/s down, red over 10 when low."""
        self.panel(x, y, w, h, "LANDING", accent=AMBER, right="GEAR DOWN" if sh["gear"] == "DEPLOYED" else "GEAR ↓", right_col=AMBER)
        alt, v = sh["ralt"], sh["vsi"]
        down = max(0.0, -v)
        col = (GREEN, AMBER, RED)[self.sink_level(down, alt)]
        self.t(x + 16, y + 40, "HEIGHT", "xsb", DIM)
        self.t(x + w / 2 - 14, y + 92, f"{alt:,.1f}" if alt < 10 else f"{alt:,.0f}", "xxl", TEXT, anchor="center")
        self.t(x + w / 2 - 14, y + 132, "m above ground", "s", DIM, anchor="center")
        for label, value, x0, c in ((("SINKING" if v < -0.1 else "CLIMBING" if v > 0.1 else "LEVEL"), f"{abs(v):.1f}", x + 16, col),
                                    ("SPEED", f"{sh['speed']:,.0f}", x + 122, TEXT)):
            self.t(x0, y + 168, label, "xsb", DIM)
            self.t(x0, y + 184, [(value, "l", c), (" m/s", "xs", DIM)], "l", c)
        top, low = y + 46, y + 244              # the height as a column, the last 100 m
        self.rect(x + w - 24, top, x + w - 12, low, TRACK)
        self.rect(x + w - 24, low - (low - top) * min(alt / 100, 1), x + w - 12, low, col)
        self.t(x + 16, y + 226, "TOO FAST" if col == RED else "EASE OFF" if col == AMBER else "GOOD", "sb", col)

    def flight_systems(self, x, y, sh, blink):
        """Power and warning light together, one lamp per system: green when it's switched on, dark when it's off,
        blue for a warning light with nothing to warn about, amber or red for trouble."""
        self.panel(x, y, 1004, 62)
        pw = sh["power"] or {}
        for i, (light, power, nm) in enumerate((
                ("pwr", "powerplants", "POWER"), ("wpn", "weapons", "WEAPONS"), ("thr", "engines", "THRUST"),
                ("shld", "shield_generators", "SHIELDS"), ("cool", "coolers", "COOLING"), ("radr", "sensors", "RADAR"),
                ("qdrv", None, "QUANTUM"), (None, "life_support", "LIFE SUPP."), (None, "gravity_generators", "GRAVITY"),
                ("prox", None, "PROXIMITY"), ("hit", None, "HIT"), ("misl", None, "MISSILE"))):
            st = sh["lights"].get(light, "UNSPECIFIED") if light else "UNSPECIFIED"
            if st.startswith(("MINOR", "MAJOR")):
                col, val = light_col(st, blink), st.split("_")[0]
            elif power and not pw.get(power):
                col, val = FAINT, "OFF"
            elif power or st == "NOMINAL":
                col, val = (GREEN, "ON") if power else (MK, "OK")
            else:
                col, val = FAINT, "OFF" if st == "OFF" else "--"
            on, bad = col != FAINT, col not in (FAINT, MK, GREEN)
            x0, y0, w = x + 12 + i * 82, y + 8, 78
            self.rect(x0, y0, x0 + w, y0 + 46, mix(PANEL2, col, 0.28 if bad else 0.2 if col == GREEN else 0.07) if on else BG,
                      col if bad else mix(BG, col, 0.7 if col == GREEN else 0.35) if on else EDGE, 2 if bad else 1)
            self.rect(x0 + 6, y0 + 5, x0 + w - 6, y0 + 8, col if bad or col == GREEN else mix(BG, col, 0.6) if on else TRACK)
            self.t(x0 + w / 2, y0 + 20, nm, "xsb", "white" if bad or col == GREEN else mix(BG, TEXT, 0.8) if on else FAINT, anchor="center")
            self.t(x0 + w / 2, y0 + 35, val, "xxs", col if bad or col == GREEN else mix(BG, col, 0.75) if on else FAINT, anchor="center")

    def flight_foot(self, sn):
        s, Y = self.state, TOP
        if not sn:
            self.panel(10, Y, 1004, TALL, "TELEMETRY", accent=AMBER)
            game_on = self.tail.ok and s.last_ts and time.time() - s.last_ts < 120
            st = self.tlm_status()
            msg = "Waiting for the game's telemetry" if st == "WAITING" else \
                  "The game isn't sending telemetry" if game_on else "No telemetry: start Star Citizen"
            self.t(512, Y + 200, msg, "l", DIM, anchor="center")
            self.t(512, Y + 240, "Navigation, missions and combat still work from Game.log", "s", FAINT, anchor="center")
            if st != "WAITING" and game_on:
                self.t(512, Y + 280, "Telemetry needs Star Citizen 5.0, with Game Telemetry on in the game's settings",
                       "s", FAINT, anchor="center")
            return
        # laid out like the mobiGlas home screen: contracts, stats and law on the left,
        # where you are and the environment in the middle, health on the right
        loco = {"ON_FOOT": "ON FOOT", "EVA": "EVA", "SEATED": "SEATED"}.get(sn["loco"], "ON FOOT")

        # ---- left: contracts, stats, law ----
        c = sn["contract"]
        left, col = self.contract_left(c) if c else (None, None)
        self.panel(10, Y, 290, 166, "CONTRACTS", accent=GREEN, right=left or (f"{len(s.contracts)} ACTIVE" if s.contracts else None), right_col=col)
        if c:
            self.t(26, Y + 40, c["giver"].upper() or "TRACKED CONTRACT", "xsb", GREEN, width=260)
            self.t(26, Y + 56, c["title"], "sb", TEXT, width=260)
            self.t(26, Y + 84, c["objective"], "s", MK, width=260)
            if c["total"]:
                frac, text = self.contract_bar(c)
                self.bar_row(26, Y + 120, 258, "DELIVERED" if text.endswith("SCU") else "OBJECTIVES", frac, GREEN, text)
        elif s.objective:
            self.t(26, Y + 42, "TRACKED OBJECTIVE", "xsb", GREEN)
            self.t(26, Y + 60, s.objective, "s", TEXT, width=260)
        elif s.contracts:
            for i, title in enumerate(list(s.contracts.values())[-3:]):
                self.rect(26, Y + 50 + i * 30, 30, Y + 64 + i * 30, GREEN)
                self.t(38, Y + 47 + i * 30, title, "s", TEXT, width=250)
        else:
            self.t(155, Y + 86, "NO MISSION TRACKED", "sb", TEXT, anchor="center")
            self.t(155, Y + 108, "Accept one in the Contract Manager", "xs", MK, anchor="center")

        st = self.game_stats()      # deaths, crimes, money for this patch (the game companion)
        YS = Y + 174
        self.panel(10, YS, 290, 212, "STATS", accent=GOLD,
                   right="TEST SERVER" if st and st.get("test") else f"{st['version']} PATCH" if st and st.get("version") else "THIS SESSION")
        bal = sn["uec"] or (st or {}).get("balance")
        self.t(26, YS + 34, "BALANCE", "xsb", DIM)
        self.t(26, YS + 48, f"{bal:,}" if bal else "--", "l", GOLD if bal else DIM)
        if bal:
            self.t(282, YS + 64, "aUEC", "xs", DIM, anchor="ne")
        inc = st and st.get("income")
        sub = f"(+{fmt_auec(st['session_income'])})" if st and 0 < (st.get("session_income") or 0) < (inc or 0) else \
              f"{fmt_auec(st['rate'])}/h" if st and st.get("rate") else ""
        boxes = [("DEATHS", st["deaths"] if st else "--", RED if st and st.get("deaths") else TEXT, ""),
                 ("CRIMES", st["crimes"] if st else len(s.crimes), AMBER if (st["crimes"] if st else s.crimes) else TEXT, ""),
                 ("INCOME", fmt_auec(inc) if inc else "--", GOLD if inc else DIM, sub),
                 ("SPENT", fmt_auec(st["spent"]) if st and st.get("spent") else "--", TEXT if st and st.get("spent") else DIM, "")]
        for i, (lab, val, col, sub) in enumerate(boxes):
            x0, y0 = 22 + (i % 2) * 136, YS + 92 + (i // 2) * 58
            self.rect(x0, y0, x0 + 130, y0 + 52, PANEL2, EDGE)
            self.t(x0 + 10, y0 + 5, lab, "xxs", DIM)
            self.t(x0 + 10, y0 + 23, str(val), "m", col, width=112)
            if sub:
                self.t(x0 + 122, y0 + 6, sub, "xxs", DIM, anchor="ne")

        YL = Y + 394
        self.panel(10, YL, 290, 156, "LAW", accent=RED,
                   right=f"{len(s.crimes)} CRIME{'S' if len(s.crimes) > 1 else ''}" if s.crimes else None, right_col=RED)
        j = s.jurisdiction or "Unknown"
        jc = RED if j == "Ungoverned" else MK if s.jurisdiction else DIM
        # your CrimeStat from the telemetry (5.0), else how often Game.log saw it go up
        cs = sn["crimestat"]
        n, what = (s.crimestat_ups, "CRIMESTAT UPS") if cs is None else (cs, "CRIMESTAT")
        for i, (top, val, col) in enumerate(((j.upper(), "JURISDICTION", jc), (f"{n:g}", what, RED if n else GREEN))):
            x0 = 22 + i * 136
            self.rect(x0, YL + 38, x0 + 130, YL + 144, PANEL2, EDGE)
            if i == 0 and measure(top, "sb") > 120 and " " in top:   # long names on two lines
                l1, l2 = top.split(" ", 1)
                self.t(x0 + 65, YL + 66, l1, "sb", col, anchor="center", width=120)
                self.t(x0 + 65, YL + 86, l2, "sb", col, anchor="center", width=120)
            else:
                self.t(x0 + 65, YL + 76, top, "m" if i else "sb", col, anchor="center", width=120)
            self.t(x0 + 65, YL + 120, val, "xxs", DIM, anchor="center")

        # ---- middle: where you are, environment ----
        m = self.model()
        last = m["maker"] + " " + m["name"] if m else s.ship or "None yet"
        place, system = self.where()
        self.panel(308, Y, 390, 326, "WHERE YOU ARE", right=(system or "").upper())
        font = next((f for f in ("xl", "l", "mb") if measure(place or "", f) <= 354), "mb")
        self.t(326, Y + {"xl": 42, "l": 48, "mb": 52}[font], place or "Unknown", font, TEXT if place else DIM, width=356)
        self.t(326, Y + 90, self.trail(sn), "s", DIM, width=356)
        arm = s.armistice if sn["armistice"] is None else sn["armistice"]
        a = {True: ("ARMISTICE: NO WEAPONS", GREEN), False: ("WEAPONS FREE", RED), None: ("UNKNOWN", DIM)}[arm]
        self.status_tile(322, Y + 120, 362, 60, "COMBAT", a[0], a[1])
        made, rate = (st or {}).get("session_income"), (st or {}).get("rate")
        for i, (lab, val) in enumerate((("MADE THIS SESSION", made), ("PER HOUR", rate))):
            x0 = 322 + i * 184
            self.rect(x0, Y + 190, x0 + 178, Y + 262, PANEL2, EDGE)
            self.t(x0 + 12, Y + 198, lab, "xsb", DIM)
            self.t(x0 + 12, Y + 220, fmt_auec(val) if val else "--", "l", GOLD if val else DIM)
        self.t(326, Y + 276, "LAST SHIP", "xsb", DIM)
        self.t(326, Y + 292, last, "s", TEXT if m or s.ship else DIM, width=356)

        YE = Y + 334
        self.panel(308, YE, 390, 216, "ENVIRONMENT", right="BREATHABLE" if sn["breathable"] else "NO AIR",
                   right_col=GREEN if sn["breathable"] else AMBER)
        et, pr, gr, rad = sn["ext_temp"], sn["pressure"], sn["grav"], sn["rad"] or 0
        env = [("GRAVITY", f"{gr:.2f} G" if gr is not None else "--", min((gr or 0) / 2, 1), TEXT if (gr or 0) < 1.6 else AMBER),
               ("AIR", "SAFE" if sn["breathable"] else "UNSAFE", 1.0, GREEN if sn["breathable"] else AMBER),
               ("PRESSURE", f"{pr * 1013:,.0f} hPa" if pr is not None else "--", min((pr or 0) / 2, 1), TEXT),
               ("OUTSIDE", f"{et:.0f}°C" if et is not None else "--", min(max(((et or 0) + 60) / 160, 0), 1),
                TEXT if et is None else RED if et < -40 or et > 60 else AMBER if et < 0 or et > 40 else TEXT),
               ("RADIATION", f"{rad:.1f} R/s" if rad else "0 R/s", min(rad / 2, 1), RED if rad > 1 else AMBER if rad else TEXT)]
        for i, (lab, val, frac, col) in enumerate(env):
            cx = 347 + i * 78
            self.arc_gauge(cx, YE + 92, 26, frac, col if col != TEXT else MK, width=6)
            self.t(cx, YE + 92, lab[:3] if lab != "RADIATION" else "RAD", "xsb", DIM, anchor="center")
            self.t(cx, YE + 146, val, "xsb", col, anchor="center")
            self.t(cx, YE + 172, lab, "xxs", FAINT, anchor="center")

        # ---- right: health ----
        warn = self.foot_warnings(sn)
        self.panel(706, Y, 308, TALL, "HEALTH", accent=RED if any(c_ == RED for _, c_ in warn) else MK,
                   right=warn[0][0] if warn else loco, right_col=warn[0][1] if warn else MK)
        hpf = sn["hp"]
        self.t(724, Y + 40, "HEALTH", "xsb", DIM)
        hc = RED if hpf is not None and hpf <= 0 else level_col(hpf)
        self.t(724, Y + 50, f"{hpf * 100:.0f}" if hpf is not None else "--", "huge", hc)
        self.segbar(724, Y + 142, 272, 12, hpf, hc, n=24)
        hr, bt, dr = sn["heart"] or 0, sn["temp"], sn["drunk"] or 0
        vit = [("BODY TEMP", f"{bt:.1f}°C" if bt is not None else "--", min(max(((bt or 37) - 30) / 14, 0), 1),
                TEXT if bt is None else RED if bt < 34 or bt > 40 else AMBER if bt < 35.5 or bt > 38 else GREEN),
               ("HEART RATE", f"{hr:.0f} bpm", min(hr / 200, 1), RED if hr > 140 else AMBER if hr > 110 else GREEN),
               ("OXYGEN", f"{sn['o2'] * 100:.0f}%" if sn["o2"] is not None else "--", sn["o2"], MK if (sn["o2"] or 0) > 0.3 else RED),
               ("INTOXICATION", f"LEVEL {dr}" if dr else "NONE", min(dr / 5, 1), AMBER if dr else GREEN),
               ("FOOD", f"{sn['food'] * 100:.0f}%" if sn["food"] is not None else "--", sn["food"], level_col(sn["food"])),
               ("WATER", f"{sn['water'] * 100:.0f}%" if sn["water"] is not None else "--", sn["water"], level_col(sn["water"]))]
        for i, (lab, val, frac, col) in enumerate(vit):
            x0, y0 = 718 + (i % 2) * 145, Y + 172 + (i // 2) * 124
            self.rect(x0, y0, x0 + 139, y0 + 116, PANEL2, EDGE)
            self.t(x0 + 70, y0 + 12, lab, "xxs", DIM, anchor="center")
            self.arc_gauge(x0 + 70, y0 + 58, 22, frac or 0, col, width=6)
            self.t(x0 + 70, y0 + 101, val, "sb", col if frac is not None else DIM, anchor="center", width=130)

    # ---------- NAV ----------
    def page_nav(self):
        s, Y = self.state, TOP
        self.panel(10, Y, 330, 272, "LOCATION", right=(self.where()[1] or "").upper())
        place, system = self.where()
        font = next((f for f in ("xl", "l", "mb") if measure(place or "", f) <= 296), "mb")
        self.t(28, Y + {"xl": 46, "l": 52, "mb": 56}[font], place or "Unknown", font, TEXT, width=300)
        self.t(28, Y + 94, f"{system or '--'} system", "s", DIM)
        self.t(28, Y + 148, "SHARD", "xsb", DIM)
        self.t(28, Y + 164, s.shard or "--", "s", TEXT, width=300)
        si = sclog.shard_info(s.shard)
        if si:      # region and server, decoded from the id; the game gives no player counts
            self.t(322, Y + 148, f"{si['region'].upper()} {si['zone']} · SERVER {si['server']}"
                   + (f" · JOINED {self.ago(s.shard_time).upper()}" if s.shard_time else ""), "xsb", MK, anchor="ne")
        self.t(28, Y + 206, "SHIP", "xsb", DIM)
        self.t(28, Y + 222, s.ship or "--", "s", TEXT, width=300)
        ship = self.snap and self.snap["ship"]
        q, j = ship and ship["quantum"], self.jump
        if j and j["state"] == "ARRIVED" and s.qt_state == "PLOTTED" and (s.qt_time or 0) > j["time"]:
            j = None               # a route plotted since then, from Game.log
        n = max(s.qt_jumps, self.jumps)
        self.panel(348, Y, 330, 272, "QUANTUM", accent=PURPLE, right=f"{n} JUMP{'' if n == 1 else 'S'}")
        dest = j["dest"] if j else s.qt_dest or ("Route plotted" if s.qt_state == "PLOTTED" else None)
        font = next((f for f in ("xl", "l", "mb") if measure(dest or "", f) <= 296), "mb")
        self.t(366, Y + {"xl": 40, "l": 46, "mb": 50}[font], dest or "No route", font if dest else "xl", TEXT if dest else DIM, width=300)
        state, when = (j["state"], j["time"]) if j else (s.qt_state, s.qt_time)
        if state:
            self.chips(366, Y + 92, [(state, GREEN if state == "ARRIVED" else PURPLE, state == "TRAVELING")])
            if state != "TRAVELING":
                self.t(660, Y + 95, self.ago(when), "xs", DIM, anchor="ne")
        if j and q and j["state"] == "TRAVELING":
            self.t(366, Y + 124, "DISTANCE", "xsb", DIM)
            self.t(366, Y + 138, fmt_dist(q["dist"]), "l", TEXT)
            self.t(660, Y + 124, "ARRIVAL IN", "xsb", DIM, anchor="ne")
            eta = max(0, math.ceil(q["eta"]))
            self.t(660, Y + 138, f"{eta // 60}:{eta % 60:02d}", "l", PURPLE, anchor="ne")
            self.segbar(366, Y + 180, 294, 12, 1 - q["dist"] / j["start"] if j["start"] else None, PURPLE)
        elif q and q["state"] == "COOLDOWN" or (q and ship["mode"].startswith("NAV") and q["spool"] < 1 and q["state"] == "IDLE"):
            self.bar_row(366, Y + 160, 294, "COOLING DOWN" if q["state"] == "COOLDOWN" else "SPOOLING", q["spool"], PURPLE)
        elif q and q["state"] in ("IDLE", "ALIGNING") and q["calib"] > 0:      # lined up with where you're going
            ready = q["calib"] >= 0.995
            self.bar_row(366, Y + 160, 294, "CALIBRATED" if ready else "CALIBRATING", q["calib"], GREEN if ready else PURPLE)
        self.bar_row(366, Y + 218, 294, "QUANTUM FUEL", ship and ship["qt"],
                     RED if ship and ship["qt"] is not None and ship["qt"] <= 0.2 else PURPLE)
        self.panel(686, Y, 328, 272, "ZONE STATUS", accent=AMBER)
        a = {True: ("ARMISTICE", GREEN), False: ("WEAPONS FREE", RED), None: ("UNKNOWN", DIM)}[s.armistice]
        m = {True: ("COMMS ONLINE", GREEN), False: ("NO COMMS ARRAY", AMBER), None: ("UNKNOWN", DIM)}[s.monitored]
        j = s.jurisdiction or "Unknown"
        self.status_tile(700, Y + 40, 300, 66, "COMBAT", a[0], a[1])
        self.status_tile(700, Y + 116, 300, 66, "MONITORED SPACE", m[0], m[1])
        self.status_tile(700, Y + 192, 300, 66, "JURISDICTION", j.upper(), RED if j == "Ungoverned" else MK if s.jurisdiction else DIM)
        Y2 = Y + 280
        run, note = self.cargo_now()
        wide = 1004 if not run and not note else 490
        self.panel(10, Y2, wide, 270, "RECENT EVENTS")
        self.feed(28, Y2 + 42, wide - 34, 8, s.events)
        if wide < 1004:
            self.cargo_panel(508, Y2, 506, 270, run, note)

    def cargo_now(self):
        """(the cargo run you're flying, what the CARGO ROUTE key just said), None for either."""
        note = self.run_note
        return cargo_run.current(), note if note and time.time() - note[0] < 25 else None

    def cargo_panel(self, x, y, w, h, r, note):
        """The cargo run you're flying: what, and both stops with the next one lit. h: 210 or more."""
        room = min(h, 270) - 210        # spread out where there's space
        self.panel(x, y, w, h, "CARGO RUN", accent=GREEN, right=f"PROFIT {fmt_auec(r['profit'])}" if r else None)
        if r:
            self.t(x + 18, y + 36 + room // 10, f"{r['scu']:,} SCU {r['commodity']}", "l", TEXT, width=w - 36)
            for i, (stop, word) in enumerate((("buy", "BUY AT"), ("sell", "SELL AT"))):
                yy, on = y + 74 + room // 5 + i * (54 + room // 7), r["next"] == stop
                self.rect(x + 14, yy, x + w - 14, yy + 50, PANEL2)
                self.rect(x + 14, yy, x + 18, yy + 50, GREEN if on else FAINT)
                self.t(x + 30, yy + 5, word, "xsb", GREEN if on else DIM)
                self.t(x + 30, yy + 21, r[stop], "mb", TEXT if on else DIM, width=w - 130)
                if on:
                    self.chips(x + w - 24, yy + 14, [("NEXT", GREEN, True)], anchor="ne")
        ask = "Press CARGO ROUTE to set the course" if extras.on() else "Set the course on the star map"
        text, col = (ask, DIM) if not note else (note[2], MK if note[1] else AMBER)
        self.t(x + 18, y + 184 + room * 2 // 3, text, "s", col, width=w - 36)

    # ---------- MISSIONS ----------
    @staticmethod
    def contract_bar(c):
        """(how far, its text) for the tracked contract's bar: the SCU delivered when its only objective counts them
        ("Deliver 45/91 SCU of Silicon to..."), else the objectives done."""
        m = c["total"] == 1 and not c["done"] and re.search(r"(\d[\d,]*)\s*/\s*(\d[\d,]*)\s*SCU\b", c["objective"])
        if m:
            got, want = (int(x.replace(",", "")) for x in m.groups())
            if want:
                return min(got / want, 1), f"{got:,} OF {want:,} SCU"
        return c["done"] / c["total"], f"{c['done']} OF {c['total']}"

    @staticmethod
    def contract_left(c):
        """(text, colour) for the time left on the tracked contract, or (None, None) with no limit."""
        if c["left"] is None:
            return None, None
        m = int(c["left"] // 60)
        text = "TIME'S UP" if c["left"] <= 0 else f"{m // 60}H {m % 60:02d}M LEFT" if m >= 60 else f"{m} MIN LEFT" if m else "UNDER 1 MIN LEFT"
        return text, RED if m < 5 else AMBER if m < 15 else TEXT

    def page_missions(self):
        s, Y = self.state, TOP
        c, top = self.snap and self.snap["contract"], 112
        if c:       # the one you're tracking, from the telemetry (5.0)
            top = 150
            left, col = self.contract_left(c)
            self.panel(10, Y, 1004, top, "TRACKED CONTRACT", right=left, right_col=col)
            text = c["objective"] or c["title"]
            font = next((f for f in ("xl", "l") if measure(text, f) <= 960), "mb")
            self.t(28, Y + {"xl": 40, "l": 46, "mb": 50}[font], text, font, TEXT, width=960)
            self.t(28, Y + 86, " · ".join(x for x in (c["title"] if c["objective"] else "", c["giver"]) if x), "s", DIM, width=960)
            if c["total"]:
                frac, text = self.contract_bar(c)
                self.bar_row(28, Y + 114, 968, "DELIVERED" if text.endswith("SCU") else "OBJECTIVES", frac, GREEN, text + ("" if text.endswith("SCU") else " DONE"))
        else:
            self.panel(10, Y, 1004, top, "CURRENT OBJECTIVE", right=("SET " + self.ago(s.objective_time).upper()) if s.objective else None)
            self.t(28, Y + 46, s.objective or "No active objective", "xl", TEXT if s.objective else DIM, width=960)
        Y2 = Y + top + 8
        self.panel(10, Y2, 664, 174, "ACTIVE CONTRACTS", accent=GREEN, right=f"{len(s.contracts)} ACTIVE")
        cons = list(s.contracts.values())[-5:]
        if not cons:
            self.t(28, Y2 + 46, "No active contracts", "m", DIM)
        for i, title in enumerate(cons):
            self.rect(28, Y2 + 47 + i * 24, 34, Y2 + 53 + i * 24, GREEN)
            self.t(44, Y2 + 38 + i * 24, title, "m", TEXT, width=610)
        self.panel(682, Y2, 332, 174, "THIS SESSION", accent=GREEN)
        self.stat(700, Y2 + 42, "COMPLETED", s.contracts_done, GREEN if s.contracts_done else TEXT)
        self.stat(800, Y2 + 42, "FAILED", s.contracts_failed, AMBER if s.contracts_failed else TEXT)
        self.stat(900, Y2 + 42, "OBJECTIVES", s.objectives_done, MK if s.objectives_done else TEXT)
        Y3 = Y2 + 182
        run, note = self.cargo_now()
        wide = 1004 if not run and not note else 490
        if wide < 1004:
            self.cargo_panel(10, Y3, 506, 360 - top, run, note)
        self.panel(1014 - wide, Y3, wide, 360 - top, "MISSION LOG")
        self.feed(1032 - wide, Y3 + 42, wide - 34, 6 if c else 7, [e for e in s.events if e[1] in ("mission", "fail", "obj")])

    # ---------- HAULING ----------
    def hold(self):
        """(the SCU the ship you're in, or were last in, can carry, its name); (0, "") if it isn't known."""
        sh = self.snap and self.snap["ship"]
        cls = (sh and sh["class"]) or self.state.ship_class
        vehicles = (self.read_json(FLEET_SHIPS) or {}).get("data") or {}
        v = vehicles.get(game_live.match_class(cls, vehicles)) if cls else None
        return (int(v.get("scu") or 0), v["short"]) if v else (0, "")

    def page_hauling(self):
        s, Y = self.state, TOP
        jobs = s.hauls.list()
        room, ship = self.hold()
        (on, on_more), (load, load_more) = hauls.aboard(jobs), hauls.to_load(jobs)
        scus = lambda n, more: (f"{n:,}+" if n else "?") if more else f"{n:,}"      # noqa: E731
        self.panel(10, Y, 1004, 112, "HAULING", accent=GREEN, right=f"{ship} · {room:,} SCU".upper() if room else None)
        self.stat(28, Y + 42, "CONTRACTS", len(jobs), GREEN if jobs else TEXT)
        self.stat(140, Y + 42, "TO LOAD", scus(load, load_more), AMBER if load or load_more else TEXT)
        self.stat(262, Y + 42, "ABOARD", scus(on, on_more), MK if on or on_more else TEXT)
        self.stat(384, Y + 42, "DELIVERED", s.hauls.done, GREEN if s.hauls.done else TEXT)
        self.stat(500, Y + 42, "EARNED aUEC", f"{s.hauls.earned:,}", GREEN if s.hauls.earned else TEXT)
        if room:        # what the contracts take up once everything's loaded
            full = (on + load) / room
            self.bar_row(700, Y + 50, 296, "HOLD WITH ALL LOADED", full, RED if full > 1 else GREEN,
                         f"{on + load - room:,} SCU TOO MUCH" if full > 1 else f"{scus(on + load, on_more or load_more)} OF {room:,}")
        Y2, tall = Y + 120, TALL - 120
        todo = hauls.stops(jobs, self.where()[0])
        self.panel(10, Y2, 590, tall, "STOPS IN ORDER", accent=GREEN, right=f"{len(todo)} TO GO" if todo else None)
        gone = any(d["lost"] for h in jobs for d in h["drops"])
        if not todo:
            self.t(28, Y2 + 46, "Cargo lost with the ship" if gone else "No hauling contracts", "m", RED if gone else DIM)
            self.t(28, Y2 + 74, "Abandon the contract, or take another" if gone else "Accept one and its stops show here", "s", FAINT)
        rows, place = 6 if len(todo) <= 6 else 5, self.where()[0]
        for i, st in enumerate(todo[:rows]):        # the one to do now is big and bright, the later ones are dim
            y, high = (Y2 + 38, 84) if i == 0 else (Y2 + 69 + i * 59, 54)
            col = DIM if i else MK if st["here"] else AMBER
            self.rect(24, y, 586, y + high, PANEL2)
            self.rect(24, y, 28, y + high, col)
            chips = [("NO LOADING DOCK", RED, True)] if hauls.no_dock(ship, st["place"]) else []
            if st["contracts"] > 1:
                chips.append((f"{st['contracts']} CONTRACTS", DIM if i else AMBER, False))
            room_left = 500 - sum(self.chip_w(c[0]) + 8 for c in chips)
            name = st["place"] or "See the contract"
            if i == 0:
                self.t(40, y + 24, "1", "l", col)
                self.t(64, y + 7, hauls.now(todo, place), "xsb", col, width=room_left)
                self.t(64, y + 22, name, "l", TEXT, width=510)
            else:
                self.t(40, y + 5, str(i + 1), "mb", col)
                self.t(64, y + 5, name, "mb", DIM, width=room_left)
            if chips:
                self.chips(576, y + 6, chips, anchor="ne")
            runs = []
            for what, word, wc in (("drop", "DROP", GREEN), ("load", "LOAD", AMBER)):
                if st[what]:
                    runs += [("  ·  " if runs else "", "s", FAINT), (word + " ", "xsb", DIM if i else wc),
                             (hauls.words(st[what]), "s", DIM if i else TEXT)]
            self.t(64, y + (31 if i else 58), runs, "s", TEXT, width=510)
        if len(todo) > rows:
            self.t(40, Y2 + 73 + rows * 59, f"and {len(todo) - rows} more", "s", DIM)
        self.panel(608, Y2, 406, tall, "CONTRACTS", accent=GREEN, right=f"{len(jobs)} ACTIVE" if jobs else None)
        rows = 7 if len(jobs) <= 7 else 6
        for i, h in enumerate(jobs[:rows]):
            y, ds = Y2 + 40 + i * 54, h["drops"]
            y, ds = Y2 + 40 + i * 54, h["drops"]
            loaded, got, scu = sum(d["loaded"] for d in ds), sum(d["got"] for d in ds), sum(d["scu"] or 0 for d in ds)
            n, (picked, picks) = scus(scu, any(d["scu"] is None for d in ds)), h["picked"]
            done = sum(d["done"] for d in ds)
            state, col = (("CARGO LOST", RED) if any(d["lost"] for d in ds) else (f"{got:,}/{n}", GREEN) if got else (f"{done}/{len(ds)} DROPPED", GREEN) if done else ("PART DROPPED", GREEN) if any(d["started"] for d in ds) else ("ABOARD", MK) if loaded == len(ds)
                          else (f"{picked}/{picks} LOADED", AMBER) if picked else ("PART LOADED", AMBER) if any(d["begun"] for d in ds) else ("TO LOAD", AMBER))
            items, tos = list(dict.fromkeys(d["item"] for d in ds)), list(dict.fromkeys(d["to"] or "?" for d in ds))
            self.t(626, y, f"{n + ' SCU ' if scu else ''}{items[0] if len(items) == 1 else f'{len(items)} kinds'}", "mb", TEXT, width=370 - self.chip_w(state))
            self.chips(1000, y + 1, [(state, col, bool(done or got or col == RED))], anchor="ne")
            self.t(626, y + 24, f"{' / '.join(x or '?' for x in h['from'])} > {tos[0] if len(tos) == 1 else f'{len(tos)} places'}", "s", DIM, width=374)
        if len(jobs) > rows:
            self.t(626, Y2 + 44 + rows * 54, f"and {len(jobs) - rows} more", "s", DIM)
        elif gone:
            self.t(626, Y + TALL - 30, "Lost with the ship: abandon that contract", "s", RED, width=374)
        elif any(hauls.no_dock(ship, st["place"]) for st in todo):
            self.t(626, Y + TALL - 30, f"The {ship} can't load or unload at every stop", "s", RED, width=374)
        elif any(st["here"] and st["contracts"] > 1 for st in todo):
            # Cargo Services has finished one contract and left the other (5.0 HOTFIX, Hull C, 2026-12-23)
            self.t(626, Y + TALL - 30, "Check every contract here is done before you leave", "s", AMBER, width=374)
        elif load_more or on_more:
            self.t(626, Y + TALL - 30, "?: track the contract to see its SCU", "s", FAINT, width=374)

    # ---------- COMBAT ----------
    def page_combat(self):
        s, Y = self.state, TOP
        self.panel(10, Y, 250, 146, "CONFIRMED KILLS", accent=RED)
        self.t(76, Y + 86, s.kills, "xxl", RED if s.kills else DIM, anchor="center")
        last = next((f for f in reversed(s.feed_list) if f[1] == "you"), None)
        self.t(142, Y + 44, "LAST KILL", "xsb", DIM)
        self.t(142, Y + 60, self.ago(last[0]) if last else "--", "s", TEXT if last else DIM, width=112)
        self.t(142, Y + 86, "SHIPS LOST", "xsb", DIM)
        self.t(142, Y + 102, s.lost or "None", "s", AMBER if s.lost else GREEN)
        Y2 = Y + 154
        if self.snap and self.snap["ship"]:
            self.your_ship(10, Y2, self.snap["ship"])
        else:
            self.kill_tally(10, Y2)
        Y3 = Y2 + 240
        self.panel(10, Y3, 250, 156, "LAW", accent=AMBER, right=f"{s.crimestat_ups} CRIMESTAT UPS" if s.crimestat_ups else None)
        a = {True: ("ARMISTICE", GREEN), False: ("WEAPONS FREE", RED), None: ("UNKNOWN", DIM)}[s.armistice]
        self.status_tile(22, Y3 + 38, 226, 56, "COMBAT", a[0], a[1])
        cr = list(s.crimes)[-1:]
        self.t(22, Y3 + 104, f"Crimes: {len(s.crimes)}" if cr else "Clean record this session", "s", RED if cr else GREEN, width=226)
        if cr:
            self.t(22, Y3 + 126, "Last: " + cr[0][1], "xs", RED, width=226)
        self.kill_feed(268, Y, 746, TALL, list(s.feed_list)[-12:][::-1])

    def your_ship(self, x, y, sh):
        """In a ship: what's left of it, and what this fight has cost."""
        d, now = self.damage, time.time()
        fight = d.last and now - d.last < d.QUIET
        self.panel(x, y, 250, 232, "YOUR SHIP", accent=RED if fight else None, right="UNDER FIRE" if d.last and now - d.last < 5 else None)
        off = sh["shields"] is None or sh["shields_off"]
        lev, hull = None if off else sh["shield_level"], sh["hull"]
        for i, (lab, frac, none) in enumerate((("SHIELDS", lev, "OFF" if sh["shields_off"] else "NO DATA"), ("HULL", hull, "NO DATA"))):
            col, yy = DIM if frac is None else level_col(frac), y + 40 + i * 52
            self.t(x + 14, yy + 6, lab, "sb", DIM)
            if lab == "HULL" and d.recent(now):
                self.t(x + 66, yy + 6, "-" + d.pct(d.hit), "sb", RED)
            self.t(x + 236, yy + (6 if frac is None else 0), none if frac is None else Damage.left(frac) if lab == "HULL" else f"{frac * 100:.0f}%", "sb" if frac is None else "l", col, anchor="ne")
            self.segbar(x + 14, yy + 32, 222, 12, frac, col)
        self.line([x + 12, y + 150, x + 238, y + 150], EDGE)
        self.t(x + 14, y + 156, "THIS FIGHT" if fight else "LAST FIGHT" if d.last else "NOT HIT YET", "xsb", DIM)
        if d.last:
            self.t(x + 236, y + 156, "Hit " + self.since(now - d.last), "xs", DIM, anchor="ne")
            for i, (lab, val, col) in enumerate((("HULL LOST", d.pct(d.lost) if d.lost else "None", RED if d.lost else GREEN),
                                                 ("LOWEST SHIELD", "--" if d.low is None else f"{d.low * 100:.0f}%",
                                                  DIM if d.low is None else level_col(d.low)))):
                self.t(x + 14 + i * 112, y + 178, lab, "xsb", DIM)
                self.t(x + 14 + i * 112, y + 194, val, "l", col)

    @staticmethod
    def since(sec):
        return f"{sec:.0f}s ago" if sec < 60 else f"{sec // 60:.0f}m ago"

    def kill_tally(self, x, y):
        """On foot: who's been destroying ships near you."""
        s, Y2 = self.state, y
        self.panel(10, Y2, 250, 232, "KILLS NEAR YOU", accent=RED, right=f"{sum(s.tally.values())} TOTAL" if s.tally else None)
        top = sorted(s.tally.items(), key=lambda k: -k[1])[:7]
        if not top:
            self.t(26, Y2 + 42, "None yet", "m", DIM)
        for i, (who, n) in enumerate(top):
            yy, you = Y2 + 37 + i * 27, who == "You"
            self.rect(22, yy + 20, 22 + 226 * n / top[0][1], yy + 22, RED if you else EDGE)
            self.t(22, yy, who, "sb" if you else "s", RED if you else TEXT, width=180)
            self.t(248, yy, n, "sb", RED if you else TEXT, anchor="ne")

    def ship_facts(self, cls, name):
        """'Light Fighter · Small' for a ship in the feed, from the ship list ("" if it isn't there)."""
        if not self.ships or not self.ships.index:
            return ""
        if cls not in self._facts:
            # the game's RSI_Aurora_LN is RSI_Aurora_GS_LN in the list
            m = self.ships.find(cls, cls.replace("RSI_Aurora_", "RSI_Aurora_GS_"), name) or {}
            self._facts[cls] = " · ".join(x for x in (m.get("focus"), m.get("size")) if x)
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

    def kill_feed(self, x, y, w, h, rows):
        """Ships destroyed near you, newest first, two lines each: who got what and whose side it was on,
        then the ship's role, size and what did it. Your kills in red, your own ships lost in amber,
        crashes dimmer, with a nickname. Ships only: the game no longer logs deaths on foot."""
        self.panel(x, y, w, h, "KILL FEED", accent=RED, right="SHIPS NEAR YOU")
        if not rows:
            self.t(x + 16, y + 46, "Nothing destroyed near you yet", "m", DIM)
        side_cols = {"PLAYER": MK, "CRIMINAL": RED, "PIRATE": RED, "NINE TAILS": RED, "VANDUUL": RED,
                     "CIVILIAN": GREEN, "SECURITY": GREEN, "UEE": GREEN}
        for i, (ts, kind, who, ship, info) in enumerate(rows):
            yy = y + 35 + i * 42
            if i:
                self.line([x + 12, yy - 3, x + w - 12, yy - 3], EDGE)
            bar = {"you": RED, "lost": AMBER}.get(kind)
            if bar:
                self.rect(x + 6, yy + 1, x + 10, yy + 35, bar)
            self.t(x + 18, yy + 2, self.hhmm(ts), "s", TEXT if kind == "you" else DIM)
            self.t(x + 18, yy + 21, self.ago(ts), "xs", DIM, width=66)
            self.chips(x + w - 14, yy + 8, [(info["side"], side_cols.get(info["side"], DIM))], anchor="ne")
            x0, room = x + 88, w - 88 - 14 - self.chip_w(info["side"]) - 12
            nick = self.nickname(ts, ship, who) if kind in ("lost", "crash") else ""
            if nick:
                self.t(x0, yy, [(nick, "mb", AMBER if kind == "lost" else GOLD), ("  ·  ", "m", DIM),
                                (f"Your {ship}" if kind == "lost" else ship, "m", AMBER if kind == "lost" else DIM)],
                       "m", TEXT, width=room)
            elif kind in ("lost", "crash"):
                self.t(x0, yy, f"Your {ship}" if kind == "lost" else ship, "mb" if kind == "lost" else "m",
                       AMBER if kind == "lost" else DIM, width=room)
            else:
                left = "You" if kind == "you" else who
                self.t(x0, yy, [(left, "mb", RED if kind == "you" else TEXT), ("  →  ", "m", DIM), (ship, "m", TEXT)],
                       "m", TEXT, width=room)
            how = who if kind in ("lost", "crash") else "" if info["cause"] == "Combat" else info["cause"]
            facts = [f for f in (self.ship_facts(info["class"], ship), f"By {how}" if kind == "lost" and how not in
                                 ("Destroyed", info["cause"]) else how) if f]
            self.t(x0, yy + 21, " · ".join(facts), "xs", DIM, width=room)

    # ---------- MINING ----------
    RARITY_RANK = {"FFA630": 5, "C77DFF": 4, "4DA6FF": 3, "44FF44": 2, "C8D0DA": 1}
    SCAN_TYPES = {"Ship": "SHIP MINING", "Asteroid": "ASTEROID", "ROC": "ROC MINING", "FPS": "HAND MINING",
                  "Salvage": "SALVAGE", "Harvestable": "HARVESTABLE"}

    def page_mining(self):
        """The scan reader's readings, what each is worth (the best sell price), refinery jobs, and
        everything scanned this session. While this page is open the scan reader runs."""
        Y = TOP
        sc = self.scans()
        on = bool(sc and sc.get("scanning"))
        state = (sc or {}).get("state")
        if on and state == "reading":
            status, col = "READING THE SCREEN", GREEN
        elif sc is None:
            status, col = "SCAN READER OFF: TURN ON SCAN READING IN QUARTERMASTER", RED
        elif not sc.get("available"):
            status, col = f"SCANNER NOT AVAILABLE: {(sc.get('why') or '').upper()}", AMBER
        else:
            status, col = "WAITING FOR STAR CITIZEN TO BE IN FRONT", AMBER
        ship = (sc or {}).get("ship")
        self.panel(10, Y, 1004, 64, None, accent=col)
        self.oval(26, Y + 25, 40, Y + 39, col)
        self.t(52, Y + 16, status, "l" if measure(status, "l") < 600 else "mb", col, width=640)
        self.t(996, Y + 12, (ship or "ON FOOT").upper() if sc else "", "xsb", DIM, anchor="ne")
        self.t(996, Y + 34, "Scan a rock: it shows here for 10 s", "xs", FAINT, anchor="ne")

        reads = (sc or {}).get("readings") or []
        prices, age, _ = self.prices.get(fresh=True)
        Y1 = Y + 72
        if self.prices.updating:
            right = "UPDATING PRICES"
        elif age is None:
            right = "NO PRICES"
        elif age > 86400:
            right = f"PRICES {age // 86400:.0f} DAY{'S' if age >= 2 * 86400 else ''} OLD"
        else:
            right = f"PRICES {age // 3600:.0f} H OLD" if age >= 3600 else f"PRICES {max(age // 60, 1):.0f} MIN OLD"
        self.panel(10, Y1, 640, 478, "SIGNATURES", accent=GOLD, right=right,
                   right_col=AMBER if age is None or age > 86400 else DIM)
        if not reads:
            self.t(330, Y1 + 214, "No scans yet" if on else "Scan reader off", "xl", DIM, anchor="center")
            self.t(330, Y1 + 254, "Ping, then look at the rocks: their RS numbers are read off the screen",
                   "xs", FAINT, anchor="center")
        best = max((self.scan_value(r, prices)[0] for r in reads), default=0)
        for i, r in enumerate(reads[:6]):
            x0, y0 = 22 + (i % 2) * 312, Y1 + 40 + (i // 2) * 144
            label, colour, sub = self.scan_label(r)
            val, where = self.scan_value(r, prices)
            top = val and val == best and len(reads) > 1
            self.rect(x0, y0, x0 + 304, y0 + 136, PANEL2, GOLD if top else EDGE, 2 if top else 1)
            self.rect(x0, y0, x0 + 5, y0 + 136, colour)
            self.t(x0 + 18, y0 + 10, f"RS {r.get('total', 0):,}", "xsb", DIM)
            self.t(x0 + 292, y0 + 10, "MOST VALUABLE" if top else sub, "xsb", GOLD if top else DIM, anchor="ne", width=190)
            self.t(x0 + 18, y0 + 32, label, "l" if len(label) < 18 else "mb", colour, width=278)
            if val:
                self.t(x0 + 18, y0 + 86, f"{val:,.0f} aUEC/SCU", "mb", GOLD)
                self.t(x0 + 18, y0 + 111, f"best at {where}", "xs", DIM, width=278)
            else:
                self.t(x0 + 18, y0 + 90, "No single price" if r.get("names") else "", "xs", FAINT)
        self.remember_scans(reads, prices)

        jobs = self.refinery_jobs()
        self.panel(658, Y1, 356, 190, "REFINERY", accent=PURPLE,
                   right=f"{len(jobs)} JOB{'S' if len(jobs) != 1 else ''}" if jobs else None)
        if not jobs:
            self.t(676, Y1 + 50, "No refinery jobs running", "m", DIM)
            self.t(676, Y1 + 76, "Add them on Careers, Refinery jobs", "xs", FAINT)
        for i, (ready, where, _what) in enumerate(jobs[:5]):
            y0 = Y1 + 38 + i * 30
            txt, tc = self.refinery_left(ready, long=True)
            self.rect(670, y0, 674, y0 + 22, tc)
            self.t(684, y0 + 1, where or "Refinery", "s", TEXT, width=170)
            self.t(1002, y0 + 2, txt, "sb", tc, anchor="ne")

        hist = sorted(self._scan_log.values(), key=lambda h: -h["last"])
        Y2 = Y1 + 198
        self.panel(658, Y2, 356, 280, "SCANNED THIS SESSION", right=f"{len(hist)} TYPES" if hist else None)
        if not hist:
            self.t(676, Y2 + 50, "Nothing scanned yet", "m", DIM)
        else:
            top = max(hist, key=lambda h: (h["rank"], h["value"]))
            self.rect(670, Y2 + 36, 1002, Y2 + 78, PANEL2, top["colour"])
            self.t(680, Y2 + 40, "BEST FIND", "xxs", DIM)
            self.t(680, Y2 + 52, top["label"], "mb", top["colour"], width=210)
            self.t(994, Y2 + 54, f"{top['value']:,.0f}/SCU" if top["value"] else "", "sb", GOLD, anchor="ne")
            for i, h in enumerate([h for h in hist if h is not top][:7]):
                y0 = Y2 + 88 + i * 26
                self.rect(672, y0 + 4, 676, y0 + 18, h["colour"])
                self.t(684, y0 + 1, h["label"], "s", TEXT, width=180)
                self.t(900, y0 + 3, f"x{h['count']}" if h["count"] > 1 else "", "xs", DIM)
                self.t(1002, y0 + 3, self.hhmm(h["last"]), "xs", DIM, anchor="ne")

    def scan_label(self, r):
        """(name, colour, kind of scan) for a reading."""
        names = r.get("names") or []
        if len(names) == 1:
            return names[0][0], "#" + names[0][1], self.SCAN_TYPES.get(names[0][2], (names[0][2] or "").upper())
        if names:
            return " / ".join(n[0] for n in names[:3]), AMBER, "COULD BE ANY OF THESE"
        return "Unknown", DIM, "NOT IN THE SIGNATURE LIST"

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
    def refinery_left(ready, long=False):
        """(text, colour) for a job's time left: READY, "3h 05m" or "12 min"."""
        left = ready - time.time()
        if left <= 0:
            return ("READY TO COLLECT" if long else "READY"), GREEN
        h, m = int(left // 3600), int(left % 3600 // 60)
        return (f"{h}h {m:02d}m" if h else f"{m} min"), TEXT

    # ---------- SALVAGE ----------
    SALVAGE_SHIPS = ("Reclaimer", "Vulture", "Fortune", "Salvation")
    SALVAGE_GOODS = (("RMC", "Recycled Material Composite", "hull scraping"),
                     ("CMAT", "Construction Materials", "structural salvage"))

    def page_salvage(self):
        """Salvage, from what the game reports: the claim you're working (Game.log), wreck scans (the scan
        reader, as on MINING), RMC and CMAT prices, your ship (telemetry) and claims done this session.
        The game doesn't say how full the buffer is, whether the beam is firing or what's in the hold."""
        s, Y = self.state, TOP
        sh = self.snap and self.snap["ship"]
        ship = s.ship or (sclog.pretty_class(sh["name"])[0] if sh and sh["name"] else "")
        salv_ship = next((n for n in self.SALVAGE_SHIPS if n.lower() in ship.lower()), None)

        claims = list(s.salvage.values())
        cl = claims[-1] if claims else None
        self.panel(10, Y, 664, 162, "SALVAGE CLAIM", accent=GOLD,
                   right=f"{len(claims)} OPEN" if len(claims) > 1 else (f"ACCEPTED {self.ago(cl['accepted']).upper()}" if cl else None))
        if not cl:
            self.t(28, Y + 44, "No salvage claim", "xl", DIM)
            self.t(28, Y + 92, "Take a salvage rights contract and it shows here", "s", FAINT)
        else:
            self.t(28, Y + 38, f"CLAIM #{cl['claim']}", "xsb", GOLD)
            self.t(28, Y + 54, cl["wreck"], "xl", TEXT, width=620)
            locate = cl["stage"] == "LOCATE"
            self.chips(28, Y + 108, [("LOCATE THE WRECK" if locate else "SALVAGE IT", AMBER if locate else GREEN, not locate)])
            self.t(200, Y + 108, ("at " + cl["where"]) if cl["where"] else "Location comes with the next objective",
                   "sb", MK if cl["where"] else FAINT, width=460)

        done = list(s.salvage_done)
        took = [d[4] for d in done if d[4]]
        self.panel(682, Y, 332, 162, "THIS SESSION", accent=GOLD)
        self.stat(700, Y + 42, "CLAIMS DONE", len(done), GREEN if done else TEXT)
        self.stat(840, Y + 42, "AVG CLAIM TIME", f"{sum(took) / len(took):.0f} min" if took else "--")
        self.t(700, Y + 124, f"SHIP: {ship.upper() or 'ON FOOT'}", "xsb", GOLD if salv_ship else DIM, width=300)

        age, system = self.prices.get(fresh=True)[1], self.where()[1]
        Y1 = Y + 170
        self.panel(10, Y1, 400, 188, "SELL PRICES", accent=GOLD,
                   right="UPDATING" if self.prices.updating else "NO PRICES" if age is None else (system or "ANYWHERE").upper(),
                   right_col=AMBER if age is None else DIM)
        for i, (short, name, what) in enumerate(self.SALVAGE_GOODS):
            y0 = Y1 + 40 + i * 70
            val, where, when, source = self.prices.best_now(name, system) or (0, None, 0, "")
            old = (time.time() - when) / 3600           # since it was reported, not since we downloaded it
            self.rect(22, y0, 398, y0 + 64, PANEL2, EDGE)
            self.rect(22, y0, 26, y0 + 64, GOLD)
            self.t(36, y0 + 6, short, "l", TEXT)
            self.t(36, y0 + 42, what, "xxs", DIM)
            self.t(388, y0 + 8, f"{val:,.0f}/SCU" if val else "no price", "mb", GOLD if val else DIM, anchor="ne")
            ago = f"{old / 24:.0f} days ago" if old >= 48 else f"{old:.0f} h ago" if old >= 1 else "just now"
            self.t(388, y0 + 38, f"{where} · {'you, ' if source == 'You' else ''}{ago}" if where else "", "xs",
                   AMBER if old > 24 else DIM, anchor="ne", width=250)

        self.panel(418, Y1, 596, 188, "YOUR SHIP", accent=MK,
                   right=(salv_ship or "NOT A SALVAGE SHIP").upper() if sh else "BOARD A SHIP",
                   right_col=GOLD if salv_ship else DIM)
        if sh:
            rows = (("HULL", sh["hull"]), ("SHIELDS", None if sh["shields_off"] else sh["shield_level"]), ("HYDROGEN", sh["h2"]), ("QUANTUM", sh["qt"]))
            for i, (lab, frac) in enumerate(rows):
                self.bar_row(436 + (i % 2) * 292, Y1 + 42 + (i // 2) * 50, 268, lab, frac,
                             text=Damage.left(frac) if lab == "HULL" and frac is not None else None)
            cool = sh["lights"].get("cool", "UNSPECIFIED")
            ccol = light_col(cool, int(time.time() * 2) % 2) if cool != "UNSPECIFIED" else DIM
            heads = [w for w in sh["weapons"] if re.search(r"salvag|scrap|tractor", w[0], re.I)]
            self.t(436, Y1 + 150, "COOLING", "xsb", DIM)
            self.t(510, Y1 + 150, {"NOMINAL": "OK", "UNSPECIFIED": "NO DATA"}.get(cool, cool.replace("_", " ")), "xsb", ccol)
            if heads:   # if the game lists the salvage heads with the guns, show whether they're powered
                on = sum(1 for w in heads if w[1])
                self.t(1002, Y1 + 150, f"SALVAGE HEADS {on}/{len(heads)} POWERED", "xsb", GREEN if on else AMBER, anchor="ne")
        else:
            self.t(436, Y1 + 50, "No ship telemetry", "m", DIM)

        sc = self.scans()
        reads = [r for r in (sc or {}).get("readings") or []
                 if any((n[2] if len(n) > 2 else "") == "Salvage" for n in r.get("names") or [])]
        self._salvage_scans.update(r.get("total") for r in reads)
        seen = self._salvage_scans
        Y2 = Y1 + 196
        self.panel(10, Y2, 270, 184, "WRECK SCANS", accent=MK,
                   right=f"{len(seen)} SEEN" if seen else ("SCANNER OFF" if sc is None else None),
                   right_col=RED if sc is None and not seen else DIM)
        if not reads:
            self.t(26, Y2 + 42, "No wreck in view" if sc else "Scan reader off", "mb", DIM, width=240)
            self.t(26, Y2 + 70, "Ping and look at a wreck:", "xs", FAINT)
            self.t(26, Y2 + 86, "its RS reads here", "xs", FAINT)
        for i, r in enumerate(reads[:3]):
            y0 = Y2 + 38 + i * 47
            self.rect(20, y0, 270, y0 + 41, PANEL2, EDGE)
            self.t(30, y0 + 2, f"RS {r.get('total', 0):,}", "xs", DIM)
            self.t(30, y0 + 15, self.scan_label(r)[0], "sb", MK, width=230)

        jobs = self.refinery_jobs()
        ready = sum(1 for j in jobs if j[0] <= time.time())
        self.panel(288, Y2, 370, 184, "REFINERY", accent=PURPLE,
                   right=(f"{ready} READY" if ready else f"{len(jobs)} JOB{'S' if len(jobs) != 1 else ''}") if jobs else None,
                   right_col=GREEN if ready else DIM)
        if not jobs:
            self.t(306, Y2 + 42, "No refinery jobs", "mb", DIM)
            self.t(306, Y2 + 70, "Add them on Careers, Refinery jobs", "xs", FAINT)
        for i, (when, where, what) in enumerate(jobs[:3]):
            y0 = Y2 + 38 + i * 47
            txt, tc = self.refinery_left(when)
            self.rect(298, y0, 648, y0 + 41, PANEL2, GREEN if tc == GREEN else EDGE)
            self.rect(298, y0, 302, y0 + 41, tc if tc == GREEN else PURPLE)
            self.t(310, y0 + 1, where or "Refinery", "sb", TEXT, width=240)
            self.t(310, y0 + 18, what or "", "xxs", DIM, width=250)
            self.t(640, y0 + 8, txt, "sb", tc, anchor="ne")

        self.panel(666, Y2, 348, 184, "CLAIMS DONE", accent=GREEN, right=f"{len(done)} THIS SESSION" if done else None)
        if not done:
            self.t(684, Y2 + 42, "No claims finished yet", "mb", DIM)
        for i, (ts, claim, wreck, where, mins) in enumerate(sorted(done, key=lambda d: -(d[0] or 0))[:4]):
            y0 = Y2 + 38 + i * 35
            self.t(682, y0 + 2, self.hhmm(ts), "s", DIM)
            self.t(730, y0, wreck, "sb", TEXT, width=220)
            self.t(1002, y0 + 2, f"{mins:.0f} min" if mins else "", "xs", GREEN, anchor="ne")
