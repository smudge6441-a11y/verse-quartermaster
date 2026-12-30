"""Landing on the data screen: it turns to FLIGHT when the gear goes down in the air, or you leave your seat, and
the sink rate warnings hold for a second:  python tests/test_gear.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import screen      # noqa: E402


class Cfg(dict):
    def save(self):
        pass


def turns(steps, page="NAV"):
    """The page after each (gear, landed) step (None: no ship). A page name among the steps is you turning to it."""
    s = screen.Screen(Cfg(screen_page=page), None)
    out = []
    for st in steps:
        if isinstance(st, str):
            s.set_page(st)
            continue
        s.snap = {"ship": {"gear": st[0], "landed": st[1]} if st else None}
        s.see_gear()
        out.append(s.page)
    return out


def seats(steps, page="NAV"):
    """The page after each locomotion step. A page name among the steps is you turning to it."""
    s = screen.Screen(Cfg(screen_page=page), None)
    out = []
    for st in steps:
        if st in screen.PAGES:
            s.set_page(st)
            continue
        s.snap = {"ship": None, "loco": st.removesuffix(" TURRET"), "turret": "Turret" if st.endswith(" TURRET") else ""} if st else None
        s.see_seat()
        out.append(s.page)
    return out


def sinks(steps):
    """The warning level (0 good, 1 ease off, 2 too fast) after each (time, m/s down, height)."""
    s = screen.Screen(Cfg(), None)
    return [s.sink_level(down, alt, now) for now, down, alt in steps]


UP, GOING, DOWN, RISING = ("RETRACTED", False), ("DEPLOYING", False), ("DEPLOYED", False), ("RETRACTING", False)
LANDED = ("DEPLOYED", True)
tests = {
    "sitting down in a turret turns to COMBAT, once": (seats(["ON_FOOT", "SEATED TURRET", "NAV", "SEATED TURRET"]), ["NAV", "COMBAT", "NAV"]),
    "any other seat doesn't": (seats(["ON_FOOT", "SEATED"]), ["NAV", "NAV"]),
    "gear down in the air turns to FLIGHT": (turns([UP, GOING, DOWN]), ["NAV", "FLIGHT", "FLIGHT"]),
    "even if DEPLOYING was too quick to see": (turns([UP, DOWN]), ["NAV", "FLIGHT"]),
    "you can turn away again": (turns([UP, GOING, "COMBAT", DOWN, LANDED]), ["NAV", "FLIGHT", "COMBAT", "COMBAT"]),
    "taking off doesn't turn it": (turns([LANDED, DOWN, RISING, UP]), ["NAV"] * 4),
    "getting into a landed ship doesn't": (turns([None, LANDED]), ["NAV"] * 2),
    "nor does the first look at a ship with its gear down": (turns([DOWN, DOWN]), ["NAV"] * 2),
    "gear up and down again turns it again": (turns([UP, DOWN, "NAV", RISING, DOWN]), ["NAV", "FLIGHT", "NAV", "FLIGHT"]),
    "a real drop: too fast holds through a short gap":
        (sinks([(0, 5.2, 46), (.6, 11.5, 42), (1.1, 2.7, 38), (1.5, 6, 37), (2.1, 9.1, 32)]), [1, 2, 2, 2, 1]),
    "a warning goes once its second is up": (sinks([(0, 7, 50), (.9, 2, 45), (1.1, 2, 44)]), [1, 1, 0]),
    "a gentle descent never warns": (sinks([(0, 2, 60), (1, 4.9, 50), (2, 1, 5)]), [0, 0, 0]),
    "fast but high up is only ease off": (sinks([(0, 20, 300)]), [1]),
    "leaving your seat turns to FLIGHT": (seats(["SEATED", "ON_FOOT"]), ["NAV", "FLIGHT"]),
    "so does going straight out to EVA": (seats(["SEATED", "EVA"]), ["NAV", "FLIGHT"]),
    "on foot you can turn away again": (seats(["SEATED", "ON_FOOT", "MISSIONS", "ON_FOOT", "EVA"]),
                                        ["NAV", "FLIGHT", "MISSIONS", "MISSIONS"]),
    "sitting down doesn't turn it": (seats(["ON_FOOT", "SEATED"]), ["NAV"] * 2),
    "nor does starting on foot, or telemetry coming back": (seats(["ON_FOOT", None, "ON_FOOT"]), ["NAV"] * 3),
    "a ship with no gear data": (turns([("UNSPECIFIED", False)] * 2), ["NAV"] * 2),
}
bad = 0
for name, (got, want) in tests.items():
    bad += got != want
    print("ok  " if got == want else "FAIL", name, "" if got == want else f"{got} not {want}")
print("\nAll passed." if not bad else f"\n{bad} FAILED")
sys.exit(1 if bad else 0)
