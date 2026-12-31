"""Shared by the app's three download caches (crafting/itemfinder, tradedata, wiki).

Saved first: a tab's first load takes whatever was saved, however old, so the page has something to show at
once; the same load then runs again normally and downloads what's out of date (web_common.Job). UEX can take
over a minute a request, so waiting for it isn't an option.

The flags are per thread: each Job loads in its own. Pool workers a load starts don't inherit them."""

import contextlib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UEX_AT_ONCE = 3         # UEX requests at a time, over the whole app
_local = threading.local()
_uex = threading.BoundedSemaphore(UEX_AT_ONCE)


@contextlib.contextmanager
def saved_first():
    """In this block caches accept saved data of any age. Yields a dict: ["stale"] says whether any was."""
    state = _local.saved = {"stale": False}
    try:
        yield state
    finally:
        _local.saved = None


def take_saved():
    """Whether out-of-date (or missing, if it's optional) data will do for now; notes that it was used."""
    state = getattr(_local, "saved", None)
    if state is None:
        return False
    state["stale"] = True
    return True


def slot(url):
    """Held during a request: waits its turn for UEX, nothing for other sites."""
    return _uex if "uexcorp.space" in url else contextlib.nullcontext()


SITES = {"api.star-citizen.wiki": "The Star Citizen Wiki's data service", "uexcorp.space": "UEX", "sc-trade.tools": "SC Trade Tools"}


def wiki_open(req, timeout):
    """Open a Wiki request. The network in front of the Wiki keeps a "not found" for up to 12 hours, so one from its store
    is asked for again under an address it hasn't kept: after an outage the data is back as soon as the Wiki is."""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code != 404 or (e.headers or {}).get("cf-cache-status") != "HIT":
            raise
        url = req.full_url
    again = urllib.request.Request(f"{url}{'&' if '?' in url else '?'}_={int(time.time() // 300)}", headers=dict(req.header_items()))
    return urllib.request.urlopen(again, timeout=timeout)


def why(e):
    """What went wrong with a download, in plain words, and what to do about it."""
    if isinstance(e, urllib.error.HTTPError):
        host = urllib.parse.urlparse(e.url or "").hostname or "the site"
        site = next((n for h, n in SITES.items() if host == h or host.endswith("." + h)), host)
        if e.code in (404, 408, 429) or e.code >= 500:
            return f"{site} isn't working right now (error {e.code}). Your connection is fine, so try Refresh later."
        return f"{site} refused the request (error {e.code}). Try Refresh later."
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return f"{str(getattr(e, 'reason', '') or e) or 'no answer'}. Check your connection, then Refresh."
    return f"{str(e) or e.__class__.__name__}. Try Refresh later."
