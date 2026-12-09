"""Windows side of virpil_leds.py: find VIRPIL's LED interfaces and send feature reports, through hid.dll."""
import ctypes
from ctypes import wintypes as w

INVALID = ctypes.c_void_p(-1).value
P = ctypes.c_void_p


class GUID(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]


class INTERFACE(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("guid", GUID), ("flags", w.DWORD), ("reserved", ctypes.c_size_t)]


class ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", w.ULONG), ("vid", w.USHORT), ("pid", w.USHORT), ("version", w.USHORT)]


class CAPS(ctypes.Structure):
    _fields_ = [("usage", w.USHORT), ("page", w.USHORT), ("input", w.USHORT), ("output", w.USHORT),
                ("feature", w.USHORT), ("rest", w.USHORT * 27)]


k32, hid = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("hid", use_last_error=True)
setup = ctypes.WinDLL("setupapi", use_last_error=True)
k32.CreateFileW.restype = P
k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, P, w.DWORD, w.DWORD, P]
k32.CloseHandle.argtypes = [P]
for _name, _args in (("HidD_GetHidGuid", [P]), ("HidD_GetAttributes", [P, P]), ("HidD_GetPreparsedData", [P, P]),
                     ("HidD_FreePreparsedData", [P]), ("HidD_SetFeature", [P, P, w.ULONG])):
    _f = getattr(hid, _name)
    _f.argtypes, _f.restype = _args, ctypes.c_ubyte      # BOOLEAN: one byte
hid.HidP_GetCaps.argtypes = [P, P]
setup.SetupDiGetClassDevsW.restype = P
setup.SetupDiGetClassDevsW.argtypes = [P, w.LPCWSTR, w.HWND, w.DWORD]
setup.SetupDiEnumDeviceInterfaces.argtypes = [P, P, P, w.DWORD, P]
setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [P, P, P, w.DWORD, P, P]
setup.SetupDiDestroyDeviceInfoList.argtypes = [P]


def _paths():
    """Every HID interface that's plugged in."""
    guid, out, n = GUID(), [], 0
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    info = setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)      # present, device interface
    if info in (None, INVALID):
        return out
    try:
        while True:
            d = INTERFACE(cbSize=ctypes.sizeof(INTERFACE))
            if not setup.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid), n, ctypes.byref(d)):
                return out
            n += 1
            size = w.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), None, 0, ctypes.byref(size), None)
            buf = ctypes.create_string_buffer(size.value + 2)
            # the header's cbSize, then the path 4 bytes in
            ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = 8 if ctypes.sizeof(P) == 8 else 6
            if setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), buf, size, None, None):
                out.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
    finally:
        setup.SetupDiDestroyDeviceInfoList(info)


def _open(path, access):
    # shared, so VIRPIL's software and the game can have it open too
    h = k32.CreateFileW(path, access, 3, None, 3, 0, None)
    if h in (None, INVALID):
        raise OSError("can't open the stick")
    return h


def _caps(path):
    """(vendor id, usage page, feature report size), asked without read or write access."""
    h = _open(path, 0)
    try:
        a, pre, caps = ATTRIBUTES(Size=ctypes.sizeof(ATTRIBUTES)), P(), CAPS()
        if not hid.HidD_GetAttributes(h, ctypes.byref(a)) or not hid.HidD_GetPreparsedData(h, ctypes.byref(pre)):
            raise OSError("no HID description")
        try:
            hid.HidP_GetCaps(pre, ctypes.byref(caps))
        finally:
            hid.HidD_FreePreparsedData(pre)
        return a.vid, caps.page, caps.feature
    finally:
        k32.CloseHandle(h)


def devices(vendor):
    """[(path, feature report size)] of that vendor's interfaces on vendor page 0xFF00."""
    out = []
    for path in _paths():
        if f"vid_{vendor:04x}" not in path.lower():
            continue
        try:
            vid, page, size = _caps(path)
        except OSError:
            continue
        if vid == vendor and page == 0xFF00 and size >= 37:
            out.append((path, size))
    return sorted(out)


def feature(device, report):
    path, size = device
    h = _open(path, 0xC0000000)      # read and write
    try:
        n = max(size, len(report))        # Windows wants the device's full feature report size
        buf = ctypes.create_string_buffer(bytes(report), n)
        if not hid.HidD_SetFeature(h, buf, n):
            raise OSError("the stick refused the LED report")
    finally:
        k32.CloseHandle(h)
