"""The threat lights with slow sticks, no real devices:  python tests/test_threat_lights.py"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import virpil_leds as v    # noqa: E402

fails, sent, lock = 0, [], threading.Lock()
SLOW = {"a": 0.0, "b": 0.3}       # seconds a message takes


def check(ok, what):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", what)


def send(path, command, leds=()):
    time.sleep(SLOW[path])
    if SLOW[path] < 0.0:
        raise OSError("gone")
    with lock:
        sent.append((path, command, leds[0][1] if leds else None))


v.devices, v._send = lambda: ["a", "b"], send
got = lambda p: [(c, x) for q, c, x in sent if q == p]      # noqa: E731
s = v.Sticks()
t = time.monotonic()
check(s.show(v.AMBER) == 2 and time.monotonic() - t < 0.1, "asking doesn't wait for the sticks")
time.sleep(0.15)
check(got("a") == [(101, v.AMBER)], "one grip message a colour: the quick stick is done while the slow one is still busy")
s.show(v.RED)
check(s.settle(3), "both catch up")
check(got("b") == [(101, v.AMBER), (101, v.RED)], "the slow one goes on to the newest colour")
s.show(v.AMBER)
s.show(None)
check(s.settle(3) and got("a")[-1] == got("b")[-1] == (100, None), "a quick hit, then clear, ends on their own colours")
sent.clear()
e = v.Sticks(every=True)
e.show(v.RED)
check(e.settle(3) and got("a") == [(c, v.RED) for c in (101, 102, 103)], "stick_lights all: the base's LEDs too")
SLOW["a"] = 5
s.show(v.RED)
check(not s.settle(0.3), "leaving doesn't wait for ever")

import game_companion as g    # noqa: E402
SLOW.update(a=0.4, b=0.4)
sys.modules.pop("signalrgb_alert", None)
tl = g.ThreatLights(dict(g.DEFAULTS, virpil=True))
order = []
tl.rgb = type("R", (), {"load": lambda self, p: order.append(p) or True})()
lit = lambda **a: {"vehicle": {"state": {"annunciators": a}}}      # noqa: E731
t = time.monotonic()
tl.update(lit(radr="MAJOR_ON"), now=10)
time.sleep(0.1)
tl.update(lit(radr="MAJOR_ON", hit="MAJOR_FLASHING"), now=11)
time.sleep(0.1)
tl.update(lit(radr="NOMINAL"), now=20)
time.sleep(0.1)
check(len(order) == 3 and tl.applied == "normal", "the room lights follow every change, with both sticks slow")
tl.off()
check(got("b")[-1] == (100, None), "at exit the sticks are back to normal")
check(g.ThreatLights(dict(g.DEFAULTS, signalrgb=True)).sticks is None, "VIRPIL off: SignalRGB leaves the sticks alone")
only = g.ThreatLights(dict(g.DEFAULTS, virpil=True))
check(only.sticks and not only.rgb and not only.signal, "VIRPIL on by itself: only the sticks")


class Cfg(dict):
    def save(self):
        pass


def lights_on(**game):
    c = g.Companion(Cfg(game=game), None).cfg
    return c["signalrgb"], c["virpil"]


g.extras.on = lambda: True
check(lights_on(enabled=True, signalrgb=False) == (True, True), "with the extras file both lights are on")
g.extras.on = lambda: False
check(lights_on(enabled=True, signalrgb=True) == (False, False), "without it neither is, whatever old settings say")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
