"""Writes the robot-style sound packs to packs/<id>/. Edit a line in PACKS and run again.

python make_sounds.py              every pack
python make_sounds.py bb8 tron     only those
"""
import json, math, random, sys, wave
from array import array
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RATE = 44100
OUT = Path(__file__).parent / "packs"
SIZE = 4096  # samples in one stored wave cycle
BLOCK = 64   # pitch, filter and volume are worked out once per block, about 1.5 ms

# status: (longest allowed seconds, loudness of the loudest 200 ms); loudness sits just under the droid pack
STATUSES = {
    "input": (1.7, .41), "needs_you": (1.7, .41), "approval": (1.7, .41), "failed": (1.7, .41),
    "usage_limit": (1.7, .39), "plan_ready": (1.7, .38), "guest": (1.7, .38), "offline": (1.7, .39),
    "reconnecting": (1.7, .36), "working": (.8, .29), "connecting": (.4, .17), "waiting": (1.7, .30),
    "completed": (.8, .39), "stopped": (.8, .31), "all_done": (2.2, .41),
}

# loudness of overtone k in one wave cycle
SHAPES = {
    "sine":     lambda k: k == 1,
    "round":    lambda k: {1: 1, 2: .22, 3: .05}.get(k, 0),
    "saw":      lambda k: 1 / k,
    "square":   lambda k: k % 2 / k,
    "pulse":    lambda k: math.sin(math.pi * k * .2) / k,
    "triangle": lambda k: k % 2 * (-1) ** (k // 2) / k ** 2,
}

# A voice is a set of these; anything left out is off.
#   shape    one of SHAPES                      tones    (frequency multiple, loudness, fade speed) per layer
#   attack, release  seconds                    length   part of its slot a note fills (1 = joined to the next)
#   vibrato  (Hz, depth)                        pulse    (Hz, depth) volume wobble
#   fm       (frequency multiple, amount)       ring     Hz of a second tone multiplied in: metallic
#   noise    0..1 share of hiss                 crush    samples held: gritty, digital
#   band/low (Hz at start, Hz at end, damping)  band-pass or low-pass sweep
#   hop      True = jump between pitches instead of sliding; scatter = seconds between random jumps
#
# A chime is a list of (start, voice, seconds per note, notes, loudness). Notes are Hz or names, ">" moves
# within one note, "-" is a rest.
PACKS = {
    "bb8": {
        "name": "BB-8", "about": "Round, bouncy, playful babble", "echo": (.03, .22),
        "voices": {
            "boop": {"shape": "round", "fm": (1, .2), "attack": .008, "release": .03, "length": .85},
            "wob": {"shape": "round", "fm": (1, .3), "vibrato": (11, .06), "attack": .01, "release": .05},
            "grum": {"shape": "round", "fm": (.5, 1.2), "vibrato": (24, .07), "attack": .01, "release": .04, "length": .85},
        },
        "chimes": {
            "input": [(0, "boop", .08, "420>520 560>470 440>600", 1), (.3, "boop", .46, "380>350>900", 1)],
            "needs_you": [(0, "boop", .14, "400>780 400>780 400>780", 1), (.5, "wob", .4, "520>1000>680", 1)],
            "approval": [(0, "boop", .27, "520>640>560", 1), (.42, "boop", .4, "600>550>840", 1)],
            "failed": [(0, "boop", .2, "820>560 700>460 580>360", 1), (.68, "wob", .75, "560>420>190", 1)],
            "usage_limit": [(0, "grum", .22, "430>340 380>290 330>240", 1), (.7, "grum", .65, "300>140", .9)],
            "plan_ready": [(0, "boop", .07, "500>620 720>600 560>700 820>680", 1), (.33, "wob", .5, "600>1000>850>1120", 1)],
            "guest": [(0, "boop", .26, "380>820", 1), (.3, "boop", .5, "500>920>400", 1)],
            "offline": [(0, "wob", 1.1, "820>620>150", 1)],
            "reconnecting": [(0, "boop", .26, "320>620>320 320>740>320", 1), (.58, "boop", .1, "860 - 860", 1)],
            "working": [(0, "boop", .12, "380>520 480>760", 1)],
            "connecting": [(0, "boop", .13, "420>600", 1)],
            "waiting": [(0, "wob", .42, "300>350>300 290>250", 1)],
            "completed": [(0, "boop", .11, "520>700 620>840", 1), (.23, "wob", .25, "760>1100", 1)],
            "stopped": [(0, "boop", .17, "620>500", 1), (.21, "boop", .32, "480>260", 1)],
            "all_done": [(0, "boop", .075, "480>600 700>560 520>760 860>700 600>820 940>760", 1), (.48, "boop", .3, "420>1050>640", 1),
                         (.8, "wob", .45, "600>1150>900", 1), (1.3, "boop", .1, "760 760", 1), (1.52, "wob", .32, "1000>1200", 1)],
        },
    },
    "walle": {
        "name": "WALL-E", "about": "Shy chirps and small motor whirs", "echo": (.021, .2),
        "voices": {
            "chirp": {"shape": "pulse", "vibrato": (15, .035), "band": (900, 1900, .5), "attack": .012, "release": .04, "length": .8},
            "sigh": {"shape": "pulse", "vibrato": (7, .04), "band": (1700, 600, .5), "attack": .02, "release": .08},
            "whir": {"shape": "saw", "tones": [(1, 1, 0), (2.03, .6, 0)], "pulse": (38, .75), "noise": .12, "band": (650, 1100, .7), "attack": .02, "release": .05},
            "whirdown": {"shape": "saw", "tones": [(1, 1, 0), (2.03, .6, 0)], "pulse": (27, .75), "noise": .12, "band": (1100, 350, .7), "attack": .01, "release": .08},
        },
        "chimes": {
            "input": [(0, "whir", .3, "110>190", .55), (.3, "chirp", .13, "520>600", .9), (.46, "chirp", .42, "560>540>1150", 1)],
            "needs_you": [(0, "chirp", .17, "620>900 620>900", 1), (.38, "whir", .16, "170>240", .6), (.56, "chirp", .17, "700>1080 700>1080", 1)],
            "approval": [(0, "chirp", .24, "640>700", .9), (.24, "whir", .22, "130>150", .4), (.5, "chirp", .4, "700>660>900", 1)],
            "failed": [(0, "sigh", .3, "900>760", 1), (.32, "sigh", .75, "800>640>300", 1), (1.0, "whirdown", .5, "170>70", .7)],
            "usage_limit": [(0, "sigh", .3, "620>480", .9), (.3, "whirdown", .26, "210>150 180>120", 1), (.86, "whirdown", .7, "160>70", 1)],
            "plan_ready": [(0, "whir", .14, "150>210", .6), (.14, "chirp", .11, "620>760 760>700 700>900", .9), (.5, "chirp", .4, "840>1220>1120", 1)],
            "guest": [(0, "chirp", .26, "560>880>780", 1), (.32, "chirp", .4, "820>940>600", 1), (.7, "whir", .22, "140>180", .5)],
            "offline": [(0, "whirdown", 1.2, "420>260>70", 1), (0, "sigh", .7, "900>380", .8)],
            "reconnecting": [(0, "whir", .22, "120>230 230>120 120>230", 1), (.72, "chirp", .12, "760 - 760", .9)],
            "working": [(0, "chirp", .14, "600>860", 1), (.14, "whir", .26, "140>230", .8)],
            "connecting": [(0, "chirp", .15, "560>720", 1)],
            "waiting": [(0, "whir", .5, "105>125>105 105>95", .9), (.28, "chirp", .2, "470>500", .4)],
            "completed": [(0, "chirp", .15, "680>820 800>980", 1), (.31, "chirp", .3, "920>1300", 1)],
            "stopped": [(0, "sigh", .2, "760>660", 1), (.23, "sigh", .34, "640>400", 1)],
            "all_done": [(0, "whir", .3, "110>240", .7), (.24, "chirp", .12, "620>780 700>900 800>1020", .9), (.64, "chirp", .34, "800>1300>900", 1),
                         (1.0, "whir", .2, "180>260", .6), (1.15, "chirp", .15, "900>1050 900>1050", .9), (1.47, "chirp", .45, "960>1400>1280", 1)],
        },
    },
    "eve": {
        "name": "EVE", "about": "Clean, floating glass tones", "echo": (.11, .38),
        "voices": {
            "glass": {"shape": "sine", "tones": [(1, 1, 2.5), (1.004, .5, 2), (3.01, .1, 7)], "attack": .015, "release": .12, "length": 1.5},
            "float": {"shape": "sine", "tones": [(1, 1, .3), (1.005, .6, .3), (2.002, .12, 1)], "vibrato": (5, .008), "attack": .025, "release": .14},
        },
        "chimes": {
            "input": [(0, "glass", .15, "F5 G5 F5", .8), (.52, "float", .6, "G5>A5>F6", 1)],
            "needs_you": [(0, "float", .15, "D6 D6 - D6 D6", 1), (.88, "float", .45, "D6>F6", 1)],
            "approval": [(0, "float", .3, "G5", 1), (.48, "float", .5, "C6>C6>D6", 1)],
            "failed": [(0, "glass", .3, "A5 G#5", 1), (.68, "glass", .4, "D5", 1), (.68, "glass", .4, "Eb5", .6), (1.05, "float", .5, "Bb4>A3", 1)],
            "usage_limit": [(0, "glass", .3, "E5 C5 A4", 1), (.85, "float", .55, "F4>D4", 1)],
            "plan_ready": [(0, "glass", .13, "D5 A5 E6", .9), (.4, "float", .6, "C#6>F#6>F#6", 1)],
            "guest": [(0, "float", .28, "E5>C6", 1), (.34, "float", .5, "C6>E5", 1), (.8, "glass", .2, "A5", .7)],
            "offline": [(0, "float", 1.2, "C6>G5>C4", 1)],
            "reconnecting": [(0, "float", .3, "G4>D5>G4 G4>E5>G4 G4>F#5", 1)],
            "working": [(0, "float", .28, "C5>G5", 1)],
            "connecting": [(0, "glass", .1, "A5", 1)],
            "waiting": [(0, "float", .9, "E4>F4>E4", 1), (0, "float", .9, "B4", .5)],
            "completed": [(0, "glass", .12, "A5 C#6", 1), (.24, "float", .3, "A6", .9)],
            "stopped": [(0, "float", .5, "B5>F#5>E5", 1)],
            "all_done": [(0, "glass", .12, "C5 G5 D6 E6 B5 G6", .8), (.72, "float", .4, "G5>D6", .9), (1.1, "float", .7, "C6", .8), (1.1, "float", .7, "E6>G6", .8)],
        },
    },
    "transformers": {
        "name": "Transformers", "about": "Shifting metal, clunks and servos", "echo": (.037, .25),
        "voices": {
            "clunk": {"shape": "sine", "tones": [(1, .6, 9), (2.76, .8, 12), (5.4, .6, 18), (8.93, .3, 30)], "noise": .3, "low": (4500, 700, .8), "attack": .003, "release": .05},
            "servo": {"shape": "saw", "ring": 133, "low": (2200, 4800, .5), "attack": .01, "release": .03, "length": .9},
            "wind": {"shape": "saw", "ring": 87, "low": (4500, 900, .5), "attack": .01, "release": .08, "length": .95},
            "ratchet": {"shape": "saw", "ring": 211, "pulse": (26, 1), "noise": .15, "low": (3800, 3800, .5), "attack": .004, "release": .02},
        },
        "chimes": {
            "input": [(0, "clunk", .18, "170", 1), (.12, "servo", .22, "150>210", .6), (.36, "servo", .5, "190>620", .8)],
            "needs_you": [(0, "clunk", .15, "210 210", 1), (.3, "servo", .2, "240>480", .8), (.52, "clunk", .15, "210 210", 1), (.82, "servo", .3, "260>640", .9)],
            "approval": [(0, "servo", .24, "260>300", .8), (.24, "clunk", .15, "190", .9), (.55, "servo", .3, "300>400", .8), (.85, "clunk", .25, "260", .9)],
            "failed": [(0, "clunk", .17, "290 220 160", 1.1), (.1, "ratchet", .5, "420>200", .5), (.66, "wind", .3, "300>150 200>90", .8), (1.25, "clunk", .4, "95", 1.2)],
            "usage_limit": [(0, "wind", .26, "240>170 210>130 180>100", .8), (.8, "ratchet", .5, "110>55", .6), (1.28, "clunk", .3, "70", 1)],
            "plan_ready": [(0, "ratchet", .3, "180>330", .7), (.3, "clunk", .13, "200 270", 1), (.56, "servo", .4, "330>520>500", .8)],
            "guest": [(0, "servo", .26, "200>440", .8), (.28, "servo", .34, "420>240", .7), (.64, "clunk", .13, "300 240", .8)],
            "offline": [(0, "wind", 1.35, "520>300>70", .9)],
            "reconnecting": [(0, "ratchet", .24, "140>260 260>140 140>300", .8), (.76, "clunk", .14, "240 240", .8)],
            "working": [(0, "clunk", .12, "220", 1), (.09, "servo", .28, "180>360", .7)],
            "connecting": [(0, "clunk", .2, "260", 1)],
            "waiting": [(0, "ratchet", .95, "85>95>85", .7)],
            "completed": [(0, "servo", .2, "260>500", .8), (.2, "clunk", .12, "260 390", 1), (.32, "servo", .22, "520", .5)],
            "stopped": [(0, "wind", .36, "380>150", .8), (.34, "clunk", .25, "120", 1)],
            "all_done": [(0, "clunk", .15, "160", 1), (.1, "ratchet", .32, "140>300", .7), (.42, "clunk", .13, "210 270", 1), (.68, "servo", .4, "220>700", .8),
                         (1.08, "clunk", .12, "240 320 420", 1), (1.42, "servo", .5, "420>840>800", .7), (1.42, "servo", .5, "280>560>535", .5)],
        },
    },
    "tron": {
        "name": "Tron", "about": "Neon synth pulses", "echo": (.09, .3),
        "voices": {
            "neon": {"shape": "saw", "tones": [(1, 1, 0), (.991, .8, 0), (1.009, .8, 0)], "low": (1600, 5000, .45), "attack": .006, "release": .05, "length": .9},
            "gate": {"shape": "saw", "tones": [(1, 1, 0), (.988, .8, 0), (1.503, .5, 0)], "pulse": (14, .9), "low": (2000, 4500, .4), "attack": .006, "release": .05},
            "fade": {"shape": "saw", "tones": [(1, 1, 0), (.991, .8, 0), (1.009, .8, 0)], "low": (5000, 500, .45), "attack": .006, "release": .1},
        },
        "chimes": {
            "input": [(0, "neon", .15, "D4 F4", .8), (.3, "neon", .5, "G4>D5", 1)],
            "needs_you": [(0, "neon", .11, "A4 A4 - A4 A4 -", 1), (.66, "gate", .45, "A4>C5", 1)],
            "approval": [(0, "fade", .32, "D4", .9), (0, "fade", .32, "A4", .6), (.46, "neon", .42, "E4", .9), (.46, "neon", .42, "B4", .6)],
            "failed": [(0, "neon", .15, "F4 - E4 -", 1), (0, "neon", .15, "B3 - Bb3 -", .8), (.6, "gate", .75, "Eb4>G2", 1)],
            "usage_limit": [(0, "gate", .36, "C4", .8), (.36, "gate", .36, "A3", .8), (.72, "fade", .65, "F3>C3", 1)],
            "plan_ready": [(0, "neon", .1, "D4 A4 C5 E5", .8), (.42, "gate", .5, "G4", 1), (.42, "neon", .5, "D5", .5)],
            "guest": [(0, "neon", .2, "G4>B4", .9), (.24, "neon", .13, "D5 B4", .9), (.52, "fade", .4, "E5>D5", .9)],
            "offline": [(0, "fade", 1.3, "A4>A3>A1", 1)],
            "reconnecting": [(0, "gate", .4, "D3>D4 D3>F4", 1), (.8, "neon", .1, "A4 - A4", .8)],
            "working": [(0, "neon", .1, "A3 E4 A4", 1)],
            "connecting": [(0, "neon", .11, "E4", 1)],
            "waiting": [(0, "gate", 1.07, "D3", 1)],
            "completed": [(0, "neon", .1, "E4 B4", .9), (.2, "neon", .32, "F#5", 1), (.2, "neon", .32, "B4", .5)],
            "stopped": [(0, "fade", .2, "A4", 1), (.22, "fade", .35, "E4>D4", 1)],
            "all_done": [(0, "neon", .1, "D4 G4 A4 D5 A4 E5 D5 A5", .8), (.84, "gate", .43, "Bb4 C5", 1), (1.7, "fade", .45, "D5", 1), (1.7, "fade", .45, "A5", .6),
                         (.84, "neon", .43, "F4 G4", .6)],
        },
    },
    "matrix": {
        "name": "Matrix", "about": "Digital glitches and phone tones", "echo": (.013, .15),
        "voices": {
            "dial": {"shape": "sine", "tones": [(1, 1, 0), (1.57, .9, 0)], "hop": True, "attack": .003, "release": .006, "length": .75},
            "ringer": {"shape": "sine", "tones": [(1, 1, 0), (1.18, .9, 0)], "pulse": (21, .8), "attack": .004, "release": .02, "length": .85},
            "glitch": {"shape": "square", "scatter": .017, "crush": 7, "noise": .12, "attack": .003, "release": .005},
            "data": {"shape": "sine", "fm": (1.41, 2.2), "crush": 5, "attack": .004, "release": .02},
        },
        "chimes": {
            "input": [(0, "glitch", .12, "300>900", .6), (.14, "dial", .12, "620 740 880", 1), (.51, "dial", .36, "980>1240>1560", 1)],
            "needs_you": [(0, "ringer", .3, "640", 1), (.33, "glitch", .06, "500>1500", .6), (.41, "ringer", .3, "640", 1), (.74, "glitch", .06, "500>1500", .6), (.82, "ringer", .34, "760", 1)],
            "approval": [(0, "dial", .13, "700 850", 1), (.27, "glitch", .05, "400>900", .4), (.48, "dial", .13, "700 850", 1), (.75, "dial", .28, "980", 1)],
            "failed": [(0, "glitch", .22, "900>1600", .8), (.22, "data", .6, "900>160", 1), (.84, "glitch", .14, "120>400", .9), (1.0, "data", .4, "220>70", 1)],
            "usage_limit": [(0, "dial", .3, "520 440 360", .9), (.92, "data", .5, "240>90", .9)],
            "plan_ready": [(0, "glitch", .24, "500>1800", .7), (.26, "dial", .085, "620 780 930 780 1100", 1), (.7, "dial", .3, "1240", 1)],
            "guest": [(0, "ringer", .24, "800", .9), (.3, "dial", .1, "900 700", 1), (.52, "ringer", .34, "980", .9)],
            "offline": [(0, "data", .85, "1100>420>60", 1), (.85, "glitch", .1, "100>300", .8), (.99, "glitch", .05, "80>160", .7)],
            "reconnecting": [(0, "dial", .07, "620 850 700 930 740 620 850", .9), (.52, "data", .5, "700>1200>700>1200", .8), (1.04, "glitch", .16, "600>1600", .6)],
            "working": [(0, "glitch", .1, "400>1200", .7), (.11, "dial", .1, "740 980", 1)],
            "connecting": [(0, "dial", .13, "850", 1)],
            "waiting": [(0, "ringer", .4, "350 - 350", 1)],
            "completed": [(0, "dial", .09, "780 980", 1), (.18, "data", .1, "900>1300", .7), (.29, "dial", .3, "1240", 1)],
            "stopped": [(0, "dial", .16, "700 520", 1), (.33, "glitch", .1, "150>400", .7)],
            "all_done": [(0, "glitch", .2, "500>1700", .7), (.21, "dial", .075, "620 780 930 1100 780 930 1100 1240", 1), (.83, "data", .3, "500>1500", .8),
                         (1.14, "ringer", .28, "880", 1), (1.43, "glitch", .1, "800>2000", .6), (1.54, "dial", .14, "1100 1240", 1), (1.82, "dial", .32, "1400", 1)],
        },
    },
    "starship": {
        "name": "Star Trek", "about": "Bridge panel chirps and alerts", "echo": None,
        "voices": {
            "panel": {"shape": "triangle", "hop": True, "attack": .003, "release": .008, "length": .82},
            "trill": {"shape": "triangle", "vibrato": (32, .045), "attack": .004, "release": .015, "length": .9},
            "alert": {"shape": "square", "tones": [(1, 1, 0), (1.5, .4, 0)], "low": (1500, 2600, .7), "attack": .012, "release": .03, "length": .88},
            "engine": {"shape": "triangle", "tones": [(1, 1, 0), (1.02, .8, 0), (3, .7, 0)], "attack": .03, "release": .1},
        },
        "chimes": {
            "input": [(0, "panel", .13, "1050 1050", 1), (.3, "panel", .24, "1050>1320>1760", 1), (.56, "panel", .18, "2100", .9)],
            "needs_you": [(0, "alert", .3, "440>740 440>740 440>740", 1), (.92, "panel", .1, "1500 1500", .9)],
            "approval": [(0, "panel", .2, "1180>1420", 1), (.42, "panel", .2, "1180>1420", 1), (.63, "trill", .2, "1600", .9)],
            "failed": [(0, "alert", .3, "620 500", 1), (.62, "alert", .7, "400>210", 1)],
            "usage_limit": [(0, "panel", .22, "1100>880 880>700 700>560", 1), (.7, "engine", .6, "330>150", 1)],
            "plan_ready": [(0, "panel", .16, "1250>1480>1670 1250>1480>1870", 1), (.36, "trill", .42, "1980", .9)],
            "guest": [(0, "trill", .36, "1100>1500", 1), (.44, "panel", .42, "1500>1250>1500", 1)],
            "offline": [(0, "panel", .3, "1400>1050>780", 1), (.28, "engine", .9, "420>130", 1)],
            "reconnecting": [(0, "panel", .09, "900 1200 900 1200 - 900 1350 900 1350", .9), (.84, "trill", .2, "1700", .7)],
            "working": [(0, "panel", .16, "1320>1760", 1), (.17, "panel", .14, "1320", .9)],
            "connecting": [(0, "panel", .1, "1500", 1)],
            "waiting": [(0, "engine", 1.0, "220", 1), (.25, "panel", .08, "990", .25), (.7, "panel", .08, "990", .25)],
            "completed": [(0, "panel", .24, "1400>1870>1660", 1), (.25, "panel", .28, "2220", 1)],
            "stopped": [(0, "panel", .16, "1250", 1), (.18, "panel", .32, "940>790", 1)],
            "all_done": [(0, "panel", .24, "1050>1250>1480", 1), (.25, "panel", .24, "1250>1480>1760", 1), (.5, "trill", .36, "1980", .9),
                         (.92, "panel", .08, "1480 1760 1480 1760 1980", 1), (1.36, "panel", .3, "1760>1980>2220", 1), (1.68, "trill", .36, "2350", .9)],
        },
    },
    "arcade": {
        "name": "Retro arcade", "about": "8-bit coins, power-ups and game over", "echo": None,
        "voices": {
            "coin": {"shape": "square", "hop": True, "attack": .003, "release": .01, "length": .92},
            "thin": {"shape": "pulse", "hop": True, "attack": .003, "release": .01, "length": .92},
            "bass": {"shape": "triangle", "hop": True, "attack": .003, "release": .01, "length": .95},
            "zap": {"shape": "square", "attack": .003, "release": .01, "length": .95},
            "crash": {"shape": "sine", "noise": 1, "crush": 24, "low": (4000, 500, .9), "tones": [(1, 1, 5)], "attack": .003, "release": .05},
        },
        "chimes": {
            "input": [(0, "coin", .1, "G4 Bb4 A4", .9), (.32, "thin", .15, "C5 F5 A5", 1)],
            "needs_you": [(0, "thin", .16, "A5>E5>A5>E5 -", 1), (.32, "thin", .16, "A5>E5>A5>E5 -", 1), (.64, "thin", .3, "B5>F#5>B5>F#5>B5>F#5", 1)],
            "approval": [(0, "coin", .13, "F5 D5", .9), (.42, "coin", .13, "F5 G5", .9), (.68, "coin", .2, "Bb5", .9)],
            "failed": [(0, "coin", .19, "F4 F4 Eb4 C4", 1), (.76, "zap", .5, "G#3>C2", 1), (.76, "crash", .5, "200", .6)],
            "usage_limit": [(0, "bass", .2, "D5 - A4 - E4", 1), (.98, "zap", .4, "220>75", .8)],
            "plan_ready": [(0, "thin", .08, "D5 F#5 A5 E5 G#5 B5", .9), (.5, "thin", .36, "F#5>A5>C#6>F#5>A5>C#6>F#5>A5>C#6", 1)],
            "guest": [(0, "bass", .13, "E5 G5 - E5 G5 C6", 1), (.78, "thin", .2, "G5", .8)],
            "offline": [(0, "zap", .28, "900>300", .9), (.28, "zap", .3, "600>160", .9), (.58, "zap", .5, "320>45", .9)],
            "reconnecting": [(0, "zap", .15, "200>600 200>600 200>600 200>600", .8), (.66, "bass", .1, "D6 - D6", 1)],
            "working": [(0, "zap", .12, "260>620 390>930", 1)],
            "connecting": [(0, "coin", .08, "D5", 1)],
            "waiting": [(0, "bass", .22, "C4 G4 D4 G4", 1)],
            "completed": [(0, "coin", .07, "F5 A5", 1), (.14, "coin", .34, "D6", 1)],
            "stopped": [(0, "bass", .14, "A5 F5", 1), (.29, "bass", .26, "C5", 1)],
            "all_done": [(0, "thin", .09, "C5 F5 G5 C6 Bb4 Eb5 F5 Bb5", 1), (.74, "coin", .12, "D5 G5 A5", 1), (1.12, "thin", .7, "D5>G5>B5>D6>D5>G5>B5>D6>D5>G5>B5>D6>D5>G5>B5>D6", 1),
                         (0, "bass", .36, "C4 Bb3", .8), (1.12, "bass", .7, "G3", .8)],
        },
    },
}


def hertz(note):
    """"440" or a note name such as F#5 or Bb3."""
    if note[0] not in "ABCDEFG":
        return float(note)
    semitone = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[note[0]] + note.count("#") - note.count("b")
    return 440 * 2 ** ((semitone - 9) / 12 + int(note[-1]) - 4)


def cycle(shape, highest):
    """One wave cycle, with overtones only up to 5.5 kHz so high notes don't turn harsh."""
    parts = [(k, SHAPES[shape](k)) for k in range(1, max(1, min(40, int(5500 / highest))) + 1)]
    table = [sum(a * math.sin(2 * math.pi * k * i / SIZE) for k, a in parts if a) for i in range(SIZE)]
    level = math.sqrt(sum(x * x for x in table) / SIZE)
    return [x / level for x in table]


SINE = [math.sin(2 * math.pi * i / SIZE) for i in range(SIZE)]


def play(mix, voice, start, seconds, notes, gain):
    """Adds one note to the mix."""
    path = [hertz(p) for p in notes.split(">")]
    count, first, last = int(seconds * RATE), int(start * RATE), len(path) - 1
    tones = voice.get("tones", [(1, 1, 0)])
    table = cycle(voice["shape"], max(path) * max(t[0] for t in tones if t[1] >= .3))
    rng = random.Random(f"{start} {notes}")  # same glitches on every run
    attack, release = voice["attack"], voice["release"]
    vibrato, depth = voice.get("vibrato", (0, 0))
    wobble, wobble_depth = voice.get("pulse", (0, 0))
    fm, fm_amount = voice.get("fm", (0, 0))
    ring, noise, crush, scatter = voice.get("ring", 0), voice.get("noise", 0), voice.get("crush", 1), voice.get("scatter")
    band_pass = "band" in voice
    sweep = voice.get("band") or voice.get("low")
    phases, fm_phase, ring_phase, low, band = [0.0] * len(tones), 0.0, 0.0, 0.0, 0.0
    volume = held = 0.0
    random_slot, pitch = -1, path[0]
    for begin in range(0, count, BLOCK):
        t, done = begin / RATE, begin / count
        if scatter:
            if int(t / scatter) != random_slot:
                random_slot, pitch = int(t / scatter), rng.uniform(path[0], path[-1])
        elif voice.get("hop"):
            pitch = path[int(done * len(path))]
        elif last:
            i = int(done * last)
            pitch = path[i] * (path[i + 1] / path[i]) ** (done * last - i)
        hz = pitch * (1 + depth * math.sin(2 * math.pi * vibrato * t))
        steps = [hz * multiple * SIZE / RATE for multiple, _, _ in tones]
        loud = [amount * math.exp(-fade * t) for _, amount, fade in tones]
        end = min(BLOCK, count - begin)
        after = t + end / RATE
        target = gain * min(1, after / attack) * min(1, max(0, seconds - after) / release)
        target *= 1 - wobble_depth * (.5 + .5 * math.cos(2 * math.pi * wobble * after)) if wobble else 1
        if sweep:
            cut = 2 * math.sin(math.pi * sweep[0] * (sweep[1] / sweep[0]) ** done / RATE)
        slope = (target - volume) / end
        for i in range(first + begin, first + begin + end):
            bend = 0
            if fm:
                fm_phase += hz * fm * SIZE / RATE
                bend = fm_amount * SIZE / 6.2832 * SINE[int(fm_phase) % SIZE]
            x = 0.0
            for j, step in enumerate(steps):
                phases[j] += step
                x += loud[j] * table[int(phases[j] + bend) % SIZE]
            if ring:
                ring_phase += ring * SIZE / RATE
                x *= .35 + SINE[int(ring_phase) % SIZE]
            if noise:
                x = (1 - noise) * x + noise * loud[0] * rng.uniform(-2, 2)
            if crush > 1:
                if i % crush == 0:
                    held = x
                x = held
            if sweep:
                low += cut * band
                band += cut * (x - low - sweep[2] * band)
                x = band if band_pass else low
            volume += slope
            mix[i] += volume * x


def soften(x):
    """Leaves quiet parts alone and bends peaks so they stay under .84."""
    return x if abs(x) <= .6 else math.copysign(.6 + .24 * math.tanh((abs(x) - .6) / .24), x)


def loudest(samples):
    """RMS of the loudest 200 ms."""
    hop = RATE // 100
    power = [sum(x * x for x in samples[i:i + hop]) for i in range(0, len(samples), hop)]
    return math.sqrt(max(sum(power[i:i + 20]) for i in range(max(1, len(power) - 19))) / (20 * hop))


def render(pack, status):
    longest, loudness = STATUSES[status]
    notes = [(start + i * each, pack["voices"][voice], each * pack["voices"][voice].get("length", 1), note, gain)
             for start, voice, each, line, gain in pack["chimes"][status]
             for i, note in enumerate(line.split()) if note != "-"]
    delay, amount = pack["echo"] or (0, 0)
    seconds = min(longest, max(n[0] + n[2] for n in notes) + 3 * delay)
    mix = [0.0] * (int(max(seconds, max(n[0] + n[2] for n in notes)) * RATE) + 1)
    for note in notes:
        play(mix, *[note[i] for i in (1, 0, 2, 3, 4)])
    del mix[int(seconds * RATE):]
    if delay:
        gap = int(delay * RATE)
        for i in range(gap, len(mix)):
            mix[i] += amount * mix[i - gap]
    a = b = 0.0
    for i, x in enumerate(mix):  # gentle roll-off above 6 kHz
        a += .575 * (x - a)
        b += .575 * (a - b)
        mix[i] = b
    fade = int(.03 * RATE)
    for i in range(1, fade + 1):
        mix[-i] *= (i - 1) / fade
    # clunks have tall short peaks: rounding them off lets every pack reach the same loudness
    level, quiet, strong = max(map(abs, mix)), 0.0, 5.0
    for _ in range(10):
        drive = (quiet + strong) / 2
        out = [soften(drive * x / level) for x in mix]
        quiet, strong = (drive, strong) if loudest(out) < loudness else (quiet, drive)
    return array("h", (int(32767 * x) for x in out))


def write(pack_id):
    pack, folder = PACKS[pack_id], OUT / pack_id
    folder.mkdir(parents=True, exist_ok=True)
    assert pack["chimes"].keys() == STATUSES.keys() and len(pack["about"]) < 60, pack_id
    for status, (longest, _) in STATUSES.items():
        samples = render(pack, status)
        assert max(abs(samples[0]), abs(samples[-1])) < 300, f"{pack_id}/{status} would click"
        assert len(samples) <= longest * RATE and max(map(abs, samples)) < .85 * 32768, f"{pack_id}/{status} too long or loud"
        with wave.open(str(folder / f"{status}.wav"), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", None))
            out.writeframes(samples.tobytes())
    # last, because the helper lists a pack as soon as this file exists
    about = {"name": pack["name"], "group": "Sounds", "about": pack["about"]}
    (folder / "pack.json").write_text(json.dumps(about) + "\n", encoding="utf8")
    return pack_id


if __name__ == "__main__":
    ids = sys.argv[1:] or list(PACKS)
    if unknown := set(ids) - PACKS.keys():
        sys.exit(f"Unknown pack: {', '.join(sorted(unknown))}. Choose from: {', '.join(PACKS)}")
    with ProcessPoolExecutor(min(6, len(ids))) as pool:
        for done in pool.map(write, ids):
            print(f"{done}: {len(STATUSES)} sounds")
