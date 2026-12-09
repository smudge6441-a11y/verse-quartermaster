"""The Intergalactic Aerospace Expo's pledge schedule: which makers' ships RSI puts on sale on which days.
Copied by hand from RSI's "Pledge & Free Rental Schedule" (Comm-Link 21389, Countdown to IAE 2956). Update it
for each year's show; outside the show it says nothing.

Dates are UTC days, both ends included. Makers are UEX's names (vehicles' "maker"), matched by the start of
the name, so "Aegis" matches "Aegis Dynamics"."""

import datetime

EVENT = "IAE 2956"
DAYS = [
    ("2026-11-13", "2026-11-14", ["Roberts Space Industries"]),
    ("2026-11-14", "2026-11-15", ["Origin"]),
    ("2026-11-15", "2026-11-16", ["Anvil"]),
    ("2026-11-16", "2026-11-17", ["Crusader", "Tumbril"]),
    ("2026-11-17", "2026-11-18", ["Drake"]),
    ("2026-11-18", "2026-11-19", ["Argo", "Consolidated Outland", "Gatac", "Greycat"]),
    ("2026-11-19", "2026-11-20", ["Kruger", "Mirai", "MISC", "Musashi"]),
    ("2026-11-20", "2026-11-21", ["Aegis"]),
    # The fourth logo that day has no name on the schedule; left out until it's known
    ("2026-11-21", "2026-11-22", ["Aopoa", "Banu", "Esperia"]),
]
BEST_IN_SHOW = "2026-11-22"
END = "2026-11-27"


def _d(s):
    return datetime.date.fromisoformat(s)


def _fmt(a, b):
    a, b = _d(a), _d(b)
    return f"{a:%b} {a.day}–{b.day}" if a.month == b.month else f"{a:%b} {a.day}–{b:%b} {b.day}"


def today_utc():
    return datetime.datetime.now(datetime.timezone.utc).date()


def on(today=None):
    """Whether the show is on (from its first day to END), for the sale watcher's quicker checks."""
    today = today or today_utc()
    return _d(DAYS[0][0]) <= today <= _d(END)


def slot(maker, today=None):
    """(first day "2026-11-19", "IAE 2956: Nov 19–20", "today" / "soon" / "over") for a maker's days at the
    show, or None: no show on, or the maker has no day."""
    today = today or today_utc()
    if not maker or today > _d(END):
        return None
    m = maker.lower()
    for a, b, makers in DAYS:
        if any(m.startswith(x.lower()) for x in makers):
            when = "today" if _d(a) <= today <= _d(b) else "over" if today > _d(b) else "soon"
            return a, f"{EVENT}: {_fmt(a, b)}", when
    return None


def label(maker, today=None):
    """("IAE 2956: Nov 19–20", "today" / "soon" / "over") for a maker's days at the show, or None."""
    s = slot(maker, today)
    return s and s[1:]
