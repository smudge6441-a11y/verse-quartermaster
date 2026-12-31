"""The local web server behind Verse Quartermaster's page. It listens on 127.0.0.1 only, serves the
page from web/, and answers the page's calls:

  GET  /api/init               every tab's controls, to set the page up
  GET  /api/status             each tab's loading progress (the page polls it)
  POST /api/tab/<tab>/<action> a tab's action with the tab's control values: fill, pick, refresh, ...
  POST /api/ui                 page settings (the tab you're on)
  GET  /api/update             the newest version seen on GitHub (updates.py)
  POST /api/update/look        look now; /api/update/daily {"on": bool}: look once a day; /api/update/install: put it in
  POST /api/quit               stop the app (the page's Quit button)
  GET  /api/game               what game_companion is doing while the game runs
  GET  /screen                 the cockpit data screen (screen.py), for a small monitor
  GET  /api/screen[?edge]      what it shows now (edge: laid out for a wide one): {"page", "head", "foot", "theme", "draw": [shapes and text]}
  GET  /api/fleet/holo?v=     a ship's hologram for its hangar card (202 while it's being drawn, 204: none)
  GET  /api/screen/holo?w=&h=  the ship's hologram picture (404 while it's being made)
  GET  /api/screen/tilt        how the ship's picture leans: {"bank", "pitch"} in degrees
  POST /api/screen/page        {"page": "NAV"} or {"page": "NEXT"}
  POST /api/screen/press       {"what": "unlock", "lock" or a game action}: a tap on its CONTROLS page (controls.py)
  POST /api/screen/open        open the data screen's window (screen_window.py)
  POST /api/cargo/route       set a course to the cargo run's next stop (the Stream Deck's CARGO ROUTE key)
  POST /api/game/switches      the header's switches: {"enabled", "scans", "discord": bool}
  POST /api/game/reset-patch   count this patch's stats from now on

It keeps running when the browser tab closes, so refinery alerts and the game-following parts carry on;
the Quit button stops it."""

import json
import mimetypes
import os
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import armour
from web_common import CONFIG, Config

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
# Your own pictures in place of the app's (logo, hull, hangar): kept on this PC, never in the repo
ART = os.path.expanduser("~/.local/share/sc-planner/art")
ART_NAMES = ("logo", "hull", "hangar")
VERSION = "1.0.1"
APP_ID = "verse-quartermaster"


class App:
    """Every tab's view, built the way quartermaster.Planner built the tabs."""

    def __init__(self):
        from web_apps import TradeView
        from web_fleet import FleetView
        from web_items import CraftingView, DismantleView, FinderView, ShipsView
        from web_wikelo import WikeloView
        from web_money import MoneyView
        self.cfg = Config(CONFIG)
        self.fleet = FleetView(self.cfg)
        self.ships = ShipsView(self.cfg)
        self.trade = TradeView()
        self.finder = FinderView(self.cfg)
        self.money = MoneyView(self.cfg, self.fleet, self.finder, self.trade)
        self.crafting = CraftingView(self.cfg)
        self.dismantle = DismantleView(self.cfg, self.crafting, self.finder)
        self.wikelo = WikeloView(self.cfg, self.finder)
        self.views = {v.name: v for v in (self.fleet, self.ships, self.trade, self.money, self.finder, self.crafting,
                                          self.dismantle, self.wikelo)}
        self.quit = threading.Event()
        self.restart = False         # an update is in: start again as the new version after stopping
        for v in self.views.values():
            for j in v.jobs:
                if j.data is None and not j.busy:
                    j.start()
        # while the game runs: stats and scans for the data screen, money, cargo, threat lights
        import game_companion
        import game_live
        game_live.LIVE.passphrase_setting = self.cfg.get("telemetry_passphrase", "")
        self.companion = game_companion.Companion(self.cfg, game_live.LIVE)
        self.companion.quit_app = self.quit.set     # close with the game: the app stops too
        self.companion.start()
        import updates
        threading.Thread(target=updates.keep_looking, args=(self.looks, self.quit), daemon=True, name="updates").start()
        self._screen = None
        self.screen_seen = None      # when the data screen last asked what to show (time.monotonic)
        self._screen_lock = threading.Lock()

    def screen(self):
        """The cockpit data screen (screen.py), made when it's first opened."""
        with self._screen_lock:
            if self._screen is None:
                import game_live
                import screen
                self._screen = screen.Screen(self.cfg, game_live.LIVE)
            return self._screen

    def looks(self):
        return self.cfg.get("check_updates", False) is True     # off unless ticked

    def update(self, what="", p=None):
        """Updates…: what the last look found. "look", "daily" and "install" do that first; "message" is what went wrong."""
        import updates
        out = {}
        try:
            if what == "look":
                updates.look()
            elif what == "daily":
                self.cfg["check_updates"] = bool((p or {}).get("on"))
                self.cfg.save()
            elif what == "install":
                import game_companion

                def busy():
                    if self.quit.is_set():
                        return "Verse Quartermaster is stopping, so it didn't update."
                    return "Star Citizen is running. Close the game first, then update." if game_companion.linux_sc_running() else ""
                out["installed"] = updates.install(VERSION, busy)
                if not self.quit.is_set():      # Quit pressed meanwhile: the new version waits for the next start
                    self.restart = True
                    threading.Timer(.5, self.quit.set).start()      # the page gets this answer first
        except updates.Failed as e:
            out["message"] = str(e)
        except Exception as e:
            out["message"] = f"Couldn't check for updates: {e}"
        return updates.state(VERSION) | {"daily": self.looks()} | out

    def telemetry(self, p):
        """Telemetry…'s form; with {"passphrase": "..."} it saves that one first ("" = use the game's own).
        The page gets only a masked passphrase back."""
        import game_live
        import sc_telemetry
        live = game_live.LIVE
        if "passphrase" in p:
            v = str(p.get("passphrase") or "").strip()
            # what the game takes (its own check, IsSendable): printable ASCII, up to 128 characters
            if len(v) > 128 or any(not " " <= ch <= "~" for ch in v):
                return {"message": "The game takes up to 128 plain characters: letters, digits, spaces and "
                                   "punctuation, no accents or tabs."}
            self.cfg["telemetry_passphrase"] = v
            self.cfg.save()
            live.set_passphrase(v)
        mine = self.cfg.get("telemetry_passphrase", "")
        log = game_live.current_log()
        game = sc_telemetry.passphrase_for(log)

        def mask(k):
            return f"{k[:3]}…{k[-3:]}" if len(k) > 10 else "•" * len(k)
        return {"has": bool(mine), "masked": mask(mine) if mine else "",
                "game": mask(game) if game else "", "channel": os.path.basename(os.path.dirname(log)) if log else "",
                "using": "settings" if mine else ("game" if game else "none"), **live.state()}

    def init(self):
        return {"version": VERSION, "game": game_patch(),
                "tab": self.cfg.get("tab_name", ""),
                "controls": {name: v.controls() for name, v in self.views.items()}}

    def status(self):
        return {name: v.status() for name, v in self.views.items()} | {"_game": game_patch()}


def game_patch():
    """The installed game's patch for the page's bottom line: "4.3.2", or "4.4.0 PTU" off LIVE; None if unknown."""
    import gamelog
    import game_live
    try:
        patch, channel = gamelog.installed_patch(game_live.current_log())
    except Exception:
        return None
    return patch and (patch if channel in (None, "LIVE") else f"{patch} {channel}")


def own_art(path):
    """Your own picture for /logo.svg, /hull.svg or /hangar.svg, if there's one in ART, else None."""
    name = path.strip("/").removesuffix(".svg")
    if path == f"/{name}.svg" and name in ART_NAMES:
        for ext in ("svg", "png", "webp", "jpg", "jpeg"):
            f = os.path.join(ART, f"{name}.{ext}")
            if os.path.isfile(f):
                return f
    return None


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "VerseQuartermaster"

        def log_message(self, *args):     # no line per request on the console
            pass

        def send(self, code, body, ctype="application/json; charset=utf-8", cache=False):
            if not isinstance(body, bytes):
                body = json.dumps(body, separators=(",", ":"), allow_nan=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=300" if cache else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            # Only this PC's pages: a site open in another tab can't drive the app
            host = (self.headers.get("Host") or "").split(":")[0]
            origin = self.headers.get("Origin")
            return host in ("127.0.0.1", "localhost") and (not origin or origin.split("//")[-1].split(":")[0]
                                                           in ("127.0.0.1", "localhost"))

        def do_GET(self):
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            path = self.path.split("?")[0]
            if path == "/api/init":
                return self.send(200, app.init())
            if path == "/api/status":
                return self.send(200, app.status())
            if path == "/api/hello":
                return self.send(200, {"app": APP_ID, "version": VERSION, "screen_seen": app.screen_seen and round(time.monotonic() - app.screen_seen, 1)})
            if path == "/api/update":
                return self.send(200, app.update())
            if path == "/api/game":
                return self.send(200, app.companion.status())
            if path == "/api/screen":
                app.screen_seen = time.monotonic()
                return self.send(200, app.screen().snapshot(edge="edge" in self.path.partition("?")[2]) | {"v": VERSION})
            if path == "/api/screen/tilt":         # how the ship's picture leans
                return self.send(200, app.screen().tilt())
            if path == "/api/screen/holo":         # the ship's hologram picture, when it's ready
                q = dict(x.split("=", 1) for x in self.path.partition("?")[2].split("&") if "=" in x)
                try:
                    w, h = int(q.get("w", 0)), int(q.get("h", 0))
                except ValueError:
                    w = h = 0
                png = app.screen().holo_png(w, h, q.get("k", "")) if 16 <= w <= 1024 and 16 <= h <= 1024 else None
                return self.send(200, png, "image/png", cache=True) if png else self.send(404, {"error": "not ready"})
            if path == "/api/screen/armour":       # what you're wearing, drawn from the game's own files (armour.py)
                q = urllib.parse.parse_qs(self.path.partition("?")[2])
                f = armour.file(q.get("k", [""])[0])
                if not f or not os.path.isfile(f):
                    return self.send(404, {"error": "not ready"})
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), "image/webp", cache=True)
            if path == "/api/fleet/holo":          # a hangar card's hologram: 202 while it's drawn, 204 if there's none
                q = urllib.parse.parse_qs(self.path.partition("?")[2])
                f = app.views["fleet"].holo(q.get("v", [""])[0])
                if not f:
                    return self.send(202 if f is None else 204, b"", "image/png")
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), "image/png", cache=True)
            if path == "/":
                path = "/index.html"
            elif path == "/screen":
                path = "/screen.html"
            f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
            if not f.startswith(WEB + os.sep) or not os.path.isfile(f):
                return self.send(404, {"error": "not found"})
            f = own_art(path) or f
            with open(f, "rb") as fh:
                body = fh.read()
            ctype = mimetypes.guess_type(f)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self.send(200, body, ctype)

        def do_POST(self):
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > 20 * 1024 * 1024:
                return self.send(413, {"error": "too big"})
            try:
                p = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self.send(400, {"error": "bad JSON"})
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts == ["api", "quit"]:
                app.quit.set()
                return self.send(200, {})
            if len(parts) == 3 and parts[:2] == ["api", "update"] and parts[2] in ("look", "daily", "install"):
                return self.send(200, app.update(parts[2], p))
            if parts == ["api", "game", "switches"]:
                app.companion.set_switches(p)
                return self.send(200, app.companion.status())
            if parts == ["api", "game", "telemetry"]:     # Telemetry…: the passphrase and how it's going
                return self.send(200, app.telemetry(p))
            if parts == ["api", "game", "reset-patch"]:
                app.companion.reset_patch()
                return self.send(200, app.companion.status())
            if parts == ["api", "screen", "open"]:   # the header's Data screen button
                import screen_window
                return self.send(200, {"note": screen_window.open_screen(f"http://127.0.0.1:{self.server.server_address[1]}/")})
            if parts == ["api", "screen", "page"]:   # the data screen's tabs: {"page": "NAV"} or "NEXT"
                return self.send(200, {"page": app.screen().set_page(str(p.get("page") or ""))})
            if parts == ["api", "screen", "press"]:  # a button on the CONTROLS page
                return self.send(200, app.screen().press(str(p.get("what") or "")))
            if parts == ["api", "cargo", "route"]:   # the Stream Deck's CARGO ROUTE key
                return self.send(200, app.screen().cargo_route())
            if parts == ["api", "ui"]:
                if isinstance(p.get("tab"), str):
                    app.cfg["tab_name"] = p["tab"]
                    app.cfg.save()
                return self.send(200, {})
            if len(parts) == 4 and parts[:2] == ["api", "tab"] and parts[2] in app.views:
                try:
                    return self.send(200, app.views[parts[2]].call(parts[3], p))
                except Exception as e:
                    traceback.print_exc()
                    return self.send(500, {"error": f"{e.__class__.__name__}: {e}"})
            self.send(404, {"error": "not found"})

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = True


def serve(port=0):
    """Start the app and its server; returns (server, url). The server runs in a background thread."""
    app = App()
    httpd = None
    for p in ([port] if port else []) + [47841, 47842, 47843, 0]:
        try:
            httpd = Server(("127.0.0.1", p), make_handler(app))
            break
        except OSError:
            continue
    httpd.daemon_threads = True
    httpd.app = app
    threading.Thread(target=httpd.serve_forever, daemon=True, name="http").start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def wait_quit(httpd):
    """Block until the page's Quit button is pressed."""
    while not httpd.app.quit.wait(1):
        pass
    httpd.app.companion.stop()      # this session into the history, lights back to normal
