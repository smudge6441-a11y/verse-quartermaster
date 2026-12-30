"""fleet.Matcher and the store matchers on names UEX has lengthened:  python tests/test_matcher.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from fleet import Matcher, _shorter_in_store, _store_keys, store_matcher  # noqa: E402


def v(name, short, maker):
    return {"name": name, "short": short, "maker": maker, "slug": ""}


VS = {"44": v("Anvil HM6 Centurion", "HM6 Centurion", "Anvil Aerospace"),
      "42": v("Drake Caterpillar Best In Show Edition", "Caterpillar Best In Show Edition", "Drake Interplanetary"),
      "88": v("Origin G12-A", "G12-A", "Origin Jumpworks"),
      "89": v("Origin G12-R", "G12-R", "Origin Jumpworks"),
      "52": v("Drake Cutlass Black", "Cutlass Black", "Drake Interplanetary"),
      "10": v("Origin 600i Explorer", "600i Explorer", "Origin Jumpworks"),
      "11": v("Origin 600i Touring", "600i Touring", "Origin Jumpworks")}
STORE = {"centurion": {"price": 110}, "caterpillar": {"price": 330}, "g12": {"price": 160}}

m, sm = Matcher(VS), store_matcher(VS)
CASES = [
    ("hangar Centurion is UEX's HM6 Centurion", m("Centurion"), "44"),
    ("hangar Anvil Aerospace Centurion, then Centurion", m("Anvil Aerospace Centurion") or m("Centurion"), "44"),
    ("exact names still win", m("Cutlass Black"), "52"),
    ("hangar 600i Exploration Module is UEX's 600i Explorer",
     m("Origin Jumpworks 600i Exploration Module") or m("600i Exploration Module"), "10"),
    ("hangar 600i Touring Module is UEX's 600i Touring", m("600i Touring Module"), "11"),
    ("store Centurion is UEX's HM6 Centurion", sm("Centurion"), "44"),
    ("UEX HM6 Centurion gets the store's Centurion sale", _shorter_in_store(_store_keys(VS["44"]), STORE), {"price": 110}),
    ("an edition doesn't take its base ship's sale", _shorter_in_store(_store_keys(VS["42"]), STORE), None),
    ("G12-A doesn't take the G12's sale", _shorter_in_store(_store_keys(VS["88"]), STORE), None),
]
bad = 0
for what, got, want in CASES:
    ok = got == want
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else f": got {got!r}, want {want!r}"))
sys.exit(bad)
