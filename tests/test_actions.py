"""Every button in the page with an action has one behind it:  python tests/test_actions.py   (nothing is run)"""
import os
import re
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)
import web_apps, web_fleet, web_items, web_money, web_wikelo  # noqa: E401, E402
from web_common import View  # noqa: E402

views = {v.name: v for m in (web_apps, web_fleet, web_items, web_money, web_wikelo) for v in vars(m).values()
         if isinstance(v, type) and issubclass(v, View) and v.name}
with open(os.path.join(SRC, "web", "index.html"), encoding="utf-8") as f:
    page = f.read()
fails = n = 0
for sec in re.split(r'(?=<section class="tab")', page)[1:]:
    tab = re.search(r'data-tab="(\w+)"', sec)[1]
    for action in re.findall(r'data-a="(\w+)"', sec):
        n += 1
        if not hasattr(views[tab], "do_" + action):
            fails += 1
            print(f"FAIL {tab}: nothing behind {action}")
    if "data-refresh" not in sec:
        fails += 1
        print(f"FAIL {tab}: no Refresh")
print(f"ok   {n} buttons in {len(views)} tabs" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
