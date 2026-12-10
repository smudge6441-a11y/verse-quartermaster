"""While Star Citizen runs: what the SC Log Overlay (the old session HUD) did, without its panel.

  - stats.json: deaths, downs, crimes, top CrimeStat, balance, income and spending for the patch,
    for the cockpit data screen's FLIGHT page (Game.log through gamelog.py, money from telemetry)
  - money.json, sessions.jsonl and cargo.json (gamelog.py): money per session, finished sessions,
    and the cargo you hold for the Trading tab
  - scans.json: mining and salvage scan signatures read off the screen with Windows' own OCR, while
    the data screen's MINING or SALVAGE page asks for them (it touches scan-request)
  - the CrimeStat badge read off the screen, for the highest CrimeStat this patch
  - threat lights: SignalRGB (or OpenRGB) and VIRPIL sticks go amber when you're targeted and red on
    a missile lock or a hit, from the seated ship's warning lights in telemetry
  - the data screen opened when the game starts, and closed a little after it exits

The files are in gamelog.DATA. Settings are "game" in the app's config.json. "enabled" (the page's
Game companion switch) turns all of it on or off; it's off for a new install, and on for a setup
from before it existed. Everything that reads the screen, drives lights or opens other apps is off
unless turned on there too ("signalrgb", "overlay" and "pricecheck" are the page's SignalRGB, Scan
overlay and Price check switches):
  {"game": {"enabled": true, "scans": true, "overlay": true, "crimestat": true, "lights": true, "signalrgb": true,
            "open_datascreen": true, "close_with_game": true}}
The screen reading needs numpy, Pillow and the winrt packages (built into the Windows exe)."""

import collections
import contextlib
import datetime as dt
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import gamelog
from gamelog import DATA, WINDOWS

STATS_FILE = DATA / "stats.json"     # for the cockpit data screen
SCANS_FILE = DATA / "scans.json"     # the scan readings, for its MINING and SALVAGE pages
PRICE_FILE = DATA / "price.json"     # the last price check's card, for the data screen
SCAN_REQUEST = DATA / "scan-request"   # touched by those pages while they're open
CRIMESTAT_FILE = DATA / "crimestat.json"   # the highest CrimeStat CrimeStatReader has seen, per version
# signatures.json comes with the app; a copy in DATA overrides it
_HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SIGNATURES = [DATA / "signatures.json", _HERE / "signatures.json"]
RARITY_COLOURS = {"Common": "C8D0DA", "Uncommon": "44FF44", "Rare": "4DA6FF", "Epic": "C77DFF",
                  "Legendary": "FFA630"}

DEFAULTS = {
    # the whole companion: off, it follows nothing and writes nothing (the page's switch)
    "enabled": False,
    # read mining and salvage scans off the screen, only while the data screen asks (scan-request),
    # naming only these types from signatures.json: ores and salvage, not seeds
    "scans": False, "scan_on_request": True,
    # the scans in a small box over the game (scan_overlay.py), for no data screen: scans while the
    # game runs, whatever the data screen asks; overlay_pos is where it was dragged to
    "overlay": False, "overlay_pos": None,
    # price check (pricecheck.py): hover an item's name in game, press the key, its UEX prices show in
    # the overlay box for a while
    "pricecheck": False, "pricecheck_key": "F8", "scan_types": ["Ship", "Asteroid", "ROC", "FPS", "Salvage"],
    # read the CrimeStat badge off the screen
    "crimestat": False,
    # threat lights (see ThreatLights) and their OpenRGB profiles; "signalrgb" (the page's switch)
    # drives SignalRGB, and turns the threat lights on with it
    "signalrgb": False,
    "lights": False, "rgb_alert_profile": "Alert", "rgb_targeted_profile": "Targeted",
    "rgb_normal_profile": "Default",
    # open the data screen (its Start menu shortcut, "SC Data Screen") when the game starts, unless
    # it's open; once per game start, so closing it keeps it closed
    "open_datascreen": False,
    # open this app's window when the game starts, unless it's open (once per game start)
    "open_window": False,
    # close the data screen and this app's window once the game has been gone CLOSE_AFTER_S
    "close_with_game": False,
    # the patch totals only count from this moment (UTC, ISO), e.g. from a hotfix on the same version
    "patch_reset": None,
}


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


class ThreatLights:
    """The PC's lights as a threat warning, from the seated ship's warning lights:
        MISL lit (missile lock or a missile in the air), or HIT (taking damage, held HIT_HOLD s): red
        RADR lit (an enemy has you targeted; clears when that ship dies): amber
    OpenRGB loads the alert / targeted profile and VIRPIL sticks turn the same colour; when it all
    clears, you leave the seat or telemetry stops, both go back. One worker thread does the switching,
    always to the newest wanted state, so the HUD never waits on a device and a quick hit-then-clear
    can't land out of order. Every MISL change and every lit warning light is logged."""

    LIT = ("MINOR_FLASHING", "MINOR_ON", "MAJOR_FLASHING", "MAJOR_ON")
    HIT_HOLD = 1.5      # s: a hit flashes for well under a second, and we look every 0.5 s

    def __init__(self, cfg):
        """cfg: the settings (DEFAULTS), for OpenRGB's profile names and whether to use SignalRGB."""
        self.profiles = {"alert": cfg["rgb_alert_profile"], "targeted": cfg["rgb_targeted_profile"],
                         "normal": cfg["rgb_normal_profile"]}
        self.level = "normal"      # what update() wants
        self.applied = "normal"    # what the devices show
        self.hit_until = 0.0
        self.last = None
        self.last_lights = ""
        self.wake = threading.Condition()
        try:
            import openrgb_alert
            self.rgb = openrgb_alert.OpenRGB()
        except ImportError:
            self.rgb = None
        try:
            import signalrgb_alert
            self.signal = signalrgb_alert.SignalRGB() if WINDOWS and cfg["signalrgb"] else None
        except ImportError:
            self.signal = None
        self.signal_on = False     # SignalRGB has the alert showing
        try:
            import virpil_leds
            self.sticks = virpil_leds
        except ImportError:     # Windows: no hidraw
            self.sticks = None
        threading.Thread(target=self._worker, name="threat-lights", daemon=True).start()

    @staticmethod
    def annunciators(frame):
        v = frame and frame.get("vehicle")
        return (v and (v.get("state") or {}).get("annunciators")) or {}

    @staticmethod
    def misl(frame):
        return ThreatLights.annunciators(frame).get("misl")

    @staticmethod
    def lit(state):
        return isinstance(state, str) and state.endswith(ThreatLights.LIT)

    @staticmethod
    def lights(frame):
        """Every lit warning light, e.g. 'RADR MINOR_ON, HIT MAJOR_FLASHING'; NOMINAL/OFF left out."""
        return ", ".join(f"{k.upper()} {s}" for k, s in ThreatLights.annunciators(frame).items()
                         if ThreatLights.lit(s))

    def wanted(self, frame, now):
        a = self.annunciators(frame)
        if self.lit(a.get("hit")):
            self.hit_until = now + self.HIT_HOLD
        if not a:                       # out of the seat or no telemetry: no threat
            self.hit_until = 0.0
            return "normal"
        if self.lit(a.get("misl")) or now < self.hit_until:
            return "alert"
        return "targeted" if self.lit(a.get("radr")) else "normal"

    def update(self, frame, now=None):
        state = self.misl(frame)
        if state != self.last:
            self.last = state
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} telemetry: MISL {state or 'none (not seated)'}",
                  flush=True)
        lights = self.lights(frame)
        if lights != self.last_lights:
            self.last_lights = lights
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} telemetry: warning lights: {lights or 'none'}",
                  flush=True)
        level = self.wanted(frame, time.monotonic() if now is None else now)
        if level != self.level:
            with self.wake:
                self.level = level
                self.wake.notify()

    def _worker(self):
        while True:
            with self.wake:
                while self.level == self.applied:
                    self.wake.wait()
                level = self.level
            self.apply(level)

    def apply(self, level):
        ok = []
        # SignalRGB when it runs the lights, else OpenRGB; back through whichever showed the alert
        if self.signal and (self.signal_on or (level != "normal" and self.signal.available())):
            done = self.signal.load(level)
            self.signal_on = level != "normal" or not done
            ok.append("SignalRGB " + ("ok" if done else "FAILED"))
        elif self.rgb:
            ok.append("OpenRGB " + ("ok" if self.rgb.load(self.profiles[level]) else "FAILED"))
        if self.sticks:
            if level == "normal":
                done = self.sticks.restore()
            else:
                done = self.sticks.set_all(self.sticks.RED if level == "alert" else self.sticks.AMBER)
            ok.append(f"sticks {len(done)}")
        self.applied = level
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} lights: {level} ({', '.join(ok) or 'no devices'})",
              flush=True)

    def off(self):
        """At exit: straight back to normal on this thread (the worker is a daemon)."""
        with self.wake:
            self.level = "normal"
        if self.applied != "normal":
            self.apply("normal")


SCAN_REQUEST_S = 15  # the MINING and SALVAGE pages touch SCAN_REQUEST every few seconds


def scan_requested():
    """True while the data screen's MINING or SALVAGE page is open (it touches SCAN_REQUEST)."""
    try:
        return time.time() - SCAN_REQUEST.stat().st_mtime < SCAN_REQUEST_S
    except OSError:
        return False


def load_signatures(types=None):
    """The enabled entries of the first signatures.json found, only of these
    types if given, or []."""
    for path in SIGNATURES:
        try:
            return [e for e in json.loads(path.read_text(encoding="utf-8"))["signatures"]
                    if e.get("enabled", True) and (types is None or e.get("type") in types)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return []


def name_signature(total, sigs):
    """What an RS total can be, as (label, colour, type): 12,720 is Copper x3
    (4,240 each). Several matches (12,000: 3 ROC gems or 4 hand gems) are all given."""
    out = []
    for e in sigs:
        each = e["signature"]
        if each and total % each == 0 and e.get("min_count", 1) <= total // each <= e.get("max_count", 1):
            n = total // each
            out.append((e["name"] if n == 1 else f"{e['name']} x{n}",
                        RARITY_COLOURS.get(e.get("rarity"), "9AA5B4"), e.get("type")))
    return out


# What you're in says what you're scanning for, which settles a total that could be
# several things: ship ores in a mining ship, gems in a ROC, panels in a salvager
ORE_TYPES = {"Ship", "Asteroid"}  # never hidden by what you're in
SHIP_SCANS = [(r"\bROC\b", {"ROC", "FPS"}),  # ground mining (ROC, ROC-DS): its gems and hand gems
              (r"\b(Prospector|MOLE|Golem|Arrastra|Orion)\b", {"Ship", "Asteroid"}),
              (r"\b(Vulture|Reclaimer|Salvation|Fortune)\b", {"Salvage"})]


def scan_focus(ship):
    """The signature types you're most likely scanning for: hand-mining gems on
    foot (ship None), what a mining vehicle or salvage ship is for, or None if your
    ship doesn't tell (a fighter scans anything)."""
    if ship is None:
        return {"FPS"}
    for pattern, types in SHIP_SCANS:
        if re.search(pattern, ship, re.I):
            return types
    return None


# An RS number as the scan markers show it ("12,720"); OCR may put a space after the
# comma, or read the comma as a space
SCAN_NUMBER = re.compile(r"(?<![\d,])(\d{1,3}(?:(?:, ?| )\d{3})+)(?![\d,])")
# Letters OCR mistakes for digits, fixed only inside number-like words
OCR_DIGITS = str.maketrans("OoDQlI|!SBZ", "00001111582")


def ocr_engine():
    """An OCR engine for this thread, or None if there's none (yet)."""
    if not WINDOWS:
        return None
    with contextlib.suppress(Exception):
        from winrt.windows.media.ocr import OcrEngine
        return OcrEngine.try_create_from_user_profile_languages()
    return None


def lower_thread_priority():
    """Below normal for the calling thread: the game comes first."""
    if WINDOWS:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
    else:
        with contextlib.suppress(OSError, AttributeError):  # Linux: nice is per thread
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)


class MiningScanner:
    """Reads the RS signature numbers of mining scans off the screen with Windows'
    built-in OCR and names them from signatures.json. No setup: it only looks
    while Star Citizen is the window in front, at the middle 16:9 of it above the
    cockpit dashboard, with our own panel blanked out so it never reads itself.

    The marker digits are tiny (about 11 px at 1440p), too small for OCR over the
    whole view, so the markers' boxes are found first, by shape rather than
    colour as ships' HUDs differ in colour, and each is zoomed in on and read
    several ways. A marker's number counts when most of those readings agree on
    it, and stays HOLD_S after it was last seen. A total that could be several
    things is settled by what you're in, when that tells (scan_focus)."""

    INTERVAL_S = 1.0
    HOLD_S = 10
    VOTE_S = 6  # readings of a marker add up over this long
    AREA = (0.04, 0.70)  # top and bottom of the area read, as parts of the window height
    MAX_BOXES = 12  # boxes read per pass

    def __init__(self, exclude, types=None, ship=lambda: None):
        self.exclude = exclude  # () -> screen rect (x0, y0, x1, y1) to blank, or None
        self.ship = ship  # () -> the ship you're in, None on foot
        self.sigs = load_signatures(types)
        self.seen = {}  # total -> monotonic time last seen (confirmed)
        self.tracks = []  # markers being read: [x, y, deque of (time, total) readings]
        self.stop_event = threading.Event()
        self.thread = None
        self.lock = threading.Lock()

    why_not = None   # why available() said no last time, for the log

    @staticmethod
    def available():
        if not WINDOWS:
            return False
        try:
            import numpy  # noqa: F401  (the box finder)
            from PIL import Image, ImageGrab  # noqa: F401  (the capture: without it no scan could ever be read)
            import winrt.windows.graphics.imaging  # noqa: F401
            import winrt.windows.storage.streams  # noqa: F401
            from winrt.windows.media.ocr import OcrEngine
            if OcrEngine.try_create_from_user_profile_languages() is None:
                MiningScanner.why_not = "Windows has no OCR language for your profile"
                return False
            return True
        except Exception as e:
            MiningScanner.why_not = f"{e.__class__.__name__}: {str(e).strip().splitlines()[0] if str(e).strip() else ''}"
            return False

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        with self.lock:
            self.seen.clear()

    def readings(self, limit=4):
        """The current scans, newest first: [(total, [(label, colour, type), ...])]. More than one
        name means the total could be any of them."""
        now = time.monotonic()
        with self.lock:
            totals = [t for t, at in sorted(self.seen.items(), key=lambda kv: -kv[1]) if now - at < self.HOLD_S]
        ship = self.ship()
        focus = scan_focus(ship)
        out = []
        for total in totals[:limit]:
            names = name_signature(total, self.sigs)
            if ship is not None and "FPS" not in (focus or ()):  # hand gems: on foot or ground mining
                names = [n for n in names if n[2] != "FPS"]
            if "ROC" not in (focus or ()):  # ROC gems: only in a ROC
                names = [n for n in names if n[2] != "ROC"]
            # 16,000 in a Prospector is Savrilium x5, not 4 ROC gems; an ore is never
            # dropped this way, in case the log hasn't caught the ship you're in
            if len(names) > 1 and focus and (likely := [n for n in names if n[2] in focus or n[2] in ORE_TYPES]):
                names = likely
            out.append((total, names))
        return out

    def markup(self):
        parts = []
        for total, names in self.readings():
            if len(names) == 1:
                parts.append("{#%s}%s{/}" % (names[0][1], names[0][0]))
            elif names:  # can't tell which: all of them, in yellow
                parts.append("{#FFE040}%s{/}" % " / ".join(n for n, _, _ in names[:3]))
        return "   ".join(parts)

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive() and not self.stop_event.is_set())

    def _run(self):
        import asyncio

        lower_thread_priority()
        engine = None
        loop = asyncio.new_event_loop()
        saved = 0
        problem = None
        try:
            while not self.stop_event.wait(self.INTERVAL_S):
                if engine is None:  # can fail just after login: keep trying
                    engine = ocr_engine()
                    if engine is None:
                        continue
                img = None
                try:
                    img = self._grab()
                    markers = self._read(loop, engine, img) if img else []
                except Exception as e:
                    markers = []
                    if repr(e) != problem:  # said once, not every second
                        problem = repr(e)
                        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} mining scans: {problem}", flush=True)
                now = time.monotonic()
                totals = self._settle(markers, now)
                # the latest capture with a reading, for checking misreads (totals can
                # outlast the capture: they add up over VOTE_S, and SC may not be in front)
                if totals and img is not None and markers and now - saved > 15:
                    saved = now
                    with contextlib.suppress(OSError):
                        DATA.mkdir(parents=True, exist_ok=True)
                        img.save(DATA / "last-scan.png")
                        (DATA / "last-scan.txt").write_text(" ".join(f"{t:,}" for t in sorted(totals)) + "\n")
                with self.lock:
                    for t in totals:
                        self.seen[t] = now
        finally:
            loop.close()

    def _grab(self):
        """The middle 16:9 of Star Citizen's window above the dashboard (AREA) if
        it's in front, else None."""
        if not WINDOWS:
            return None
        import ctypes
        from ctypes import wintypes
        from PIL import ImageDraw, ImageGrab

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd or not window_is_sc(hwnd):
            return None
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        w, h = rect.right, rect.bottom
        if w < 100 or h < 100:
            return None
        cw = min(w, h * 16 // 9)
        self.window_h = h  # the marker boxes' size goes by it
        x0, y0 = origin.x + (w - cw) // 2, origin.y + int(h * self.AREA[0])
        ch = int(h * self.AREA[1]) - int(h * self.AREA[0])
        # ImageGrab's all_screens picture starts at the virtual screen's corner
        vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        img = ImageGrab.grab(bbox=(x0 - vx, y0 - vy, x0 - vx + cw, y0 - vy + ch), all_screens=True)
        if (r := self.exclude()):
            ImageDraw.Draw(img).rectangle((r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0), fill=(0, 0, 0))
        return img

    def _read(self, loop, engine, img):
        """[(x, y, Counter of RS total: readings)] for each marker box in img, the
        totals being ones that name something in signatures.json."""
        from PIL import Image, ImageOps

        img = img.convert("RGB")
        markers = []
        for x0, y0, x1, y1 in self._boxes(img)[:self.MAX_BOXES]:
            # without the pin icon on the left, which OCR reads as a 1 (7,200 for 17,200);
            # where it ends varies with the box, so cut at two places
            h = y1 - y0
            readings = collections.Counter()
            for skip in (1.5, 1.1):
                crop = img.crop((int(x0 + skip * h), y0 - 3, x1 + 3, y1 + 3))
                grey = ImageOps.autocontrast(crop.convert("L"), cutoff=2)
                # the ways of reading it that got the test captures right: (picture, scale, border).
                # Windows' OCR often sees no text at all in these digits below 6 times their size,
                # and red keeps the white digits apart from a coloured box
                red = ImageOps.autocontrast(crop.getchannel("R"), cutoff=2)
                ways = ((grey, 6, 40), (grey, 8, 40), (red, 8, 40), (red, 10, 40), (grey, 12, 60))
                for variant, scale, border in ways:
                    zoomed = variant.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
                    padded = Image.new(zoomed.mode, (zoomed.width + 2 * border, zoomed.height + 2 * border))
                    padded.paste(zoomed, (border, border))
                    for line in self._ocr(loop, engine, padded):
                        readings.update(self._totals(line.text))
            if readings:
                markers.append(((x0 + x1) / 2, (y0 + y1) / 2, readings))
        return markers

    def _settle(self, markers, now):
        """The totals confirmed now. A marker's readings add up over VOTE_S, as
        Windows' OCR often gets these tiny digits right in only one or two of a
        pass's readings; the marker is followed by where it is on screen. Only a
        total most of them agree on counts: a 1/7 or 3/8 mix-up can turn one real
        signature into another (4,210 Quartz, 4,270 Iron), and a tie is a guess."""
        reach = getattr(self, "window_h", 1440) * 0.05  # how far a marker may move between passes
        for x, y, readings in markers:
            track = min(self.tracks, key=lambda t: abs(t[0] - x) + abs(t[1] - y), default=None)
            if track is None or abs(track[0] - x) + abs(track[1] - y) > reach:
                track = [x, y, collections.deque()]
                self.tracks.append(track)
            track[0], track[1] = x, y
            track[2].extend((now, t) for t, n in readings.items() for _ in range(n))
        totals = set()
        for track in self.tracks:
            while track[2] and now - track[2][0][0] > self.VOTE_S:
                track[2].popleft()
            ranked = collections.Counter(t for _, t in track[2]).most_common(2)
            if ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > 1.5 * ranked[1][1]):
                totals.add(ranked[0][0])
        self.tracks = [t for t in self.tracks if t[2]]
        return totals

    def _boxes(self, img):
        """Where scan markers may be: small straight-edged boxes brighter than
        what's behind them, as (x0, y0, x1, y1), whatever their colour."""
        import numpy as np
        from PIL import Image, ImageFilter

        grey = img.convert("L")
        background = np.asarray(grey.filter(ImageFilter.BoxBlur(30)), dtype=np.int16)
        # 12: some markers' see-through boxes are only a little brighter than space
        raised = np.asarray(grey, dtype=np.int16) - background > 12
        # close the holes the digits' dark outlines leave in the box
        closed = Image.fromarray(raised.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5)).filter(
            ImageFilter.MinFilter(5))
        raised = np.asarray(closed) > 0
        # follow each row's runs down the image; a box's runs keep the same ends
        done, open_ = [], []  # [x0, x1, y0, y1]
        for y in range(raised.shape[0]):
            edges = np.diff(np.concatenate(([0], raised[y].astype(np.int8), [0])))
            runs = [(s, e) for s, e in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
                    if 30 <= e - s <= 500]
            still = []
            for s, e in runs:
                for o in open_:
                    if o[3] == y - 1 and abs(o[0] - s) <= 3 and abs(o[1] - e) <= 3:
                        o[3] = y
                        still.append(o)
                        break
                else:
                    still.append([s, e, y, y])
            done += [o for o in open_ if o not in still]
            open_ = still
        lo, hi = getattr(self, "window_h", 1440) * 0.008, getattr(self, "window_h", 1440) * 0.035
        return [(int(x0), y0, int(x1), y1 + 1) for x0, x1, y0, y1 in done + open_
                if lo <= y1 - y0 + 1 <= hi and 2.5 <= (x1 - x0) / (y1 - y0 + 1) <= 12]

    def _totals(self, text):
        """The RS totals in a line of OCR text that are real signatures."""
        text = " ".join(w.translate(OCR_DIGITS) if sum(c.isdigit() for c in w) >= 2 else w for w in text.split())
        return {t for m in SCAN_NUMBER.finditer(text)
                if name_signature(t := int(re.sub(r"\D", "", m[1])), self.sigs)}

    @staticmethod
    def _ocr(loop, engine, img):
        """The OCR's lines of text in img (Windows' OCR)."""
        from PIL import Image
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter

        r, g, b = img.convert("RGB").split()
        writer = DataWriter()
        writer.write_bytes(Image.merge("RGBA", (b, g, r, Image.new("L", img.size, 255))).tobytes())  # BGRA
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                        img.width, img.height, BitmapAlphaMode.PREMULTIPLIED)
        return loop.run_until_complete(engine.recognize_async(bitmap)).lines


class CrimeStatReader:
    """Reads the CrimeStat badge (a number over "CRIME", bottom left of the
    view) off the screen with Windows' OCR, as the log only says a CrimeStat went
    up, never to what. Keeps the highest seen per version in CRIMESTAT_FILE, so
    it stays once the badge is gone. Only looks while Star Citizen is in front;
    a level counts once two passes in a row agree on it."""

    INTERVAL_S = 3.0
    # the area read, as parts of the window height: the badge sits at the left
    # edge, about 0.84-0.95 of the way down at 1440p
    WIDTH = 0.15
    AREA = (0.78, 0.99)

    def __init__(self, version):
        self.version = version  # () -> the version being played, e.g. "4.10"
        self.best = {}
        with contextlib.suppress(OSError, ValueError):
            self.best = json.loads(CRIMESTAT_FILE.read_text())
        self.last = None  # the previous pass's reading
        self.stop_event = threading.Event()
        self.thread = None

    def highest(self, version):
        return self.best.get(version or "", 0)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _run(self):
        import asyncio

        lower_thread_priority()
        engine = None
        loop = asyncio.new_event_loop()
        try:
            while not self.stop_event.wait(self.INTERVAL_S):
                if engine is None:
                    engine = ocr_engine()
                    if engine is None:
                        continue
                try:
                    img = self._grab()
                    level = self._read(loop, engine, img) if img else None
                except Exception:
                    img, level = None, None
                if level and level == self.last:
                    self._record(level, img)
                self.last = level
        finally:
            loop.close()

    def _grab(self):
        """The bottom-left corner of Star Citizen's window if it's in front, else None."""
        if not WINDOWS:
            return None
        import ctypes
        from ctypes import wintypes
        from PIL import ImageGrab

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd or not window_is_sc(hwnd):
            return None
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        h = rect.bottom
        if rect.right < 100 or h < 100:
            return None
        x0, y0 = origin.x, origin.y + int(h * self.AREA[0])
        vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        return ImageGrab.grab(bbox=(x0 - vx, y0 - vy, x0 - vx + int(h * self.WIDTH),
                                    origin.y - vy + int(h * self.AREA[1])), all_screens=True)

    @classmethod
    def _read(cls, loop, engine, img):
        """The CrimeStat level on the badge in img (1-5), or None if there's no badge."""
        img = img.convert("RGB")
        if (level := cls._read_digit(loop, engine, img)):
            return level
        # the badge as captured: OCR reads it whole on a plain dark background
        lines = [line.text for line in MiningScanner._ocr(loop, engine, img)]
        if any("CRIME" in t.upper() for t in lines):
            for t in lines:
                if (m := re.fullmatch(r"\W*([1-5])\W*", t.upper().translate(OCR_DIGITS))):
                    return int(m[1])
        return None

    @staticmethod
    def _read_digit(loop, engine, img):
        """The badge's white digit, found as white ringed by the badge's red. Over
        the game's ever-changing backdrop OCR misses the badge read whole, and one
        lone small digit too, so the digit is cut out, enlarged and read three
        times in a row ("555"); most of the three must agree."""
        import numpy as np
        from PIL import Image, ImageFilter

        a = np.asarray(img, dtype=np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        red = (r > 150) & (r - g > 60) & (r - b > 80)
        white = a.min(axis=2) > 200
        reach = 25

        def red_within(axis, ahead):
            """Red within reach px of each pixel, one way along axis."""
            flipped = np.flip(red, axis) if ahead else red
            cs = np.cumsum(flipped, axis=axis, dtype=np.int32)
            shifted = np.zeros_like(cs)
            if axis == 1:
                shifted[:, reach + 1:] = cs[:, :-reach - 1]
                before = np.zeros_like(cs)
                before[:, 1:] = cs[:, :-1]
            else:
                shifted[reach + 1:] = cs[:-reach - 1]
                before = np.zeros_like(cs)
                before[1:] = cs[:-1]
            out = before - shifted > 0  # red in the reach px before this one
            return np.flip(out, axis) if ahead else out

        inside = white & red_within(1, False) & red_within(1, True) & red_within(0, False) & red_within(0, True)
        if inside.sum() < 15:
            return None
        ys, xs = np.nonzero(inside)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        if y1 - y0 < 6 or x1 - x0 > 2 * (y1 - y0):  # not digit-shaped
            return None
        glyph = Image.fromarray(np.where(white[y0:y1, x0:x1], 0, 255).astype(np.uint8))
        s = max(1, 90 // glyph.height)
        glyph = glyph.resize((glyph.width * s, glyph.height * s), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.5))
        gap = glyph.width // 2
        canvas = Image.new("L", (glyph.width * 3 + gap * 4, glyph.height + 120), 255)
        for i in range(3):
            canvas.paste(glyph, (gap + i * (glyph.width + gap), 60))
        text = "".join(line.text for line in MiningScanner._ocr(loop, engine, canvas))
        digits = collections.Counter(c for c in text.upper().translate(OCR_DIGITS) if c in "12345")
        if digits and (top := digits.most_common(1)[0])[1] >= 2:
            return int(top[0])
        return None

    def _record(self, level, img):
        version = self.version()
        if not version or level <= self.best.get(version, 0):
            return
        self.best = self.best | {version: level}
        with contextlib.suppress(OSError):
            DATA.mkdir(parents=True, exist_ok=True)
            CRIMESTAT_FILE.write_text(json.dumps(self.best))
            img.save(DATA / "last-crimestat.png")  # for checking a misread
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} CrimeStat {level} seen: highest on {version}", flush=True)


def window_is_sc(hwnd):
    """True if the window belongs to StarCitizen.exe."""
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wintypes.HANDLE
    proc = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not proc:
        return False
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        ok = k32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(size))
        return bool(ok) and buf.value.lower().endswith("\\starcitizen.exe")
    finally:
        k32.CloseHandle(proc)


def windows_cache_build(pid):
    """Whether this StarCitizen.exe is the RSI Launcher's windowless cache build
    (-PSOCacheGen, after an install or patch) rather than the game. Reads only the
    command line; if Windows won't give it, it's taken to be the game."""
    import ctypes
    from ctypes import wintypes

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

    k32, ntdll = ctypes.windll.kernel32, ctypes.windll.ntdll
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                                ctypes.POINTER(wintypes.ULONG)]
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        buf, size = ctypes.create_string_buffer(65536 + 64), wintypes.ULONG()
        if ntdll.NtQueryInformationProcess(handle, 60, buf, len(buf), ctypes.byref(size)):  # ProcessCommandLineInformation
            return False
        line = UNICODE_STRING.from_buffer(buf)
        if not line.Buffer:
            return False
        return "-psocachegen" in ctypes.wstring_at(line.Buffer, line.Length // 2).lower().split()
    finally:
        k32.CloseHandle(handle)


def windows_sc_running():
    """Whether the game (StarCitizen.exe, not its cache build) is running, via a Toolhelp
    process snapshot (no console window flashing up, unlike calling tasklist)."""
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snap in (None, wintypes.HANDLE(-1).value):
        return False
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == "starcitizen.exe" and not windows_cache_build(entry.th32ProcessID):
                return True
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
        return False
    finally:
        k32.CloseHandle(snap)


DATASCREEN_LINK = Path(os.environ.get("APPDATA", Path.home())) / "Microsoft/Windows/Start Menu/Programs/SC Data Screen.lnk"


def open_datascreen():
    """Start the cockpit data screen from its Start menu shortcut, unless its window is already open.
    Returns what happened, for the log."""
    if not WINDOWS:
        return None
    import ctypes
    if ctypes.windll.user32.FindWindowW(None, "SC Data Screen"):
        return "data screen: already open"
    if not DATASCREEN_LINK.exists():
        return f"data screen: no shortcut at {DATASCREEN_LINK}"
    try:
        os.startfile(str(DATASCREEN_LINK))
    except OSError as e:
        return f"data screen: couldn't start ({e})"
    return "data screen: opened"


CLOSE_AFTER_S = 15   # SC gone this long (not a quick restart): close the apps that came with it


def close_game_apps():
    """Close the data screen (its QUIT command) and this app's window (the app itself keeps running), if
    they're open. Returns what happened, for the log."""
    if not WINDOWS:
        return None
    import ctypes
    u32, done = ctypes.windll.user32, []
    if u32.FindWindowW(None, "SC Data Screen"):
        with contextlib.suppress(OSError):
            Path(os.environ.get("TEMP", ".")).joinpath("sc_datascreen_page.txt").write_text("QUIT")
            done.append("data screen")
    for h in app_windows():
        u32.PostMessageW(h, 0x0010, 0, 0)   # WM_CLOSE
        done.append("Verse Quartermaster")
    return ("closed with the game: " + ", ".join(done)) if done else None


def app_windows():
    """This app's open windows: the browser app windows whose title starts "Verse Quartermaster" (the
    page's title is "Verse Quartermaster by ...")."""
    if not WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes
    u32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if u32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(hwnd, buf, 256)
            if buf.value.startswith("Verse Quartermaster"):
                found.append(hwnd)
        return True

    u32.EnumWindows(each, 0)
    return found


# ---------------------------------------------------------------- moving in from the SC Log Overlay

OLD_DATA = Path(os.environ.get("APPDATA") or Path.home()) / "sc-log-overlay" if WINDOWS else \
    Path.home() / ".local/share/sc-log-overlay"
# What the overlay kept that's worth keeping: history, the cargo you hold, caches that save work
MOVE_IN = ("money.json", "sessions.jsonl", "cargo.json", "cargo-names.json", "crimestat.json", "backups.json",
           "places.json", "crew-ships.json", "unknown-places.tsv", "signatures.json")


def move_in():
    """Copy the SC Log Overlay's files into DATA, once (each only if we don't have it yet). The
    overlay's folder is left as it was. Returns the names copied."""
    import shutil
    done = []
    if not OLD_DATA.is_dir():
        return done
    for name in MOVE_IN:
        src, dest = OLD_DATA / name, DATA / name
        if src.is_file() and not dest.exists():
            with contextlib.suppress(OSError):
                DATA.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                done.append(name)
    return done


# ---------------------------------------------------------------- the loop

class Companion:
    """Follows the game every TICK_S on a thread of its own (started by the server). cfg is the
    app's Config: its "game" entry holds the settings (DEFAULTS)."""

    TICK_S = 0.5

    def __init__(self, cfg, live):
        self.app_cfg = cfg
        self.live = live              # game_live.LIVE: the telemetry connection the tabs use too
        self.session = gamelog.Session()
        self.tail = None
        self.patch = None             # totals for earlier sessions on this version
        self.ticks = 0
        self.sc_seen = False
        self.sc_gone_at = None
        self.scanner = None
        self.scanner_note = None
        self.crimestat = None
        self.threat = None
        self.money_hist = gamelog.load_money()
        self.money_key = None         # this session's key in money.json
        self.money_base = self.money_prior = (0, 0)
        self.money_now = None         # (income, spent) this session
        self.cargo_prices = gamelog.CargoPrices()
        self.cargo_ledger = gamelog.CargoLedger()
        self._stats = self._scans = None
        self._scans_at = 0.0
        self.thread = None
        self.stop_event = threading.Event()
        self.open_window = None       # () -> opens this app's window; set by quartermaster.main
        self.paused = False           # turned off on the page: tidied up, waiting to be turned on
        self.threat_with = None       # whether self.threat was made to use SignalRGB
        self.overlay = None           # scan_overlay.ScanOverlay, made when it's first turned on
        self.items = None             # () -> the item finder's items or None; set by the server
        self.pricer = None            # pricecheck.PriceCheck while price check is on
        self.price_card, self.price_until = None, 0.0
        game = cfg.get("game")
        if isinstance(game, dict) and "enabled" not in game:
            # set up before the switches: it was on, and its lights were SignalRGB's
            game["enabled"] = True
            game.setdefault("signalrgb", bool(game.get("lights")))
            cfg.save()

    @property
    def cfg(self):
        return DEFAULTS | (self.app_cfg.get("game") or {})

    def start(self):
        if self.thread:
            return
        if (moved := move_in()):
            log(f"moved in from the SC Log Overlay: {', '.join(moved)}")
            self.money_hist = gamelog.load_money()
        gamelog.load_places()
        gamelog.load_crew_ships()
        threading.Thread(target=gamelog.refresh_places, daemon=True).start()   # weekly
        self.thread = threading.Thread(target=self._run, name="game-companion", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(5)
        self.pause()

    def pause(self):
        """This session into the history, lights back to normal and the screen readers stopped."""
        gamelog.save_history(self.session)
        if self.threat:
            self.threat.off()
            self.threat = None
        self._scans = None            # the overlay hides
        self.price_card = None
        if self.pricer:
            self.pricer.stop()
            self.pricer = None
        for reader in (self.scanner, self.crimestat):
            if reader:
                reader.stop()

    def set_switches(self, p):
        """The page's switches: {"enabled": bool, "signalrgb": bool, "overlay": bool}, any of them."""
        game = dict(self.app_cfg.get("game") or {})
        for k in ("enabled", "signalrgb", "overlay", "pricecheck"):
            if isinstance(p.get(k), bool):
                game[k] = p[k]
        self.app_cfg["game"] = game
        self.app_cfg.save()

    def _run(self):
        while not self.stop_event.wait(self.TICK_S):
            try:
                self.tick()
            except Exception as e:   # one bad tick (a log line, a file) mustn't stop it for good
                import traceback
                log(f"game companion: {e!r}")
                traceback.print_exc()
                self.stop_event.wait(5)

    def follow_log(self):
        """Read the Game.log of the channel played last (LIVE, PTU...), starting over at a new one."""
        import game_live
        path = game_live.current_log()
        if not path:
            return
        path = Path(path)
        if self.tail is None or path != gamelog.GAME_LOG:
            if self.tail is not None:
                gamelog.save_history(self.session)
            gamelog.set_game_log(path)
            self.tail = gamelog.LogTail(path)
            self.session, self.patch = gamelog.Session(), None

    def tick(self):
        cfg = self.cfg
        if not cfg["enabled"]:
            if not self.paused:
                self.paused = True
                self.pause()
                log("game companion: off")
            return
        if self.paused:
            self.paused = False
            log("game companion: on")
        if self.ticks % 6 == 0:       # every ~3 s
            self.follow_log()
        self.ticks += 1
        if self.tail is None:
            return
        new, lines = self.tail.read_lines()
        if new:
            gamelog.save_history(self.session)
            self.session, self.patch = gamelog.Session(), None
        for line in lines:
            self.session.feed(line)
        if self.patch is None and self.session.version:
            self.patch = gamelog.patch_totals(self.session.version, cfg.get("patch_reset"))
        self.update_money()
        if self.session.cargo_events:
            self.cargo_ledger.apply(gamelog.GAME_LOG.parent.name, self.session.cargo_events)
            self.session.cargo_events.clear()   # counted (apply skips repeats anyway)
        if self.ticks % 20 == 0:      # every ~10 s
            self.name_cargo()
        frame = self.frame()
        lights = cfg["lights"] or cfg["signalrgb"]
        if self.threat and (not lights or self.threat_with != cfg["signalrgb"]):
            self.threat.off()      # turned off, or SignalRGB switched: made again below
            self.threat = None
        if lights and self.threat is None and WINDOWS:
            self.threat, self.threat_with = ThreatLights(cfg), cfg["signalrgb"]
        if self.threat:
            self.threat.update(frame)
        if self.ticks % 6 == 1:       # every ~3 s
            self.watch_game(cfg)
        if self.sc_seen:
            self.write_stats()
        self.write_scans()
        if (cfg["overlay"] or cfg["pricecheck"]) and self.overlay is None and WINDOWS:
            self.make_overlay(cfg)
        if cfg["pricecheck"] and self.pricer is None and self.overlay and self.items:
            import pricecheck
            self.pricer = pricecheck.PriceCheck(self.items, self.overlay.rect, self.show_price,
                                                cfg["pricecheck_key"])
            log(f"price check: on ({cfg['pricecheck_key']})")
        elif not cfg["pricecheck"] and self.pricer:
            self.pricer.stop()
            self.pricer, self.price_card = None, None

    def watch_game(self, cfg):
        """The game starting and stopping: the data screen, and the screen readers."""
        running = windows_sc_running() if WINDOWS else False
        if running and not self.sc_seen and cfg["open_datascreen"]:
            if (note := open_datascreen()):
                log(note)          # the game just started: bring up the cockpit screen
        if running and not self.sc_seen and cfg["open_window"] and self.open_window:
            if app_windows():
                log("window: already open")
            else:
                self.open_window()
                log("window: opened with the game")
        if running:
            self.sc_gone_at = None
        elif self.sc_seen:
            self.sc_gone_at = time.monotonic()   # the game just closed
            gamelog.save_history(self.session)
        if self.sc_gone_at and time.monotonic() - self.sc_gone_at > CLOSE_AFTER_S:
            self.sc_gone_at = None
            if cfg["close_with_game"] and (note := close_game_apps()):
                log(note)
        self.sc_seen = running
        scans = cfg["scans"] or cfg["overlay"]
        if self.scanner is None and scans and running:
            self.make_scanner(cfg)   # Windows' OCR can be not ready yet just after login
        if self.scanner:
            if running and scans and (cfg["overlay"] or not cfg["scan_on_request"] or scan_requested()):
                self.scanner.start()
            else:
                self.scanner.stop()
        if self.crimestat is None and cfg["crimestat"] and running and MiningScanner.available():
            self.crimestat = CrimeStatReader(lambda: self.session.version)
        if self.crimestat:
            if running and cfg["crimestat"]:
                self.crimestat.start()
            else:
                self.crimestat.stop()

    def make_scanner(self, cfg):
        if MiningScanner.available():
            # the overlay's spot is blanked, so its own numbers are never read back as scans
            self.scanner = MiningScanner(lambda: self.overlay and self.overlay.rect(), cfg["scan_types"],
                                         lambda: self.session.ship)
            note = "scans: Windows OCR ready"
        else:
            note = f"scans: Windows OCR not available yet ({MiningScanner.why_not}), trying again"
        if note != self.scanner_note:
            self.scanner_note = note
            log(note)

    def make_overlay(self, cfg):
        try:
            import scan_overlay
        except ImportError as e:      # no Tk in this build
            log(f"scan overlay: can't show it ({e})")
            self.overlay = False
            return
        self.overlay = scan_overlay.ScanOverlay(self.overlay_state, cfg["overlay_pos"], self.save_overlay_pos)
        log("scan overlay: ready")

    def show_price(self, card):
        """A price check's card (pricecheck.PriceCheck), shown in the overlay for pricecheck.SHOW_S."""
        import pricecheck
        self.price_card, self.price_until = card, time.monotonic() + pricecheck.SHOW_S
        write_json(PRICE_FILE, {"at": time.time(), "show_s": pricecheck.SHOW_S, "card": card})
        if card.get("name"):
            log(f"price check: {card['name']}" + (" (closest match)" if card.get("closest") else ""))

    def overlay_state(self):
        """What the overlay shows while the game runs: a price check's card for a while, else the scans
        if the scan overlay is on, else nothing (hidden)."""
        cfg = self.cfg
        if not (cfg["enabled"] and self.sc_seen):
            return None
        if self.price_card and time.monotonic() < self.price_until:
            return {"price": self.price_card}
        if cfg["overlay"] and self._scans:
            return self._scans
        return None

    def save_overlay_pos(self, pos):
        game = dict(self.app_cfg.get("game") or {})
        game["overlay_pos"] = list(pos)
        self.app_cfg["game"] = game
        self.app_cfg.save()

    def frame(self):
        """The newest telemetry frame, or None (no telemetry, or the game's gone)."""
        try:
            return self.live.frame()
        except Exception:
            return None

    def update_money(self):
        """This session's income and spending from the telemetry's tally, kept in money.json.
        A restarted app carries on from what that file has for the session."""
        s = self.session
        if not s.start or not s.version:
            return
        self.live._ensure()
        m = self.live.tel.money
        key = f"{gamelog.GAME_LOG.parent.name}/{s.start.isoformat()}"
        if key != self.money_key:
            prior = self.money_hist.get(key, {})
            self.money_key, self.money_now = key, None
            self.money_prior = (prior.get("income", 0), prior.get("spent", 0))
            self.money_base = (m.income, m.spent)
        now = (self.money_prior[0] + m.income - self.money_base[0],
               self.money_prior[1] + m.spent - self.money_base[1])
        if now != self.money_now:
            if self.money_now is not None or now != self.money_prior or key not in self.money_hist:
                self.money_hist[key] = {"version": s.version, "income": now[0], "spent": now[1],
                                        "end": dt.datetime.now(dt.timezone.utc).isoformat()}
                try:
                    gamelog.save_money(self.money_hist)
                except OSError as e:
                    log(f"money.json: {e}")
            self.money_now = now

    def money_totals(self):
        """(income, spent, this session's income) for the patch, or None if telemetry has never
        reported money on this version."""
        s = self.session
        reset = self.cfg.get("patch_reset")
        income = spent = 0
        seen = False
        for key, e in self.money_hist.items():
            if e.get("version") != s.version or key == self.money_key:
                continue
            if reset and e.get("end", "") < reset:
                continue
            income, spent, seen = income + e["income"], spent + e["spent"], True
        now = self.money_now
        if now is None and not seen:
            return None
        now = now or (0, 0)
        if reset and s.start and s.start < dt.datetime.fromisoformat(reset):
            now = (0, 0)   # reset mid-session: what this session made so far doesn't carry over
        if not (income + now[0] or spent + now[1]):
            return None
        return income + now[0], spent + now[1], now[0]

    def name_cargo(self):
        """Name the lots in the cargo record (the log only gives a GUID) for the Trading tab."""
        ledger, cp = self.cargo_ledger, self.cargo_prices
        ch = ledger.load().get(gamelog.GAME_LOG.parent.name, {})
        unnamed = [(key.split("|", 1)[0], lot, "buy") for key, lot in ch.get("lots", {}).items() if not lot.get("name")]
        unnamed += [(t["guid"], t, t["side"]) for t in ch.get("trades", []) if not t.get("name")]
        if not unnamed:
            return
        cp.refresh()   # UEX prices, in the background, at most hourly
        changed = False
        for guid, lot, side in unnamed:
            if (named := cp.name(guid, lot, side)):
                lot["commodity_id"], lot["name"], changed = named[0], named[1], True
        if changed:
            with contextlib.suppress(OSError):
                ledger.save()

    def balance(self):
        f = self.frame()
        a = f and f["actor"] and f["actor"]["state"]
        return a["uec_balance"] or None if a else None

    def income_rate(self):
        """This session's income per hour, once it's played 10 minutes and earned something."""
        secs = self.session.duration(dt.datetime.now(dt.timezone.utc))
        if not self.money_now or not self.money_now[0] or secs < 600:
            return None
        return round(self.money_now[0] * 3600 / secs)

    def patch_now(self):
        s, p = self.session, self.patch or {}
        now = dt.datetime.now(dt.timezone.utc)
        reset = self.cfg.get("patch_reset")
        if reset and s.start and s.start < dt.datetime.fromisoformat(reset):
            s = gamelog.Session()  # reset mid-session: this session's counts so far don't carry over
        return {"downs": p.get("downs", 0) + s.downs, "deaths": p.get("deaths", 0) + s.deaths,
                "earned": p.get("earned", 0) + s.earned, "crimes": p.get("crimes", 0) + s.crimes,
                "seconds": p.get("seconds", 0) + s.duration(now),
                "top_cs": self.crimestat.highest(self.session.version) if self.crimestat else
                json_get(CRIMESTAT_FILE, {}).get(self.session.version or "", 0)}

    def reset_patch(self):
        """Start this patch's totals and top CrimeStat from now."""
        game = dict(self.app_cfg.get("game") or {})
        game["patch_reset"] = dt.datetime.now(dt.timezone.utc).isoformat()
        self.app_cfg["game"] = game
        self.app_cfg.save()
        self.patch = None
        version = self.session.version
        # no version yet (game not running): clear them all, the next patch starts clean
        best = {k: v for k, v in json_get(CRIMESTAT_FILE, {}).items() if version and k != version}
        with contextlib.suppress(OSError):
            CRIMESTAT_FILE.write_text(json.dumps(best))
        if self.crimestat:
            self.crimestat.best = best
        log("patch stats reset")

    def write_stats(self):
        """The numbers as JSON (STATS_FILE) for the cockpit data screen, when they change; "at" is when."""
        p = self.patch_now()
        income, spent, session = self.money_totals() or (0, 0, 0)
        stats = {"deaths": p["deaths"], "downs": p["downs"], "crimes": p["crimes"], "top_cs": p["top_cs"],
                 "balance": self.balance(), "income": income, "spent": spent, "session_income": session,
                 "rate": self.income_rate(), "sales": p["earned"], "version": self.session.version}
        if stats != self._stats:
            self._stats = stats
            write_json(STATS_FILE, stats | {"at": dt.datetime.now(dt.timezone.utc).isoformat()})

    def write_scans(self):
        """The scan readings as JSON (SCANS_FILE) for the data screen, when they change and every 5 s
        (a file that stops changing means we've stopped): whether we're reading, the ship, and each
        total with its names."""
        on = bool(self.scanner and self.scanner.running)
        scans = {"scanning": on, "available": self.scanner is not None, "ship": self.session.ship,
                 "readings": [{"total": t, "names": [list(n) for n in names]}
                              for t, names in (self.scanner.readings(8) if on else [])]}
        if scans != self._scans or time.monotonic() - self._scans_at > 5:
            self._scans, self._scans_at = scans, time.monotonic()
            write_json(SCANS_FILE, scans)

    def status(self):
        """For the page: what's on and what it's doing."""
        cfg = self.cfg
        return {"enabled": cfg["enabled"], "signalrgb": cfg["signalrgb"], "overlay": cfg["overlay"], "pricecheck": cfg["pricecheck"],
                "pricecheck_key": cfg["pricecheck_key"], "game": self.sc_seen, "log": str(gamelog.GAME_LOG) if self.tail else None,
                "version": self.session.version, "scans": cfg["scans"],
                "scanning": bool(self.scanner and self.scanner.running), "crimestat": cfg["crimestat"],
                "lights": cfg["lights"], "open_datascreen": cfg["open_datascreen"], "open_window": cfg["open_window"],
                "close_with_game": cfg["close_with_game"], "data": str(DATA)}


def json_get(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
