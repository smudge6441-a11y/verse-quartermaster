"""Your fleet when it changes under an open form, when saving it fails, and finding the app on another port:
python tests/test_fleet.py"""
import http.server
import json
import os
import sys
import tempfile
import threading

os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import fleet                 # noqa: E402
import web_fleet as w        # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", what)


class Cfg(dict):
    def save(self):
        pass


fleet.save_fleet([fleet._ship("Aurora", pledge_id="1"), fleet._ship("Cutlass", pledge_id="2")])   # saved before ids
v = w.FleetView(Cfg())
v.find_included = lambda: None
v.do_fill = lambda p: {}
v.ships[0]["imported"] = v.ships[1]["imported"] = True
aurora, cutlass = (e["id"] for e in v.ships)
check(aurora != cutlass, "ships saved without an id get one")


def export(*names, stamp="s"):
    return {"stamp": stamp, "checked": stamp, "modules": None,
            "ships": [dict(fleet._ship(n, pledge_id=p), slug="") for n, p in names]}


v.import_export(export(("Gladius", "3"), ("Aurora", "1"), ("Cutlass", "2")))
check(v.do_ship_form({"id": cutlass})["form"]["name"] == "Cutlass", "an import moves the ships: the form keeps its own")
v.do_save_ship({"id": aurora, "name": "Aurora", "nickname": "Bee"})
check([(e["name"], e["nickname"]) for e in v.ships] == [("Gladius", ""), ("Aurora", "Bee"), ("Cutlass", "")], "the edit goes to the right ship")
v.do_remove({"sel": [cutlass]})
check([e["name"] for e in v.ships] == ["Gladius", "Aurora"], "and so does the removal")
r = v.do_save_ship({"id": cutlass, "name": "Cutlass"})
check(r["message"] == w.GONE and len(v.ships) == 2 and v.do_ship_form({"id": cutlass}) == {"message": w.GONE},
      "a ship that's gone can't be edited")
check(all(e["id"] for e in json.load(open(fleet.FLEET, encoding="utf-8"))["ships"]), "the ids are saved")
real, w.save_fleet = w.save_fleet, lambda *a: (_ for _ in ()).throw(OSError("disk full"))
try:
    v.import_export(export(("Gladius", "3"), stamp="newer"))
except OSError:
    pass
w.save_fleet = real
check(v.cfg["fleet_hm_synced"] == "s", "the fleet couldn't be saved: the import isn't marked as done")

import quartermaster as q     # noqa: E402


class Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"app": q.server.APP_ID}).encode())

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Hello)
threading.Thread(target=srv.serve_forever, daemon=True).start()
q.remember(srv.server_address[1])
check(q.running() == f"http://127.0.0.1:{srv.server_address[1]}/", "the running app is found on another port")
srv.shutdown()
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
