"""Sets the Lian Li SL-Infinity fans to one colour over USB. Sends lighting commands only, never fan speed.

fans.py     cycle a few colours to check it works
Protocol from OpenRGB's LianLiUniHubSLInfinityController and uni-sync.
"""
import ctypes, logging, os, time
from ctypes import wintypes

HUB = "vid_0cf2&pid_a102"
REPORT = 353  # the hub's output report size; Windows rejects shorter writes

hid = setup = kernel = None
if os.name == "nt":
    hid = ctypes.WinDLL("hid")
    setup = ctypes.WinDLL("setupapi", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)


class Guid(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_byte * 16)]


class Interface(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("guid", Guid), ("flags", wintypes.DWORD), ("reserved", ctypes.c_void_p)]


class Detail(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("path", wintypes.WCHAR * 512)]


if setup is not None and kernel is not None:
    setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setup.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]


def mocked():
    return os.environ.get("AGENT_STATUS_MOCK", "").strip().lower() in ("1", "true", "yes", "on")


def find_hub():
    if mocked() or hid is None:
        raise RuntimeError("mock: fan hub not opened")
    guid = Guid()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    devices = setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)  # present + interface
    try:
        index, item = 0, Interface(ctypes.sizeof(Interface))
        while setup.SetupDiEnumDeviceInterfaces(devices, None, ctypes.byref(guid), index, ctypes.byref(item)):
            detail = Detail(8)  # the fixed header size on 64-bit Windows
            setup.SetupDiGetDeviceInterfaceDetailW(devices, ctypes.byref(item), ctypes.byref(detail), ctypes.sizeof(detail), None, None)
            if HUB in detail.path.lower():
                return detail.path
            index += 1
    finally:
        setup.SetupDiDestroyDeviceInfoList(devices)
    raise RuntimeError("fan hub not found")


def send(*reports):
    if mocked():
        logging.info("mock fans: skip USB write (%s reports)", len(reports))
        return
    handle = kernel.CreateFileW(find_hub(), 0xC0000000, 3, None, 3, 0, None)  # shared with L-Connect
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for data in reports:
            done = wintypes.DWORD()
            if not kernel.WriteFile(handle, bytes(data).ljust(REPORT, b"\0"), REPORT, ctypes.byref(done), None):
                raise ctypes.WinError(ctypes.get_last_error())
            time.sleep(0.005)
    finally:
        kernel.CloseHandle(handle)


def follow_motherboard(on):
    """On hands the fans to Armoury Crate; while on, the hub ignores set_fans."""
    send([0xE0, 0x10, 0x61, int(on)])


def set_fans(rgb):
    r, g, b = (int(c * min(1, 460 / (sum(rgb) or 1))) for c in rgb)  # the maker's limit, protects the LEDs
    reports = []
    for channel in range(8):  # 4 fan groups, each with a centre and an edge ring
        reports.append([0xE0, 0x30 + channel] + [r, b, g] * 96)  # the hub wants red, blue, green
        reports.append([0xE0, 0x10 + channel, 1, 2, 0, 0])  # solid colour, full brightness
    send(*reports)


if __name__ == "__main__":
    if mocked() or "--mock" in __import__("sys").argv:
        os.environ["AGENT_STATUS_MOCK"] = "1"
        print("mock: fan hub not opened")
        raise SystemExit(0)
    follow_motherboard(False)
    for name, rgb in {"pink": (255, 20, 120), "yellow": (255, 170, 0), "red": (255, 0, 0),
                      "green": (0, 255, 0), "blue": (0, 0, 255)}.items():
        started = time.time()
        set_fans(rgb)
        print(name, f"sent in {time.time() - started:.2f}s", flush=True)
        time.sleep(3)
    follow_motherboard(True)
    print("handed back to Armoury Crate")
