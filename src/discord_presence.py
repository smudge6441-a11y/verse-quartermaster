"""Discord status: your ship and where you are on your Discord profile while Star Citizen runs, as
"Playing Star Citizen", with how long you've been in.

It talks to the Discord app on this PC through its local pipe (\\\\.\\pipe\\discord-ipc-0 to 9; on
Linux the discord-ipc socket in the runtime folder, where the Flatpak has its own), the
way games do, so nothing is sent anywhere by this app itself and there's nothing to install. Discord
shows a status only for an app registered in its Developer Portal: APP_ID is that app's Application
ID (public, not a secret). The profile would say you're playing that app, so each status sends
GAME as its name instead. A different one can be set as "discord_app_id" under "game" in config.json.

A status is set only while there's something to show, and cleared when the game closes or the
switch is turned off. If Discord isn't running it tries again every RETRY_S, quietly."""

import json
import os
import socket
import struct
import time
import uuid

APP_ID = "1580530851450585100"  # the registered "Verse Quartermaster" app's Application ID
GAME = "Star Citizen"        # what the profile says you're playing, in place of the app's own name
RETRY_S = 30
IMAGE = "vq"                # the app's Rich Presence art asset: Verse Quartermaster's icon
# A ship badge (the app's "ship_<maker>" art assets: a ship in the maker's colour)
# goes on the corner of the icon while you're in a ship; keyed by the first word of the ship's name
BADGES = {"aegis": "aegis", "anvil": "anvil", "aopoa": "aopoa", "xian": "aopoa", "argo": "argo", "banu": "banu",
          "c.o.": "co", "consolidated": "co", "crusader": "crusader", "drake": "drake", "esperia": "esperia",
          "gatac": "gatac", "greycat": "greycat", "kruger": "kruger", "mirai": "mirai", "misc": "misc",
          "origin": "origin", "rsi": "rsi", "tumbril": "tumbril", "vanduul": "vanduul", "vncl": "vanduul"}
SHIP, ON_FOOT = "\U0001F680", "\U0001F6B6"   # the emoji before the first line
HANDSHAKE, FRAME, CLOSE = 0, 1, 2
NAME, DETAILS = 0, 2           # status_display_type: what member lists show after "Playing"


def open_pipe(n):
    """Discord's nth local pipe, open to read and write. OSError if it isn't there."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for folder in (run, os.path.join(run, "app", "com.discordapp.Discord")):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        try:
            s.connect(os.path.join(folder, f"discord-ipc-{n}"))
            return s.makefile("rwb")          # keeps the socket open until it's closed itself
        except OSError:
            pass
        finally:
            s.close()
    raise FileNotFoundError(f"discord-ipc-{n}")


class Presence:
    def __init__(self, app_id=None, log=print):
        self.app_id = app_id or APP_ID
        self.log = log
        self.pipe = None
        self.shown = None           # the activity Discord has now
        self.next_try = 0.0
        self.note = None

    # --- the pipe

    def _send(self, op, data):
        body = json.dumps(data).encode()
        self.pipe.write(struct.pack("<II", op, len(body)) + body)
        self.pipe.flush()
        op, n = struct.unpack("<II", self.pipe.read(8))
        reply = json.loads(self.pipe.read(n) or b"{}")
        if op == CLOSE or reply.get("evt") == "ERROR":
            raise OSError((reply.get("data") or {}).get("message") or reply.get("message") or "refused")
        return reply

    def _connect(self):
        if not self.app_id:
            return self._say("discord: no app id set, so no status")
        if time.monotonic() < self.next_try:
            return False
        self.next_try = time.monotonic() + RETRY_S
        for n in range(10):
            try:
                self.pipe = open_pipe(n)
            except OSError:
                continue
            try:
                self._send(HANDSHAKE, {"v": 1, "client_id": str(self.app_id)})
                self._say("discord: connected")
                return True
            except (OSError, ValueError, struct.error) as e:
                self._drop()
                return self._say(f"discord: refused ({e})")
        return self._say("discord: not running")

    def _drop(self):
        if self.pipe:
            try:
                self.pipe.close()
            except OSError:
                pass
        self.pipe, self.shown = None, None

    def _say(self, note):
        if note != self.note:        # each change once, not every retry
            self.note = note
            self.log(note)
        return False

    # --- what the rest of the app calls

    def show(self, details, state=None, start=None, ship_first=False, ship=None):
        """Set the status: details (first line), state (second line), start (epoch seconds, for the
        "elapsed" clock). ship_first: member lists say "Playing <details>" (the ship) rather than
        "Playing Star Citizen". ship: the ship's name, for its maker's badge. Only sent when it changes."""
        assets = {"large_image": IMAGE, "large_text": "Verse Quartermaster"}
        if ship:
            maker = ship.split(" ")[0]
            key = BADGES.get(maker.lower())
            assets |= {"small_image": f"ship_{key}" if key else "ship", "small_text": ship}
        activity = {"name": GAME, "details": details[:128], "assets": assets,
                    "status_display_type": DETAILS if ship_first else NAME}
        if state:
            activity["state"] = state[:128]
        if start:
            activity["timestamps"] = {"start": int(start)}
        if activity == self.shown:
            return
        if self.pipe is None and not self._connect():
            return
        try:
            self._send(FRAME, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": activity},
                               "nonce": str(uuid.uuid4())})
            self.shown = activity
        except (OSError, ValueError, struct.error):
            self._drop()             # Discord closed: try again later
            self.next_try = time.monotonic() + RETRY_S

    def clear(self):
        """Take the status off and let go of the pipe."""
        if self.pipe and self.shown is not None:
            try:
                self._send(FRAME, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid()},
                                   "nonce": str(uuid.uuid4())})
            except (OSError, ValueError, struct.error):
                pass
        self._drop()
        self.note = None


def status_lines(ship, crew_of, location, system):
    """(details, state, ship_first) for a game session: the ship you're in (member lists then say
    "Playing RSI Constellation Phoenix"), or "On foot" (they say "Playing Star Citizen"), then where.
    Crewing someone else's ship says so on the second line."""
    where = location or ""
    if system and system not in where:
        where = f"{where} · {system}" if where else system
    if crew_of:
        return f"{SHIP} {crew_of[0]}", " · ".join(x for x in ("Crew", where) if x), True
    if ship:
        return f"{SHIP} {ship}", where or None, True
    return f"{ON_FOOT} On foot", where or None, False
