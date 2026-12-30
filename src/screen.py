"""The cockpit data screen: a full-screen page (/screen) for a small monitor beside the game, such as a
7" 1024x600 one. It was the separate SC Data Screen; now Quartermaster serves it.

What it shows comes from what Quartermaster already reads:
  - the game's telemetry (game_live.LIVE, flattened by flight.snap): ship, shields, hull, speed, fuel,
    warning lights, weapons, suit vitals. Telemetry needs Star Citizen 5.0.
  - Game.log (sclog.py): location, quantum route, zones, contracts, kills, crimes, salvage claims.
  - the game companion's stats.json and scans.json (deaths, crimes and money for the patch; mining and
    salvage scan readings), the refinery jobs on the Careers tab, and the trade tab's prices.

The pages are drawn in screen_pages.py, as a list of shapes and text on a 1024x600 grid (["t", x, y, text, ...]: see
web/screen.js), and in screen_edge.py for a wide, short monitor such as a Corsair Xeneon Edge. The page in the browser
says which it wants, so both can be open.

Page commands: write FLIGHT, NAV, MISSIONS, COMBAT, MINING, SALVAGE, HAULING, CONTROLS, SUIT,
BLUEPRINTS, LOGBOOK, HANGAR, MYPAGE, MENU (every page, to tap) or NEXT into CMD_FILE
(the Stream Deck does), or POST /api/screen/page.
"""
import io
import json
import math
import os
import re
import threading
import time

import cargo_run
import controls
import fleet
import flight
import game_live
import gamelog
import hauls
import holo
import oreprices
import sc_telemetry
import sclog
import screen_edge
import screen_more
import screen_pages
import extras
import voiceattack
from screen_pages import AMBER, GREEN, PURPLE, RED, TEXT, DIM, THEME

HOP_M = 1e7         # a quantum jump shorter than this (10,000 km) stays round the same planet
PAGES = ["FLIGHT", "NAV", "MISSIONS", "COMBAT", "MINING", "SALVAGE", "HAULING", "CONTROLS", "SUIT", "BLUEPRINTS", "LOGBOOK", "HANGAR", "MYPAGE"]
NAMES = {p: p.capitalize() for p in PAGES} | {"NAV": "Map", "SUIT": "On foot", "MYPAGE": "My page", "MENU": "Menu"}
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

LIGHT_NAMES = {"pwr": "Power", "wpn": "Weapons", "thr": "Thrust", "shld": "Shields", "cool": "Cooling",
               "qdrv": "Quantum drive", "radr": "Radar", "prox": "Too close", "hit": "Hit", "misl": "Missile"}


class Damage:
    """What this fight has cost the ship you're in: the hull lost, the lowest the shields got and the last hit.
    A fight starts with the first hit and is over after QUIET seconds without one; it stays on show until the next."""
    QUIET = 60
    FRESH = 5           # s a hull hit is called out for

    def __init__(self):
        self.ship = self.hull = self.faces = None
        self.clear()

    def clear(self):
        self.last = self.hull_at = None     # when you were last hit, and the hull last lost some
        self.lost = self.hit = 0.0          # hull lost this fight, and by the latest hits
        self.low = None                     # the lowest the shields got (None: off, or not known)
        self.side = self.side_at = None     # the side last hit ("LEFT"), and when

    def see(self, sh, now):
        if not sh:
            self.ship = self.hull = self.faces = None    # out of the seat: what's shown stays, the next look starts afresh
            return
        ship, hull = sh["class"] or sh["name"], sh["hull"]
        if ship != self.ship:
            if self.ship or self.last and now - self.last > self.QUIET:
                self.clear()
            self.ship, self.hull = ship, hull
        self.see_side(sh, now)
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

    def see_side(self, sh, now):
        """Which side the shots come from: the shield that lost the most since the last look. Not when they all
        went down alike, which is the power being moved, nor on a ship with one shield all round."""
        faces = None if sh["shields_off"] else sh.get("shields")
        was, self.faces = self.faces, faces
        if not faces or not was or len(faces) != len(was) or len(faces) not in (2, 4):
            return
        lost = [a - b for a, b in zip(was, faces)]
        worst = max(lost)
        if worst >= 0.005 and worst - min(lost) >= worst / 2:
            self.side, self.side_at = screen_pages.Pages.SIDES[lost.index(worst)], now

    def from_side(self, now):
        """The side you were hit from in the last few seconds, or None."""
        return self.side if self.side_at and now - self.side_at < self.FRESH else None

    def recent(self, now):
        return bool(self.hull_at and now - self.hull_at < self.FRESH)

    @staticmethod
    def pct(x):
        return f"{x * 100:.0f}%" if x >= 0.0995 else f"{max(x, 0.001) * 100:.1f}%"

    @staticmethod
    def left(x):
        """What's left of the hull, never rounded up: 99.6% isn't 100%."""
        return "100%" if x >= 1 else f"{math.floor(x * 1000 + 1e-6) / 10:.1f}%" if x >= 0.9 else f"{math.floor(x * 100 + 1e-6)}%"


class Screen(screen_more.More, screen_pages.Pages, screen_edge.Edge):
    SINK_HOLD = 1.0     # s a landing warning stays after the sink rate is back under its limit

    def __init__(self, cfg, live):
        self.cfg = cfg
        self.live = live
        self.state = sclog.GameState()
        self.memory = hauls.Memory()
        self.run_job = None         # the cargo run as a load, for HAULING
        self.run_totals = 0, 0      # loads sold on cargo runs, and what they made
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
        self.before = self.page     # the page the menu was opened from
        self.at_spot = None         # where you are on the map (see_spot)
        self.landings = []          # this session's: (when, m/s down, where)
        self._down = None           # (when, ship, m/s down) as it was last seen in the air near the ground
        self._landed_in = None      # the session those landings are from
        self.rock_typed = {}        # MINING: {"mass", "res", "counted"} as you typed them
        self.typing = None          # and what's on its keypad: ("mass", "84")
        self.choosing = None        # which space on My page is being changed
        self.controls = controls.Panel()        # CONTROLS' lock, and what its last taps did
        self.run_note = None        # what the CARGO ROUTE key said, and when
        self.motion = flight.Motion()
        self._sat = None            # (ship, since when) it has been standing on its gear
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
            p = PAGES[(PAGES.index(self.before if self.page == "MENU" else self.page) + 1) % len(PAGES)]
        if p == "MENU" and self.page != "MENU":     # not kept: the app opens on the page before it
            self.before, self.page = self.page, p
            self.controls.lock()
            self.typing = self.choosing = None
        if p in PAGES and p != self.page:
            self.page = p
            self.typing = self.choosing = None
            self.controls.lock()
            self.cfg["screen_page"] = p
            self.cfg.save()
        return self.page

    def tilt(self):
        """How the ship's picture leans now: {"bank", "pitch"} in degrees. Asked for several times a second."""
        return self.motion.see(self.tele().frame(), time.monotonic())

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
        self.see_spot()
        self.damage.see(self.snap and self.snap["ship"], time.time())
        self.see_gear()
        self.see_landed(time.monotonic())
        self.see_touchdown(time.time())
        here, flying = self.where()[0], cargo_run.current()
        lots, trades = (game_live.cargo_lots(), game_live.cargo_trades(500)) if flying else ((), ())
        cargo_run.see(here, lots, trades, self.leaving())
        self.run_job = cargo_run.job(here, lots)
        self.run_totals = cargo_run.totals(gamelog.account(self.tail.path), self.memory.since or self.state.session_start or time.time())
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
                j = self.jump = {"dest": q["dest"], "from": self.where()[0], "start": 0.0, "state": "", "time": time.time()}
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

    def see_landed(self, now):
        """How high the radar reads with the ship standing on its gear (it's measured from the middle of the ship). Kept for
        each ship, so that landing it again counts down to 0. Read once it has stood still for 2 seconds."""
        sh = self.snap and self.snap["ship"]
        if not sh or not sh["landed"] or sh["speed"] > 0.2 or sh["ralt"] is None or not 0 < sh["ralt"] < 60:
            self._sat = None
            return
        if not self._sat or self._sat[0] != sh["class"]:
            self._sat = sh["class"], now
        elif now - self._sat[1] >= 2:
            known = self.cfg.get("gear_heights") or {}
            if abs(known.get(sh["class"], -9) - sh["ralt"]) > 0.3:
                self.cfg["gear_heights"] = known | {sh["class"]: round(sh["ralt"], 1)}
                self.cfg.save()

    def see_touchdown(self, now):
        """How fast the ship was coming down as it landed, for the logbook. Seen while this screen is open."""
        if self.state.session_start != self._landed_in:
            self._landed_in, self.landings = self.state.session_start, []
        sh = self.snap and self.snap["ship"]
        if not sh:
            self._down = None
        elif not sh["landed"]:
            self._down = (now, sh["class"], max(0.0, -sh["vsi"])) if sh["ralt"] is not None and sh["ralt"] < 100 else None
        elif self._down:
            when, ship, down = self._down
            if ship == sh["class"] and now - when < 3:
                self.landings.append((now, down, self.where()[0] or ""))
            self._down = None

    def see_seat(self):
        """Getting out of a seat turns to FLIGHT, which shows your suit on foot and your ship once you sit down.
        Sitting down in a turret turns to COMBAT, which shows its guns.
        Once each time, so you can turn to another page after it."""
        loco = self.snap and self.snap.get("loco")
        if loco in ("ON_FOOT", "EVA") and self.loco == "SEATED":
            self.set_page("FLIGHT")
        turret = bool(self.snap and self.snap.get("turret"))
        if turret and self.loco in ("ON_FOOT", "EVA"):
            self.set_page("COMBAT")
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
        """(main, trim) colours: the same whatever ship you're in."""
        return THEME

    def holo_png(self, w, h, key=""):
        """The hologram of the ship on screen, as PNG, at w x h; None while it's
        being made (or if it can't be). key: the picture the page was told of, as the ship may have changed since."""
        accent = screen_pages.HOLOGRAM
        m, frames = self.picture(self.model(), (w, h))
        if not frames or key and key != self.picture_key(m) + accent[1:]:
            return None
        key = (m["id"] or m["name"], accent, w, h, len(frames))
        if key not in self._png:
            buf = io.BytesIO()
            strip = holo.Image.new("RGBA", (w * len(frames), h))     # every frame side by side; the page steps through them
            for i, f in enumerate(frames):
                strip.paste(f, (i * w, 0))
            strip.save(buf, "PNG")
            self._png = dict(list(self._png.items())[-2:]) | {key: buf.getvalue()}       # a few: two screens can be open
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

    def press(self, what):
        """A tap on a button: on the CONTROLS page "unlock", "lock", or the game action the button said it would do; on the others,
        something of the page's own (screen_more.py), which never reaches the game."""
        t, panel = time.monotonic(), self.controls
        with self._lock:
            if self.page != "CONTROLS":
                return self.tap_more(what)
            if what in ("lock", "unlock"):
                panel.lock() if what == "lock" else panel.unlock(t)
                return {"ok": True}
            self.snap = flight.snap(self.tele().frame())        # as it is now, not at the last draw
            c = panel.tap(what, self.snap and self.snap["ship"], t)
            if not c:
                return {"ok": False}
            panel.sending = True
        status = "FAILED"
        try:
            status = "OK" if self.replay else self.send_action(what)       # a recording has no ship to press anything on
        finally:
            with self._lock:
                panel.sending = False
                panel.said[c.key] = (time.monotonic(), controls.SAID.get(status, "Didn't work"), status == "OK")
        return {"ok": status == "OK"}

    def send_action(self, action):
        """Ask the game to do it; the game's answer ("OK", "MAP_INACTIVE"...)."""
        t = self.live.tel
        if not (t and t.connected_to):
            return "NO_REPLY"
        try:
            return sc_telemetry.trigger_action(t.connected_to, action, passphrase=self.live.passphrase())[0]
        except (OSError, ValueError):
            return "NO_REPLY"

    # ---------- time ----------
    def now(self):
        s = self.state
        live = s.last_ts and time.time() - s.last_ts < 1800
        return time.time() if live or not s.last_ts else s.last_ts

    def ago(self, ts):
        if not ts:
            return ""
        d = max(0, int(self.now() - ts))
        return f"{d} s ago" if d < 60 else f"{d // 60} min ago" if d < 3600 else f"{d // 3600} h {d % 3600 // 60} min ago"

    @staticmethod
    def hhmm(ts):
        return time.strftime("%H:%M", time.localtime(ts)) if ts else "--:--"

    # ---------- the snapshot the page draws ----------
    def snapshot(self, edge=False):
        """What to draw now. edge: for a wide, short monitor (screen_edge.py)."""
        with self._lock:
            self.box = (screen_edge.X, screen_edge.Y, screen_edge.W, screen_edge.H) if edge else screen_pages.Pages.box
            self.dots = screen_edge.SCALE if edge else 1
            self.check_cmd()
            self.tell_deck()
            self.poll()
            self.out = []
            try:
                name = self.page.lower()
                if edge and not hasattr(self, "edge_" + name):
                    self.shrunk(name)
                else:
                    getattr(self, ("edge_" if edge else "page_") + name)()
            except Exception as e:           # one page's bug shouldn't blank the screen
                self.out = []
                self.panel(*self.box, "SCREEN ERROR")
                self.t(22, 105 if edge else 60, f"{type(e).__name__}: {e}", "b18", RED, width=960)
            return {"page": self.page, "pages": PAGES, "names": NAMES, "head": self.header(), "foot": self.footer(),
                    "theme": self.theme(), "alert": self.alert(), "hit": self.under_fire(), "draw": self.out} | (
                        {"lamps": self.lamp_list(sh) if (sh := self.snap and self.snap["ship"]) else []} if edge else {})

    def header(self):
        s, sn = self.state, self.snap
        afk = self.afk()
        live = self.tail.ok and s.last_ts and time.time() - s.last_ts < 120
        ch = self.tail.channel()
        tst = self.tlm_status()
        return {"title": "On foot" if self.page == "FLIGHT" and sn and not sn["ship"] else NAMES[self.page],
                "afk": max(0, int(afk.get("next_tap", 0) - time.time())) if afk else None,
                # only what isn't as it should be: the game's log and its telemetry
                "lights": ([] if live and ch == "LIVE" else [[f"Log {ch}" if live else "Log quiet" if self.tail.ok else "No log",
                                                             PURPLE if live else AMBER if self.tail.ok else RED]])
                + ([] if tst == "LIVE" else [["Replay", PURPLE] if tst == "REPLAY" else ["Telemetry waiting", AMBER] if tst == "WAITING"
                                             else ["No telemetry", RED]])}

    def alert(self):
        """What the screen's edge flashes, on every page: "red" for a missile or a hit, "amber" for a missile
        warning that isn't major yet, else None."""
        sh = self.snap and self.snap["ship"]
        lights = sh["lights"] if sh else {}
        if any(lights.get(k, "").startswith("MAJOR") for k in ("misl", "hit")):
            return "red"
        return "amber" if lights.get("misl", "").startswith("MINOR") else None

    def under_fire(self):
        """Hit in the last few seconds: the whole screen goes red."""
        d = self.damage
        return bool(self.snap and self.snap["ship"] and d.last and time.time() - d.last < 5)

    def footer(self):
        """The bar along the bottom: what's wrong (or that nothing is), where you are, your name, the server and your money."""
        s, sn = self.state, self.snap
        warn = self.warnings()
        if warn:
            left = [", ".join([warn[0][0]] + [n[0].lower() + n[1:] for n, _ in warn[1:]]), RED if warn[0][1] == RED else AMBER]
        else:
            left = ["All systems normal", GREEN] if sn else ["No game data", DIM]
        parts = [["", s.player, TEXT]] if s.player and not warn else []       # your name in the game; a warning needs the room
        if s.session_start:
            d = int(self.now() - s.session_start)
            parts.append(["Session", f"{d // 3600}:{d % 3600 // 60:02d}", TEXT])
        si = sclog.shard_info(s.shard)
        fps, ping = (sn["server_fps"], sn["ping"]) if sn else (None, None)
        if ping and ping > 150:     # only when it's bad
            parts.append(["Ping", f"{ping:.0f} ms", RED if ping > 250 else AMBER])
        if fps:       # how the server's doing (30 is as good as it gets); NAV has the whole shard
            parts.append([f"{si['short']} {si['server']}" if si else "Server", f"{fps:.0f} FPS", RED if fps < 10 else AMBER if fps < 20 else GREEN])
        elif si:
            parts.append(["Server", f"{si['short']} {si['server']}", TEXT])
        if sn and sn["uec"]:
            parts.append(["", f"{sn['uec']:,}", "mk"])
        return {"left": left, "place": self.where()[0] or "", "parts": parts}

    def warnings(self):
        out = []
        sh = self.snap and self.snap["ship"]
        if sh:
            if self.damage.recent(time.time()):
                out.append((f"Hull hit, -{Damage.pct(self.damage.hit)}", RED))
            out += [(LIGHT_NAMES[k], RED) for k, st in sh["lights"].items() if st.startswith("MAJOR")]
            for k, nm in (("h2", "Hydrogen"), ("qt", "Quantum fuel")):
                if sh[k] is not None and sh[k] <= 0.2:
                    out.append((f"{nm} {'empty' if sh[k] < 0.01 else 'low'}", RED if sh[k] <= 0.05 else AMBER))
            out += [(LIGHT_NAMES[k], AMBER) for k, st in sh["lights"].items() if st.startswith("MINOR")]
        elif self.snap:
            out = self.foot_warnings(self.snap)
        jobs = self.haul_jobs()
        ship = self.hold()[1] if jobs else ""
        places = {d["to"]: 1 for h in jobs for d in h["drops"] if not d["done"] and not d["lost"]} | {at: 1 for h in jobs for d in h["drops"] if not d["lost"] for at in d["from"]}
        return out + [(f"No loading dock at {at}", AMBER) for at in places if hauls.no_dock(ship, at)][:1]

    @staticmethod
    def foot_warnings(sn):
        """What the visor would warn about on foot, worst first."""
        out = []
        hp, o2, food, water = sn["hp"], sn["o2"], sn["food"], sn["water"]
        if hp is not None and hp <= 0:
            out.append(("Downed", RED))
        elif hp is not None and hp < 0.3:
            out.append(("Health low", RED))
        if o2 is not None and o2 < 0.25:
            out.append(("Oxygen low", RED))
        bt = sn["temp"]
        if bt is not None and (bt < 34 or bt > 40):
            out.append(("Too cold" if bt < 34 else "Overheating", RED))
        if (sn["rad"] or 0) > 0:
            out.append(("Radiation", RED if sn["rad"] > 1 else AMBER))
        if food is not None and food < 0.25:
            out.append(("Hungry", AMBER))
        if water is not None and water < 0.25:
            out.append(("Thirsty", AMBER))
        if bt is not None and 34 <= bt <= 40 and (bt < 35.5 or bt > 38):
            out.append(("Cold" if bt < 35.5 else "Hot", AMBER))
        if sn["drunk"]:
            out.append(("Drunk", AMBER))
        return out

    # ---------- what the pages ask for ----------
    def sink_level(self, down, alt, now=None):
        """How bad the sink rate is: 0 good, 1 ease off, 2 too fast. A warning comes on at once and stays for
        SINK_HOLD seconds after the last time it was called for, so it doesn't flicker."""
        return self.hold_level("sink", 2 if down > 10 and alt < 100 else 1 if down > 5 else 0, now)

    def drift_level(self, drift, alt, now=None):
        """The same for how fast you're sliding over the ground, which only matters near it."""
        return self.hold_level("drift", 2 if drift > 12 and alt < 30 else 1 if drift > 5 and alt < 60 else 0, now)

    def hold_level(self, what, level, now=None):
        now = time.monotonic() if now is None else now
        for lv in range(1, level + 1):
            self._sink[what, lv] = now
        return max((lv for (k, lv), t in self._sink.items() if k == what and now - t <= self.SINK_HOLD), default=0)

    def approach(self, sh):
        """Coming in to land: {"height" (m, under the gear once it's known where that is), "known", "down" (m/s), "drift"
        (m/s over the ground), "level", "word", "secs" (to the ground, or None)}."""
        sits = (self.cfg.get("gear_heights") or {}).get(sh["class"])
        height, v = max(0.0, sh["ralt"] - (sits or 0)), sh["vsi"]
        drift = math.sqrt(max(0.0, sh["speed"] ** 2 - v * v))
        sink, slide = self.sink_level(max(0.0, -v), height), self.drift_level(drift, height)
        word = "Good" if not (sink or slide) else "Sliding" if slide > sink else "Too fast" if sink == 2 else "Ease off"
        return {"height": height, "known": sits is not None, "down": -v, "drift": drift, "level": max(sink, slide), "slide": slide,
                "word": word, "secs": height / -v if v < -0.3 else None}

    @staticmethod
    def landing(sh):
        """Coming in to land, or just off the ground: gear down and under 500 m."""
        return sh["gear"] in ("DEPLOYED", "DEPLOYING") and not sh["landed"] and sh["ralt"] is not None and sh["ralt"] < 500

    @staticmethod
    def mode_name(sn):
        """What you're doing, as the game has it (5.0): COMBAT, QUANTUM, MINING..."""
        op = (sn.get("operator") or "").replace("_NAVIGATION", "")
        return None if op in ("", "UNSPECIFIED", "INACTIVE") else op.replace("_", " ")

    def leaving(self):
        """In a quantum jump to somewhere else, not a hop round the planet you're at (lining up for a loading dock)."""
        return bool(self.jump and self.jump["state"] == "TRAVELING" and self.jump["start"] > HOP_M)

    def haul_jobs(self):
        """What you're hauling: your contracts, then the cargo run picked on Trade routes."""
        return self.state.hauls.list() + ([self.run_job] if self.run_job else [])

    def cargo_now(self):
        """(the cargo run you're flying, what the CARGO ROUTE key just said), None for either."""
        note = self.run_note
        return cargo_run.current(), note if note and time.time() - note[0] < 25 else None

    @staticmethod
    def contract_bar(c):
        """(how far, its text) for the tracked contract's bar: the SCU delivered when its only objective counts them
        ("Deliver 45/91 SCU of Silicon to..."), else the objectives done."""
        m = c["total"] == 1 and not c["done"] and re.search(r"(\d[\d,]*)\s*/\s*(\d[\d,]*)\s*SCU\b", c["objective"])
        if m:
            got, want = (int(x.replace(",", "")) for x in m.groups())
            if want:
                return min(got / want, 1), f"{got:,} of {want:,} SCU"
        return c["done"] / c["total"], f"{c['done']} of {c['total']} done"

    @staticmethod
    def contract_left(c):
        """(text, colour) for the time left on the tracked contract, or (None, None) with no limit."""
        if c["left"] is None:
            return None, None
        m = int(c["left"] // 60)
        text = "Time's up" if c["left"] <= 0 else f"{m // 60}:{m % 60:02d} hours left" if m >= 60 else f"{m} min left" if m else "Under a minute left"
        return text, RED if m < 5 else AMBER if m < 15 else TEXT

    def hold(self):
        """(the SCU the ship you're in, or were last in, can carry, its name); (0, "") if it isn't known."""
        sh = self.snap and self.snap["ship"]
        cls = (sh and sh["class"]) or self.state.ship_class
        vehicles = (self.read_json(FLEET_SHIPS) or {}).get("data") or {}
        v = vehicles.get(game_live.match_class(cls, vehicles)) if cls else None
        return (int(v.get("scu") or 0), v["short"]) if v else (0, "")

    @staticmethod
    def since(sec):
        return f"{sec:.0f} s ago" if sec < 60 else f"{sec // 60:.0f} min ago"
