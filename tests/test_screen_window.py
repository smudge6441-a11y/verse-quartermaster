"""screen_window: finding the data screen's browser processes:  python tests/test_screen_window.py
No browser needed: the command lines are given as /proc shows them."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import screen_window as sw  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


PROFILE = "/home/u/.var/app/org.chromium.Chromium/data/vq-screen"
want = {f"--user-data-dir={PROFILE}"}


def cmd(*args):
    return "\0".join(args).encode() + b"\0"


# Flatpak's wrapper keeps each argument apart
check(sw.started_with(cmd("/usr/bin/bwrap", "--args", "79", "--", "chromium", "--app=http://127.0.0.1:47841/screen",
                          f"--user-data-dir={PROFILE}", "--class=vq-screen"), want), "the bwrap wrapper")
# Chromium's main process rewrites its command line as one string: the one that has to be stopped
check(sw.started_with(cmd(f"/app/chromium/chrome --app=http://127.0.0.1:47841/screen --user-data-dir={PROFILE} "
                          "--class=vq-screen --window-size=1024,600"), want), "Chromium's main process, one string")
# Not ours: your everyday browser, and a profile whose name only starts the same
check(not sw.started_with(cmd("/app/chromium/chrome --user-data-dir=/home/u/.var/app/org.chromium.Chromium/config"),
                          want), "your own browser is left alone")
check(not sw.started_with(cmd(f"chrome --user-data-dir={PROFILE}-old"), want), "a similar profile name is left alone")
# Arguments kept apart are compared whole: a profile "P backup" is not the profile "P"
check(not sw.started_with(cmd("chrome", f"--user-data-dir={PROFILE} backup"), want),
      "a profile with a space after the name is left alone")
check(sw.started_with(cmd("chrome", "--user-data-dir=/tmp/P backup"), {"--user-data-dir=/tmp/P backup"}),
      "a profile with a space in it still matches itself")

# Browser processes left without a window: told by the page not asking the app for anything
import json  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer  # noqa: E402
hello = {}


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(hello).encode())

    def log_message(self, *a):
        pass


httpd = HTTPServer(("127.0.0.1", 0), App)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{httpd.server_address[1]}/"
real_age, sw.age = sw.age, lambda pid: 500
for seen, want, what in ((0.4, True, "a page asking all the time is open"), (60, True, "a covered one, once a minute, too"),
                         (300, False, "silent for five minutes: left over"), (None, False, "never asked: left over")):
    hello["screen_seen"] = seen
    check(sw.showing(url, [1], wait=0.2) is want, what)
hello.clear()
check(sw.showing(url, [1], wait=0.2), "an app too old to say: left alone")
httpd.shutdown()
httpd.server_close()
check(sw.showing(url, [1], wait=0.2), "an app that doesn't answer: left alone")
sw.age = lambda pid: 5
check(sw.showing(url, [1], wait=0.2), "a browser just started gets time")
check(0 <= real_age(os.getpid()) < 60 and real_age(0) == 0, "how long a process has run")

# Which monitor it goes on. KWin runs the script itself, so here a browser does (Playwright's, as for test_page.py)
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def screen(name, w, h, model="", dpr=1):
    return {"name": name, "model": model, "geometry": {"width": w, "height": h}, "devicePixelRatio": dpr}


main_, seven = screen("DP-3", 5120, 1440, "Odyssey G93SC"), screen("HDMI-A-1", 1024, 600, "MPI7002")
edge = screen("DP-1", 2560, 720, "XENEON EDGE")
if sync_playwright:
    pw = sync_playwright().start()
    page = pw.chromium.launch().new_page()
    for screens, only, want, what in (
            ([main_, seven], False, "HDMI-A-1", "a 7-inch screen beside a big monitor"),
            ([main_, seven, edge], False, "DP-1", "an Edge before a 7-inch screen"),
            ([main_, screen("DP-1", 2560, 720)], False, "DP-1", "an Edge known by its size"),
            ([main_, screen("DP-1", 2048, 576, "XENEON EDGE", 1.25)], False, "DP-1", "an Edge with the desktop at 125%"),
            ([screen("DP-3", 2560, 720, "Odyssey G93SC", 2), seven], False, "HDMI-A-1", "a 5120x1440 monitor at 200% isn't an Edge"),
            ([main_, seven], True, None, "already open, and no Edge: left where it is"),
            ([main_, seven, edge], True, "DP-1", "already open, and an Edge was plugged in"),
            ([main_], False, None, "never over the only monitor"),
            ([main_, screen("DP-2", 1920, 1080)], False, "DP-2", "else the smallest")):
        js = ("(() => { const workspace = {screens: %s, windowList: () => []};" % json.dumps(screens)
              + sw.script(only) + "\nreturn target && target.name; })()")
        got = page.evaluate(js)
        check(got == want, f"{what}: {got}")
    # What it does to the window: as little as possible (more has crashed KWin)
    for full, on, only, want, what in (
            (False, "DP-3", False, ["full true", "to HDMI-A-1"], "a new window: full screen, then moved, and nothing else"),
            (False, "HDMI-A-1", False, ["full true"], "on the right monitor already: only full screen"),
            (True, "DP-3", False, ["to HDMI-A-1"], "full screen on the wrong one: only moved"),
            (True, "HDMI-A-1", False, [], "in place: not touched"),
            (False, "HDMI-A-1", True, ["full true"], "already open, dropped out of full screen: put back"),
            (True, "HDMI-A-1", True, [], "already open and in place: not touched"),
            (False, "DP-3", True, [], "already open, and you moved it to another monitor: left there")):
        js = """(() => { const did = [], real = {normalWindow: true, caption: %s, fullScreen: %s, output: {name: "%s"}};
            const w = new Proxy(real, {set(o, k, v) { did.push((k === "fullScreen" ? "full" : k) + " " + v); o[k] = v; return true; }});
            const workspace = {screens: %s, windowList: () => [w], sendClientToScreen(c, s) { did.push("to " + s.name); real.output = s; }};
            """ % (json.dumps(sw.TITLE), json.dumps(full), on, json.dumps([main_, seven]))
        got = page.evaluate(js + sw.script(only) + "\nreturn did; })()")
        check(got == want, f"{what}: {got}")
    pw.stop()
else:
    print("     which monitor: not checked, it needs Playwright")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
