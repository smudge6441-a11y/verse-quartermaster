"""updates: looking for a new version, refusing a bad one, and a real swap and restart of the one-file app:
python tests/test_updates.py   (offline, in a throwaway folder)"""
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
import updates  # noqa: E402

fails = 0
real_open = urllib.request.urlopen


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


def refused(current="1.3.0"):
    try:
        return updates.install(current) and ""
    except updates.Failed as e:
        return str(e)


def release(version, data, base=updates.FILES, **more):
    return {"tag_name": "v" + version, "body": "notes", "assets": [{
        "name": updates.NAME, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        "browser_download_url": f"{base}v{version}/{updates.NAME}"} | more]}


check(updates.number("v1.10.0") > updates.number("1.9.9") and updates.number("1.3.0-beta") == () == updates.number(None), "versions are compared as numbers")

with tempfile.TemporaryDirectory() as tmp:
    updates.SEEN = os.path.join(tmp, "cache", "update.json")
    me = os.path.join(tmp, "app", updates.NAME)
    os.makedirs(os.path.dirname(me))
    with open(me, "w") as f:
        f.write("old")
    web = {}

    def fake_open(req, timeout=0):
        if req.full_url not in web:
            raise OSError("offline")
        return io.BytesIO(web[req.full_url])
    updates.urllib.request.urlopen = fake_open

    def publish(version, data, listed=None, **more):
        web[updates.API] = json.dumps(release(version, data if listed is None else listed, **more)).encode()
        web[f"{updates.FILES}v{version}/{updates.NAME}"] = data

    def untouched():
        with open(me) as f:
            return f.read() == "old" and os.listdir(os.path.dirname(me)) == [updates.NAME]

    check("git pull" in refused(), "run from the source: it doesn't touch it")
    check(updates.state("1.3.0") | {"page": "", "source": False} == {"current": "1.3.0", "version": "", "new": False, "source": False, "notes": "", "at": 0, "can": False, "page": ""}, "nothing seen yet")
    check(updates.state("1.3.0")["source"], "and says so")
    updates.PYZ = me
    check("reach GitHub" in refused() and untouched(), "offline: the old one stays")
    publish("1.3.0", b"x")
    check("newest" in refused() and "newest" in refused("1.4.0") and not updates.state("1.3.0")["new"], "the same or an older version isn't an update")
    good = b"import sys\nprint('1.3.1')\n"
    publish("1.3.1", good + b"#", listed=good + b"!")
    check("isn't the file" in refused() and untouched(), "not the file GitHub lists: refused")
    publish("1.3.1", good, digest=None)
    check("no file this can check" in refused() and untouched(), "nothing to check it against: refused")
    publish("1.3.1", good, browser_download_url="https://example.com/" + updates.NAME)
    check("no file this can check" in refused() and untouched(), "a file from somewhere else: refused")
    publish("1.3.1", b"raise SystemExit('no')")
    check("doesn't start" in refused() and untouched(), "one that doesn't start here: refused")
    os.chmod(me, 0o755)
    publish("1.3.1", good)
    said = iter(["", "game on"])
    try:
        updates.install("1.3.0", lambda: next(said))
        check(False, "the game started during the download: not swapped")
    except updates.Failed as e:
        check(str(e) == "game on" and untouched(), "the game started during the download: not swapped")
    open(os.path.join(os.path.dirname(me), ".vq-update-left.pyz"), "w").close()
    updates.look()
    s = updates.state("1.3.0")
    check(s["new"] and s["can"] and s["notes"] == "notes", "a new version is offered")
    check(updates.install("1.3.0") == "1.3.1" and open(me, "rb").read() == good and os.access(me, os.X_OK)
          and open(me.replace(".pyz", ".old.pyz")).read() == "old" and len(os.listdir(os.path.dirname(me))) == 2, "it's swapped in and the old one kept, and leftovers are cleared")
    check("already in" in refused() and open(me.replace(".pyz", ".old.pyz")).read() == "old", "a second Update doesn't replace the old one")

    looks, real_look = [], updates.look
    updates.look = lambda: looks.append(1)

    class Once:
        def wait(self, s):
            return True
    updates.keep_looking(lambda: True, Once())
    check(not looks, "looked today already: not again")
    with open(updates.SEEN, "w") as f:
        json.dump({"version": "1.3.1", "at": time.time() - 90000}, f)
    updates.keep_looking(lambda: False, Once())
    check(not looks, "turned off: it doesn't look")
    updates.keep_looking(lambda: True, Once())
    check(looks == [1], "a day later: it looks")
    updates.look = real_look
updates.urllib.request.urlopen = real_open

# The real thing: a one-file app that gets its "releases" from this PC updates itself and starts again
with tempfile.TemporaryDirectory() as tmp:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=os.path.join(tmp, "web")))
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def build(version):
        d = os.path.join(tmp, version)
        for part in ("src", "packaging"):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(d, part), ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(ROOT, "LICENSE"), d)
        for name, pat, to in (("server.py", r'(?m)^VERSION = .*', f'VERSION = "{version}"'),
                              ("updates.py", r'(?m)^API = .*', f'API = "{base}latest.json"'), ("updates.py", r'(?m)^FILES = .*', f'FILES = "{base}"')):
            p = os.path.join(d, "src", name)
            with open(p) as f:
                s = f.read()
            with open(p, "w") as f:
                f.write(re.sub(pat, to, s))
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run([sys.executable, os.path.join(d, "packaging", "build.py")], check=True, capture_output=True)
        with open(os.path.join(d, "dist", updates.NAME), "rb") as f:
            return f.read()
    old, new = build("1.3.0"), build("1.3.1")
    os.makedirs(os.path.join(tmp, "web", "v1.3.1"))
    with open(os.path.join(tmp, "web", "v1.3.1", updates.NAME), "wb") as f:
        f.write(new)
    with open(os.path.join(tmp, "web", "latest.json"), "w") as f:
        json.dump(release("1.3.1", new, base), f)
    os.makedirs(os.path.join(tmp, "my apps"))
    me = os.path.join(tmp, "my apps", updates.NAME)
    with open(me, "wb") as f:
        f.write(old)
    home = os.path.join(tmp, "home")
    os.makedirs(home)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"HOME": home, "VQ_NO_TOAST": "1"}
    out = open(os.path.join(tmp, "out.log"), "w+")
    app = subprocess.Popen([sys.executable, me, "--no-window", "--port", str(port)], env=env, stdout=out, stderr=out)

    def call(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    def wait_for(version, secs=40):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            try:
                if call("/api/hello")["version"] == version:
                    return True
            except OSError:
                pass
            time.sleep(.3)
        return False
    try:
        check(wait_for("1.3.0"), "the old version runs")
        check(call("/api/update/daily", {"on": False})["daily"] is False and call("/api/update/daily", {"on": True})["daily"], "the daily look can be turned off and on")
        u = call("/api/update/look", {})
        check(u["new"] and u["can"] and u["version"] == "1.3.1", "it finds the new one")
        u = call("/api/update/install", {})
        check(u.get("installed") == "1.3.1", f"Update puts it in {u.get('message', '')}")
        check(wait_for("1.3.1") and app.poll() is None, "it starts again as the new version, on the same port")
        check(open(me, "rb").read() == new and open(me.replace(".pyz", ".old.pyz"), "rb").read() == old, "the files are swapped")
        check(not call("/api/update")["new"], "and there's nothing newer")
        call("/api/quit", {})
        check(app.wait(20) == 0, "Quit still stops it")
    finally:
        if app.poll() is None:
            app.kill()
        if fails:
            out.seek(0)
            print(out.read()[-2500:])
print("\nAll passed." if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
