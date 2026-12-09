"""Shared by the app's three download caches (crafting/itemfinder, tradedata, loadout_data).

Saved first: a tab's first load takes whatever was saved, however old, so the page has something to show at
once; the same load then runs again normally and downloads what's out of date (web_common.Job). UEX can take
over a minute a request, so waiting for it isn't an option.

The flags are per thread: each Job loads in its own. Pool workers a load starts don't inherit them."""

import contextlib
import threading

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
