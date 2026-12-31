"""Saved data shows at once while a slow UEX is asked for newer; run: python tests/test_saved_first.py"""
import os
import sys
import tempfile
import threading
import time

HOME = tempfile.mkdtemp(prefix="vq-home-")
os.environ["HOME"] = HOME
os.environ["VQ_NO_TOAST"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)

import fake_api         # noqa: E402
import fake_hangar      # noqa: E402
fake_api.install()
fake_hangar.write(fake_hangar.edge_folder(HOME))
import fleet            # noqa: E402
import itemfinder       # noqa: E402
import wiki     # noqa: E402
import netcache         # noqa: E402
import tradedata        # noqa: E402
import urllib.request   # noqa: E402
import web_fleet        # noqa: E402
from web_common import Config, Job     # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
    print(("ok   " if cond else "FAIL ") + what)


def wait(cond, secs=10):
    end = time.time() + secs
    while not cond() and time.time() < end:
        time.sleep(0.02)
    return bool(cond())


fake = urllib.request.urlopen
gate, live, peak, timeouts, lock = threading.Event(), [0], [0], [], threading.Lock()


def slow(req, *a, **k):
    url = req if isinstance(req, str) else req.full_url
    if "uexcorp" in url:
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
            timeouts.append(k.get("timeout"))
        gate.wait(20)
        time.sleep(0.05)
        with lock:
            live[0] -= 1
    return fake(req, *a, **k)


def age_all():
    for root, _d, files in os.walk(HOME):
        for f in files:
            if f.endswith(".json") and "Edge" not in root and "config" not in f and f != "fleet.json":
                os.utime(os.path.join(root, f), (1, 1))


urllib.request.urlopen = slow
cfg = Config(os.path.join(HOME, "cfg.json"))

# Nothing saved yet, UEX slow: an import waits for the ship list
v = web_fleet.FleetView(cfg)
cfg["fleet_auto"] = False
v.job.start()
time.sleep(0.2)
r = v.call("import", {})
check("still downloading" in r.get("message", "") and not v.ships, "import before the ship list waits")
gate.set()
check(wait(lambda: not v.job.busy and len(v.ships) >= 6), f"then it's done by itself, auto-import off ({len(v.ships)} ships)")
check(v.ships and sum(not e.get("vehicle") for e in v.ships) <= 1, "and ships are matched")
check(not v.import_waiting, "nothing left waiting")

# Saved but old, UEX stuck: ships are shown at once, then refreshed
gate.clear()
age_all()
timeouts.clear()
v = web_fleet.FleetView(cfg)
told = []
v.job.done.append(lambda d: told.append(v.job.stale))
t = time.time()
v.job.start()
check(wait(lambda: v.d is not None, 3), f"old saved data is there in {time.time() - t:.2f} s, UEX not answering")
check(v.job.busy and v.status()["ready"], "ready, and still refreshing")
out = v.call("fill", {})
check(bool(out.get("tables", {}).get("ships", {}).get("rows")), "the fleet table is filled")
v.job.start(True)       # Refresh pressed meanwhile
wait(lambda: timeouts)
check(timeouts and timeouts[0] >= 90, f"a slow UEX is given time to answer, saved copy or not ({timeouts})")
timeouts.clear()
gate.set()
check(wait(lambda: not v.job.busy and v.job._next is None and len(told) >= 3), f"refreshed, then the Refresh ran ({told})")
check(told[0] is True and told[1] is False and not v.job.stale, "the first load is marked stale, the second isn't")

# UEX down: the saved data stays, no error over it
age_all()
urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
j = Job("t", lambda f, p: itemfinder._cached(fleet.VEHICLES, 1, fleet._vehicles, f, p))
j.start()
check(wait(lambda: not j.busy) and j.data and not j.err, "UEX down: saved data kept")
j = Job("t", lambda f, p: itemfinder._cached("none.json", 1, fleet._vehicles, f, p))
j.start()
check(wait(lambda: not j.busy) and j.data is None and j.err == "down. Try Refresh later.", "UEX down and nothing saved: the error shows")

# The trade and wiki caches: expired data is taken in saved_first only, and never for a Refresh
for m in (tradedata, wiki):
    n = [0]

    def fetch():
        n[0] += 1
        return n[0]
    m._cached("x.json", 60, fetch)
    os.utime(os.path.join(m.CACHE, "x.json"), (1, 1))
    with netcache.saved_first() as s:
        a = m._cached("x.json", 60, fetch)
    b = m._cached("x.json", 60, fetch)
    with netcache.saved_first():
        c = m._cached("x.json", 60, fetch, True)
    check((a, b, c, s["stale"]) == (1, 2, 3, True), f"{m.__name__}: {(a, b, c)}")

# No more than UEX_AT_ONCE requests at a time
urllib.request.urlopen = slow
peak[0] = 0
broke = []


def ask():
    try:
        tradedata._get(f"{tradedata.UEX}/vehicles")
    except Exception as e:
        broke.append(e)


ts = [threading.Thread(target=ask) for _ in range(9)]
[t.start() for t in ts]
[t.join() for t in ts]
check(peak[0] == netcache.UEX_AT_ONCE, f"at most {peak[0]} UEX requests at once")
check(not broke, f"and every one got its answer {broke}")

print(f"\n{len(fails)} failed" if fails else "\nAll passed.")
sys.stdout.flush()
os._exit(bool(fails))
