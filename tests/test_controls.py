"""The data screen's CONTROLS page, landing guide and tilting ship:  python tests/test_controls.py   (nothing is sent to a game)"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import controls    # noqa: E402
import flight      # noqa: E402
import holo        # noqa: E402
import screen      # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


class Cfg(dict):
    def save(self):
        pass


def frame(name="landing"):
    with open(os.path.join(HERE, "screen", name + ".jsonl"), encoding="utf-8") as f:
        return flight.norm(json.loads(f.readline()))


SHIP = flight.snap(frame())["ship"]


def ship(**kw):
    return dict(SHIP, **kw)


class Live:
    """A game that remembers what it was sent."""
    class tel:
        connected_to = "test"

    def __init__(self, f):
        self.f = f

    def frame(self):
        return self.f


def on_page(f=None):
    s = screen.Screen(Cfg(screen_page="CONTROLS"), Live(f or frame()))
    s.sent = []
    s.answers = "OK"
    s.send_action = lambda a: (s.sent.append(a), s.answers)[1]
    return s


# ---- what can be sent
check(sorted(a for a in controls.ACTIONS if any(w in a for w in ("eject", "destruct", "exit", "jettison"))), [], "nothing that ends the flight is on a button")
check(len(controls.ACTIONS), sum(1 for c in controls.ALL for a in c.actions if a), "no two buttons do the same thing")
check(all(set(c.risky) <= set(c.actions) for c in controls.ALL), True, "every second-tap action belongs to its button")
s = on_page()
s.press("unlock")
for bad in ("v_eject", "v_self_destruct", "", "page:NAV"):
    s.press(bad)
check(s.sent, [], "an action that isn't on a button is never sent")

# ---- the lock
s = on_page()
s.press("v_lights_on")
check(s.sent, [], "locked: a tap does nothing")
s.press("unlock")
s.press("v_lights_on")
check(s.sent, ["v_lights_on"], "unlocked: it's sent")
s.press("lock")
s.press("v_lights_on")
check(s.sent, ["v_lights_on"], "locked again")
s.press("unlock")
s.set_page("NAV")
s.press("v_lights_on")
s.set_page("CONTROLS")
s.press("v_lights_on")
check(s.sent, ["v_lights_on"], "turning the page locks it")
p = controls.Panel()
p.unlock(100)
check((p.open(119), p.open(121)), (True, False), "it locks itself after 20 seconds")
p.tap("v_lights_on", ship(lights_on=False), 119)
check(p.open(138), True, "a tap keeps it open")

# ---- what a tap does goes by the ship
check(controls.now(controls.ALL[0], ship(gear="DEPLOYED")), (True, "v_retract_landing_system"), "gear down: a tap raises it")
check(controls.now(controls.ALL[0], ship(gear="RETRACTING")), ("Moving", None), "gear moving: no tap until it's there")
check("v_vtol_on" in controls.offered(ship(vtol="UNSPECIFIED")), False, "no VTOL on this ship: no button")
p = controls.Panel()
p.unlock(0)
check(p.tap("v_lights_off", ship(lights_on=False), 1), None, "a tap on what it showed before does nothing")
check(p.tap("v_lights_on", None, 1), None, "nor one with no ship")

# ---- the second tap
air, down = ship(landed=False, power={"powerplants": True}), ship(landed=True, power={"powerplants": True})
p = controls.Panel()
p.unlock(0)
got = [bool(p.tap("v_power_set_off", air, t)) for t in (1, 1.1, 2)]
check(got, [False, False, True], "power off in the air takes a second tap, and a bounce isn't one")
p.unlock(10)
check([bool(p.tap("v_power_set_off", air, t)) for t in (10, 15)], [False, False], "a second tap too late is a first one")
check(bool(p.tap("v_power_set_off", down, 16)), True, "landed: one tap")
p = controls.Panel()
p.unlock(0)
p.tap("v_power_set_off", air, 1)
p.tap("v_lights_on", dict(air, lights_on=False), 2)
check(bool(p.tap("v_power_set_off", air, 3)), False, "another button in between starts it over")

# ---- the game's answer
s = on_page()
s.answers = "MAP_INACTIVE"
s.press("unlock")
s.press("v_lights_on")
check(s.controls.said["lights"][1:], ("Not from this seat", False), "it says why nothing happened")
check(s.controls.sending, False, "and is ready for the next tap")


def fail(a):
    raise RuntimeError("no")


s.send_action = fail
try:
    s.press("v_lights_on")
except RuntimeError:
    pass
check(s.controls.sending, False, "even after an error")

# ---- landing
s = screen.Screen(Cfg(), None)
a = s.approach(ship(ralt=108.2, vsi=-4.0, speed=5.0))
check((round(a["height"], 1), a["known"], round(a["drift"], 1), a["word"]), (108.2, False, 3.0, "Good"), "drift is what's left of the speed")
check(round(a["secs"]), 27, "how long until it's down")
for t in (0, 1, 2.5):
    s.snap = {"ship": ship(landed=True, ralt=8.2, speed=0.0)}
    s.see_landed(t)
check(s.cfg.get("gear_heights"), {"ORIG_m60": 8.2}, "standing on its gear: the height is remembered")
check((s.approach(ship(ralt=8.2, vsi=0.0, speed=0.0))["height"], s.approach(ship(ralt=18.2, vsi=0.0, speed=0.0))["height"]), (0.0, 10.0), "and counts from there")
check(s.approach(ship(**{"class": "AEGS_Sabre", "ralt": 18.2, "vsi": 0.0}))["height"], 18.2, "but not for another ship")
s = screen.Screen(Cfg(), None)
s.snap = {"ship": ship(landed=True, ralt=8.2, speed=0.0)}
s.see_landed(0)
s.snap = {"ship": ship(landed=False, ralt=9.0)}
s.see_landed(1)
s.snap = {"ship": ship(landed=True, ralt=8.2, speed=0.0)}
s.see_landed(2.5)
check(s.cfg.get("gear_heights"), None, "a bounce isn't standing still")
word = lambda **k: screen.Screen(Cfg(), None).approach(ship(**k))["word"]      # noqa: E731
check([word(ralt=20, vsi=0.0, speed=20.0), word(ralt=400, vsi=0.0, speed=200.0), word(ralt=50, vsi=-12.0, speed=12.0)], ["Sliding", "Good", "Too fast"], "what it says")

# ---- every page and layout draws
for f in ("landing", "ship", "m60-nav", "foot", "turret"):
    for how in ("page_", "edge_"):
        for open_ in (False, True):
            s = on_page(frame(f))
            s.snap = flight.snap(frame(f))
            s.box = screen.screen_edge.X, screen.screen_edge.Y, screen.screen_edge.W, screen.screen_edge.H
            if how == "page_":
                s.box = screen.screen_pages.Pages.box
            if open_:
                s.press("unlock")
            for page in ("controls", "flight"):
                s.out = []
                getattr(s, how + page)()
                x0, y0, w, h = s.box
                out = [i for i in s.out if i[0] in ("btn", "panel") and not (x0 - 1 <= i[1] and i[1] + i[3] <= x0 + w + 1 and y0 - 1 <= i[2] and i[2] + i[4] <= y0 + h + 1)]
                if out or not s.out:
                    check(out or "nothing", [], f"{f} {how}{page} fits")
                acts = [i[5] for i in s.out if i[0] == "btn" and i[5].startswith("v_")]
                if page == "controls" and (bool(acts) != (open_ and f != "foot")):
                    check(acts, None, f"{f} {how}{page}: buttons only when unlocked, in a ship")
print("ok   every page draws in its place")


# ---- the tilt
def flown(headings, speed=200.0, climb=0.0, landed=False, step=0.15):
    m = flight.Motion()
    for i, h in enumerate(headings):
        out = m.see({"vehicle": {"state": {"class_name": "X", "flight": {"state": {"is_landed": landed}, "instruments": {
            "heading": h, "speed": speed, "vertical_speed_indicator": climb}}}}}, i * step)
    return out


check(flown([90] * 9), {"bank": 0.0, "pitch": 0.0}, "straight and level")
check(flown([i * 4 for i in range(12)])["bank"] > 20, True, "turning right banks right")
check(flown([-i * 4 % 360 for i in range(12)])["bank"] < -20, True, "turning left, past north, banks left")
check(flown([0, 180, 0, 180])["bank"], 0.0, "the compass flipping over isn't a turn")
check(flown([90] * 12, climb=100.0)["pitch"] > 10, True, "climbing lifts the nose")
check(flown([90] * 12, speed=10.0, climb=10.0)["pitch"], 0.0, "rising off a pad doesn't")
check(flown([i * 4 for i in range(12)], landed=True)["bank"], 0.0, "nor does anything on the ground")
m = flight.Motion()
check(m.see(None, 0), {"bank": 0.0, "pitch": 0.0}, "no game")
check((holo.bank(holo.FRAMES // 2), holo.bank(0) == -holo.bank(holo.FRAMES - 1), holo.BANK_DEG), (0.0, True, flight.Motion.BANK), "the frames match the banks")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
