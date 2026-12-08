"""Generates the alert sounds (WAV) and the application icon (PNG + ICO).
Already run - the results are in /assets. Only needed if you want to regenerate them.
"""
import math
import struct
import wave
import zlib
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
RATE = 22050


def write_wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 30000)) for s in samples))


def tone(freq, dur, vol=0.6, decay=4.0):
    n = int(RATE * dur)
    return [vol * math.sin(2 * math.pi * freq * i / RATE) * math.exp(-decay * i / n) *
            min(1, i / 200) for i in range(n)]


def silence(dur):
    return [0.0] * int(RATE * dur)


def make_sounds():
    d = ASSETS / "sounds"
    d.mkdir(parents=True, exist_ok=True)
    chime = tone(880, 0.35) + tone(1175, 0.35) + tone(1568, 0.7, decay=3)
    write_wav(d / "chime.wav", chime)
    pulse = []
    for _ in range(4):
        pulse += tone(990, 0.12, decay=1.5) + silence(0.08)
    write_wav(d / "pulse.wav", pulse)
    siren = []
    n = int(RATE * 1.6)
    for i in range(n):
        t = i / RATE
        f = 700 + 400 * math.sin(2 * math.pi * 1.25 * t)
        siren.append(0.5 * math.sin(2 * math.pi * f * t))
    write_wav(d / "siren.wav", siren)


def png_bytes(size, pixel):
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            raw.extend(pixel(x, y))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def icon_pixel(size):
    cx = cy = (size - 1) / 2
    R = size * 0.46

    def px(x, y):
        # rounded square background (charcoal) with an accent ticket-ring and play triangle
        dx, dy = abs(x - cx), abs(y - cy)
        corner = size * 0.22
        half = size * 0.5 - 1
        inside = dx <= half and dy <= half
        if inside and dx > half - corner and dy > half - corner:
            inside = math.hypot(dx - (half - corner), dy - (half - corner)) <= corner
        if not inside:
            return (0, 0, 0, 0)
        d = math.hypot(x - cx, y - cy)
        if R * 0.62 <= d <= R * 0.74:
            return (255, 176, 46, 255)                       # amber ring
        # play triangle
        tx = (x - cx) / size
        ty = (y - cy) / size
        if -0.10 <= tx <= 0.17 and abs(ty) <= (0.17 - tx) * 0.9 * 0.85 + 0.0 and abs(ty) <= (tx + 0.10) * 1.6:
            return (255, 176, 46, 255)
        g = 20 + int(14 * (y / size))
        return (g, g, g + 4, 255)

    return px


def make_icon():
    ASSETS.mkdir(parents=True, exist_ok=True)
    big = png_bytes(256, icon_pixel(256))
    (ASSETS / "icon.png").write_bytes(big)
    # ICO container holding a single 256x256 PNG (valid for Windows Vista and later)
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(big), 6 + 16)
    (ASSETS / "icon.ico").write_bytes(header + entry + big)


if __name__ == "__main__":
    make_sounds()
    make_icon()
    print("assets written to", ASSETS)
