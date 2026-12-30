"""Every button on the page has code behind it:  python tests/test_buttons.py
(Cutting a page once took the refinery and cargo buttons' code with it, and they did nothing.)"""
import os
import re
import sys

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web")
html = open(os.path.join(WEB, "index.html"), encoding="utf-8").read()
js = open(os.path.join(WEB, "app.js"), encoding="utf-8").read()
start = js.index("const handlers = {")
have = set(re.findall(r'^  (?:async )?"([\w-]+)"\s*[(:]', js[start:js.index("\n};", start)], re.M))
want = set(re.findall(r'data-js="([^"]+)"', html))
missing = sorted(want - have)
print(f"FAIL no code for: {', '.join(missing)}" if missing or not want else f"ok   all {len(want)} buttons have code")
sys.exit(1 if missing or not want else 0)
