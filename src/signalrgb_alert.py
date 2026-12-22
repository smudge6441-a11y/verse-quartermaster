"""Turn the PC's lights red or amber through SignalRGB's local MCP server (Settings > AI Integration), with nothing
but the standard library. Used by sc-log-overlay where SignalRGB runs the lights instead of OpenRGB.

Applies the built-in "Solid Color" effect in the colour asked for, and afterwards puts back both the effect that was
running and Solid Color's own colour.

    python signalrgb_alert.py alert|targeted|normal      # for testing: holds it 3 s, then puts things back
"""
import http.client
import json
import re
import sys
import threading
import time
import urllib.request

URL = "http://127.0.0.1:16037/mcp"     # this PC only
EFFECT = "Solid Color"
COLOURS = {"alert": "#ff0000", "targeted": "#ff8000"}
TIMEOUT = 1
ERRORS = (OSError, ValueError, KeyError, TypeError, http.client.HTTPException)
# never through a proxy: it's a local server
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class SignalRGB:
    """Every call fails quietly (returns False): the lights are a nicety, never a reason for the HUD to stop."""

    def __init__(self):
        self.session = None
        self.lock = threading.Lock()
        self.saved = None       # (effect, Solid Color's colour) from before the first alert

    def _rpc(self, method, params):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        with _open(urllib.request.Request(URL, body, headers), timeout=TIMEOUT) as r:
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            d = json.loads(r.read())
        if "error" in d:
            raise OSError(str(d["error"]))
        return d["result"]

    def _tool(self, tool, **args):
        for again in ((True, False) if self.session else (False,)):
            try:
                if not self.session:
                    self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                             "clientInfo": {"name": "sc-log-overlay", "version": "1"}})
                return [c.get("text", "") for c in self._rpc("tools/call", {"name": tool, "arguments": args})
                        .get("content", [])]
            except (OSError, http.client.HTTPException):
                self.session = None      # SignalRGB restarted: once more on a fresh session
                if not again:
                    raise

    def _effect(self):
        m = re.match(r"Current effect: (.+?)(?:, |$)", (self._tool("read_status") or [""])[0])
        if not m:
            raise ValueError("no current effect")
        return m[1]

    def _colour(self):
        """Solid Color's colour, while it's the effect running."""
        for s in self._tool("read_effectsettings"):
            m = re.search(r"property: color,.*value: (#[0-9a-fA-F]{6})", s)
            if m:
                return m[1]
        return None

    def available(self):
        with self.lock:
            try:
                return bool(self._effect())
            except ERRORS:
                return False

    def load(self, level):
        """Show a level ("alert", "targeted", "normal"). True if SignalRGB took it."""
        with self.lock:
            try:
                if level == "normal":
                    if self.saved and self._effect() == EFFECT:     # else you chose another meanwhile: keep it
                        effect, colour = self.saved
                        if colour:
                            self._tool("effect_setproperties", color=colour)
                        if effect != EFFECT:
                            self._tool("effect_apply", name=effect)
                    self.saved = None
                    return True
                current = self._effect()
                if not self.saved:
                    self.saved = (current, None)
                if current != EFFECT:
                    self._tool("effect_apply", name=EFFECT)
                    if not self._settled():
                        return False
                if not self.saved[1]:
                    self.saved = (self.saved[0], self._colour())
                self._tool("effect_setproperties", color=COLOURS[level])
                return True
            except ERRORS:
                return False

    def _settled(self):
        """Wait for Solid Color to be the one running (its settings can't be read before)."""
        for _ in range(20):
            if self._effect() == EFFECT and self._colour():
                return True
            time.sleep(0.05)
        return False


if __name__ == "__main__":
    lights = SignalRGB()
    print(lights.load(sys.argv[1]))
    if sys.argv[1] != "normal":
        time.sleep(3)
        print(lights.load("normal"))
