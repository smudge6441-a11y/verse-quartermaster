"""Contracts counted from Game.log, whichever way the game says they ended:  python tests/test_contracts_log.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import sclog    # noqa: E402

fails = 0
A, B = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def note(text, mid, n=1):
    return (f'<2026-12-20T18:0{n}:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "{text}: " [{n}] to queue. '
            f'New queue size: 1, MissionId: [{mid}], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')


def end(mid, kind, why="Mission Ended"):
    return (f"<2026-12-20T18:09:00.000Z> [Notice] <EndMission> Ending mission for player. MissionId[{mid}] Player[Tester] "
            f"PlayerId[1] CompletionType[{kind}] Reason[{why}] [Team_MissionFeatures][Missions]")


def run(*lines):
    s = sclog.GameState()
    for x in lines:
        s.feed(x)
    return s.contracts_done, s.contracts_failed, len(s.contracts), s.objective


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


take, goal = note("Contract Accepted:  Haul", A), note("New Objective: Deliver 0/91 SCU", A, 2)
check(run(take, goal), (0, 0, 1, "Deliver 0/91 SCU"), "under way")
check(run(take, goal, end(A, "Complete"), note("Haul", A, 3), note("Awarded 51250 aUEC", A, 4)), (1, 0, 0, None), "done with only its name shown (5.0 cargo)")
check(run(take, goal, end(A, "Complete"), note("Contract Complete: Haul", A, 3)), (1, 0, 0, None), "done with both: counted once")
check(run(take, goal, note("Contract Complete: Haul", A, 3), end(A, "Complete")), (1, 0, 0, None), "the other way round: counted once")
check(run(take, goal, end(A, "Fail"), note("Contract Failed: Haul", A, 3)), (0, 1, 0, None), "failed with both: counted once")
check(run(take, goal, end(A, "Abandon", "Player left")), (0, 0, 0, None), "left the game: not a failure")
check(run(take, goal, end(B, "Complete")), (0, 0, 1, "Deliver 0/91 SCU"), "another mission ending leaves this one alone")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
