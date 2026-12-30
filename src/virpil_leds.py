"""Set the LEDs on VIRPIL sticks with nothing but the standard library, over hidraw.

VIRPIL's LED report (from VIRPIL's own LED tool, as quoted by node-virpil-leds), feature report 2 on
the vendor interface (usage page 0xFF00), 37 bytes:
    report_id = 2, command, address (2 bytes, unused), length (unused), buffer[32]
    command 100: back to the device's own colours; 101: add-on grip LEDs 1-4;
            102: on-board LEDs 1-20; 103: slave-board LEDs 1-20
    each buffer byte is one LED: 0b1xBBGGRR, each channel 0-3 (off, 30%, 60%, full)
Each message can leave a stick silent for 5 or 10 s (Linux's USB wait), with the game closed too, so a colour
normally goes to the grip's LEDs only. every=True does the base and slave boards as well, in three messages.
Only the colours shown change; nothing is saved to the device, and command 100 puts it back.

    python3 virpil_leds.py red | amber | default      # every VIRPIL device found (for testing)
"""
import fcntl
import glob
import sys
import os
import threading
import time

VENDOR = "00003344"
RED = 0b1000_0011
AMBER = 0b1000_0111      # full red, a third green


def _hidiocsfeature(n):
    # _IOC(_IOC_WRITE | _IOC_READ, 'H', 0x06, n)
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def devices():
    """hidraw paths of the VIRPIL interfaces that take LED reports (vendor page 0xFF00, report 2)."""
    out = []
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(d, "device/uevent")) as f:
                if f"HID_ID=0003:{VENDOR}:" not in f.read():
                    continue
            with open(os.path.join(d, "device/report_descriptor"), "rb") as f:
                desc = f.read()
        except OSError:
            continue
        if desc.startswith(b"\x06\x00\xff") and b"\x85\x02" in desc:
            out.append("/dev/" + os.path.basename(d))
    return out


def _send(path, command, leds=()):
    report = bytearray(37)
    report[0], report[1] = 2, command
    for i, colour in leds:
        report[5 + i] = colour
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.ioctl(fd, _hidiocsfeature(len(report)), bytes(report))
    finally:
        os.close(fd)


def messages(colour, every=False):
    """[(command, LEDs)] that show a colour (None: the device's own) on the grip, or on every LED."""
    if colour is None:
        return [(100, ())]
    boards = ((101, 4), (102, 20), (103, 20)) if every else ((101, 4),)
    return [(command, [(i, colour) for i in range(n)]) for command, n in boards]


def set_all(colour, paths=None, every=False):
    """The grip's LEDs, or every LED, to one colour. Returns the devices it reached."""
    done = []
    for p in paths if paths is not None else devices():
        try:
            for command, leds in messages(colour, every):
                _send(p, command, leds)
            done.append(p)
        except OSError:
            pass
    return done


def restore(paths=None):
    """Back to each device's own colours."""
    done = []
    for p in paths if paths is not None else devices():
        try:
            _send(p, 100)
            done.append(p)
        except OSError:
            pass
    return done


class Sticks:
    """Changes the sticks' colour without keeping the caller waiting. A stick can take 5 or 10 s over a
    message, game running or not. So each stick has a thread of its own, which goes to the
    newest colour asked for and drops one that's out of date halfway through."""

    def __init__(self, log=lambda text: None, every=False):
        self.log, self.every = log, every
        self.want, self.serial = None, 0        # the colour (None: their own), and which request it was
        self.cond = threading.Condition()
        self.threads, self.shown = {}, {}       # by device: its thread; the serial it has finished

    def show(self, colour):
        """Every stick to this colour, or back to its own (None). Returns how many there are, at once."""
        found = devices()
        with self.cond:
            self.want, self.serial = colour, self.serial + 1
            for p in found:
                t = self.threads.get(p)
                if not t or not t.is_alive():
                    self.shown[p] = 0
                    self.threads[p] = threading.Thread(target=self._run, args=(p,), name="stick " + p, daemon=True)
                    self.threads[p].start()
            self.cond.notify_all()
        return len(found)

    def settle(self, timeout):
        """Waits for every stick to catch up; False if one didn't in time (at exit)."""
        with self.cond:
            return self.cond.wait_for(lambda: all(self.shown[p] == self.serial for p, t in self.threads.items()
                                                  if t.is_alive()), timeout)

    def _run(self, path):
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.shown[path] != self.serial)
                colour, serial = self.want, self.serial
            start = time.monotonic()
            try:
                for command, leds in messages(colour, self.every):
                    if serial != self.serial:
                        break
                    _send(path, command, leds)
            except OSError as e:
                self.log(f"{path}: {e}")        # unplugged: the next colour looks for the sticks afresh
                with self.cond:
                    self.shown[path] = self.serial
                    self.threads.pop(path, None)
                    self.cond.notify_all()
                return
            took = time.monotonic() - start
            if took > 2:
                self.log(f"{path} took {took:.0f} s")
            with self.cond:
                self.shown[path] = serial
                self.cond.notify_all()


if __name__ == "__main__":
    print("devices:", devices())
    if sys.argv[1:] == ["red"]:
        print("red:", set_all(RED))
    elif sys.argv[1:] == ["amber"]:
        print("amber:", set_all(AMBER))
    elif sys.argv[1:] == ["default"]:
        print("default:", restore())
