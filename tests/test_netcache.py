"""Downloads that fail: the words for it, and getting past the Wiki's stored "not found".  python3 tests/test_netcache.py"""
import io
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import crafting        # noqa: E402
import netcache        # noqa: E402
import web_common      # noqa: E402
import wiki            # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print(("ok   " if got == want else "FAIL ") + what + ("" if got == want else f": {got!r}, not {want!r}"))


asked = []


def site(status, fixed=True):
    """A Wiki that has kept a "not found" (or not), and answers a new address if it's fixed."""
    def urlopen(req, timeout=None):
        asked.append((req.full_url, req.get_header("User-agent")))
        if fixed and "_=" in req.full_url:
            return io.BytesIO(b'{"data": [1]}')
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {"cf-cache-status": status}, io.BytesIO(b""))
    return urlopen


def tried(get, url):
    asked.clear()
    try:
        return get(url)
    except urllib.error.HTTPError as e:
        return e.code


real = urllib.request.urlopen
try:
    for get in (crafting._get, wiki._get):
        urllib.request.urlopen = site("HIT")
        check((tried(get, wiki.WIKI + "/items?a=1"), len(asked), "?a=1&_=" in asked[-1][0], asked[-1][1]), ({"data": [1]}, 2, True, "verse-quartermaster/1.0"), "a stored not found is asked for again")
        check((tried(get, wiki.WIKI + "/items"), "/items?_=" in asked[-1][0]), ({"data": [1]}, True), "with no question mark yet, too")
        urllib.request.urlopen = site("HIT", fixed=False)
        check((tried(get, wiki.WIKI + "/items"), len(asked)), (404, 2), "still down: once more, then it gives up")
        urllib.request.urlopen = site("MISS")
        check((tried(get, wiki.WIKI + "/items"), len(asked)), (404, 1), "a fresh not found is believed")
    urllib.request.urlopen = site("HIT")
    check((tried(crafting._get, "https://api.uexcorp.space/2.0/items"), len(asked)), (404, 1), "only the Wiki is asked twice")
finally:
    urllib.request.urlopen = real


def http(url, code):
    return netcache.why(urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b"")))


check(http(wiki.WIKI + "/items", 404), "The Star Citizen Wiki's data service isn't working right now (error 404). Your connection is fine, so try Refresh later.", "the Wiki is down")
check(http("https://api.uexcorp.space/2.0/x", 502).startswith("UEX isn't working right now (error 502)"), True, "so is UEX")
check(http("https://example.org/x", 403), "example.org refused the request (error 403). Try Refresh later.", "refused")
check(netcache.why(urllib.error.URLError("no route")), "no route. Check your connection, then Refresh.", "no internet")
check(netcache.why(TimeoutError()), "no answer. Check your connection, then Refresh.", "no answer")
check(netcache.why(ValueError("bad")), "bad. Try Refresh later.", "anything else")


class V(web_common.View):
    pass


def down(force, progress):
    raise urllib.error.HTTPError(wiki.WIKI, 404, "Not Found", {}, io.BytesIO(b""))


v = V({})
j = web_common.Job("test", down)
j._run(True)
v.jobs = [j]
check(v.waiting("blueprints")["text"]["status"], "Couldn't download blueprints: The Star Citizen Wiki's data service isn't working right now (error 404). "
      "Your connection is fine, so try Refresh later.", "what the tab says")
print("All passed." if not fails else f"{fails} failed")
sys.exit(bool(fails))
