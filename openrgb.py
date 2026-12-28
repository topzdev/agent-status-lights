"""Flashes every light that the OpenRGB app controls, then puts each one's own mode and colours back.

Needs OpenRGB running with its SDK server started (https://openrgb.org).
openrgb.py     list the lights it can use, and flash them blue
"""
import logging, os, socket, struct, time
from contextlib import contextmanager

ADDRESS = ("127.0.0.1", 6742)


def mocked():
    return os.environ.get("AGENT_STATUS_MOCK", "").strip().lower() in ("1", "true", "yes", "on")


PROTOCOL = 3  # the oldest version with mode brightness; newer servers still speak it
COUNT, DATA, VERSION, NAME, LEDS, MODE = 0, 1, 40, 50, 1050, 1101
BRIGHTNESS, PER_LED, OWN_COLORS, AUTO_SAVE = 1 << 4, 1 << 5, 1 << 6, 1 << 9  # mode flags


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, layout):
        values = struct.unpack_from("<" + layout, self.data, self.at)
        self.at += struct.calcsize("<" + layout)
        return values if len(values) > 1 else values[0]

    def text(self):
        size = self.take("H")
        self.at += size
        return self.data[self.at - size:self.at].rstrip(b"\0").decode("utf8", "replace")

    def colors(self):
        size = 4 * self.take("H")
        self.at += size
        return self.data[self.at - size:self.at]


def send(sock, device, packet, data=b""):
    sock.sendall(struct.pack("<4sIII", b"ORGB", device, packet, len(data)) + data)


def request(sock, device, packet, data=b""):
    def read(size):
        got = b""
        while len(got) < size:
            part = sock.recv(size - len(got))
            if not part:
                raise ConnectionError("OpenRGB closed the connection")
            got += part
        return got
    send(sock, device, packet, data)
    while True:  # skip anything else the server announces meanwhile
        _, _, kind, size = struct.unpack("<4sIII", read(16))
        reply = read(size)
        if kind == packet:
            return reply


def read_mode(r):
    start, name = r.at, r.text()
    fields = list(r.take("iIIIIIIIIIII"))  # value, flags, speed range, brightness range, colour range, speed, brightness, direction, colour mode
    colors = r.colors()
    return {"name": name, "fields": fields, "colors": colors, "raw": r.data[start:r.at]}


def read_device(data):
    r = Reader(data)
    kind = r.take("i")
    name = r.text()
    for _ in range(5):  # vendor, description, version, serial, location
        r.text()
    count, active = r.take("Hi")
    modes = [read_mode(r) for _ in range(count)]
    for _ in range(r.take("H")):  # zones
        r.text()
        r.take("iIII")
        matrix = r.take("H")
        r.at += matrix
    for _ in range(r.take("H")):  # LEDs
        r.text()
        r.take("I")
    return {"type": kind, "name": name, "modes": modes, "active": active, "colors": r.colors()}


def pick_mode(modes):
    """The best mode for a plain colour. Never one that saves by itself: that wears out the device's memory."""
    usable = [i for i, m in enumerate(modes)
              if m["fields"][1] & (PER_LED | OWN_COLORS) and not m["fields"][1] & AUTO_SAVE]
    for wanted in ("direct", "custom", "static"):
        for i in usable:
            if modes[i]["name"].lower() == wanted:
                return i
    return None


def usable(device):
    """Whether this can be lit and then put back."""
    # The Lian Li hub is fans.py's. A motherboard (type 0) over USB can't be read, so "putting it back" turns it black.
    # shortcut: skips every motherboard, narrow this if one turns up that reports its real colours.
    return device["type"] != 0 and not device["name"].startswith("Lian Li") and pick_mode(device["modes"]) is not None


def set_mode(sock, device, index, raw):
    send(sock, device, MODE, struct.pack("<Ii", 8 + len(raw), index) + raw)


def set_leds(sock, device, colors):
    send(sock, device, LEDS, struct.pack("<IH", 6 + len(colors), len(colors) // 4) + colors)


def show(sock, device, info, rgb, switch):
    index = pick_mode(info["modes"])
    mode, pixel = info["modes"][index], bytes((*rgb, 0))
    fields = list(mode["fields"])
    per_led = bool(fields[1] & PER_LED)
    if switch or not per_led:
        if fields[1] & BRIGHTNESS:
            fields[9] = fields[5]  # full
        fields[11] = 1 if per_led else 2
        colors = mode["colors"] if per_led else pixel * max(1, fields[6], len(mode["colors"]) // 4)
        name = mode["name"].encode() + b"\0"
        set_mode(sock, device, index, struct.pack("<H", len(name)) + name + struct.pack("<iIIIIIIIIIII", *fields)
                 + struct.pack("<H", len(colors) // 4) + colors)
    if per_led:
        set_leds(sock, device, pixel * (len(info["colors"]) // 4))


@contextmanager
def lights():
    """The usable devices as they are now; whatever happens inside, they are put back afterwards."""
    if mocked():
        raise RuntimeError("mock: OpenRGB not opened")
    with socket.create_connection(ADDRESS, timeout=3) as sock:
        send(sock, 0, NAME, b"T3 status light\0")
        version = struct.unpack("<I", request(sock, 0, VERSION, struct.pack("<I", PROTOCOL)))[0]
        if version < PROTOCOL:
            raise RuntimeError("this OpenRGB is too old, 0.7 or newer is needed")
        count = struct.unpack_from("<I", request(sock, 0, COUNT))[0]
        devices = {i: read_device(request(sock, i, DATA, struct.pack("<I", PROTOCOL))[4:]) for i in range(count)}
        devices = {i: d for i, d in devices.items() if usable(d)}
        try:
            yield sock, devices
        finally:
            for i, d in devices.items():
                old = d["modes"][d["active"]]
                set_mode(sock, i, d["active"], old["raw"])
                if old["fields"][1] & PER_LED:
                    set_leds(sock, i, d["colors"])
            if devices:
                request(sock, 0, COUNT)  # answered only after the packets above were read


def flash(frames):
    """frames: (colour, seconds) pairs."""
    if mocked():
        logging.info("mock openrgb: %s", frames)
        return
    with lights() as (sock, devices):
        for n, (rgb, seconds) in enumerate(frames):
            for i, d in devices.items():
                show(sock, i, d, rgb, switch=n == 0)
            time.sleep(seconds)


if __name__ == "__main__":
    if mocked() or "--mock" in __import__("sys").argv:
        os.environ["AGENT_STATUS_MOCK"] = "1"
        print("mock: OpenRGB not opened")
        raise SystemExit(0)
    with lights() as (_, found):
        print([d["name"] for d in found.values()] or "connected, but OpenRGB has no usable lights")
    flash([((0, 0, 255), .35), ((0, 0, 0), .2)] * 3)
