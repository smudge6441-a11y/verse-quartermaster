"""Refinery jobs you start in the game and type in by hand: where each is, when it's ready and,
if you know them, what's in it and what it cost. An amount of 0 SCU means "not known". The game doesn't share them, so the app only knows what you tell it; time
left is counted from when you saved the job, as the refinery terminal showed it."""

import time
import uuid

# The refining methods the refinery terminals offer (a job's method is free text: these are suggestions)
METHODS = ["Cormack Method", "Dinyx Solventation", "Electrostarolysis", "Ferron Exchange", "Gaskin Process",
           "Kazen Winnowing", "Pyrometric Chromalysis", "Thermonatic Deposition", "XCR Reaction"]

MAX_HOURS = 24 * 14       # nothing in the game takes longer: a bigger number is a typo


def _num(v):
    try:
        return float(str("" if v is None else v).replace(",", "").strip() or 0)
    except ValueError:
        return None


def parse(p, now=None, old=None):
    """A job from the form's fields: (job, "") or (None, why not). old is the job being edited:
    its id and start are kept, and its ready time unless the time left was changed."""
    now = time.time() if now is None else now
    items = []
    for it in p.get("items") or []:
        name = str(it.get("name") or "").strip()
        scu = _num(it.get("scu"))
        if not name and not scu:
            continue
        if not name:
            return None, "Each material needs a name."
        if scu is None or scu < 0:
            return None, f"The SCU of {name} should be a number, or left empty if you don't know it."
        items.append({"mat": str(it.get("mat") or ""), "name": name, "scu": round(scu, 2)})
    where = str(p.get("where") or "").strip()
    if not where:
        return None, "Pick the refinery the job is at."
    cost = _num(p.get("cost"))
    if cost is None or cost < 0:
        return None, "The cost should be a number of aUEC (or 0)."
    job = {"id": (old or {}).get("id") or uuid.uuid4().hex[:10], "refinery": str(p.get("refinery") or ""),
           "where": where, "system": str(p.get("system") or ""), "method": str(p.get("method") or "").strip(),
           "items": items, "cost": round(cost), "note": str(p.get("note") or "").strip(),
           "start": (old or {}).get("start") or now, "done": bool((old or {}).get("done"))}
    if old and not p.get("new_time"):
        job["ready"] = old.get("ready", now)
    else:
        h, m = _num(p.get("hours")), _num(p.get("minutes"))
        if h is None or m is None or h < 0 or m < 0:
            return None, "Time left should be hours and minutes, as the refinery shows it."
        secs = h * 3600 + m * 60
        if secs > MAX_HOURS * 3600:
            return None, f"That's more than {MAX_HOURS // 24} days: check the hours and minutes."
        job["ready"] = now + secs
    return job, ""


def fill(job):
    """A saved job with anything it lacks put in, so one that parse() didn't make still shows, and can be edited,
    collected and removed. The page picks jobs by their id as text."""
    job["id"] = str(job.get("id") or uuid.uuid4().hex[:10])
    for k, v in (("where", ""), ("ready", 0), ("cost", 0), ("items", [])):
        if job.get(k) is None:
            job[k] = v
    for it in job["items"]:
        for k, v in (("mat", ""), ("name", ""), ("scu", 0)):
            if it.get(k) is None:
                it[k] = v
    return job


def left(ready, now=None):
    """Time left as the game shows it ("3h 05m", "12m", "Ready")."""
    now = time.time() if now is None else now
    s = ready - now
    if s <= 0:
        return "Ready"
    m = int(-(-s // 60))         # round up: a job with 20 seconds to go isn't ready
    d, m = divmod(m, 24 * 60)
    h, m = divmod(m, 60)
    if d:
        return f"{d}d {h}h"
    return f"{h}h {m:02d}m" if h else f"{m}m"


def worth(items, prices, terminals, system=""):
    """What the job's materials would sell for: (aUEC or None, [one line per material]). Takes the
    best price in the refinery's system (anywhere if none there). prices: {mat id: [[price, tid, ...]]}.
    A material with no amount gets its price line but adds nothing: the worth is None unless an amount is known."""
    total, known, lines = 0, False, []
    for it in items:
        rows = prices.get(it.get("mat") or "") or []
        here = [r for r in rows if system and (terminals.get(r[1]) or {}).get("system") == system]
        best = max(here or rows, key=lambda r: r[0], default=None)
        if not best:
            lines.append(f"{it['name']}: no price reported")
            continue
        known = known or it["scu"] > 0
        total += best[0] * it["scu"]
        shop = (terminals.get(best[1]) or {}).get("name") or "?"
        lines.append(f"{it['name']}: {best[0]:,.0f}/SCU at {shop}")
    return (round(total) if known else None), lines


def label(job):
    """The materials in one line: "Quantainium 32 SCU, Gold" (no amount where it isn't known)."""
    return ", ".join(f"{it['name']} {it['scu']:g} SCU" if it["scu"] else it["name"] for it in job["items"])
