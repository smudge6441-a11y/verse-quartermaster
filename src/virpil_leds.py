"""Set the LEDs on VIRPIL sticks with nothing but the standard library: over hidraw on Linux,
through hid.dll on Windows (virpil_hid_win.py).

VIRPIL's LED report (from VIRPIL's own LED tool, as quoted by node-virpil-leds), feature report 2 on
the vendor interface (usage page 0xFF00), 37 bytes:
    report_id = 2, command, address (2 bytes, unused), length (unused), buffer[32]
    command 100: back to the device's own colours; 101: add-on grip LEDs 1-4;
            102: on-board LEDs 1-20; 103: slave-board LEDs 1-20
    each buffer byte is one LED: 0b1xBBGGRR, each channel 0-3 (off, 30%, 60%, full)
Only the colours shown change; nothing is saved to the device, and command 100 puts it back.

    python3 virpil_leds.py red | amber | default      # every VIRPIL device found (for testing)
"""
import glob
import os
import sys

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import virpil_hid_win
else:
    import fcntl

VENDOR = "00003344"
RED = 0b1000_0011
AMBER = 0b1000_0111      # full red, a third green


def _hidiocsfeature(n):
    # _IOC(_IOC_WRITE | _IOC_READ, 'H', 0x06, n)
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def devices():
    return virpil_hid_win.devices(int(VENDOR, 16)) if WINDOWS else _hidraw()


def _hidraw():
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
    if WINDOWS:
        virpil_hid_win.feature(path, report)
        return
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.ioctl(fd, _hidiocsfeature(len(report)), bytes(report))
    finally:
        os.close(fd)


def set_all(colour, paths=None):
    """Every grip, base and slave-board LED to one colour. Returns the devices it reached."""
    done = []
    for p in paths if paths is not None else devices():
        try:
            _send(p, 101, [(i, colour) for i in range(4)])
            _send(p, 102, [(i, colour) for i in range(20)])
            _send(p, 103, [(i, colour) for i in range(20)])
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


if __name__ == "__main__":
    print("devices:", devices())
    if sys.argv[1:] == ["red"]:
        print("red:", set_all(RED))
    elif sys.argv[1:] == ["amber"]:
        print("amber:", set_all(AMBER))
    elif sys.argv[1:] == ["default"]:
        print("default:", restore())
