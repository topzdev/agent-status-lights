# Agent Status Lights

Your lights and speakers tell you what your AI coding agents are doing. When a T3 Code thread, a Claude Code session or
a ChatGPT desktop session changes status, the lights show one colour for a moment, a sound plays, and the lights go back to how they were.
The spoken packs can also say the task by name: “Happy Island is finished”.

Windows only. Made for one PC, so some hardware details are written in the code (see [Set up](#set-up)).

## What it controls

| | How | Notes |
|---|---|---|
| Govee LED strip | Wi-Fi | "LAN Control" must be on in the Govee app |
| Lian Li fans | USB | Goes back to motherboard control afterwards |
| Graphics card and other RGB | [OpenRGB](https://openrgb.org) | Its SDK server must be running. Skips the motherboard (its lights can't be put back), any keyboard that saves every change to its memory, and the Lian Li hub |

## Statuses

Input needed, Needs you, Approval, Failed, Usage limit, Plan ready, Guest message, Offline, Reconnecting, Working, Connecting,
Waiting, Completed, Stopped and All done. Each has its own colour and sound, set in the app.

## Use it

    pythonw t3_light.py         start it (a startup shortcut does this)
    pythonw t3_light.py open    open the Agent Status Lights app: colours, sounds, behaviour
    python  t3_light.py demo    show and play every status once
    python  t3_light.py test    self-check

The app is a page served only to this PC, at http://127.0.0.1:47619. Your choices are kept in `config.json`, which is not in git.

## Set up

1. Install Python 3.14. The helper itself needs nothing else.
2. Put your strip's device id in `STRIP` in `t3_light.py`. `fans.py` is written for one Lian Li hub.
3. Make a shortcut to `pythonw.exe t3_light.py` in the Windows Startup folder.
4. **T3 Code** needs no setup: its local database is read, never written.
5. **Claude Code**: in `~/.claude/settings.json`, run `t3_light.py hook claude` on UserPromptSubmit, PermissionRequest, Stop, StopFailure and Interrupt.
6. **ChatGPT**: in `~/.codex/hooks.json`, run `t3_light.py hook chatgpt` on UserPromptSubmit, PermissionRequest, PreToolUse
   (matcher `^request_user_input`), Stop and Interrupt. Then approve them in ChatGPT under Settings > Hooks.

To say task names or change the voices you also need the `voice/` folder and ffmpeg. The top of `make_voices.py` says how to build it,
and the top of `design_voices.py` covers the invented voices. Without it, everything else still works.

## Files

| File | What it does |
|---|---|
| `t3_light.py` | Watches the apps, works out the status, drives the lights |
| `settings.py` | Settings, sounds, spoken task names and the app's small web server |
| `app.html` | The Agent Status Lights app |
| `fans.py`, `openrgb.py` | The Lian Li and OpenRGB lights |
| `packs/` | The sound packs: a `.wav` for each status and a `pack.json` each; `tail_` files follow a task's name |
| `make_voices.py`, `design_voices.py` | Make the spoken packs |
| `make_sounds.py`, `make_droid_chimes.py`, `make_chimes.py` | Make the packs without words |

## Voices

The JARVIS packs share one line in the app, with a list to choose the voice (Daniel unless you pick another). Every other pack
that speaks has a voice invented for its character from a written description with Qwen3-TTS VoiceDesign. Those voices can't say
new words, so a task's name is read in a Piper voice, followed by the invented voice saying what happened. The Butler, Assistant
and Valet JARVIS voices have no such recordings: they play their usual line, then the name.

Every sound was made on this PC. No film audio was used and no actor was copied. The voices come from Piper, Kokoro and Qwen3-TTS.
The Ultron, Baymax, GLaDOS, Optimus Prime and RoboCop packs read task names with Piper voices that have non-commercial licences, and the character names are
trademarks of their owners, so check both before sharing this publicly.
