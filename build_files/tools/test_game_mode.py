#!/usr/bin/python3 -I
"""Tests of the game mode, usr/bin/ink-game-mode (feature 0017).

    python3 -I build_files/tools/test_game_mode.py [--script PATH] [unittest arguments]

Standard library only. Every test runs the program as a program of its own, in a throwaway home with a throwaway runtime
folder and an environment built from nothing: no window manager socket, no session bus, no display. Its search path is one
folder of stand-ins, so a real `swaymsg` or `systemctl` cannot even be found:
  - `swaymsg` plays a window manager whose windows and keyboards are a file: it parses the text of a command as sway does
    (separators, quotes, variables), refuses a layout with a variant that it does not have, resets the active layout when
    a keymap changes, keeps the layouts given to an identifier for a keyboard plugged in later, and sends events;
    A change of a screen is accepted whether the screen takes it or not, as sway answers: only `get_outputs` tells;
  - `systemctl` plays the unit: `start` runs the program, `stop` ends it, then runs `restore`; and the group of the
    containers with its two weights;
  - `makoctl`, `eww` and `busctl` play the notification program, the widget program and the service of the power profiles,
    each with its state in a file, absent or slow when a test says so;
  - the system bus is a socket of the throwaway folder where the class PowerService plays the same service;
  - every other program that a script could reach for only writes that it was started.
Every call is written to a log with its arguments. No test runs the program itself, which would ask the machine's own
system bus: the copy that a test runs differs from it by the path of the list of layouts (a short one), by the path of the
power supplies (none, so on mains), by the socket of the system bus, by the name of the variable that holds the window
manager's socket, and, in the tests that say so, by its delays. Signals are sent only to processes that the tests started.

--script runs the same tests against another copy of the program (used to see them fail on a changed one).
"""
import fcntl
import json
import os
import re
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "system_files", "usr", "bin", "ink-game-mode")
if len(sys.argv) > 2 and sys.argv[1] == "--script":
    SCRIPT = sys.argv[2]
    del sys.argv[1:3]
SCRIPT = os.path.abspath(SCRIPT)
MAKO = os.path.join(HERE, "..", "system_files", "etc", "skel", ".config", "mako", "config")

RECORD, INSTANCE, LOCKED, SOCK = (f"ink-game-mode.{end}" for end in ("record", "lock", "locked", "sock"))
ENGLISH, BEPO, AZERTY = "English (US)", "French (BEPO)", "French"

LAYOUT_LIST = """! model
  pc104           Generic 104-key PC

! layout
  us              English (US)
  fr              French
  de              German
  xx              Twice

! variant
  bepo            fr: French (BEPO)
  nodeadkeys      de: German (no dead keys)
  other           de: Twice

! option
  grp             Switching to another layout
"""

FAKE_SWAYMSG = r'''#!/usr/bin/python3 -I
import fcntl, json, os, re, sys, time
ROOT = %r
NAMES = {("us", ""): "English (US)", ("fr", ""): "French", ("fr", "bepo"): "French (BEPO)", ("de", ""): "German",
         ("de", "nodeadkeys"): "German (no dead keys)", ("zz", ""): "A layout of no list", ("xx", ""): "Twice"}
args = sys.argv[1:]
def note(**what):
    with open(ROOT + "/log", "a") as f:
        f.write(json.dumps({"at": time.monotonic(), "prog": "swaymsg", "argv": args, **what}) + "\n")
def load():
    with open(ROOT + "/state") as f:
        return json.load(f)
def event(value):
    with open(ROOT + "/events", "a") as f:
        f.write(json.dumps(value) + "\n")
def pairs(layout, variant):
    layouts, variants = layout.split(","), variant.split(",")
    return [(l, variants[i] if i < len(variants) else "") for i, l in enumerate(layouts)]
lock = open(ROOT + "/state.lock", "a")
if "subscribe" in args:
    note()
    with open(ROOT + "/events") as f:
        f.seek(0, 2)
        sys.stdout.write('{"first": true, "payload": ""}\n'); sys.stdout.flush()
        while os.getppid() != 1:
            line = f.readline()
            if line == '"end"\n':
                sys.exit(1)
            if line:
                sys.stdout.write(line); sys.stdout.flush()
            else:
                time.sleep(0.005)
    sys.exit(0)
fcntl.flock(lock, fcntl.LOCK_EX)
state = load()
refused = lambda text: any(word in text for word in state["refuse"])
if "-t" in args and refused(" ".join(args)):
    note()
    sys.exit(2)
if "get_tree" in args:
    note(); print(json.dumps(state["tree"], indent=2)); sys.exit(0)
if "get_inputs" in args:
    note()
    out = [{"identifier": "1:1:Mouse", "type": "pointer"}]
    for k in state["keyboards"]:
        if k.get("unplugged"): continue
        names = [NAMES[p] for p in pairs(k["layout"], k["variant"])]
        out.append({"identifier": k["id"], "name": "x", "type": "keyboard", "xkb_layout_names": names,
                    "xkb_active_layout_index": k["index"], "xkb_active_layout_name": names[k["index"]]})
    print(json.dumps(out, indent=2)); sys.exit(0)
if "get_outputs" in args:
    note()
    out = []
    for o in state["outputs"]:
        if o.get("unplugged"): continue
        if o.get("off"): out.append({"name": o["name"], "type": "output", "active": False, "modes": []}); continue
        out.append({"name": o["name"], "type": "output", "active": True, "power": o.get("power", True), "scale": 1.0,
                    "adaptive_sync_status": "enabled" if o["sync"] else "disabled",
                    "current_mode": dict(zip(("width", "height", "refresh"), o["mode"])),
                    "modes": [dict(zip(("width", "height", "refresh"), m)) for m in o["modes"]],
                    **({"features": {"adaptive_sync": o["syncs"], "hdr": False}} if o["syncs"] is not None else {})})
    print(json.dumps(out, indent=2)); sys.exit(0)
# a command: what follows the options, joined with spaces
text = " ".join(a for a in args if a not in ("-r", "--"))
def commands(text):
    """The command list as sway cuts it: separators outside quotes, a backslash escapes."""
    out, cur, quote, esc = [], "", "", False
    for c in text:
        if esc: cur += c; esc = False; continue
        if c == "\\": cur += c; esc = True; continue
        if quote:
            if c == quote: quote = ""
        elif c in "\"'": quote = c
        elif c in ";,": out.append(cur); cur = ""; continue
        cur += c
    return out + [cur]
def words(cmd):
    out, cur, quote, esc = [], "", "", False
    for c in cmd + " ":
        if c == " " and not quote and not esc:
            if cur: out.append(cur)
            cur = ""; continue
        if not esc and quote and c == quote: quote = ""
        elif not esc and not quote and c in "\"'": quote = c
        esc = c == "\\" and not esc
        cur += c
    if quote and cur: out.append(cur)
    def strip(w):
        if w[0] not in "\"'": return w
        s, q, e = "", "", False
        for c in w:
            if not e and q and c == q: q = ""; continue
            if not e and not q and c in "\"'": q = c; continue
            e = c == "\\" and not e
            s += c
        return s
    return [strip(w).replace("$mod", "Mod4") for w in out]
ran, results = [], []
for cmd in commands(text):
    w = words(cmd)
    if not w: continue
    ran.append(w)
    results.append(True)
    if refused(cmd):
        ran[-1] = w + ["REFUSED"]; results[-1] = False; continue
    if w[0] == "output" and len(w) > 2:
        todo = w[2:]
        for o in state["outputs"]:
            if o["name"] != w[1] and w[1] != "*": continue
            was = json.dumps(o)
            rest = list(todo)
            while rest:
                sub = rest.pop(0)
                if sub == "mode":
                    custom = rest[0] == "--custom" and bool(rest.pop(0))
                    width, height, rate = re.fullmatch(r"(\d+)x(\d+)@(\d+\.\d+)Hz", rest.pop(0)).groups()
                    want = [int(width), int(height), round(float(rate) * 1000)]
                    same = [m for m in o["modes"] if m[:2] == want[:2]]
                    if not custom:      # the nearest offered rate, or the screen's own choice of a mode
                        want = min(same, key=lambda m: abs(m[2] - want[2])) if same else o["modes"][0]
                    if want[2] not in o.get("rejects", []): o["mode"] = want
                elif sub == "adaptive_sync" and rest[0] in ("on", "off"):
                    o["sync"] = rest.pop(0) == "on" and not o.get("unsynced", False)
                else:
                    ran[-1] = w + ["UNKNOWN"]; results[-1] = False; break
            if json.dumps(o) != was: event({"change": "unspecified"})
        continue
    if w[0] != "input" or len(w) != 4:
        results[-1] = False; break
    _, ident, setting, value = w
    hit = [k for k in state["keyboards"] if k["id"] == ident]
    live = [k for k in hit if not k.get("unplugged")]
    if setting == "xkb_switch_layout":
        for k in live:
            if int(value) < len(k["layout"].split(",")):
                same = [o for o in state["keyboards"] if state.get("grouped") and not o.get("unplugged")
                        and (o["layout"], o["variant"]) == (k["layout"], k["variant"])] + [k]
                for o in same:
                    if o["index"] != int(value):
                        o["index"] = int(value); event({"change": "xkb_layout", "input": {"identifier": o["id"]}})
    elif setting in ("xkb_layout", "xkb_variant"):
        for k in hit:
            new = {**k, setting[4:]: value}
            if any(p not in NAMES for p in pairs(new["layout"], new["variant"])):
                ran[-1] = w + ["NO SUCH KEYMAP"]; results[-1] = False; break
            if k.get("deaf"): continue
            if new != k:
                k.update(new); k["index"] = 0
            event({"change": "xkb_keymap", "input": {"identifier": k["id"]}})
    else:
        results[-1] = False
note(ran=ran)       # before the state shows it
with open(ROOT + "/state.new", "w") as f:
    json.dump(state, f)
os.replace(ROOT + "/state.new", ROOT + "/state")
print(json.dumps([{"success": r} for r in results], indent=2))
sys.exit(0 if all(results) else 2)
'''

FAKE_SYSTEMCTL = r'''#!/usr/bin/python3 -I
import fcntl, json, os, signal, subprocess, sys, time
ROOT, SCRIPT = %r, %r
args = sys.argv[1:]
with open(ROOT + "/log", "a") as f:
    f.write(json.dumps({"at": time.monotonic(), "prog": "systemctl", "argv": args}) + "\n")
if os.path.exists(ROOT + "/no-systemctl"):
    sys.exit(1)
if args == ["--user", "show-environment"]:
    if os.path.exists(ROOT + "/environment"):
        with open(ROOT + "/environment") as f:
            print("LANG=C.UTF-8\n" + f.read(), end="")
    sys.exit(0)
if args[:1] == ["--user"] and args[1:2] in (["show"], ["set-property"]):
    with open(ROOT + "/weights") as f:
        weights = json.load(f)
    time.sleep(weights.get("slow", 0))
    if weights.get("absent"):
        sys.exit(1)
    if args[1:] == ["show", "user.slice", "--property=CPUWeight,IOWeight"]:
        print("".join(f"{k}={weights[k]}\n" for k in ("CPUWeight", "IOWeight")), end="")
        sys.exit(0)
    if args[1:4] != ["set-property", "--runtime", "user.slice"] or len(args) != 6:
        sys.exit(1)
    for k, v in (a.split("=", 1) for a in args[4:]):
        if k not in weights or v and not 1 <= int(v) <= 10000:
            sys.exit(1)
        weights[k] = v or "[not set]"
    with open(ROOT + "/weights.new", "w") as f:
        json.dump(weights, f)
    os.replace(ROOT + "/weights.new", ROOT + "/weights")
    sys.exit(0)
pidfile = ROOT + "/unit.pid"
def running():
    with open(os.environ["XDG_RUNTIME_DIR"] + "/ink-game-mode.lock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
if args == ["--user", "start", "ink-game-mode.service"]:
    if not running():
        with open(ROOT + "/journal", "a") as err:
            p = subprocess.Popen([SCRIPT, "run"], stdin=subprocess.DEVNULL, stdout=err, stderr=err, start_new_session=True)
        with open(pidfile, "w") as f:
            f.write(str(p.pid))
elif args == ["--user", "stop", "ink-game-mode.service"]:
    if running() and os.path.exists(pidfile):
        os.kill(int(open(pidfile).read()), signal.SIGTERM)
        while running():
            time.sleep(0.02)
    with open(ROOT + "/journal", "a") as err:
        subprocess.run([SCRIPT, "restore"], stdin=subprocess.DEVNULL, stdout=err, stderr=err)
else:
    sys.exit(1)
'''

# the programs of the desktop: their state is one file each
FAKE_DESKTOP = r'''#!/usr/bin/python3 -I
import json, os, sys, time
ROOT, prog, args = %r, os.path.basename(sys.argv[0]), sys.argv[1:]
with open(ROOT + "/log", "a") as f:
    f.write(json.dumps({"at": time.monotonic(), "prog": prog, "argv": args}) + "\n")
with open(f"{ROOT}/{prog}.state") as f:
    state = json.load(f)
if state.get("slow"):
    time.sleep(state["slow"])
if state.get("absent"):
    print("Failed to connect", file=sys.stderr); sys.exit(1)
def save():
    with open(f"{ROOT}/{prog}.new{os.getpid()}", "w") as f:
        json.dump(state, f)
    os.replace(f"{ROOT}/{prog}.new{os.getpid()}", f"{ROOT}/{prog}.state")
SERVICE = ["net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"]
if prog == "makoctl":
    if args == ["mode"]:
        pass
    elif args[:2] == ["mode", "-a"] and len(args) == 3:
        state["modes"].append(args[2]); save()          # as the program does: twice when it was there
    elif args[:2] == ["mode", "-r"] and args[2:] and args[2] in state["modes"]:
        state["modes"].remove(args[2]); save()
    elif args == ["reload"]:
        sys.exit(1 if state.get("broken") else 0)
    else:
        sys.exit(1)
    print("\n".join(state["modes"]))
elif prog == "eww":
    if args[:1] == ["update"]:
        if not state.get("deaf"):
            state["vars"].update(a.split("=", 1) for a in args[1:]); save()
    elif args[:1] == ["get"]:
        if args[1] not in state["vars"]:
            print(f'Variable not found "{args[1]}"', file=sys.stderr); sys.exit(1)
        print(state["vars"][args[1]])
    elif args != ["ping"]:
        sys.exit(1)
else:
    if args == ["--json=short", "get-property", *SERVICE, "ActiveProfile", "Profiles"]:
        print(json.dumps({"type": "s", "data": state["active"]}))
        print(json.dumps({"type": "aa{sv}", "data": [{"Driver": {"type": "s", "data": "x"}, "Profile": {"type": "s", "data": p}}
                                                     for p in state["offered"]]}))
    elif args[:-1] == ["set-property", *SERVICE, "ActiveProfile", "s"] \
            and args[-1] in state["offered"] and not state.get("refuse"):
        state["active"] = args[-1]; save()
    else:
        sys.exit(1)
'''

RECORDER = r'''#!/usr/bin/python3 -I
import json, os, sys, time
with open(%r + "/log", "a") as f:
    f.write(json.dumps({"at": time.monotonic(), "prog": os.path.basename(sys.argv[0]), "argv": sys.argv[1:]}) + "\n")
'''
FOREIGN = ["sh", "bash", "sudo", "pkexec", "run0", "kill", "pkill", "killall", "powerprofilesctl", "eww-wayland",
           "swaylock", "kanshictl", "notify-send", "distrobox-host-exec", "setxkbmap", "localectl"]

# what the lock command does (the docstring of the program), then becomes a lock program that runs on its own
LOCK_CLIENT = r'''#!/usr/bin/python3 -I
import fcntl, os, socket, sys, time
rt, marks = os.environ["XDG_RUNTIME_DIR"], sys.argv[1]
os.chdir(rt)       # a relative path: the one of a throwaway folder can be too long for a socket
fd = os.open("ink-game-mode.locked", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
os.set_inheritable(fd, True)
s = socket.socket(socket.AF_UNIX)
s.settimeout(20)        # Case.timely tells whether the answer came in time
begin = time.monotonic()
s.connect("ink-game-mode.sock")
s.sendall(b"release\n")
answer = s.recv(64).decode()
print(begin, time.monotonic(), answer, end="", flush=True)
if os.fork():
    os._exit(0)
os.setsid()
null = os.open("/dev/null", os.O_RDWR)
for n in (0, 1, 2):
    os.dup2(null, n)
os.execv("/usr/bin/python3", ["python3", "-I", "-c", "import os,sys,time\nend=time.time()+30\n"
         "while not os.path.exists(sys.argv[1]) and time.time()<end: time.sleep(0.02)", marks])
'''


# added to the copy of the program: when each request of its main thread to the window manager starts and ends
REQUESTS_NOTED = r'''
def noted(inner):
    def note(edge):
        fd = os.open(%r, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC, 0o600)
        os.write(fd, f"{time.monotonic()} {edge}\n".encode())
        os.close(fd)

    def run(args, *rest, **more):
        if args[0] != "swaymsg" or threading.current_thread() is not threading.main_thread():
            return inner(args, *rest, **more)
        note(1)
        try:
            return inner(args, *rest, **more)
        finally:
            note(-1)
    return run


subprocess.run = noted(subprocess.run)      # the program `swaymsg` alone: what `call` does around it is the program's own


'''


def window(app_id=None, cls=None, focused=False, fullscreen=0, title="t", number=None, ident=[100]):
    ident[0] += 1
    node = {"id": number or ident[0], "type": "con", "pid": 4242, "name": title, "focused": focused, "fullscreen_mode": fullscreen,
            "app_id": app_id, "nodes": [], "floating_nodes": []}
    if cls is not None or app_id is None:
        node["window_properties"] = {"class": cls} if cls is not None else {}
    return node


def tree(*tiled, floating=(), empty_focus=False):
    return {"type": "root", "nodes": [{"type": "output", "name": "DP-1", "nodes": [
        {"type": "workspace", "name": "1", "focused": empty_focus, "floating_nodes": list(floating),
         "nodes": [{"type": "con", "name": None, "nodes": list(tiled), "floating_nodes": []}]}], "floating_nodes": []}]}


def screens(hidden=(), **windows):
    """A tree of several screens; `hidden` are the windows of the scratchpad."""
    return {"type": "root", "nodes": [
        {"type": "output", "name": "__i3", "nodes": [{"type": "workspace", "name": "__i3_scratch", "nodes": [],
                                                      "floating_nodes": list(hidden)}], "floating_nodes": []},
        *({"type": "output", "name": name.replace("_", "-"), "floating_nodes": [], "nodes": [
            {"type": "workspace", "name": name, "nodes": list(inside), "floating_nodes": []}]}
          for name, inside in windows.items())]}


def screen(name="DP-1", rate=60000, sync=False, syncs=True, **more):
    """A screen of 3440x1440 that offers more rates at another size than at its own."""
    return {"name": name, "mode": [3440, 1440, rate], "sync": sync, "syncs": syncs,
            "modes": [[3440, 1440, 59973], [3440, 1440, 60000], [3440, 1440, 239984], [3440, 1440, 143923], [1920, 1080, 360000]],
            **more}


def keyboard(ident, layout="us,fr,fr", variant=",,bepo", index=0, **more):
    return {"id": ident, "layout": layout, "variant": variant, "index": index, **more}


GAME = "steam_app_620"


class PowerService:
    """The system bus and, on it, the service of the power profiles as tuned-ppd plays it: a hold makes its profile the
    active one, and ends with ReleaseProfile, with the connection of the program that asked for it, or when a person
    chooses a profile, which it says in a signal. What a person chose (`base` in the state) is what is active when no
    hold is left. Its state is the one that the stand-in `busctl` reads; `refuse` stands for a session that is over:
    every request that needs a right is refused. It parses each message whole, and drops a connection that sends another
    one than those that a D-Bus client sends."""

    def __init__(self, case):
        self.case, self.lock, self.holds, self.asked = case, threading.RLock(), {}, []
        self.numbers = iter(range(4000000001, 4000001000))
        self.server = socket.socket(socket.AF_UNIX)
        folder = os.open(case.root, os.O_RDONLY)
        self.server.bind(f"/proc/self/fd/{folder}/bus")
        os.close(folder)
        self.server.listen(16)
        self.connections = []
        threading.Thread(target=self.accept, daemon=True).start()

    def close(self):
        self.server.close()
        for c in self.connections:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def accept(self):
        try:
            while True:
                c, _ = self.server.accept()
                self.connections.append(c)
                threading.Thread(target=self.serve, args=(c,), daemon=True).start()
        except OSError:
            pass

    def held(self):
        """How many times a hold was asked for."""
        return len([x for x in self.asked if x[3] == "HoldProfile"])

    def settle(self):
        """The active profile that follows from the holds and the person's choice."""
        state = self.case.played("busctl")
        self.case.play("busctl", active="performance" if self.holds else state["base"], by_service=True)

    def choose(self, profile):
        with self.lock:
            ended, self.holds = self.holds, {}
            self.case.play("busctl", active=profile, base=profile, by_service=True)
            for number, c in ended.items():
                self.signal(c, number)

    OWNER, BUS = ":1.9", "org.freedesktop.DBus"         # the senders of the service's messages and of the bus daemon's

    def signal(self, c, number, sender=OWNER):
        self.put(c, 4, struct.pack("<I", number), (1, "o", "/net/hadess/PowerProfiles"), (2, "s", "net.hadess.PowerProfiles"),
                 (3, "s", "ProfileReleased"), (7, "s", sender), (8, "g", "u"))

    def owner(self, c, old, new, sender=BUS):
        body = b""
        for text in ("net.hadess.PowerProfiles", old, new):
            body += bytes(-len(body) % 4) + struct.pack("<I", len(text)) + text.encode() + b"\0"
        self.put(c, 4, body, (1, "o", "/org/freedesktop/DBus"), (2, "s", self.BUS), (3, "s", "NameOwnerChanged"),
                 (7, "s", sender), (8, "g", "sss"))

    def service_ends(self):
        with self.lock:
            ended, self.holds = self.holds, {}
            self.settle()
            self.case.play("busctl", by_service=True, absent=True)
            for c in ended.values():
                self.owner(c, self.OWNER, "")
            return list(ended.values())

    def service_starts(self, connections):
        with self.lock:
            self.case.play("busctl", by_service=True, absent=None)
            for c in connections:
                self.owner(c, "", ":1.12")

    @staticmethod
    def put(c, kind, body, *fields):
        head = b""
        for code, sort, value in fields:
            head += bytes(-len(head) % 8) + bytes([code, 1]) + sort.encode() + b"\0"
            if sort == "u":
                head += bytes(-len(head) % 4) + struct.pack("<I", value)
            else:
                size = b"" if sort == "g" else bytes(-len(head) % 4)
                head += size + (bytes([len(value)]) if sort == "g" else struct.pack("<I", len(value))) + value.encode() + b"\0"
        try:
            c.sendall(struct.pack("<4B3I", 108, kind, 1, 1, len(body), 77, len(head)) + head + bytes(-len(head) % 8) + body)
        except OSError:
            pass

    def serve(self, c):
        read = c.makefile("rb")
        try:
            uid = str(os.getuid()).encode().hex().encode()
            if read.read(1) != b"\0" or read.readline() != b"AUTH EXTERNAL " + uid + b"\r\n":
                return
            c.sendall(b"OK 0123456789abcdef0123456789abcdef\r\n")
            if read.readline() != b"BEGIN\r\n":
                return
            while self.message(c, read):
                pass
        except (OSError, struct.error, ValueError):
            pass
        finally:
            with self.lock:
                mine = [number for number, owner in self.holds.items() if owner is c]
                for number in mine:
                    del self.holds[number]
                if mine:
                    self.settle()
            read.close()
            c.close()

    def message(self, c, read):
        head = read.read(16)
        if len(head) < 16:
            return False
        order, kind, flags, version, size, serial, length = struct.unpack("<4B3I", head)
        fields = read.read(length + -length % 8)[:length]
        body = read.read(size)
        if (order, kind, flags, version) != (108, 1, 0, 1) or not serial:       # flags: nothing may be asked of a person
            return False
        found, at = {}, 0
        while at < length:
            at += -at % 8
            code, sort = fields[at], fields[at + 2:at + 3]
            at += 4
            if sort == b"g":
                end = at + 1 + fields[at]
                value, at = fields[at + 1:end], end + 1
            else:
                at += -at % 4
                end = at + 4 + struct.unpack_from("<I", fields, at)[0]
                value, at = fields[at + 4:end], end + 1
            found[code] = value.decode()
        values, at = [], 0
        for sort in found.get(8, ""):
            at += -at % 4
            number = struct.unpack_from("<I", body, at)[0]
            at += 4
            if sort == "s":
                values.append(body[at:at + number].decode())
                if body[at + number:at + number + 1] != b"\0":
                    return False
                at += number + 1
            else:
                values.append(number)
        if at != size:
            return False
        self.asked.append((found[6], found[1], found[2], found[3], *values))
        return self.carry_out(c, serial, found, values)

    def carry_out(self, c, serial, found, values):
        reply = lambda signature="", body=b"": self.put(c, 2, body, (5, "u", serial), (7, "s", self.OWNER),
                                                        *([(8, "g", signature)] if signature else []))
        refuse = lambda: self.put(c, 3, b"", (4, "s", "org.freedesktop.DBus.Error.AccessDenied"), (5, "u", serial))
        if found[6] == "org.freedesktop.DBus":
            if found[3] == "Hello":
                reply("s", struct.pack("<I", 4) + b":1.5\0")
                self.put(c, 4, struct.pack("<I", 4) + b":1.5\0", (3, "s", "NameAcquired"), (8, "g", "s"))
            else:
                reply()
            return True
        state = self.case.played("busctl")
        time.sleep(state.get("slow", 0))
        if found[3] in state.get("unanswered", ()):     # other messages come, the reply never
            end = time.monotonic() + 30
            while time.monotonic() < end and not select.select([c], [], [], 0.1)[0]:     # until the connection ends
                self.owner(c, "", "", sender=":1.66")
            return True
        with self.lock:
            if state.get("absent") or state.get("refuse"):
                refuse()
            elif found[3] == "HoldProfile" and values[0] in state["offered"]:
                number = next(self.numbers)
                self.holds[number] = c
                self.settle()
                reply("u", struct.pack("<I", number))
            elif found[3] == "ReleaseProfile" and self.holds.get(values[0]) is c:
                del self.holds[values[0]]
                self.signal(c, values[0])
                self.settle()
                reply()
            else:
                refuse()
        return True


class Case(unittest.TestCase):
    CHANGES = {}

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="game-mode-test-")
        self.addCleanup(self.remove)
        self.home, self.rt, self.bin = (os.path.join(self.root, d) for d in ("home", "rt", "bin"))
        for d in (self.home, self.rt, self.bin):
            os.mkdir(d, 0o700)
        self.procs = []
        self.addCleanup(self.end)
        self.env = {"PATH": self.bin, "HOME": self.home, "XDG_RUNTIME_DIR": self.rt, "LC_ALL": "C.UTF-8"}
        self.script = self.copy()
        self.put(os.path.join(self.bin, "swaymsg"), FAKE_SWAYMSG % self.root, 0o755)
        self.put(os.path.join(self.bin, "systemctl"), FAKE_SYSTEMCTL % (self.root, self.script), 0o755)
        for name in FOREIGN:
            self.put(os.path.join(self.bin, name), RECORDER % self.root, 0o755)
        for name in ("log", "events", "journal"):
            self.put(os.path.join(self.root, name), "")
        for name in ("makoctl", "eww", "busctl"):
            self.put(os.path.join(self.bin, name), FAKE_DESKTOP % self.root, 0o755)
        self.put(os.path.join(self.root, "busctl.state"), "{}")
        self.power = PowerService(self)
        self.addCleanup(self.power.close)
        self.play("makoctl", modes=["default"])
        # the image's own configuration of the notification program, as `ink-sync` puts it in a home
        self.mako = os.path.join(self.home, ".config/mako/config")
        self.put(self.mako, self.read(MAKO))
        self.play("eww", vars={"game": "false"})
        self.play("busctl", active="balanced", offered=["power-saver", "balanced", "performance"])
        self.weights()
        self.put(os.path.join(self.root, "layouts"), LAYOUT_LIST)
        self.state = {"tree": tree(empty_focus=True), "keyboards": [], "refuse": [], "outputs": [screen()]}
        self.save()

    def copy(self, changes=None):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        swaps = {'LAYOUTS = "/usr/share/X11/xkb/rules/evdev.lst"': f"LAYOUTS = {self.root + '/layouts'!r}",
                 'POWER = "/sys/class/power_supply"': f"POWER = {self.root + '/power'!r}",
                 'BUS = "/run/dbus/system_bus_socket"': 'BUS = "/proc/self/cwd/bus"',      # it runs in the throwaway folder
                 '\nif __name__ == "__main__":\n': REQUESTS_NOTED % (self.root + "/requests") + 'if __name__ == "__main__":\n',
                 '"SWAYSOCK"': '"TEST_WM_SOCKET"', **self.CHANGES, **(changes or {})}
        for old, new in swaps.items():
            self.assertIn(old, text)
            text = text.replace(old, new)
        path = os.path.join(self.root, "ink-game-mode")
        self.put(path, text, 0o755)
        return path

    def remove(self):
        """Remove the throwaway folder; a stand-in whose caller was killed may still be writing its last line there."""
        for _ in range(100):
            shutil.rmtree(self.root, ignore_errors=True)
            if not os.path.exists(self.root):
                return
            time.sleep(0.05)
        self.fail(f"{self.root} cannot be removed")

    def end(self):
        """End what the test started, by its own identifiers."""
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.communicate()
        pidfile = os.path.join(self.root, "unit.pid")
        if os.path.exists(pidfile) and self.held():
            os.kill(int(self.read(pidfile)), signal.SIGKILL)
        self.put(os.path.join(self.root, "unlock"), "")
        with open(os.path.join(self.root, "events"), "a") as f:
            f.write('"end"\n')
        time.sleep(0.03)

    # files

    def put(self, path, text, mode=0o600):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
        os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def games(self, text):
        self.put(os.path.join(self.home, ".config/ink/games"), text)

    def choose(self):
        self.put(os.path.join(self.home, ".config/ink/game-mode"), "on\n")

    def record(self):
        try:
            return json.loads(self.read(os.path.join(self.rt, RECORD)))
        except FileNotFoundError:
            return None

    def kept(self, part="keyboards"):
        """What the record holds for a part, None when there is nothing to put back."""
        return ((self.record() or {}).get("parts") or {}).get(part)

    def held(self):
        with open(os.path.join(self.rt, INSTANCE), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return True

    # the window manager

    def save(self):
        self.put(os.path.join(self.root, "state.test"), json.dumps(self.state))
        os.replace(os.path.join(self.root, "state.test"), os.path.join(self.root, "state"))

    def change(self, **values):
        """Change the window manager's state as one step."""
        with open(os.path.join(self.root, "state.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.state = {**json.loads(self.read(os.path.join(self.root, "state"))), **values}
            self.save()

    def event(self, *events):
        with open(os.path.join(self.root, "events"), "a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))

    def focus(self, *names, **more):
        """Focus a window: its class when it is one name, None for an empty workspace."""
        if names == (None,):
            self.change(tree=tree(empty_focus=True))
            self.event({"change": "focus", "current": {}, "old": {}})
        else:
            self.change(tree=tree(window(cls=names[0], focused=True, **more)))
            self.event({"change": "focus", "container": {}})

    def keyboards(self):
        return json.loads(self.read(os.path.join(self.root, "state")))["keyboards"]

    def active(self):
        """{identifier: (layout, variant) in use}; a list when several devices of one identifier differ."""
        out = {}
        for k in self.keyboards():
            variants = k["variant"].split(",")
            i = k["index"]
            out.setdefault(k["id"], set()).add((k["layout"].split(",")[i], variants[i] if i < len(variants) else ""))
        return {k: v.pop() if len(v) == 1 else sorted(v) for k, v in out.items()}

    def edit(self, ident, **values):
        """A change made by hand, or a keyboard plugged in or out."""
        self.change(keyboards=[{**k, **values} if k["id"] == ident else k for k in self.keyboards()])
        self.event({"change": "xkb_layout", "input": {"identifier": ident}})

    def log(self, prog=None):
        lines = [json.loads(line) for line in self.read(os.path.join(self.root, "log")).splitlines()]
        return [line for line in lines if prog is None or line["prog"] == prog]

    def commands(self, kind="input"):
        return [cmd for line in self.log("swaymsg") for cmd in line.get("ran", []) if kind in (cmd[0], None)]

    def listening(self, name):
        """A socket that a window manager listens on, and the variable that names it to the program."""
        s = socket.socket(socket.AF_UNIX)
        self.addCleanup(s.close)
        folder = os.open(self.root, os.O_RDONLY)
        s.bind(f"/proc/self/fd/{folder}/{name}")
        os.close(folder)
        s.listen(16)
        return s, {"TEST_WM_SOCKET": f"/proc/self/cwd/{name}"}      # its working folder is the throwaway one

    # the desktop and the machine

    def play(self, prog, by_service=False, **values):
        """The state of a program of the desktop, as one step; a value of None removes it. An active profile given by a
        test is a person's choice, which ends every hold."""
        if prog == "busctl" and not by_service:
            with self.power.lock:
                active = values.pop("active", None)
                self.play(prog, by_service=True, **values)
                if active:
                    self.power.choose(active)
            return
        path = os.path.join(self.root, prog + ".state")
        old = self.played(prog) if os.path.exists(path) else {}
        self.put(path + ".test", json.dumps({k: v for k, v in {**old, **values}.items() if v is not None}))
        os.replace(path + ".test", path)

    def played(self, prog):
        return json.loads(self.read(os.path.join(self.root, prog + ".state")))

    def weights(self, cpu="[not set]", io="[not set]", **more):
        self.put(os.path.join(self.root, "weights"), json.dumps({"CPUWeight": cpu, "IOWeight": io, **more}))

    def weighed(self):
        found = json.loads(self.read(os.path.join(self.root, "weights")))
        return found["CPUWeight"], found["IOWeight"]

    def supply(self, name, **files):
        for file, text in files.items():
            self.put(os.path.join(self.root, "power", name, file), text + "\n")

    def outputs(self):
        return {o["name"]: o for o in json.loads(self.read(os.path.join(self.root, "state")))["outputs"]}

    def shows(self, name="DP-1"):
        """(rate, variable refresh) of a screen."""
        o = self.outputs()[name]
        return o["mode"][2], o["sync"]

    def set_output(self, name="DP-1", **values):
        """A change of a screen made by another program, or by a hand on its cable."""
        self.change(outputs=[{**o, **values} if o["name"] == name else o for o in self.outputs().values()])
        self.event({"change": "unspecified"})

    def quiet_mark(self):
        return os.path.lexists(os.path.join(self.rt, "ink-game-mode.quiet"))

    def desk(self):
        """Everything but the keyboards that the game mode changes."""
        return {"screen": self.shows(), "modes": self.played("makoctl")["modes"], "game": self.played("eww")["vars"].get("game"),
                "mark": self.quiet_mark(), "weights": self.weighed(), "profile": self.played("busctl")["active"]}

    BEFORE = {"screen": (60000, False), "modes": ["default"], "game": "false", "mark": False,
              "weights": ("[not set]", "[not set]"), "profile": "balanced"}
    PLAYING = {"screen": (239984, True), "modes": ["default", "ink-game"], "game": "true", "mark": True,
               "weights": ("10", "10"), "profile": "performance"}

    # the program

    def tool(self, *args, script=None, env=None):
        return subprocess.run([script or self.script, *args], env={**self.env, **(env or {})}, cwd=self.root, text=True,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)

    def start(self, env=None):
        """The program of the unit, started as the unit does, following the events."""
        self.choose()
        before = len([x for x in self.log("swaymsg") if "get_tree" in x["argv"]])
        with open(os.path.join(self.root, "journal"), "a") as err:
            p = subprocess.Popen([self.script, "run"], env={**self.env, **(env or {})}, cwd=self.root,
                                 stdin=subprocess.DEVNULL, stdout=err, stderr=err)
        self.procs.append(p)
        self.until(lambda: len([x for x in self.log("swaymsg") if "get_tree" in x["argv"]]) > before, 10, "no first look")
        return p

    def journal(self):
        return self.read(os.path.join(self.root, "journal"))

    def until(self, test, seconds, what="not seen in time", own=False):
        """Wait until `test` holds. A limit of a second or less is one of a requirement on the keyboards: see timely(),
        which `own` asks for with a longer limit."""
        begin, own = time.monotonic(), own or seconds <= 1
        end = begin + (20 if own else seconds)
        while True:
            if test():
                if own:
                    self.timely(begin, time.monotonic(), seconds, what)
                return
            if time.monotonic() > end:
                self.fail(f"{what} ({seconds} s); active: {self.active()}; journal: {self.journal()}; "
                          f"commands: {self.commands()[-12:]}")
            time.sleep(0.01)

    # to the window manager for one change of six keyboards, or for each second of a limit that covers several; a real one
    # takes milliseconds for each
    REQUESTS = 12

    def timely(self, begin, end, seconds, what="not in time"):
        """What was asked at `begin` and seen at `end` took at most `seconds`. On a busy machine most of that is the start
        of the stand-in of `swaymsg`, a Python program: the limit is then on the rest of it, which is what the program
        itself spent, its waits and the calls of any other program included, and the requests it made are counted."""
        if end - begin <= seconds:
            return
        try:
            edges = [line.split() for line in self.read(os.path.join(self.root, "requests")).splitlines()]
        except FileNotFoundError:
            edges = []
        asking, count, since = 0.0, 0, None
        for at, edge in [(float(at), edge) for at, edge in edges] + [(end, "-1")]:
            if edge == "1":     # one that a killed program left open is followed by another start
                since = at
            elif since is not None:
                overlap = min(at, end) - max(since, begin)
                if overlap > 0:
                    asking, count = asking + overlap, count + 1
                since = None
        own, allowed = end - begin - asking, self.REQUESTS * max(1, seconds)
        if own > seconds or count > allowed:
            self.fail(f"{what}: {end - begin:.2f} s, of which {own:.2f} s ({seconds} allowed) out of its {count} requests to "
                      f"the window manager ({allowed} allowed); journal: {self.journal()}")

    def all_english(self):
        return all(v == ("us", "") for v in self.active().values())

    def in_game(self):
        return self.tool("status").stdout == "on, in a game\n"

    def enter(self, seconds=1):
        self.focus(GAME)
        self.until(self.all_english, seconds, "not in English")

    def quiet(self, seconds=0.6):
        time.sleep(seconds)


class Setting(Case):
    def test_on_and_off_act_on_the_running_session(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)], tree=tree(window(cls=GAME, focused=True)))
        self.assertEqual(self.tool("on").returncode, 0)
        self.until(self.all_english, 3)
        self.assertEqual(self.tool("on").returncode, 0)     # again: nothing changes
        done = self.tool("off")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # everything is back when the command returns
        self.assertEqual(self.active(), {"1:1:A": ("fr", "bepo")})
        self.assertIsNone(self.record())
        self.assertFalse(self.held())
        self.assertEqual(self.desk(), self.BEFORE)
        self.assertEqual([x["argv"] for x in self.log("systemctl") if x["argv"][1] in ("start", "stop")],
                         [["--user", "start", "ink-game-mode.service"]] * 2 + [["--user", "stop", "ink-game-mode.service"]])

    def test_choice_kept_in_the_home(self):
        choice = os.path.join(self.home, ".config/ink/game-mode")
        self.tool("on")
        self.assertTrue(os.path.isfile(choice))
        self.tool("off")
        self.assertFalse(os.path.lexists(choice))

    def test_choice_kept_when_the_unit_does_not_start(self):
        self.put(os.path.join(self.root, "no-systemctl"), "")
        done = self.tool("on")
        self.assertEqual(done.returncode, 1)
        self.assertIn("did not start", done.stderr)
        self.assertEqual(self.tool("status").stdout, "on\n")

    def test_off_when_the_unit_does_not_stop(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.enter()
        self.put(os.path.join(self.root, "no-systemctl"), "")
        done = self.tool("off")
        self.assertEqual(done.returncode, 1)        # the program still holds the keyboards: it is said
        self.assertIn("did not stop", done.stderr)

    def test_off_in_a_new_home(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)], tree=tree(window(cls=GAME, focused=True)))
        self.assertEqual(self.tool("status").stdout, "off\n")
        done = self.tool("run")         # even when the unit starts it
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.active(), {"1:1:A": ("fr", "bepo")})
        self.assertEqual(self.commands(None), [])
        self.assertEqual(self.desk(), self.BEFORE)
        self.assertEqual(self.tool("off").returncode, 0)

    def test_status_and_unknown_argument(self):
        self.assertEqual(self.tool("status").stdout, "off\n")
        self.start()
        self.assertEqual(self.tool("status").stdout, "on\n")
        self.enter()
        self.until(self.in_game, 1)
        self.focus("firefox")
        self.until(lambda: self.tool("status").stdout == "on\n", 1)
        for args in ([], ["On"], ["on", "now"], ["status", ""], ["--help"], [""], ["windows", "x"], ["run", "x"]):
            done = self.tool(*args)
            self.assertEqual((done.returncode, done.stdout), (1, ""), args)
            self.assertRegex(done.stderr, r"^usage: ", args)


class Games(Case):
    def known(self, *names, games=None, **more):
        self.change(tree=tree(*(window(cls=n, **more) for n in names)))
        if games is not None:
            self.games(games)
        out = self.tool("windows").stdout.splitlines()
        self.assertEqual(len(out), len(names))
        return [line.endswith(" (game)") for line in out]

    def test_known_classes_and_near_misses(self):
        yes = ["steam_proton", "gamescope", "steam_app_620", "steam_app_0", "steam_app_default"]
        no = ["steam", "steam_app_", "steam_app_62a", "steam_app_default2", "steam_app_620 ", "steam_app_620\n", "\nsteam_proton",
              "Steam_proton", "xsteam_proton", "steam_proton2", "gamescope-1", "steam_app_\u0661", "steam_app_-1", "steamapp_1"]
        self.assertEqual(self.known(*yes), [True] * len(yes))
        self.assertEqual(self.known(*no), [False] * len(no))
        self.change(tree=tree(window(app_id="gamescope"), window(app_id="foot"), window(app_id="x", cls="steam_proton")))
        self.assertEqual(self.tool("windows").stdout, "gamescope (game)\nfoot\nx (game)\n")

    def test_list_comments_and_200_lines(self):
        lines = ["# a comment", "", "dolphin-emu", "#hash", "With Space", "crlf\r"] + [f"g{i}" for i in range(7, 301)]
        text = "\n".join(lines) + "\n"
        self.assertEqual(lines[199], "g200")
        names = ["dolphin-emu", "With Space", "crlf", "g7", "g200", "g201", "g300", "# a comment", "#hash", "dolphin", "g20 "]
        self.assertEqual(self.known(*names, games=text), [True] * 5 + [False] * 6)
        # a window with no class or an empty one is not matched by an empty line
        self.change(tree=tree(window(), window(cls=""), window(app_id="")))
        self.assertEqual(self.tool("windows").stdout, "?\n?\n?\n")

    def test_list_of_another_kind(self):
        path = os.path.join(self.home, ".config/ink/games")
        os.makedirs(os.path.dirname(path))
        os.mkfifo(path)
        self.assertEqual(self.known("steam_proton", "x"), [True, False])        # and it does not wait for the pipe
        os.unlink(path)
        with open(path, "wb") as f:
            f.write(b"\xff\xfe\nmygame\n" + b"y" * 3_000_000)
        self.assertEqual(self.known("mygame", "\ufffd\ufffd"), [True, False])

    def test_list_changed_while_running(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.focus("mygame")
        self.quiet()
        self.assertFalse(self.all_english())
        self.games("mygame\n")
        self.focus("mygame")
        self.until(self.all_english, 1)
        self.games("")
        self.focus("mygame")
        self.until(lambda: not self.all_english(), 1)

    def test_fullscreen_video_is_no_game(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.focus("mpv", fullscreen=1)
        self.quiet(1.5)
        self.assertEqual(self.commands(), [])
        # a game that is open but has not the focus does not start it either
        self.change(tree=tree(window(cls=GAME), window(app_id="firefox", focused=True)))
        self.event({"change": "focus", "container": {}})
        self.quiet()
        self.assertEqual(self.commands(), [])
        self.enter()

    def test_class_given_late(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.focus(None)
        self.focus("")          # the focus comes before the class, and no event comes with the class
        self.quiet(2.5)
        self.assertEqual(self.commands(), [])
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.until(self.all_english, 2)

    def test_class_missing_when_the_program_starts(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)], tree=tree(window(focused=True)))
        self.start()
        self.quiet()
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.until(self.all_english, 2)

    def test_windows_command_and_control_characters(self):
        self.change(tree=tree(window(app_id="a\x1b[31m\nb\x7f\x85c\u202ed\u2028e"), window(app_id="foot", title="secret"),
                              floating=[window(cls=GAME)]))
        done = self.tool("windows")
        self.assertEqual(done.stdout, f"a?[31m?b??c?d?e\nfoot\n{GAME} (game)\n")
        self.assertEqual(done.returncode, 0)
        self.change(refuse=["get_tree"])
        self.assertEqual(self.tool("windows").returncode, 1)

    def test_hostile_class_reaches_no_command(self):
        hostile = ['x"; exec touch /tmp/pwned; "', "$(touch pwned)", "`touch pwned`", "a;exit", "-t", "${mod}", "a\nexit", "%s%n"]
        self.games("\n".join(hostile) + "\n")
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        for name in hostile:
            listed = "\n" not in name
            self.focus(name)
            self.until(lambda: self.all_english() == listed, 1)
            self.focus("firefox")
            self.until(lambda: not self.all_english(), 1)
        self.tool("windows")
        written = json.dumps([line["argv"] for line in self.log()])
        for part in ("pwned", "exit", "${mod}", "%s"):
            self.assertNotIn(part, written)
        self.assertLessEqual({line["prog"] for line in self.log()}, {"swaymsg", "systemctl", "makoctl", "eww", "busctl"})
        self.assertNotIn("pwned", self.journal())


class Keyboards(Case):
    def test_every_keyboard_in_us_single_layout_included(self):
        self.change(keyboards=[keyboard("1:1:Several", index=2), keyboard("1:2:Bepo", "fr", "bepo"), keyboard("1:3:German", "de", ""),
                               keyboard("1:4:Two", "fr,de", "bepo,nodeadkeys", index=1), keyboard("1:5:Us", "us", ""),
                               keyboard("1:6:Last", "fr,us", "bepo,", index=0)])
        self.start()
        self.enter()
        # no pair that does not exist was ever asked for, and no keyboard with English in its list lost its list
        self.assertNotIn("NO SUCH KEYMAP", json.dumps(self.commands()))
        now = {k["id"]: k["layout"] for k in self.keyboards()}
        self.assertEqual((now["1:1:Several"], now["1:6:Last"]), ("us,fr,fr", "fr,us"))
        self.quiet()
        self.assertEqual(self.journal(), "")

    def test_many_keyboards_within_a_second(self):
        self.change(keyboards=[keyboard(f"1:{i}:K", index=2) if i % 3 else keyboard(f"1:{i}:K", "fr", "bepo") for i in range(12)])
        self.start()
        self.enter()

    def test_no_loop_on_its_own_changes(self):
        self.change(keyboards=[keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")])
        self.start()
        self.enter()
        self.quiet(1)
        calls = len(self.log())
        self.quiet(1.5)
        self.assertEqual(len(self.log()), calls)
        self.assertEqual(len(self.commands()), 3)       # one switch; one empty variant and one layout

    def test_change_by_hand_undone(self):
        self.change(keyboards=[keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")])
        self.start()
        self.enter()
        self.quiet()        # it has looked at its own changes: only the event of the next one can tell it
        self.edit("1:1:A", index=1)
        self.until(self.all_english, 1)
        self.quiet()
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo"), "1:2:B": ("fr", "bepo")}, 1)
        self.until(lambda: self.kept() is None, 1)
        # out of the game a change by hand stays
        self.edit("1:1:A", index=1)
        self.quiet()
        self.assertEqual(self.active()["1:1:A"], ("fr", ""))

    def test_list_changed_in_the_game_kept(self):
        """R-42: what the person configures during the game is in English (US) for the game, and is what they find after it."""
        before = [keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo"), keyboard("1:3:C", "fr", "bepo"), keyboard("1:4:D", index=2),
                  keyboard("1:5:E", index=2), keyboard("1:6:F", "fr", "bepo"), keyboard("1:7:G", "fr", "bepo")]
        chosen = {"1:1:A": dict(layout="us,de", variant=",nodeadkeys", index=1),       # another list with English in it
                  "1:2:B": dict(layout="de", variant="nodeadkeys", index=0),           # another single one
                  "1:3:C": dict(layout="us,fr", variant=",bepo", index=1),             # a list in place of a single one
                  "1:4:D": dict(layout="fr", variant="bepo", index=0),                 # a single one in place of a list
                  "1:6:F": dict(layout="fr", variant="", index=0)}                     # the variant removed
        self.change(keyboards=before)
        self.start()
        self.enter()
        self.quiet()
        for ident, values in chosen.items():
            self.edit(ident, **values)
        self.until(self.all_english, 2)
        self.quiet()
        self.focus("firefox")
        after = [{**k, **chosen.get(k["id"], {})} for k in before]
        self.until(lambda: self.keyboards() == after, 2)
        self.until(lambda: self.kept() is None, 1)
        self.assertEqual(self.journal(), "")

    def test_list_changed_just_before_leaving_kept(self):
        """The same when no look comes between the change and the end of the game."""
        self.change(keyboards=[keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo"), keyboard("1:3:C", index=2)])
        p = self.start()
        self.enter()
        self.quiet()
        now = [keyboard("1:1:A", "de", ""), keyboard("1:2:B", "us,de", "", index=1), keyboard("1:3:C")]
        self.change(keyboards=now)
        p.terminate()
        p.wait(10)
        self.assertEqual(self.keyboards(), [*now[:2], keyboard("1:3:C", index=2)])

    def test_list_changed_to_one_that_the_system_does_not_name(self):
        self.change(keyboards=[keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")])
        self.start()
        self.enter()
        self.quiet()
        self.edit("1:2:B", layout="zz", variant="")
        self.until(lambda: "1:2:B is left as it is" in self.journal(), 2)
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo"), "1:2:B": ("zz", "")}, 1)
        self.until(lambda: self.kept() is None, 1)

    def test_choice_made_after_a_refused_return_kept(self):
        """A layout that could not be put back is not imposed later over what the person chose since."""
        for ident, layout, variant, index, refuse, choice in (
                ("1:1:A", "us,fr,fr", ",,bepo", 2, "xkb_switch_layout", dict(index=1)),
                ("1:2:B", "fr", "bepo", 0, 'xkb_layout "fr"', dict(layout="de", variant="nodeadkeys"))):
            self.put(os.path.join(self.root, "journal"), "")
            self.change(keyboards=[keyboard(ident, layout, variant, index)], tree=tree(empty_focus=True))
            p = self.start()
            self.enter()
            self.change(refuse=[refuse])
            self.focus("firefox")
            self.until(lambda: "was refused" in self.journal(), 3)
            self.edit(ident, **choice)
            self.change(refuse=[])
            self.until(lambda: self.kept() is None, 8)
            wanted = [{**keyboard(ident, layout, variant, index), **choice}]
            self.assertEqual(self.keyboards(), wanted)
            # and it is what the next game gives back
            self.enter()
            self.focus("firefox")
            self.until(lambda: self.keyboards() == wanted, 2)
            p.terminate()
            p.wait(10)

    def test_killed_at_every_request_of_a_second_return(self):
        """The first return was refused half way; the program is killed after each request of the next one."""
        before = [keyboard("1:2:B", "fr", "bepo"), keyboard("1:4:D", "fr,de", "bepo,nodeadkeys", index=1)]
        for refuse in ('xkb_variant "bepo', 'xkb_layout "fr'):
            for nth in range(1, 5):
                with self.subTest(refuse, nth=nth):
                    self.put(os.path.join(self.root, "journal"), "")
                    self.change(keyboards=before, tree=tree(empty_focus=True), refuse=[])
                    armed = os.path.join(self.root, "armed")
                    self.script = self.copy({
                        "    def request(asked):\n": "    def request(asked):\n        out = Keyboards.requested(asked)\n"
                        f"        if os.path.exists({armed!r}):\n            SENT.append(1)\n            if len(SENT) == {nth}:\n"
                        "                os.kill(os.getpid(), 9)\n        return out\n\n    @staticmethod\n    def requested(asked):\n",
                        "PARTS = [": "SENT = []\nPARTS = [", "RETRIES = (1, 2, 4, 8, 16)": "RETRIES = (0.5, 0.5, 0.5, 0.5)"})
                    p = self.start()
                    self.enter()
                    self.change(refuse=[refuse])
                    self.focus("firefox")
                    self.until(lambda: "was refused" in self.journal(), 3, own=True)
                    self.put(armed, "")
                    self.change(refuse=[])
                    self.until(lambda: p.poll() is not None or self.keyboards() == before and self.kept() is None, 4, own=True)
                    os.unlink(armed)
                    p.poll() is None and p.kill()
                    p.wait()
                    self.script = self.copy()
                    self.assertEqual(self.tool("restore").returncode, 0, self.journal())
                    self.assertEqual((self.keyboards(), self.record()), (before, None))

    def test_layout_and_variant_changed_by_two_commands(self):
        """R-42: a look falls between the two commands of a person's configuration. The last state asked for is kept."""
        for pause in (0, 0.1):
            with self.subTest(pause):
                self.change(keyboards=[keyboard("1:2:B", "fr", "bepo")], tree=tree(empty_focus=True))
                p = self.start()
                self.enter()
                self.quiet()
                ask = lambda what: subprocess.run([os.path.join(self.bin, "swaymsg"), "-r", "--", f'input "1:2:B" {what}'],
                                                  env=self.env, cwd=self.root, check=True, stdout=subprocess.DEVNULL)
                ask("xkb_layout de")
                self.event({"change": "focus", "container": {}})
                self.until(lambda: self.kept()["devices"]["1:2:B"]["names"] != ["French (BEPO)"], 1)
                time.sleep(pause)
                ask("xkb_variant nodeadkeys")
                self.until(self.all_english, 1)
                self.focus("firefox")
                self.until(lambda: self.keyboards() == [keyboard("1:2:B", "de", "nodeadkeys")], 2)
                p.terminate()
                p.wait(10)

    def test_choice_made_after_a_refused_return_is_what_the_next_game_gives_back(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.script = self.copy({"RETRIES = (1, 2, 4, 8, 16)": "RETRIES = ()"})
        self.start()
        self.enter()
        self.change(refuse=["xkb_switch_layout"])
        self.focus("firefox")
        self.until(lambda: "was refused" in self.journal(), 20)     # no limit of a requirement: all its tries were made
        self.assertIsNotNone(self.kept())
        self.change(refuse=[], tree=tree(window(cls=GAME, focused=True)), keyboards=[keyboard("1:1:A", index=1)])
        self.event({"change": "focus", "container": {}})
        self.until(self.all_english, 1)
        self.focus("firefox")
        self.until(lambda: self.keyboards() == [keyboard("1:1:A", index=1)], 1)

    def test_game_entered_again_after_a_half_refused_return(self):
        self.change(keyboards=[keyboard("1:2:B", "fr", "bepo")])
        self.script = self.copy({"RETRIES = (1, 2, 4, 8, 16)": "RETRIES = ()"})
        self.start()
        self.enter()
        self.change(refuse=['xkb_variant "bepo"'])
        self.focus("firefox")
        self.until(lambda: "was refused" in self.journal(), 3)
        self.assertEqual(self.active(), {"1:2:B": ("fr", "")})
        self.change(refuse=[])
        self.enter()
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:2:B": ("fr", "bepo")}, 2)

    def test_keyboard_plugged_in(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.enter()
        self.quiet()
        self.change(keyboards=self.keyboards() + [keyboard("1:2:New", "fr", "bepo"), keyboard("1:3:Us")])
        self.event({"change": "added", "input": {"identifier": "1:2:New"}})
        self.until(self.all_english, 2)
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo"), "1:2:New": ("fr", "bepo"), "1:3:Us": ("us", "")}, 1)

    def test_new_keyboard_of_a_group_does_not_undo_the_others(self):
        # the window manager gives keyboards of one keymap one active layout: putting "back" a keyboard that arrived in
        # English would take the others there
        self.change(grouped=True, keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.enter()
        self.change(keyboards=self.keyboards() + [keyboard("0:0:New")])
        self.event({"change": "added", "input": {}})
        self.quiet(0.5)
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo"), "0:0:New": ("fr", "bepo")}, 1)
        self.until(lambda: self.kept() is None, 1)
        self.assertEqual(self.active(), {"1:1:A": ("fr", "bepo"), "0:0:New": ("fr", "bepo")})
        self.assertEqual(len(self.commands()), 2)       # one switch in, one switch out: the new one was asked nothing

    def test_game_window_closed(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.enter()
        self.quiet()
        self.change(tree=tree(empty_focus=True))        # the last window of a workspace: no window gets the focus after it
        self.event({"change": "close", "container": {}})
        self.until(lambda: self.active()["1:1:A"] == ("fr", "bepo"), 1)

    def test_keyboard_unplugged_in_the_game(self):
        self.change(keyboards=[keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")])
        self.start()
        self.enter()
        self.edit("1:2:B", unplugged=True)
        self.edit("1:1:A", unplugged=True)
        self.focus("firefox")
        self.until(lambda: self.active()["1:2:B"] == ("fr", "bepo"), 1)     # what it has when it comes back
        self.until(lambda: self.kept() is None, 1)

    def test_each_layout_put_back(self):
        before = [keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo"), keyboard("1:3:C", index=0), keyboard("1:5:Z", index=1),
                  keyboard("1:4:D", "fr,de", "bepo,nodeadkeys", index=1), keyboard("1:6:E", "de", "")]
        self.change(keyboards=before)
        self.start()
        for _ in range(2):
            self.enter()
            self.focus("firefox")
            self.until(lambda: self.keyboards() == before, 1)
        self.enter()
        self.focus(None)        # an empty workspace is no game
        self.until(lambda: self.keyboards() == before, 1)
        self.until(lambda: self.kept() is None, 1)
        self.assertNotIn("NO SUCH KEYMAP", json.dumps(self.commands()))

    def test_devices_of_one_identifier(self):
        before = [keyboard("1:1:A", "fr", "bepo"), keyboard("1:1:A", "fr", "bepo"), keyboard("1:2:B", index=2), keyboard("1:2:B", index=2)]
        self.change(keyboards=before)
        self.start()
        self.enter()
        self.assertEqual(len(self.commands()), 3)
        self.focus("firefox")
        self.until(lambda: self.keyboards() == before, 1)

    def test_unknown_layout_left_alone(self):
        before = [keyboard("1:1:A", index=2), keyboard("1:2:Own", "zz,fr", ""), keyboard("1:3:Twice", "xx", ""), keyboard("1:4:Mix", "zz,us", "")]
        self.change(keyboards=before)
        self.start()
        self.focus(GAME)
        self.until(lambda: self.active()["1:1:A"] == ("us", "") == self.active()["1:4:Mix"], 1)
        self.edit("1:1:A", index=1)     # events do not repeat the line
        self.quiet()
        self.assertEqual((self.active()["1:2:Own"], self.active()["1:3:Twice"]), (("zz", ""), ("xx", "")))
        self.edit("1:2:Own", index=1)       # the person's own change of it stays, in the game and after it
        self.quiet()
        before[1]["index"] = 1
        self.assertEqual(self.active()["1:2:Own"], ("fr", ""))
        for name in ("1:2:Own", "1:3:Twice"):
            self.assertEqual(self.journal().count(name), 1, self.journal())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == before, 1)
        self.assertFalse([c for c in self.commands() if c[1] in ("1:2:Own", "1:3:Twice")])

    def test_hostile_identifiers(self):
        plain = ["1:2:HP,_Inc_X", "1:2:a;exit", "1:2:it's", "1:2:[a]{b}", "1:2:#x", "1:2:a|b&c`d`(e)<f>*?~!", "1:2:-q", "1:2:"]
        refused = ['1:2:a"_xkb_layout_de', "1:2:a\\", "1:2:$mod", "1:2:a b", "1:2:é", "1:2:a\nexit", "type:keyboard", "*", "x", "1:2:" + "a" * 600]
        before = [keyboard(i, "fr", "bepo") for i in plain + refused]
        self.change(keyboards=before)
        self.start()
        self.focus(GAME)
        self.until(lambda: all(self.active()[i] == ("us", "") for i in plain), 3)
        self.quiet()
        self.assertEqual({self.active()[i] for i in refused}, {("fr", "bepo")})
        self.assertEqual({c[0] for c in self.commands()}, {"input"})
        self.assertEqual({c[1] for c in self.commands()}, set(plain))
        self.assertEqual(len(self.journal().splitlines()), len(refused), self.journal())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == before, 3)

    def test_keyboard_that_takes_no_layout(self):
        self.change(keyboards=[keyboard("0:0:virtual", "fr", "", deaf=True), keyboard("1:1:A", index=2)])
        self.start()
        self.focus(GAME)
        self.until(lambda: self.active()["1:1:A"] == ("us", ""), 1)
        self.until(lambda: "0:0:virtual" in self.journal(), 3)
        self.quiet()
        calls = len(self.commands())
        self.edit("0:0:virtual")
        self.quiet()
        self.assertEqual(len(self.commands()), calls)       # given up until the game is left
        self.assertEqual(self.journal().count("0:0:virtual"), 1)

    def test_half_applied_is_undone(self):
        self.change(keyboards=[keyboard("1:1:A", "fr", "bepo")], refuse=['xkb_layout "us"'])
        self.start()
        self.focus(GAME)
        self.until(lambda: "1:1:A" in self.journal(), 3)
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo")}, 1)

    def test_nothing_follows_a_refused_step(self):
        self.change(keyboards=[keyboard("1:1:A", "fr", "bepo"), keyboard("1:2:B", index=2)], refuse=['"1:1:A" xkb_variant ""'])
        self.start()
        self.focus(GAME)
        self.until(lambda: "1:1:A" in self.journal(), 3)
        self.assertEqual(self.active(), {"1:1:A": ("fr", "bepo"), "1:2:B": ("us", "")})
        self.assertFalse([c for c in self.commands() if c[1:3] == ["1:1:A", "xkb_layout"]])      # `us` with `bepo`

    def test_after_a_reload(self):
        first = [keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")]
        self.change(keyboards=first)
        self.start()
        self.enter()
        self.quiet()
        self.change(keyboards=[keyboard("1:1:A"), keyboard("1:2:B", "fr", "bepo")])
        self.event({"change": "reload", "current": None, "old": None})      # with no event for a keyboard
        self.until(self.all_english, 2)
        self.focus("firefox")
        self.until(lambda: self.keyboards() == first, 1)


class Lock(Case):
    def lock(self):
        path = os.path.join(self.root, "lock-client")
        self.put(path, LOCK_CLIENT, 0o755)
        done = subprocess.run([path, os.path.join(self.root, "unlock")], env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        begin, end, answer = done.stdout.split(" ", 2)
        self.timely(float(begin), float(end), 1, "the answer to the lock command")
        return answer

    def unlock(self):
        self.put(os.path.join(self.root, "unlock"), "")

    def connect(self, s):
        folder = os.open(self.rt, os.O_RDONLY)
        try:
            s.connect(f"/proc/self/fd/{folder}/{SOCK}")     # short, wherever the throwaway folder is
        finally:
            os.close(folder)

    def request(self, data, wait=20):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(wait)
            self.connect(s)
            s.sendall(data)
            return s.recv(64)

    def setUp(self):
        super().setUp()
        self.before = [keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")]
        self.change(keyboards=self.before)

    def test_release_request_and_end_of_the_lock(self):
        self.start()
        self.enter()
        self.assertEqual(self.lock(), "released\n")
        self.assertEqual(self.keyboards(), self.before)     # as soon as it is answered
        self.assertEqual(self.tool("status").stdout, "on\n")
        self.event({"change": "focus", "container": {}}, {"change": "xkb_layout", "input": {}})
        self.quiet()
        self.assertEqual(self.keyboards(), self.before)     # the game still has the focus, under the lock
        calls = len(self.log())
        self.quiet(1)
        self.assertEqual(len(self.log()), calls)            # and nothing is looked at to see the end of the lock
        self.unlock()
        self.until(self.all_english, 1)

    def test_locked_out_of_a_game_then_again(self):
        self.start()
        self.focus("firefox")
        self.assertEqual(self.lock(), "released\n")
        self.focus(GAME)
        self.quiet()
        self.assertEqual(self.keyboards(), self.before)
        self.unlock()
        self.until(self.all_english, 1)
        os.unlink(os.path.join(self.root, "unlock"))
        self.assertEqual(self.lock(), "released\n")
        self.quiet()
        self.assertEqual(self.keyboards(), self.before)

    def test_answer_does_not_wait_for_the_other_parts(self):
        """With every other program taking 3 s, a call of each under way or not: the lock command waits 0.6 s in all. A
        wait for one of them would count whole in what the program spent (timely())."""
        for prog in ("makoctl", "eww", "busctl"):
            self.play(prog, slow=3)
        self.weights(slow=3)
        self.start()
        self.enter()
        for wait in (0.1, 1.5):
            self.quiet(wait)
            begin = time.monotonic()
            self.assertEqual(self.request(b"release\n"), b"released\n")
            end = time.monotonic()
            self.assertEqual(self.keyboards(), self.before)
            self.timely(begin, end, 0.5, "the answer")
            self.until(self.all_english, 1)     # nothing holds the lock: the game goes on
        self.assertEqual({line["prog"] for line in self.log()}, {"swaymsg", "systemctl", "makoctl", "eww", "busctl"})

    def test_two_lockers(self):
        self.start()
        self.enter()
        self.lock()
        self.assertEqual(self.lock(), "released\n")
        self.unlock()
        self.until(self.all_english, 1)

    def test_killed_and_started_again_under_the_lock(self):
        p = self.start()
        self.enter()
        self.lock()
        p.kill()
        p.wait()
        self.start()
        self.quiet()
        self.assertEqual(self.keyboards(), self.before)
        self.unlock()
        self.until(self.all_english, 1)

    def test_request_without_a_lock_does_not_last(self):
        self.start()
        self.enter()
        self.assertEqual(self.request(b"release\n"), b"released\n")
        self.until(self.all_english, 1)

    def test_lock_taken_while_the_program_starts(self):
        """Between the first look at the lock and the socket, a lock command finds nobody to ask: the mark that it leaves is
        seen before anything is held."""
        waits, go = (os.path.join(self.root, n) for n in ("waits", "go"))
        self.script = self.copy({"    def listen(self):\n": f"    def listen(self):\n        open({waits!r}, 'w').close()\n"
                                 f"        while not os.path.exists({go!r}):\n            time.sleep(0.01)\n"})
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.choose()
        with open(os.path.join(self.root, "journal"), "a") as err:
            self.procs.append(subprocess.Popen([self.script, "run"], env=self.env, cwd=self.root, stdout=err, stderr=err))
        self.until(lambda: os.path.exists(waits), 5)
        with open(os.path.join(self.rt, LOCKED), "a") as lock:
            os.chmod(os.path.join(self.rt, LOCKED), 0o600)
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.put(go, "")
            self.until(lambda: any("get_tree" in x["argv"] for x in self.log("swaymsg")), 5)
            self.quiet(1)
            self.assertEqual((self.commands(), self.keyboards()), ([], self.before))
        self.until(self.all_english, 1)

    def test_no_socket_no_keyboards(self):
        """A lock command that cannot ask for the layouts would find the keyboards in English (US)."""
        os.mkdir(os.path.join(self.rt, SOCK))
        self.start()
        self.focus(GAME)
        self.until(lambda: self.played("makoctl")["modes"] != ["default"], 3)       # the other parts are held
        self.quiet(1)
        self.assertEqual((self.commands(), self.keyboards()), ([], self.before))
        self.assertEqual(len(self.journal().splitlines()), 1, self.journal())
        self.assertIn("keyboards", self.journal())

    def test_request_of_another_user(self):
        """The caller's identity comes from the kernel. A copy that takes itself for another user stands for a caller that
        is one: no second user is at hand here."""
        self.script = self.copy({"if uid != os.getuid() or": "if uid != os.getuid() + 1 or"})
        self.start()
        self.enter()
        for request in (b"release\n", b"status\n"):
            try:
                self.assertEqual(self.request(request), b"")
            except (ConnectionResetError, BrokenPipeError):
                pass
        self.assertTrue(self.all_english())

    def test_waiting_for_the_end_of_the_lock_costs_nothing(self):
        p = self.start()
        self.enter()
        self.lock()
        self.until(lambda: self.desk()["modes"] == ["default"], 3)
        self.quiet(1)

        def spent():
            fields = self.read(f"/proc/{p.pid}/stat").rpartition(")")[2].split()
            return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        before = spent()
        self.quiet(1.5)
        self.assertLess(spent() - before, 0.1)
        self.unlock()
        self.until(self.all_english, 1)

    def test_end_of_the_lock_that_cannot_be_seen(self):
        self.start()
        self.enter()
        path = os.path.join(self.rt, LOCKED)
        os.unlink(path)
        os.mkdir(path)
        self.assertEqual(self.request(b"release\n"), b"released\n")
        self.quiet()
        self.assertEqual(self.keyboards(), self.before)     # not taken back under a lock that may still be there
        self.enter()

    def test_other_requests(self):
        self.start()
        self.enter()
        for data in (b"x\n", b"release", b"release\nrelease\n", b"y" * 5000, b"\n"):
            try:
                self.assertEqual(self.request(data), b"", data)     # closed with no answer
            except (ConnectionResetError, BrokenPipeError):
                pass
        silent = [socket.socket(socket.AF_UNIX) for _ in range(20)]
        for s in silent:
            self.connect(s)
        self.quiet(2.3)
        self.assertEqual(self.request(b"status\n"), b"in a game\n")     # those that say nothing are dropped
        for s in silent:
            s.close()

    def test_answer_when_the_layouts_are_not_back(self):
        self.start()
        self.enter()
        self.change(refuse=["xkb_switch_layout"])
        self.assertEqual(self.request(b"release\n", 10), b"failed\n")


class Failure(Case):
    def setUp(self):
        super().setUp()
        self.before = [keyboard("1:1:A", index=2), keyboard("1:2:B", "fr", "bepo")]
        self.change(keyboards=self.before)

    def test_each_part_fails_alone(self):
        bad = ('class Bad(Part):\n    name = "bad"\n    def hold(self, state): raise KeyError("x")\n'
               '    def release(self, final=False): raise KeyError("y")\n\n\nPARTS = [Bad, ')
        self.script = self.copy({"PARTS = [": bad})
        p = self.start()
        self.focus(GAME)
        self.until(self.all_english, 1)
        self.until(lambda: self.desk() == self.PLAYING, 3)
        self.until(lambda: "ink-game-mode: bad: KeyError: 'x'" in self.journal(), 1)
        self.assertEqual(self.journal().count("ink-game-mode: bad: KeyError: 'x'"), 1, self.journal())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        self.enter()
        p.terminate()
        self.assertEqual(p.wait(10), 1)
        self.assertEqual(self.keyboards(), self.before)
        self.assertEqual(self.desk(), self.BEFORE)

    def test_every_other_program_absent(self):
        """Each part whose program is not there says so in one line that names it; the keyboards do not notice."""
        for prog in ("makoctl", "eww", "busctl"):
            self.play(prog, absent=True)
        self.weights(absent=True)
        self.change(refuse=["get_outputs"])
        self.start()
        self.enter()
        for part in ("notifications", "widgets", "containers", "power profile", "screen"):
            self.until(lambda: f"ink-game-mode: {part}: " in self.journal(), 2, part)
        self.quiet(1.2)
        self.assertEqual(len(self.journal().splitlines()), 5, self.journal())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        self.until(lambda: self.record() is None, 3)

    def test_slow_programs_do_not_delay_the_keyboards(self):
        for prog in ("makoctl", "eww", "busctl"):
            self.play(prog, slow=20)
        self.start()
        for _ in range(2):
            self.enter(1)
            self.focus("firefox")
            self.until(lambda: self.keyboards() == self.before, 1)

    def test_killed_at_every_call(self):
        """As test_killed_at_every_request, for the calls of every part: whatever was asked for last, `restore` puts all
        of it back."""
        for leaving in (False, True):
            for nth in range(1, 13):
                self.change(keyboards=self.before, tree=tree(empty_focus=True))
                armed = os.path.join(self.root, "armed")
                self.script = self.copy({
                    "LINGER = 2 ": "LINGER = 0 ",
                    "def call(args, timeout=CALL_TIMEOUT, errors=False):\n":
                    "DONE = []\ndef call(args, timeout=CALL_TIMEOUT, errors=False):\n    out = called(args, timeout, errors)\n"
                    f"    if os.path.exists({armed!r}):\n        DONE.append(1)\n        if len(DONE) == {nth}:\n"
                    "            os.kill(os.getpid(), 9)\n    return out\n\n\n"
                    "def called(args, timeout, errors):\n"})
                if not leaving:
                    self.put(armed, "")
                p = self.start()
                self.focus(GAME)
                if leaving:
                    self.until(lambda: self.desk() == self.PLAYING, 4)
                    self.put(armed, "")
                    self.focus("firefox")
                self.until(lambda: p.poll() is not None or
                           (self.desk() == self.BEFORE and self.record() is None if leaving else self.desk() == self.PLAYING), 5)
                self.quiet(0.1)
                os.unlink(armed)
                p.kill()
                p.wait()
                self.assertEqual(self.tool("restore").returncode, 0, self.journal())
                calls = len(self.log())
                self.assertEqual(self.tool("restore").returncode, 0)        # again: nothing is left to do
                self.assertEqual(len(self.log()), calls)
                self.assertEqual((self.keyboards(), self.desk()), (self.before, self.BEFORE), (leaving, nth))
                self.assertIsNone(self.record())

    def test_tries_are_counted(self):
        """What keeps failing is tried again as often as RETRIES says, then only at the next event."""
        self.script = self.copy({"RETRIES = (1, 2, 4, 8, 16)": "RETRIES = (0.1, 0.1, 0.1)"})
        self.change(refuse=["get_inputs"])
        self.play("busctl", refuse=True)
        self.start()
        self.focus(GAME)
        self.until(lambda: "ink-game-mode: power profile: " in self.journal(), 2)
        self.quiet(2)
        tries = lambda: (len([x for x in self.log("swaymsg") if "get_inputs" in x["argv"]]),
                         self.power.held())
        before = tries()
        self.assertGreaterEqual(min(before), 4)
        self.quiet(1.5)
        self.assertEqual(tries(), before)
        self.change(refuse=[])
        self.focus(GAME)
        self.until(self.all_english, 1)

    def test_refused_part_is_tried_again(self):
        self.change(refuse=["get_inputs"])
        self.start()
        self.focus(GAME)
        self.until(lambda: "ink-game-mode: keyboards: " in self.journal(), 1)
        self.change(refuse=[])
        self.until(self.all_english, 5)
        self.change(refuse=["xkb_switch_layout"])
        self.focus("firefox")
        self.until(lambda: "refused" in self.journal(), 3)
        self.assertEqual(self.active()["1:2:B"], ("fr", "bepo"))        # one keyboard refused, the other is back
        self.change(refuse=[])
        self.until(lambda: self.keyboards() == self.before, 5)
        self.until(lambda: self.kept() is None, 1)

    def test_window_manager_absent(self):
        os.unlink(os.path.join(self.bin, "swaymsg"))
        self.choose()
        self.assertEqual(self.tool("run").returncode, 1)
        self.assertEqual(self.tool("windows").returncode, 1)

    def test_events_that_end_are_asked_for_again(self):
        self.start()
        self.enter()
        commands = len(self.commands())
        self.event("end")
        self.until(lambda: len([x for x in self.log("swaymsg") if "subscribe" in x["argv"]]) == 2, 2)
        self.quiet(0.3)
        self.assertEqual(len(self.commands()), commands)        # the keyboards did not move meanwhile
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)

    def test_off_and_end_of_session_put_back(self):
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            p = self.start()
            self.enter()
            p.send_signal(number)
            self.assertEqual(p.wait(10), 0)
            self.assertEqual(self.keyboards(), self.before)
            self.assertIsNone(self.record())
            self.focus("firefox")
        self.tool("on")
        self.enter(3)
        self.tool("off")
        self.assertEqual(self.keyboards(), self.before)

    def test_killed_in_a_game(self):
        p = self.start()
        self.enter()
        p.kill()
        p.wait()
        self.assertTrue(self.all_english())
        self.assertEqual(self.tool("restore").returncode, 0)        # what the unit runs after every stop
        self.assertEqual(self.keyboards(), self.before)
        self.assertIsNone(self.record())
        # held again by the next program: the former layouts are the record's, not those seen now
        self.focus("firefox")
        p = self.start()
        self.enter()
        p.kill()
        p.wait()
        p = self.start()
        self.quiet()
        self.assertTrue(self.all_english())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        # killed, and the game has lost the focus when it starts again
        self.enter()
        p.kill()
        p.wait()
        self.change(tree=tree(empty_focus=True))
        self.start()
        self.until(lambda: self.keyboards() == self.before, 2)

    def test_killed_at_every_request(self):
        """The program is killed right after each of its requests in turn, on the way in and on the way out: `restore`
        always finds the way back."""
        before = [keyboard("1:1:A", index=2), keyboard("1:4:D", "fr,de", "bepo,nodeadkeys", index=1)]
        for leaving in (False, True):
            for nth in range(1, 6):
                self.change(keyboards=before, tree=tree(empty_focus=True), refuse=[])
                self.put(os.path.join(self.root, "log"), "")
                armed = os.path.join(self.root, "armed")
                # the copy ends itself once its nth request is done
                self.script = self.copy({
                    "    def request(asked):\n": "    def request(asked):\n        out = Keyboards.requested(asked)\n        SENT.append(1)\n"
                    f"        if len(SENT) == {nth + (2 if leaving else 0)} and os.path.exists({armed!r}):\n"
                    "            os.kill(os.getpid(), 9)\n        return out\n\n    @staticmethod\n    def requested(asked):\n",
                    "PARTS = [": "SENT = []\nPARTS = ["})
                if not leaving:
                    self.put(armed, "")
                p = self.start()
                self.focus(GAME)
                if leaving:
                    self.until(self.all_english, 2, own=True)
                    self.put(armed, "")
                    self.focus("firefox")
                    done =lambda: self.keyboards() == before and self.record() is None
                else:
                    done = self.all_english
                self.until(lambda: p.poll() is not None or done(), 3, own=True)
                self.quiet(0.2)
                killed = p.poll() is not None
                os.path.exists(armed) and os.unlink(armed)
                if not killed:
                    p.kill()
                    p.wait()
                self.assertEqual(self.tool("restore").returncode, 0)
                self.assertEqual(self.keyboards(), before, (leaving, nth))
                self.assertNotIn("NO SUCH KEYMAP", json.dumps(self.commands()), (leaving, nth))
                if nth <= (4 if leaving else 2):      # the number of requests that each way takes
                    self.assertTrue(killed, (leaving, nth))

    def alone(self, env):
        """The program of the unit when the window manager answers nothing, once it ended or looks for another one."""
        self.choose()
        self.change(refuse=["get_", "input"])
        with open(os.path.join(self.root, "journal"), "a") as err:
            p = subprocess.Popen([self.script, "run"], env={**self.env, **env}, cwd=self.root, stdin=subprocess.DEVNULL,
                                 stdout=err, stderr=err)
        self.procs.append(p)
        end = time.monotonic() + 30
        while p.poll() is None and not self.asked_environment() and time.monotonic() < end:
            self.event("end")       # each subscription ends as soon as it is there
            time.sleep(0.1)
        return p

    def asked_environment(self):
        return len([x for x in self.log("systemctl") if x["argv"] == ["--user", "show-environment"]])

    def test_end_without_a_window_manager(self):
        """The status that keeps the unit from being started again (test_game_lock.py, class Unit) is given only when no
        window manager is left; every other end that nobody asked for is a failure."""
        self.assertIn("\nNEW_SESSION = 10 ", self.read(self.script))
        self.script = self.copy({"\nNEW_SESSION = 10 ": "\nNEW_SESSION = 2 "})
        old, env = self.listening("wm1")
        old.close()
        gone = f"TEST_WM_SOCKET={env['TEST_WM_SOCKET']}\n"
        for text in ("", gone, "TEST_WM_SOCKET=\n", "TEST_WM_SOCKET=wm2\n", "OTHER=/proc/self/cwd/wm2\n"):
            self.put(os.path.join(self.root, "environment"), text)
            self.put(os.path.join(self.root, "log"), "")
            if text and not os.path.exists(os.path.join(self.root, "wm2")):
                self.listening("wm2")
            p = self.alone(env)
            self.assertEqual(p.wait(20), 69, repr(text))
            self.assertIn(self.asked_environment(), range(1, 5))        # it looked, and not without a pause
            self.assertFalse(self.held())

    def test_window_manager_of_a_new_session(self):
        # the session names its window manager while the program that found the former one gone waits
        old, env = self.listening("wm1")
        old.close()
        p = self.alone(env)
        self.until(lambda: self.asked_environment() > 0, 10)
        self.assertIsNone(p.poll())
        self.assertFalse(self.held())       # nothing is kept from the unit's `restore` or from `off` meanwhile
        _, new = self.listening("wm2")
        self.put(os.path.join(self.root, "environment"), f"TEST_WM_SOCKET={new['TEST_WM_SOCKET']}\n")
        self.assertEqual(p.wait(20), 1)     # started again by the unit, with the new environment

    def test_stop_while_waiting_for_a_session(self):
        self.assertIn("\nNEW_SESSION = 10 ", self.read(self.script))
        self.script = self.copy({"\nNEW_SESSION = 10 ": "\nNEW_SESSION = 3600 "})
        old, env = self.listening("wm1")
        old.close()
        p = self.alone(env)
        self.until(lambda: self.asked_environment() > 0, 10)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(20), -signal.SIGTERM)

    def test_stop_while_things_are_put_back(self):
        """The window manager is gone, and the stop comes before the search for another one: there is none then."""
        manager, env = self.listening("wm1")
        p = self.start(env)
        self.enter()
        self.until(lambda: self.desk() == self.PLAYING, 10)
        self.play("makoctl", slow=1)
        manager.close()
        self.change(refuse=["get_", "input"])
        self.event("end")
        self.until(lambda: "sends no events" in self.journal(), 10)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(self.asked_environment(), 0)
        self.assertIsNone(self.record())

    def test_window_manager_that_sends_no_events(self):
        # it is there: the program is to be started again, and nobody waits for another one
        _, env = self.listening("wm1")
        p = self.alone(env)
        self.assertEqual(p.poll(), 1)
        self.assertEqual(self.asked_environment(), 0)

    def test_record_of_another_window_manager(self):
        first, env = self.listening("wm1")
        p = self.start(env)
        self.enter()
        self.until(lambda: self.desk() == self.PLAYING, 3)
        p.kill()
        p.wait()
        # the notification and widget programs end with the session; the service manager may not
        self.play("makoctl", modes=["default"])
        self.play("eww", vars={"game": "false"})
        _, env2 = self.listening("wm2")
        now = self.keyboards()
        self.assertEqual(self.tool("restore", env=env2).returncode, 0)
        self.assertEqual(self.keyboards(), now)     # a new window manager has its own layouts
        self.assertIsNone(self.record())
        self.assertEqual({**self.desk(), "screen": None}, {**self.BEFORE, "screen": None})      # the rest is put back
        # the window manager ended: nothing of it is left to put back, and the program ends for good
        self.change(keyboards=self.before, tree=tree(empty_focus=True), outputs=[screen()])
        p = self.start(env)
        self.enter()
        self.until(lambda: self.desk() == self.PLAYING, 3)
        first.close()
        self.change(refuse=["get_", "input"])
        self.event("end")
        self.assertEqual(p.wait(30), 69)
        self.assertIsNone(self.record())
        self.assertEqual({**self.desk(), "screen": None}, {**self.BEFORE, "screen": None})

    def test_no_privileged_call(self):
        self.tool("on")
        self.enter(3)
        self.until(lambda: self.desk() == self.PLAYING, 3)
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        self.tool("windows")
        self.tool("status")
        self.tool("off")
        self.assertEqual({line["prog"] for line in self.log()}, {"swaymsg", "systemctl", "makoctl", "eww", "busctl"})
        self.assertTrue(all(line["argv"][0] == "--user" for line in self.log("systemctl")))
        # of the one system service it speaks to, nothing is set: its performance profile is held, then let go
        self.assertEqual({line["argv"][1] for line in self.log("busctl")}, {"get-property"})
        service = ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles")
        bus = ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus")
        rules = ("type='signal',sender='net.hadess.PowerProfiles',interface='net.hadess.PowerProfiles',member='ProfileReleased'",
                 "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',"
                 "arg0='net.hadess.PowerProfiles'")
        self.assertEqual(self.power.asked[:5], [
            (*bus, "Hello"), *((*bus, "AddMatch", rule) for rule in rules),
            (*service, "HoldProfile", "performance", "a game is open", "ink-game-mode"),
            (*service, "ReleaseProfile", 4000000001)])

    def test_record_only_in_the_runtime_folder(self):
        def files():
            return {os.path.relpath(os.path.join(d, f), self.root) for top in (self.home, self.rt) for d, _, names in os.walk(top) for f in names}
        self.start()
        self.enter()
        self.until(lambda: self.desk() == self.PLAYING, 3)
        names = (RECORD, INSTANCE, LOCKED, SOCK, "ink-game-mode.quiet")
        self.assertEqual(files(), {"home/.config/ink/game-mode", "home/.config/mako/config"} | {f"rt/{n}" for n in names})
        for name in names:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.rt, name)).st_mode) & 0o077, 0, name)

    def test_unusable_runtime_folder(self):
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.choose()
        link = os.path.join(self.root, "link")
        os.symlink(self.rt, link)
        for path in ("", "rt", link, link + "/", self.rt + "/.", self.root + "/absent"):
            done = self.tool("run", env={"XDG_RUNTIME_DIR": path})
            self.assertEqual(done.returncode, 1, path)
            self.assertIn("runtime folder", done.stderr)
        for mode in (0o777, 0o770, 0o720, 0o702):
            os.chmod(self.rt, mode)
            done = self.tool("run")
            self.assertEqual(done.returncode, 1, oct(mode))
            self.assertIn("runtime folder", done.stderr)
        os.chmod(self.rt, 0o700)
        # a folder of another user: one of the system, as this program sees its owner
        self.assertNotEqual(os.stat("/usr").st_uid, os.getuid())
        self.assertIn("no usable runtime folder", self.tool("run", env={"XDG_RUNTIME_DIR": "/usr"}).stderr)
        self.assertEqual(self.commands(), [])
        self.assertEqual(os.listdir(self.rt), [])

    def test_record_that_cannot_be_written_or_read(self):
        # no record, no change
        os.mkdir(os.path.join(self.rt, RECORD + ".tmp"))
        p = self.start()
        self.focus(GAME)
        self.until(lambda: "record" in self.journal(), 1)
        self.quiet()
        self.assertEqual(self.commands(None), [])
        self.assertEqual(self.desk(), self.BEFORE)
        os.rmdir(os.path.join(self.rt, RECORD + ".tmp"))
        self.until(self.all_english, 5)
        p.kill()
        p.wait()
        # a link, another user's bits, nonsense: dropped and said, never followed
        target = os.path.join(self.root, "target")
        self.put(target, "keep")
        path = os.path.join(self.rt, RECORD)
        for text, mode in (("nonsense", 0o600), ('{"version": 2, "parts": {}}', 0o600), ("[" * 100000, 0o600), ('{"version": 1, "parts": {}}', 0o666)):
            self.put(path, text, mode)
            self.assertEqual(self.tool("restore").returncode, 1, text[:30])
            self.assertFalse(os.path.lexists(path))
        os.unlink(path) if os.path.lexists(path) else None
        os.symlink(target, path)
        self.assertEqual(self.tool("restore").returncode, 1)
        self.assertEqual(self.read(target), "keep")
        os.mkdir(path)
        self.assertEqual(self.tool("restore").returncode, 1)
        os.rmdir(path)
        for devices in ({"1:1:A": {"names": [ENGLISH, 3], "index": 0}}, {"*": {"names": [AZERTY], "index": 0}}, ["1:1:A"],
                        {'1:1:A" xkb_layout de; exit': {"names": [BEPO], "index": 0, "replaced": True}}):
            commands = len(self.commands())
            self.put(path, json.dumps({"version": 1, "parts": {"keyboards": {"wm": "", "devices": devices}}}))
            self.assertEqual(self.tool("restore").returncode, 0)
            self.assertEqual(len(self.commands()), commands)

    def test_one_program_at_a_time(self):
        self.start()
        self.enter()
        done = self.tool("run")
        self.assertEqual(done.returncode, 1)
        self.assertIn("another", done.stderr)
        self.assertEqual(self.tool("restore").returncode, 1)
        self.assertTrue(self.all_english())


class Idle(Case):
    CHANGES = {"LOOK_SPAN = 30 ": "LOOK_SPAN = 2 ", "LOOK_EVERY = 1\n": "LOOK_EVERY = 0.25\n"}

    def test_idle_makes_no_call(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)], tree=tree(window(cls="firefox", focused=True)))
        self.start()
        self.quiet(0.5)
        calls = len(self.log())
        self.quiet(1)
        self.assertEqual(len(self.log()), calls)        # no focus event since the start
        self.focus("firefox")
        self.quiet(1)
        self.assertGreater(len(self.log()), calls + 1)
        self.quiet(1.6)
        calls = len(self.log())
        self.event({"change": "title", "container": {}}, {"change": "xkb_layout", "input": {}}, {"change": "urgent", "container": {}})
        self.quiet(1.5)
        self.assertEqual(len(self.log()), calls)
        # a recognised window ends the looks at once
        self.enter()
        self.quiet(1.5)
        calls = len(self.log())
        self.quiet(1)
        self.assertEqual(len(self.log()), calls)

    def test_class_given_at_the_end_of_the_span(self):
        self.change(keyboards=[keyboard("1:1:A", index=2)])
        self.start()
        self.focus("")
        self.quiet(1.8)
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.until(self.all_english, 1)


class Screen(Case):
    CHANGES = {"CHECK = 2 ": "CHECK = 0.6 ", "SETTLE = 1.5 ": "SETTLE = 0.3 ", "LINGER = 2 ": "LINGER = 0.5 ",
               "LOOK_BACK = 0.4 ": "LOOK_BACK = 0.1 "}
    FAST = (239984, True)

    def play_on(self, name="DP-1", seconds=2):
        self.focus(GAME)
        self.until(lambda: self.shows(name) == self.FAST, seconds)

    def test_highest_rate_at_the_same_size(self):
        self.start()
        self.play_on()
        self.assertEqual(self.outputs()["DP-1"]["mode"], [3440, 1440, 239984])       # not the 360 Hz of the smaller size
        self.quiet(1)
        self.assertEqual(len(self.commands("output")), 1)

    def test_screen_that_needs_nothing(self):
        custom = {"mode": [3000, 1000, 75000]}      # a size of the person's own, that the screen does not offer
        for o in (screen(rate=239984, sync=True), screen(syncs=False, **custom), screen(rate=239984, syncs=False)):
            self.change(outputs=[o], tree=tree(empty_focus=True))
            p = self.start()
            self.focus(GAME)
            self.quiet()
            self.focus("firefox")
            self.quiet()
            self.assertEqual(self.commands("output"), [])
            p.terminate()
            self.assertEqual(p.wait(10), 0)

    def test_variable_refresh_only_when_supported(self):
        self.change(outputs=[screen(syncs=False)])
        p = self.start()
        self.focus(GAME)
        self.until(lambda: self.shows() == (239984, False), 2)
        self.quiet()
        p.terminate()
        p.wait(10)
        self.change(outputs=[screen(syncs=None)], tree=tree(empty_focus=True))      # one that does not say
        self.start()
        self.focus(GAME)
        self.until(lambda: self.shows() == (239984, False), 2)
        self.quiet()
        self.assertNotIn("adaptive_sync", json.dumps(self.commands("output")))
        self.assertEqual(self.journal(), "")

    def test_kept_while_the_game_is_open(self):
        self.start()
        self.play_on()
        self.change(tree=tree(window(cls=GAME), window(app_id="firefox", focused=True)))
        self.event({"change": "focus", "container": {}})
        self.quiet(1.5)
        self.assertEqual(self.shows(), self.FAST)
        self.assertEqual(len(self.commands("output")), 1)

    def test_kept_while_the_game_is_minimised(self):
        game = window(cls=GAME, focused=True)
        self.start()
        self.change(tree=screens(DP_1=[game]))
        self.event({"change": "focus", "container": {}})
        self.until(lambda: self.shows() == self.FAST, 2)
        self.change(tree=screens(hidden=[{**game, "focused": False}], DP_1=[window(app_id="foot", focused=True)]))
        self.event({"change": "focus", "container": {}})
        self.quiet(1.5)
        self.assertEqual(len(self.commands("output")), 1)
        self.change(tree=screens(DP_1=[window(app_id="foot", focused=True)]))
        self.event({"change": "close", "container": {}})
        self.until(lambda: self.shows() == (60000, False), 5)

    def test_put_back_after_the_last_window(self):
        for former in (screen(rate=59973, sync=True), screen(mode=[3440, 1440, 75000]), screen()):
            if former == screen():
                self.script = self.copy({new: old for old, new in self.CHANGES.items()})        # with the real delays
            self.change(outputs=[former], tree=tree(empty_focus=True))
            p = self.start()
            self.play_on()
            two = tree(window(cls=GAME), window(cls="steam_app_7"), window(app_id="foot", focused=True))
            self.change(tree=two)
            self.event({"change": "new", "container": {}}, {"change": "focus", "container": {}})
            self.quiet(0.3)
            self.change(tree=tree(window(cls=GAME), window(app_id="foot", focused=True)))
            self.event({"change": "close", "container": {}})
            self.quiet(2.5 if former == screen() else 0.8)
            self.assertEqual(self.shows(), self.FAST)       # one is still open
            self.change(tree=tree(window(app_id="foot", focused=True)))
            self.event({"change": "close", "container": {}})
            self.until(lambda: self.outputs()["DP-1"] == former, 5)
            self.until(lambda: self.record() is None, 1)
            p.terminate()
            self.assertEqual(p.wait(10), 0)

    def test_game_that_opens_another_window(self):
        """A launcher closes, the game opens: the screen does not go back and forth."""
        self.start()
        self.play_on()
        self.change(tree=tree(empty_focus=True))
        self.event({"change": "close", "container": {}})
        self.quiet(0.2)
        self.focus("steam_app_7")
        self.quiet(1)
        self.assertEqual(len(self.commands("output")), 1)

    def test_game_that_opens_while_the_screen_is_put_back(self):
        self.script = self.copy({"SETTLE = 0.3 ": "SETTLE = 9 ", "LOOK_BACK = 0.1 ": "LOOK_BACK = 0.5 "})
        self.start()
        self.play_on()
        self.quiet(1)
        self.change(tree=tree(empty_focus=True))
        self.event({"change": "close", "container": {}})
        self.until(lambda: self.shows() == (60000, False), 3)
        self.play_on()

    def test_game_moved_to_another_screen(self):
        self.change(outputs=[screen(), screen("HDMI-A-1", rate=59973)])
        self.start()
        game = window(cls=GAME, focused=True)
        for first, second in (("DP-1", "HDMI-A-1"), ("HDMI-A-1", "DP-1")) * 2:
            self.change(tree=screens(**{first.replace("-", "_"): [game]}))
            self.event({"change": "move", "container": {}})
            self.until(lambda: self.shows(first) == self.FAST, 2)
            self.until(lambda: self.shows(second) == (60000 if second == "DP-1" else 59973, False), 5)
        self.focus("firefox")
        self.until(lambda: self.shows("HDMI-A-1") == (59973, False) and self.shows() == (60000, False), 5)

    def test_refused_rate_not_asked_again(self):
        self.change(outputs=[screen(rejects=[239984])])
        self.start()
        self.focus(GAME)
        self.until(lambda: "DP-1 does not take 239.984 Hz" in self.journal(), 3)
        self.until(lambda: self.shows() == (60000, True), 1)
        self.quiet(1)
        fast = lambda: [c for c in self.commands("output") if "3440x1440@239.984Hz" in c]
        self.assertEqual(len(fast()), 1)
        for name in ("firefox", GAME):      # focus, reload, plug: not asked again while a game window is open
            self.change(tree=tree(window(cls=GAME, focused=name == GAME), window(app_id="foot", focused=name != GAME)))
            self.event({"change": "focus", "container": {}}, {"change": "reload"}, {"change": "unspecified"})
            self.quiet(1)
        self.assertEqual((len(fast()), self.shows()), (1, (60000, True)))
        self.assertEqual(self.journal().count("does not take"), 1)
        self.focus("firefox")
        self.until(lambda: self.shows() == (60000, False), 5)
        self.until(lambda: self.record() is None, 1)
        self.focus(GAME)
        self.until(lambda: len(fast()) == 2, 2)

    def test_refused_rate_not_asked_again_after_a_restart(self):
        """R-23 lasts until every game window is closed, whatever becomes of the program: killed alone, or killed and then
        put back by `restore` as its unit does."""
        fast = lambda: [c for c in self.commands("output") if "3440x1440@239.984Hz" in c]
        for restore in (False, True):
            with self.subTest(restore=restore):
                self.change(outputs=[screen(rejects=[239984])])
                self.put(os.path.join(self.root, "log"), "")
                self.put(os.path.join(self.root, "journal"), "")
                p = self.start()
                self.focus(GAME)
                self.until(lambda: "DP-1 does not take 239.984 Hz" in self.journal(), 3)
                self.until(lambda: self.shows() == (60000, True), 1)
                self.quiet(0.3)
                for _ in range(2):
                    p.kill()
                    p.wait()
                    for _ in range(2 * restore):        # twice: it may be run again
                        self.assertEqual(self.tool("restore").returncode, 0)
                        self.assertEqual(self.shows(), (60000, False))
                    p = self.start()
                    self.until(lambda: self.shows() == (60000, True), 2)
                    self.quiet(1)
                    self.assertEqual(len(fast()), 1)
                self.focus("firefox")
                self.until(lambda: self.record() is None, 5)
                self.focus(GAME)
                self.until(lambda: len(fast()) == 2, 2)     # a new game: asked for again
                p.terminate()
                p.wait(10)
                self.assertIsNone(self.record())
                self.focus(None)

    def test_refusal_of_a_game_that_is_over_is_forgotten(self):
        """Killed; the game closes and another opens before the restart."""
        for restore in (False, True):
            with self.subTest(restore=restore):
                self.change(outputs=[screen(rejects=[239984])])
                self.put(os.path.join(self.root, "journal"), "")
                p = self.start()
                self.change(tree=tree(window(cls=GAME, focused=True, number=71)))
                self.event({"change": "focus", "container": {}})
                self.until(lambda: "DP-1 does not take 239.984 Hz" in self.journal(), 3)
                self.until(lambda: self.shows() == (60000, True), 1)
                self.quiet(0.3)
                p.kill()
                p.wait()
                if restore:
                    self.assertEqual(self.tool("restore").returncode, 0)
                self.set_output(rejects=[])
                self.change(tree=tree(window(cls="steam_app_7", focused=True, number=72)))
                p = self.start()
                self.until(lambda: self.shows() == (239984, True), 3)
                p.terminate()
                p.wait(10)
                self.focus(None)

    def test_refusals_end_with_the_game_even_when_it_cannot_be_put_back(self):
        self.change(outputs=[screen(rejects=[239984])])
        self.start()
        self.focus(GAME)
        self.until(lambda: "DP-1 does not take 239.984 Hz" in self.journal(), 3)
        self.until(lambda: self.shows() == (60000, True), 1)
        self.change(refuse=["adaptive_sync off"])
        self.focus("firefox")
        self.until(lambda: "the former settings of DP-1 were refused" in self.journal(), 12)
        self.until(lambda: self.kept("screen")["refused"] == [], 1)
        self.assertIn("DP-1", self.kept("screen")["screens"])
        self.set_output(rejects=[])
        self.focus(GAME)
        self.until(lambda: self.shows() == (239984, True), 3)

    def test_refused_variable_refresh(self):
        self.change(outputs=[screen(unsynced=True)])
        self.start()
        self.focus(GAME)
        self.until(lambda: "does not take the variable refresh" in self.journal(), 3)
        asked = len(self.commands("output"))
        self.event({"change": "unspecified"})
        self.quiet(1)
        self.assertEqual((len(self.commands("output")), self.shows()), (asked, (239984, False)))

    def test_only_rate_and_variable_refresh_are_sent(self):
        self.change(outputs=[screen(), screen("HDMI-A-1", rate=59973)])
        p = self.start()
        self.play_on()
        self.quiet(0.3)
        self.set_output(mode=[3440, 1440, 60000], sync=False)
        self.until(lambda: self.shows() == self.FAST, 3)
        self.focus("firefox")
        self.until(lambda: self.shows() == (60000, False), 5)
        self.play_on()
        p.terminate()
        p.wait(10)
        self.assertEqual(self.shows(), (60000, False))
        for command in self.commands("output"):
            self.assertRegex(" ".join(command), r"^output DP-1( mode 3440x1440@\d+\.\d{3}Hz)?( adaptive_sync (on|off))?$")

    def test_size_changed_by_the_person_stays(self):
        self.start()
        self.play_on()
        self.quiet(0.3)
        self.set_output(mode=[1920, 1080, 360000])
        self.focus("firefox")
        self.until(lambda: self.record() is None, 5)
        self.assertEqual(self.outputs()["DP-1"]["mode"], [1920, 1080, 360000])

    def test_set_again_by_another_program(self):
        """The screen profile of the person comes back at a reload: held again; again and again: left, and said once."""
        self.start()
        self.play_on()
        self.quiet(0.3)
        for _ in range(3):
            self.set_output(mode=[3440, 1440, 60000], sync=False)
            self.until(lambda: self.shows() == self.FAST, 3)
            self.quiet(0.3)
        for _ in range(3):
            self.set_output(mode=[3440, 1440, 60000], sync=False)
            self.quiet(1)
        self.assertEqual(self.shows(), (60000, False))
        self.assertEqual(len(self.commands("output")), 4)
        self.assertEqual(self.journal().count("another program"), 1, self.journal())

    def test_set_again_just_after_its_own_change(self):
        """A screen that took the rate, then lost it to another program within moments, is no screen that refuses."""
        self.script = self.copy({"CHECK = 0.6 ": "CHECK = 2 ", "LOOK_BACK = 0.1 ": "LOOK_BACK = 1.5 "})
        self.start()
        self.play_on()
        self.quiet(0.5)
        self.set_output(mode=[3440, 1440, 60000], sync=False)
        self.until(lambda: self.shows() == self.FAST, 3)
        self.assertEqual(self.journal(), "")

    def test_reload_that_forgets_the_settings(self):
        self.start()
        self.play_on()
        self.quiet(0.3)
        self.change(outputs=[screen()])
        self.event({"change": "reload"})
        self.until(lambda: self.shows() == self.FAST, 3)

    def test_screen_unplugged_in_the_game(self):
        self.start()
        self.play_on()
        self.quiet(0.3)
        self.set_output(unplugged=True)
        self.focus("firefox")
        self.until(lambda: self.record() is None, 5)
        self.assertEqual(self.shows(), (60000, False))      # what it has when it comes back

    def test_former_settings_refused(self):
        p = self.start()
        self.play_on()
        self.quiet(0.3)
        self.set_output(rejects=[60000])
        self.focus("firefox")
        self.until(lambda: "the former settings of DP-1 were refused" in self.journal(), 5)
        asked = len(self.commands("output"))
        self.quiet(1.5)
        self.assertEqual(len(self.commands("output")), asked)
        self.set_output(rejects=[])
        self.assertEqual(self.record()["parts"]["screen"]["screens"]["DP-1"]["rate"], 60000)
        p.terminate()       # tried again at the end
        self.assertEqual(p.wait(10), 0)
        self.assertEqual((self.shows(), self.record()), ((60000, False), None))

    def test_hostile_names(self):
        for name in ('DP-1" mode 1x1; exit', "*", "-", "--", "a b", "DP;exit", "DP-1\nexit", "$mod", "é", "D" * 100, ""):
            self.put(os.path.join(self.root, "journal"), "")
            self.change(outputs=[screen(name)], tree={"type": "root", "nodes": [
                {"type": "output", "name": name, "nodes": [window(cls=GAME, focused=True)], "floating_nodes": []}]})
            p = self.start()
            self.until(lambda: "ink-game-mode: screen: " in self.journal(), 2, repr(name))
            p.terminate()
            p.wait(10)
            self.assertEqual(self.commands("output"), [])
            self.assertEqual(len(self.journal().splitlines()), 1)
        path = os.path.join(self.rt, RECORD)
        good = {"width": 3440, "height": 1440, "rate": 60000, "listed": True, "sync": False}
        for entries in ({"*": good}, {'DP-1" exit': good}, {"DP-1": {**good, "rate": "60 exit"}}, {"DP-1": {**good, "width": -1}}, ["DP-1"],
                        {"DP-1": {**good, "sync": "on; exit"}}, {"DP-1": 3}):
            self.put(path, json.dumps({"version": 1, "parts": {"screen": {"wm": "", "screens": entries}}}))
            self.assertEqual(self.tool("restore").returncode, 0)
            self.assertEqual(self.commands("output"), [])

    def test_killed_and_started_again(self):
        self.start().kill()
        p = self.start()
        self.play_on()
        p.kill()
        p.wait()
        asked = len(self.commands("output"))
        self.change(refuse=["get_tree"])
        self.start()            # nothing is put back before it is known that no game is open
        self.event({"change": "unspecified"})
        self.quiet(1)
        self.change(refuse=[])
        self.quiet(1)           # the game is still open: what it had is the record's, not what is seen now
        self.assertEqual((self.shows(), len(self.commands("output"))), (self.FAST, asked))
        self.focus("firefox")
        self.until(lambda: self.shows() == (60000, False), 5)


class Desktop(Case):
    def modes(self):
        return self.played("makoctl")["modes"]

    def test_notifications_silenced(self):
        self.start()
        self.focus(GAME)
        self.until(lambda: self.modes() == ["default", "ink-game"], 2)
        self.focus("steam_app_7")       # another game: once is enough
        self.quiet()
        self.assertEqual(self.modes(), ["default", "ink-game"])
        self.focus("firefox")
        self.until(lambda: self.modes() == ["default"], 2)
        self.assertLessEqual({tuple(x["argv"][:2]) for x in self.log("makoctl")},
                             {("mode",), ("mode", "-a"), ("mode", "-r"), ("reload",)})
        # that mode is one that the image defines, and that shows nothing
        self.assertRegex(self.read(MAKO), r"(?m)^\[mode=ink-game\]\ninvisible=1$")

    def test_silence_added_once_across_a_restart(self):
        p = self.start()
        self.focus(GAME)
        self.until(lambda: "ink-game" in self.modes(), 2)
        p.kill()
        p.wait()
        calls = len(self.log("makoctl"))
        self.start()
        self.until(lambda: len(self.log("makoctl")) > calls, 2)
        self.quiet(0.3)
        self.assertEqual(self.modes(), ["default", "ink-game"])
        self.focus("firefox")
        self.until(lambda: self.modes() == ["default"], 2)

    def test_silence_of_the_person_kept(self):
        """R-26: chosen before the game, during it, or taken away during it: what the person's switch says stays."""
        dnd = "do-not-disturb"
        for before, during in ((True, None), (False, True), (True, False), (False, None)):
            with self.subTest(before=before, during=during):
                self.play("makoctl", modes=["default", *[dnd] * before])
                p = self.start()
                self.focus(GAME)
                self.until(lambda: "ink-game" in self.modes(), 2)
                self.quiet(0.3)
                if during is not None:
                    self.play("makoctl", modes=[m for m in self.modes() if m != dnd] + [dnd] * during)
                wanted = {"default", *[dnd] * (before if during is None else during)}
                self.focus("firefox")
                self.until(lambda: set(self.modes()) == wanted, 2)
                # after a kill too
                self.focus(GAME)
                self.until(lambda: "ink-game" in self.modes(), 2)
                p.kill()
                p.wait()
                self.assertEqual(self.tool("restore").returncode, 0)
                self.assertEqual(set(self.modes()), wanted)
                self.assertFalse([x for x in self.log("makoctl") if dnd in x["argv"]])
                self.focus(None)

    def test_notification_program_that_restarts_in_the_game(self):
        self.script = self.copy({"SILENCE_EVERY = 10 ": "SILENCE_EVERY = 0.5 "})
        self.play("makoctl", absent=True)
        self.start()
        self.focus(GAME)
        self.until(lambda: "ink-game-mode: notifications: " in self.journal(), 2)
        self.play("makoctl", absent=None)       # it starts late
        self.until(lambda: "ink-game" in self.modes(), 3)
        for _ in range(2):
            self.play("makoctl", modes=["default"])
            self.until(lambda: "ink-game" in self.modes(), 3)
        self.assertEqual(self.journal().count("notifications"), 1, self.journal())
        self.focus("firefox")
        self.until(lambda: self.modes() == ["default"], 2)
        self.quiet(0.6)
        calls = len(self.log("makoctl"))
        self.quiet(1.2)
        self.assertEqual(len(self.log("makoctl")), calls)       # looked at in a game only

    def test_home_whose_configuration_has_no_mode_of_the_game(self):
        """An older home, or one's own configuration: the person's own silence stands in, and the journal says so."""
        image = self.read(MAKO)
        homes = {"none": None, "older": image.replace("[mode=ink-game]\ninvisible=1\n", ""),
                 "empty section": image.replace("[mode=ink-game]\ninvisible=1\n", "[mode=ink-game]\n[urgency=low]\ninvisible=1\n"),
                 "shown": image.replace("[mode=ink-game]\ninvisible=1\n", "[mode=ink-game]\ninvisible=0\n"),
                 "commented": image.replace("[mode=ink-game]", "#[mode=ink-game]"), "refused": image, "pipe": 0}
        for name, text in homes.items():
            with self.subTest(name):
                self.put(os.path.join(self.root, "journal"), "")
                os.path.exists(self.mako) and os.unlink(self.mako)
                if text == 0:
                    os.mkfifo(self.mako)
                elif text is not None:
                    self.put(self.mako, text)
                self.play("makoctl", modes=["default"], broken=True if name == "refused" else None)
                p = self.start()
                self.focus(GAME)
                self.until(lambda: self.modes() == ["default", "do-not-disturb"], 2)
                self.assertEqual(self.journal().count("ink-game-mode: notifications: "), 1, self.journal())
                self.assertIn("ink-sync", self.journal())
                self.focus("firefox")
                self.until(lambda: self.modes() == ["default"], 2)
                # the person's own silence from before the game is not taken away
                self.play("makoctl", modes=["default", "do-not-disturb"])
                self.focus(GAME)
                self.until(lambda: self.kept("notifications"), 2)
                self.quiet(0.3)
                self.focus("firefox")
                self.until(lambda: self.kept("notifications") is None, 2)
                self.assertEqual(self.modes(), ["default", "do-not-disturb"])
                p.terminate()
                p.wait(10)
                self.focus(None)

    def test_home_that_receives_the_mode_of_the_game(self):
        """Killed while the person's mode stood in; the configuration is brought up to date before the next start."""
        for before in (False, True):        # the person's own silence, from before the game
            with self.subTest(before=before):
                self.play("makoctl", modes=["default", *["do-not-disturb"] * before])
                os.path.exists(self.mako) and os.unlink(self.mako)
                p = self.start()
                self.focus(GAME)
                self.until(lambda: "do-not-disturb" in self.modes() and self.kept("notifications"), 2)
                self.quiet(0.3)
                p.kill()
                p.wait()
                self.put(self.mako, self.read(MAKO))
                p = self.start()
                self.until(lambda: "ink-game" in self.modes(), 2)
                self.until(lambda: ("do-not-disturb" in self.modes()) == before, 1)     # the switch is the person's again
                self.focus("firefox")
                self.until(lambda: self.kept("notifications") is None, 2)
                self.assertEqual(self.modes(), ["default", *["do-not-disturb"] * before])
                p.terminate()
                p.wait(10)
                self.focus(None)

    def test_mode_of_the_game_never_left_behind(self):
        """Killed, then started where that mode cannot be used any more: it is taken away all the same."""
        p = self.start()
        self.focus(GAME)
        self.until(lambda: "ink-game" in self.modes(), 2)
        self.quiet(0.3)
        p.kill()
        p.wait()
        os.unlink(self.mako)
        self.start()
        self.until(lambda: "do-not-disturb" in self.modes(), 2)
        self.quiet(0.3)
        self.focus("firefox")
        self.until(lambda: self.kept("notifications") is None, 2)
        self.assertEqual(self.modes(), ["default"])

    def test_silence_ended_by_the_person_in_an_older_home(self):
        self.script = self.copy({"SILENCE_EVERY = 10 ": "SILENCE_EVERY = 0.3 "})
        os.unlink(self.mako)
        self.start()
        self.focus(GAME)
        self.until(lambda: "do-not-disturb" in self.modes(), 2)
        self.quiet(0.3)
        self.play("makoctl", modes=["default"])
        self.quiet(1)
        self.assertEqual(self.modes(), ["default"])
        self.focus("firefox")
        self.until(lambda: self.kept("notifications") is None, 2)
        self.assertEqual(self.modes(), ["default"])

    def test_watchers_paused(self):
        self.script = self.copy({"REWRITE = 30 ": "REWRITE = 1 "})
        self.start()
        self.focus(GAME)
        self.until(lambda: self.quiet_mark() and self.played("eww")["vars"]["game"] == "true", 2)
        st = os.lstat(os.path.join(self.rt, "ink-game-mode.quiet"))
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        # a widget program started again forgets it
        for _ in range(3):
            self.play("eww", vars={"game": "false"})
            self.until(lambda: self.played("eww")["vars"]["game"] == "true", 3)
        self.focus("firefox")
        self.until(lambda: not self.quiet_mark(), 3)
        self.quiet()
        calls = len(self.log("eww"))
        self.quiet(1.5)
        self.assertEqual(len(self.log("eww")), calls)       # written again in a game only

    def test_mark_of_another_kind_is_replaced(self):
        target = os.path.join(self.root, "target")
        self.put(target, "keep")
        os.symlink(target, os.path.join(self.rt, "ink-game-mode.quiet"))
        self.change(tree=tree(window(cls=GAME, focused=True)))      # held at once: nothing removed it before
        self.start()
        mark = os.path.join(self.rt, "ink-game-mode.quiet")
        self.until(lambda: os.path.lexists(mark) and stat.S_ISREG(os.lstat(mark).st_mode), 2)
        self.assertEqual(self.read(target), "keep")

    def test_watchers_resume(self):
        p = self.start()
        for leave in (lambda: self.focus("firefox"), lambda: self.focus(None), p.terminate):
            self.focus(GAME)
            self.until(lambda: self.quiet_mark() and self.played("eww")["vars"]["game"] == "true", 2)
            leave()
            self.until(lambda: not self.quiet_mark() and self.played("eww")["vars"]["game"] == "false", 3)
        self.assertEqual(p.wait(10), 0)

    def test_mark_left_behind(self):
        """One that no record explains is removed, or the watchers would stay stopped."""
        self.put(os.path.join(self.rt, "ink-game-mode.quiet"), "")
        self.start()
        self.until(lambda: not self.quiet_mark(), 2)

    def test_widgets_that_do_not_take_the_variable(self):
        self.start()
        self.focus(GAME)
        self.until(lambda: self.played("eww")["vars"]["game"] == "true", 2)
        self.play("eww", deaf=True)
        self.focus("firefox")
        self.until(lambda: "ink-game-mode: widgets: " in self.journal(), 3)
        self.play("eww", deaf=None)
        self.until(lambda: self.played("eww")["vars"]["game"] == "false", 5)
        self.until(lambda: self.kept("widgets") is None, 1)

    def test_privacy_indicator_not_paused(self):
        """Nothing but the variable `game` is ever written to the widgets, and the indicator does not read it; that the
        polls that do are the right ones is a rule of check-look.py (game-pause)."""
        self.start()
        self.focus(GAME)
        self.until(lambda: self.desk() == self.PLAYING, 3)
        self.focus("firefox")
        self.until(lambda: self.desk() == self.BEFORE, 5)
        self.assertLessEqual({tuple(x["argv"]) for x in self.log("eww")},
                             {("update", "game=true"), ("update", "game=false"), ("get", "game"), ("ping",)})
        with open(os.path.join(HERE, "..", "system_files/etc/skel/.config/eww/eww.yuck"), encoding="utf-8") as f:
            polls = re.findall(r"\(def(?:poll|listen) (\S*priv\S*)([^()]*)", f.read())
        self.assertTrue(polls)
        self.assertFalse([name for name, options in polls if "game" in options])

    def test_locked_session(self):
        """Not in a game while it is locked; the game is still open: its screen and the profile stay."""
        self.start()
        self.focus(GAME)
        self.until(lambda: self.desk() == self.PLAYING, 3)
        with open(os.path.join(self.rt, LOCKED), "a") as lock, socket.socket(socket.AF_UNIX) as s:
            fcntl.flock(lock, fcntl.LOCK_SH)
            folder = os.open(self.rt, os.O_RDONLY)
            s.connect(f"/proc/self/fd/{folder}/{SOCK}")
            os.close(folder)
            s.sendall(b"release\n")
            self.assertEqual(s.recv(64), b"released\n")
            locked = {**self.BEFORE, "screen": self.PLAYING["screen"], "profile": "performance"}
            self.until(lambda: self.desk() == locked, 3)
            self.quiet(2.5)
            self.assertEqual(self.desk(), locked)
        self.until(lambda: self.desk() == self.PLAYING, 3)


class Machine(Case):
    def test_no_signal_sent_to_a_foreign_process(self):
        """Its code sends a signal to nothing but its own `swaymsg`; and a program that plays the game lives through it."""
        text = self.read(SCRIPT)
        self.assertEqual(re.findall(r"\S*kill\S*\(|\S*terminate\(|send_signal|SIGSTOP|killpg", text), ["self.events.kill("])
        game = subprocess.Popen(["/usr/bin/sleep", "60"], env={}, stdin=subprocess.DEVNULL)
        self.procs.append(game)
        p = self.start()
        self.enter()
        self.focus("firefox")
        self.quiet(0.2)
        p.terminate()
        p.wait(10)
        self.assertIsNone(game.poll())

    def test_container_weights(self):
        self.start()
        self.focus(GAME)
        self.until(lambda: self.weighed() == ("10", "10"), 2)
        for x in self.log("systemctl"):
            if "set-property" in x["argv"]:
                self.assertEqual(x["argv"][:4], ["--user", "set-property", "--runtime", "user.slice"])

    def test_container_weights_put_back(self):
        for cpu, io in (("[not set]", "[not set]"), ("50", "[not set]"), ("200", "300")):
            self.weights(cpu, io)
            p = self.start()
            self.focus(GAME)
            self.until(lambda: self.weighed() == ("10", "10"), 2)
            self.focus("firefox")
            self.until(lambda: self.weighed() == (cpu, io), 2)
            # killed twice: the former ones are the record's
            for _ in range(2):
                self.focus(GAME)
                self.until(lambda: self.weighed() == ("10", "10"), 2)
                p.kill()
                p.wait()
                p = self.start()
                self.quiet(0.4)
            p.terminate()
            p.wait(10)
            self.assertEqual(self.weighed(), (cpu, io))
            self.focus(None)

    def profile(self):
        return self.played("busctl")["active"]

    HELD = " " * 16 + "self.held = ProfileHold(self.FAST, self.wake)\n"

    def test_profile_back_once_the_session_is_over(self):
        """R-37: with the window manager gone in a game, the service refuses every request that needs a right, from this
        program, from `restore` and from the next start; and what a person chose is what the service kept."""
        for how in ("killed", "window manager gone", "stopped"):
            with self.subTest(how=how):
                name = "wm-" + how.replace(" ", "-")
                manager, env = self.listening(name)
                p = self.start(env)
                self.focus(GAME)
                self.until(lambda: self.profile() == "performance", 3)
                self.assertEqual(self.played("busctl")["base"], "balanced")
                self.play("busctl", refuse=True)
                if how == "killed":
                    p.kill()
                elif how == "stopped":
                    p.terminate()
                else:
                    manager.close()
                    self.change(refuse=["get_", "input"])
                    self.event("end")
                self.until(lambda: self.profile() == "balanced", 10)
                p.wait(30)
                self.assertEqual(self.tool("restore", env=env).returncode, 0)
                self.assertIsNone(self.kept("power profile"))
                self.assertEqual(self.profile(), "balanced")
                self.play("busctl", refuse=False)
                self.change(refuse=[])
                self.focus(None)

    def test_end_of_a_hold_said_by_another_program(self):
        """Any program of the machine may send a signal to this one, with the number of the hold, which is no secret: only
        the sender counts, which the bus writes. A message that is too long is dropped; the next one is read."""
        self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        c, number = self.power.connections[-1], 4000000001
        for other in (0, 1, number + 1, 2 ** 32 - 1):
            self.power.signal(c, other)
        self.power.signal(c, number, sender=":1.66")
        for old, new in ((":1.9", ""), ("", ":1.66")):
            self.power.owner(c, old, new, sender=":1.66")
        service = (3, "s", "ProfileReleased"), (7, "s", self.power.OWNER)
        self.power.put(c, 4, b"", *service, (8, "g", "u"))
        self.power.put(c, 4, b"\x01", *service, (8, "g", "y"))
        # a header field of an unknown type that holds the bytes of a sender: nothing after it is read
        self.power.put(c, 4, struct.pack("<I", number), (3, "s", "ProfileReleased"), (9, "x", self.power.OWNER))
        for size in (1 << 20, 3 << 20):
            self.power.put(c, 4, b"\0" * size, *service, (8, "g", "ay"))
        self.quiet(1)
        self.assertEqual((self.profile(), self.power.held()), ("performance", 1))
        self.assertIn("former", self.kept("power profile"))
        self.assertEqual(self.journal(), "")
        self.play("busctl", active="power-saver")       # what comes after all that is still heard
        self.until(lambda: self.kept("power profile").get("decided"), 5)
        self.assertEqual(self.power.held(), 1)

    def test_service_started_again_in_a_game(self):
        """The hold ends with the service, and is asked for again once it is back; a person's choice still counts."""
        said = "power profile: its service ended in the game"
        self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        for held in (2, 3):
            connections = self.power.service_ends()
            self.until(lambda: said in self.journal(), 5)
            self.assertEqual(self.profile(), "balanced")
            self.power.service_starts(connections)
            self.until(lambda: self.profile() == "performance", 5)
            self.assertEqual(self.power.held(), held)
        self.assertEqual(self.journal().count(said), 1)
        self.assertNotIn("cannot be read", self.journal())      # nothing was asked of a service that was not there
        self.play("busctl", active="power-saver")
        self.until(lambda: self.kept("power profile").get("decided"), 5)
        self.quiet(0.5)
        self.assertEqual((self.profile(), self.power.held()), ("power-saver", 3))

    def descriptors(self, p):
        """The sockets that a program holds."""
        folder = f"/proc/{p.pid}/fd"
        found = []
        for fd in os.listdir(folder):
            try:
                found.append(os.readlink(os.path.join(folder, fd)))
            except FileNotFoundError:
                pass
        return sorted(x for x in found if x.startswith("socket:"))

    def test_service_that_never_answers(self):
        """The limit is on the whole request, whatever else comes on the connection; the hold ends with the connection when
        the request that ends it has no answer. No connection is left open, nor closed by chance: the interpreter says so."""
        self.script = self.copy({"PROFILE_TIMEOUT = 5 ": "PROFILE_TIMEOUT = 1 ", "#!/usr/bin/python3 -I\n": "#!/usr/bin/python3 -IWalways\n"})
        p = self.start()
        before = self.descriptors(p)
        self.play("busctl", unanswered=["HoldProfile"])
        self.focus(GAME)
        self.until(lambda: "the profile performance cannot be held" in self.journal(), 8)
        self.until(lambda: self.descriptors(p) == before, 5)
        self.play("busctl", unanswered=["ReleaseProfile"])
        self.until(lambda: self.profile() == "performance", 15)
        self.focus("firefox")
        self.until(lambda: self.profile() == "balanced", 10)
        self.until(lambda: self.record() is None, 5)
        self.until(lambda: self.descriptors(p) == before, 5)
        self.play("busctl", unanswered=None, refuse=True)
        self.focus(GAME)
        self.until(lambda: "HoldProfile was refused" in self.journal(), 5)
        self.until(lambda: self.descriptors(p) == before, 5)
        self.assertNotIn("unclosed <socket", self.journal())

    def test_performance_on_mains(self):
        for supplies in ({}, {"AC": {"type": "Mains", "online": "1"}, "BAT0": {"type": "Battery", "status": "Discharging"}},
                         {"mouse": {"type": "Battery", "scope": "Device", "status": "Discharging"}},
                         {"BAT0": {"type": "Battery", "status": "Full"}}):
            for name, files in supplies.items():
                self.supply(name, **files)
            p = self.start()
            self.focus(GAME)
            self.until(lambda: self.profile() == "performance", 2, supplies)
            p.terminate()
            p.wait(10)
            self.assertEqual(self.profile(), "balanced")
            self.focus(None)
            shutil.rmtree(os.path.join(self.root, "power"), ignore_errors=True)
        # not offered, or active already: nothing is asked for
        for state in ({"offered": ["balanced"]}, {"active": "performance", "offered": ["balanced", "performance"]}):
            self.play("busctl", **state)
            held = self.power.held()
            self.put(os.path.join(self.root, "log"), "")
            p = self.start()
            self.focus(GAME)
            self.until(lambda: self.log("busctl"), 2)
            self.quiet(0.3)
            p.terminate()
            p.wait(10)
            self.assertEqual(self.power.held(), held)
            self.focus(None)

    def test_profile_put_back_unless_changed(self):
        self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        self.change(tree=tree(window(cls=GAME), window(app_id="foot", focused=True)))
        self.event({"change": "focus", "container": {}})
        self.quiet(2.5)
        self.assertEqual(self.profile(), "performance")     # the game is still open
        self.focus("firefox")
        self.until(lambda: self.profile() == "balanced", 5)
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        self.quiet(0.3)
        self.play("busctl", active="power-saver")
        self.focus("firefox")
        self.until(lambda: self.record() is None, 5)
        self.assertEqual(self.profile(), "power-saver")

    def test_profile_chosen_before_a_restart_kept(self):
        p = self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        p.kill()
        p.wait()
        self.play("busctl", active="power-saver")
        self.start()
        self.quiet(1)
        self.assertEqual(self.profile(), "power-saver")

    def test_profile_chosen_in_the_game_kept_after_a_kill(self):
        """R-34, with `restore` between the two runs as in the unit; the former profile is a choice like another."""
        for before, chosen in (("balanced", "power-saver"), ("balanced", "balanced"), ("performance", "balanced")):
            with self.subTest(before=before, chosen=chosen):
                self.play("busctl", active=before)
                p = self.start()
                self.focus(GAME)
                self.until(lambda: self.kept("power profile"), 2)
                self.until(lambda: self.profile() == "performance", 2)
                self.quiet(0.3)
                self.play("busctl", active=chosen)
                self.until(lambda: self.kept("power profile").get("decided"), 2)      # the service said so
                for _ in range(2):
                    p.kill()
                    p.wait()
                    for _ in range(2):
                        self.assertEqual(self.tool("restore").returncode, 0)
                    p = self.start()
                    self.quiet(1)
                    self.assertEqual(self.profile(), chosen)
                self.focus("firefox")
                self.until(lambda: self.record() is None, 5)
                self.assertEqual(self.profile(), chosen)
                self.play("busctl", active="balanced")
                self.focus(GAME)
                self.until(lambda: self.profile() == "performance", 2)      # the next game
                p.terminate()
                p.wait(10)
                self.assertIsNone(self.record())
                self.focus(None)

    def test_decision_of_a_game_that_is_over_is_forgotten(self):
        """Killed; the game closes and another opens before the restart: the profile is decided anew (R-33). What the new
        game finds is what it gives back."""
        for restore in (False, True):
            for chosen in ("power-saver", None):
                with self.subTest(restore=restore, chosen=chosen):
                    self.play("busctl", active="balanced")
                    p = self.start()
                    self.change(tree=tree(window(cls=GAME, focused=True, number=71)))
                    self.event({"change": "focus", "container": {}})
                    self.until(lambda: self.profile() == "performance", 2)
                    self.quiet(0.3)
                    if chosen:
                        self.play("busctl", active=chosen)
                    p.kill()
                    p.wait()
                    if restore:
                        self.assertEqual(self.tool("restore").returncode, 0)
                    self.change(tree=tree(window(cls="steam_app_7", focused=True, number=72)))
                    p = self.start()
                    self.until(lambda: self.profile() == "performance", 2)
                    self.focus("firefox")
                    self.until(lambda: self.record() is None, 6)
                    self.assertEqual(self.profile(), chosen or "balanced")
                    p.terminate()
                    p.wait(10)
                    self.focus(None)

    def test_decision_of_a_game_that_is_over_is_forgotten_at_the_second_try(self):
        """The service of the profiles does not answer when the program is started again."""
        p = self.start()
        self.change(tree=tree(window(cls=GAME, focused=True, number=71)))
        self.event({"change": "focus", "container": {}})
        self.until(lambda: self.profile() == "performance", 2)
        self.quiet(0.3)
        self.play("busctl", active="power-saver")
        p.kill()
        p.wait()
        self.change(tree=tree(window(cls="steam_app_7", focused=True, number=72)))
        self.play("busctl", absent=True)
        self.start()
        self.until(lambda: "the active profile cannot be read" in self.journal(), 2)
        self.play("busctl", absent=False)
        self.until(lambda: self.profile() == "performance", 4)

    def test_windows_of_the_game_are_followed(self):
        """A game that opened a second window and closed the first is the same game at a restart; the person's choice in
        it holds."""
        p = self.start()
        for numbers in ((71,), (71, 72), (72,)):
            self.change(tree=tree(*[window(cls=GAME, focused=n == numbers[-1], number=n) for n in numbers]))
            self.event({"change": "focus", "container": {}})
            self.until(lambda: self.profile() == "performance", 2)
            self.quiet(0.5)
        self.play("busctl", active="balanced")
        self.until(lambda: self.kept("power profile").get("decided"), 2)
        for restore in (False, True):
            p.kill()
            p.wait()
            if restore:
                self.assertEqual(self.tool("restore").returncode, 0)
            p = self.start()
            self.quiet(1)
            self.assertEqual(self.profile(), "balanced")

    def test_profile_chosen_between_a_kill_and_the_restart(self):
        """The record holds the former profile, whether the other one was held or not; the active one is neither."""
        self.script = self.copy({self.HELD: " " * 16 + "os.abort()\n"})
        self.change(tree=tree(window(cls=GAME, focused=True)))
        self.choose()
        subprocess.run([self.script, "run"], env=self.env, cwd=self.root, stderr=subprocess.DEVNULL, timeout=20)
        self.play("busctl", active="power-saver")
        self.script = self.copy()
        self.start()
        self.quiet(1)
        self.assertEqual(self.profile(), "power-saver")

    def test_profile_held_again_after_a_kill(self):
        for restore in (False, True):
            p = self.start()
            self.focus(GAME)
            self.until(lambda: self.profile() == "performance", 2)
            self.quiet(0.2)
            p.kill()
            p.wait()
            if restore:
                self.assertEqual(self.tool("restore").returncode, 0)
                self.assertEqual((self.profile(), self.record()), ("balanced", None))
            p = self.start()
            self.until(lambda: self.profile() == "performance", 2)
            p.terminate()
            p.wait(10)
            self.assertEqual((self.profile(), self.record()), ("balanced", None))
            self.focus(None)

    def test_killed_around_the_change_of_the_profile(self):
        """The record holds the former profile, and nothing says whether the other one was held; it is not any more."""
        for made in (False, True):
            self.script = self.copy({self.HELD: self.HELD * made + " " * 16 + "os.abort()\n"})
            self.change(tree=tree(window(cls=GAME, focused=True)))
            self.choose()
            held = self.power.held()
            subprocess.run([self.script, "run"], env=self.env, cwd=self.root, stderr=subprocess.DEVNULL, timeout=20)
            self.until(lambda: self.profile() == "balanced", 2)
            self.assertEqual((self.power.held() - held, self.kept("power profile")["former"]), (made, "balanced"))
            self.script = self.copy()
            p = self.start()
            self.until(lambda: self.profile() == "performance", 2)
            self.focus("firefox")
            self.until(lambda: self.record() is None, 6)
            self.assertEqual(self.profile(), "balanced")
            p.terminate()
            p.wait(10)

    def test_killed_once_the_former_profile_is_back(self):
        self.script = self.copy({"            self.let_go()\n        else:": "            self.let_go()\n            os.abort()\n        else:"})
        p = self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        p.terminate()
        p.wait(10)
        self.assertEqual((self.profile(), self.kept("power profile") is None), ("balanced", False))
        self.script = self.copy()
        self.assertEqual(self.tool("restore").returncode, 0)
        self.assertEqual((self.profile(), self.record()), ("balanced", None))

    def test_switched_off_after_a_kill_leaves_no_record(self):
        p = self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        self.quiet(0.3)
        self.play("busctl", active="power-saver")
        p.kill()
        p.wait()
        self.tool("restore")
        self.assertIsNotNone(self.record())
        self.tool("off")
        self.assertIsNone(self.record())

    def test_battery_leaves_the_profile(self):
        self.supply("AC", type="Mains", online="0")
        self.supply("BAT0", type="Battery", status="Discharging")
        self.start()
        self.focus(GAME)
        self.until(lambda: self.shows()[1], 2)
        self.quiet()
        self.assertEqual((self.profile(), self.log("busctl"), self.power.asked), ("balanced", [], []))

    def test_unplugged_in_the_game(self):
        self.script = self.copy({"MAINS_EVERY = 10 ": "MAINS_EVERY = 0.3 "})
        self.supply("AC", type="Mains", online="1")
        self.supply("BAT0", type="Battery", status="Charging")
        self.start()
        self.focus(GAME)
        self.until(lambda: self.profile() == "performance", 2)
        self.supply("AC", online="0")
        self.supply("BAT0", status="Discharging")
        self.until(lambda: self.profile() == "balanced", 3)
        calls = len(self.log("busctl"))
        self.quiet(1)
        self.assertEqual(len(self.log("busctl")), calls)


if __name__ == "__main__":
    unittest.main()
