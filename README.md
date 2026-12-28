# Agent Status Lights

Your lights and speakers tell you what your AI coding agents are doing. When a T3 Code thread, a Claude Code session or
a ChatGPT desktop session changes status, the lights show one colour for a moment, a sound plays, and the lights go back
to how they were. Some sound packs can also say the task by name: “Happy Island is finished”.

**Windows only.** It was built for one PC, so expect to edit a line or two for your hardware (see [Set up](#set-up)).

## What it controls

Every light is optional. A missing one is noted in `t3_light.log` and never holds up the others.

| Light | How | Notes |
|---|---|---|
| Govee LED strip | Wi-Fi (LAN API) | Turn on "LAN Control" for the strip in the Govee app. Written for a strip with 10 segments |
| Lian Li SL-Infinity fans | USB | Lighting commands only, never fan speed. Handed back to motherboard control afterwards |
| Graphics card and other RGB | [OpenRGB](https://openrgb.org) | Its SDK server must be running |

Through OpenRGB, three things are deliberately left alone:

- **Motherboard lights** (and anything on its headers): over USB they can't be read, so they can't be put back.
- **Keyboards and other devices that save every change** to their own memory, which wears it out.
- **The Lian Li hub**, which `fans.py` already drives.

OpenRGB reads a device's colours when it starts. If you change an effect in another program, restart OpenRGB, or the old
colours are what get put back.

## Statuses

When several threads change at once, the one highest in this table is shown. Colours and sounds can be changed in the app.

| Status | Default colour | Meaning |
|---|---|---|
| Input needed | pink `#ff1478` | It asked you a question |
| Needs you | white `#ffffff` | It is waiting for you to do something |
| Approval | amber `#ffaa00` | It wants permission |
| Failed | red `#ff0000` | It stopped with an error |
| Usage limit | orange `#ff3c00` | You ran out of usage |
| Plan ready | purple `#8200ff` | A plan is ready to review |
| Guest message | mint `#50ff8c` | Someone you shared a thread with wrote |
| Offline | dim red `#3c0000` | T3 Code lost its server |
| Reconnecting | dim orange `#3c1400` | T3 Code is trying to reconnect |
| Working | blue `#0000ff` | It started working |
| Connecting | light blue `#00c8ff` | It is starting up |
| Waiting | dim blue `#000032` | It is waiting for its helpers |
| Completed | green `#00ff00` | One task finished |
| Stopped | grey `#323232` | You stopped it |
| All done | green `#00ff00` | Every T3 thread is finished |

## Set up

You need Windows and Python 3.14. The helper uses only Python's standard library.

```powershell
git clone https://github.com/topzdev/agent-status-lights.git
cd agent-status-lights
python t3_light.py test     # self-check
python t3_light.py demo     # show and play every status once
pythonw t3_light.py         # run it in the background
```

### Mock mode (no lights, no speakers)

Use this to try the helper without touching hardware. It logs the colour and sound it would have used, and serves the app only at http://127.0.0.1:3350.

```powershell
$env:AGENT_STATUS_MOCK = "1"   # or pass mock / --mock
python t3_light.py test
python t3_light.py mock        # helper in the foreground
python t3_light.py mock demo   # cycle every status in the log
python t3_light.py mock open   # open the mock app
```

Real mode is unchanged: `pythonw t3_light.py` and the app at http://127.0.0.1:47619. Unset `AGENT_STATUS_MOCK` before driving real lights.

Docker runs mock mode only. It never opens USB, LAN lights, OpenRGB, speakers, or the T3 database. The settings page is published only on `127.0.0.1`:

```powershell
docker compose up --build
```

Then open http://127.0.0.1:3350. Stop with `docker compose down`.

To start it with Windows, press <kbd>Win</kbd>+<kbd>R</kbd>, open `shell:startup` and add a shortcut to
`pythonw.exe` with the full path of `t3_light.py` as its argument.

### Your lights

- **Govee strip:** put your strip's device id in `STRIP` near the top of `t3_light.py`. With "LAN Control" on, save this
  as `find.py` and run it to print every Govee device and its id. It asks on each network adapter, because Windows may
  prefer a virtual one (WSL, Hyper-V) that the strip is not on.

  ```python
  import socket

  for me in socket.gethostbyname_ex(socket.gethostname())[2]:
      sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
      sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
      sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(me))
      sock.bind((me, 4002))
      sock.settimeout(2)
      sock.sendto(b'{"msg":{"cmd":"scan","data":{"account_topic":"reserve"}}}', ("239.255.255.250", 4001))
      try:
          while True:
              print(sock.recv(4096).decode())
      except TimeoutError:
          sock.close()
  ```

- **Lian Li fans:** `fans.py` is written for the SL-Infinity hub (`vid_0cf2&pid_a102`). Run `python fans.py` to check it.
- **OpenRGB:** start it with its SDK server (`OpenRGB.exe --server`) on the default port 6742. Run `python openrgb.py`
  to list what will be used and flash it blue.

### Your agents

**T3 Code** needs no setup. Its local database is read, never written.

**Claude Code:** add this to `~/.claude/settings.json`, with your own paths, under each of `UserPromptSubmit`,
`PermissionRequest`, `Stop`, `StopFailure` and `Interrupt`:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:\\Python314\\pythonw.exe",
            "args": ["C:\\path\\to\\agent-status-lights\\t3_light.py", "hook"],
            "timeout": 10,
            "async": true
          }
        ]
      }
    ]
  }
}
```

**ChatGPT desktop:** add this to `~/.codex/hooks.json` under each of `UserPromptSubmit`, `PermissionRequest`,
`PreToolUse` (with `"matcher": "^request_user_input"`), `Stop` and `Interrupt`, then approve the hooks in ChatGPT under
Settings > Hooks.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:\\Python314\\pythonw.exe C:\\path\\to\\agent-status-lights\\t3_light.py hook chatgpt",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

## The app

```powershell
pythonw t3_light.py open
```

It sets the colours, sounds, blink or steady, how long a colour stays, quiet hours, and which lights and agents are on.
It is a page served only to this PC, at http://127.0.0.1:47619 (or http://127.0.0.1:3350 in mock mode). Your choices are kept in `config.json`, which is not in git.

## Sounds and voices

A sound pack is a folder in `packs/` with a `pack.json` and a `.wav` for each status, named after the keys in
`STATUSES` in `settings.py` (`input.wav`, `all_done.wav` and so on). A missing file is silent. To add your own, make a new
folder with a `pack.json` like this:

```json
{"name": "My pack", "group": "Sounds", "about": "One short line shown in the app"}
```

Packs in the group `Sounds` never speak; packs in any other group can say task names.

The packs that come with the project work as they are. To **say task names** or rebuild voices you also need
[ffmpeg](https://ffmpeg.org) and a `voice/` folder of tools and models (several GB). The top of `make_voices.py` says how
to build it, and the top of `design_voices.py` covers the invented voices.

## How it works

| File | What it does |
|---|---|
| `t3_light.py` | Watches the apps, works out the status, drives the lights |
| `settings.py` | Settings, sounds, spoken task names and the app's small web server |
| `app.html` | The app |
| `fans.py`, `openrgb.py` | The Lian Li and OpenRGB lights |
| `packs/` | The sound packs; `tail_` files are spoken after a task's name |
| `make_voices.py`, `design_voices.py` | Make the spoken packs |
| `make_sounds.py`, `make_droid_chimes.py`, `make_chimes.py` | Make the packs without words |

Nothing is sent to the internet. The helper talks to your own network (the strip) and your own PC.

## Troubleshooting

- **Nothing happens:** read `t3_light.log`, and check the app's recent list to see whether the status arrived.
- **`already running`:** another copy holds port 47619. That copy is the one driving the lights.
- **The strip is not found:** check "LAN Control" and that the PC and strip are on the same network.
- **T3 statuses stop after a T3 Code update:** the helper reads T3's private database tables, which can be renamed.

## Contributing

Issues and pull requests are welcome, especially support for other lights. Please run `python t3_light.py test` before
sending a change.

## Licence and credits

The **code** is under the [MIT licence](LICENSE).

**The sound packs are not covered by it.** No film audio was used and no actor was copied: the sounds were synthesised,
and the voices come from [Piper](https://huggingface.co/rhasspy/piper-voices),
[Kokoro](https://github.com/thewh1teagle/kokoro-onnx) and Qwen3-TTS. Each Piper voice has its own licence, listed on its
model card. The Ultron, Baymax, GLaDOS, Optimus Prime and RoboCop packs read task names with Piper voices whose licences
are **non-commercial**, so check the voice you use before reusing a pack.

Character and product names used for the packs are trademarks of their owners. This is a fan project, not affiliated with
or endorsed by them, or by Govee, Lian Li, OpenRGB, T3, Anthropic or OpenAI.
