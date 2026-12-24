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

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
