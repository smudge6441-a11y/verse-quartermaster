"""HOTFIX counts as LIVE, PTU doesn't:  python tests/test_hotfix.py"""
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(TMP)
SC = TMP / "StarCitizen"
os.environ["VQ_GAME_DIR"] = str(SC / "LIVE")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import game_companion   # noqa: E402
import gamelog as g     # noqa: E402
import owned_blueprints as ob   # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", what)


def write(path, tag, day, blueprint):
    path.parent.mkdir(parents=True, exist_ok=True)
    t = f"2026-12-{day}T10:"
    path.write_text(f"<{t}00:00.000Z> ProductVersion: 5.0.205.1\n<{t}00:01.000Z>    [Cmdline* ] --envtag='{tag}'\n"
                    f"<{t}30:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "
                    f'"Received Blueprint: {blueprint}: " [23] to queue.\n')
    return path


live = write(SC / "LIVE/Game.log", "PUB", 21, "Live Now")
write(SC / "LIVE/logbackups/Game Build(1) a.log", "PUB", 20, "Live Old")
write(SC / "HOTFIX/logbackups/Game Build(3) c.log", "PUB", 22, "Hotfix Old")
hot = write(SC / "HOTFIX/Game.log", "HOTFIX", 23, "Hotfix Now")
ptu = write(SC / "PTU/Game.log", "PTU", 23, "Test Now")
write(SC / "PTU/logbackups/Game Build(4) d.log", "PTU", 19, "Test Older")

check([g.account(p) for p in (live, hot, ptu)] == ["LIVE", "LIVE", "PTU"], "HOTFIX is LIVE's account, PTU its own")
check(ob.game_logs() == {"Live Now", "Live Old", "Hotfix Old", "Hotfix Now"}, "blueprints from LIVE and HOTFIX only")
for log, n in ((live, 2), (hot, 2), (ptu, 1), (live, 2)):
    g.set_game_log(log)
    got = g.patch_totals("5.0")["sessions"]
    check(got == n, f"patch sessions on {log.parent.name}: {got}")

GUID = "g-1"
c = game_companion.Companion.__new__(game_companion.Companion)
c.money_key = f"{g.account(hot)}/x"
check(not c.test_server(), "HOTFIX money counts for the patch")
c.money_key = f"{g.account(ptu)}/x"
check(c.test_server(), "PTU money doesn't")
led = g.CargoLedger()
led.apply(g.account(live), [("2026-12-21T09:00:00.000", "buy", GUID, 10.0, 1000.0, 100.0, "TDD", "A")])
led.apply(g.account(hot), [("2026-12-23T09:00:00.000", "sell", GUID, 10.0, "B", 1500.0, "TDD")])
check(not led.lots("LIVE") and led.data["LIVE"]["trades"][-1]["side"] == "sell", "cargo bought on LIVE sells on HOTFIX")
sys.exit(bool(fails))
