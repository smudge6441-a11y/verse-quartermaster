"""When the Executive Hangars open. Every one keeps the same time: 2 hours shut, while five lights turn green one after
another (24 minutes each), then open for an hour while they go out again (12 minutes each), then 5 minutes dark. The
game doesn't send it, so it's read from Xyxyll's timer (exec.xyxyll.com, MIT licence), which has one opening seen in the
game and how long a cycle really takes. Or you set it: tap a light as you see it turn green. The times are the players'
own, from starcitizen.tools and exectimer.com."""
import re
import urllib.request
from datetime import datetime

URL = "https://exec.xyxyll.com/app.js"
AGAIN, RETRY = 3600, 300    # how often it's read while a page shows the clock, and after it couldn't be
SHUT, OPEN, DARK = 120 * 60, 60 * 60, 5 * 60
CYCLE = SHUT + OPEN + DARK
STEP, OUT = SHUT // 5, OPEN // 5
BOARDS = 7
STALE = 12 * 3600           # after this long it's worth setting again


def began(light, now):
    """When the hour count began, from light (1 to 5) turning green just now."""
    return now - light * STEP


def read(js, now):
    """{"first": an opening seen in the game, "cycle": s} from the timer's script. ValueError if they aren't in it."""
    opened = re.search(r"INITIAL_OPEN_TIME\s*=\s*new Date\(\s*['\"]([^'\"]+)['\"]", js)
    drift = re.search(r"CYCLE_DRIFT_MS\s*=\s*(-?\d+(?:\.\d+)?)", js)
    first = datetime.fromisoformat(opened[1].replace("Z", "+00:00")) if opened else None
    if not first or not first.tzinfo or not drift or abs(float(drift[1])) > 60000 or not 0 <= now - first.timestamp() < 400 * 86400:
        raise ValueError("the timer's script has changed")
    return {"first": first.timestamp(), "cycle": CYCLE + float(drift[1]) / 1000}


def fetch(now):
    req = urllib.request.Request(URL, headers={"User-Agent": "verse-quartermaster"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return read(r.read(200_000).decode("utf-8", "replace"), now)


def site_start(site, now):
    """When the cycle under way began, by the timer: each one runs a little over, which adds up over days."""
    since = now - site["first"] + SHUT
    return site["first"] - SHUT + since // site["cycle"] * site["cycle"]


def at(start, now):
    """{"open", "left": s until it opens or shuts, "lights": [(green, s until it changes or None)], "opens", "shuts"} for a
    cycle that began at start."""
    t = (now - start) % CYCLE
    base = now - t
    if t < SHUT:
        return {"open": False, "left": SHUT - t, "opens": base + SHUT, "shuts": base + SHUT + OPEN,
                "lights": [(t >= (i + 1) * STEP, None if t >= (i + 1) * STEP else (i + 1) * STEP - t) for i in range(5)]}
    if t < SHUT + OPEN:
        o = t - SHUT
        return {"open": True, "left": OPEN - o, "opens": base + SHUT, "shuts": base + SHUT + OPEN,
                "lights": [(o < (5 - i) * OUT, (5 - i) * OUT - o if o < (5 - i) * OUT else None) for i in range(5)]}
    return {"open": False, "left": CYCLE - t + SHUT, "opens": base + CYCLE + SHUT, "shuts": base + CYCLE + SHUT + OPEN,
            "lights": [(False, CYCLE - t + (i + 1) * STEP) for i in range(5)]}
