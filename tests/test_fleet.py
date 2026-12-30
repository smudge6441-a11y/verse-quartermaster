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
find_included, v.find_included = v._find_included, lambda: None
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
v.import_export(export(("Aurora", "1"), ("Gladius", "3")))
check([(e["name"], e["nickname"], e["id"] == aurora) for e in v.ships] == [("Aurora", "Bee", True), ("Gladius", "", False)], "an import keeps the name you gave a ship")
real, w.save_fleet = w.save_fleet, lambda *a: (_ for _ in ()).throw(OSError("disk full"))
try:
    v.import_export(export(("Gladius", "3"), stamp="newer"))
except OSError:
    pass
w.save_fleet = real
check(v.cfg["fleet_hm_synced"] == "s", "the fleet couldn't be saved: the import isn't marked as done")

# two 600i come with a G12 each, and an import while one's form is open doesn't lose it
class Job:
    data = {"vehicles": {}}


v.job, w.Matcher = Job(), lambda vs: lambda name, slug="": ""
fleet.included = lambda asked: {"600i": [{"name": "G12", "maker": "Origin"}]}
v.ships = [dict(fleet._ship("600i"), id="a"), dict(fleet._ship("600i"), id="b")]
find_included()
g12 = [e["id"] for e in v.ships if e["name"] == "G12"]
check(len(v.ships) == 4 and len(set(g12)) == 2, f"two G12, each with its own id {g12}")
v.do_save_ship(dict(v.ships[3], nickname="Second"))
v.do_remove({"sel": ["a"]})
find_included()
check([(e["name"], e["id"], e["nickname"]) for e in v.ships] == [("600i", "b", ""), ("G12", g12[1], "Second")],
      "one 600i gone: the other keeps its own G12")
v.ships = [dict(fleet._ship("600i", pledge_id="9"), id="c", imported=True)]
find_included()
g12 = v.ships[1]["id"]
v.import_export(export(("Gladius", "3"), ("600i", "9"), stamp="again"))
check(v.find(g12) is not None, "its G12 is still there straight after an import")
find_included()
check([e["name"] for e in v.ships] == ["Gladius", "600i", "G12"] and v.ships[2]["id"] == g12, "and keeps its id")
v.import_export(export(("Gladius", "3"), stamp="sold"))
check([e["name"] for e in v.ships] == ["Gladius"], "and goes when the 600i does")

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
