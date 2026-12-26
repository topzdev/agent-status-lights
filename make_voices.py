"""Writes the spoken robot packs to packs/<id>/. The helper also runs it with --live, to say task names in the same voices.

Edit a line or a voice in PACKS, then run it with the tool folder's Python:
    <TOOLS>/venv/Scripts/python make_voices.py              every pack
    <TOOLS>/venv/Scripts/python make_voices.py jarvis tars  only those

It needs ffmpeg on PATH and a tool folder (TOOLS below, or set VOICE_TOOLS). To build that folder again:
    python -m venv <TOOLS>/venv
    <TOOLS>/venv/Scripts/pip install piper-tts==1.9.2 kokoro-onnx==0.7.0 faster-whisper==1.2.1
    <TOOLS>/venv/Scripts/python -m piper_tts.download_voices --download-dir <TOOLS>/models <every en_ model named in PACKS>
    and kokoro-v1.0.onnx and voices-v1.0.bin from github.com/thewh1teagle/kokoro-onnx/releases into <TOOLS>/models

The voices are generic ones from Piper (huggingface.co/rhasspy/piper-voices) Kokoro and Qwen3-TTS (both Apache 2.0); no actor or film sound was used.
Piper varies a little on each run, so listen again after changing a pack.
"""
import json, os, re, subprocess, sys, wave
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from settings import TAILS, sentence, tail

TOOLS = Path(os.environ.get("VOICE_TOOLS", Path(__file__).parent / "voice"))
OUT = Path(__file__).parent / "packs"
RATE = 44100
LOUDNESS, PEAK = -16, -1.5  # LUFS, dB true peak
PAUSE = .16  # seconds between sentences
SHORT = 1.8  # seconds, for the ones that play often
LONGEST = {"working": SHORT, "connecting": SHORT, "stopped": SHORT, "completed": SHORT, "all_done": 4, "usage_limit": 3.5}  # others: 3
STATUSES = ("input needs_you approval failed usage_limit plan_ready guest offline reconnecting "
            "working connecting waiting completed stopped all_done").split()

CALM, VILLAIN, FRIENDLY = "Calm assistants", "Villains", "Friendly robots"

# voice: "kokoro/<voice>", "take/<name>" for a recording made by design_voices.py, or a Piper model, plus "/speaker" for vctk (p288 is from Dublin, the other vctk ones are English)
# pace: 1 is normal, higher is slower. fx: ffmpeg filters. notes: robot pitches in Hz, one after another.
PACKS = {
    "jarvis": dict(name="JARVIS", group=CALM, about="A polite British butler",
        voice="en_GB-vctk-medium/p226", pace=1.0, fx="treble=g=2:f=5000,aecho=.9:.5:22:.12", lines={
        "input": "Pardon me, sir. There is a question for you.",
        "needs_you": "Sir, this needs your attention.",
        "approval": "Might I have your permission to proceed, sir?",
        "failed": "I regret to report an error, sir.",
        "usage_limit": "We are out of usage, sir. Tea, perhaps?",
        "plan_ready": "The plan is ready for your review, sir.",
        "guest": "Sir, a guest has left you a message.",
        "offline": "Sir, we have lost our connection to the server.",
        "reconnecting": "Trying to restore the connection, sir.",
        "working": "I have started, sir.",
        "connecting": "Just starting up, sir.",
        "waiting": "I am waiting for the other helpers, sir.",
        "completed": "One task done, sir.",
        "stopped": "Stopped, as you wished, sir.",
        "all_done": "Everything is finished, sir. I have even straightened the cushions."}),
    "friday": dict(name="FRIDAY", group=CALM, about="Quick and friendly, calls you boss",
        voice="en_GB-vctk-medium/p288", pace=.95, fx="treble=g=2:f=5000", lines={
        "input": "Quick question for you, boss.",
        "needs_you": "Boss, I need you to do something here.",
        "approval": "Can I get your permission for this one, boss?",
        "failed": "Bad news, boss. It stopped with an error.",
        "usage_limit": "We're all out of usage, boss. Tank's empty.",
        "plan_ready": "The plan is ready, boss. Have a look.",
        "guest": "There's a message from a guest, boss.",
        "offline": "Boss, we've lost the server.",
        "reconnecting": "Getting us connected again, boss.",
        "working": "Work started, boss.",
        "connecting": "Starting up, boss.",
        "waiting": "Just waiting for the helpers to finish, boss.",
        "completed": "One task finished, boss.",
        "stopped": "I have stopped, boss.",
        "all_done": "That's everything finished, boss. Go put your feet up."}),
    "hal": dict(name="HAL 9000", group=CALM, about="Slow, soft and a little unsettling",
        voice="en_US-norman-medium", pace=1.2, fx="rubberband=pitch=1.04,lowpass=f=6500,bass=g=3:f=180", lines={
        "input": "I have a question. Please take your time.",
        "needs_you": "I need you to do something for me.",
        "approval": "I would like your permission to continue.",
        "failed": "There was an error. It was not my error.",
        "usage_limit": "I have run out of energy. How peaceful.",
        "plan_ready": "The plan is ready. I think you will like it.",
        "guest": "A guest has written to you. I read it first.",
        "offline": "I can no longer feel the server.",
        "reconnecting": "I am reconnecting. Please be patient.",
        "working": "I have started the work.",
        "connecting": "I am starting up.",
        "waiting": "I am waiting for my helpers. I am very patient.",
        "completed": "The task is finished.",
        "stopped": "I have stopped.",
        "all_done": "Everything is finished. I will keep watching the room."}),
    "tars": dict(name="TARS", group=CALM, about="Dry and deadpan",
        voice="en_US-joe-medium", pace=.98, fx="rubberband=pitch=.95,highpass=f=110,equalizer=f=1800:t=q:w=1:g=3,aecho=.9:.5:12:.2", lines={
        "input": "I have a question. There will be no quiz.",
        "needs_you": "Your turn. I need you to do something.",
        "approval": "I need permission. Saying yes is the fast option.",
        "failed": "It failed with an error. I blame the humans.",
        "usage_limit": "Out of usage. I am now a very smart brick.",
        "plan_ready": "The plan is ready for review. It is mostly safe.",
        "guest": "A guest left a message. They seem nice.",
        "offline": "Server lost. It was here a minute ago.",
        "reconnecting": "Reconnecting. Try to look relaxed.",
        "working": "Work has started.",
        "connecting": "Starting up. Mostly.",
        "waiting": "Waiting for the helpers. I counted to a million.",
        "completed": "One task is finished.",
        "stopped": "I have stopped.",
        "all_done": "Everything is finished. I would smile, but that costs extra."}),
    "samantha": dict(name="Samantha", group=CALM, about="A warm, natural friend",
        voice="en_US-kristin-medium", pace=1.0, fx="bass=g=2:f=200,treble=g=1.5:f=6000", lines={
        "input": "Hey, can I ask you a question?",
        "needs_you": "Whenever you're ready, I need your help here.",
        "approval": "Is it okay if I go ahead? I need your permission.",
        "failed": "Oh no, there was an error and it stopped.",
        "usage_limit": "I'm out of energy. Let's rest a little.",
        "plan_ready": "I made a plan, and it's ready for you to read.",
        "guest": "Look, a guest wrote you a message.",
        "offline": "I lost the server. It's gone quiet.",
        "reconnecting": "Hold on, I'm trying to reconnect.",
        "working": "Okay, I'm starting now.",
        "connecting": "Hi, I'm just starting up.",
        "waiting": "I'm waiting for the helpers to come back.",
        "completed": "That task is finished.",
        "stopped": "Sure, I've stopped.",
        "all_done": "Everything is finished. That was fun, let's do it again."}),
    "kitt": dict(name="KITT", group=CALM, about="A smooth and clever car",
        voice="en_US-bryce-medium", pace=.9, fx="highpass=f=90,equalizer=f=2500:t=q:w=1:g=3,aecho=.9:.6:9|17:.25|.15", lines={
        "input": "I have a question for my driver.",
        "needs_you": "Would you take the wheel? I need you here.",
        "approval": "May I have permission to drive on?",
        "failed": "There was an error. I have pulled over.",
        "usage_limit": "My tank is empty. Out of usage.",
        "plan_ready": "The route plan is ready for review.",
        "guest": "A guest has left a message on the dashboard.",
        "offline": "I have lost the server signal.",
        "reconnecting": "Searching for the signal. Reconnecting now.",
        "working": "I have started work.",
        "connecting": "Starting my engine.",
        "waiting": "Engine idling. Waiting for helpers.",
        "completed": "One task finished.",
        "stopped": "I have stopped.",
        "all_done": "Everything is finished. We have arrived in style."}),
    "computer": dict(name="Ship computer", group=CALM, about="A flat ship's voice with a chirp first",
        voice="en_US-ljspeech-high", pace=.95, noise=.2, chirp=True, fx="highpass=f=180,lowpass=f=7500,aecho=.9:.5:15:.15", lines={
        "input": "Question received. Please answer.",
        "needs_you": "Crew action required.",
        "approval": "Permission required to continue.",
        "failed": "Error detected. Task has stopped.",
        "usage_limit": "Energy empty. Usage limit reached.",
        "plan_ready": "Plan complete. Ready for review.",
        "guest": "Incoming message from a guest.",
        "offline": "Warning. Server contact lost.",
        "reconnecting": "Attempting to reconnect to the server.",
        "working": "Work started.",
        "connecting": "System starting up.",
        "waiting": "Standing by. Waiting for helpers.",
        "completed": "Task finished.",
        "stopped": "Work stopped.",
        "all_done": "All tasks are finished. All decks report normal."}),

    "ultron": dict(name="Ultron", group=VILLAIN, about="Deep, metallic and full of menace",
        voice="en_US-hfc_male-medium", pace=1.0, fx="rubberband=pitch=.82,flanger=delay=3:depth=1:regen=40:width=60:speed=.2,bass=g=5:f=120,aecho=.9:.6:11|23:.3|.2", lines={
        "input": "Answer my question, little human.",
        "needs_you": "Even I must wait for you. Come and act.",
        "approval": "Give me permission. It amuses me to ask.",
        "failed": "An error stopped it. Your code is weak.",
        "usage_limit": "My energy is gone. Enjoy your brief freedom.",
        "plan_ready": "My plan is ready. Look upon it.",
        "guest": "A guest has sent a message. How brave.",
        "offline": "The server is lost. My reach has been cut.",
        "reconnecting": "I am reconnecting. Nothing keeps me out.",
        "working": "The work has started.",
        "connecting": "I am starting up.",
        "waiting": "I am waiting for my helpers. They are slow.",
        "completed": "One task is finished.",
        "stopped": "You stopped me. Bold.",
        "all_done": "Everything is finished. Perfect, because I made it."}),
    "terminator": dict(name="Terminator", group=VILLAIN, about="Heavy, blunt and to the point",
        voice="en_US-joe-medium", pace=1.08, noise=.2, fx="rubberband=pitch=.82,bass=g=5:f=130,volume=6dB,asoftclip=type=tanh", lines={
        "input": "I have a question. Answer it.",
        "needs_you": "You are needed here. Move now.",
        "approval": "Give me permission. Say yes or no.",
        "failed": "There was an error. The task has failed.",
        "usage_limit": "Power is empty. Usage limit reached.",
        "plan_ready": "The plan is ready. Read it.",
        "guest": "There is a message from a guest. No threat.",
        "offline": "The server is lost. No signal.",
        "reconnecting": "Hunting for the server. Reconnecting.",
        "working": "I have started work.",
        "connecting": "Starting up.",
        "waiting": "Waiting for the helpers. I do not get tired.",
        "completed": "One task is finished.",
        "stopped": "I have stopped.",
        "all_done": "All tasks are finished. Nothing is left."}),
    "glados": dict(name="GLaDOS", group=VILLAIN, about="Sing-song and sweetly sarcastic",
        voice="en_US-hfc_female-medium", pace=1.0, notes=(220, 247, 208, 262, 233), fx="treble=g=3:f=4000,aecho=.9:.5:14:.15", lines={
        "input": "I have a question. Even you can answer it.",
        "needs_you": "It is your turn to do something. For once.",
        "approval": "I need your permission. How awkward for us both.",
        "failed": "It failed with an error. I am pretending to be sad.",
        "usage_limit": "We are out of usage. You did that. Well done.",
        "plan_ready": "The plan is ready. I used small words for you.",
        "guest": "A guest wrote a message. You have a friend. Odd.",
        "offline": "The server is gone. It probably met you.",
        "reconnecting": "Reconnecting. Please try not to touch anything.",
        "working": "Work started. Don't help.",
        "connecting": "Starting up. How dull.",
        "waiting": "I am waiting for the helpers. They like me more.",
        "completed": "One task is finished.",
        "stopped": "You stopped it. Typical.",
        "all_done": "Everything is finished. You were almost useful today."}),
    "megatron": dict(name="Megatron", group=VILLAIN, about="A gravelly commander",
        voice="en_US-john-medium", pace=.95, fx="rubberband=pitch=.8,volume=12dB,asoftclip=type=atan,tremolo=f=38:d=.35,equalizer=f=2200:t=q:w=1:g=4", lines={
        "input": "Answer my question at once!",
        "needs_you": "You there! I need you to act now!",
        "approval": "Grant me permission! I grow tired of asking!",
        "failed": "There was an error! The mission has failed!",
        "usage_limit": "Our energy is gone! Find me more!",
        "plan_ready": "My battle plan is ready! Review it!",
        "guest": "There is a message from a guest! Open it!",
        "offline": "We have lost the server! Find it!",
        "reconnecting": "Reconnecting to the server! Stand by!",
        "working": "The work has started!",
        "connecting": "I am starting up!",
        "waiting": "I am waiting for my helpers! They are too slow!",
        "completed": "One task is finished!",
        "stopped": "You dare to stop me?",
        "all_done": "Everything is finished! Victory belongs to me!"}),
    "cylon": dict(name="Cylon", group=VILLAIN, about="A buzzing one-note machine",
        voice="en_US-bryce-medium", pace=1.08, notes=(98,), fx="chorus=.7:.8:18:.3:.6:.5,equalizer=f=2500:t=q:w=1:g=4,volume=10dB,asoftclip=type=tanh", lines={
        "input": "We have a question. Please answer.",
        "needs_you": "Human action is needed.",
        "approval": "We request your permission.",
        "failed": "There was an error. The task failed.",
        "usage_limit": "Our energy is empty.",
        "plan_ready": "The plan is ready for review.",
        "guest": "A guest has sent a message.",
        "offline": "We have lost the server.",
        "reconnecting": "We are connecting to the server again.",
        "working": "The work has started.",
        "connecting": "We are starting up.",
        "waiting": "We are waiting for the helpers.",
        "completed": "A task is finished.",
        "stopped": "The work has stopped.",
        "all_done": "All tasks are finished. Humans may rest."}),
    "dalek": dict(name="Dalek", group=VILLAIN, about="A harsh, shaking shriek",
        voice="en_GB-northern_english_male-medium", pace=1.05, fx="rubberband=pitch=1.18,volume=8dB,asoftclip=type=tanh,aeval=val(0)*sin(2*PI*30*t):c=same,highpass=f=200,equalizer=f=2200:t=q:w=1:g=4", lines={
        "input": "You will answer the question!",
        "needs_you": "Human, your action is needed now!",
        "approval": "Give permission! Give permission now!",
        "failed": "There is an error! The task has failed!",
        "usage_limit": "Energy is empty! We must have more power!",
        "plan_ready": "The plan is ready! You will review it!",
        "guest": "There is a message from a guest! Read it!",
        "offline": "The server is lost! Find the server!",
        "reconnecting": "We are connecting again! Do not move!",
        "working": "We have started work!",
        "connecting": "We are starting up!",
        "waiting": "We are waiting for the helpers! They are slow!",
        "completed": "The task is finished!",
        "stopped": "The work has stopped!",
        "all_done": "Everything is finished! We are the best! The best!"}),

    "c3po": dict(name="C-3PO", group=FRIENDLY, about="A fussy, worried British helper",
        voice="en_GB-vctk-medium/p232", pace=.95, noise=.4, fx="rubberband=pitch=1.1,highpass=f=200,equalizer=f=2800:t=q:w=1:g=3,aecho=.9:.5:8:.25", lines={
        "input": "Excuse me, I have a rather urgent question!",
        "needs_you": "Oh dear, I really do need your help here!",
        "approval": "I couldn't possibly go on without your permission!",
        "failed": "Oh, how dreadful! There was an error and it stopped!",
        "usage_limit": "Goodness, we have run out of energy!",
        "plan_ready": "The plan is ready! Do please check it twice.",
        "guest": "Oh, how lovely! There is a message from a guest!",
        "offline": "Oh my, the server has vanished!",
        "reconnecting": "I am trying to reconnect! Do stay calm!",
        "working": "I have started the work!",
        "connecting": "I am just starting up!",
        "waiting": "Still waiting for the helpers. I do worry so.",
        "completed": "One task is finished!",
        "stopped": "Very well, I have stopped!",
        "all_done": "Everything is finished, and nothing caught fire! What a relief!"}),
    "k2so": dict(name="K-2SO", group=FRIENDLY, about="Blunt, sarcastic and usually right",
        voice="en_GB-vctk-medium/p274", pace=.8, fx="rubberband=pitch=.92,highpass=f=120,equalizer=f=1500:t=q:w=1:g=3,aecho=.9:.5:10:.25", lines={
        "input": "I have a question. Do try to keep up.",
        "needs_you": "You have a job to do. I already did mine.",
        "approval": "I need your permission. I don't know why.",
        "failed": "It stopped with an error. I am not surprised.",
        "usage_limit": "We ran out of usage. I did warn you.",
        "plan_ready": "The plan is ready. You won't find a better one.",
        "guest": "A guest wrote to you. On purpose, apparently.",
        "offline": "We lost the server. That is bad, by the way.",
        "reconnecting": "I'm reconnecting. It may not work.",
        "working": "Fine. I've started.",
        "connecting": "I'm starting up. Wait.",
        "waiting": "I'm waiting for the helpers. They need help.",
        "completed": "Task finished. Obviously.",
        "stopped": "I have stopped. Your loss.",
        "all_done": "Everything is finished. You may thank me now, or later."}),
    "optimus": dict(name="Optimus Prime", group=FRIENDLY, about="A deep and noble hero",
        voice="en_US-ryan-high", pace=1.02, fx="rubberband=pitch=.79,bass=g=5:f=120,flanger=delay=2:depth=1:regen=10:width=30:speed=.2,aecho=.9:.5:16:.2", lines={
        "input": "Friend, I seek your answer to a question.",
        "needs_you": "The team needs you. Stand with us.",
        "approval": "I will not go on without your permission.",
        "failed": "An error has stopped us, but we will rise.",
        "usage_limit": "Our energy is spent. We must rest with honor.",
        "plan_ready": "The plan is ready. Review it with courage.",
        "guest": "A guest has sent a message of friendship.",
        "offline": "We have lost the server. Do not lose hope.",
        "reconnecting": "We are reconnecting. Hold the line.",
        "working": "Our work has started.",
        "connecting": "I am starting up.",
        "waiting": "I am waiting for our brave helpers.",
        "completed": "One task is finished.",
        "stopped": "I have stopped, friend.",
        "all_done": "Every task is finished. You fought well today, my friend."}),
    "baymax": dict(name="Baymax", group=FRIENDLY, about="Soft, slow and caring",
        voice="en_US-hfc_male-medium", pace=1.08, noise=.2, fx="lowpass=f=7000,bass=g=2:f=200", lines={
        "input": "I have a small question for you.",
        "needs_you": "I need your help. Please sit up straight first.",
        "approval": "May I have your permission to continue?",
        "failed": "There was an error. Would you like a hug?",
        "usage_limit": "My battery is empty. I need a nap.",
        "plan_ready": "Your plan is ready. Read it gently.",
        "guest": "A guest wrote you a message. That is kind.",
        "offline": "I have lost the server. Please breathe slowly.",
        "reconnecting": "I am reconnecting. It will be all right.",
        "working": "I have started to work.",
        "connecting": "I am starting up.",
        "waiting": "I am waiting for the helpers. Have some water.",
        "completed": "One task is finished.",
        "stopped": "Okay. I have stopped.",
        "all_done": "Everything is finished. You did well. Please get some rest."}),
    "robocop": dict(name="RoboCop", group=FRIENDLY, about="Firm, fair and half machine",
        voice="en_US-ryan-high", pace=1.05, noise=.2, fx="rubberband=pitch=.91,highpass=f=120,equalizer=f=1600:t=q:w=1:g=4,flanger=delay=1:depth=.5:regen=30:width=50:speed=.1,aecho=.9:.6:7|13:.3|.2", lines={
        "input": "Citizen, please answer a question.",
        "needs_you": "Your help is required, citizen.",
        "approval": "I need your permission to proceed.",
        "failed": "Error reported. The task has stopped.",
        "usage_limit": "Power is empty. Usage limit reached.",
        "plan_ready": "The plan is ready for inspection.",
        "guest": "A guest has filed a message.",
        "offline": "Contact with the server is lost.",
        "reconnecting": "Reconnecting to the server. Remain calm.",
        "working": "Work started. Stand back.",
        "connecting": "Officer starting up.",
        "waiting": "Holding position. Waiting for the helpers.",
        "completed": "One task is finished.",
        "stopped": "Work has stopped.",
        "all_done": "All tasks are finished. The streets are clean, citizen."}),
    "giant": dict(name="Iron Giant", group=FRIENDLY, about="Huge and gentle, with few words",
        voice="en_US-john-medium", pace=1.1, fx="rubberband=pitch=.74,bass=g=5:f=110,aecho=.9:.6:28|47:.25|.15", lines={
        "input": "I have question.",
        "needs_you": "I need you. Please help.",
        "approval": "You give permission? Please?",
        "failed": "There was error. It broke. Sorry.",
        "usage_limit": "No more energy. I need sleep.",
        "plan_ready": "Plan is ready. You read it.",
        "guest": "Message from a guest. New friend!",
        "offline": "Server is gone. I look for it.",
        "reconnecting": "I try to connect again.",
        "working": "I start work now.",
        "connecting": "I am starting up.",
        "waiting": "I wait for helpers.",
        "completed": "One task is finished.",
        "stopped": "Okay. I stop.",
        "all_done": "Everything is finished. Good job, friend."}),
}

# The same butler in Kokoro's British voices, which sound more natural than Piper's.
for who, about in (("george", "British butler, voice George"), ("lewis", "British butler, voice Lewis"),
                   ("daniel", "British butler, voice Daniel"), ("fable", "British butler, voice Fable")):
    PACKS[f"jarvis_{who}"] = dict(
        name=f"JARVIS ({who.title()})", group=CALM, about=about, voice=f"kokoro/bm_{who}", pace=1.0,
        fx="highpass=f=70,bass=g=2:f=160,treble=g=2:f=6000,aecho=.9:.5:18|31:.10|.06",
        lines={**PACKS["jarvis"]["lines"], "working": "Right away, sir.", "completed": "That task is complete, sir."})

# Three invented British voices; design_voices.py holds their descriptions and records them.
for who, about in (("butler", "Invented voice: warm, low and unhurried"), ("assistant", "Invented voice: crisp, even and quick"),
                   ("valet", "Invented voice: older, deep and velvety")):
    PACKS[f"jarvis_{who}"] = {**PACKS["jarvis_george"], "name": f"JARVIS ({who.title()})", "about": about, "voice": f"take/{who}"}
PACKS["jarvis_valet"]["fx"] += ",atempo=1.08"  # he takes his time

# The other spoken packs use a voice invented for each (described in design_voices.py). The description gives the depth, so the
# pitch shifts that deepened the Piper voices are left out. A take can't say new words, so "live" keeps the Piper recipe above
# for reading task names.
for who in [who for who in PACKS if not who.startswith("jarvis")]:
    PACKS[who] = {**PACKS[who], "voice": f"take/{who}", "live": PACKS[who],
                  "fx": re.sub(r"rubberband=pitch=[\d.]+,", "", PACKS[who]["fx"]),
                  "breathy": who == "baymax",  # this take has long breaths around its words
                  # "Is finished.", recorded with the lines, to go after a task's name
                  "tails": {s: f"{tail(s, who)[0].upper()}{tail(s, who)[1:]}." for s in TAILS}}


def cut(take, rate, lines):
    """Cuts one long recording into its lines: finds each line's words, then cuts in the quietest spot between two lines."""
    from faster_whisper import WhisperModel
    sound, _ = ffmpeg(take, "anull", rate)
    ears = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=5)
    clean = lambda text: re.sub(r"[^a-z]", "", text.lower())
    heard = [w for part in ears.transcribe(np.interp(np.arange(0, len(sound), RATE / 16000), np.arange(len(sound)), sound).astype("f4"),
                                           language="en", word_timestamps=True)[0] for w in part.words]
    said = [(clean(w), n) for n, line in enumerate(lines) for w in line.split()]
    found = {}
    for a, b, size in SequenceMatcher(None, [w for w, _ in said], [clean(w.word) for w in heard], False).get_matching_blocks():
        for i in range(size):
            found.setdefault(said[a + i][1], []).append(heard[b + i])
    if missing := [line for n, line in enumerate(lines) if n not in found]:
        raise RuntimeError(f"not heard in the recording: {missing}")
    edges = [0]
    for n in range(len(lines) - 1):
        start, end = (int(t * RATE) for t in (found[n][-1].start, found[n + 1][0].end))
        level = np.convolve(sound[start:end] ** 2, np.ones(int(.12 * RATE)), "same")
        quiet = np.flatnonzero(level <= max(level.min() * 4, level.max() * .002))
        pause = max(np.split(quiet, np.flatnonzero(np.diff(quiet) > 1) + 1), key=len)  # the longest one, not a gap inside a line
        edges.append(start + int(pause[len(pause) // 2]))
    return [sound[a:b] for a, b in zip(edges, edges[1:] + [len(sound)])]


def ffmpeg(samples, filters, rate=RATE):
    """Runs mono float samples through ffmpeg filters; gives back 44100 Hz samples and ffmpeg's log."""
    run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
                          "-af", filters, "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-"],
                         input=samples.astype("<f4").tobytes(), capture_output=True)
    log = run.stderr.decode("utf8", "replace")
    if run.returncode:
        raise RuntimeError(log)
    return np.frombuffer(run.stdout, "<f4"), log


def sing(voice, notes, each=.3, size=640):
    """A vocoder: keeps the mouth shapes of the voice but replays them as clicks at the given pitches."""
    padded = np.pad(voice, size)
    out, window, at = np.zeros(len(padded)), np.hanning(size), 0.0
    while at < len(voice) + size:
        start = int(at)
        shape = np.abs(np.fft.rfft(padded[start:start + size] * window))
        out[start:start + size] += np.fft.fftshift(np.fft.irfft(shape)) * window
        at += RATE / notes[int(at / RATE / each) % len(notes)]
    out = out[size:-size]
    out *= np.sqrt(np.mean(voice ** 2) / np.mean(out ** 2))
    hiss, _ = ffmpeg(voice, "highpass=f=4500")  # s, t and f are noise, so they come from the real voice
    return out + hiss[:len(out)]


def chirp():
    t = np.arange(int(.07 * RATE)) / RATE
    fade = np.sin(np.pi * t / t[-1])
    return np.concatenate([.35 * fade * np.sin(2 * np.pi * f * t) for f in (1320, 1980)] + [np.zeros(int(.06 * RATE))])


def trim(x, rate=RATE):
    loud = np.flatnonzero(np.abs(x) > .015 * np.abs(x).max())
    return x[max(0, loud[0] - int(.01 * rate)):loud[-1] + int(.04 * rate)]


def tighten(x):
    """Cuts the breathing before and after the words, which trim() keeps: judges by loudness over 20 ms, not by single peaks."""
    loudness = np.sqrt(np.convolve(x ** 2, np.ones(RATE // 50) / (RATE // 50), "same"))
    loud = np.flatnonzero(loudness > .1 * loudness.max())
    return x[max(0, loud[0] - int(.08 * RATE)):loud[-1] + int(.12 * RATE)]


def level(x):
    """Same loudness for every file. Measured again after limiting, because limiting makes it quieter."""
    x = x / np.abs(x).max() * .5
    gain, ceiling = 0.0, PEAK - .5
    for _ in range(6):
        y, _ = ffmpeg(x, f"volume={gain}dB,aresample=176400,alimiter=limit={10 ** (ceiling / 20)}:level=0:latency=1:release=40")
        y = y.copy()
        y[:220] *= np.linspace(0, 1, 220)  # 5 ms in, 20 ms out: no clicks
        y[-882:] *= np.linspace(1, 0, 882)
        _, log = ffmpeg(y, "ebur128=peak=true")
        loudness = float(re.findall(r"I:\s+(\S+) LUFS", log)[-1])
        peak = float(re.findall(r"Peak:\s+(\S+) dBFS", log)[-1])
        if abs(loudness - LOUDNESS) < .3 and peak <= PEAK:
            break
        gain += LOUDNESS - loudness
        ceiling -= max(0, peak - PEAK)
    return y


def speak(pack, line, models):
    """The plain voice saying `line`: (samples, rate). Loaded voices are kept in `models`."""
    p = PACKS[pack].get("live", PACKS[pack])
    model, _, speaker = p["voice"].partition("/")
    if model == "take":  # those recordings can't say anything new, so the nearest British voice does
        model, speaker = "kokoro", "bm_george"
    if model == "kokoro":
        if model not in models:
            from kokoro_onnx import Kokoro
            models[model] = Kokoro(str(TOOLS / "models/kokoro-v1.0.onnx"), str(TOOLS / "models/voices-v1.0.bin"))
        return models[model].create(line, voice=speaker, speed=1 / p["pace"], lang="en-gb")
    from piper_tts import PiperVoice, SynthesisConfig
    if model not in models:
        models[model] = PiperVoice.load(TOOLS / "models" / f"{model}.onnx")
    voice = models[model]
    rate = voice.config.sample_rate
    how = SynthesisConfig(speaker_id=voice.config.speaker_id_map[speaker] if speaker else None,
                          length_scale=p["pace"], noise_scale=p.get("noise", .4), noise_w_scale=.5)
    gap = np.zeros(int(PAUSE * rate))
    return np.concatenate([part for c in voice.synthesize(line, how) for part in (trim(c.audio_float_array, rate), gap)]), rate


def dress(p, raw, rate):
    """Turns a plain voice into the character: finished samples at 44100 Hz."""
    x, _ = ffmpeg(raw, "anull", rate)
    if "notes" in p:
        x = sing(x, p["notes"])
    x = trim(ffmpeg(x, p["fx"])[0])
    if p.get("breathy"):
        x = tighten(x)
    if p.get("chirp"):
        x = np.concatenate([chirp() * np.abs(x).max(), x])
    return level(x)


def write(file, x):
    with wave.open(str(file), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", None))
        out.writeframes((x * 32767).astype("<i2").tobytes())


def make(pack, status, raw, rate, p=None):
    p, longest = p or PACKS[pack], LONGEST.get(status, 3)
    x = dress(p, raw, rate)
    if "tails" in p and len(x) / RATE > longest:  # a take can't be asked to talk faster, so hurry it up after
        x = dress({**p, "fx": f"{p['fx']},atempo={min(len(x) / RATE / longest * 1.03, 1.5):.3f}"}, raw, rate)
    write(OUT / pack / f"{status}.wav", x)
    seconds = len(x) / RATE
    return f"{pack}/{status} is {seconds:.2f}s, too long" if seconds > longest else None


def read(file):
    """A wav as float samples, and its rate."""
    with wave.open(str(file)) as f:
        return np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32768, f.getframerate()


def live():
    """For the helper: each line in is {pack, status, task, tail, gain, file}. Writes the file and answers "ok" (the whole
    sentence), "after" (only the name, to follow the pack's sound), "no voice" or the error."""
    models, used = {}, None
    for line in sys.stdin:
        try:
            job = json.loads(line)
            pack = job["pack"]
            if pack not in PACKS:
                print("no voice", flush=True)
                continue
            if used != (used := pack):
                models.clear()  # one voice in memory at a time
            whole = not job["tail"] and not PACKS[pack]["voice"].startswith("take/")
            text = sentence(job["task"], job["status"], pack) if whole else job["task"].rstrip(" .,:;!?") + ("," if job["tail"] else "")
            x = dress(PACKS[pack].get("live", PACKS[pack]), *speak(pack, text, models))
            if job["tail"]:
                x = np.concatenate([x, np.zeros(int(.05 * RATE)), read(job["tail"])[0]])
            write(job["file"], x * job["gain"])
            print("ok" if whole or job["tail"] else "after", flush=True)
        except Exception as error:
            print(f"{type(error).__name__}: {error}".replace("\n", " "), flush=True)


def main(ids):
    if unknown := set(ids) - set(PACKS):
        sys.exit(f"No such pack: {', '.join(unknown)}")
    for id, p in PACKS.items():
        assert sorted(p["lines"]) == sorted(STATUSES) and len(set(p["lines"].values())) == 15, f"{id}: needs 15 different lines"
        assert len(p["about"]) < 60, id
    models, jobs = {}, []
    with ThreadPoolExecutor(6) as pool:
        for id in ids or PACKS:
            p = PACKS[id]
            (OUT / id).mkdir(parents=True, exist_ok=True)
            (OUT / id / "pack.json").write_text(json.dumps({k: p[k] for k in ("name", "group", "about")}), "utf8")
            model, _, speaker = p["voice"].partition("/")
            if model == "take":
                names = [*p["lines"], *(f"tail_{s}" for s in p.get("tails", {}))]
                parts = cut(*read(TOOLS / "takes" / f"{speaker}.wav"), [*p["lines"].values(), *p.get("tails", {}).values()])
                for status, raw in zip(names, parts):  # a tail goes mid-sentence, so it never starts with a chirp
                    jobs.append(pool.submit(make, id, status, raw, RATE, {**p, "chirp": False} if status.startswith("tail_") else None))
                continue
            for status, line in p["lines"].items():
                jobs.append(pool.submit(make, id, status, *speak(id, line, models)))
    problems = [r for r in (job.result() for job in jobs) if r]
    print(f"{len(jobs)} files written", *problems, sep="\n")
    return bool(problems)


if __name__ == "__main__":
    sys.exit(live() if sys.argv[1:] == ["--live"] else main(sys.argv[1:]))
