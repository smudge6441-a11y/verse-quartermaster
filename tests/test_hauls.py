"""Hauling contracts from Game.log to the HAULING page's stops:  python tests/test_hauls.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hauls    # noqa: E402
import sclog    # noqa: E402

fails, clock = 0, 0
A, B, C, D = (x * 8 + "-1111-1111-1111-111111111111" for x in "abcd")
NONE = "00000000-0000-0000-0000-000000000000"


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


def at():
    global clock
    clock += 1
    return f"<2026-12-20T18:{clock // 60:02d}:{clock % 60:02d}.000Z> [Notice] "


def note(text, mid=NONE, oid=""):
    return (f'{at()}<SHUDEvent_OnNotification> Added notification "{text}: " [1] to queue. New queue size: 1, '
            f"MissionId: [{mid}], ObjectiveId: [{oid}] [Team_CoreGameplayFeatures][Missions][Comms]")


def marker(mid, oid, contract="HaulCargo_AToB_NonMetal_Silicon_Stanton4_SupplyGrade"):
    return (f"{at()}<CLocalMissionPhaseMarker::CreateMarker> Creating objective marker: missionId [{mid}], generator name [Covalex_Hauling], "
            f"contract [{contract}], contractDefinitionId[1], objectiveId [{oid}], markerEntityId [2675], zoneHostId [1] [Missions]")


def finished(mid, oid, state="COMPLETED", created=0):
    return (f"{at()}<ObjectiveUpserted> Received ObjectiveUpserted push message for: mission_id {mid} - objective_id {oid} - "
            f"state MISSION_OBJECTIVE_STATE_{state} - created {created} - flags=ShowInLog| [Team_GameServices][Missions]")


def end(mid, kind="Complete"):
    return f"{at()}<EndMission> Ending mission for player. MissionId[{mid}] Player[Tester] PlayerId[1] CompletionType[{kind}] Reason[Mission Ended] [Missions]"


s = sclog.GameState()


def feed(*lines):
    for x in lines:
        s.feed(x)
    return s.hauls.list()


def short(jobs, here=None):
    return [(x["place"], *(hauls.words(x[k]) for k in ("load", "drop"))) for x in hauls.stops(jobs, here)]


SF, PT, EH = "Shallow Frontier Station", "Port Tressler", "Everus Harbor"
# as the game logged a real one: the pickup only by its marker, and markers before the title
jobs = feed(marker(A, "pickup_x_0"), marker(A, "dropoff_x_0"),
            note("Contract Accepted:  Rookie Rank - Direct Medium Cargo Haul - Shallow Frontier Station at microTech's L1 Lagrange point > "
                 "Port Tressler above microTech <EM4>[BP?]</EM4> <EM4>[50–4,000 Rep]</EM4>", A),
            note("New Objective: Deliver 0/91 SCU of Silicon to Port Tressler", A, "dropoff_x_0"))
check(jobs[0]["from"], [SF], "where from, out of the title")
check(short(jobs), [(SF, "91 Silicon", ""), (PT, "", "91 Silicon")], "load first, then drop")
check((hauls.to_load(jobs), hauls.aboard(jobs)), ((91, False), (0, False)), "all of it to load")

# a second from the same place, and one bringing cargo there
jobs = feed(marker(B, "pickup_y_0"), note(f"Contract Accepted:  Haul - {SF} at microTech's L1 Lagrange point > {EH} above Hurston", B),
            note(f"New Objective: Deliver 0/1,200 SCU of Tin to {EH}", B, "dropoff_y_0"),
            marker(C, "pickup_z_0"), note(f"Contract Accepted:  Haul - {PT} above microTech > {SF} at microTech's L1 Lagrange point", C),
            note(f"New Objective: Deliver 0/40 SCU of Silicon to {SF}", C, "dropoff_z_0"))
check(short(jobs)[0], (SF, "91 Silicon, 1,200 Tin", ""), "one stop for everything at a place")
jobs = feed(finished(A, "pickup_x_0"))
check((hauls.to_load(jobs), hauls.aboard(jobs)), ((1240, False), (91, False)), "one loaded")
check(short(jobs)[0], (PT, "40 Silicon", "91 Silicon"), "a stop that drops and loads")
check([x[0] for x in short(jobs)], [PT, SF, EH], "in the order for the fewest stops")
check(short(jobs, "MIC-L1 Shallow Frontier Station")[0][0], SF, "where you are comes first, however the game writes it")
title = "Rookie Rank - Direct Medium Cargo Haul - Shallow Frontier Station at microTech's L1 Lagrange point > Port Tressler above microTech"
s.hauls.tracked("", title, "Deliver 31/91 SCU of Silicon to Port Tressler")
check(s.hauls.list()[0]["drops"][0]["got"], 31, "the tracked contract's SCU counts as it goes")
check(hauls.aboard(s.hauls.list()), (60, False), "and leaves the ship")

jobs = feed(finished(A, "dropoff_x_0"), end(A), note("Awarded 51250 aUEC"))
check((len(jobs), s.hauls.done, s.hauls.earned), (2, 1, 51250), "delivered and paid")
jobs = feed(note("Awarded 9000 aUEC"))
check(s.hauls.earned, 51250, "money for something else isn't a haul's")
jobs = feed(end(B, "Abandon"), note("Awarded 700 aUEC"))
check((len(jobs), s.hauls.done, s.hauls.earned), (1, 1, 51250), "abandoned: gone, and not counted")

# several drops, from one place; and a contract that isn't a haul
jobs = feed(end(C, "Fail"), marker(D, "pickup_a_0"), note(f"Contract Accepted:  Large Multi-Delivery Supply Run - from {PT} above microTech", D),
            note(f"New Objective: Deliver Iron to {SF}: 0/10 SCU", D, "dropoff_b_0"), note(f"New Objective: Deliver 0/20 SCU of Iron to {EH}", D, "dropoff_c_0"),
            note("Contract Accepted:  Verified Bounty: Someone", A), note("New Objective: Go to Magda Cave", A, "48f4c8f0"))
check([(d["to"], d["scu"], d["from"][0]) for d in jobs[0]["drops"]], [(SF, 10, PT), (EH, 20, PT)], "several drops, and only the haul")
jobs = feed(finished(D, "pickup_a_0"))
check(hauls.aboard(jobs), (30, False), "its one pickup loads them all")
check(short(feed(finished(D, "dropoff_c_0"))), [(SF, "", "10 Iron")], "a drop done leaves the rest")

# several pickups for one drop: aboard once they're all done
jobs = feed(end(B), marker(B, "pickup_m_0"), marker(B, "pickup_m_1"), note(f"Contract Accepted:  Haul - {SF} at microTech's L1 Lagrange point, {EH} above Hurston > {PT}", B),
            note(f"New Objective: Deliver 0/50 SCU of Waste to {PT}", B, "dropoff_m_0"), finished(B, "pickup_m_0"))
check([d["loaded"] for d in jobs[-1]["drops"]], [False], "one pickup of two: not all aboard")
check([d["loaded"] for d in feed(finished(B, "pickup_m_1"))[-1]["drops"]], [True], "both: aboard")
feed(end(B, "Abandon"))

feed(end(A), end(D), note("Awarded 5 aUEC"))
check((s.hauls.done, s.hauls.list()), (2, []), "a bounty ending isn't a haul")
for t, want in ((f"Haul - {SF} at the L4 Lagrange of Pyro II, {EH} above Hurston > {PT}", [SF, EH]), ("DEAD SAINTS - Rookie Rank - Small Cargo Haul - Checkmate at the L4 Lagrange of Pyro II > Ruin Station [100 Rep]", ["Checkmate"]),
                ("First Haul in System", [])):
    check(hauls.origins(t), want, f"from: {t[:40]}")
check(short([{"from": [], "drops": [{"item": "Tin", "scu": 5, "got": 0, "to": PT, "from": [None], "parts": False, "loaded": False, "begun": set(), "started": False, "done": False, "lost": False}]}])[0][0], None, "a pickup it doesn't name")

# three accepted one after another (2026-12-23): only the first, the tracked one, gets its objective's text
s = sclog.GameState()
ICE, AGRI = "HaulCargo_AToB_Processed_PressurizedIce_Stanton_SmallGrade", "HaulCargo_Multi2ToSingle_Processed_AgriculturalSupplies_Stanton_SmallGrade"
t2 = "Junior Rank - Direct Small Cargo Haul - Port Tressler above microTech > Seraphim Station above Crusader"
jobs = feed(marker(A, "pickup_a_0", AGRI), marker(A, "pickup_a_1", AGRI), marker(A, "dropoff_a_0", AGRI),
            note(f"Contract Accepted:  Junior Rank - Small Cargo Haul - Seraphim Station above Crusader, {PT} above microTech > {EH} above Hurston <EM4>[50–4,000 Rep]</EM4>", A),
            note(f"New Objective: Deliver 0/13 SCU of Agricultural Supplies to {EH}", A, "dropoff_a_0"),
            marker(B, "dropoff_b_0", ICE), marker(B, "pickup_b_0", ICE), note(f"Contract Accepted:  {t2} <EM4>[BP?]</EM4> <EM4>[50–4,000 Rep]</EM4>", B))
check(short(jobs, "Port Tressler"), [(PT, "part of 13 Agricultural Supplies, ? Pressurized Ice", ""), ("Seraphim Station", "part of 13 Agricultural Supplies", "? Pressurized Ice"),
                                     (EH, "", "13 Agricultural Supplies")], "the untracked one shows, and each pickup is a stop")
check([x["contracts"] for x in hauls.stops(jobs, "Port Tressler")], [2, 2, 1], "how many contracts share a stop")
check(hauls.to_load(jobs), (13, True), "13 and something to load")
check(short(feed(finished(A, "pickup_a_1", "INPROGRESS", 1))), short(jobs), "an objective being made isn't progress")
jobs = feed(finished(A, "pickup_a_1", "INPROGRESS"))
check([x[1] for x in short(jobs, PT)[:2]], ["part of 13 Agricultural Supplies (not finished), ? Pressurized Ice", "part of 13 Agricultural Supplies"], "loading that stopped part way says so")
jobs = feed(finished(A, "pickup_a_1"))
check((short(jobs)[1][:2], jobs[0]["picked"]), (("Seraphim Station", "part of 13 Agricultural Supplies"), (1, 2)), "the first pickup done: only the other's left")
s.hauls.tracked("not a mission id", t2 + " [BP?]", "Deliver 0/40 SCU of Pressurized Ice to Seraphim Station")
check(hauls.to_load(s.hauls.list()), (53, False), "tracking it fills in its SCU")
s.hauls.tracked(A, "", f"Deliver 5/13 SCU of Agricultural Supplies to {EH}")
check(s.hauls.list()[0]["drops"][0]["got"], 5, "found by its id too")
s.hauls.tracked("", "Verified Bounty", "Deliver 0/9 SCU of Iron to Levski")
check([d["scu"] for h in s.hauls.list() for d in h["drops"]], [13, 40], "another contract changes nothing")
jobs = feed(finished(B, "pickup_b_0"), finished(B, "dropoff_b_0", "INPROGRESS"))
check([x[2] for x in short(jobs) if x[0] == "Seraphim Station"], ["~8 Pressurized Ice left"], "and so does a delivery")
jobs = feed(finished(B, "dropoff_b_0"), end(B), note("Awarded 100 aUEC"))
check((len(jobs), s.hauls.earned), (1, 100), "and it's paid like the rest")
check([hauls.cargo(x) for x in (ICE, "HaulCargo_AToB_NonMetal_Silicon_Stanton4_SupplyGrade", "Something")], ["Pressurized Ice", "Silicon", "Cargo"], "cargo from the game's name for it")

# the order to fly them (2026-12-23): Port Tressler twice, once to load and once to drop
s, BP = sclog.GameState(), "Baijini Point"
CARBON = "HaulCargo_SingleToMulti2_NonMetal_Carbon_Stanton_SmallGrade"
jobs = feed(marker(A, "pickup_a_0", AGRI), marker(A, "dropoff_a_0", AGRI), note(f"Contract Accepted:  Rookie Rank - Direct Small Cargo Haul - {PT} above microTech > {EH} above Hurston", A),
            marker(B, "pickup_b_0", CARBON), marker(B, "pickup_b_1", CARBON),
            note(f"Contract Accepted:  Rookie Rank - Extra Small Cargo Haul - {BP} above ArcCorp > {PT} above microTech, {EH} above Hurston", B),
            note(f"New Objective: Deliver 0/4 SCU of Carbon to {PT}", B, "dropoff_b_0"), note(f"New Objective: Deliver 0/5 SCU of Carbon to {EH}", B, "dropoff_b_1"))
want = [(PT, "? Agricultural Supplies", ""), (BP, "9 Carbon", ""), (EH, "", "? Agricultural Supplies, 5 Carbon"), (PT, "", "4 Carbon")]
check(short(jobs, PT), want, "load here, and come back to drop")
check([(x["here"], x["contracts"]) for x in hauls.stops(jobs, PT)], [(True, 1), (False, 1), (False, 2), (False, 1)], "here is the visit you're on, and only one is shared")
jobs = feed(finished(A, "pickup_a_0"))
check((short(jobs, PT), hauls.stops(jobs, PT)[0]["here"]), (want[1:], False), "loaded: the rest, and nothing to do here now")
# to another system: the objective only names the system, the title has the station (a real one, 2026-12-23)
s, keys = sclog.GameState(), [f"_p_{n}" for n in range(3)]
jobs = feed(*(marker(A, kind + k, "HaulCargo_AToB_Interstellar_Bulk_Plas_Scr_Cob") for kind in ("dropoff", "pickup") for k in keys),
            note(f"Contract Accepted:  Rookie Hauler Needed for Direct Bulk Shipment - {BP} above ArcCorp > Ruin Station above Pyro VI <EM4>[50–1,000 Rep]</EM4>", A))
s.hauls.tracked("", s.hauls.active[A]["title"], "Deliver 0/288 SCU of Hydrogen Fuel to Pyro System")
check(short(s.hauls.list())[-1][0::2], ("Ruin Station", "288 Hydrogen Fuel, ? Cargo"), "a system in the telemetry: its SCU, and the title's station")
jobs = feed(*(finished(A, "pickup" + k) for k in keys), note("New Objective: Deliver 0/288 SCU of Hydrogen Fuel to Pyro System", A, "dropoff_p_0"),
            note("New Objective: Deliver 0/96 SCU of Scrap to Pyro System", A, "dropoff_p_1"), note("New Objective: Deliver 0/40 SCU of Cobalt to Pyro System", A, "dropoff_p_2"))
check(short(jobs), [("Ruin Station", "", "288 Hydrogen Fuel, 96 Scrap, 40 Cobalt")], "a system in the objectives: the title's station")
check([hauls.no_dock("MISC Hull C", at) for at in ("Pyro System", "Ruin Station", "Patch City")], [False, False, True], "no dock warning for a system")
# the ship is destroyed with it aboard (as the game logged a real one, 2026-12-23)
def wreck(ship, vid, owner=1):
    return (f"{at()}<Vehicle Destroyed> Vehicle '{ship}_{vid}' [{vid}] class '{ship}' (owner player [{owner}], driver [0]) destroyed: "
            f"reason [Collision] level [0] -> [2] flags [4066] killer 'Tester' [1] authority [0] [Team_CGP4][Vehicle]")


s.player, s.player_id, s.ship = "Tester", "1", "MISC Hull C"
feed(marker(B, "pickup_q_0"), marker(B, "dropoff_q_0"), note(f"Contract Accepted:  Haul - {PT} above microTech > {EH} above Hurston", B),
     note(f"New Objective: Deliver 0/50 SCU of Tin to {EH}", B, "dropoff_q_0"))
lost = lambda: [any(d["lost"] for d in h["drops"]) for h in s.hauls.list()]      # noqa: E731
feed(wreck("MISC_Hull_C", 1020014179901, owner=2), wreck("AEGS_Gladius", 1020014179902))
check((lost(), hauls.aboard(s.hauls.list())), ([False, False], (424, False)), "somebody else's Hull C, or your parked fighter: nothing lost")
jobs = feed(wreck("MISC_Hull_C", 1020014179903), note("New Objective: Deliver 0/288 SCU of Hydrogen Fuel to Pyro System", A, "dropoff_p_0"))
check((lost(), hauls.aboard(jobs), hauls.to_load(jobs)), ([True, False], (0, False), (50, False)), "your ship: what was aboard is lost, what wasn't loaded isn't")
check(short(jobs), [(PT, "50 Tin", ""), (EH, "", "50 Tin")], "and there's no stop for it")
left = lambda mid, who: f"{at()}<PlayerLeft> Received PlayerLeft push message for: mission_id {mid} - player_id {who} [Team_GameServices][Missions]"      # noqa: E731
check(len(feed(left(A, 2))), 2, "somebody else left a shared contract: it's still yours")
check((len(feed(left(A, 1))), A in s.contracts, s.hauls.done), (1, False, 0), "gone when you quit to the menu, and not counted as delivered")
check((len(feed(end(B, "Abandon"))), s.hauls.done), (0, 0), "gone once it's abandoned")
one = lambda place, here, **k: {"place": place, "here": here, "load": {}, "drop": {}, **k}      # noqa: E731
route = [one(EH, False, load={"Tin": 1}), one(BP, False, drop={"Tin": 1}), one(PT, False, drop={"Tin": 1})]
check([hauls.now(route, at) for at in (None, "Stanton space", PT)], ["FLY TO", "FLY TO", f"FLY TO  ·  NOTHING TO DO AT {PT.upper()} YET"],
      "where to go next, and that a later stop has nothing to do yet")
check(hauls.now([one(EH, True, load={"Tin": 1}, drop={"Tin": 1})], EH), "YOU'RE HERE: DROP AND LOAD NOW", "at the next stop")
big = tuple(((i % 9,), (i * 5 + 1) % 9) for i in range(24))
began = time.perf_counter()
path = hauls._order(big, None)
check((all(any(a[0] in path[:k] and p == b for k, p in enumerate(path)) for a, b in big if a[0] != b), time.perf_counter() - began < 1), (True, True), "24 contracts are all done, and quickly")
for ship, where, want in (("Hull C", "Wide Forest Station", True), ("Hull C", PT, False), ("Hull C", "Checkmate", False), ("Hull C", "Terra Gateway (Stanton)", False),
                       ("Hull C", "Ruin Station", False), ("Hull C", None, False), ("Hull A", "Wide Forest Station", False), ("", PT, False)):
    check(hauls.no_dock(ship, where), want, f"no loading dock: {ship or 'ship not known'} at {where}")

# a contract with somewhere that has no autoload is flagged, whatever the ship, until what's there is done
WF = "Wide Forest Station"
g = sclog.GameState()
flags = lambda: [hauls.no_autoload(h) for h in g.hauls.list()]      # noqa: E731
for x in (marker(A, "pickup_a_0"), marker(A, "dropoff_a_0"), note(f"Contract Accepted:  Haul - {WF} above ArcCorp > {EH} above Hurston", A),
          marker(B, "pickup_b_0"), marker(B, "dropoff_b_0"), note(f"Contract Accepted:  Haul - {PT} above microTech > {EH} above Hurston", B)):
    g.feed(x)
check(flags(), [[WF], []], "picked up where there's no autoload: flagged as it's accepted, and only that one")
g.feed(finished(A, "pickup_a_0"))
check(flags(), [[], []], "loaded: no flag, as it goes to a dock")
job = lambda **k: {"drops": [{"from": [PT], "to": WF, "done": False, "lost": False, **k}]}      # noqa: E731
check([hauls.no_autoload(j) for j in (job(), job(done=True), job(lost=True), job(to=None), job(to="Pyro System"), {**job(), "run": True})],
      [[WF], [], [], [], [], []], "delivered where there isn't one; not when done, lost or not known, or for a cargo run")

# the totals last through a restart of the game (which drops its contracts), and of Quartermaster
mem = hauls.Memory()
hauls.Memory.FOLDER = tempfile.mkdtemp()


def session(day, hour, *lines, quit_app=False):
    """A new log, read by a Quartermaster that's just started. Returns its state, after it's saved."""
    g = sclog.GameState()
    m = hauls.Memory()
    g.recall = lambda start: m.recall("HOTFIX", start)
    t = lambda i: f"<2026-12-{day}T{hour:02d}:{i // 60:02d}:{i % 60:02d}.000Z> "      # noqa: E731
    for i, x in enumerate(("Log started on x", "[Notice] <Join PU> address[1.1.1.1] port[1] shard[pub_use1b_1_130] locationId[1]") + lines):
        g.feed(t(i) + x.split("> ", 1)[1] if x.startswith("<2") else t(i) + x)
    m.save("HOTFIX", g.session_start, g.last_ts, g.hauls)
    return g


HAUL = (marker(A, "pickup_a_0"), marker(A, "dropoff_a_0"), note(f"Contract Accepted:  Haul - {PT} above microTech > {EH} above Hurston", A))
MORE = (marker(B, "pickup_b_0"), note(f"Contract Accepted:  Haul - {BP} above ArcCorp > {EH} above Hurston", B), note(f"New Objective: Deliver 0/9 SCU of Tin to {EH}", B, "dropoff_b_0"),
        finished(B, "pickup_b_0"), finished(B, "dropoff_b_0"), end(B), note("Awarded 500 aUEC"))
kept = lambda g: (g.hauls.done, g.hauls.earned, [h["drops"][0]["scu"] for h in g.hauls.list()])      # noqa: E731
g = session(23, 14, *HAUL, *MORE)
check(kept(g), (1, 500, [None]), "the first session")
g.hauls.tracked(A, "", f"Deliver 0/40 SCU of Silicon to {EH}")
mem.save("HOTFIX", g.session_start, g.last_ts, g.hauls)
check(kept(session(23, 14, *HAUL, *MORE)), (1, 500, [40]), "Quartermaster restarts: nothing counted twice, and the SCU it had learned is kept")
check(kept(session(23, 16)), (1, 500, []), "the game restarts: the totals are kept, and the contract's gone")
check(kept(session(23, 16, *HAUL, finished(A, "pickup_a_0"), finished(A, "dropoff_a_0"), end(A), note("Awarded 70 aUEC"))), (2, 570, []), "and go on from there")
check(kept(session(23, 16, *HAUL, finished(A, "pickup_a_0"), finished(A, "dropoff_a_0"), end(A), note("Awarded 70 aUEC"))), (2, 570, []), "Quartermaster restarts as well: the same")
check(kept(session(23, 14, *HAUL)), (0, 0, [None]), "an older log isn't added to it")
check(mem.read("HOTFIX")["now"], [2, 570], "or saved over it")
first = mem.read("HOTFIX")["since"]
check(first, sclog.parse_ts("2026-12-23T14:00:00"), "and since when they count")
check(kept(session(25, 9)), (0, 0, []), "another day starts again")
check(mem.read("HOTFIX")["since"], sclog.parse_ts("2026-12-25T09:00:00"), "from then")
with open(mem.file("HOTFIX"), "w") as f:
    f.write("{broken")
check(kept(session(25, 10)), (0, 0, []), "a broken file is no trouble")

# ---- crates: the SCU counts up as they're loaded, and off as they're delivered ----
check([hauls.crossed(263, n) for n in (0, 1, 8, 10, 11, 50)], [0, 32, 256, 262, 262, 262], "263 SCU in 11 crates: the last one is the game's to tell")
check([hauls.crossed(2113, n) for n in (1, 65, 66, 99)], [32, 2080, 2112, 2112], "2,113 SCU in 67")
g = sclog.GameState()
go = lambda *lines: [g.feed(x) for x in lines]      # noqa: E731
count = lambda: (hauls.aboard(g.hauls.list())[0], hauls.to_load(g.hauls.list())[0], hauls.loading(g.hauls.list()))      # noqa: E731
go(*HAUL)
g.hauls.tracked(A, "", f"Deliver 0/100 SCU of Silicon to {EH}")
check(count(), (0, 100, False), "nothing loaded")
go(*[finished(A, "pickup_a_0", "INPROGRESS")] * 2)
check(count(), (64, 36, True), "two crates in")
check(hauls.words(hauls.stops(g.hauls.list(), PT)[0]["load"]), "~36 Silicon left", "what's left to load")
go(finished(A, "pickup_a_0"))
check(count(), (100, 0, False), "all in")
go(*[finished(A, "dropoff_a_0", "INPROGRESS")] * 2)
check(count(), (36, 0, True), "two crates off")
g.hauls.tracked(A, "", f"Deliver 96/100 SCU of Silicon to {EH}")
check(count(), (4, 0, False), "the telemetry's own count is used when it's ahead")
go(finished(A, "dropoff_a_0"))
check(count(), (0, 0, False), "all off")
g = sclog.GameState()
go(*HAUL, finished(A, "pickup_a_0", "INPROGRESS"))
check(count() + (hauls.loading(g.hauls.list()),), (0, 0, False, False), "no SCU known: nothing to count")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
