"""My fleet's plan: the ships you want next, how you mean to get each, and what that leaves you with.

A plan is a list of {"id", "vehicle" (UEX id), "how", "from" (id of a ship in your fleet)}, worked through in order:
  auec      buy it in game
  credit    buy it from RSI with store credit
  upgrade   upgrade a ship you own into it, for the difference in store price
  melt      melt a ship you own for store credit, and buy it with that"""

import datetime

from fleet import dollars

HOW = [("auec", "Buy in game (aUEC)"), ("credit", "Buy with store credit"),
       ("upgrade", "Upgrade a ship I own"), ("melt", "Melt a ship I own, then buy it")]
USES_SHIP = ("upgrade", "melt")


# When RSI gives out buy-back tokens: its "2027 Buy Back Token Schedule" post on Spectrum. A new year's are added here
TOKENS = [datetime.date(2027, 1, 4), datetime.date(2027, 4, 5), datetime.date(2027, 7, 5), datetime.date(2027, 10, 4)]


def next_tokens(today):
    """The line on buy-back tokens: the next one and how long that is, then the rest that are known."""
    left = [d for d in TOKENS if d >= today]
    if not left:
        return "Next buy-back token: date not known yet, see RSI's Spectrum"
    day = lambda d: f"{d.day} {d:%b}"     # noqa: E731
    n = (left[0] - today).days
    text = f"Next buy-back token: {left[0]:%a} {day(left[0])} {left[0].year} ({'today' if not n else 'tomorrow' if n == 1 else f'in {n} days'})"
    return text + (f", then {', '.join(day(d) for d in left[1:])}" if left[1:] else "")


def usable(ships):
    """Your ships that can be melted or upgraded: pledges, not gifts or what comes with another ship."""
    return [e for e in ships if e.get("source", "Pledge") == "Pledge" and not e.get("comes_with")
            and dollars(e.get("cost")) and "aUEC" not in str(e.get("cost"))]


def store_state(pledge):
    """What RSI's store does with a ship now: "sale", "upgrade" (only as an upgrade), "check" (listed for sale, yet with
    no upgrade to it, which isn't always really for sale), or "" (nothing)."""
    if not pledge:
        return ""
    if pledge.get("on_sale"):
        return "sale" if pledge.get("upgrade_to") else "check"
    return "upgrade" if pledge.get("upgrade_to") else ""


def work_out(plan, ships, pledge, ingame, credit=0, balance=None):
    """The plan's steps: ([{"id", "vehicle", "how", "from", "cost" ($, None if not known or not used), "credit" ($ left),
    "auec" (its price in game), "left" (aUEC left, None if not known), "state", "text"}], credit left, aUEC left).
    state: "done" (you have it), "ready", "check", "short" or "wait"."""
    have = {e.get("vehicle") for e in ships if e.get("vehicle")}
    by_id = {e["id"]: e for e in usable(ships)}
    out, used = [], set()
    for it in plan:
        vid, how = it["vehicle"], it["how"]
        p, auec = pledge.get(vid) or {}, ingame.get(vid) or 0
        src = by_id.get(it.get("from")) if how in USES_SHIP else None
        step = {"id": it["id"], "vehicle": vid, "how": how, "from": src, "cost": None, "credit": credit, "auec": auec, "left": balance}
        out.append(step)
        if vid in have:
            step.update(state="done", text="In your fleet")
            continue
        if how == "auec":
            if not auec:
                step.update(state="wait", text="No shop in game is known to sell it")
            elif balance is None:
                step.update(state="check", text="Your aUEC balance isn't known yet: start the game with Quartermaster open")
            else:
                balance -= auec
                step.update(left=balance, state="ready" if balance >= 0 else "short",
                            text="You can buy it now" if balance >= 0 else f"{-balance:,.0f} aUEC to go")
            continue
        price, sale = p.get("price") or 0, store_state(p)
        if not price:
            step.update(state="wait", text="RSI's price isn't known")
            continue
        if how in USES_SHIP:
            if src is None and how == "upgrade":
                step.update(state="wait", text="The ship to upgrade isn't in your fleet: Edit… to pick one")
                continue
            if src and src["id"] in used:
                step.update(state="wait", text=f"The {src['name']} is already used by a ship above")
                continue
        if how == "upgrade":
            worth = (pledge.get(src.get("vehicle")) or {}).get("price") or 0
            if not worth or worth >= price:
                step.update(state="wait", text="An upgrade has to be to a ship with a higher store price")
                continue
            cost = price - worth
        else:       # a ship to melt that's gone has been melted: its credit is in your balance
            cost = price - (dollars(src["cost"]) if src else 0)
        if src:
            used.add(src["id"])
        credit -= cost
        step.update(cost=cost, credit=credit)
        keep = f" Don't melt the {src['name']} yet" if how == "melt" and src else ""
        if not sale:
            step.update(state="wait", text="RSI isn't selling it or an upgrade to it now." + keep)
        elif how == "upgrade" and sale == "check":
            step.update(state="wait", text="RSI has no upgrade to it now")
        elif how != "upgrade" and sale == "upgrade":
            step.update(state="wait", text="Only sold as an upgrade now." + keep)
        elif credit < 0:
            step.update(state="short", text=f"${-credit:,.0f} short." + keep)
        elif sale == "check":
            step.update(state="check", text="RSI lists it for sale, but with no upgrade to it: check the store first." + keep)
        else:
            step.update(state="ready", text="You can do this now")
        step["text"] = step["text"].removesuffix(".")
    return out, credit, balance
