"""The data screen's newer pages (screen_more.py), and what's behind them: the armour in Game.log, the rock sum, the
Executive Hangar's clock, the taps, the menu, landings:  python tests/test_more.py"""
import json
import os
import sys
import tempfile
import time

os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import crafting        # noqa: E402
import flight          # noqa: E402
import gear            # noqa: E402
import hangar_clock    # noqa: E402
import rockbreak       # noqa: E402
import sclog           # noqa: E402
import screen          # noqa: E402
import screen_pages    # noqa: E402

gear._fetch = lambda todo: None        # never the real Wiki
real_sync, screen.Screen.hangar_sync = screen.Screen.hangar_sync, lambda self: None      # nor the real timer
fails = 0


def check(got, want, what):
    global fails
    ok = got == want
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got!r}, not {want!r}"))


class Cfg(dict):
    def save(self):
        self.saved = True


def frame(f):
    with open(os.path.join(HERE, "screen", f + ".jsonl"), encoding="utf-8") as fh:
        return flight.norm(json.loads(fh.readline()))


class Live:
    class tel:
        connected_to = "test"

    def frame(self):
        return None


def new(f=None, page="FLIGHT", **cfg):
    s = screen.Screen(Cfg(cfg), Live())
    s.snap = flight.snap(frame(f)) if f else None
    s.set_page(page)
    return s


def words(s, page=None):
    """Everything written on the page, as one line of text."""
    s.out, s.box = [], screen_pages.Pages.box
    getattr(s, "page_" + (page or s.page).lower())()
    return " | ".join("".join(r[0] for r in i[3]) if isinstance(i[3], list) else str(i[3]) for i in s.out if i[0] == "t") + " | " + " | ".join(str(i[5]) for i in s.out if i[0] == "panel")


# ---- what you're wearing
def on(cls, item, port, who="Pilot"):
    return (f"<2026-12-30T13:44:20.415Z> [Notice] <AttachmentReceived> Player[{who}] Attachment[{cls}_{item}, {cls}, {item}] "
            f"Status[persistent] Port[{port}] Elapsed[1.0] [Team_CoreGameplayFeatures][Inventory]")


g = sclog.GameState()
for a in (("body_01", 9901, "Body_ItemPort"), ("rsi_suit_01", 9902, "Armor_Undersuit"), ("qrt_heavy_core_01", 9903, "Armor_Torso"), ("volt_rifle_energy_01", 9904, "wep_stocked_2"),
          ("volt_rifle_energy_01_mag", 9905, "magazine_attach_1"), ("volt_rifle_energy_01_mag", 9906, "magazine_attach"), ("medpen", 9907, "medPen_attach_1")):
    g.feed(on(*a))
w = gear.worn(g.gear)
check((sorted(w["pieces"]), w["mags"], w["pens"], w["grenades"]), (["torso"], 1, 1, 0), "the log says what's on you; the magazine in the gun isn't a spare")
check(w["guns"], [("2", "Rifle energy", 1)], "a gun and the magazines for it")
g.feed(on("volt_rifle_energy_01", 9904, "weapon_attach_hand_right"))
check(gear.worn(g.gear)["guns"], [("Hand", "Rifle energy", 1)], "in your hand it isn't on your back too")
g.feed(on("body_01", 200000000463, "Body_ItemPort"))
check(len(g.gear) > 3, True, "the main menu's stand-in isn't you")
g.feed(on("body_01", 9950, "Body_ItemPort"))
check(gear.worn(g.gear), None, "a new body starts bare")
f = gear.facts({"name": "Core", "sub_type_label": "Heavy", "description_data": [{"name": "Damage Reduction", "value": "40%"}, {"name": "Temp. Rating", "value": "-70 / 100 °C"}]})
check((f["temp"], f["less"], f["kind"]), ([-70, 100], 40, "Heavy"), "the Wiki's facts")
check(gear.set_name(["Palatino Core Moss", "Palatino Legs Moss"]), "Palatino Moss", "the set's name")
check(gear.set_name(["Palatino Core", "Morozov Legs"]), "Mixed armour", "a mixed set")

# ---- the rock
v = rockbreak.verdict(4000, 0, "Lancet MH1")
check((v["need"], round(v["set"], 1), v["can"]), (800.0, 25.6, True), "4,000 kg that doesn't resist takes 800 power")
check(round(rockbreak.verdict(4000, 50, "Hofstede-S1")["need"]), 1231, "the laser takes 30% off the rock's resistance")
check(round(rockbreak.verdict(4000, 50, "Hofstede-S1", counted=True)["need"]), 1600, "but not off the coloured number, which has it in")
check(rockbreak.verdict(4000, 100, "Pitman")["can"], False, "nothing breaks 100%")

# ---- the Executive Hangar's clock
T = 1_000_000.0
c = hangar_clock.at(hangar_clock.began(2, T), T)
check(([x for x, _ in c["lights"]], c["open"], c["left"]), ([True, True, False, False, False], False, 72 * 60), "two green: 72 minutes to go")
c = hangar_clock.at(hangar_clock.began(5, T), T)
check((c["open"], c["left"], all(x for x, _ in c["lights"])), (True, 3600, True), "five green: open for an hour")
c = hangar_clock.at(hangar_clock.began(5, T), T + 13 * 60)
check([x for x, _ in c["lights"]], [True, True, True, True, False], "then they go out from the last")
c = hangar_clock.at(hangar_clock.began(5, T), T + 62 * 60)
check((c["open"], c["left"]), (False, 123 * 60), "then dark, then shut again")
check(all(0 < hangar_clock.at(T, T + m * 60)["left"] <= 125 * 60 for m in range(0, 1000)), True, "never a time that's gone")

# ---- taps
s = new("m60-scm", "HANGAR")
s.press("board:3")
s.press("board:1")
s.press("board:3")
s.press("board:9")
check(s.cfg["exec_boards"], [1], "boards: tapped on, tapped off, and no ninth")
s.press("light:5")
check(("Open now" in words(s), s.cfg.get("saved", True)), (True, True), "setting the clock")
check((s.press("light:0")["ok"], s.press("light:x")["ok"], s.press("v_lights_on")["ok"], s.press("type:5")["ok"]), (False,) * 4, "what isn't on the page does nothing")
s.set_page("MINING")
for k in ("mass", "4", "0", "0", "0", "Back", "0", ".", ".", "ok", "5", "0", "ok"):
    s.press("type:" + k)
check((s.rock_typed, s.typing), ({"mass": 4000.0, "res": 50.0, "counted": False}, None), "typing a rock: the mass, then what it resists")
check("You can break it" in words(s) or "Only just" in words(s), True, "and what the laser makes of it")
was = s.cfg.get("mining_laser")
s.press("laser:next")
check(s.cfg["mining_laser"] != was, True, "another laser")
s.press("rock:new")
check(s.rock_typed, {}, "a new rock")
s.press("type:mass")
s.set_page("NAV")
check(s.typing, None, "turning the page puts the keypad away")
s.set_page("MYPAGE")
s.press("space:0")
s.press("put:refinery")
check(s.cfg["screen_mine"], ["refinery", "levels", "stop", "speed"], "My page: one that's on it already swaps")
s.press("space:1")
s.press("put:hangar")
check((s.spaces()[1], s.choosing), ("hangar", None), "and a new one takes the space")
s.press("put:fuel")
check(s.spaces()[1], "hangar", "but only once you've picked a space")

# ---- blueprints
os.makedirs(crafting.CACHE, exist_ok=True)
with open(os.path.join(crafting.CACHE, "craft-wiki2.json"), "w") as fh:
    json.dump({"blueprints": {"a": {"name": "Gun", "category": "Gun", "ingredients": ["0.5 SCU Agricium", "3× Hadanite"]}, "b": {"name": "Hat", "category": "Hat", "ingredients": ["0.1 SCU Agricium"]}}}, fh)
with open(os.path.join(crafting.CACHE, "mining_strata.json"), "w") as fh:
    json.dump({"ores": [{"name": "Agricium (Ore)", "sig": 3885, "where": [{"name": "Lyria", "system": "Stanton", "share": 0.2}, {"name": "Monox", "system": "Pyro", "share": 0.4}]}]}, fh)
s = new("m60-scm", "BLUEPRINTS", craft_want=["Gun", "Hat", "Gone"])
check([n for n, *_ in s.wanted()], ["Gun", "Hat"], "one the Wiki dropped isn't shown")
check(s.mine_next(s.wanted())[:2], ("Agricium", 2), "the ore most of them want")
check(s.mine_next(s.wanted())[2]["name"], "Lyria", "in the system you're in")
s.press("got:0:0")
check((s.wanted()[0][2][0][2], s.wanted()[1][2][0][2]), (True, False), "got it for one, not the other")
s.press("got:0:0")
check(s.cfg["craft_got"], {}, "and back")
check((s.press("got:7:0")["ok"], s.press("got:-1:0")["ok"]), (False, False), "a tap past the end")
for t in ("got:0:0", "got:0:1", "got:1:0"):
    s.press(t)
check("Ready to make" in words(s), True, "all in hand")

# ---- the menu
s = new("m60-scm", "COMBAT")
s.set_page("MENU")
check((s.page, s.before, s.cfg["screen_page"]), ("MENU", "COMBAT", "COMBAT"), "the menu isn't kept as the page")
s.set_page("NEXT")
check(s.page, "MINING", "NEXT goes on from the page before it")
s.set_page("MENU")
s.out = []
s.page_menu()
check([i[5] for i in s.out if i[0] == "btn"], ["page:" + p for p in screen.PAGES], "a button for every page")

# ---- landings
s = new("landing")
sh = s.snap["ship"]
for t, k in ((0, {"landed": False, "ralt": 20, "vsi": -4.0}), (1, {"landed": False, "ralt": 9, "vsi": -1.5}), (2, {"landed": True, "ralt": 8, "vsi": 0.0}), (3, {"landed": True, "ralt": 8, "vsi": 0.0})):
    s.snap = {**s.snap, "ship": {**sh, **k}}
    s.see_touchdown(t)
check([v for _, v, _ in s.landings], [1.5], "one landing, as fast as it was last coming down")
s.snap = {**s.snap, "ship": {**sh, "landed": False, "ralt": 5000, "vsi": -90.0}}
s.see_touchdown(4)
s.snap = {**s.snap, "ship": {**sh, "landed": True}}
s.see_touchdown(5)
check(len(s.landings), 1, "a respawn on a pad isn't one")

JS = "const CYCLE_DRIFT_MS = 279;\nconst INITIAL_OPEN_TIME = new Date('2026-12-23T19:49:17.924-04:00');"
F = 1798069757.924
got = hangar_clock.read(JS, F + 1000)
check((got["first"], got["cycle"]), (F, 185 * 60 + 0.279), "the timer site's opening and cycle are read")
for js, now in (("", F + 9), (JS.replace("279", "x"), F + 9), (JS, F - 9), (JS, F + 500 * 86400), (JS.replace("-04:00", ""), F + 9), (JS.replace("2026-12", "2026-99"), F + 9)):
    try:
        check(hangar_clock.read(js, now), "ValueError", "a changed script")
    except ValueError:
        check(True, True, "a script it can't use is refused")
for n in (0, 1, 60):
    o = F + n * got["cycle"]
    a, b = (hangar_clock.at(hangar_clock.site_start(got, t), t) for t in (o - 1, o + 1))
    check((a["open"], round(a["left"]), b["open"], round(b["left"])), (False, 1, True, 3599), f"opening {n} is on the second")
now = time.time()
site = {"first": now - 86400, "cycle": 11100.279, "read": now - 120}
s = new(None, "HANGAR", exec_site=site)
check((s.hangar_now()[1], "Xyxyll's timer, checked 2 min ago" in words(s)), (None, True), "the timer sets the clock")
s.press("light:5")
check((s.hangar_now()[0]["open"], "Use timer" in words(s)), (True, True), "what you tap counts over it")
s.press("light:site")
check((s.hangar_now()[1], "Use timer" in words(s)), (None, False), "until you go back to it")
s = new(None, "HANGAR", exec_site=site, exec_hangar={"start": now, "set": now - 13 * 3600})
check(s.hangar_now()[1], None, "or 12 hours are up")
s = new(None, "HANGAR", exec_site=site | {"first": now - 60}, exec_hangar={"start": now, "set": now - 3600})
check(s.hangar_now()[1], None, "or the timer is matched to the game again")
s, fetched = new(None, "HANGAR"), []
hangar_clock.fetch = lambda t: fetched.append(t) or {"first": t - 60, "cycle": 11100.279}
for _ in range(3):
    real_sync(s)
    time.sleep(0.05)
check((len(fetched), s.hangar_now()[0]["open"]), (1, True), "read once, not on every draw")
hangar_clock.fetch = lambda t: hangar_clock.read("", t)
s = new(None, "HANGAR")
real_sync(s)
time.sleep(0.05)
check(("Set the clock" in words(s), s._hangar_next - time.time() < 301), (True, True), "no timer: you set it, and it tries again in 5 minutes")

# ---- the map
s = new("m60-scm")
check((s.spot("MIC-L1 Shallow Frontier Station"), s.spot("Nowhere", "Hurston"), s.spot("Ruin Station")), ("MIC-L1", "Hurston", None), "places it knows")

# ---- every page, in every state, inside its edges
bad = []
for f in (None, "foot", "ship", "landing", "turret", "m60-nav", "fuel-low"):
    for page in screen.PAGES[8:] + ["NAV", "MINING", "MENU"]:
        for state in ({}, {"exec_hangar": {"start": time.time() - 7300, "set": time.time()}, "exec_boards": [1, 2, 3, 4, 5, 6, 7], "craft_want": ["Gun", "Hat"], "exec_site": site}, {"exec_site": site}):
            for tap in (None, "space:2", "type:res"):
                s = new(f, page, **state)
                if tap:
                    s.press(tap)
                text = words(s)
                for i in s.out:
                    if i[0] in ("btn", "panel") and not (7 <= i[1] and i[1] + i[3] <= 1017 and 6 <= i[2] and i[2] + i[4] <= 558):
                        bad.append((f, page, tap, i))
                    if i[0] == "t" and float(i[4][1:]) < 14:
                        bad.append((f, page, "small", i))
                if not text.strip(" |"):
                    bad.append((f, page, "nothing"))
                s.out = []
                s.shrunk(page.lower())
                bad += [(f, page, "wide", i) for i in s.out if i[0] in ("btn", "panel") and not (0 <= i[1] and i[1] + i[3] <= 2048 and 50 <= i[2] and i[2] + i[4] <= 536)]
for k in screen.screen_more.SPACES:
    for f in (None, "foot", "ship"):
        s = new(f, "MYPAGE", screen_mine=[k])
        words(s)
check(bad[:3], [], "every page draws inside its edges, with nothing too small")
s = new("m60-scm")
s.state.player = "Pilot"
s.warnings = lambda: []
check(s.footer()["parts"][0][1], "Pilot", "your name is on the bottom bar")
s.warnings = lambda: [("Hydrogen low", "red")]
check("Pilot" in str(s.footer()), False, "a warning takes its room")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
