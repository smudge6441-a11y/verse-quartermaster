"""Price reports to UEX (uexcorp.space), which the app gets its prices from: what the game paid or charged you, from
your trades in Game.log, checked by you and sent by hand. Nothing is sent by itself.

UEX wants two keys: an app's access token (My Apps) and your own secret key (your profile). They're kept in KEYS,
which only you can read, and only ever sent to UEX. Your account has to be a Datarunner's, and for its first 90
days each report needs a screenshot of the terminal. A report can be taken back until UEX has used it.
API: https://uexcorp.space/api/documentation/ (data_submit, data_info, data_remove, user)."""
import base64
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import refscreen

API = "https://api.uexcorp.uk/2.0"
APPS = "https://uexcorp.space/api/apps"
KEYS = os.path.expanduser("~/.config/sc-planner/uex-keys.json")
SENT = os.path.expanduser("~/.local/share/sc-planner/game/uex-sent.json")
SHOTS = os.path.expanduser("~/Pictures/Screenshots/UEX")       # where --terminal's go (terminal_shot.py)
KEEP_S = 3 * 86400          # trades older than this aren't worth reporting (UEX itself takes 30 days)
SHOT_S = 1800               # how far from the trade a screenshot can be
OFF = 0.25                  # further than this from the price UEX has needs a second look (its own limit too)
MAX_SHOT = 10_000_000       # bytes of base64

_lock = threading.Lock()

SAYS = {        # UEX's answers, in words
    "not_allowed": "UEX didn't accept the access token.", "access_denied": "UEX didn't accept the access token.",
    "no_api_found": "UEX didn't accept the access token.", "missing_secret_key": "UEX didn't get your secret key.",
    "invalid_secret_key": "UEX didn't accept your secret key.", "user_not_found": "UEX doesn't know that secret key.",
    "user_not_allowed": "Your UEX account can't send reports: it isn't a Datarunner's, or it's restricted.",
    "user_disabled": "Your UEX account is disabled.",
    "screenshot_required": "UEX wants a screenshot of the terminal with your reports (new Datarunners' first 90 days).",
    "duplicated_report": "You've already reported this one in the last 5 minutes.",
    "too_many_reports": "Too many reports in the last half hour: try later.",
    "requests_limit_reached": "Too many requests to UEX: try again in a minute.",
    "report_consolidated": "UEX has already used that report in its prices, so it can't be taken back.",
    "report_not_found": "UEX doesn't have that report any more.",
    "service_unavailable": "UEX isn't taking reports just now: try later."}


class Refused(Exception):
    """UEX said no; the message is for the user."""


# ---------------------------------------------------------------- the keys and what's been sent

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with _private(tmp) as f:
        json.dump(d, f)
    os.replace(tmp, path)


def _private(path):
    """A new file only you can read, open to write."""
    if os.path.exists(path):
        os.remove(path)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8")


def keys():
    d = _read(KEYS)
    return str(d.get("token") or ""), str(d.get("secret") or "")


def save_keys(token, secret):
    if token or secret:
        _write(KEYS, {"token": token, "secret": secret})
    elif os.path.exists(KEYS):
        os.remove(KEYS)


def sent():
    """{trade's key: {"id": UEX's report id, "at": when sent}}"""
    return _read(SENT)


def _note(key, row):
    with _lock:
        d = sent()
        if row:
            d[key] = row
        else:
            d.pop(key, None)
        _write(SENT, d)


# ---------------------------------------------------------------- UEX

def _call(method, path, body=None, auth=None):
    token, secret = auth or keys()
    head = {"User-Agent": "verse-quartermaster/1.0", "Accept": "application/json", "secret-key": secret}
    if token:
        head["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{API}/{path}", data=data, headers=head, method=method),
                                    timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raw = e.read()
    except OSError as e:
        raise Refused(f"Couldn't reach UEX: {getattr(e, 'reason', e)}") from e
    try:
        d = json.loads(raw)
        status = d.get("status")
    except (ValueError, AttributeError):
        raise Refused("UEX sent an answer that makes no sense: try later.") from None
    if status != "ok":
        raise Refused(SAYS.get(status) or f"UEX said no: {status}" + (f" ({d['message']})" if d.get("message") else ""))
    return d.get("data")


def check(token, secret):
    """Whether these keys can send reports: a Refused if not. Nothing is sent but the keys."""
    u = _call("GET", "user/", auth=("", secret))
    u = u[0] if isinstance(u, list) and u else u
    if not isinstance(u, dict):
        raise Refused("UEX doesn't know that secret key.")
    if u.get("is_datarunner_banned"):
        raise Refused("UEX has stopped this account from sending reports.")
    if not u.get("is_datarunner"):
        raise Refused("The secret key works, but your UEX account isn't a Datarunner's yet: sign up as one on UEX first.")
    _call("GET", "data_info/limit/1/", auth=(token, secret))       # needs the access token as well


def fate(report_id, at):
    """What UEX did with a report: its status ("pending", "approved", "consolidated"...), or None."""
    rows = _call("GET", f"data_info/id/{int(report_id)}/") or []
    rows = [r for r in (rows if isinstance(rows, list) else [rows]) if r.get("is_owner")]
    row = min(rows, key=lambda r: abs((r.get("date_added") or 0) - at), default=None)      # ids can repeat
    return row and row.get("status")


def send(trade, terminal, price, level=0, shot="", test=True):
    """One price to UEX. Returns its report id (0 for a test)."""
    side = trade["side"]
    row = {"id_commodity": int(trade["commodity_id"]), f"price_{side}": price, "is_missing": 0}
    if level:
        row[f"status_{side}"] = level
    body = {"id_terminal": int(terminal), "type": "commodity", "is_production": 0 if test else 1, "prices": [row],
            "date_added": int(when(trade))}
    if shot:
        body["screenshot"] = shot
    d = _call("POST", "data_submit", body) or {}
    if test:
        return 0
    ids = d.get("ids_reports") or []
    rid = int(ids[0]) if ids and str(ids[0]).isdigit() else 0
    _note(key(trade), {"id": rid, "at": int(when(trade))})
    return rid


def send_list(terminal, rows, at, shot="", test=True):
    """What a terminal's lists showed, as one report. rows: [{"id_commodity", "side" ("buy" or "sell"), "price", "scu",
    "level", "sizes" (or none)}]. Returns UEX's report ids ([] for a test)."""
    prices = []
    for r in rows:
        side = r["side"]
        if side not in ("buy", "sell") or not 0 < r["price"] < 1e8 or not 0 <= r["scu"] < 1e6 or r["level"] not in range(1, 8):
            raise Refused(f"Something's wrong in this line: {r}")
        row = {"id_commodity": int(r["id_commodity"]), f"price_{side}": r["price"], f"scu_{side}": int(r["scu"]),
               f"status_{side}": r["level"], "is_missing": 0}
        if r.get("sizes"):
            row["container_sizes"] = ",".join(str(n) for n in r["sizes"])
        prices.append(row)
    k = f"list|{int(terminal)}|{int(at)}"
    if not test and k in sent():
        raise Refused("You've already sent that one.")
    body = {"id_terminal": int(terminal), "type": "commodity", "is_production": 0 if test else 1, "prices": prices,
            "date_added": int(at)}
    if shot:
        body["screenshot"] = shot
    d = _call("POST", "data_submit", body) or {}
    if test:
        return []
    ids = [int(i) for i in d.get("ids_reports") or [] if str(i).isdigit()]
    _note(k, {"id": ids[0] if ids else 0, "ids": ids, "at": int(at)})
    return ids


def take_back(k):
    row = sent().get(k)
    if not row or not row.get("id"):
        raise Refused("There's no report number for that one: take it back on UEX's site.")
    for i in row.get("ids") or [row["id"]]:
        _call("DELETE", f"data_remove/id/{int(i)}/")
    _note(k, None)


# ---------------------------------------------------------------- what can be reported

def key(trade):
    return f"{trade['time']}|{trade['side']}|{trade['guid']}"


def when(trade):
    """Epoch seconds of a trade: Game.log's times are UTC."""
    return datetime.fromisoformat(trade["time"]).replace(tzinfo=timezone.utc).timestamp()


def price_of(trade):
    return round(trade["unit"], 2 if trade["unit"] < 100 else 0)


def worth_sending(trades, now=None):
    """The trades whose price can be trusted: on LIVE (HOTFIX counts as it), recent, named, not worked out from part-filled boxes. A
    commodity traded several times at one place in 10 minutes counts once, by its biggest: of the sales near
    the best price, as one the terminal only took part of works out too low."""
    now, out = now or time.time(), []
    def like(a, b):
        return (a["channel"], a["guid"], a["side"], a["shop"]) == (b["channel"], b["guid"], b["side"], b["shop"]) \
            and abs(when(a) - when(b)) < 600

    def low(t):
        return t["side"] == "sell" and t["unit"] < 0.97 * max(o["unit"] for o in trades if like(o, t))

    for t in sorted(trades, key=lambda t: (low(t), -(t.get("scu") or 0))):
        if t["channel"] != "LIVE" or not t.get("unit") or not t.get("commodity_id") or not 0 <= now - when(t) < KEEP_S \
                or t.get("logged", t["scu"]) != t["scu"]:
            continue
        if any(like(o, t) for o in out):
            continue
        out.append(t)
    return sorted(out, key=lambda t: t["time"], reverse=True)


def terminals_at(trade, terminals):
    """Ids of the terminals the trade can have been at, the likeliest first; [] when the place isn't known."""
    where = (trade.get("where") or "").lower()
    # "Pyro" or "microTech" is all the log said: it isn't Pyro Gateway
    if not where or any(where in (t["system"].lower(), (t.get("planet") or "").lower(), (t.get("moon") or "").lower()) for t in terminals.values()):
        return []
    at = [k for k, t in terminals.items() if where == (t["place"] or t["name"]).lower()] \
        or [k for k, t in terminals.items() if where in (t["place"] or t["name"]).lower()]
    shop = (trade.get("shop") or "").lower()
    return sorted(at, key=lambda k: not any(w in shop and w in (terminals[k].get("title") or "").lower()
                                            for w in ("admin", "tdd", "cbd")))


# ---------------------------------------------------------------- the screenshot

def shots(at):
    """[(seconds after the trade, path)] of the screenshots taken around it, nearest first."""
    near = [(t - at, p) for t, p in refscreen.new_images(refscreen.folders() + [SHOTS], at - SHOT_S) if t <= at + SHOT_S]
    return sorted(near, key=lambda s: abs(s[0]))


def picture(path, crop=None, width=0):
    """A screenshot as base64 JPEG, cut to crop (left, top, right, bottom, each 0 to 1) and no wider than width.
    Made anew from the pixels, so nothing else in the file goes along."""
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
    if crop:
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in crop)
        if x1 - x0 > 0.01 and y1 - y0 > 0.01:
            im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
    if width and im.width > width:
        im = im.resize((width, max(1, round(im.height * width / im.width))))
    for quality in (90, 75, 60, 40):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        out = base64.b64encode(buf.getvalue()).decode()
        if len(out) < MAX_SHOT:
            return out
    raise Refused("That screenshot is too big: cut it down to the price list.")
