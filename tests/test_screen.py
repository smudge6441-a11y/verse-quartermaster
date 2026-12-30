"""Screenshots of the cockpit data screen (/screen), every page, at 1024x600, and a check that the page
draws without errors. Run the app first (tests/run_fake.py PORT, with VQ_SCREEN_REPLAY set to one of
tests/screen/*.jsonl for telemetry), then: python tests/test_screen.py PORT OUTDIR [prefix]"""
import json
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

port, out = sys.argv[1], sys.argv[2]
prefix = sys.argv[3] if len(sys.argv) > 3 else ""
base = f"http://127.0.0.1:{port}"
os.makedirs(out, exist_ok=True)
errors = []


def set_page(p):
    req = urllib.request.Request(f"{base}/api/screen/page", data=json.dumps({"page": p}).encode(), method="POST")
    return json.load(urllib.request.urlopen(req))["page"]


with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1024, "height": 600}, reduced_motion="reduce")
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    pages = json.load(urllib.request.urlopen(f"{base}/api/screen"))["pages"]
    set_page(pages[0])
    pg.goto(f"{base}/screen")
    for p in pages:
        assert set_page(p) == p
        pg.wait_for_timeout(1300)
        err = pg.locator(".panel .ph b", has_text="SCREEN ERROR").count()
        if err:
            errors.append(f"{p}: " + pg.locator(".t").first.inner_text())
        alert = json.load(urllib.request.urlopen(f"{base}/api/screen"))["alert"]
        if pg.locator("#alert").is_visible() != bool(alert):
            errors.append(f"{p}: the edge doesn't match the alert ({alert})")
        pg.screenshot(path=os.path.join(out, f"{prefix}{p.lower()}.png"))
    b.close()
print("\n".join(errors) if errors else "No screen errors.")
sys.exit(1 if errors else 0)
