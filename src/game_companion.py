"""While Star Citizen runs: what the SC Log Overlay (the old session HUD) did, without its panel.

  - stats.json: deaths, downs, crimes, top CrimeStat, balance, income and spending for the patch,
    for the cockpit data screen's FLIGHT page (Game.log through gamelog.py, money from telemetry)
  - money.json, sessions.jsonl and cargo.json (gamelog.py): money per session, finished sessions,
    and the cargo you hold for Careers
  - scans.json: mining and salvage scan signatures read off the game's screen (scan_reader.py), while
    the data screen's MINING or SALVAGE page is open (it touches scan-request)
  - threat lights: SignalRGB (or OpenRGB) and VIRPIL sticks go amber when you're targeted and red on
    a missile lock or a hit, from the seated ship's warning lights in telemetry
  - the data screen opened when the game starts, and closed a little after it exits

The files are in gamelog.DATA. Settings are "game" in the app's config.json. "enabled" (the page's
Game companion switch) turns all of it on or off; it's off for a new install, and on for a setup
from before it existed. Everything that reads the screen, drives lights or opens other apps is off
unless turned on there too ("scans" and "discord" are the page's Scan reading and Discord
switches):
  {"game": {"enabled": true, "scans": true, "lights": true, "open_datascreen": true,
            "close_with_game": true}}"""

import contextlib
import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

import extras
import gamelog
from gamelog import DATA

STATS_FILE = DATA / "stats.json"     # for the cockpit data screen
SCANS_FILE = DATA / "scans.json"     # the scan readings, for its MINING and SALVAGE pages
SCAN_REQUEST = DATA / "scan-request"   # touched by those pages while they're open
# signatures.json comes with the app; a copy in DATA overrides it
SIGNATURES = [DATA / "signatures.json", Path(__file__).resolve().parent / "signatures.json"]
RARITY_COLOURS = {"Common": "C8D0DA", "Uncommon": "44FF44", "Rare": "4DA6FF", "Epic": "C77DFF",
                  "Legendary": "FFA630"}

DEFAULTS = {
    # the whole companion: off, it follows nothing and writes nothing (the page's switch)
    "enabled": False,
    # read mining and salvage scans off the screen (scan_reader.py, the page's Scan reading switch), only
    # while the data screen asks (scan-request), naming only these types from signatures.json: ores
    # and salvage, not seeds. scan_debug: save what it sees in DATA/scan-debug, for tuning it
    "scans": False, "scan_types": ["Ship", "Asteroid", "ROC", "FPS", "Salvage"], "scan_debug": False,
    # Discord status (discord_presence.py): your ship and where you are on your Discord profile while the
    # game runs; "discord_where" false shows only the system, not the place; "discord_app_id" overrides
    # the built-in app
    "discord": False, "discord_where": True, "discord_app_id": None,
    # threat lights (see ThreatLights): "signalrgb" and "virpil" follow extras.py's file, for SignalRGB's
    # devices and for VIRPIL sticks (no other make). "lights" is for OpenRGB, with its profiles here
    "signalrgb": False, "virpil": False,
    "lights": False, "rgb_alert_profile": "Alert", "rgb_targeted_profile": "Targeted",
    "rgb_normal_profile": "Default",
    # which LEDs VIRPIL sticks show it on: "grips", or "all" for the base's too (slower: three messages, not one)
    "stick_lights": "grips",
    # open the cockpit data screen (screen_window.py) when the game starts, unless it's open; once
    # per game start, so closing it keeps it closed
    "open_datascreen": False,
    # the monitor it goes on, as KDE names it ("DP-2"); "" for the small one (screen_window.py)
    "screen_monitor": "",
    # open this app's window when the game starts, unless it's open (once per game start)
    "open_window": False,
    # once the game has been gone CLOSE_AFTER_S: close the data screen, VoiceAttack and this app's window,
    # and stop this app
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
    SignalRGB (or OpenRGB) and VIRPIL sticks change, each only if it's turned on; when it all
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
            self.rgb = openrgb_alert.OpenRGB() if cfg["lights"] or cfg["signalrgb"] else None
        except ImportError:
            self.rgb = None
        try:
            import signalrgb_alert
            self.signal = signalrgb_alert.SignalRGB() if cfg["signalrgb"] else None
        except ImportError:
            self.signal = None
        self.signal_on = False     # SignalRGB has the alert showing
        self.sticks = None
        if cfg["virpil"]:
            import virpil_leds
            self.sticks = virpil_leds.Sticks(lambda text: print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} stick: {text}", flush=True),
                                            every=cfg["stick_lights"] == "all")
            self.stick_colours = {"alert": virpil_leds.RED, "targeted": virpil_leds.AMBER, "normal": None}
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
        v = ((frame or {}).get("vehicle") or {}).get("state") or {}
        shape = (v.get("class_name"), ((v.get("flight") or {}).get("state") or {}).get("transformation"))
        if shape != getattr(self, "last_shape", (None, None)):      # which ships report one isn't known yet
            self.last_shape = shape
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} telemetry: shape: {shape[0] or 'not seated'} {shape[1] or ''}", flush=True)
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
            ok.append(f"sticks {self.sticks.show(self.stick_colours[level])}")      # they catch up on their own
        self.applied = level
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} lights: {level} ({', '.join(ok) or 'no devices'})",
              flush=True)

    def off(self):
        """At exit: straight back to normal on this thread (the worker is a daemon)."""
        with self.wake:
            self.level = "normal"
        if self.applied != "normal":
            self.apply("normal")
        if self.sticks:
            self.sticks.settle(12)      # or they'd stay lit


SCAN_REQUEST_S = 15  # the MINING and SALVAGE pages touch SCAN_REQUEST every few seconds


def scan_requested():
    """True while the data screen's MINING or SALVAGE page is open (it touches SCAN_REQUEST)."""
    try:
        return time.time() - SCAN_REQUEST.stat().st_mtime < SCAN_REQUEST_S
    except OSError:
        return False


def load_signatures(types=None):
    """The enabled entries of the first signatures.json found, only of these types if given, or []."""
    for path in SIGNATURES:
        try:
            return [e for e in json.loads(path.read_text(encoding="utf-8"))["signatures"]
                    if e.get("enabled", True) and (types is None or e.get("type") in types)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return []


def name_signature(total, sigs):
    """What an RS total can be, as (label, colour, type): 12,720 is Copper x3 (4,240 each). Several
    matches (12,000: 3 ROC gems or 4 hand gems) are all given."""
    out = []
    for e in sigs:
        each = e["signature"]
        if each and total % each == 0 and e.get("min_count", 1) <= total // each <= e.get("max_count", 1):
            n = total // each
            out.append((e["name"] if n == 1 else f"{e['name']} x{n}",
                        RARITY_COLOURS.get(e.get("rarity"), "9AA5B4"), e.get("type")))
    return out


# What you're in says what you're scanning for, which settles a total that could be several things:
# ship ores in a mining ship, gems in a ROC, panels in a salvager
ORE_TYPES = {"Ship", "Asteroid"}  # never hidden by what you're in
SHIP_SCANS = [(r"\bROC\b", {"ROC", "FPS"}),  # ground mining (ROC, ROC-DS): its gems and hand gems
              (r"\b(Prospector|MOLE|Golem|Arrastra|Orion)\b", {"Ship", "Asteroid"}),
              (r"\b(Vulture|Reclaimer|Salvation|Fortune)\b", {"Salvage"})]


def scan_focus(ship):
    """The signature types you're most likely scanning for: hand-mining gems on foot (ship None), what
    a mining vehicle or salvage ship is for, or None if your ship doesn't tell (a fighter scans anything)."""
    if ship is None:
        return {"FPS"}
    for pattern, types in SHIP_SCANS:
        if re.search(pattern, ship, re.I):
            return types
    return None


def name_scans(totals, sigs, ship):
    """[(total, [(label, colour, type), ...])] for the totals read: more than one name means the total
    could be any of them."""
    focus = scan_focus(ship)
    out = []
    for total in totals:
        names = name_signature(total, sigs)
        if ship is not None and "FPS" not in (focus or ()):  # hand gems: on foot or ground mining
            names = [n for n in names if n[2] != "FPS"]
        if "ROC" not in (focus or ()):  # ROC gems: only in a ROC
            names = [n for n in names if n[2] != "ROC"]
        # 16,000 in a Prospector is Savrilium x5, not 4 ROC gems; an ore is never dropped this way,
        # in case the log hasn't caught the ship you're in
        if len(names) > 1 and focus and (likely := [n for n in names if n[2] in focus or n[2] in ORE_TYPES]):
            names = likely
        out.append((total, names))
    return out


def linux_processes():
    """(name, arguments) of each process here: programs under Wine are ordinary Linux processes, their
    first argument the Windows path."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            args = Path("/proc", pid, "cmdline").read_bytes().decode("utf-8", "replace").split("\0")
            yield re.split(r"[\\/]", args[0])[-1].lower(), args


def linux_sc_running():
    """Whether the game is running under Wine (not the RSI Launcher's windowless cache build,
    -PSOCacheGen, after an install or patch)."""
    return any(name == "starcitizen.exe" and "-psocachegen" not in [a.lower() for a in args]
               for name, args in linux_processes())


CLOSE_AFTER_S = 15   # SC gone this long (not a quick restart): close the apps that came with it


KWIN_CLOSE_JS = """
for (const w of workspace.windowList())
  if (w.normalWindow && w.caption === %s) w.closeWindow();
"""


def close_app_windows(title):
    """Close this app's windows, through KWin (KDE Plasma): the browser app windows whose title is exactly
    the page's (an app window shows the page title alone; a normal browser window adds its own name, so
    one with the page in a tab is left alone). Elsewhere they stay open, showing that the app has stopped."""
    import subprocess
    import tempfile
    try:      # a private file of our own: never one someone else could have put there
        fd, name = tempfile.mkstemp(prefix="vq-close-windows-", suffix=".js")
        with os.fdopen(fd, "w") as f:
            f.write(KWIN_CLOSE_JS % json.dumps(title))
    except OSError:
        return
    path = Path(name)

    def call(*a):
        return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin", *a],
                              capture_output=True, text=True, timeout=5).stdout
    try:
        call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", "vqclosewindows")
        out = call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.loadScript", str(path),
                   "vqclosewindows")
        m = re.search(r"\d+", out)
        if m:
            call("--object-path", f"/Scripting/Script{m[0]}", "--method", "org.kde.kwin.Script.run")
            time.sleep(0.5)
        call("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", "vqclosewindows")
    except (OSError, subprocess.SubprocessError):
        pass
    with contextlib.suppress(OSError):
        path.unlink()


def close_game_apps():
    """Close the data screen (and VoiceAttack, with the extras on), if open. Returns what happened, for the log."""
    import screen_window
    done = ["data screen"] if screen_window.close() else []
    if extras.on():
        import voiceattack
        if voiceattack.close():
            done.append("VoiceAttack")
    return ("closed with the game: " + ", ".join(done)) if done else None


# ---------------------------------------------------------------- moving in from the SC Log Overlay

OLD_DATA = Path.home() / ".local/share/sc-log-overlay"
# What the overlay kept that's worth keeping: history, the cargo you hold, caches that save work
MOVE_IN = ("money.json", "sessions.jsonl", "cargo.json", "cargo-names.json", "backups.json",
           "places.json", "crew-ships.json", "unknown-places.tsv")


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
        self.threat = None
        self.scanner = None           # scan_reader.ScanReader, made when scan reading is first wanted
        self.sigs = None
        self.counting = threading.RLock()       # the session and its money change together
        self.money_unsaved = False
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
        self.open_screen = None       # () -> opens the data screen's window, returns what happened; the same
        self.quit_app = None          # () -> stops this app (set by server.App)
        self.app_title = "Verse Quartermaster"   # the app window's title (web/index.html's <title>)
        self.paused = False           # turned off on the page: tidied up, waiting to be turned on
        self.extras = extras.on()     # SignalRGB, VIRPIL and VoiceAttack: off without its file
        self.threat_with = None       # the light switches self.threat was made with
        self.discord = None           # discord_presence.Presence while the Discord status is up
        game = cfg.get("game")
        if isinstance(game, dict) and "enabled" not in game:
            game["enabled"] = True        # set up before the switch: it was on
            cfg.save()

    @property
    def cfg(self):
        c = DEFAULTS | (self.app_cfg.get("game") or {})
        return c | {"signalrgb": self.extras, "virpil": self.extras}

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
        """This session into the history, lights back to normal and the scan reader stopped."""
        gamelog.save_history(self.session)
        if self.threat:
            self.threat.off()
            self.threat = None
        if self.discord:
            self.discord.clear()
            self.discord = None
        if self.scanner:
            self.scanner.stop()

    def set_switches(self, p):
        """The page's switches: {"enabled", "scans", "discord": bool}, any of them."""
        game = dict(self.app_cfg.get("game") or {})
        for k in ("enabled", "scans", "discord"):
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
        with self.counting:
            if new:
                gamelog.save_history(self.session)
                self.session, self.patch, self.money_now = gamelog.Session(), None, None
            for line in lines:
                self.session.feed(line)
            if self.patch is None and self.session.version:
                self.patch = gamelog.patch_totals(self.session.version, self.cfg.get("patch_reset"))
            self.update_money()
        if self.session.cargo_events:
            self.cargo_ledger.apply(gamelog.account(gamelog.GAME_LOG), self.session.cargo_events)
            self.session.cargo_events.clear()   # counted (apply skips repeats anyway)
        if self.ticks % 20 == 0:      # every ~10 s
            self.name_cargo()
        frame = self.frame()
        lights = cfg["lights"], cfg["signalrgb"], cfg["virpil"], cfg["stick_lights"]
        if self.threat and self.threat_with != lights:
            self.threat.off()      # a light switch changed: made again below, if any is on
            self.threat = None
        if any(lights[:3]) and self.threat is None:
            self.threat, self.threat_with = ThreatLights(cfg), lights
        if self.threat:
            self.threat.update(frame)
        if self.ticks % 6 == 1:       # every ~3 s
            self.watch_game(cfg)
            self.update_discord(cfg)
        if self.sc_seen:
            self.write_stats()
        self.write_scans(cfg)

    def watch_game(self, cfg):
        """The game starting and stopping: the data screen and this app's window."""
        running = linux_sc_running()
        if running and not self.sc_seen and cfg["open_datascreen"] and self.open_screen:
            log(self.open_screen())          # the game just started: bring up the cockpit screen
        if running and not self.sc_seen and cfg["open_window"] and self.open_window:
            self.open_window()
            log("window: opened with the game")
        if running:
            self.sc_gone_at = None
        elif self.sc_seen:
            self.sc_gone_at = time.monotonic()   # the game just closed
            gamelog.save_history(self.session)
        if self.sc_gone_at and time.monotonic() - self.sc_gone_at > CLOSE_AFTER_S:
            self.sc_gone_at = None
            if cfg["close_with_game"]:
                if (note := close_game_apps()):
                    log(note)
                log("closed with the game: Verse Quartermaster")
                close_app_windows(self.app_title)
                if self.quit_app:
                    self.quit_app()
        self.sc_seen = running
        want = running and cfg["scans"] and scan_requested()
        if want and self.scanner is None:
            import scan_reader
            self.sigs = load_signatures(cfg["scan_types"])
            self.scanner = scan_reader.ScanReader(lambda t: bool(name_signature(t, self.sigs)), DATA, log)
        if self.scanner:
            self.scanner.debug_dir = DATA / "scan-debug" if cfg["scan_debug"] else None
            if want:
                self.scanner.start()
            else:
                self.scanner.stop()

    def update_discord(self, cfg):
        """The Discord status: up while the game runs and the switch is on, else taken off."""
        if not (cfg["discord"] and self.sc_seen):
            if self.discord:
                self.discord.clear()
                self.discord = None
            return
        import discord_presence
        if self.discord is None:
            self.discord = discord_presence.Presence(cfg.get("discord_app_id"), log)
        s = self.session
        where = (s.location or "").replace(gamelog.GUESS, "") if cfg["discord_where"] else None
        details, state, ship_first = discord_presence.status_lines(s.ship, s.crew_of, where, s.system)
        self.discord.show(details, state, s.start.timestamp() if s.start else None, ship_first,
                          (s.crew_of or (s.ship,))[0])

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
        key = f"{gamelog.account(gamelog.GAME_LOG)}/{s.start.isoformat()}"
        if key != self.money_key:
            prior = self.money_hist.get(key, {})
            self.money_key, self.money_now = key, None
            self.money_prior = (prior.get("income", 0), prior.get("spent", 0))
            self.money_base = (m.income, m.spent)
        now = (self.money_prior[0] + m.income - self.money_base[0],
               self.money_prior[1] + m.spent - self.money_base[1])
        if now != self.money_now or self.money_unsaved:
            if self.money_unsaved or self.money_now is not None or now != self.money_prior or key not in self.money_hist:
                self.money_hist[key] = {"version": s.version, "income": now[0], "spent": now[1],
                                        "end": dt.datetime.now(dt.timezone.utc).isoformat()}
                try:
                    gamelog.save_money(self.money_hist)
                    gamelog.add_changes(list(m.changes))
                    self.money_unsaved = False
                except OSError as e:
                    if not self.money_unsaved:
                        log(f"money.json: {e}")
                    self.money_unsaved = True       # tried again at the next tick
            self.money_now = now

    def test_server(self):
        """Playing on PTU, EPTU...: its money is handed out and wiped, so it's counted per session, not per patch."""
        return bool(self.money_key) and not str(self.money_key).startswith("LIVE/")

    def money_totals(self):
        """(income, spent, this session's income) for the patch (on a test server: this session only), or None
        if telemetry has never reported money on this version."""
        s = self.session
        reset = self.cfg.get("patch_reset")
        income = spent = 0
        seen = False
        for key, e in self.money_hist.items():
            if e.get("version") != s.version or key == self.money_key or self.test_server() \
                    or not key.startswith("LIVE/"):      # a test server's money never counts for LIVE
                continue
            if reset and e.get("end", "") < reset:
                continue
            income, spent, seen = income + e["income"], spent + e["spent"], True
        now = self.money_now
        if now is None and not seen:
            return None
        now = now or (0, 0)
        session = now[0]            # a reset is for the patch's totals: the session keeps its own
        if (base := self.reset_base()) is not None:
            now = (now[0] - base.get("income", now[0]), now[1] - base.get("spent", now[1]))
        if not (income + now[0] or spent + now[1] or session):
            return None
        return income + now[0], spent + now[1], session

    def name_cargo(self):
        """Name the lots in the cargo record (the log only gives a GUID) for the Trading tab."""
        self.cargo_ledger.flush()
        with gamelog.cargo_lock:
            self._name_cargo(self.cargo_ledger, self.cargo_prices)

    @staticmethod
    def _name_cargo(ledger, cp):
        ch = ledger.load().get(gamelog.account(gamelog.GAME_LOG), {})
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
        p = self.patch or {}
        counts = self.counts()
        if (base := self.reset_base()) is not None:
            counts = {k: n - base.get(k, n) for k, n in counts.items()}
        return {k: p.get(k, 0) + n for k, n in counts.items()}

    def counts(self):
        """What this session has so far."""
        s = self.session
        return {"downs": s.downs, "deaths": s.deaths, "earned": s.earned, "crimes": s.crimes,
                "seconds": s.duration(dt.datetime.now(dt.timezone.utc))}

    def reset_base(self):
        """What this session had when the patch's totals were reset during it, to be taken off: {} (all of it so
        far) if that wasn't kept. None if there was no reset during it."""
        reset, s = self.cfg.get("patch_reset"), self.session
        if not (reset and s.start and s.start < dt.datetime.fromisoformat(reset)):
            return None
        base = self.cfg.get("patch_reset_base") or {}
        return base if base.get("session") == s.start.isoformat() else {}

    def reset_patch(self):
        """Start this patch's totals from now."""
        with self.counting:
            self._reset_patch()

    def _reset_patch(self):
        game = dict(self.app_cfg.get("game") or {})
        game["patch_reset"] = dt.datetime.now(dt.timezone.utc).isoformat()
        money = self.money_now or (0, 0)
        game["patch_reset_base"] = dict(self.counts(), income=money[0], spent=money[1],
                                        session=self.session.start.isoformat() if self.session.start else None)
        self.app_cfg["game"] = game
        self.app_cfg.save()
        self.patch = None
        log("patch stats reset")

    def write_stats(self):
        """The numbers as JSON (STATS_FILE) for the cockpit data screen, when they change; "at" is when."""
        p = self.patch_now()
        income, spent, session = self.money_totals() or (0, 0, 0)
        stats = {"deaths": p["deaths"], "downs": p["downs"], "crimes": p["crimes"],
                 "balance": self.balance(), "income": income, "spent": spent, "session_income": session,
                 "rate": self.income_rate(), "sales": p["earned"], "version": self.session.version,
                 "session_deaths": self.session.deaths, "session_start": self.session.start.timestamp() if self.session.start else None,
                 "test": self.test_server()}
        if stats != self._stats:
            self._stats = stats
            write_json(STATS_FILE, stats | {"at": dt.datetime.now(dt.timezone.utc).isoformat()})

    def write_scans(self, cfg):
        """The scan readings as JSON (SCANS_FILE) for the data screen, when they change and every 5 s (a
        file that stops changing means we've stopped): whether we're reading, the ship, each total with
        its names. Nothing while scan reading is off: the screen then says so."""
        if not cfg["scans"]:
            if self._scans is not None:
                self._scans = None
                with contextlib.suppress(OSError):
                    SCANS_FILE.unlink()
            return
        import scan_reader
        r = self.scanner
        on = bool(r and r.running)
        why = scan_reader.why_not() if r is None else (r.state if r.state not in ("off", "waiting", "reading") else None)
        scans = {"scanning": on, "state": r.state if r else "off", "available": why is None, "why": why,
                 "ship": self.session.ship,
                 "readings": [{"total": t, "names": [list(n) for n in names]}
                              for t, names in (name_scans(r.totals()[:8], self.sigs, self.session.ship) if on else [])]}
        if scans != self._scans or time.monotonic() - self._scans_at > 5:
            self._scans, self._scans_at = scans, time.monotonic()
            write_json(SCANS_FILE, scans)

    def status(self):
        """For the page: what's on and what it's doing."""
        cfg = self.cfg
        return {"enabled": cfg["enabled"], "extras": self.extras, "scans": cfg["scans"], "signalrgb": cfg["signalrgb"], "virpil": cfg["virpil"],
                "discord": cfg["discord"],
                "scanning": bool(self.scanner and self.scanner.running),
                "game": self.sc_seen, "log": str(gamelog.GAME_LOG) if self.tail else None,
                "version": self.session.version, "lights": cfg["lights"], "open_datascreen": cfg["open_datascreen"], "open_window": cfg["open_window"],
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
