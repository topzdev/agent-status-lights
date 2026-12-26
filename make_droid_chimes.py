"""Writes droid-style chimes to packs/droid/. Edit a line in CHIMES and run again to change one."""
import math, random, wave
from array import array
from pathlib import Path

RATE = 44100
OUT = Path(__file__).parent / "packs/droid"


def glide(start, end, seconds, wobble=0, speed=0):
    """A whistle sliding between two pitches in Hz; wobble is vibrato depth (0.1 = 10%), speed its Hz."""
    n = int(seconds * RATE)
    return [start * (end / start) ** (i / n) * (1 + wobble * math.sin(2 * math.pi * speed * i / RATE))
            for i in range(n)]


def babble(seed, low, high, count, each=.055):
    """Quick random beeps: the chatter."""
    rng = random.Random(seed)
    starts = [rng.uniform(low, high) for _ in range(count)]
    return [p for f in starts for p in glide(f, f * rng.uniform(.8, 1.3), each)]


def rest(seconds):
    return [0] * int(seconds * RATE)


# name: (volume, parts in order)
CHIMES = {
    # curious: ends on a rising "hm?"
    "input":        (.8, [babble(3, 1200, 2400, 4), rest(.05), glide(900, 1100, .12), glide(1100, 2900, .32)]),
    # insistent: "hey! hey! over here"
    "needs_you":    (.8, [glide(1500, 2600, .1), rest(.06), glide(1500, 2600, .1), rest(.1), glide(1300, 3200, .22, .06, 28), glide(3200, 2400, .15)]),
    # polite two-part request
    "approval":     (.8, [glide(1400, 1400, .13), rest(.05), glide(1900, 1900, .13), rest(.05), glide(1700, 2300, .28, .04, 18)]),
    # long sad whine
    "failed":       (.8, [glide(2300, 2700, .12), glide(2700, 500, .75, .05, 9), rest(.05), glide(520, 330, .4, .08, 14)]),
    # tired grumble, runs out of energy
    "usage_limit":  (.75, [glide(900, 700, .18, .12, 30), rest(.05), glide(750, 560, .2, .12, 26), rest(.05), glide(600, 220, .6, .1, 16)]),
    # pleased with itself
    "plan_ready":   (.75, [babble(11, 1500, 3000, 6, .045), rest(.04), glide(1600, 2400, .14), glide(2400, 1800, .1), glide(1800, 3100, .24)]),
    # wolf-whistle hello
    "guest":        (.75, [glide(900, 2500, .28), rest(.07), glide(1000, 2100, .16), glide(2100, 800, .32)]),
    # powering down
    "offline":      (.75, [glide(1800, 160, .95, .03, 12)]),
    # searching for a signal
    "reconnecting": (.7, [glide(700, 1500, .16), glide(1500, 700, .16), glide(700, 1700, .16), glide(1700, 700, .16), rest(.05), glide(1900, 1900, .09), rest(.05), glide(1900, 1900, .09)]),
    # "on it"
    "working":      (.6, [glide(1100, 1900, .09), rest(.03), glide(1700, 2500, .12)]),
    "connecting":   (.45, [glide(1300, 1800, .09)]),
    # bored hum
    "waiting":      (.55, [glide(800, 950, .35, .03, 7), glide(950, 720, .4, .03, 7)]),
    # happy chirp
    "completed":    (.75, [glide(1500, 2300, .1), rest(.03), glide(1900, 2800, .1), rest(.03), glide(2300, 3500, .2, .05, 30)]),
    # "aw, okay"
    "stopped":      (.6, [glide(1800, 1300, .12), rest(.04), glide(1300, 750, .2)]),
    # full celebration
    "all_done":     (.8, [babble(7, 1300, 3200, 8, .05), glide(1200, 3300, .22), glide(3300, 1800, .14), glide(1800, 3500, .3, .1, 22), rest(.05), glide(2200, 2200, .07), rest(.04), glide(3000, 3000, .16, .04, 30)]),
}


def render(volume, parts):
    pitches = [p for part in parts for p in part]
    mix, phase, level = [], 0.0, 0.0
    for p in pitches:
        phase += 2 * math.pi * p / RATE
        level += ((1.0 if p else 0.0) - level) * .006  # ~4 ms swell, so beeps don't click
        # the phase-modulated sine and overtones give the whistle its electronic edge
        mix.append(level * (math.sin(phase + .5 * math.sin(2 * phase)) + .22 * math.sin(3 * phase)))
    echo = int(.045 * RATE)  # small metal-body echo
    mix += [0.0] * (echo * 4)
    for i in range(echo, len(mix)):
        mix[i] += .28 * mix[i - echo]
    for i in range(1, 2001):  # fade out the end
        mix[-i] *= i / 2000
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
        print(f"{name}: {len(samples) / RATE:.1f}s", end="  ")
