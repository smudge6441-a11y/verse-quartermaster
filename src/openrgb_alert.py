"""Switch OpenRGB profiles over its SDK server (127.0.0.1:6742, started with `openrgb --server`),
with nothing but the standard library. Used by sc-log-overlay to turn the PC's lights red while the
ship's missile warning (MISL) is lit, and back to the normal profile when it clears.

    python3 openrgb_alert.py Alert      # load a profile by name (for testing)
"""
import socket
import struct
import sys
import threading
import time

HOST, PORT = "127.0.0.1", 6742
KICK_PROFILE = "MouseKick"   # see OpenRGB.load()
PROTOCOL = 4
SET_CLIENT_NAME = 50
REQUEST_PROTOCOL_VERSION = 40
REQUEST_PROFILE_LIST = 150
REQUEST_LOAD_PROFILE = 152


def _packet(pkt_id, data=b"", dev=0):
    return b"ORGB" + struct.pack("<III", dev, pkt_id, len(data)) + data


def _recv(sock, n):
    buf = b""
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise OSError("OpenRGB closed the connection")
        buf += part
    return buf


def _reply(sock):
    head = _recv(sock, 16)
    if head[:4] != b"ORGB":
        raise OSError("not an OpenRGB server")
    _dev, pkt_id, size = struct.unpack("<III", head[4:])
    return pkt_id, _recv(sock, size)


class OpenRGB:
    """One connection, opened when first needed and again after OpenRGB restarts. Every call
    fails quietly (returns False): the lights are a nicety, never a reason for the HUD to stop."""

    def __init__(self, name="sc-log-overlay"):
        self.name = name
        self.sock = None
        self.lock = threading.Lock()

    def _connect(self):
        s = socket.create_connection((HOST, PORT), timeout=2)
        s.sendall(_packet(REQUEST_PROTOCOL_VERSION, struct.pack("<I", PROTOCOL)))
        _reply(s)
        s.sendall(_packet(SET_CLIENT_NAME, self.name.encode() + b"\0"))
        self.sock = s

    def profiles(self):
        with self.lock:
            try:
                if self.sock is None:
                    self._connect()
                self.sock.sendall(_packet(REQUEST_PROFILE_LIST))
                _pid, data = _reply(self.sock)
                count = struct.unpack_from("<H", data, 4)[0]
                out, pos = [], 6
                for _ in range(count):
                    n = struct.unpack_from("<H", data, pos)[0]
                    out.append(data[pos + 2:pos + 2 + n].rstrip(b"\0").decode("utf-8", "replace"))
                    pos += 2 + n
                return out
            except OSError:
                self.close_locked()
                return []

    def load(self, profile):
        """Load a saved profile by name. True if it was sent.

        The ROG Spatha X (wireless) only takes a new Static colour when its mode changes, and
        ignores Direct mode, so every profile keeps it in Static: first load MouseKick (just the
        mouse, in Breathing) so the real profile is always a mode change for it. OpenRGB ignores
        the kick if that profile doesn't exist."""
        with self.lock:
            for _ in range(2):          # once more on a fresh connection, if OpenRGB restarted
                try:
                    if self.sock is None:
                        self._connect()
                    if profile != KICK_PROFILE:
                        self.sock.sendall(_packet(REQUEST_LOAD_PROFILE, KICK_PROFILE.encode() + b"\0"))
                        time.sleep(0.05)
                    self.sock.sendall(_packet(REQUEST_LOAD_PROFILE, profile.encode() + b"\0"))
                    return True
                except OSError:
                    self.close_locked()
            return False

    def close_locked(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None


if __name__ == "__main__":
    o = OpenRGB("openrgb_alert test")
    print("profiles:", o.profiles())
    if len(sys.argv) > 1:
        print("load", sys.argv[1], "->", o.load(sys.argv[1]))
