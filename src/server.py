"""The local web server behind Verse Quartermaster's page. It listens on 127.0.0.1 only, serves the
page from web/, and answers the page's calls:

  GET  /api/init               every tab's controls, to set the page up
  GET  /api/status             each tab's loading progress (the page polls it)
  POST /api/tab/<tab>/<action> a tab's action with the tab's control values: fill, pick, refresh, ...
  POST /api/ui                 page settings (the tab you're on)
  POST /api/quit               stop the app (the page's Quit button)
  GET  /api/game               what game_companion is doing while the game runs
  POST /api/game/switches      the header's switches: {"enabled", "signalrgb", "overlay", "pricecheck": bool}
  POST /api/game/reset-patch   count this patch's stats from now on

It keeps running when the browser tab closes, so sale alerts and the game-following parts carry on;
the Quit button stops it."""

import json
import mimetypes
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from web_common import CONFIG, Config

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(getattr(sys, "_MEIPASS", HERE), "web")
AUTHOR = "Valkyrie_41"
VERSION = "2.3.0"
APP_ID = "verse-quartermaster"


class App:
    """Every tab's view, built the way quartermaster.Planner built the tabs."""

    def __init__(self):
        from web_apps import TradeView
        from web_fleet import CcuView, FleetView
        from web_items import CraftingView, FinderView, ShipsView
        from web_loadout import LoadoutView
        from web_wikelo import WikeloView
        from web_money import MoneyView
        self.cfg = Config(CONFIG)
        self.fleet = FleetView(self.cfg)
        self.ccu = CcuView(self.cfg, self.fleet)
        self.ships = ShipsView(self.cfg)
        self.loadout = LoadoutView(self.fleet)
        self.trade = TradeView()
        self.finder = FinderView(self.cfg)
        self.money = MoneyView(self.cfg, self.fleet, self.finder, self.trade)
        self.crafting = CraftingView(self.cfg)
        self.wikelo = WikeloView(self.cfg, self.finder)
        self.views = {v.name: v for v in (self.fleet, self.ccu, self.ships, self.loadout, self.trade, self.money,
                                          self.finder, self.crafting, self.wikelo)}
        self.quit = threading.Event()
        for v in self.views.values():
            for j in v.jobs:
                if j.data is None and not j.busy:
                    j.start()
        # while the game runs: stats and scans for the data screen, money, cargo, threat lights
        import game_companion
        import game_live
        self.companion = game_companion.Companion(self.cfg, game_live.LIVE)
        # price check matches names against the item finder's items (None while they load)
        self.companion.items = lambda: (self.finder.job.data or {}).get("items")
        self.companion.start()

    def init(self):
        return {"author": AUTHOR, "version": VERSION, "tab": self.cfg.get("tab_name", ""),
                "controls": {name: v.controls() for name, v in self.views.items()}}

    def status(self):
        return {name: v.status() for name, v in self.views.items()}


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "VerseQuartermaster"

        def log_message(self, *args):     # no console in the Windows exe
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
                return self.send(200, {"app": APP_ID})
            if path == "/api/game":
                return self.send(200, app.companion.status())
            if path == "/":
                path = "/index.html"
            f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
            if not f.startswith(WEB) or not os.path.isfile(f):
                return self.send(404, {"error": "not found"})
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
            if parts == ["api", "game", "switches"]:
                app.companion.set_switches(p)
                return self.send(200, app.companion.status())
            if parts == ["api", "game", "reset-patch"]:
                app.companion.reset_patch()
                return self.send(200, app.companion.status())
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
    # On Windows SO_REUSEADDR would let a second copy share the port instead of failing
    allow_reuse_address = os.name != "nt"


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
