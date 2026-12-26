"""Writes the custom chimes to packs/bells/. Edit a line in CHIMES and run again to change one."""
import math, wave
from array import array
from pathlib import Path

RATE = 44100
OUT = Path(__file__).parent / "packs/bells"

# instrument: attack seconds, then (frequency multiple, loudness, fade speed) per overtone
VOICES = {
    "bell": (0.004, [(1, 1, 4), (2, .5, 6), (3, .25, 9), (4.2, .15, 14)]),
    "wood": (0.002, [(1, 1, 11), (4, .35, 28), (9.2, .12, 60)]),
    "soft": (0.05, [(1, 1, 5), (2, .2, 7)]),
    "buzz": (0.006, [(1, 1, 6), (2, .6, 7), (3, .5, 8), (5, .3, 10)]),
}
# name: (instrument, volume, [(start seconds, note, length seconds)])
CHIMES = {
    "input":        ("bell", .8, [(0, "E5", .9), (.14, "A5", .9), (.28, "E6", 1.1)]),
    "needs_you":    ("bell", .8, [(0, "A5", .4), (.16, "A5", .4), (.38, "D6", 1.1)]),
    "approval":     ("bell", .8, [(0, "G5", .7), (.2, "C6", 1.1)]),
    "failed":       ("buzz", .7, [(0, "E4", .5), (.18, "C4", .5), (.36, "G3", 1.0)]),
    "usage_limit":  ("buzz", .6, [(0, "A4", .35), (.2, "A4", .35), (.4, "E4", .9)]),
    "plan_ready":   ("bell", .7, [(0, "D5", .8), (.12, "F#5", .8), (.24, "A5", .8), (.36, "C#6", 1.1)]),
    "guest":        ("wood", .8, [(0, "G5", .4), (.12, "G5", .4), (.34, "B5", .4), (.46, "B5", .6)]),
    "offline":      ("soft", .7, [(0, "G4", .6), (.22, "D4", 1.0)]),
    "reconnecting": ("soft", .7, [(0, "D4", .5), (.2, "G4", .5), (.4, "D4", .5), (.6, "G4", .8)]),
    "working":      ("wood", .55, [(0, "C5", .4), (.09, "G5", .5)]),
    "connecting":   ("wood", .4, [(0, "C5", .4)]),
    "waiting":      ("soft", .5, [(0, "E4", .7), (.3, "E4", .9)]),
    "completed":    ("bell", .75, [(0, "C6", .7), (.1, "E6", .7), (.2, "G6", 1.1)]),
    "stopped":      ("wood", .6, [(0, "G5", .4), (.12, "C5", .6)]),
    "all_done":     ("bell", .8, [(0, "C5", 1), (.11, "E5", 1), (.22, "G5", 1), (.33, "C6", 1.4),
                                  (.55, "E5", 1.4), (.55, "G5", 1.4), (.55, "C6", 1.4), (.55, "E6", 1.4)]),
}


def pitch(note):
    semitone = {"C": 0, "C#": 1, "D": 2, "E": 4, "F": 5, "F#": 6, "G": 7, "A": 9, "B": 11}[note[:-1]]
    return 440 * 2 ** ((semitone - 9) / 12 + int(note[-1]) - 4)


def render(voice, volume, notes):
    attack, overtones = VOICES[voice]
    mix = [0.0] * int(RATE * (max(s + d for s, _, d in notes) + .02))
    for start, note, length in notes:
        first, count = int(start * RATE), int(length * RATE)
        for multiple, loudness, fade in overtones:
            step = 2 * math.pi * pitch(note) * multiple / RATE
            for i in range(count):
                t = i / RATE
                # the last factor fades to silence so the note ends without a click
                mix[first + i] += (loudness * math.sin(step * i) * math.exp(-fade * t)
                                   * min(1, t / attack) * min(1, (count - i) / (.05 * RATE)))
    peak = max(map(abs, mix))
    return array("h", (int(32767 * volume * x / peak) for x in mix))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, chime in CHIMES.items():
        samples = render(*chime)
        assert abs(samples[0]) < 300 and abs(samples[-1]) < 300, f"{name} would click"
        with wave.open(str(OUT / f"{name}.wav"), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", None))
            out.writeframes(samples.tobytes())
        print(f"{name}: {len(samples) / RATE:.1f}s")
