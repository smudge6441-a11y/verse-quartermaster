"""Run Verse Quartermaster on the made-up data in fake_api.py, with settings and caches in a throwaway
home folder:  python tests/run_fake.py [PORT]"""
import os
import sys
import tempfile

HOME = os.environ.get("VQ_TEST_HOME") or tempfile.mkdtemp(prefix="vq-home-")
os.environ["HOME"] = HOME
os.environ["LOCALAPPDATA"] = os.path.join(HOME, "AppData", "Local")
os.environ["VQ_NO_TOAST"] = "1"          # sale alerts: no real Windows notifications
# Smart Citizen's owned blueprints: a file in the throwaway home, never the real registry
os.environ["VQ_SMARTCITIZEN_JSON"] = os.path.join(HOME, "smartcitizen-owned.json")
with open(os.environ["VQ_SMARTCITIZEN_JSON"], "w", encoding="utf-8") as _f:
    _f.write('["FS-9 LMG"]')
# ...and the game's logs: a Game.log and an old one in logbackups, each receiving a blueprint
os.environ["VQ_GAME_DIR"] = _game = os.path.join(HOME, "StarCitizen", "LIVE")
os.makedirs(os.path.join(_game, "logbackups"), exist_ok=True)
_LINE = ('<{}> [Notice] <SHUDEvent_OnNotification> Added notification "Received Blueprint: {}: " [23] to queue. '
         "New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] "
         "[Team_CoreGameplayFeatures][Missions][Comms]\r\n")
with open(os.path.join(_game, "Game.log"), "w", encoding="utf-8", newline="") as _f:
    _f.write(_LINE.format("2026-11-14T20:01:02.345Z", "WPN/1/A Killshot Rifle"))     # tagged by a modded global.ini
    _f.write('<2026-11-14T20:01:02.400Z> [Notice] <UpdateNotificationItem> "Received Blueprint: Arden-SL Helmet: "\r\n')
with open(os.path.join(_game, "logbackups", "Game Build(1) 01 Nov 26 (10 00 00).log"), "w", encoding="utf-8",
          newline="") as _f:
    _f.write(_LINE.format("2026-11-01T10:00:00.000Z", "FS-9 LMG"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)

import fake_api      # noqa: E402
import fake_hangar   # noqa: E402
fake_api.install()
if not os.environ.get("VQ_NO_HANGAR"):
    fake_hangar.write(fake_hangar.edge_folder(os.environ["LOCALAPPDATA"]))     # Hangar Manager in "Edge"
import server        # noqa: E402

port = int(sys.argv[1]) if len(sys.argv) > 1 else 47900
httpd, url = server.serve(port)
print(f"{url} home={HOME}", flush=True)
server.wait_quit(httpd)
