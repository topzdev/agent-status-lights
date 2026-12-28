"""The choices made in the app: what they may be, where they are kept, and the small local web server behind the app."""
import json, logging, os, queue, re, shutil, subprocess, tempfile, threading, time, wave
try:
    import winsound
except ImportError:  # Linux containers have no Windows audio; mock mode never plays sound
    winsound = None
from array import array
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
FILE = HERE / "config.json"
PACKS = HERE / "packs"  # one folder per sound pack: <status>.wav files and a pack.json; a missing .wav is silent
QUIETER = Path(tempfile.gettempdir()) / "t3_light_volume"
VOICE = HERE / "voice/venv/Scripts/python.exe"  # what make_voices.py needs to speak
PORT = 47619
ADDRESS = f"127.0.0.1:{PORT}"
MOCK_PORT = 3350  # mock UI only; never share the real helper's port
MOCK = False


def mocked():
    return MOCK or os.environ.get("AGENT_STATUS_MOCK", "").strip().lower() in ("1", "true", "yes", "on")


def enable_mock():
    """Log intended lights and sounds, skip device I/O, and serve the app on 127.0.0.1:3350."""
    global MOCK, PORT, ADDRESS
    MOCK = True
    os.environ["AGENT_STATUS_MOCK"] = "1"
    PORT = MOCK_PORT
    ADDRESS = f"127.0.0.1:{PORT}"

# Most important first: when several T3 threads change at once, only the first of these is shown.
STATUSES = {
    "input": ("Input needed", "#ff1478", "It asked you a question"),
    "needs_you": ("Needs you", "#ffffff", "It is waiting for you to do something"),
    "approval": ("Approval", "#ffaa00", "It wants permission"),  # equal red and green looks lime on LEDs
    "failed": ("Failed", "#ff0000", "It stopped with an error"),
    "usage_limit": ("Usage limit", "#ff3c00", "You ran out of usage"),
    "plan_ready": ("Plan ready", "#8200ff", "A plan is ready to review"),
    "guest": ("Guest message", "#50ff8c", "Someone you shared a thread with wrote"),
    "offline": ("Offline", "#3c0000", "T3 Code lost its server"),
    "reconnecting": ("Reconnecting", "#3c1400", "T3 Code is trying to reconnect"),
    "working": ("Working", "#0000ff", "It started working"),
    "connecting": ("Connecting", "#00c8ff", "It is starting up"),
    "waiting": ("Waiting", "#000032", "It is waiting for its helpers"),
    "completed": ("Completed", "#00ff00", "One task finished"),
    "stopped": ("Stopped", "#323232", "You stopped it"),
    "all_done": ("All done", "#00ff00", "Every T3 thread is finished"),
}
# What is said after a task's name: "Happy Island is finished."
TAILS = {
    "input": "needs your input",
    "needs_you": "needs your attention",
    "approval": "needs your approval",
    "failed": "has failed",
    "usage_limit": "has hit the usage limit",
    "plan_ready": "has a plan ready",
    "guest": "has a message from a guest",
    "offline": "is offline",
    "reconnecting": "is reconnecting",
    "working": "is working",
    "connecting": "is connecting",
    "waiting": "is waiting",
    "completed": "is finished",
    "stopped": "has been stopped",
    "all_done": "is finished, and so is everything else",
}
CALLS = {"jarvis": ", sir", "friday": ", boss"}  # what some characters call you
DEFAULT = {
    "paused": False,
    "volume": 100,
    "hold": 2.0,        # seconds a colour stays on
    "style": "steady",  # or "blink"
    "say_task": True,   # after the sound, in the packs that speak
    "quiet": {"on": False, "from": "22:00", "to": "08:00"},  # no sounds, lights still work
    "lights": {"strip": True, "fans": True, "openrgb": True},
    "apps": {app: {"on": True, "pack": "droid"} for app in ("t3", "claude", "chatgpt")},
    "statuses": {name: {"color": color, "light": True, "sound": True} for name, (_, color, _) in STATUSES.items()},
}
current = DEFAULT
saving = threading.Lock()
recent = deque(maxlen=20)  # {"time", "app", "status"}, newest first
health = {}                # light: "ok" or what went wrong; missing until first used


def packs():
    found = {}
    for file in sorted(PACKS.glob("*/pack.json")):
        try:
            about = json.loads(file.read_text(encoding="utf8"))
            pack = found[file.parent.name] = {key: str(about[key]) for key in ("name", "group", "about")}
            kind, _, voice = file.parent.name.partition("_")
            if kind == "jarvis":  # the app shows these as one line with a list of voices
                pack.update(family="JARVIS", voice=voice.title() or "Original")
        except (OSError, ValueError, KeyError, TypeError) as error:
            logging.warning("sound pack %s skipped: %s", file.parent.name, error)
    return found


def fill(given, default, where="settings"):
    """`given` with anything missing taken from `default`; ValueError if something has no place there."""
    if isinstance(default, dict):
        if not isinstance(given, dict) or given.keys() - default.keys():
            raise ValueError(f"{where} is not what was expected")
        return {key: fill(given[key], value, key) if key in given else value for key, value in default.items()}
    number = isinstance(default, (int, float)) and not isinstance(default, bool)
    if not (type(given) in (int, float) if number else type(given) is type(default)):
        raise ValueError(f"{where} has the wrong type")
    return given


def check(given):
    new = fill(given, DEFAULT)
    known = packs()
    for app, choice in new["apps"].items():  # a pack may have been deleted since it was chosen
        if choice["pack"] not in known:
            new["apps"][app] = {**choice, "pack": DEFAULT["apps"][app]["pack"]}
    rules = [
        (0 <= new["volume"] <= 100, "volume must be 0 to 100"),
        (.5 <= new["hold"] <= 30, "hold must be 0.5 to 30 seconds"),
        (new["style"] in ("steady", "blink"), "style must be steady or blink"),
        (all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", new["quiet"][k]) for k in ("from", "to")), "quiet hours must look like 22:00"),
        (all(re.fullmatch(r"#[0-9a-fA-F]{6}", s["color"]) for s in new["statuses"].values()), "colours must look like #ff8800"),
    ]
    for fine, problem in rules:
        if not fine:
            raise ValueError(problem)
    return new


def load():
    global current
    try:
        current = check(json.loads(FILE.read_text(encoding="utf8")))
    except FileNotFoundError:
        pass
    except ValueError as error:
        FILE.replace(FILE.with_suffix(".bad.json"))
        logging.warning("config.json was not usable (%s), kept as config.bad.json; using the defaults", error)


def save(given):
    global current
    new = check(given)
    with saving:
        draft = FILE.with_suffix(".new")
        draft.write_text(json.dumps(new, indent=2), encoding="utf8")
        draft.replace(FILE)
        if new["volume"] != current["volume"]:
            shutil.rmtree(QUIETER, ignore_errors=True)
        current = new


def quiet(now):
    """Whether "HH:MM" falls in the quiet hours, which may run past midnight."""
    q = current["quiet"]
    if not q["on"]:
        return False
    if q["from"] <= q["to"]:
        return q["from"] <= now < q["to"]
    return now >= q["from"] or now < q["to"]


def tail(status, pack):
    return TAILS[status] + CALLS.get(pack.split("_")[0], "")


def sentence(name, status, pack):
    return f"{name.rstrip(' .,:;!?')} {tail(status, pack)}."


def ring(sound):
    if mocked():
        logging.info("mock sound: %s", Path(sound).name)
        return
    winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)


def seconds(sound):
    with wave.open(str(sound)) as src:
        return src.getnframes() / src.getframerate()


def play(pack, status, task=""):
    global newest, pending
    sound, volume = PACKS / pack / f"{status}.wav", current["volume"]
    if mocked():
        logging.info("mock play: pack=%s status=%s task=%s file=%s", pack, status, task or "", sound.name)
        return
    if not volume or not sound.exists():
        return
    if volume < 100:  # Windows has no volume for these, so play a quieter copy
        copy = QUIETER / f"{pack}-{status}-{volume}.wav"
        if not copy.exists() or copy.stat().st_mtime < sound.stat().st_mtime:
            QUIETER.mkdir(exist_ok=True)
            with wave.open(str(sound)) as src, wave.open(str(copy), "wb") as out:
                out.setparams(src.getparams())
                gain = (volume / 100) ** 2  # sounds more even than a straight line
                out.writeframes(array("h", (int(x * gain) for x in array("h", src.readframes(src.getnframes())))).tobytes())
        sound = copy
    waiting, order = pending, list(STATUSES)
    if waiting and not waiting[1].locked() and order.index(waiting[0]) < order.index(status):
        return  # something more important is still being put into words, and must not be lost to this
    newest, pending = object(), None
    turn = newest
    about = packs().get(pack, {})
    if (task := speakable(task)) and about.get("group") != "Sounds" and VOICE.exists():
        claim = threading.Lock()  # whoever takes it first, the voice or the timer, is the one that plays

        def plain():
            if turn is newest and claim.acquire(blocking=False):
                ring(sound)

        late = threading.Timer(PATIENCE, plain)  # started here, so a slow sentence ahead in the queue counts too
        late.start()
        pending = status, claim
        to_say.put((turn, pack, status, task, sound, claim, plain, late))  # the voice says it all, so the sound waits
    else:
        ring(sound)


pending = None           # (status, claim) of the latest announcement that waits for the voice
newest = None            # marks the latest sound, so a task name never talks over a newer one
to_say = queue.Queue()
PATIENCE = 6             # seconds to wait for the voice before playing the plain sound instead


def speakable(task):
    """A task's title as it should be read out; "" if it has no real one yet."""
    task = re.sub(r"https?://\S+", "a link", task)
    task = " ".join(re.sub(r"[^\w\s.,:;!?'’&%+-]|_", " ", task).split())
    if len(task) > 80:
        task = task[:80].rsplit(" ", 1)[0]
    return "" if task.lower() in ("new thread", "new chat", "untitled") or not re.search(r"\w", task) else task


def say_tasks():
    """Says "<task> is <status>" in the pack's voice; the plain sound plays instead if the voice can't."""
    voice, count, failing = None, 0, False

    while True:
        turn, pack, status, task, sound, claim, plain, late = to_say.get()
        if turn is not newest or claim.locked():  # old news, or the plain sound has already played
            late.cancel()
            continue
        count += 1
        file = Path(tempfile.gettempdir()) / f"t3_light_task{count % 2}.wav"  # Windows may still hold the last one
        hung = None
        try:
            if voice is None or voice.poll() is not None:
                voice = subprocess.Popen([VOICE, "-B", HERE / "make_voices.py", "--live"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            ending = PACKS / pack / f"tail_{status}.wav"  # a recorded "is finished" to put after the name
            job = {"pack": pack, "status": status, "task": task, "tail": str(ending) if ending.exists() else "",
                   "gain": (current["volume"] / 100) ** 2, "file": str(file)}
            voice.stdin.write(json.dumps(job) + "\n")
            voice.stdin.flush()
            hung = threading.Timer(30, voice.kill)  # a stuck voice would hold up every later one
            hung.start()
            answer = voice.stdout.readline().strip()
            hung.cancel()
            if answer not in ("ok", "after", "no voice"):
                raise RuntimeError(answer or "the voice program stopped")
            late.cancel()
            failing = False
            if turn is not newest or not claim.acquire(blocking=False):
                continue
            if answer == "ok":
                ring(file)
            else:  # "after": only the name could be made, so it follows the sound
                ring(sound)
                if answer == "after":
                    time.sleep(seconds(sound) + .15)
                    if turn is newest:
                        ring(file)
        except Exception as error:
            late.cancel()
            if hung:
                hung.cancel()
            plain()
            if not failing:
                logging.warning("task name: %s: %s", type(error).__name__, error)
            failing = True


def rgb(color):
    return tuple(bytes.fromhex(color[1:]))


def frames(status):
    color, hold = rgb(current["statuses"][status]["color"]), current["hold"]
    if current["style"] == "blink":
        return [(color, .4), ((0, 0, 0), .3)] * max(1, round(hold / .7))
    return [(color, hold)]


def announce(app, status, flash, task=""):
    logging.info("%s: %s", app, status)
    recent.appendleft({"time": time.time(), "app": app, "status": status})
    chosen, how = current["apps"][app], current["statuses"][status]
    if current["paused"] or not chosen["on"]:
        return
    if how["sound"] and not quiet(datetime.now().strftime("%H:%M")):
        play(chosen["pack"], status, task if current["say_task"] else "")
    if how["light"]:
        flash(status)


def serve(flash):
    """Starts the app's server. OSError if another copy is already running."""
    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # there is no console to print to

        def reply(self, code, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def ours(self):
            """False for requests a website in the browser could be making."""
            return self.headers["Host"] == ADDRESS and self.headers.get("Origin", f"http://{ADDRESS}") == f"http://{ADDRESS}"

        def do_GET(self):
            if not self.ours():
                self.reply(403, {"error": "not allowed"})
            elif self.path == "/":
                self.reply(200, (HERE / "app.html").read_bytes(), "text/html")
            elif self.path == "/api/state":
                self.reply(200, {"config": current, "defaults": DEFAULT, "packs": packs(), "health": health, "recent": list(recent), "page": (HERE / "app.html").stat().st_mtime,
                                 "statuses": {k: {"label": label, "about": about} for k, (label, _, about) in STATUSES.items()}})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self):
            if not self.ours() or self.headers["Content-Type"] != "application/json":
                return self.reply(403, {"error": "not allowed"})
            try:
                body = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 65536)))
                if self.path == "/api/config":
                    save(body)
                elif self.path == "/api/test":  # works while paused or in quiet hours: you asked for it
                    if body["status"] not in STATUSES or body["pack"] not in packs():
                        raise ValueError("no such status or sound pack")
                    if body.get("sound", True):
                        play(body["pack"], body["status"], str(body.get("task", "")))
                    if body.get("light", True):
                        flash(body["status"])
                else:
                    return self.reply(404, {"error": "not found"})
                self.reply(200, {"config": current})
            except (ValueError, KeyError, TypeError) as error:
                self.reply(400, {"error": str(error)})

    class Server(ThreadingHTTPServer):
        allow_reuse_address = False  # on Windows it would let a second copy start
        daemon_threads = True

    bind_host = os.environ.get("AGENT_STATUS_BIND", "127.0.0.1")
    server = Server((bind_host, PORT), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not mocked():
        threading.Thread(target=say_tasks, daemon=True).start()
    return server


def test():
    global current
    kept = current
    assert check({}) == DEFAULT and check(DEFAULT) == DEFAULT
    assert check({"apps": {"t3": {"on": False, "pack": "../x"}}})["apps"]["t3"] == {"on": False, "pack": "droid"}
    for bad in ({"nope": 1}, {"volume": 101}, {"volume": True}, {"volume": "9"}, {"hold": 0}, {"paused": 1}, {"apps": {"t3": {"pack": 1}}},
                {"statuses": {"input": {"color": "red"}}}, {"quiet": {"from": "25:00"}}, {"style": "x"}, [], {"lights": None}):
        try:
            check(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    current = check({"quiet": {"on": True}, "style": "blink", "statuses": {"input": {"color": "#010203"}}})
    assert [quiet(t) for t in ("21:59", "22:00", "00:00", "07:59", "08:00")] == [False, True, True, True, False]
    assert frames("input")[:2] == [((1, 2, 3), .4), ((0, 0, 0), .3)] and len(frames("input")) == 6
    current = check({"quiet": {"on": True, "from": "09:00", "to": "17:00"}})
    assert [quiet(t) for t in ("08:59", "09:00", "17:00")] == [False, True, False]
    current = kept
    assert list(TAILS) == list(STATUSES)
    for status, want in zip(STATUSES, (
            "needs your input", "needs your attention", "needs your approval", "has failed", "has hit the usage limit",
            "has a plan ready", "has a message from a guest", "is offline", "is reconnecting", "is working", "is connecting",
            "is waiting", "is finished", "has been stopped", "is finished, and so is everything else")):
        assert sentence("Happy Island", status, "hal") == f"Happy Island {want}."
        assert sentence("Happy Island!", status, "jarvis_daniel") == f"Happy Island {want}, sir."
    assert sentence("A", "completed", "friday") == "A is finished, boss."
    found = packs()
    assert {i: p["voice"] for i, p in found.items() if p.get("family") == "JARVIS"} == {
        f"jarvis_{v}".rstrip("_"): v.title() or "Original"
        for v in ("", "assistant", "butler", "daniel", "fable", "george", "lewis", "valet")}
    assert "voice" not in found["droid"] and check({"apps": {"t3": {"pack": "jarvis_george"}}})["apps"]["t3"]["pack"] == "jarvis_george"
    for title, want in (("Fix `login_page` in **src/app.ts**", "Fix login page in src app.ts"), ("See https://a.b/c?d now", "See a link now"),
                        ("New thread", ""), ("***", ""), ("", ""), ("Step 1: bag, shop & 50%", "Step 1: bag, shop & 50%"),
                        ("word " * 40, ("word " * 16).strip())):
        assert speakable(title) == want, (title, speakable(title))
    return [f"{pack}/{name}" for pack in packs() for name in STATUSES if not (PACKS / pack / f"{name}.wav").exists()]
