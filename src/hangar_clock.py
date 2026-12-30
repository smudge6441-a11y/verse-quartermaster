"""When the Executive Hangars open. Every one keeps the same time: 2 hours shut, while five lights turn green one after
another (24 minutes each), then open for an hour while they go out again (12 minutes each), then 5 minutes dark. The
game doesn't send it, so you set it: tap a light as you see it turn green. The times are the players' own, from
starcitizen.tools and exectimer.com."""
SHUT, OPEN, DARK = 120 * 60, 60 * 60, 5 * 60
CYCLE = SHUT + OPEN + DARK
STEP, OUT = SHUT // 5, OPEN // 5
BOARDS = 7
STALE = 12 * 3600           # after this long it's worth setting again


def began(light, now):
    """When the hour count began, from light (1 to 5) turning green just now."""
    return now - light * STEP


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
