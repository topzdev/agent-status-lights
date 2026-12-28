"""When a T3 Code thread or a Claude Code or ChatGPT session changes status, shows its colour for a moment and plays its sound, then puts
the lights back as they were. Lights: the Govee strip (Wi-Fi), the Lian Li fans (USB) and anything OpenRGB controls.
T3 Code is watched through its database. Claude Code and ChatGPT report
through hooks, in ~/.claude/settings.json and ~/.codex/hooks.json.

t3_light.py          run forever
t3_light.py hook APP what those hooks call: passes the status to the copy running forever
t3_light.py open     open the app where colours, sounds and behaviour are set
t3_light.py demo     show and play every status once
t3_light.py test     self-check of the status rules
t3_light.py mock     run in mock mode: log lights and sounds, no device I/O, app on 127.0.0.1:3350
"""
import base64, json, logging, os, queue, select, socket, sqlite3, subprocess, sys, tempfile, threading, time, urllib.request, webbrowser
from contextlib import closing
from datetime import datetime, timezone
from functools import reduce
from operator import xor
from pathlib import Path

import fans
import openrgb
import settings
from settings import STATUSES

HERE = Path(__file__).parent
T3 = Path.home() / ".t3/userdata"
DB = T3 / "statev2.sqlite"
STRIP = "E2:F0:D4:AD:FC:A4:A6:39"

ENDED = ("completed", "stopped")
UNFINISHED = ("input", "needs_you", "approval", "working", "connecting", "waiting")

# The rules below copy T3's sidebar.
# shortcut: reads T3's private tables, revisit if a T3 update renames them (see t3_light.log).
P = "orchestration_v2_projection_"
THREADS = f"""
SELECT thread_id, json_extract(payload_json, '$.lastVisitedAt'), json_extract(payload_json, '$.interactionMode'),
  json_extract(payload_json, '$.activeProviderThreadId'),
  EXISTS (SELECT 1 FROM json_each(payload_json, '$.guestShare.messages') WHERE json_extract(value, '$.status') = 'pending')
FROM {P}threads
WHERE deleted_at IS NULL AND archived_at IS NULL
  AND json_extract(payload_json, '$.lineage.relationshipToParent') IS NOT 'subagent'
  AND ((json_extract(payload_json, '$.settledAt') IS NULL
        AND COALESCE(json_extract(payload_json, '$.snoozedUntil'), '') < :now)
    OR thread_id IN (SELECT value FROM json_each(:watched))
    OR thread_id IN (SELECT thread_id FROM {P}runs WHERE status IN ('queued', 'preparing', 'starting', 'running', 'waiting')))
"""
# A subagent's question belongs to the thread that started it.
REQUESTS = f"""
SELECT COALESCE(json_extract(t.payload_json, '$.lineage.rootThreadId'), t.thread_id), r.kind
FROM {P}runtime_requests r JOIN {P}threads t USING (thread_id) WHERE r.status = 'pending' AND r.kind <> 'auth_refresh'
"""
ACTIVE_RUNS = f"""
SELECT run_id, status FROM {P}runs
WHERE thread_id = ? AND status IN ('queued', 'preparing', 'starting', 'running', 'waiting')
  AND json_extract(payload_json, '$.queueHeld') IS NOT 1
"""
LAST_RUN = f"""
SELECT run_id, status, COALESCE(completed_at, requested_at) FROM {P}runs
WHERE thread_id = ? AND status <> 'rolled_back' ORDER BY ordinal DESC LIMIT 1
"""
OPEN_TOOLS = f"""
SELECT COALESCE(json_extract(payload_json, '$.toolName'), ''), json_extract(payload_json, '$.input.mode') FROM {P}turn_items
WHERE thread_id = ? AND run_id = ? AND type IN ('command_execution', 'dynamic_tool', 'subagent')
  AND status NOT IN ('completed', 'interrupted', 'failed', 'cancelled')
"""
# Tasks sent to another computer are skipped: this PC may never hear that they finished.
SUBAGENTS = f"""
SELECT 1 FROM {P}subagents
WHERE thread_id = ? AND status = 'running' AND json_extract(payload_json, '$.driver') IS NOT 'remote' LIMIT 1
"""
BACKGROUND = f"""
SELECT json_extract(value, '$.kind'), json_extract(value, '$.awaited'), json_extract(value, '$.needsUserAction')
FROM {P}provider_threads, json_each(payload_json, '$.pendingBackgroundTasks') WHERE provider_thread_id = ?
"""
FAILURE = f"""
SELECT json_extract(payload_json, '$.failure.class') FROM {P}turn_items
WHERE run_id = ? AND type = 'error' ORDER BY ordinal DESC LIMIT 1
"""
PLAN = f"SELECT 1 FROM {P}plans WHERE thread_id = ? AND kind = 'proposed_plan' AND status = 'active' LIMIT 1"


def thread_state(db, requests, thread, seen, mode, provider_thread, guests):
    """The thread's (status, latest run id)."""
    def rows(sql, *args):
        return db.execute(sql, args).fetchall()

    active = rows(ACTIVE_RUNS, thread)
    run, status, ended = (rows(LAST_RUN, thread) or [(None, None, None)])[0]
    tasks = rows(BACKGROUND, provider_thread)
    asked = requests.get(thread, set())
    if "user_input" in asked:
        return "input", run
    if any(needs_user for _, _, needs_user in tasks):
        return "needs_you", run
    if asked:
        return "approval", run
    if guests:
        return "guest", run
    running = [r for r, s in active if s in ("running", "waiting")]
    if running:
        tools = rows(OPEN_TOOLS, thread, running[0])
        only_waits = tools and all(name.endswith("t3_thread_wait") or (name.endswith("delegate_task") and how == "wait")
                                   for name, how in tools)
        return "waiting" if only_waits else "working", run
    if active:
        return "connecting", run
    if status == "failed":
        if seen and ended <= seen:
            return "idle", run
        return "usage_limit" if rows(FAILURE, run) == [("usage_limit",)] else "failed", run
    # Dev servers and other plain commands don't hold a thread open, the same as in T3.
    if rows(SUBAGENTS, thread) or any(awaited or kind in ("subagent", "background_task") for kind, awaited, _ in tasks):
        return "waiting", run
    if mode == "plan" and rows(PLAN, thread):
        return "plan_ready", run
    return {"completed": "completed", "interrupted": "stopped", "cancelled": "stopped"}.get(status, "idle"), run


def snapshot(db, before):
    requests = {}
    for thread, kind in db.execute(REQUESTS).fetchall():
        requests.setdefault(thread, set()).add(kind)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    watched = json.dumps([thread for thread, (state, _) in before.items() if state in UNFINISHED])
    return {row[0]: thread_state(db, requests, *row)
            for row in db.execute(THREADS, {"now": now, "watched": watched}).fetchall()}


def react(before, after):
    """The one status to announce for what just changed and the thread it is about, or (None, None)."""
    events = {}
    for thread, (state, run) in after.items():
        old, old_run = before.get(thread, (None, None))
        if state in ENDED:
            if old in UNFINISHED or (old is not None and old_run != run):
                events[state] = thread
        elif state != "idle" and (state != old or (state in ("failed", "usage_limit") and old_run != run)):
            events[state] = thread
    if "completed" in events and all(state in (*ENDED, "idle") for state, _ in after.values()):
        return "all_done", events["completed"]
    return next(((s, events[s]) for s in STATUSES if s in events), (None, None))


def read_t3(before):
    # Opened per read, so no lingering transaction can stop T3 checkpointing its database.
    with closing(sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True, timeout=5)) as db:
        return snapshot(db, before)


def t3_title(thread):
    with closing(sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True, timeout=5)) as db:
        return (db.execute(f"SELECT title FROM {P}threads WHERE thread_id = ?", (thread,)).fetchone() or ("",))[0]


def server_up():
    try:
        port = json.loads((T3 / "server-runtime.json").read_text())["port"]
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except (OSError, ValueError):  # not running, or the file is mid-write
        return False


def app_running():
    found = subprocess.run(["tasklist", "/fi", "imagename eq T3 Code*", "/nh"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return b"T3 Code" in found


def send(sock, address, cmd, data):
    if settings.mocked():
        logging.info("mock strip: skip UDP %s to %s", cmd, address)
        return
    sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), address)


def ask(sock, address, cmd, data, accept):
    for _ in range(3):  # UDP can drop a packet
        send(sock, address, cmd, data)
        deadline = time.monotonic() + 1
        while (left := deadline - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                msg = json.loads(sock.recv(4096))["msg"]
            except TimeoutError:
                break
            if msg["cmd"] == cmd and accept(msg["data"]):
                return msg["data"]
    raise RuntimeError(f"no {cmd} reply: strip off, or this PC is on a different network")


def find_strip():
    """(a socket that reaches the strip, the strip's IP). Asks on every network adapter, because Windows
    may prefer a virtual one (WSL, Hyper-V) that the strip is not on."""
    if settings.mocked():
        raise RuntimeError("mock: strip not scanned")
    socks, found = [], None
    try:
        for me in socket.gethostbyname_ex(socket.gethostname())[2]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            socks.append(sock)
            # Govee Desktop holds 0.0.0.0:4002; binding our own address beside it gets us the replies.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(me))
            sock.bind((me, 4002))
        for _ in range(3):  # UDP can drop a packet
            for sock in socks:
                send(sock, ("239.255.255.250", 4001), "scan", {"account_topic": "reserve"})
            deadline = time.monotonic() + 1
            while (left := deadline - time.monotonic()) > 0:
                for sock in select.select(socks, [], [], left)[0]:
                    msg = json.loads(sock.recv(4096))["msg"]
                    if msg["cmd"] == "scan" and msg["data"]["device"] == STRIP:
                        found = sock
                        return sock, msg["data"]["ip"]
        raise RuntimeError("no scan reply: strip off, or this PC is on a different network")
    finally:
        for sock in socks:
            if sock is not found:
                sock.close()


def flash_strip(frames):
    if settings.mocked():
        logging.info("mock strip: %s", frames)
        return
    sock, ip = find_strip()
    with sock:
        if not ask(sock, (ip, 4003), "devStatus", {}, lambda d: True)["onOff"]:
            raise RuntimeError("the strip is switched off")  # and it stays off

        # The strip's temporary overlay mode: leaving it brings back the colour or scene underneath.
        def overlay(*body):
            packet = bytes([0xBB, 0, len(body) - 1, *body])
            send(sock, (ip, 4003), "razer", {"pt": base64.b64encode(packet + bytes([reduce(xor, packet)])).decode()})
        try:
            for rgb, seconds in frames:
                for _ in range(2):  # UDP can drop one
                    overlay(0xB1, 1)
                    overlay(0xB0, 0, 10, *rgb * 10)  # 10 segments
                time.sleep(seconds)
        finally:
            for _ in range(3):
                overlay(0xB1, 0)
                time.sleep(0.05)


def flash_fans(frames):
    if settings.mocked():
        logging.info("mock fans: %s", frames)
        return
    try:
        fans.follow_motherboard(False)
        for rgb, seconds in frames:
            fans.set_fans(rgb)
            time.sleep(max(0, seconds - .1))  # sending takes about .1
    finally:
        fans.follow_motherboard(True)  # back to Armoury Crate


LIGHTS = {"strip": flash_strip, "fans": flash_fans, "openrgb": openrgb.flash}


def drive(name, flash, jobs):
    """Runs one light on its own thread, so a missing one never holds up the others."""
    failing = False
    while True:
        frames = jobs.get()
        while not jobs.empty():
            frames = jobs.get()  # fell behind: only the newest is worth showing
        try:
            flash(frames)
            if failing:
                logging.info("%s: working again", name)
            failing = False
            settings.health[name] = "ok"
        except Exception as error:
            settings.health[name] = str(error)
            if not failing:
                logging.warning("%s: %s: %s", name, type(error).__name__, error)
            failing = True


def mock_flash(name):
    def flash(frames):
        logging.info("mock %s: %s", name, frames)
        settings.health[name] = "ok"
    return flash


def start_lights():
    if settings.mocked():
        flashes = {name: mock_flash(name) for name in LIGHTS}
        return lambda status: [flashes[name](settings.frames(status)) for name in flashes if settings.current["lights"][name]]
    queues = {}
    for name, flash in LIGHTS.items():
        queues[name] = queue.Queue()
        threading.Thread(target=drive, args=(name, flash, queues[name]), daemon=True).start()
    return lambda status: [jobs.put(settings.frames(status)) for name, jobs in queues.items() if settings.current["lights"][name]]


def hook_status(event):
    """The status for what a Claude Code or ChatGPT hook was told, or None."""
    name = event.get("hook_event_name")
    if name == "PermissionRequest":
        return {"AskUserQuestion": "input", "ExitPlanMode": "plan_ready"}.get(event.get("tool_name"), "approval")
    if name == "PreToolUse":
        return "input" if event.get("tool_name", "").startswith("request_user_input") else None  # ChatGPT's questions
    if name == "Stop":
        agents = any(task.get("type") in ("subagent", "workflow", "teammate") for task in event.get("background_tasks") or [])
        return "waiting" if agents else "completed"
    if name == "StopFailure":
        return "usage_limit" if event.get("error") == "rate_limit" else "failed"
    return {"UserPromptSubmit": "working", "Interrupt": "stopped"}.get(name)


def session_title(app, event):
    """What Claude Code or ChatGPT calls this session, or "" if it has no name yet."""
    try:
        if app == "chatgpt":
            for line in reversed((Path.home() / ".codex/session_index.jsonl").read_text(encoding="utf8").splitlines()):
                if event["session_id"] in line:
                    return json.loads(line)["thread_name"]
            return ""
        lines = Path(event["transcript_path"]).read_bytes()
        for kind, key in (("custom-title", "customTitle"), ("ai-title", "aiTitle")):  # yours first, then its own
            at = lines.rfind(f'"type":"{kind}"'.encode())
            if at >= 0:
                return json.loads(lines[lines.rfind(b"\n", 0, at) + 1:].split(b"\n", 1)[0])[key]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ""  # the status still matters without it


def hook(app):
    # Prints nothing: the app would read it. T3's own sessions are already watched; "sdk" is scripts and claude -p.
    source = "CLAUDE_CODE_ENTRYPOINT" if app == "claude" else "CODEX_INTERNAL_ORIGINATOR_OVERRIDE"
    if os.environ.get(source, "").lower().startswith(("t3", "sdk")):
        return
    event = json.loads(sys.stdin.buffer.read())
    status = hook_status(event)
    if status:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(f"{app} {status} {session_title(app, event)[:200]}".encode(), ("127.0.0.1", settings.PORT))


def listen(sock, flash):
    while True:
        try:
            app, status, *title = sock.recv(1024).decode().split(maxsplit=2)
            if app in settings.DEFAULT["apps"] and status in STATUSES:
                settings.announce(app, status, flash, *title)
        except Exception as error:
            logging.warning("hook: %s: %s", type(error).__name__, error)
            time.sleep(1)


def run(flash):
    inbox = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    inbox.bind(("127.0.0.1", settings.PORT))
    threading.Thread(target=listen, args=(inbox, flash), daemon=True).start()
    if settings.mocked():
        logging.info("mock: not watching T3, not touching lights or speakers")
        while True:
            time.sleep(1)
    try:
        fans.follow_motherboard(True)  # in case an earlier copy was cut off mid-flash
    except (OSError, RuntimeError):
        pass  # no fan hub
    threads, lost, told = None, None, None  # threads is None until the first look, which stays quiet
    while True:
        try:
            status = thread = None
            if server_up():
                lost, told = None, None
                after = read_t3(threads or {})
                if threads is not None:
                    status, thread = react(threads, after)
                if threads is None:
                    logging.info("T3 open")
                threads = after
            elif threads is None:  # T3 is closed
                time.sleep(2)
                continue
            elif not app_running():
                logging.info("T3 closed")
                threads, lost, told = None, None, None
                continue
            else:
                lost = lost or time.monotonic()
                gone = time.monotonic() - lost
                now = "offline" if gone > 30 else "reconnecting" if gone > 5 else None  # under 5 it may just be closing
                if now != told:
                    status = told = now
            if status:
                settings.announce("t3", status, flash, t3_title(thread) if thread else "")
            time.sleep(1)
        except Exception as error:
            logging.warning("%s: %s", type(error).__name__, error)
            time.sleep(10)


def demo():
    logging.basicConfig(level=logging.INFO, format="   %(message)s")
    settings.load()
    flash = start_lights()
    pause = 0.05 if settings.mocked() else settings.current["hold"] + 1
    for status in STATUSES:
        settings.announce("t3", status, flash)
        time.sleep(pause)


def open_app():
    try:
        socket.create_connection(("127.0.0.1", settings.PORT), timeout=1).close()
    except OSError:  # the helper is not running
        starter = [sys.executable, __file__, "mock"] if settings.mocked() else [Path(sys.executable).with_name("pythonw.exe"), __file__]
        subprocess.Popen(starter)
        time.sleep(2)
    url = f"http://{settings.ADDRESS}/"
    edge = Path(os.environ["ProgramFiles(x86)"], "Microsoft/Edge/Application/msedge.exe")
    if edge.exists():
        subprocess.Popen([edge, f"--app={url}", "--window-size=1080,860"])
    else:
        webbrowser.open(url)


def test():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(f"""
          CREATE TABLE {P}threads(thread_id, payload_json, archived_at, deleted_at);
          CREATE TABLE {P}runs(run_id, thread_id, ordinal, status, requested_at, completed_at, payload_json DEFAULT '{{}}');
          CREATE TABLE {P}runtime_requests(thread_id, kind, status);
          CREATE TABLE {P}subagents(thread_id, status, payload_json);
          CREATE TABLE {P}turn_items(thread_id, run_id, ordinal, type, status, payload_json);
          CREATE TABLE {P}provider_threads(provider_thread_id, payload_json);
          CREATE TABLE {P}plans(thread_id, kind, status);""")

        def scene(runs=(), requests=(), subagents=(), items=(), tasks=(), plan=False, child_request=None, **fields):
            for table in ("threads", "runs", "runtime_requests", "subagents", "turn_items", "provider_threads", "plans"):
                db.execute(f"DELETE FROM {P}{table}")
            archived = fields.pop("archived", None)
            db.execute(f"INSERT INTO {P}threads VALUES('t', ?, ?, NULL)",
                       (json.dumps({"activeProviderThreadId": "p", **fields}), archived))
            db.execute(f"INSERT INTO {P}threads VALUES('kid', ?, NULL, NULL)",
                       (json.dumps({"lineage": {"relationshipToParent": "subagent", "rootThreadId": "t"}}),))
            for i, status in enumerate(runs):
                db.execute(f"INSERT INTO {P}runs(run_id, thread_id, ordinal, status, requested_at, completed_at)"
                           "VALUES(?, 't', ?, ?, '1', '5')", (f"r{i}", i, status))
            db.executemany(f"INSERT INTO {P}runtime_requests VALUES('t', ?, ?)", requests)
            if child_request:
                db.execute(f"INSERT INTO {P}runtime_requests VALUES('kid', ?, 'pending')", (child_request,))
            db.executemany(f"INSERT INTO {P}subagents VALUES('t', 'running', ?)", [(json.dumps({"driver": d}),) for d in subagents])
            db.executemany(f"INSERT INTO {P}turn_items VALUES('t', 'r0', 1, ?, ?, ?)", [(k, s, json.dumps(p)) for k, s, p in items])
            db.execute(f"INSERT INTO {P}provider_threads VALUES('p', ?)", (json.dumps({"pendingBackgroundTasks": list(tasks)}),))
            if plan:
                db.execute(f"INSERT INTO {P}plans VALUES('t', 'proposed_plan', 'active')")
            return snapshot(db, {}).get("t", (None,))[0]

        def check(want, *args, **kw):
            got = scene(*args, **kw)
            assert got == want, (want, got, args, kw)

        wait = ("dynamic_tool", "running", {"toolName": "mcp__t3-code__t3_thread_wait"})
        limit = ("error", "failed", {"failure": {"class": "usage_limit"}})
        check("idle")
        check("completed", ["completed"])
        check("stopped", ["completed", "interrupted"])
        check("working", ["running"])
        check("working", ["running", "queued"])
        check("connecting", ["completed", "queued"])
        check("waiting", ["running"], items=[wait])
        check("working", ["running"], items=[wait, ("command_execution", "running", {})])
        check("waiting", ["completed"], subagents=["claudeAgent"])
        check("completed", ["completed"], subagents=["remote"])
        check("waiting", ["completed"], tasks=[{"kind": "command", "awaited": True}])
        check("completed", ["completed"], tasks=[{"kind": "command"}])  # a dev server
        check("needs_you", ["completed"], tasks=[{"kind": "command", "needsUserAction": True}])
        check("input", ["running"], [("user_input", "pending"), ("command", "pending")])
        check("approval", ["running"], [("command", "pending")])
        check("input", ["running"], child_request="user_input")
        check("working", ["running"], [("user_input", "resolved"), ("auth_refresh", "pending")])
        check("failed", ["failed"])
        check("failed", ["failed"], lastVisitedAt="4")
        check("idle", ["failed"], lastVisitedAt="6")
        check("completed", ["failed", "completed"])
        check("usage_limit", ["failed"], items=[limit])
        check("plan_ready", ["completed"], plan=True, interactionMode="plan")
        check("completed", ["completed"], plan=True, interactionMode="default")
        check("guest", ["completed"], guestShare={"messages": [{"status": "pending"}]})
        check("completed", ["completed"], guestShare={"messages": [{"status": "sent"}]})
        check(None, ["failed"], settledAt="6")
        check(None, ["failed"], snoozedUntil="9999")
        check("working", ["running"], settledAt="6")
        check(None, ["running"], archived="6")

    a, b = {"a": ("working", 1)}, {"b": ("working", 1)}
    assert react(a | b, {"a": ("completed", 1)} | b) == ("completed", "a") and react(a, a) == (None, None)

    def react_status(*args):
        return react(*args)[0]
    assert react_status({}, a | b) == "working"
    assert react_status(a | b, a | b) is None
    assert react_status(a | b, {"a": ("completed", 1)} | b) == "completed"
    assert react_status(a | b, {"a": ("stopped", 1)} | b) == "stopped"
    assert react_status(a, {"a": ("completed", 1)}) == "all_done"
    assert react_status(a, {"a": ("stopped", 1)}) == "stopped"
    assert react_status(a, {"a": ("completed", 1), "b": ("failed", 1)}) == "failed"
    assert react_status({"a": ("completed", 1)}, {"a": ("completed", 2)}) == "all_done"  # a very short run
    assert react_status({}, {"a": ("completed", 1)}) is None
    assert react_status({"a": ("failed", 1)}, {"a": ("idle", 1)}) is None  # you opened it
    assert react_status(a | b, {"a": ("input", 1), "b": ("completed", 1)}) == "input"

    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder, "log.jsonl")
        for text, want in (("", ""), ('{"type":"ai-title","aiTitle":"A"}\n{"x":1}', "A"),
                           ('{"type":"custom-title","customTitle":"Old"}\n{"type":"custom-title","customTitle":"Mine"}\n{"type":"ai-title","aiTitle":"A"}\n', "Mine")):
            log.write_text(text, encoding="utf8")
            assert session_title("claude", {"transcript_path": str(log)}) == want, text
    assert session_title("claude", {}) == ""

    def told(want, name, **fields):
        assert hook_status({"hook_event_name": name, **fields}) == want, (want, name, fields)
    told("working", "UserPromptSubmit")
    told("completed", "Stop")
    told("completed", "Stop", background_tasks=[{"type": "shell"}])  # a dev server
    told("waiting", "Stop", background_tasks=[{"type": "shell"}, {"type": "subagent"}])
    told("usage_limit", "StopFailure", error="rate_limit")
    told("failed", "StopFailure", error="server_error")
    told("stopped", "Interrupt")
    told("approval", "PermissionRequest", tool_name="Bash")
    told("input", "PermissionRequest", tool_name="AskUserQuestion")
    told("plan_ready", "PermissionRequest", tool_name="ExitPlanMode")
    told("input", "PreToolUse", tool_name="request_user_input")
    told("input", "PreToolUse", tool_name="request_user_input_async")
    told(None, "PreToolUse", tool_name="Bash")
    told(None, "SessionStart")

    def mode(name, flags):
        return {"name": name, "fields": [7, flags, 0, 9, 0, 100, 1, 2, 5, 30, 0, 0], "colors": bytes(4)}
    own, led, saves = openrgb.OWN_COLORS | openrgb.BRIGHTNESS, openrgb.PER_LED, openrgb.AUTO_SAVE
    assert openrgb.pick_mode([mode("Rainbow", 0), mode("Static", own), mode("Direct", led)]) == 2
    assert openrgb.pick_mode([mode("Rainbow", 0), mode("Static", own)]) == 1
    assert openrgb.pick_mode([mode("Static", own | saves)]) is None  # would wear out the device's memory
    for kind, name, want in ((2, "Card", True), (0, "Board", False), (4, "Lian Li Uni Hub", False)):
        assert openrgb.usable({"type": kind, "name": name, "modes": [mode("Direct", led)]}) == want, name
    sent = []
    sock = type("Sock", (), {"sendall": staticmethod(sent.append)})
    openrgb.show(sock, 0, {"modes": [mode("Static", own)], "colors": b""}, (1, 2, 3), True)
    back = openrgb.read_mode(openrgb.Reader(sent[0][16 + 8:]))
    assert (len(sent), back["name"], back["colors"], back["fields"][9], back["fields"][11]) == (1, "Static", bytes((1, 2, 3, 0)), 100, 2)
    missing = settings.test()

    settings.enable_mock()
    assert settings.PORT == 3350 and settings.ADDRESS == "127.0.0.1:3350"
    flash_strip([((0, 0, 255), 0)])
    flash_fans([((0, 0, 255), 0)])
    openrgb.flash([((0, 0, 255), 0)])
    fans.follow_motherboard(True)
    settings.ring(HERE / "packs/droid/working.wav")
    settings.play("droid", "working")
    settings.load()
    seen = []
    def remember(status):
        seen.append(status)
        settings.health["strip"] = "ok"
    server = settings.serve(remember)
    try:
        with urllib.request.urlopen("http://127.0.0.1:3350/api/state", timeout=3) as resp:
            state = json.loads(resp.read())
        assert "config" in state and "packs" in state
        body = json.dumps({"status": "working", "pack": "droid", "light": True, "sound": True}).encode()
        req = urllib.request.Request("http://127.0.0.1:3350/api/test", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            assert resp.status == 200
        assert seen == ["working"]
        assert server.server_address == ("127.0.0.1", 3350)
    finally:
        server.shutdown()
        server.server_close()

    print("ok", f"(no sound for {missing})" if missing else "")


def cli(argv):
    args = list(argv)
    mock = False
    if "--mock" in args:
        mock = True
        args = [a for a in args if a != "--mock"]
    if args and args[0] == "mock":
        mock = True
        args = args[1:]
    if mock or (args and args[0] == "test"):
        settings.enable_mock()
    mode = args[0] if args else "run"
    rest = args[1:]
    if mode == "test":
        test()
    elif mode == "demo":
        demo()
    elif mode == "hook":
        hook(rest[0] if rest else "claude")
    elif mode == "open":
        open_app()
    else:
        flash = start_lights()
        try:
            settings.serve(flash)  # its port is held while running, so only one copy drives the lights
        except OSError:
            sys.exit("already running")
        if settings.mocked():
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
        else:
            logging.basicConfig(filename=HERE / "t3_light.log", filemode="w", level=logging.INFO,
                                format="%(asctime)s %(message)s")
        settings.load()
        run(flash)


if __name__ == "__main__":
    cli(sys.argv[1:])
