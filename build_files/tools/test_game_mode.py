#!/usr/bin/python3 -I
"""Tests of the game mode, usr/bin/ink-game-mode (feature 0017).

    python3 -I build_files/tools/test_game_mode.py [--script PATH] [unittest arguments]

Standard library only. Every test runs the program as a program of its own, in a throwaway home with a throwaway runtime
folder and an environment built from nothing: no window manager socket, no session bus, no display. Its search path is one
folder of stand-ins, so a real `swaymsg` or `systemctl` cannot even be found:
  - `swaymsg` plays a window manager whose windows and keyboards are a file: it parses the text of a command as sway does
    (separators, quotes, variables), refuses a layout with a variant that it does not have, resets the active layout when
    a keymap changes, keeps the layouts given to an identifier for a keyboard plugged in later, and sends events;
  - `systemctl` plays the unit: `start` runs the program, `stop` ends it, then runs `restore`;
  - every other program that a script could reach for only writes that it was started.
Every call is written to a log with its arguments. The copy a test runs differs from the program by the path of the list
of layouts (a short one), by the name of the variable that holds the window manager's socket, and, in the tests that say
so, by its delays. Signals are sent only to processes that the tests started.

--script runs the same tests against another copy of the program (used to see them fail on a changed one).
"""
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "system_files", "usr", "bin", "ink-game-mode")
if len(sys.argv) > 2 and sys.argv[1] == "--script":
    SCRIPT = sys.argv[2]
    del sys.argv[1:3]
SCRIPT = os.path.abspath(SCRIPT)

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

RECORDER = r'''#!/usr/bin/python3 -I
import json, os, sys, time
with open(%r + "/log", "a") as f:
    f.write(json.dumps({"at": time.monotonic(), "prog": os.path.basename(sys.argv[0]), "argv": sys.argv[1:]}) + "\n")
'''
FOREIGN = ["sh", "bash", "sudo", "pkexec", "run0", "kill", "pkill", "killall", "makoctl", "busctl", "powerprofilesctl", "eww",
           "eww-wayland", "swaylock", "kanshictl", "notify-send", "distrobox-host-exec", "setxkbmap", "localectl"]

# what the lock command does (the docstring of the program), then becomes a lock program that runs on its own
LOCK_CLIENT = r'''#!/usr/bin/python3 -I
import fcntl, os, socket, sys, time
rt, marks = os.environ["XDG_RUNTIME_DIR"], sys.argv[1]
os.chdir(rt)       # a relative path: the one of a throwaway folder can be too long for a socket
fd = os.open("ink-game-mode.locked", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
os.set_inheritable(fd, True)
s = socket.socket(socket.AF_UNIX)
s.settimeout(1)
s.connect("ink-game-mode.sock")
s.sendall(b"release\n")
print(s.recv(64).decode(), end="", flush=True)
if os.fork():
    os._exit(0)
os.setsid()
null = os.open("/dev/null", os.O_RDWR)
for n in (0, 1, 2):
    os.dup2(null, n)
os.execv("/usr/bin/python3", ["python3", "-I", "-c", "import os,sys,time\nend=time.time()+30\n"
         "while not os.path.exists(sys.argv[1]) and time.time()<end: time.sleep(0.02)", marks])
'''


def window(app_id=None, cls=None, focused=False, fullscreen=0, title="t", ident=[100]):
    ident[0] += 1
    node = {"id": ident[0], "type": "con", "pid": 4242, "name": title, "focused": focused, "fullscreen_mode": fullscreen,
            "app_id": app_id, "nodes": [], "floating_nodes": []}
    if cls is not None or app_id is None:
        node["window_properties"] = {"class": cls} if cls is not None else {}
    return node


def tree(*tiled, floating=(), empty_focus=False):
    return {"type": "root", "nodes": [{"type": "output", "name": "DP-1", "nodes": [
        {"type": "workspace", "name": "1", "focused": empty_focus, "floating_nodes": list(floating),
         "nodes": [{"type": "con", "name": None, "nodes": list(tiled), "floating_nodes": []}]}], "floating_nodes": []}]}


def keyboard(ident, layout="us,fr,fr", variant=",,bepo", index=0, **more):
    return {"id": ident, "layout": layout, "variant": variant, "index": index, **more}


GAME = "steam_app_620"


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
        self.put(os.path.join(self.root, "layouts"), LAYOUT_LIST)
        self.state = {"tree": tree(empty_focus=True), "keyboards": [], "refuse": []}
        self.save()

    def copy(self, changes=None):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        swaps = {'LAYOUTS = "/usr/share/X11/xkb/rules/evdev.lst"': f"LAYOUTS = {self.root + '/layouts'!r}",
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

    def commands(self):
        return [cmd for line in self.log("swaymsg") for cmd in line.get("ran", [])]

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

    def until(self, test, seconds, what="not seen in time"):
        end = time.monotonic() + seconds
        while True:
            if test():
                return
            if time.monotonic() > end:
                self.fail(f"{what} ({seconds} s); active: {self.active()}; journal: {self.journal()}; "
                          f"commands: {self.commands()[-12:]}")
            time.sleep(0.01)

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
        self.assertEqual([x["argv"] for x in self.log("systemctl")],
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
        self.assertEqual(self.commands(), [])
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
        for part in ("pwned", "exit", "mod", "%s"):
            self.assertNotIn(part, written)
        self.assertEqual({line["prog"] for line in self.log()}, {"swaymsg"})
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
        self.edit("1:2:B", layout="de", variant="nodeadkeys")
        self.until(self.all_english, 1)
        self.focus("firefox")
        self.until(lambda: self.active() == {"1:1:A": ("fr", "bepo"), "1:2:B": ("fr", "bepo")}, 1)
        self.until(lambda: self.record() is None, 1)
        # out of the game a change by hand stays
        self.edit("1:1:A", index=1)
        self.quiet()
        self.assertEqual(self.active()["1:1:A"], ("fr", ""))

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
        self.until(lambda: self.record() is None, 1)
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
        self.until(lambda: self.record() is None, 1)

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
        self.until(lambda: self.record() is None, 1)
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
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def unlock(self):
        self.put(os.path.join(self.root, "unlock"), "")

    def connect(self, s):
        folder = os.open(self.rt, os.O_RDONLY)
        try:
            s.connect(f"/proc/self/fd/{folder}/{SOCK}")     # short, wherever the throwaway folder is
        finally:
            os.close(folder)

    def request(self, data, wait=3):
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
        bad = ('class Bad:\n    name = "bad"\n    follows_inputs = False\n    def __init__(self, record): pass\n'
               '    def wanted(self, mode): return mode.in_game\n    def hold(self, mode): raise KeyError("x")\n'
               '    def release(self): raise KeyError("y")\n\n\nPARTS = [Bad, Keyboards, Bad]')
        self.script = self.copy({"PARTS = [Keyboards]": bad})
        p = self.start()
        self.focus(GAME)
        self.until(self.all_english, 1)
        self.assertEqual(self.journal().count("ink-game-mode: bad: KeyError: 'x'"), 1, self.journal())
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        self.enter()
        p.terminate()
        p.wait(10)
        self.assertEqual(self.keyboards(), self.before)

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
        self.until(lambda: self.record() is None, 1)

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
                    "PARTS = [Keyboards]": "PARTS = [Keyboards]\nSENT = []"})
                if not leaving:
                    self.put(armed, "")
                p = self.start()
                self.focus(GAME)
                if leaving:
                    self.until(self.all_english, 2)
                    self.put(armed, "")
                    self.focus("firefox")
                    done = lambda: self.keyboards() == before and self.record() is None
                else:
                    done = self.all_english
                self.until(lambda: p.poll() is not None or done(), 3)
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

    def test_record_of_another_window_manager(self):
        def listening(name):
            s = socket.socket(socket.AF_UNIX)
            self.addCleanup(s.close)
            folder = os.open(self.root, os.O_RDONLY)
            s.bind(f"/proc/self/fd/{folder}/{name}")
            os.close(folder)
            s.listen(1)
            return s, {"TEST_WM_SOCKET": f"/proc/self/cwd/{name}"}      # its working folder is the throwaway one
        first, env = listening("wm1")
        p = self.start(env)
        self.enter()
        p.kill()
        p.wait()
        _, env2 = listening("wm2")
        now = self.keyboards()
        self.assertEqual(self.tool("restore", env=env2).returncode, 0)
        self.assertEqual(self.keyboards(), now)     # a new window manager has its own layouts
        self.assertIsNone(self.record())
        # the window manager ended: nothing is left to put back, and the program ends well
        self.change(keyboards=self.before, tree=tree(empty_focus=True))
        p = self.start(env)
        self.enter()
        first.close()
        self.change(refuse=["get_", "input"])
        self.event("end")
        self.assertEqual(p.wait(10), 0)
        self.assertIsNone(self.record())

    def test_no_privileged_call(self):
        self.tool("on")
        self.enter(3)
        self.focus("firefox")
        self.until(lambda: self.keyboards() == self.before, 1)
        self.tool("windows")
        self.tool("status")
        self.tool("off")
        self.assertEqual({line["prog"] for line in self.log()}, {"swaymsg", "systemctl"})
        self.assertTrue(all(line["argv"][0] == "--user" for line in self.log("systemctl")))

    def test_record_only_in_the_runtime_folder(self):
        def files():
            return {os.path.relpath(os.path.join(d, f), self.root) for top in (self.home, self.rt) for d, _, names in os.walk(top) for f in names}
        self.start()
        self.enter()
        self.assertEqual(files(), {"home/.config/ink/game-mode"} | {f"rt/{n}" for n in (RECORD, INSTANCE, LOCKED, SOCK)})
        for name in (RECORD, INSTANCE, LOCKED, SOCK):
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
        os.chmod(self.rt, 0o777)
        self.assertEqual(self.tool("run").returncode, 1)
        os.chmod(self.rt, 0o700)
        self.assertEqual(self.commands(), [])
        self.assertEqual(os.listdir(self.rt), [])

    def test_record_that_cannot_be_written_or_read(self):
        # no record, no change
        os.mkdir(os.path.join(self.rt, RECORD + ".tmp"))
        p = self.start()
        self.focus(GAME)
        self.until(lambda: "record" in self.journal(), 1)
        self.assertEqual(self.commands(), [])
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
        self.quiet(0.5)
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


if __name__ == "__main__":
    unittest.main()
