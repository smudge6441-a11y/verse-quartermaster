"""The data screen's ship picture changes when the ship opens out (a Hull C's cargo spindles):
python tests/test_ship_shape.py"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import holo  # noqa: E402
import sclog  # noqa: E402
import screen_pages  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


class Ships:
    extended = staticmethod(holo.Ships.extended)
    made = {"misc_hull_c", "misc_hull_c_extended", "cutter"}

    def frames(self, ship, accent, size):
        return ["picture"] if ship["id"] in self.made else None


hull = {"id": "misc_hull_c", "name": "Hull C", "holo": "closed.glb", "extended": "open.glb", "top": "top.webp"}
cutter = {"id": "cutter", "name": "Cutter", "holo": "cutter.glb", "extended": None, "top": None}
page = screen_pages.Pages()
drop = {"loaded": False, "begun": set(), "done": False, "lost": False}
jobs = []
page.state = types.SimpleNamespace(loading_area=False, hauls=types.SimpleNamespace(list=lambda: jobs))
page.haul_jobs = lambda: jobs
page.ships, page.theme = Ships(), lambda: screen_pages.THEME


def shown(ship, shape, speed=0.0):
    page.snap = {"ship": {"shape": shape, "speed": speed}}
    m, frames = page.picture(ship, (310, 212))
    return m["id"] if frames else None


for shape, want in (("UNSPECIFIED", "misc_hull_c"), ("RETRACTED", "misc_hull_c"), ("DEPLOYING", "misc_hull_c_extended"),
                    ("DEPLOYED", "misc_hull_c_extended"), ("RETRACTING", "misc_hull_c")):
    check(shown(hull, shape) == want, f"Hull C, {shape}: {want}")
check(shown(cutter, "DEPLOYED") == "cutter", "a ship with no opened-out model keeps its own")
for what, now, ship, want in (("nothing loaded yet", {}, hull, "misc_hull_c"),
                              ("being loaded", {"begun": {"Everus Harbor"}}, hull, "misc_hull_c_extended"),
                              ("loaded", {"loaded": True}, hull, "misc_hull_c_extended"),
                              ("delivered", {"loaded": True, "done": True}, hull, "misc_hull_c"),
                              ("lost with the ship", {"loaded": True, "lost": True}, hull, "misc_hull_c"),
                              ("another ship, loaded", {"loaded": True}, cutter | {"extended": "open.glb"}, "cutter")):
    jobs[:] = [{"drops": [drop | now]}]
    check(shown(ship, "UNSPECIFIED") == want, f"cargo {what}: {want}")
jobs.clear()
g = sclog.GameState()
tip = ('<2026-12-26T20:16:18.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "Cargo Transfer - Alignment: To transfer '
       'cargo, maintain alignment of your ship in the loading area. " [11] to queue. New queue size: 1, MissionId: '
       '[00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
check(not g.loading_area, "not in a loading area to begin with")
g.feed(tip)
check(g.loading_area, "the game's Cargo Transfer tip: in a loading area")
page.state.loading_area = True
check(shown(hull, "UNSPECIFIED") == "misc_hull_c_extended", "stopped in a loading area, no crates yet: opened out")
check(shown(hull, "UNSPECIFIED", 90.0) == "misc_hull_c", "flying off empty: folded")
check(shown(cutter, "UNSPECIFIED") == "cutter", "another ship there: its own")
page.state.loading_area = False
Ships.made = {"misc_hull_c"}
check(shown(hull, "DEPLOYED") == "misc_hull_c", "the usual picture stays until the other one is drawn")
Ships.made = set()
check(shown(hull, "DEPLOYED") is None, "nothing drawn yet: none")
page.snap = None
Ships.made = {"misc_hull_c", "misc_hull_c_extended"}
check(page.picture(hull, (310, 212))[0]["id"] == "misc_hull_c", "out of the seat: the usual one")
check(holo.Ships.extended(hull)["holo"] == "open.glb" and hull["holo"] == "closed.glb", "it uses the opened-out model")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
