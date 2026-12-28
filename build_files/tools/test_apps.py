#!/usr/bin/python3 -I
"""Tests of the launcher's script, scripts/apps of the widget configuration (feature 0009).

    python3 -I build_files/tools/test_apps.py [--script PATH] [unittest arguments]

Standard library only. Every test runs the script as a program of its own, in a throwaway home with a throwaway data
folder and runtime folder, with an environment built from nothing: no display, no window manager socket, no session
bus (one test starts a private bus of its own). The programs the script calls (eww-wayland, swaymsg, notify-send,
gtk-launch, gtk4-launch) are replaced by recorders that write their arguments to a log and exit, and so are the programs
it must never start (sh, the image's eww, which is a shell script, and every other script of the session). In the entry
tests and the resolution tests gtk-launch is a stand-in that does what gtk-launch does, short of opening a display: it
finds the entry by its identifier with GLib's own lookup (g_desktop_app_info_new on the identifier, with `.desktop` added
unless it ends with it) and hands the file found to the system's GLib (`gio launch`), which interprets its command; the
real gtk-launch needs a display, which a test must not open. Every entry a test can start runs only a recorder.
The script itself asks the system's GLib which file the desktop-entry launcher will start, in every test. The copy a test
runs differs from the script by one line, the time a confirmation stays up, except in the tests of that line.

--script runs the same tests against another copy of the script (used to see them fail on the old one).
"""
import ast
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.dont_write_bytecode = True     # importing the script must leave no __pycache__ beside it
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "system_files", "etc", "skel", ".config", "eww", "scripts", "apps")
if len(sys.argv) > 2 and sys.argv[1] == "--script":
    SCRIPT = os.path.abspath(sys.argv[2])
    del sys.argv[1:3]
SCRIPT = os.path.abspath(SCRIPT)

PY = "/usr/bin/python3"
SKEL = os.path.join(os.path.dirname(SCRIPT), "..", "..", "..")      # etc/skel of the checkout the script is from
SYSTEM_FILES = os.path.join(SKEL, "..", "..")
SWAY_CONFIG = os.path.join(SKEL, ".config", "sway", "config")
WIDGETS = os.path.join(SKEL, ".config", "eww", "eww.yuck")
APPS_CMD = "~/.config/eww/scripts/apps"


def enter_command(text):
    """What Enter in the launcher's search field runs, read from the session's files: the window manager's binding of
    Return in the launcher's modes when it has one (it takes the key first), the field's own `:onaccept` otherwise, with
    the field's text as its "$1". Returns the arguments given to the launcher's script."""
    with open(SWAY_CONFIG, encoding="utf-8") as f:
        sway = f.read()
    for mode in ("launcher", "launcher-pinned"):
        block = re.search(r'^mode "%s" \{\n(.*?)^\}' % re.escape(mode), sway, re.M | re.S)
        assert block, f"no mode {mode} in the sway configuration"
        bound = re.findall(r"^\s*bindsym (?:Return|KP_Enter) exec (.*)$", block.group(1), re.M)
        if bound:
            words = bound[0].split()
            assert words[0] == APPS_CMD, bound[0]
            return words[1:]
    with open(WIDGETS, encoding="utf-8") as f:
        widgets = f.read()
    accepts = re.findall(r':onaccept "([^"\\]*(?:\\.[^"\\]*)*)"', widgets)
    assert accepts and len(set(accepts)) == 1, accepts
    # detached with setsid -f (eww 0.6 cuts an input's Enter command at 200 ms): the script receives the same arguments
    assert accepts[0] == "setsid -f " + APPS_CMD + ' run \\"$1\\"', accepts[0]
    return ["run", text]
# the session's other scripts, beside the launcher's script in the checkout it is from (and the four the launcher once
# started, should that folder be incomplete)
SESSION_SCRIPTS = sorted({f for f in os.listdir(os.path.dirname(SCRIPT))
                          if f != os.path.basename(SCRIPT) and os.path.isfile(os.path.join(os.path.dirname(SCRIPT), f))}
                         | {"dash", "launch", "panic", "screens"})
TOKEN_RE = re.compile(r"[A-Za-z0-9%._][A-Za-z0-9%._-]{0,1023}", re.ASCII)
NOT_FOUND = "application not found"

RECORDER = r'''#!/usr/bin/python3 -I
import json, os, sys
NAME, LOG, EXITS = %r, %r, %r
rec = {"prog": NAME, "argv": [os.fsencode(a).hex() for a in sys.argv[1:]], "cwd": os.getcwd(),
       "env": {k: v for k, v in os.environ.items() if k in ("FOO", "GIO_LAUNCHED_DESKTOP_FILE")}}
with open(LOG, "a") as f:
    f.write(json.dumps(rec) + "\n")
try:
    with open(os.path.join(EXITS, NAME)) as f:
        code = int(f.read())
except OSError:
    code = 0
sys.exit(code)
'''

FAKE_EWW = r'''#!/usr/bin/python3 -I
import json, os, sys
NAME, LOG, STATE = %r, %r, %r
args = sys.argv[1:]
with open(LOG, "a") as f:
    f.write(json.dumps({"prog": NAME, "argv": [os.fsencode(a).hex() for a in args]}) + "\n")
try:
    with open(STATE) as f:
        st = json.load(f)
except OSError:
    st = {"vars": {}, "active": ""}
if st.get("blocked") and args[:1] != ["ping"]:
    # eww 0.6 with its main loop blocked: the daemon's IPC task gives the main loop 100 ms, then writes nothing, and
    # the client exits with status 0 and no output; only ping is answered without the main loop
    sys.exit(0)
if args[:1] == ["update"]:
    # a test can hold one update (the argument named in STATE.hold) until it creates STATE.go: a search that is slow
    hold = STATE + ".hold"
    if os.path.exists(hold) and open(hold).read() in args[1:]:
        os.unlink(hold)
        open(STATE + ".held", "w").close()
        import time
        for _ in range(400):
            if os.path.exists(STATE + ".go"):
                break
            time.sleep(0.05)
        with open(STATE) as f:
            st = json.load(f)
    for kv in args[1:]:
        k, _, v = kv.partition("=")
        st["vars"][k] = v
    with open(STATE + ".tmp", "w") as f:
        json.dump(st, f)
    os.replace(STATE + ".tmp", STATE)
elif args[:1] == ["get"] and len(args) == 2:
    if args[1] in st.get("get_fail", []):
        sys.exit(1)
    sys.stdout.buffer.write(os.fsencode(st["vars"].get(args[1], "")) + b"\n")
    sys.stdout.flush()
    # a test can push something right after one read of a variable (STATE.onget: {"var": ..., "set": {...}}), as a
    # search or a refresh that runs between two reads of another command would
    hook = STATE + ".onget"
    try:
        with open(hook) as f:
            h = json.load(f)
    except OSError:
        h = None
    if h and h["var"] == args[1]:
        os.unlink(hook)
        st["vars"].update(h["set"])
        if "active" in h:   # the launcher closed (Escape) or opened right after that read
            st["active"] = h["active"]
        with open(STATE + ".tmp", "w") as f:
            json.dump(st, f)
        os.replace(STATE + ".tmp", STATE)
elif args[:1] == ["close"]:
    # which of the folders named in TEST_LOCK_PATHS exist while the close is asked (the lock of the session's commands)
    if os.environ.get("TEST_LOCK_PATHS"):
        with open(STATE + ".locks", "a") as f:
            f.write(json.dumps([p for p in os.environ["TEST_LOCK_PATHS"].split(":") if os.path.lexists(p)]) + "\n")
    # a close that fails (close_fail="exit") or does not answer ("hang") leaves the launcher listed
    if st.get("close_fail") == "exit":
        sys.exit(1)
    if st.get("close_fail") == "hang":
        import time
        time.sleep(30)
    if "launcher" in args[1:]:
        st["active"] = "".join(l + "\n" for l in st["active"].splitlines() if not l.startswith("launcher:"))
        with open(STATE + ".tmp", "w") as f:
            json.dump(st, f)
        os.replace(STATE + ".tmp", STATE)
elif args[:1] == ["ping"]:
    sys.stdout.write("pong\n")
elif args[:1] == ["active-windows"]:
    if st.get("active_fail") == "exit":
        sys.exit(1)
    if st.get("active_fail") == "hang":
        import time
        time.sleep(30)
    # a main loop that is slow: the first N questions get eww 0.6's empty answer (status 0, nothing)
    if st.get("active_empty", 0) > 0:
        st["active_empty"] -= 1
        with open(STATE + ".tmp", "w") as f:
            json.dump(st, f)
        os.replace(STATE + ".tmp", STATE)
        sys.exit(0)
    sys.stdout.write(st["active"])
'''

# The stand-in for gtk-launch in the entry and resolution tests: gtk-launch's own lookup (the name as given when it ends
# in `.desktop`, with `.desktop` added otherwise, looked up with GLib's g_desktop_app_info_new), then GLib's own
# desktop-entry code on the file found.
GLIB_LAUNCH = r'''#!/usr/bin/python3 -I
import ctypes, json, os, subprocess, sys
LOG = %r
a = sys.argv[1:]
with open(LOG, "a") as f:
    f.write(json.dumps({"prog": "gtk-launch", "argv": [os.fsencode(x).hex() for x in a]}) + "\n")
if len(a) != 2 or a[0] != "--":
    sys.stderr.write("Unknown option\n")
    sys.exit(1)
name = a[1] if a[1].endswith(".desktop") else a[1] + ".desktop"
gio = ctypes.CDLL("libgio-2.0.so.0")
gio.g_desktop_app_info_new.restype, gio.g_desktop_app_info_new.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
gio.g_desktop_app_info_get_filename.restype = ctypes.c_char_p
gio.g_desktop_app_info_get_filename.argtypes = [ctypes.c_void_p]
info = gio.g_desktop_app_info_new(os.fsencode(name))
if not info:
    sys.stderr.write("no such application %%s\n" %% a[1])
    sys.exit(2)
p = os.fsdecode(gio.g_desktop_app_info_get_filename(info))
r = subprocess.run(["/usr/bin/gio", "launch", p])
sys.exit(0 if r.returncode == 0 else 3)
'''

DBUS_CONF = '''<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=%s</listen>
  <servicedir>%s</servicedir>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
  <limit name="service_start_timeout">2000</limit>
</busconfig>
'''


def active_windows(bar, launcher_open):
    """What `eww active-windows` prints: `<id>: <window name>` per line."""
    return bar + ("launcher: launcher-wide\n" if launcher_open else "")


def load_module():
    loader = importlib.machinery.SourceFileLoader("apps_under_test", SCRIPT)
    spec = importlib.util.spec_from_loader("apps_under_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Env:
    """A throwaway home, data folder, runtime folder, working folder and recorders."""

    def __init__(self, glib=False):
        self.root = tempfile.mkdtemp(prefix="ink-test-apps-")
        r = self.root
        self.home = os.path.join(r, "home")
        self.bin = os.path.join(r, "bin")
        self.cwd = os.path.join(r, "cwd")
        self.exits = os.path.join(r, "exits")
        self.log = os.path.join(r, "log.jsonl")
        self.state = os.path.join(r, "eww-state.json")
        self.apps_dir = os.path.join(self.home, ".local", "share", "applications")
        self.scripts = os.path.join(self.home, ".config", "eww", "scripts")
        for d in (self.home, self.bin, self.cwd, self.exits, self.apps_dir, self.scripts,
                  os.path.join(r, "run"), os.path.join(r, "nodata")):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.pins = os.path.join(self.home, ".config", "ink", "pinned")
        self.dock = os.path.join(self.home, ".config", "ink", "dock")
        self.script = os.path.join(self.scripts, "apps")
        self.place_script()
        # every other script of the session, recorded as "script:<name>": the launcher's script starts none of them
        for name in SESSION_SCRIPTS:
            self._exe(os.path.join(self.scripts, name), RECORDER % ("script:" + name, self.log, self.exits))
        for name in ("swaymsg", "notify-send", "sh", "gtk4-launch", "zrec", "zsvc"):
            self.recorder(name)
        if glib:
            self._exe(os.path.join(self.bin, "gtk-launch"), GLIB_LAUNCH % self.log)
        else:
            self.recorder("gtk-launch")
        # the widget program, eww-wayland, recorded as "eww"; the image's /usr/bin/eww is a shell script in front of it
        # (build_files/build-eww.sh), recorded as "eww-script", which works the same so that a script starting it is
        # told apart only by that record
        self._exe(os.path.join(self.bin, "eww-wayland"), FAKE_EWW % ("eww", self.log, self.state))
        self._exe(os.path.join(self.bin, "eww"), FAKE_EWW % ("eww-script", self.log, self.state))
        self.set_state({}, launcher_open=False)
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": self.home, "LANG": "C.UTF-8",
                    "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_DATA_DIRS": os.path.join(r, "nodata"), "XDG_CONFIG_DIRS": os.path.join(r, "nodata"),
                    "XDG_RUNTIME_DIR": os.path.join(r, "run"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}

    def place_script(self, as_shipped=False):
        """Put the script under test in the test's scripts folder: with the one line that says how long a confirmation
        stays up shortened, because each command that shows one lasts that long and hundreds do here; or, for the tests
        of the confirmation line, byte for byte as it is."""
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        if not as_shipped:
            text, n = re.subn(r"^MESSAGE_SECONDS = 2\.5 ", "MESSAGE_SECONDS = 0.1 ", text, flags=re.M)
            assert n == 1, "the script's line MESSAGE_SECONDS changed: change it here too"
        with open(self.script, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(self.script, 0o755)

    def close(self):
        time.sleep(0.2)     # a program just started detached writes its record and ends
        shutil.rmtree(self.root, ignore_errors=True)

    def _exe(self, path, text):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def recorder(self, name, exit_code=None):
        path = os.path.join(os.fsencode(self.bin), os.fsencode(name))
        with open(path, "w") as f:
            f.write(RECORDER % (name, self.log, self.exits))
        os.chmod(path, 0o755)
        if exit_code is not None:
            with open(os.path.join(self.exits, name), "w") as f:
                f.write(str(exit_code))

    def set_state(self, variables, launcher_open, bar="bar-0: bar\n", **flags):
        """The stand-in eww's variables (a new generation `qgen` unless one is given, as every push of the launcher
        carries one), whether the launcher is listed (after `bar`, the windows always open: the bar), and its failures:
        active_fail="exit"|"hang", get_fail=[vars], close_fail="exit"|"hang", blocked=True (the main loop does not
        answer), active_empty=N (the first N questions about the open windows get the empty answer)."""
        variables = dict(variables)
        variables.setdefault("qgen", "test-" + os.urandom(4).hex())
        self.bar = bar
        with open(self.state, "w") as f:
            json.dump(dict({"vars": variables, "active": active_windows(bar, launcher_open)}, **flags), f)

    def set_flags(self, launcher_open=None, **flags):
        """Change whether the launcher is listed and the stand-in's failures, keeping its variables."""
        with open(self.state) as f:
            st = json.load(f)
        if launcher_open is not None:
            st["active"] = active_windows(self.bar, launcher_open)
        st.update(flags)
        with open(self.state, "w") as f:
            json.dump(st, f)

    def on_get(self, var, launcher_open=None, **values):
        """Right after the next read of `var`, the stand-in eww sets these variables (a push between two reads), and,
        when `launcher_open` is given, lists the launcher or not (it was opened or closed between two reads)."""
        hook = {"var": var, "set": values}
        if launcher_open is not None:
            hook["active"] = active_windows(self.bar, launcher_open)
        with open(self.state + ".onget", "w") as f:
            json.dump(hook, f)

    def var(self, name):
        with open(self.state) as f:
            return json.load(f)["vars"].get(name)

    def json_var(self, name):
        return json.loads(self.var(name))

    def entry(self, ident, body, folder=None):
        """Write a desktop entry; `ident` and `body` may be str or bytes."""
        name = ident if isinstance(ident, bytes) else ident.encode("utf-8")
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        path = os.path.join(os.fsencode(folder or self.apps_dir), name + b".desktop")
        with open(path, "wb") as f:
            f.write(data)
        self.touch_apps()
        return path

    def app(self, ident, name, exec_line="zrec started", extra=""):
        return self.entry(ident, f"[Desktop Entry]\nType=Application\nName={name}\nExec={exec_line}\n{extra}")

    def touch_apps(self):
        # the index is rebuilt when its folder is newer than the cache: move the folder's time ahead
        t = time.time() + 5
        os.utime(self.apps_dir, (t, t))

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def run(self, *args, timeout=60, wrap=None):
        argv = [self.script, *args]
        if wrap:
            argv = wrap + argv
        return subprocess.run(argv, env=self.env, cwd=self.cwd, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout)

    @contextlib.contextmanager
    def begin(self, *args):
        """A command of the script while it runs (stopped at the end of the block if it has not ended)."""
        p = subprocess.Popen([self.script, *args], env=self.env, cwd=self.cwd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            yield p
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()

    def wait_var(self, name, value, timeout=15.0):
        """True as soon as the stand-in eww's variable holds the value."""
        end = time.monotonic() + timeout
        while self.var(name) != value:
            if time.monotonic() > end:
                return False
            time.sleep(0.05)
        return True

    def close_alone(self, timeout=60):
        """The script's close of the launcher (close_dash) alone, in a process of its own."""
        code = ("import importlib.machinery, importlib.util, sys\n"
                "sys.dont_write_bytecode = True\n"
                "loader = importlib.machinery.SourceFileLoader('apps_under_test', sys.argv[1])\n"
                "mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('apps_under_test', loader))\n"
                "loader.exec_module(mod)\nmod.close_dash()\n")
        return subprocess.run([PY, "-I", "-c", code, self.script], env=self.env, cwd=self.cwd,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)

    def click(self, widget, ident, builtin=False):
        """A click on an application of `widget` (app-tile, result-row or dock-item) whose id is `ident`: the widget's
        own :onclick command from eww.yuck, run as the widget program runs it (/bin/sh -c), in the test's home."""
        with open(WIDGETS, encoding="utf-8") as f:
            block = re.search(r"^\(defwidget %s .*?(?=^\(def|\Z)" % re.escape(widget), f.read(), re.M | re.S).group(0)
        choice = re.search(r':onclick \{builtin \? "([^"]*)" : "([^"]*)"\}', block)
        cmd = choice.group(1 if builtin else 2) if choice else re.search(r':onclick "([^"]*)"', block).group(1)
        assert cmd.count("${id}") == 1 and "$" not in cmd.replace("${id}", ""), cmd
        return subprocess.run(["/bin/sh", "-c", cmd.replace("${id}", ident)], env=self.env, cwd=self.cwd,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)

    def calls(self, prog=None):
        out = []
        try:
            with open(self.log) as f:
                for line in f:
                    rec = json.loads(line)
                    rec["args"] = [os.fsdecode(bytes.fromhex(a)) for a in rec["argv"]]
                    if prog is None or rec["prog"] == prog:
                        out.append(rec)
        except FileNotFoundError:
            pass
        return out

    def args(self, prog):
        return [c["args"] for c in self.calls(prog)]

    def said(self):
        """The messages pushed to the confirmation line since the log was cleared (the clearing of a message, 2.5 s
        later, left aside)."""
        return [a[1][len("lmsg="):] for a in self.args("eww")
                if a[:1] == ["update"] and len(a) == 2 and a[1].startswith("lmsg=") and a[1] != "lmsg="]

    def last_said(self):
        """The last message pushed to the confirmation line since the log was cleared, or None. A test reads this, not
        the variable: the command that showed the message has cleared it before it ended (feature 0009 R-8: what is
        checked is that the person was told)."""
        said = self.said()
        return said[-1] if said else None

    def wait_started(self, count=1, prog="zrec", timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            c = self.calls(prog)
            if len(c) >= count:
                return c
            time.sleep(0.05)
        return self.calls(prog)

    def clear_log(self):
        try:
            os.unlink(self.log)
        except FileNotFoundError:
            pass

    def enter(self, text):
        """Enter pressed in the launcher's field while it holds `text`."""
        return self.run(*enter_command(text))

    def search_q(self, text):
        """The token of the first result the launcher shows for `text`."""
        r = self.run("search", text)
        assert r.returncode == 0, r.stderr
        res = self.json_var("results")
        assert res, f"no result for {text!r}"
        return res[0]["q"]

    def nothing_started(self, test):
        test.assertEqual(self.calls("zrec"), [])
        test.assertEqual(os.listdir(self.cwd), [], "a marker file appeared in the working folder")
        for args in self.args("swaymsg"):
            test.assertNotIn("exec", args)


class Base(unittest.TestCase):
    glib = False

    def setUp(self):
        self.e = Env(glib=self.glib)

    def tearDown(self):
        self.e.close()

    def started_args(self, ident):
        self.assertEqual(self.e.args("gtk-launch"), [["--", ident]])
        self.assertEqual(self.e.calls("gtk4-launch"), [])
        for args in self.e.args("swaymsg"):
            self.assertNotIn("exec", args)


HOSTILE_IDS = ["zqx a'b;c", "zqx$(touch M)", "zqx`touch M`", "-zqxdash", "--help", "~zqxtilde", "zqx%41",
               'zqx"dq"', "zqx{}{0}", "zqx&&touch M", "zqx|touch M", "zqx\\back", "zqxé漢", "zqx,exec touch M",
               "zqx;exec touch M", "zqx*?[a]", "zqx${HOME}", "zqx<b>"]


def letter_name(i):
    return "Zqx" + "abcdefghijklmnopqrstuvwxyz"[i] + "w"


class Launch(Base):
    def test_hostile_identifier_is_one_argument(self):
        """R-2: an identifier and a name are never interpreted, on the way to starting, pinning, the dock or a
        confirmation."""
        e = self.e
        for i, ident in enumerate(HOSTILE_IDS):
            e.app(ident, f"{letter_name(i)} '$(touch M)`touch M`\"; x")
        for i, ident in enumerate(HOSTILE_IDS):
            name = f"{letter_name(i)} '$(touch M)`touch M`\"; x"
            with self.subTest(ident=ident):
                q = e.search_q(letter_name(i).lower())
                e.clear_log()
                e.set_state({}, launcher_open=True)
                self.assertEqual(e.run("launch", q).returncode, 0)
                self.started_args(ident)
                self.assertEqual(e.calls("zrec"), [])       # the recorder gtk-launch starts nothing
                self.assertEqual([a for a in e.args("eww") if a[:1] == ["close"]],
                                 [["close", "dashboard", "launcher", "expose"]])
                e.clear_log()
                self.assertEqual(e.run("toggle-pin", q).returncode, 0)
                self.assertIn(ident.encode(), e.read(e.pins).split(b"\n"))
                msg = f"pinned {name} to the launcher"
                self.assertEqual(e.last_said(), msg)
                # the message is cleared by the script itself, never by a shell (R-31)
                self.assertEqual(e.calls("sh"), [])
                self.assertEqual(e.run("toggle-pin", q).returncode, 0)
                self.assertNotIn(ident.encode(), e.read(e.pins).split(b"\n"))
                self.assertEqual(e.run("dock-toggle", q).returncode, 0)
                self.assertIn(ident.encode(), e.read(e.dock).split(b"\n"))
                self.assertEqual(e.last_said(), f"added {name} to the dock")
                self.assertEqual(e.run("dock-toggle", q).returncode, 0)
                self.assertNotIn(ident.encode(), e.read(e.dock).split(b"\n"))
                self.assertEqual(e.calls("gtk-launch"), [])
                e.nothing_started(self)

    def test_identifier_is_one_argument_after_separator(self):
        """R-11: the identifier reaches the desktop-entry launcher as one argument after `--`, started by the script
        itself, not by the window manager or a shell."""
        e = self.e
        for ident in ("-zqxdash", "--zqxhelp", "-", "zqx --version", "zqx;-x"):
            e.app(ident, "Zqxsep " + ident)
        for ident in ("-zqxdash", "--zqxhelp", "-", "zqx --version", "zqx;-x"):
            with self.subTest(ident=ident):
                q = e.search_q("zqxsep " + ident)
                self.assertFalse(q.startswith("-"))
                e.clear_log()
                e.run("launch", q)
                self.started_args(ident)
                for args in e.args("sh"):
                    self.assertNotIn(ident, " ".join(args))

    def test_failed_start_notifies_and_runs_nothing_else(self):
        """R-21: a failed start gives the notification `Could not start` with the entry's name, and nothing else
        runs."""
        e = self.e
        name = "Zqxfail <b>&amp; '$(touch M)"
        e.app("zqxfail", name)
        q = e.search_q("zqxfail")
        for code in (1, 2, 3):
            with self.subTest(exit=code):
                e.recorder("gtk-launch", exit_code=code)
                e.clear_log()
                self.assertNotEqual(e.run("launch", q).returncode, 0)
                self.started_args("zqxfail")
                self.assertEqual(e.args("notify-send"),
                                 [["--app-name=Launcher", "--", "Could not start",
                                   "Zqxfail &lt;b&gt;&amp;amp; '$(touch M)"]])
                e.nothing_started(self)
        # no desktop-entry launcher at all
        os.unlink(os.path.join(e.bin, "gtk-launch"))
        os.unlink(os.path.join(e.bin, "gtk4-launch"))
        e.env["PATH"] = e.bin   # so that the system's own gtk-launch is not found either
        e.clear_log()
        e.run("launch", q)
        self.assertEqual([a[2] for a in e.args("notify-send")], ["Could not start"])
        e.nothing_started(self)

    def test_script_reads_no_exec_line(self):
        """R-34: the script hands the identifier to the desktop-entry launcher and never reads or splits a command."""
        e = self.e
        e.app("zqxexec", "Zqxexec", exec_line="zrec from-the-script touch M")
        q = e.search_q("zqxexec")
        e.clear_log()
        e.run("launch", q)
        self.started_args("zqxexec")
        e.nothing_started(self)
        with open(SCRIPT, encoding="utf-8") as f:
            src = f.read()
        for word in ('"Exec"', "'Exec'", "shlex", "shell=True", '"exec"'):
            self.assertNotIn(word, src)


class Token(Base):
    def test_form_of_every_pushed_token(self):
        """R-7: every token pushed to the widgets has the form: letters, digits, %, ., _ and -, never a leading -,
        1024 characters at most; and it designates the application it is shown for."""
        e = self.e
        ids = HOSTILE_IDS + ["Zqxplain", "zqx.dot_under-dash", "é" * 100 + "zqx", "zqx" + "%" * 80]
        for i, ident in enumerate(ids):
            e.app(ident, "Zqxform %03d" % i)
        e.write(e.pins, "\n".join(ids).encode())
        e.write(e.dock, "\n".join(["browser"] + ids).encode())
        seen = []
        e.run("pinned")
        seen += e.json_var("pinned")
        e.run("dock-sync")
        seen += [d for d in e.json_var("dock_apps") if not d["builtin"]]
        for i in range(len(ids)):
            e.run("search", "zqxform %03d" % i)
            seen += e.json_var("results")
        self.assertGreaterEqual(len(seen), len(ids) + 8 + 7)
        mod = load_module()
        by_name = {"Zqxform %03d" % i: ident for i, ident in enumerate(ids)}
        for el in seen:
            with self.subTest(el=el):
                q = el["q"]
                self.assertTrue(TOKEN_RE.fullmatch(q), q)
                self.assertFalse(q.startswith("-"))
                self.assertEqual(mod.untoken(q), by_name[el["name"]])
                self.assertNotIn("id", el)
        # the built-in dock entries carry their fixed names
        builtin = [d for d in e.json_var("dock_apps") if d["builtin"]]
        self.assertEqual([d["q"] for d in builtin], ["browser"])
        # an identifier whose token would pass 1024 characters is left out (a file name cannot be that long, so the
        # rule is checked on the script's own function)
        self.assertFalse(mod.ident_ok("é" * 400))
        self.assertTrue(mod.ident_ok("é" * 170))
        self.assertEqual(len(mod.token("é" * 170)), 1020)

    MALFORMED = ["", "-zqxa", "--", "zqx a", "zqx'a", "$(touch M)", "`touch M`", "zqx\na", "zqx\ta", "%zz", "%7Aqxa",
                 "zqx%2d", "%FF", "zqx%C3", "zqx%", "zqx%4", "x" * 1025, "zqx\x01", "zqx;a", "~zqx", "zqx/a",
                 "zqx{}", "zqx${HOME}", "zqxé", b"zqx\xff\xfe", b"\xc3"]

    def test_malformed_token_refused(self):
        """R-8: a token that does not have the form starts nothing, changes no file, and says `application not found`
        (the confirmation line when the launcher is open, a notification otherwise)."""
        e = self.e
        e.app("zqxa", "Zqxa")
        pins, dock = b"zqxa\n# mine\n\xff\n", b"terminal\nzqxa\n"
        e.write(e.pins, pins)
        e.write(e.dock, dock)
        cases = [(c, [t]) for c in ("launch", "toggle-pin", "dock-toggle") for t in self.MALFORMED]
        cases += [(c, []) for c in ("launch", "toggle-pin", "dock-toggle")]
        cases += [(c, ["zqxa", "zqxa"]) for c in ("launch", "toggle-pin", "dock-toggle")]
        for cmd, args in cases:
            for open_ in (True, False):
                with self.subTest(cmd=cmd, args=args, launcher_open=open_):
                    e.set_state({}, launcher_open=open_)
                    e.clear_log()
                    e.run(cmd, *args)
                    self.assertEqual(e.calls("gtk-launch"), [])
                    self.assertEqual(e.calls("gtk4-launch"), [])
                    e.nothing_started(self)
                    self.assertEqual(e.read(e.pins), pins)
                    self.assertEqual(e.read(e.dock), dock)
                    if open_:
                        self.assertEqual(e.said(), [NOT_FOUND])
                        self.assertEqual(e.calls("notify-send"), [])
                    else:
                        self.assertEqual(e.args("notify-send"), [["--app-name=Launcher", "--", NOT_FOUND]])
                        self.assertEqual(e.said(), [])

    def test_resolution_is_exact(self):
        """R-9: a token resolves to exactly one entry, compared exactly, letter case included; one that resolves to
        nothing is refused and the shown lists are refreshed."""
        e = self.e
        e.app("ZqxCase", "Zqxcase upper")
        e.app("zqxcase", "Zqxcase lower")
        e.app("zqxonly", "Zqxonly")
        e.set_state({}, launcher_open=True)
        for tok, ident in (("ZqxCase", "ZqxCase"), ("zqxcase", "zqxcase")):
            e.clear_log()
            e.run("launch", tok)
            self.started_args(ident)
        for tok in ("ZQXONLY", "zqxOnly", "zqxonly.desktop", "zqxnone", "zqxonl", "zqxonlyx"):
            with self.subTest(tok=tok):
                e.set_state({"pinned": "stale", "dock_apps": "stale"}, launcher_open=True)
                e.clear_log()
                e.run("launch", tok)
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.last_said(), NOT_FOUND)
                self.assertNotEqual(e.var("pinned"), "stale")
                self.assertNotEqual(e.var("dock_apps"), "stale")

    def test_list_changed_between_showing_and_click(self):
        """R-10: a click or Enter starts the application shown at that place, or nothing, even when the list of
        applications changed in between."""
        e = self.e
        one = e.app("zqxone", "Zqxlist one")
        e.app("zqxtwo", "Zqxlist two")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxlist")
        shown = e.json_var("results")
        self.assertEqual([r["name"] for r in shown], ["Zqxlist one", "Zqxlist two"])
        q_one, q_two = shown[0]["q"], shown[1]["q"]
        # the first entry goes away; a new one takes its place in the list
        os.unlink(one)
        e.app("zqxthree", "Zqxlist a three")
        e.clear_log()
        e.run("launch", q_one)
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertEqual(e.last_said(), NOT_FOUND)
        # Enter on the stale list: the selected place shows `one`, which is gone: nothing starts
        e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": "0"}, launcher_open=True)
        e.clear_log()
        e.enter("zqxlist")
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertEqual(e.last_said(), NOT_FOUND)
        # the second place still shows `two`, which is also the second match for the text now: it starts
        e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": "1"}, launcher_open=True)
        e.clear_log()
        e.enter("zqxlist")
        self.started_args("zqxtwo")
        e.clear_log()
        e.run("launch", q_two)
        self.started_args("zqxtwo")
        # a selection that is not a plain number, or out of range, starts nothing
        for sel in ("1; touch M", "x", "", "7", "-9", "1.0"):
            with self.subTest(sel=sel):
                e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": sel}, launcher_open=True)
                e.clear_log()
                e.enter("zqxlist")
                self.assertEqual(e.calls("gtk-launch"), [])
        # an element that is not drawn as selected (its place is not the selection) is not started
        e.set_state({"query": "zqxlist", "results": json.dumps([shown[1]]), "sel": "0"}, launcher_open=True)
        e.clear_log()
        e.enter("zqxlist")
        self.assertEqual(e.calls("gtk-launch"), [])
        # a shown element whose token was tampered with is refused
        for bad in ("zqx a'$(touch M)", 5, None, "-zqxtwo"):
            with self.subTest(bad=bad):
                el = dict(shown[1], q=bad, idx=0)
                e.set_state({"query": "zqxlist", "results": json.dumps([el]), "sel": "0"}, launcher_open=True)
                e.clear_log()
                e.enter("zqxlist")
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.last_said(), NOT_FOUND)
        e.nothing_started(self)


SPECIAL_NAME = "Zqx 'q\"\\$`{}%;&|é漢 end"


class Search(Base):
    def test_special_characters_match_as_characters(self):
        """R-4: search text is matched as the characters it holds."""
        e = self.e
        e.app("zqxspecial", SPECIAL_NAME)
        for text in ("zqx 'q", "'q\"", "\"\\$", "\\$`", "$`{}", "{}%;", "%;&", ";&|", "|é漢", "é漢 end", SPECIAL_NAME):
            with self.subTest(text=text):
                e.run("search", text)
                self.assertEqual([r["name"] for r in e.json_var("results")][:1], [SPECIAL_NAME])
                self.assertEqual(e.var("query"), text)
        for text in ("zqx'nomatch$(touch M)", "'; touch M; '", "`touch M`", "{0}{}", "%s%n", "a\nb"):
            with self.subTest(text=text):
                e.clear_log()
                self.assertEqual(e.run("search", text).returncode, 0)
                self.assertEqual(e.json_var("results"), [])
                self.assertEqual(e.var("query"), text)
                self.assertEqual({c["prog"] for c in e.calls()}, {"eww"})
        e.nothing_started(self)

    def test_longest_text(self):
        """R-5: the longest text the field gives (65,534 characters) leaves the launcher working."""
        e = self.e
        e.app("zqxlong", "Zqxlong")
        e.set_state({}, launcher_open=True)
        # 43,689 three-byte characters are as much as one argument can carry (128 KiB); with the variable's name in
        # front, the same text no longer fits in one argument of `eww update`
        for text in ("zqx'" * 16383 + "zq", "漢" * 43689, "zqxlong" + " " * 65527):
            with self.subTest(length=len(text)):
                e.clear_log()
                r = e.run("search", text)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
                self.assertIsInstance(e.json_var("results"), list)
                self.assertTrue(e.var("query"))
                self.assertEqual(e.var("sel"), "0")
                self.assertEqual(e.run("nav", "next").returncode, 0)
                self.assertEqual(e.run("run", text).returncode, 0)
        self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxlong"])
        e.nothing_started(self)

    def test_enter_starts_the_selected_entry_of_the_list_for_the_text(self):
        """R-6: Enter starts the entry drawn as selected in the list shown for the field's text as typed, and nothing
        when no entry is shown."""
        e = self.e
        e.app("zqxbest", "Zqxbest")
        e.app("zqxother", "Other zqxbest")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxbest")
        self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxbest", "Other zqxbest"])
        e.clear_log()
        e.enter("zqxbest")
        self.started_args("zqxbest")
        e.set_flags(launcher_open=True)     # a start closes the launcher: the person opens it again
        e.run("search", "zqxbest")
        e.run("nav", "next")
        e.clear_log()
        e.enter("zqxbest")
        self.started_args("zqxother")
        e.set_flags(launcher_open=True)
        e.run("search", "other zqx")
        e.clear_log()
        e.enter("other zqx")
        self.started_args("zqxother")
        e.set_flags(launcher_open=True)     # open, so that what is judged below is the empty list
        for text in ("zqxnomatch", "zqx'best", "   ", "$(touch M)"):
            with self.subTest(text=text):
                e.run("search", text)
                self.assertEqual(e.json_var("results"), [])
                e.clear_log()
                self.assertEqual(e.enter(text).returncode, 0)
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.calls("notify-send"), [])
        e.nothing_started(self)

    def test_enter_starts_nothing_when_the_launcher_is_closed_or_cannot_be_read(self):
        """R-6: when the launcher is not open, or its state cannot be read (eww fails or does not answer), Enter starts
        nothing; a failed read of the open windows is never taken for a closed launcher."""
        e = self.e
        e.app("zqxbest", "Zqxbest")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxbest")
        for flags in ({"launcher_open": False}, {"active_fail": "exit"}, {"get_fail": ["qgen"]},
                      {"get_fail": ["query"]}, {"get_fail": ["results"]}, {"get_fail": ["sel"]},
                      {"active_fail": "hang"}, {"blocked": True}):
            with self.subTest(flags=flags):
                e.run("search", "zqxbest")
                e.set_flags(**flags)
                e.clear_log()
                self.assertEqual(e.enter("zqxbest").returncode, 0)
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.calls("notify-send"), [])
                e.set_flags(launcher_open=True, active_fail=None, get_fail=[], blocked=False)
        # with no runtime folder the starts cannot be ordered: nothing starts either
        e.run("search", "zqxbest")
        del e.env["XDG_RUNTIME_DIR"]
        e.clear_log()
        e.enter("zqxbest")
        self.assertEqual(e.calls("gtk-launch"), [])
        e.nothing_started(self)

    def test_enter_on_another_texts_list_starts_nothing(self):
        """R-6: when the search for an earlier text finishes after the search for the text now in the field, or has
        not pushed yet, the list shown is not the list for the field's text: Enter starts nothing and changes nothing
        shown; never an entry of the earlier list."""
        e = self.e
        e.app("zqxrace", "Zqxrace App")
        e.app("zqxracer", "Zqxracer Two")
        e.set_state({"query": "", "results": "[]", "sel": "0"}, launcher_open=True)
        # the search for the earlier text "zqxrac" is slow: its first update waits until the search for the later
        # text "zqxracez" (which matches nothing) has finished
        with open(e.state + ".hold", "w") as f:
            f.write("query=zqxrac")
        slow = subprocess.Popen([e.script, "search", "zqxrac"], env=e.env, cwd=e.cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.time() + 30
            while not os.path.exists(e.state + ".held") and time.time() < end:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(e.state + ".held"), "the slow search never reached its update")
            self.assertEqual(e.run("search", "zqxracez").returncode, 0)
            self.assertEqual(e.json_var("results"), [])
        finally:
            open(e.state + ".go", "w").close()
            slow.wait(timeout=30)
        # what the launcher shows now belongs to the earlier text
        self.assertEqual(e.var("query"), "zqxrac")
        self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxrace App", "Zqxracer Two"])
        for field in ("zqxracez", "zqxracer", "zqxrace", ""):
            for sel in ("0", "1"):
                with self.subTest(field=field, sel=sel):
                    stale = json.dumps(shown_like(e, "zqxrac"))
                    e.set_state({"query": "zqxrac", "results": stale, "sel": sel, "qgen": "stale"}, launcher_open=True)
                    e.clear_log()
                    e.enter(field)
                    self.assertEqual(e.calls("gtk-launch"), [])
                    self.assertEqual(e.calls("gtk4-launch"), [])
                    self.assertEqual([c["args"][:1] for c in e.calls("eww") if c["args"][:1] == ["update"]], [])
                    self.assertEqual(e.var("query"), "zqxrac")
        # an empty field shows the pinned list, which is the list for the empty text: Enter starts its selected entry
        e.write(e.pins, b"zqxracer\nzqxrace\n")
        e.run("pinned")
        e.set_state({"query": "", "results": "[]", "sel": "1", "pinned": e.var("pinned")}, launcher_open=True)
        e.clear_log()
        e.enter("")
        self.started_args("zqxrace")
        e.nothing_started(self)

    def test_enter_before_the_search_for_the_text_pushed_starts_nothing(self):
        """R-6: Enter pressed before the search for the field's text has pushed anything (the launcher still shows
        what it showed when it opened) starts nothing; once that search has pushed, Enter starts its selected entry."""
        e = self.e
        e.app("zqxquick", "Zqxquick App")
        e.app("zqxother", "Zqxother")
        e.write(e.pins, b"zqxother\n")
        e.run("pinned")
        # the launcher just opened: an empty search text, the pinned apps shown, the first one selected
        e.set_state({"query": "", "results": "[]", "sel": "0", "pinned": e.var("pinned")}, launcher_open=True)
        e.clear_log()
        e.enter("zqxquick")
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertEqual(e.var("query"), "")
        e.run("search", "zqxquick")
        e.clear_log()
        e.enter("zqxquick")
        self.started_args("zqxquick")
        e.nothing_started(self)

    def test_enter_starts_the_entry_the_selection_was_moved_to(self):
        """R-6 with R-10: on the list for the field's own text, Enter starts the entry the person moved the selection
        to."""
        e = self.e
        e.app("zqxsel1", "Zqxsel one")
        e.app("zqxsel2", "Zqxsel two")
        e.app("zqxsel3", "Zqxsel three")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxsel")
        self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxsel one", "Zqxsel three", "Zqxsel two"])
        e.run("nav", "next")
        e.run("nav", "next")
        self.assertEqual(e.var("sel"), "2")
        e.clear_log()
        e.enter("zqxsel")
        self.started_args("zqxsel2")
        # and with nothing moved, the first entry (the launcher opened again after the start closed it)
        e.set_flags(launcher_open=True)
        e.run("search", "zqxsel")
        e.clear_log()
        e.enter("zqxsel")
        self.started_args("zqxsel1")
        e.nothing_started(self)

    def test_two_presses_start_the_selected_entry_once(self):
        """R-6: two presses close together (or a press after a start, while the launcher still shows the same list)
        start the selected entry at most once; a new push makes the next press count again."""
        e = self.e
        e.app("zqxtwice1", "Zqxtwice one")
        e.app("zqxtwice2", "Zqxtwice two")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxtwice")
        e.run("nav", "next")
        e.clear_log()
        argv = [e.script] + enter_command("zqxtwice")
        procs = [subprocess.Popen(argv, env=e.env, cwd=e.cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) for _ in range(3)]
        for p in procs:
            p.wait(timeout=60)
        self.assertEqual(e.args("gtk-launch"), [["--", "zqxtwice2"]])
        # a press after the start, while the launcher still shows the same list (its close not done yet, or failed)
        e.set_flags(launcher_open=True)
        e.clear_log()
        e.enter("zqxtwice")
        self.assertEqual(e.calls("gtk-launch"), [])
        e.run("search", "zqxtwice")
        e.clear_log()
        e.enter("zqxtwice")
        self.started_args("zqxtwice1")
        e.nothing_started(self)

    def test_a_start_that_cannot_be_ordered_does_not_happen(self):
        """R-6: one `run` at a time; a `run` that cannot have the lock that orders it with another one (held longer
        than it waits) starts nothing, and the next press, once the lock is free, starts the selected entry."""
        import fcntl
        e = self.e
        e.app("zqxlock", "Zqxlock")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxlock")
        fd = os.open(os.path.join(e.env["XDG_RUNTIME_DIR"], "ink-apps-run"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            e.clear_log()
            t0 = time.time()
            self.assertEqual(e.enter("zqxlock").returncode, 0)
            self.assertGreaterEqual(time.time() - t0, 9)     # it waited for the lock (RUN_WAIT), then gave up
            self.assertEqual(e.calls("gtk-launch"), [])
        finally:
            os.close(fd)
        e.clear_log()
        e.enter("zqxlock")
        self.started_args("zqxlock")
        e.nothing_started(self)

    def test_the_run_record_is_kept_in_the_runtime_folder_only(self):
        """R-54 (plan 0009 T-21): the record of the last start (ink-apps-run, also the lock of one start at a time) is
        created only in the runtime folder, private. With no runtime folder, an empty or a relative one, a link (also
        with a trailing slash or a last part `.`), a last part `..`, or a folder its group or others may write, Enter
        creates it nowhere (not in the folder a link names, not in /tmp) and starts nothing, a start that cannot be
        ordered not being made (R-6); in the user's own folder it is created private and the start is made; a record
        there that is a link is not used: nothing starts and the link's target is not created (one that its group or
        others may write: test_a_record_left_writable_is_created_again)."""
        e = self.e
        e.app("zqxrec", "Zqxrec")
        real = e.env["XDG_RUNTIME_DIR"]
        link = os.path.join(e.root, "run-link")
        os.symlink(real, link)
        shared = os.path.join(e.root, "run-shared")
        group = os.path.join(e.root, "run-group")
        for d, mode in ((shared, 0o777), (group, 0o770)):
            os.mkdir(d)
            os.chmod(d, mode)
        os.makedirs(os.path.join(e.cwd, "relative", "run"))
        tmp_record = os.path.join("/tmp", "ink-apps-run")
        before = os.lstat(tmp_record).st_mtime if os.path.lexists(tmp_record) else None
        for runtime in (None, "", "relative/run", link, link + "/", link + "/.", os.path.join(real, ".."), shared,
                        group):
            with self.subTest(runtime=runtime):
                if runtime is None:
                    e.env.pop("XDG_RUNTIME_DIR", None)
                else:
                    e.env["XDG_RUNTIME_DIR"] = runtime
                e.set_state({}, launcher_open=True)
                e.run("search", "zqxrec")
                e.clear_log()
                e.enter("zqxrec")
                self.assertEqual(e.calls("gtk-launch"), [])
                found = [os.path.join(d, f) for d, ds, fs in os.walk(e.root) for f in fs + ds if f == "ink-apps-run"]
                self.assertEqual(found, [])
                self.assertEqual(os.lstat(tmp_record).st_mtime if os.path.lexists(tmp_record) else None, before)
        e.env["XDG_RUNTIME_DIR"] = real
        record = os.path.join(real, "ink-apps-run")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxrec")
        e.clear_log()
        e.enter("zqxrec")
        self.started_args("zqxrec")
        self.assertEqual(stat.S_IMODE(os.lstat(record).st_mode), 0o600)
        elsewhere = os.path.join(e.root, "elsewhere")
        os.unlink(record)
        os.symlink(elsewhere, record)
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxrec")
        e.clear_log()
        e.enter("zqxrec")
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertFalse(os.path.lexists(elsewhere))

    def test_a_record_left_writable_is_created_again(self):
        """R-54 (plan 0009 T-22, finding L-3 of the re-check T-20): a record of the last start that its group or others
        may write to, left by an earlier version, is removed and created again, private, and the start is made; its
        content is never read (here it names the very generation shown, which would mean `already started`). What is
        not such a file stays as it is, and nothing starts: a link (its target, writable by the group, is not touched
        either), a folder, a named pipe, and a file whose lock another command holds, which is in use."""
        e = self.e
        e.app("zqxrec", "Zqxrec")
        record = os.path.join(e.env["XDG_RUNTIME_DIR"], "ink-apps-run")
        target = os.path.join(e.root, "target")

        def enter():
            e.set_state({}, launcher_open=True)
            e.run("search", "zqxrec")
            gen = e.var("qgen")
            for path in (record, target):
                if os.path.isfile(path):
                    with open(path, "w") as f:
                        f.write(gen)
            e.clear_log()
            self.assertEqual(e.enter("zqxrec").returncode, 0)

        def writable(path, mode):
            with open(path, "w"):
                pass
            os.chmod(path, mode)

        for mode in (0o664, 0o620, 0o602, 0o666):
            with self.subTest(mode=oct(mode)):
                writable(record, mode)
                enter()
                self.started_args("zqxrec")
                self.assertEqual(stat.S_IMODE(os.lstat(record).st_mode), 0o600)
                self.assertEqual(e.read(record).decode(), e.var("qgen"))
        for kind in ("link", "folder", "pipe", "in use"):
            with self.subTest(kind=kind):
                if os.path.isdir(record) and not os.path.islink(record):
                    os.rmdir(record)
                elif os.path.lexists(record):
                    os.unlink(record)
                writable(target, 0o664)
                held = -1
                if kind == "link":
                    os.symlink(target, record)
                elif kind == "folder":
                    os.mkdir(record)
                    os.chmod(record, 0o775)
                elif kind == "pipe":
                    os.mkfifo(record)
                    os.chmod(record, 0o664)
                else:
                    writable(record, 0o664)
                    held = os.open(record, os.O_RDWR)
                    fcntl.flock(held, fcntl.LOCK_EX)
                before = os.lstat(record)
                enter()
                self.assertEqual(e.calls("gtk-launch"), [])
                after = os.lstat(record)
                self.assertEqual((after.st_ino, after.st_mode), (before.st_ino, before.st_mode))
                self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o664)
                self.assertEqual(e.read(target).decode(), e.var("qgen"))
                if held >= 0:
                    os.close(held)

    def test_what_the_removal_of_a_writable_file_leaves(self):
        """R-54 (plan 0009 T-22): the two cases a command cannot be made to meet at will, on the script's functions: a
        file that another command replaced or removed after it was opened (a new file, whose lock may be held, stays,
        and the name is opened again), and a file of another user (left, and not used)."""
        mod = load_module()
        run = self.e.env["XDG_RUNTIME_DIR"]
        path = os.path.join(run, "zqx-file")
        dfd = os.open(run, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, dfd)

        def create():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            os.chmod(path, 0o664)
            return os.lstat(path).st_ino

        create()
        fd = os.open(path, os.O_RDWR)
        self.addCleanup(os.close, fd)       # kept open: the number of its inode is not given to the new file
        st = os.fstat(fd)
        os.unlink(path)
        new = create()
        self.assertTrue(mod.remove_writable(dfd, "zqx-file", fd, st))
        self.assertEqual(os.lstat(path).st_ino, new)
        # the name gone meanwhile (another command removed the same file first): it is to be opened again
        # (plan 0009 T-24, a mutation survivor of the re-check T-23)
        held = os.open(path, os.O_RDWR)
        self.addCleanup(os.close, held)
        os.unlink(path)
        self.assertTrue(mod.remove_writable(dfd, "zqx-file", held, os.fstat(held)))
        self.assertFalse(os.path.lexists(path))
        new = create()
        with unittest.mock.patch.object(mod.os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(mod.runtime_file(dfd, "zqx-file"))
        self.assertEqual(os.lstat(path).st_ino, new)
        self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o664)
        used = mod.runtime_file(dfd, "zqx-file")
        self.addCleanup(os.close, used)
        self.assertEqual(stat.S_IMODE(os.fstat(used).st_mode), 0o600)

    def test_no_start_without_a_usable_runtime_folder(self):
        """R-54 as replaced on 2026-12-13 (plan 0009 T-22): with no usable runtime folder (none, a link, one that its
        group or others may write to) nothing starts, whatever asks: a click on a pinned tile, on a result, on an
        application of the dock, on each of the dock's four built-in ones, and Enter. The launcher is not closed and
        nothing is said, as for Enter. With the user's own folder each of them starts. The clicks run the widgets' own
        commands, and the dock's built-in ones the session's real scripts/launch, on recorders of the programs."""
        e = self.e
        e.app("zqxrun", "Zqxrun")
        shutil.copyfile(os.path.join(os.path.dirname(SCRIPT), "launch"), os.path.join(e.scripts, "launch"))
        builtin = {"browser": "firefox", "terminal": "alacritty", "files": "thunar", "settings": "gnome-control-center"}
        for name in builtin.values():
            e.recorder(name)
        real = e.env["XDG_RUNTIME_DIR"]
        link = os.path.join(e.root, "run-link")
        os.symlink(real, link)
        folders = {"none": None, "a link": link, "a missing folder": os.path.join(e.root, "no-such-folder")}
        for what, mode in (("writable by its group", 0o770), ("writable by others", 0o707)):
            folders[what] = os.path.join(e.root, what.replace(" ", "-"))
            os.mkdir(folders[what])
            os.chmod(folders[what], mode)
        folders["the user's own"] = real
        asks = [("a tile", "gtk-launch", lambda: e.click("app-tile", "zqxrun")),
                ("a result", "gtk-launch", lambda: e.click("result-row", "zqxrun")),
                ("the dock", "gtk-launch", lambda: e.click("dock-item", "zqxrun")),
                ("Enter", "gtk-launch", lambda: e.enter("zqxrun"))]
        asks += [(f"the dock's {b}", prog, lambda b=b: e.click("dock-item", b, builtin=True))
                 for b, prog in builtin.items()]
        for folder, path in folders.items():
            if path is None:
                e.env.pop("XDG_RUNTIME_DIR", None)
            else:
                e.env["XDG_RUNTIME_DIR"] = path
            for what, prog, ask in asks:
                with self.subTest(folder=folder, asked_by=what):
                    e.set_state({}, launcher_open=True)
                    e.run("search", "zqxrun")
                    e.clear_log()
                    self.assertEqual(ask().returncode, 0)
                    if path == real:
                        self.assertEqual(len(e.calls(prog)), 1)
                        continue
                    self.assertEqual([c["prog"] for c in e.calls() if c["prog"] != "eww"], [])
                    self.assertNotIn(["close", "dashboard", "launcher", "expose"], e.args("eww"))
                    self.assertEqual(e.said(), [])
        # the dock's two buttons that open a panel start no application: they still reach the session's dash (R-53)
        e.env["XDG_RUNTIME_DIR"] = link
        for panel in ("launcher", "dashboard"):
            e.clear_log()
            subprocess.run([os.path.join(e.scripts, "launch"), panel], env=e.env, cwd=e.cwd, timeout=30, check=True)
            self.assertEqual(e.args("script:dash"), [["toggle", panel]])

    def test_every_start_goes_through_the_one_refusal(self):
        """R-54 (plan 0009 T-22): the desktop-entry launcher is started in one function of the script only, and that
        function's first act is to give up when there is no usable runtime folder; a start added elsewhere, or moved
        before the refusal, fails here."""
        with open(SCRIPT, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        holders = [n for n in tree.body for c in ast.walk(n)
                   if isinstance(c, ast.Constant) and c.value in ("gtk-launch", "gtk4-launch")]
        self.assertEqual({type(n).__name__ + " " + getattr(n, "name", "?") for n in holders}, {"FunctionDef start"})
        body = [s for s in holders[0].body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
        self.assertEqual([ast.unparse(s) for s in body[:2]], ["dfd = runtime_folder()", "if dfd is None:\n    return 0"])

    def test_a_push_between_two_reads_of_a_start(self):
        """R-6 (finding L-5 of the re-check T-7): a search, or a refresh, that pushes between the reads of one Enter
        makes that Enter start nothing of the earlier list."""
        e = self.e
        e.app("zqxfiles", "Zqxfiles")
        e.app("zqxfire2", "Zqxfire2")
        e.app("zqxfirefox", "Zqxfirefox")
        newer = json.dumps(shown_like(e, "zqxfir"))
        for var in ("qgen", "query", "results", "sel"):
            for push in ({"query": "zqxfir", "results": newer, "sel": "0", "qgen": "newer"},
                         {"results": newer, "qgen": "newer"}):
                with self.subTest(after=var, push=sorted(push)):
                    e.set_state({}, launcher_open=True)
                    e.run("search", "zqxfi")
                    self.assertEqual([r["name"] for r in e.json_var("results")],
                                     ["Zqxfiles", "Zqxfire2", "Zqxfirefox"])
                    e.on_get(var, **push)
                    e.clear_log()
                    e.enter("zqxfi")
                    self.assertFalse(os.path.exists(e.state + ".onget"), "the push did not happen")
                    self.assertEqual(e.calls("gtk-launch"), [])
        e.nothing_started(self)

    def test_escape_while_a_start_reads_the_launcher(self):
        """R-6: Enter then Escape at once: when the launcher closes while `run` reads what it shows (closing pushes no
        generation), nothing starts; with the launcher still open after the same reads, the selected entry starts."""
        e = self.e
        e.app("zqxesc1", "Zqxesc one")
        e.app("zqxesc2", "Zqxesc two")
        for var in ("qgen", "query", "results", "sel"):
            with self.subTest(closed_after=var):
                e.set_state({}, launcher_open=True)
                e.run("search", "zqxesc")
                e.run("nav", "next")
                e.on_get(var, launcher_open=False)
                e.clear_log()
                e.enter("zqxesc")
                self.assertFalse(os.path.exists(e.state + ".onget"), "the close did not happen")
                self.assertEqual(e.calls("gtk-launch"), [])
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxesc")
        e.run("nav", "next")
        e.clear_log()
        e.enter("zqxesc")
        self.started_args("zqxesc2")
        e.nothing_started(self)

    def test_a_refresh_pushes_the_results_with_their_own_text(self):
        """R-6 (finding L-1 of the re-check T-7): a refresh of the lists (after a pin) pushes the results in the same
        update as their search text and a new generation, and pushes nothing when a search pushed meanwhile."""
        e = self.e
        e.app("zqxfiles", "Zqxfiles")
        e.app("zqxfire2", "Zqxfire2")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxfi")
        gen = e.var("qgen")
        q = e.json_var("results")[1]["q"]
        e.clear_log()
        e.run("toggle-pin", q)
        updates = [c["args"][1:] for c in e.calls("eww") if c["args"][:1] == ["update"]]
        lists = [u for u in updates if any(a.startswith(("results=", "pinned=")) for a in u)]
        self.assertEqual(len(lists), 1, lists)
        self.assertEqual(sorted(a.split("=", 1)[0] for a in lists[0]), ["pinned", "qgen", "query", "results"])
        self.assertIn("query=zqxfi", lists[0])
        self.assertNotEqual(e.var("qgen"), gen)
        # a search for "zqxfir" pushes right after the refresh read the search text: the refresh pushes nothing
        later = json.dumps(shown_like(e, "zqxfir"))
        e.on_get("query", query="zqxfir", results=later, sel="0", qgen="later")
        e.run("toggle-pin", q)
        self.assertFalse(os.path.exists(e.state + ".onget"), "the push did not happen")
        self.assertEqual((e.var("query"), e.var("results"), e.var("qgen")), ("zqxfir", later, "later"))
        e.nothing_started(self)

    def test_every_push_of_a_list_carries_a_new_generation(self):
        """R-6: every push of a list the launcher draws (a search's results, the pinned list, a refresh after a pin)
        carries a new generation in the same update, so that a start never takes a list read across a push."""
        e = self.e
        e.app("zqxgen", "Zqxgen")
        e.write(e.pins, b"zqxgen\n")
        e.set_state({}, launcher_open=True)
        for args in (["search", "zqxgen"], ["pinned"], ["toggle-pin", "zqxgen"], ["search", ""]):
            with self.subTest(args=args):
                gen = e.var("qgen")
                e.clear_log()
                self.assertEqual(e.run(*args).returncode, 0)
                updates = [c["args"][1:] for c in e.calls("eww") if c["args"][:1] == ["update"]]
                lists = [u for u in updates if any(a.startswith(("results=", "pinned=")) for a in u)]
                self.assertTrue(lists, updates)
                for u in lists:
                    self.assertTrue(any(a.startswith("qgen=") for a in u), u)
                self.assertNotEqual(e.var("qgen"), gen)
        e.nothing_started(self)

    def test_enter_starts_nothing_when_the_places_are_not_the_drawn_ones(self):
        """R-6: the entry drawn as selected is the one whose place (`idx`) is the selection; when the places of the list
        shown are not its order (a list the launcher's script did not push), Enter starts nothing, never the entry at
        the selection's position."""
        e = self.e
        e.app("zqxidx1", "Zqxidx one")
        e.app("zqxidx2", "Zqxidx two")
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxidx")
        res = e.json_var("results")
        self.assertEqual([r["name"] for r in res], ["Zqxidx one", "Zqxidx two"])
        swapped = [dict(res[0], idx=1), dict(res[1], idx=0)]
        for sel in ("0", "1"):
            with self.subTest(sel=sel):
                e.set_state({"query": "zqxidx", "results": json.dumps(swapped), "sel": sel}, launcher_open=True)
                e.clear_log()
                e.enter("zqxidx")
                self.assertEqual(e.calls("gtk-launch"), [])
        e.set_state({"query": "zqxidx", "results": json.dumps(res), "sel": "1"}, launcher_open=True)
        e.clear_log()
        e.enter("zqxidx")
        self.started_args("zqxidx2")
        e.nothing_started(self)


def shown_like(env, text):
    """The results the launcher's script pushes for `text`, without changing the state of the test's eww."""
    with open(env.state) as f:
        saved = f.read()
    env.run("search", text)
    res = env.json_var("results")
    with open(env.state, "w") as f:
        f.write(saved)
    return res


def label_drawn(text):
    """What an eww label draws for :text `text`, for the texts the launcher pushes: the label reads backslash sequences
    (the unescape crate: \\\\ is one backslash; a sequence it does not know draws nothing). None for a text it would
    refuse."""
    out, i = [], 0
    while i < len(text):
        if text[i] == "\\":
            if text[i + 1:i + 2] != "\\":
                return None
            out.append("\\")
            i += 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


class Entries(Base):
    """The entry tests: GLib interprets the entry (see the module's text); the script only hands it the identifier."""
    glib = True

    def start(self, ident, name, exec_line, extra=""):
        self.e.app(ident, name, exec_line=exec_line, extra=extra)
        q = self.e.search_q(name.lower())
        self.e.clear_log()
        return self.e.run("launch", q)

    def argv_of_start(self):
        started = self.e.wait_started()
        self.assertEqual(len(started), 1, started)
        return started[0]

    def test_exec_quoting(self):
        """R-12: the command is split by the desktop-entry launcher and run with no shell."""
        exec_line = ('zrec "a b" "c\\\\"d" "e\\\\$f" "g\\\\\\\\h" "i\\\\`j" plain $(touch M) `touch M` a;b x|y '
                     "m&n>o")
        self.assertEqual(self.start("zqxquote", "Zqxquote", exec_line).returncode, 0)
        args = self.argv_of_start()["args"]
        self.assertEqual(args[:6], ["a b", 'c"d', "e$f", "g\\h", "i`j", "plain"])
        self.assertIn("$(touch", args)
        self.assertIn("a;b", args)
        self.assertIn("m&n>o", args)
        time.sleep(0.3)
        self.assertEqual(os.listdir(self.e.cwd), [])

    def test_file_and_address_codes_removed(self):
        """R-13."""
        self.start("zqxfiles", "Zqxfiles", "zrec x %f %F %u %U y")
        self.assertEqual(self.argv_of_start()["args"], ["x", "y"])

    def test_icon_code(self):
        """R-14."""
        self.start("zqxicon", "Zqxicon", "zrec a %i b", extra="Icon=zqx-icon\n")
        self.assertEqual(self.argv_of_start()["args"], ["a", "--icon", "zqx-icon", "b"])
        self.start("zqxnoicon", "Zqxnoicon", "zrec a %i b")
        self.assertEqual(self.argv_of_start()["args"], ["a", "b"])

    def test_name_path_and_percent_codes(self):
        """R-15."""
        name = "Zqxcodes '$(touch M);\"`x`"
        path = self.e.entry("zqxcodes", f"[Desktop Entry]\nType=Application\nName={name}\nExec=zrec %c %k %%\n")
        q = self.e.search_q("zqxcodes")
        self.e.clear_log()
        self.e.run("launch", q)
        self.assertEqual(self.argv_of_start()["args"], [name, os.fsdecode(path), "%"])
        self.assertEqual(os.listdir(self.e.cwd), [])

    def test_deprecated_and_unknown_codes_removed(self):
        """R-16."""
        self.start("zqxold", "Zqxold", "zrec a %d %D %n %N %v %m %z b")
        self.assertEqual(self.argv_of_start()["args"], ["a", "b"])

    def test_environment_word_is_not_started(self):
        """R-17: a first word NAME=value is never an environment setting; it starts only a program of that exact
        name."""
        e = self.e
        e.set_state({}, launcher_open=False)
        self.assertNotEqual(self.start("zqxenv", "Zqxenv", "FOO=bar zrec env").returncode, 0)
        time.sleep(0.3)
        self.assertEqual(e.calls("zrec"), [])
        self.assertEqual(e.args("notify-send"), [["--app-name=Launcher", "--", "Could not start", "Zqxenv"]])
        e.recorder("FOO=bar")
        e.clear_log()
        e.run("launch", "zqxenv")
        started = e.wait_started(prog="FOO=bar")
        self.assertEqual(started[0]["args"], ["zrec", "env"])
        self.assertNotIn("FOO", started[0]["env"])
        self.assertEqual(e.calls("zrec"), [])
        e.clear_log()
        self.start("zqxenvprog", "Zqxenvprog", "env FOO=bar zrec ok")
        self.assertEqual(self.argv_of_start()["env"].get("FOO"), "bar")

    def test_missing_working_folder_is_not_started(self):
        """R-19: an entry with Path starts in that folder; with a missing folder it does not start and the person is
        told."""
        e = self.e
        folder = os.path.join(e.root, "work dir")
        os.makedirs(folder)
        self.start("zqxpath", "Zqxpath", "zrec here", extra=f"Path={folder}\n")
        self.assertEqual(self.argv_of_start()["cwd"], folder)
        e.clear_log()
        self.assertNotEqual(self.start("zqxnopath", "Zqxnopath", "zrec here",
                                       extra=f"Path={e.root}/missing\n").returncode, 0)
        time.sleep(0.3)
        self.assertEqual(e.calls("zrec"), [])
        self.assertEqual([a[-2:] for a in e.args("notify-send")], [["Could not start", "Zqxnopath"]])

    def test_terminal_entry_in_the_session_terminal(self):
        """R-18: an entry with Terminal=true starts in the session's terminal (the one Super+Shift+Return opens), named
        for the terminal chooser by the file the image ships for this session's desktop name, with the entry's program
        and arguments as separate arguments, never a command line for a shell."""
        e = self.e
        # the session's terminal: what Super+Shift+Return runs
        with open(SWAY_CONFIG, encoding="utf-8") as f:
            sway = f.read()
        term = re.search(r"^set \$term (\S+)\s*$", sway, re.M)
        self.assertIsNotNone(term)
        self.assertRegex(sway, r"(?m)^bindsym \$mod\+Shift\+Return exec \$term\s*$")
        term = term.group(1)
        # the desktop name the session has (finding L-3 of the re-check T-7): GDM sets XDG_CURRENT_DESKTOP from the
        # DesktopNames of the session file the image installs with swayfx, from the package repository the image
        # enables (the sway configuration's dbus line only passes the variable on to D-Bus and systemd). The file read
        # is the development environment's copy, installed from that same repository; the image itself is not opened.
        with open(os.path.join(SYSTEM_FILES, "..", "build.sh"), encoding="utf-8") as f:
            build = f.read()
        self.assertRegex(build, r"(?m)^\s*swayfx/swayfx\s*$")
        self.assertRegex(build, r"(?m)^\s*swayfx \\\s*$")
        session = "/usr/share/wayland-sessions/sway.desktop"
        owner = subprocess.run(["rpm", "-qf", "--qf", "%{NAME}", session], capture_output=True, text=True)
        self.assertTrue(owner.stdout.startswith("swayfx"), owner.stdout + owner.stderr)
        with open(session, encoding="utf-8") as f:
            names = re.search(r"(?m)^DesktopNames=(.*)$", f.read()).group(1)
        desktop = ":".join(n for n in names.split(";") if n)
        self.assertIn("sway", desktop.lower().split(":"))
        # the file the image ships for the chooser, for that desktop name
        config_dir = os.path.abspath(os.path.join(SYSTEM_FILES, "etc", "xdg"))
        listed = os.path.join(config_dir, "sway-xdg-terminals.list")
        self.assertTrue(os.path.isfile(listed), f"the image ships no {listed}")
        with open(listed, encoding="utf-8") as f:
            ids = [line.strip() for line in f if line.strip() and not line.lstrip().startswith(("#", "/", "-"))]
        self.assertTrue(ids, "the list names no terminal")
        # that entry is the session's terminal: the installed entry of that name starts the program sway runs
        installed = os.path.join("/usr/share/applications", ids[0])
        self.assertTrue(os.path.isfile(installed), f"no installed entry {installed} to compare with")
        with open(installed, encoding="utf-8") as f:
            execs = re.findall(r"^Exec=(\S+)", f.read().split("\n[", 1)[0], re.M)
        self.assertEqual(execs[:1], [term])
        # the chain, with the real chooser: a stand-in entry of that name whose program is a recorder of the same name,
        # beside two other terminals the chooser would otherwise be free to pick
        for ident, prog in ((ids[0][:-len(".desktop")], term), ("Zqxaaterm", "zqxaaterm"), ("Zqxzzterm", "zqxzzterm")):
            e.entry(ident, f"[Desktop Entry]\nType=Application\nName={ident} stand-in\nExec={prog}\n"
                           "Categories=System;TerminalEmulator;\n")
            e.recorder(prog)
        e.env.update(XDG_CURRENT_DESKTOP=desktop, XDG_CONFIG_DIRS=config_dir)
        self.assertTrue(os.path.isfile("/usr/bin/xdg-terminal-exec"), "the terminal chooser is not installed here")
        r = self.start("zqxterm", "Zqxterm", 'zrec a "b c" $(touch M) `touch M` %f', extra="Terminal=true\n")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        started = self.e.wait_started(prog=term)
        self.assertEqual([c["args"] for c in started], [["-e", "zrec", "a", "b c", "$(touch", "M)", "`touch", "M`"]])
        time.sleep(0.3)
        self.assertEqual(e.calls("zqxaaterm") + e.calls("zqxzzterm") + e.calls("zrec"), [])
        self.assertEqual(os.listdir(e.cwd), [])

    def test_dbus_activation(self):
        """R-20: an entry with DBusActivatable=true is started by D-Bus activation of its identifier (a private bus
        that knows only this test's service)."""
        e = self.e
        services = os.path.join(e.root, "services")
        os.makedirs(services)
        with open(os.path.join(services, "org.zqx.Probe.service"), "w") as f:
            f.write(f"[D-BUS Service]\nName=org.zqx.Probe\nExec={e.bin}/zsvc activated\n")
        conf = os.path.join(e.root, "bus.conf")
        with open(conf, "w") as f:
            f.write(DBUS_CONF % (os.path.join(e.root, "run"), services))
        e.app("org.zqx.Probe", "Zqxbus", exec_line="zrec not-by-the-bus", extra="DBusActivatable=true\n")
        q = e.search_q("zqxbus")
        e.clear_log()
        # the private bus is kept two seconds after the script ends, so that an activation sent just before is served
        keep = ["/bin/sh", "-c", '"$@"; s=$?; /usr/bin/sleep 2; exit $s', "keep-bus"]
        r = e.run("launch", q, wrap=["dbus-run-session", f"--config-file={conf}", "--"] + keep, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        started = e.wait_started(prog="zsvc")
        self.assertEqual([c["args"] for c in started], [["activated"]])
        self.assertEqual(e.calls("zrec"), [])


class Resolve(Base):
    """R-10: the entry started is the entry shown. The desktop-entry launcher finds an identifier by GLib's rules, which
    differ from the index's (subfolders, hidden entries, a name already ending in `.desktop`, the order of the data
    folders): nothing is started unless the file it will start is the file of the entry the index holds."""
    glib = True

    def setUp(self):
        super().setUp()
        e = self.e
        # the person's Flatpak applications: a folder the index reads before ~/.local/share/applications, and GLib
        # after it (XDG_DATA_HOME comes before XDG_DATA_DIRS)
        self.flat = os.path.join(e.home, ".local", "share", "flatpak", "exports", "share")
        os.makedirs(os.path.join(self.flat, "applications"))
        e.env["XDG_DATA_DIRS"] = self.flat + ":" + e.env["XDG_DATA_DIRS"]
        e.set_state({}, launcher_open=True)

    def write_entry(self, path, name, label, extra=""):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec=zrec {label}\n{extra}")
        self.e.touch_apps()
        t = time.time() + 5
        os.utime(os.path.join(self.flat, "applications"), (t, t))

    def labels(self):
        return [c["args"][0] for c in self.e.calls("zrec")]

    def click(self, text):
        """Search for `text`, then click the first result shown."""
        q = self.e.search_q(text)
        self.e.clear_log()
        r = self.e.run("launch", q)
        time.sleep(0.5)
        return r

    def refused(self):
        self.assertEqual(self.e.calls("gtk-launch"), [])
        self.assertEqual(self.e.calls("gtk4-launch"), [])
        self.assertEqual(self.e.said(), [NOT_FOUND])
        self.assertEqual(self.labels(), [])

    def test_special_file_on_the_way_refused_before_the_lookup(self):
        """R-10 (finding L-2 of the re-check T-7): a named pipe, or a link to one, where GLib could look for the entry
        shown makes the start refused at once, before GLib opens it (opening a named pipe blocks until a writer
        comes); nothing is left waiting and nothing starts."""
        e = self.e
        # the entry shown comes from the Flatpak folder, which GLib reads after ~/.local/share/applications, where a
        # named pipe of the same name waits (the index passes over it: it is not a regular file)
        self.write_entry(os.path.join(self.flat, "applications", "zqxfifofirst.desktop"), "Zqxfifo first", "fifo-first")
        os.mkfifo(os.path.join(e.apps_dir, "zqxfifofirst.desktop"))
        self.write_entry(os.path.join(e.apps_dir, "zqx-fifo.desktop"), "Zqxfifo sub", "fifo-sub")
        os.mkdir(os.path.join(e.apps_dir, "zqx"))
        os.mkfifo(os.path.join(e.apps_dir, "zqx", "fifo.desktop"))
        self.write_entry(os.path.join(e.apps_dir, "zqxfifolater.desktop"), "Zqxfifo later", "fifo-later")
        os.mkfifo(os.path.join(self.flat, "applications", "zqxfifolater.desktop"))
        self.write_entry(os.path.join(e.apps_dir, "zqxfifolink.desktop"), "Zqxfifo link", "fifo-link")
        os.mkfifo(os.path.join(e.root, "pipe"))
        os.mkdir(os.path.join(e.apps_dir, "zqxfifolink.desktop.d"))
        os.symlink(os.path.join(e.root, "pipe"), os.path.join(self.flat, "applications", "zqxfifolink.desktop"))
        for text in ("zqxfifo first", "zqxfifo sub", "zqxfifo later", "zqxfifo link"):
            with self.subTest(text=text):
                t0 = time.time()
                r = self.click(text)
                self.assertLess(time.time() - t0, 15)
                self.assertNotEqual(r.returncode, 0)
                self.refused()

    def test_subfolder_twin_not_started(self):
        """A file in a subfolder whose path, joined with `-`, is the identifier of the entry shown."""
        e = self.e
        apps = os.path.join(self.flat, "applications")
        # GLib finds the twin first: it is in XDG_DATA_HOME, the shown entry in a later data folder
        self.write_entry(os.path.join(apps, "zqxprobe-visible.desktop"), "Zqxv Visible", "visible")
        self.write_entry(os.path.join(e.apps_dir, "zqxprobe", "visible.desktop"), "Zqxv Twin", "twin",
                         "NoDisplay=true\n")
        self.click("zqxv")
        self.refused()
        # the review's shape: both in the same folder; GLib may take either, whichever comes last in the folder's
        # listing: the twin never starts, the entry shown starts or nothing does
        self.write_entry(os.path.join(e.apps_dir, "zqxprobe-same.desktop"), "Zqxs Same", "same")
        self.write_entry(os.path.join(e.apps_dir, "zqxprobe", "same.desktop"), "Zqxs Twin", "same-twin",
                         "NoDisplay=true\n")
        self.click("zqxs")
        self.assertIn(self.labels(), ([], ["same"]))
        if not self.labels():
            self.refused()

    def test_doubled_suffix_twin_not_started(self):
        """An entry whose identifier itself ends in `.desktop` (its file is `X.desktop.desktop`) beside a hidden
        `X.desktop`: the desktop-entry launcher looks the identifier up as it is."""
        e = self.e
        self.write_entry(os.path.join(e.apps_dir, "zqxdd.desktop.desktop"), "Zqxdd Outer", "outer")
        self.write_entry(os.path.join(e.apps_dir, "zqxdd.desktop"), "Zqxdd Inner", "inner", "NoDisplay=true\n")
        self.click("zqxdd outer")
        self.refused()
        # with no twin, the desktop-entry launcher finds nothing for that identifier: nothing starts, the person is told
        os.unlink(os.path.join(e.apps_dir, "zqxdd.desktop"))
        e.touch_apps()
        e.set_state({}, launcher_open=True)
        self.click("zqxdd outer")
        self.assertEqual(self.labels(), [])
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertEqual([a[-2:] for a in e.args("notify-send")], [["Could not start", "Zqxdd Outer"]])

    def test_twin_in_an_earlier_data_folder_not_started(self):
        """The same identifier in an earlier data folder, hidden from the launcher (NoDisplay), or a link there to
        another file."""
        e = self.e
        apps = os.path.join(self.flat, "applications")
        self.write_entry(os.path.join(apps, "zqxearly.desktop"), "Zqxearly Shown", "shown")
        self.write_entry(os.path.join(e.apps_dir, "zqxearly.desktop"), "Zqxearly Twin", "twin", "NoDisplay=true\n")
        self.click("zqxearly")
        self.refused()
        # Enter on the same entry
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxearly")
        e.clear_log()
        e.enter("zqxearly")
        self.refused()
        # a link in the earlier folder to a hidden file elsewhere
        other = os.path.join(e.root, "other", "hidden.desktop")
        self.write_entry(other, "Zqxlinked Twin", "linked-twin", "NoDisplay=true\n")
        self.write_entry(os.path.join(apps, "zqxlinked.desktop"), "Zqxlinked Shown", "linked-shown")
        os.symlink(other, os.path.join(e.apps_dir, "zqxlinked.desktop"))
        e.touch_apps()
        e.set_state({}, launcher_open=True)
        self.click("zqxlinked")
        self.refused()

    def test_link_resolved_before_comparing(self):
        """The file GLib names and the file of the entry are compared after every link is resolved."""
        e = self.e
        # the entry's file is a link to a file elsewhere
        real = os.path.join(e.root, "elsewhere", "real.desktop")
        self.write_entry(real, "Zqxlink File", "link-file")
        os.symlink(real, os.path.join(e.apps_dir, "zqxlinkfile.desktop"))
        e.touch_apps()
        self.click("zqxlink file")
        self.assertEqual(self.labels(), ["link-file"])
        # GLib reaches the person's applications through a linked data folder (XDG_DATA_HOME names a link)
        self.write_entry(os.path.join(e.apps_dir, "zqxviadir.desktop"), "Zqxviadir", "via-dir")
        os.symlink(os.path.join(e.home, ".local", "share"), os.path.join(e.root, "share-link"))
        e.env["XDG_DATA_HOME"] = os.path.join(e.root, "share-link")
        self.click("zqxviadir")
        self.assertEqual(self.labels(), ["via-dir"])

    def test_ordinary_entry_starts(self):
        """An ordinary entry, clicked or chosen with Enter, starts as before."""
        e = self.e
        self.write_entry(os.path.join(e.apps_dir, "zqxplain.desktop"), "Zqxplain", "plain")
        self.click("zqxplain")
        self.assertEqual(self.labels(), ["plain"])
        self.assertEqual(e.args("gtk-launch"), [["--", "zqxplain"]])
        e.set_state({}, launcher_open=True)
        e.run("search", "zqxplain")
        e.clear_log()
        e.enter("zqxplain")
        time.sleep(0.5)
        self.assertEqual(self.labels(), ["plain"])

    def test_nothing_starts_when_the_file_cannot_be_established(self):
        """When GLib cannot be asked, nothing starts and the token is refused."""
        e = self.e
        self.write_entry(os.path.join(e.apps_dir, "zqxnoglib.desktop"), "Zqxnoglib", "noglib")
        q = e.search_q("zqxnoglib")
        no_glib = ("import ctypes, importlib.machinery, importlib.util, sys\n"
                   "def refuse(*a, **k):\n    raise OSError('no libgio here')\n"
                   "ctypes.CDLL = refuse\n"
                   "loader = importlib.machinery.SourceFileLoader('apps', sys.argv[1])\n"
                   "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('apps', loader))\n"
                   "loader.exec_module(m)\n"
                   "sys.exit(m.main(['apps'] + sys.argv[2:]))\n")
        for args in (["launch", q], ["run", "zqxnoglib"]):
            with self.subTest(args=args):
                e.set_state({}, launcher_open=True)
                e.run("search", "zqxnoglib")
                e.clear_log()
                subprocess.run([PY, "-I", "-c", no_glib, e.script, *args], env=e.env, cwd=e.cwd,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                time.sleep(0.5)
                self.refused()


class Index(Base):
    def test_undecodable_and_control_identifiers_left_out(self):
        """R-23: an entry whose file name or name is not UTF-8, or whose identifier holds a control character or a
        line break, is left out; every other entry is listed."""
        e = self.e
        body = "[Desktop Entry]\nType=Application\nName=Zqxbad {}\nExec=zrec\n"
        for i, ident in enumerate([b"zqx\xff", b"zqx\xc3", "zqx\nnl", "zqx\rcr", "zqx\ttab", "zqx\x7fdel",
                                   "zqx\x1besc", "zqx\u0085nel", "zqx ls", "zqx ps"]):
            e.entry(ident, body.format(i))
        e.entry("zqxbadname", b"[Desktop Entry]\nType=Application\nName=Zqxbad \xff\nExec=zrec\n")
        e.app("zqxgood", "Zqxgood")
        e.app("zqxgood2", "Zqxbad but good")
        r = e.run("search", "zqxbad")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["name"] for x in e.json_var("results")], ["Zqxbad but good"])
        e.run("search", "zqx")
        self.assertEqual(sorted(x["name"] for x in e.json_var("results")), ["Zqxbad but good", "Zqxgood"])
        # every pushed value can be read back by a strict JSON reader (no lone surrogate)
        for var in ("results", "pinned"):
            e.run("search" if var == "results" else "pinned", "zqx")
            raw = e.var(var)
            self.assertNotRegex(raw, r"\\ud[89a-f][0-9a-f]{2}")

    def test_markup_characters_are_kept(self):
        """R-22, the script's part: a name holding markup is pushed and confirmed as those characters."""
        e = self.e
        name = "<b>Zqxmark</b> &amp; <i>"
        e.app("zqxmark", name)
        q = e.search_q("zqxmark")
        self.assertEqual(e.json_var("results")[0]["name"], name)
        e.run("toggle-pin", q)
        self.assertEqual(e.last_said(), f"pinned {name} to the launcher")
        e.run("pinned")
        self.assertIn(name, [p["name"] for p in e.json_var("pinned")])

    def test_backslash_names_drawn_as_written(self):
        """R-22: a name holding a backslash followed by a letter is shown with that backslash and that letter: the
        labels of the launcher and the confirmation line read backslash sequences, so they are given the name with
        each backslash doubled; the tooltips (of the launcher and the dock), which do not, get the name as it is."""
        e = self.e
        names = ["Zqxbs \\n new", "Zqxbs \\t tab \\q", "Zqxbs \\\\ two", "Zqxbs \\u{41}", "\\Zqxbs lead"]
        for i, name in enumerate(names):
            e.app(f"zqxbs{i}", name)
        e.set_state({}, launcher_open=True)
        e.write(e.pins, b"")
        e.write(e.dock, "".join(f"zqxbs{i}\n" for i in range(len(names))).encode())
        for i, name in enumerate(names):
            with self.subTest(name=name):
                e.run("search", name.lower())
                el = e.json_var("results")[0]
                self.assertEqual(el["name"], name)
                self.assertEqual(label_drawn(el["ltext"]), name)
                self.assertEqual(label_drawn(el["initial"]), name[0].upper())
                e.run("toggle-pin", el["q"])
                self.assertEqual(label_drawn(e.last_said()), f"pinned {name} to the launcher")
        e.run("pinned")
        self.assertEqual(sorted(label_drawn(p["ltext"]) for p in e.json_var("pinned")), sorted(names))
        e.run("dock-sync")
        dock = e.json_var("dock_apps")
        self.assertEqual(sorted(d["name"] for d in dock), sorted(names))
        self.assertEqual(sorted(label_drawn(d["initial"]) for d in dock), sorted(n[0].upper() for n in names))
        # the widget file draws names with labels only through ltext and initial, and tooltips through name
        with open(WIDGETS, encoding="utf-8") as f:
            widgets = f.read()
        for widget in ("app-tile", "result-row", "dock-item"):
            body = re.search(r"^\(defwidget %s \[.*?(?=^\(def|\Z)" % re.escape(widget), widgets, re.M | re.S).group(0)
            self.assertNotRegex(body, r":text\s+(?:name\b|\{[^}]*\bname\b|\"[^\"]*\$\{name)")
            if widget != "result-row":      # a result row's tooltip names no application
                self.assertRegex(body, r':tooltip\s+"\$\{name\}')
        self.assertRegex(widgets, r":text ltext\b")
        self.assertRegex(widgets, r":text lmsg\b")

    def test_control_characters_and_long_names(self):
        """R-22 and R-5, the script's part: a name holding control characters is pushed as is and confirmed with them
        replaced (an argument cannot hold a NUL); seven very long names still fit in the pushed results."""
        e = self.e
        name = "Zqxctl \x00\x1b[31m\x07 end"
        e.app("zqxctl", name)
        q = e.search_q("zqxctl")
        self.assertEqual(e.json_var("results")[0]["name"], name)
        e.set_state({}, launcher_open=True)
        self.assertEqual(e.run("toggle-pin", q).returncode, 0)
        self.assertEqual(e.last_said(), "pinned Zqxctl ��[31m� end to the launcher")
        for i in range(8):
            e.app(f"zqxlong{i}", f"Zqxlong{i} " + "\U0001F600" * 20000)
        r = e.run("search", "zqxlong")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        res = e.json_var("results")
        self.assertEqual(len(res), 7)
        self.assertTrue(all(len(x["name"]) == 256 for x in res))


class OpenWatch:
    """Opens of the files of one folder, seen by inotify (IN_OPEN), so that a test can tell that nothing opened a named
    pipe or another file it holds. Standard library only (ctypes on the C library's inotify functions)."""

    IN_OPEN, IN_NONBLOCK, IN_CLOEXEC = 0x20, 0o4000, 0o2000000

    def __init__(self, folder):
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(self.IN_NONBLOCK | self.IN_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        if libc.inotify_add_watch(self.fd, os.fsencode(folder), self.IN_OPEN) < 0:
            os.close(self.fd)
            raise OSError(ctypes.get_errno(), "inotify_add_watch")

    def opened(self):
        """The names of the files opened since the watch began (or since the last call)."""
        import struct
        names = []
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                return names
            i = 0
            while i < len(data):
                _, mask, _, size = struct.unpack_from("iIII", data, i)
                name = data[i + 16:i + 16 + size].rstrip(b"\0").decode("utf-8", "replace")
                if mask & self.IN_OPEN and name:
                    names.append(name)
                i += 16 + size

    def close(self):
        os.close(self.fd)


class Icons(Base):
    """R-51 (finding M-1 of the re-check T-12): an entry's icon is used only when its path is a regular file. eww opens
    an icon's path to draw it, and a named pipe there blocks its main loop. A symbolic link counts as what it leads to
    (os.stat), as eww follows it."""

    SPECIAL = ("pipe", "device", "folder", "socket", "link to a pipe", "link to a device", "dangling link")

    def make(self, kind, path, real):
        """Make `path` a file of that kind; `real` is a folder for the files links lead to."""
        import socket
        if kind == "pipe":
            os.mkfifo(path)
        elif kind == "folder":
            os.mkdir(path)
        elif kind == "socket":
            sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sk.bind(path)
            self.sockets.append(sk)
        elif kind == "link to a pipe":
            target = os.path.join(real, os.path.basename(path) + ".fifo")
            os.mkfifo(target)
            os.symlink(target, path)
        elif kind == "link to a device":
            os.symlink("/dev/zero", path)
        elif kind == "dangling link":
            os.symlink(os.path.join(real, "nothing-here"), path)
        elif kind == "regular file":
            with open(path, "w") as f:
                f.write("<svg xmlns='http://www.w3.org/2000/svg'/>")
        elif kind == "link to a regular file":
            target = os.path.join(real, os.path.basename(path) + ".svg")
            with open(target, "w") as f:
                f.write("<svg xmlns='http://www.w3.org/2000/svg'/>")
            os.symlink(target, path)

    def setUp(self):
        super().setUp()
        self.sockets = []

    def tearDown(self):
        for sk in self.sockets:
            sk.close()
        super().tearDown()

    def icons_of(self, text):
        r = self.e.run("search", text, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {el["name"]: el["icon"] for el in self.e.json_var("results")}

    def icon_of(self, name):
        """The icon pushed for the one entry named `name` (a search for its whole name)."""
        return self.icons_of(name.lower()).get(name)

    def test_an_icon_path_that_is_not_a_regular_file_is_no_icon(self):
        """The path an entry names: a named pipe, a device (the path /dev/null itself), a folder, a socket, a link to a
        pipe, a link to a device and a link that leads nowhere are each listed with no icon; a regular file and a link
        to a regular file are used. No pipe is opened, by the script or by the test."""
        e = self.e
        folder, real = os.path.join(e.root, "ic"), os.path.join(e.root, "real")
        os.mkdir(folder)
        os.mkdir(real)
        kinds = self.SPECIAL + ("regular file", "link to a regular file")
        paths = {}
        for i, kind in enumerate(kinds):
            path = "/dev/null" if kind == "device" else os.path.join(folder, f"i{i}")
            if kind != "device":
                self.make(kind, path, real)
            paths[kind] = path
            e.app(f"zqxicon{i}", f"Zqxicon{i:02d}", extra=f"Icon={path}\n")
        watch, watch_real = OpenWatch(folder), OpenWatch(real)
        for i, kind in enumerate(kinds):
            with self.subTest(kind=kind):
                want = paths[kind] if kind in ("regular file", "link to a regular file") else ""
                self.assertEqual(self.icon_of(f"Zqxicon{i:02d}"), want)
        self.assertEqual(watch.opened(), [])
        self.assertEqual([n for n in watch_real.opened() if n.endswith(".fifo")], [])
        watch.close()
        watch_real.close()

    def test_a_file_of_the_icon_folders_that_is_not_a_regular_file_is_not_indexed(self):
        """The icon folders (here ~/.local/share/icons): a name.png or name.svg that is a named pipe, a folder, a socket,
        a link to a pipe, a link to a device or a link that leads nowhere is not indexed, so an entry naming it has no
        icon; a regular file and a link to a regular file are indexed. No pipe is opened."""
        e = self.e
        icons = os.path.join(e.home, ".local", "share", "icons", "hicolor", "48x48", "apps")
        real = os.path.join(e.root, "real")
        os.makedirs(icons)
        os.mkdir(real)
        kinds = tuple(k for k in self.SPECIAL if k != "device") + ("regular file", "link to a regular file")
        for i, kind in enumerate(kinds):
            self.make(kind, os.path.join(icons, f"zqxicn{i}.png"), real)
            e.app(f"zqxicon{i}", f"Zqxicon{i:02d}", extra=f"Icon=zqxicn{i}\n")
        watch, watch_real = OpenWatch(icons), OpenWatch(real)
        for i, kind in enumerate(kinds):
            with self.subTest(kind=kind):
                want = os.path.join(icons, f"zqxicn{i}.png") if kind in ("regular file", "link to a regular file") else ""
                self.assertEqual(self.icon_of(f"Zqxicon{i:02d}"), want)
        # the one opened is the folder named like an icon, which the walk of the icon folders enters as a folder
        self.assertEqual(set(watch.opened()) - {f"zqxicn{kinds.index('folder')}.png"}, set())
        self.assertEqual([n for n in watch_real.opened() if n.endswith(".fifo")], [])
        watch.close()
        watch_real.close()

    def test_a_stored_index_whose_icon_is_not_a_regular_file_is_built_again(self):
        """The check of a stored index (the cache, which any program of the user can write): an icon there that is not
        a regular file (or not an absolute path) makes the index be built again, so the entry is listed with the icon
        its own entry names, never with the one the cache held."""
        e = self.e
        good = os.path.join(e.root, "good.svg")
        self.make("regular file", good, e.root)
        e.app("zqxcached", "Zqxcached", extra=f"Icon={good}\n")
        self.assertEqual(self.icons_of("zqxcached"), {"Zqxcached": good})
        cache = os.path.join(e.home, ".cache", "ink", "apps.json")
        fifo = os.path.join(e.root, "cached-fifo")
        os.mkfifo(fifo)
        watch = OpenWatch(e.root)
        for kind, path in (("pipe", fifo), ("folder", e.root), ("device", "/dev/null"), ("relative", "good.svg")):
            with self.subTest(kind=kind):
                with open(cache) as f:
                    data = json.load(f)
                for a in data:
                    if a["id"] == "zqxcached":
                        a["icon"] = path
                with open(cache, "w") as f:
                    json.dump(data, f)
                t = time.time() + 60
                os.utime(cache, (t, t))
                self.assertEqual(self.icons_of("zqxcached"), {"Zqxcached": good})
        self.assertNotIn("cached-fifo", watch.opened())
        watch.close()


class Lists(Base):
    HOSTILE_LINES = [b"$(touch M)", b"`touch M`", b"-zqxone", b"zqxone;touch M", b"zqx a'b", b"zqxone && touch M",
                     b"\xff\xfe", b"zqx\x00one", b"\x1b[31mzqxone", b"--help", b"zqxone\x0bx", b"%7Aqxone",
                     b"zqx%20one", b"~zqxone", b"x" * 100000]

    def hostile_seen(self):
        bad = [os.fsdecode(line) for line in self.HOSTILE_LINES]
        for c in self.e.calls():
            for a in c["args"]:
                for b in bad:
                    if b in a and not (c["prog"] == "eww" and a.startswith(("query=",))):
                        yield c["prog"], b

    def test_hostile_lines_reach_no_program(self):
        """R-3: lines of the list files, and values of the cache, are interpreted by nothing."""
        e = self.e
        e.app("zqxone", "Zqxone")
        e.write(e.pins, b"\n".join(self.HOSTILE_LINES + [b"zqxone"]) + b"\n")
        e.write(e.dock, b"\n".join(self.HOSTILE_LINES + [b"zqxone"]) + b"\n")
        e.set_state({}, launcher_open=True)
        for args in (["pinned"], ["dock-sync"], ["dock"], ["search", "zqx"], ["nav", "next"]):
            with self.subTest(args=args):
                e.clear_log()
                self.assertEqual(e.run(*args).returncode, 0)
                self.assertEqual(list(self.hostile_seen()), [])
        self.assertEqual([p["name"] for p in e.json_var("pinned")], ["Zqxone"])
        self.assertEqual([d["name"] for d in e.json_var("dock_apps")], ["Zqxone"])
        e.nothing_started(self)
        # a cache of the wrong shape is rebuilt; a cache of the right shape is data only
        cache = os.path.join(e.home, ".cache", "ink", "apps.json")
        future = time.time() + 60
        def cached(ident, path=None, **kw):
            el = {"id": ident, "name": "Zqxcache", "icon": "", "initial": "Z", "keywords": "",
                  "path": os.path.join(e.apps_dir, f"{ident}.desktop") if path is None else path}
            el.update(kw)
            return el
        for bad in ([{"id": "$(touch M)", "name": "Zqxcache"}],
                    [cached("zqx\nbad")],
                    [cached("zqxone", id=5)],
                    [cached("zqxone", path=os.path.join(e.root, "elsewhere", "zqxone.desktop"))],
                    [cached("zqxone", path=os.path.join(e.apps_dir, "sub", "zqxone.desktop"))],
                    [cached("zqxone", path=os.path.join(e.apps_dir, "zqxtwo.desktop"))],
                    [{k: v for k, v in cached("zqxone").items() if k != "path"}],
                    {"id": "x"}, "not a list"):
            with self.subTest(cache=bad):
                e.write(cache, json.dumps(bad).encode())
                os.utime(cache, (future, future))
                e.run("search", "zqxcache")
                self.assertEqual(e.json_var("results"), [])
                e.run("search", "zqxone")
                self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxone"])
        # the entry's own file names it differently: the cache, not a rebuild, is what is shown
        hostile = "zqx`touch M`$(touch M);x"
        e.app(hostile, "Zqxfile")
        e.write(cache, json.dumps([cached(hostile)]).encode())
        future = time.time() + 120
        os.utime(cache, (future, future))
        q = e.search_q("zqxcache")
        e.clear_log()
        e.run("launch", q)
        self.started_args(hostile)
        e.nothing_started(self)

    def test_pin_and_dock_refuse_an_unresolved_token(self):
        """R-24: pin, unpin and dock changes only for a token that resolves, or a built-in dock name."""
        e = self.e
        e.app("zqxone", "Zqxone")
        pins, dock = b"zqxone\n", b"terminal\n"
        e.write(e.pins, pins)
        e.write(e.dock, dock)
        e.set_state({}, launcher_open=True)
        for cmd in ("toggle-pin", "dock-toggle"):
            for tok in ("zqxnone", "ZQXONE", "Browser", "browserx", "zqxone.desktop", "zqx%20one"):
                with self.subTest(cmd=cmd, tok=tok):
                    e.run(cmd, tok)
                    self.assertEqual(e.read(e.pins), pins)
                    self.assertEqual(e.read(e.dock), dock)
                    self.assertEqual(e.last_said(), NOT_FOUND)
        e.run("dock-toggle", "browser")
        self.assertEqual(e.read(e.dock), b"terminal\nbrowser\n")
        e.run("dock-toggle", "terminal")
        self.assertEqual(e.read(e.dock), b"browser\n")
        e.run("toggle-pin", "browser")          # a built-in name is a dock name only
        self.assertEqual(e.read(e.pins), pins)
        self.assertEqual(e.last_said(), NOT_FOUND)

    def test_only_qualifying_lines_are_used(self):
        """R-25: a line is used only when, its spaces removed, it names a listed application (letter case ignored) or,
        for the dock, a built-in name or alias."""
        e = self.e
        for ident, name in (("zqxone", "Zqxone"), ("zqxtwo", "Zqxtwo"), ("zqxthree", "Zqxthree")):
            e.app(ident, name)
        e.write(e.pins, b"  ZQXONE  \nzqxnone\n\tzqxtwo\t\nzqxone x\nzqx one\n\x0bzqxthree\n")
        e.write(e.dock, b"Firefox\n TERMINAL\nzqxthree\nzqxnope\nfiles x\n")
        e.run("pinned")
        self.assertEqual([p["name"] for p in e.json_var("pinned")], ["Zqxone", "Zqxtwo"])
        e.run("dock-sync")
        self.assertEqual([d["q"] for d in e.json_var("dock_apps")], ["browser", "terminal", "zqxthree"])

    def test_non_utf8_long_and_control_lines(self):
        """R-26: bytes that are not UTF-8, lines of any length and control characters leave the launcher, the dock and
        the strip working, with the qualifying lines used."""
        e = self.e
        e.app("zqxone", "Zqxone")
        e.app("zqxtwo", "Zqxtwo")
        junk = [b"\xff\xfe\xfd", b"\xc3", b"a" * 2_000_000, b"zqx\x01one", b"\x00\x00", b"\x1b[31m", b"\r", b""]
        e.write(e.pins, b"\n".join(junk + [b"zqxone"] + junk) + b"\n")
        e.write(e.dock, b"\n".join(junk + [b"zqxtwo", b"terminal"] + junk))
        e.set_state({}, launcher_open=True)
        for args in (["pinned"], ["dock-sync"], ["dock"], ["search", "zqx"], ["nav", "next"]):
            with self.subTest(args=args):
                r = e.run(*args)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual([p["name"] for p in e.json_var("pinned")], ["Zqxone"])
        self.assertEqual([d["name"] for d in e.json_var("dock_apps")], ["Zqxtwo", "Terminal"])
        r = e.run("toggle-pin", e.search_q("zqxtwo"))
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual([p["name"] for p in e.json_var("pinned")], ["Zqxone", "Zqxtwo"])

    def test_identifier_written_as_one_line(self):
        """R-27: an identifier written to a list file is one line holding exactly that identifier."""
        e = self.e
        for ident in ("zqx a'b", "-zqxdash", "zqxé漢", "zqx\\x"):
            e.app(ident, "Zqxone " + ident)
        e.write(e.pins, b"")
        e.write(e.dock, b"")
        for ident in ("zqx a'b", "-zqxdash", "zqxé漢", "zqx\\x"):
            q = e.search_q("zqxone " + ident)
            e.run("toggle-pin", q)
            e.run("dock-toggle", q)
            self.assertEqual(e.read(e.pins).split(b"\n")[-2], ident.encode())
            self.assertEqual(e.read(e.dock).split(b"\n")[-2], ident.encode())
        self.assertEqual(e.read(e.pins), "zqx a'b\n-zqxdash\nzqxé漢\nzqx\\x\n".encode())

    def test_unused_lines_kept_in_place(self):
        """R-35: a rewrite keeps every line the launcher does not use, unchanged and in its place."""
        e = self.e
        for ident in ("zqxone", "zqxtwo", "zqxthree"):
            e.app(ident, ident.capitalize())
        pins = [b"# my pins", b"\xff\xfe", b"zqxone", b"zqxnone", b"  zqxtwo\r", b"x" * 5000, b"", b"\x01"]
        e.write(e.pins, b"\n".join(pins) + b"\n")
        e.run("toggle-pin", "zqxthree")
        self.assertEqual(e.read(e.pins), b"\n".join(pins + [b"zqxthree"]) + b"\n")
        e.run("toggle-pin", "zqxone")
        self.assertEqual(e.read(e.pins), b"\n".join([p for p in pins if p != b"zqxone"] + [b"zqxthree"]) + b"\n")
        dock = [b"# dock", b"zqxnone", b"Firefox", b"\xff", b"zqxtwo", b"  "]
        e.write(e.dock, b"\n".join(dock) + b"\n")
        e.run("dock-toggle", "zqxone")
        self.assertEqual(e.read(e.dock), b"\n".join(dock + [b"zqxone"]) + b"\n")
        e.run("dock-toggle", "browser")
        self.assertEqual(e.read(e.dock), b"\n".join([d for d in dock if d != b"Firefox"] + [b"zqxone"]) + b"\n")


    def test_list_written_through_a_temporary_file_and_a_rename(self):
        """R-44: a list file that is a plain file is written through a temporary file in the same folder and a rename:
        the list is replaced in one step with its permission bits kept, a write cut short leaves the list as it was and
        no partial file, and a list that cannot be written is left as it was."""
        e = self.e
        e.app("zqxone", "Zqxone")
        e.app("zqxtwo", "Zqxtwo")
        folder = os.path.dirname(e.pins)
        pins = b"# mine\n" + b"x" * 7000 + b"\nzqxone\n"
        e.write(e.pins, pins)
        os.chmod(e.pins, 0o640)
        before = os.stat(e.pins).st_ino
        e.set_state({}, launcher_open=True)
        e.run("toggle-pin", "zqxtwo")
        self.assertEqual(e.read(e.pins), pins + b"zqxtwo\n")
        st = os.stat(e.pins)
        self.assertNotEqual(st.st_ino, before, "the list was rewritten in place, not replaced by a rename")
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o640)
        self.assertEqual(sorted(os.listdir(folder)), ["pinned"])
        # a write cut short (the file size limit stops it after 2 KiB): the list is as it was, no partial file is left
        e.write(e.pins, pins)
        e.run("toggle-pin", "zqxtwo", wrap=["/bin/bash", "-c", 'ulimit -f 2 && exec "$@"', "bash"])
        self.assertEqual(e.read(e.pins), pins)
        self.assertEqual(sorted(os.listdir(folder)), ["pinned"])
        e.clear_log()       # the recorders ran under the same file size limit and may have cut their own log line
        # a folder that cannot be written: the list is as it was, and the person is told
        os.chmod(folder, 0o500)
        try:
            e.run("toggle-pin", "zqxtwo")
            self.assertEqual(e.read(e.pins), pins)
            self.assertEqual(e.last_said(), "the pinned list could not be written")
            e.run("dock-toggle", "zqxtwo")
            self.assertFalse(os.path.exists(e.dock))
            self.assertEqual(e.last_said(), "the dock list could not be written")
        finally:
            os.chmod(folder, 0o700)
        self.assertEqual(sorted(os.listdir(folder)), ["pinned"])
        # a new list file gets the usual mode
        e.run("dock-toggle", "zqxtwo")
        self.assertEqual(e.read(e.dock), b"browser\nterminal\nfiles\nsettings\nzqxtwo\n")
        self.assertEqual(stat.S_IMODE(os.stat(e.dock).st_mode), 0o644)

    def test_list_that_is_a_link_is_not_written(self):
        """R-44: when a list file is a link, nothing is written (the link and what it leads to stay as they are) and
        the launcher says that the list is managed elsewhere."""
        e = self.e
        e.app("zqxone", "Zqxone")
        target = os.path.join(e.root, "managed")
        os.makedirs(target)
        e.write(os.path.join(target, "pinned"), b"zqxone\n")
        e.write(os.path.join(target, "dock"), b"terminal\n")
        os.makedirs(os.path.dirname(e.pins), exist_ok=True)
        os.symlink(os.path.join(target, "pinned"), e.pins)
        os.symlink(os.path.join(target, "dock"), e.dock)
        e.set_state({}, launcher_open=True)
        # the lists are still read through their links
        e.run("pinned")
        self.assertEqual([p["name"] for p in e.json_var("pinned")], ["Zqxone"])
        for cmd, which in (("toggle-pin", "pinned"), ("dock-toggle", "dock")):
            with self.subTest(cmd=cmd):
                e.run(cmd, "zqxone")
                self.assertTrue(os.path.islink(os.path.join(os.path.dirname(e.pins), which)))
                self.assertEqual(os.readlink(os.path.join(os.path.dirname(e.pins), which)),
                                 os.path.join(target, which))
                self.assertEqual(e.last_said(), f"the {which} list is managed elsewhere: it was not changed")
        self.assertEqual(e.read(os.path.join(target, "pinned")), b"zqxone\n")
        self.assertEqual(e.read(os.path.join(target, "dock")), b"terminal\n")
        # a link that leads nowhere is a link too
        os.unlink(os.path.join(target, "pinned"))
        e.run("toggle-pin", "zqxone")
        self.assertTrue(os.path.islink(e.pins))
        self.assertFalse(os.path.exists(os.path.join(target, "pinned")))
        self.assertEqual(sorted(os.listdir(os.path.dirname(e.pins))), ["dock", "pinned"])
        e.nothing_started(self)

    def test_confirmation_cleared_without_a_shell(self):
        """R-31: the confirmation line is cleared after a few seconds by the script itself, and only when it still
        holds the message; no shell is started."""
        e = self.e
        e.app("zqxone", "Zqxone")
        e.set_state({}, launcher_open=True)
        e.place_script(as_shipped=True)
        t0 = time.monotonic()
        with e.begin("toggle-pin", "zqxone") as p:
            self.assertTrue(e.wait_var("lmsg", "pinned Zqxone to the launcher"), e.var("lmsg"))
            shown = time.monotonic()
            self.assertEqual(p.wait(timeout=30), 0)
        self.assertEqual(e.var("lmsg"), "")
        self.assertGreaterEqual(time.monotonic() - t0, 2.4)      # it stayed up MESSAGE_SECONDS
        self.assertLess(time.monotonic() - shown, 8)             # and not much longer
        # a newer message is not cleared by the older one's clearing
        with e.begin("toggle-pin", "zqxone") as older:
            self.assertTrue(e.wait_var("lmsg", "unpinned Zqxone"), e.var("lmsg"))
            time.sleep(1.2)
            with e.begin("dock-toggle", "zqxone") as newer:
                self.assertTrue(e.wait_var("lmsg", "added Zqxone to the dock"), e.var("lmsg"))
                self.assertEqual(older.wait(timeout=30), 0)
                self.assertIsNone(newer.poll(), "the newer message's command ended before the older one's")
                self.assertEqual(e.var("lmsg"), "added Zqxone to the dock")
                self.assertEqual(newer.wait(timeout=30), 0)
        self.assertEqual(e.var("lmsg"), "")
        self.assertEqual(e.calls("sh"), [])

    def test_the_script_starts_no_copy_of_itself(self):
        """R-55: the script never starts itself by its own path. As soon as it runs (at its first call of the widget
        program) its own file is replaced by a recorder, as a program that rewrote it would (the re-check T-20,
        reproduction A01): in every command that shows a confirmation, and in a start, the recorder is never run."""
        e = self.e
        e.app("zqxone", "Zqxone")
        e.app("zqxgone", "Zqxgone", exec_line="zqx-no-such-program")
        e.set_state({}, launcher_open=True)
        fake = os.path.join(e.bin, "eww-real")
        os.rename(os.path.join(e.bin, "eww-wayland"), fake)
        swap = os.path.join(e.root, "swap")
        e._exe(os.path.join(e.bin, "eww-wayland"),
               "#!/usr/bin/python3 -I\nimport os, sys\ntry:\n    os.replace(%r, %r)\nexcept OSError:\n    pass\n"
               "os.execv(%r, [%r] + sys.argv[1:])\n" % (swap, e.script, fake, fake))
        for args in (("toggle-pin", "zqxone"), ("dock-toggle", "zqxone"), ("launch", "zqx-unknown"), ("launch", "%"),
                     ("launch", "zqxgone"), ("launch", "zqxone"), ("search", "zqx"), ("pinned",), ("nav", "next")):
            with self.subTest(command=args):
                e.place_script(as_shipped=True)
                e._exe(swap, RECORDER % ("script:apps", e.log, e.exits))
                e.clear_log()
                e.run(*args)
                time.sleep(0.3)      # a copy started at the end would still have to write its record
                self.assertFalse(os.path.exists(swap), "the script's file was not replaced: the case shows nothing")
                self.assertEqual(e.calls("script:apps"), [])
        # the command the script once started itself with is no command any more
        e.place_script(as_shipped=True)
        e.clear_log()
        self.assertEqual(e.run("clear-message", "x").returncode, 2)
        self.assertEqual(e.calls(), [])


ALLOWED_PROGRAMS = {"eww", "swaymsg", "notify-send", "gtk-launch", "gtk4-launch"}
STUCK_MARK = "ink-eww-stuck"    # the mark of an unanswered close (R-50), a literal of the script and of the guard
CLOSE_ARGS = ["close", "dashboard", "launcher", "expose"]


class Close(Base):
    """Q-19 of feature 0009 (R-31 as written): the launcher closes itself by starting the widget program and the window
    manager by argument lists, as `dash close` did; it starts no shell and no script of the session."""

    def assert_closed_directly(self):
        e = self.e
        self.assertEqual([c["prog"] for c in e.calls() if c["prog"] not in ALLOWED_PROGRAMS], [])
        mode = ("swaymsg", ["-q", "mode", "default"])
        close = ("eww", CLOSE_ARGS)
        seen = [(c["prog"], c["args"]) for c in e.calls()]
        self.assertEqual(seen.count(close), 1, seen)
        self.assertEqual(seen.count(mode), 1, seen)
        # the window manager leaves the launcher's mode, then the windows close, in the order of `dash close`
        self.assertLess(seen.index(mode), seen.index(close))

    def test_closing_starts_no_shell_and_no_session_script(self):
        e = self.e
        e.app("zqxclose", "Zqxclose")
        e.app("zqxgone", "Zqxgone", exec_line="zqx-no-such-program")
        with self.subTest(way="Enter"):
            e.set_state({}, launcher_open=True)
            e.run("search", "zqxclose")
            e.clear_log()
            self.assertEqual(e.enter("zqxclose").returncode, 0)
            self.started_args("zqxclose")
            self.assert_closed_directly()
        with self.subTest(way="a click on a result"):
            q = e.search_q("zqxclose")
            e.clear_log()
            self.assertEqual(e.run("launch", q).returncode, 0)
            self.started_args("zqxclose")
            self.assert_closed_directly()
        with self.subTest(way="a start that fails"):
            e.recorder("gtk-launch", exit_code=1)
            e.clear_log()
            self.assertNotEqual(e.run("launch", q).returncode, 0)
            self.assertEqual([a[2] for a in e.args("notify-send")], ["Could not start"])
            self.assert_closed_directly()
            e.recorder("gtk-launch", exit_code=0)
        with self.subTest(way="an entry whose program cannot be found"):
            q = e.search_q("zqxgone")
            e.clear_log()
            self.assertNotEqual(e.run("launch", q).returncode, 0)
            self.assertEqual(e.calls("gtk-launch"), [])
            self.assertEqual([a[2:] for a in e.args("notify-send")], [["Could not start", "Zqxgone"]])
            self.assert_closed_directly()
        e.nothing_started(self)

    def test_a_failed_close_leaves_nothing_the_next_enter_starts(self):
        """A failure of the window manager or of the widget program while closing (an error, or no answer) ends the
        start in a bounded time, and the next Enter on the same field starts nothing: the launcher is either closed or
        still shows the list that was used."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        for failure in ("swaymsg fails", "eww fails", "eww does not answer"):
            with self.subTest(failure=failure):
                flags = {"close_fail": {"eww fails": "exit", "eww does not answer": "hang"}.get(failure)}
                e.recorder("swaymsg", exit_code=1 if failure == "swaymsg fails" else 0)
                e.set_state({}, launcher_open=True, **flags)
                e.run("search", "zqxclose")
                e.clear_log()
                t0 = time.monotonic()
                self.assertEqual(e.enter("zqxclose").returncode, 0)
                self.assertLess(time.monotonic() - t0, 15)
                self.started_args("zqxclose")
                # both steps of the close were tried, whichever failed
                self.assertIn(["-q", "mode", "default"], e.args("swaymsg"))
                self.assertIn(CLOSE_ARGS, e.args("eww"))
                e.clear_log()
                self.assertEqual(e.enter("zqxclose").returncode, 0)
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.calls("gtk4-launch"), [])
                e.nothing_started(self)
        e.recorder("swaymsg", exit_code=0)

    def test_closing_keeps_the_lock_of_the_session_commands(self):
        """As `dash close`: the close waits up to 2 s for the lock that orders the session's open and close commands,
        closes without it when it stays held (and leaves it to its holder), removes one left over for more than 45 s,
        and releases the lock it took."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        lock = os.path.join(e.env["XDG_RUNTIME_DIR"], "ink-dash.lock.d")
        for held in ("free", "held", "held for 36 s by a slow command", "left over"):
            with self.subTest(lock=held):
                if held != "free":
                    os.mkdir(lock)
                if held not in ("free", "held"):
                    t = time.time() - (60 if held == "left over" else 36)
                    os.utime(lock, (t, t))
                e.set_state({}, launcher_open=True)
                e.run("search", "zqxclose")
                e.clear_log()
                t0 = time.monotonic()
                self.assertEqual(e.enter("zqxclose").returncode, 0)
                took = time.monotonic() - t0
                self.started_args("zqxclose")
                self.assertIn(CLOSE_ARGS, e.args("eww"))
                self.assertEqual(os.path.isdir(lock), held.startswith("held"))
                if held.startswith("held"):
                    self.assertGreaterEqual(took, 1.9)
                    os.rmdir(lock)

    def test_a_left_over_lock_is_removed_only_by_the_holder_of_its_removal(self):
        """Finding L-3 of the re-check T-12: two commands that judge the same left-over lock (older than 45 s) could
        both remove it, the second removing the lock the first had just taken, and both hold it. A left-over lock is
        removed only while holding the flock of ink-dash.lock.reap in the runtime folder (which `dash` takes too):
        while another holds it, the close leaves the lock alone, waits its 2 s and closes without it; once it is free,
        the lock is removed, taken and released."""
        import fcntl
        e = self.e
        e.app("zqxclose", "Zqxclose")
        run = e.env["XDG_RUNTIME_DIR"]
        lock = os.path.join(run, "ink-dash.lock.d")
        os.mkdir(lock)
        t = time.time() - 60
        os.utime(lock, (t, t))
        e.set_state({}, launcher_open=True)
        q = e.search_q("zqxclose")
        reap = os.open(os.path.join(run, "ink-dash.lock.reap"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(reap, fcntl.LOCK_EX)
        try:
            t0 = time.monotonic()
            self.assertEqual(e.run("launch", q).returncode, 0)
            self.assertGreaterEqual(time.monotonic() - t0, 1.9)
            self.assertIn(CLOSE_ARGS, e.args("eww"))
            self.assertTrue(os.path.isdir(lock))
            self.assertLess(os.stat(lock).st_mtime, time.time() - 50, "the left-over lock was replaced")
        finally:
            os.close(reap)
        e.clear_log()
        t0 = time.monotonic()
        self.assertEqual(e.run("launch", q).returncode, 0)
        self.assertLess(time.monotonic() - t0, 1.9)
        self.assertFalse(os.path.lexists(lock))

    def test_a_removal_file_left_writable_is_created_again(self):
        """Finding L-3 of the re-check T-20 (plan 0009 T-22): the file whose flock orders the removal of a left-over
        lock, left writable by its group by an earlier version, is removed and created again, private, and the lock is
        removed; one that is a link is neither followed nor removed, and the lock stays (the close is made without it).
        The same in scripts/dash: test-session-scripts.sh, case dash-writable-reap."""
        e = self.e
        run = e.env["XDG_RUNTIME_DIR"]
        lock, reap = os.path.join(run, "ink-dash.lock.d"), os.path.join(run, "ink-dash.lock.reap")
        target = os.path.join(e.root, "target")
        for kind in ("writable by its group", "a link to such a file"):
            with self.subTest(kind=kind):
                os.makedirs(lock, exist_ok=True)
                t = time.time() - 60
                os.utime(lock, (t, t))
                path = reap if kind == "writable by its group" else target
                with open(path, "w"):
                    pass
                os.chmod(path, 0o664)
                if path == target:
                    os.unlink(reap)
                    os.symlink(target, reap)
                e.set_state({}, launcher_open=True)
                e.clear_log()
                self.assertEqual(e.close_alone().returncode, 0)
                self.assertIn(CLOSE_ARGS, e.args("eww"))
                if path == reap:
                    self.assertFalse(os.path.lexists(lock))
                    self.assertEqual(stat.S_IMODE(os.lstat(reap).st_mode), 0o600)
                else:
                    self.assertTrue(os.path.isdir(lock))
                    self.assertTrue(os.path.islink(reap))
                    self.assertEqual(stat.S_IMODE(os.lstat(target).st_mode), 0o664)

    def test_no_lock_outside_the_runtime_folder(self):
        """Finding L-3 of the re-check T-12: the lock of the session's commands is taken in the session's runtime folder
        only. With no runtime folder, a relative one, one that is a link, or one that others may write to, the close
        takes no lock anywhere (not in /tmp, where another user could hold it and make every close wait), does not wait
        for one, and is still asked. (Since plan 0009 T-22 no start goes as far as its close without a usable folder,
        R-54: the close is run alone.)"""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        q = e.search_q("zqxclose")
        real = e.env["XDG_RUNTIME_DIR"]
        link = os.path.join(e.root, "run-link")
        os.symlink(real, link)
        shared = os.path.join(e.root, "run-shared")
        os.mkdir(shared)
        os.chmod(shared, 0o777)
        os.makedirs(os.path.join(e.cwd, "relative", "run"))
        tmp_lock = "/tmp/ink-dash.lock.d"
        candidates = [tmp_lock] + [os.path.join(d, "ink-dash.lock.d")
                                   for d in (real, link, shared, os.path.join(e.cwd, "relative", "run"), e.root)]
        e.env["TEST_LOCK_PATHS"] = ":".join(candidates)
        # R-53: a link written with a trailing slash or a last part `.` (the open would follow it), and a last part
        # `..` (the folder above, here the test's own, 0700), are refused as well
        for runtime in (None, "", "relative/run", link, shared, link + "/", link + "//", link + "/.",
                        os.path.join(real, "..")):
            with self.subTest(runtime=runtime):
                self.assertFalse(os.path.lexists(tmp_lock), f"{tmp_lock} exists already: this case cannot tell")
                if runtime is None:
                    e.env.pop("XDG_RUNTIME_DIR", None)
                else:
                    e.env["XDG_RUNTIME_DIR"] = runtime
                e.set_state({}, launcher_open=True)
                if os.path.exists(e.state + ".locks"):
                    os.unlink(e.state + ".locks")
                e.clear_log()
                t0 = time.monotonic()
                self.assertEqual(e.close_alone().returncode, 0)
                self.assertLess(time.monotonic() - t0, 1.9)
                self.assertIn(CLOSE_ARGS, e.args("eww"))
                with open(e.state + ".locks") as f:
                    self.assertEqual([json.loads(line) for line in f], [[]])
        # the session's own folder written with a trailing slash is that folder: the lock is taken there
        e.env["XDG_RUNTIME_DIR"] = real + "/"
        e.set_state({}, launcher_open=True)
        os.unlink(e.state + ".locks")
        e.run("launch", q)
        with open(e.state + ".locks") as f:     # (the link of the test names the same folder)
            self.assertEqual([json.loads(line) for line in f],
                             [[os.path.join(real, "ink-dash.lock.d"), os.path.join(link, "ink-dash.lock.d")]])
        self.assertFalse(os.path.lexists(os.path.join(real, "ink-dash.lock.d")), "the lock was not released")
        e.env["XDG_RUNTIME_DIR"] = real
        del e.env["TEST_LOCK_PATHS"]

    def mark(self):
        return os.path.join(self.e.env["XDG_RUNTIME_DIR"], STUCK_MARK)

    def assert_mark(self, marked):
        e = self.e
        self.assertEqual(os.path.lexists(self.mark()), marked)
        if marked:
            st = os.lstat(self.mark())
            self.assertTrue(stat.S_ISREG(st.st_mode))
            self.assertEqual(st.st_size, 0)
            self.assertEqual(st.st_uid, os.getuid())
            self.assertEqual(stat.S_IMODE(st.st_mode) & 0o077, 0)
        # nothing else appears in the runtime folder but what the script already kept there
        self.assertEqual(sorted(set(os.listdir(e.env["XDG_RUNTIME_DIR"])) - {"ink-apps-run", STUCK_MARK}), [])

    def test_an_unanswered_close_leaves_an_empty_mark_and_starts_nothing(self):
        """R-50 as replaced on 2026-12-12: the close counts as carried out only when, within its 6 s, eww's main loop
        answers a question about its open windows with a list that names the bar or the dock and not the launcher;
        otherwise the script leaves the fixed mark in the runtime folder, empty and its own, and starts no program to
        that end. Not carried out: a close that does not end, a close refused with the launcher still listed, a main
        loop that does not answer (eww 0.6's client then reports success with nothing: the reviewer's H-1 of the
        re-check T-12), a list without the bar and the dock. A main loop that is only slow answers in time and leaves
        none; so do the windows of an upright screen, the dock and no bar (Q-25). The mark is left within about 6 s of
        the close, and the request that asks whether eww runs (ping, answered without the main loop) is never asked."""
        e = self.e
        e.app("zqxclose", "Zqxclose <b>x</b> \\n")
        for case, flags, marked in (
                ("carried out", {}, False),
                ("refused, the launcher still listed", {"close_fail": "exit"}, True),
                ("does not end", {"close_fail": "hang"}, True),
                ("the main loop does not answer: success with nothing", {"blocked": True}, True),
                ("a list without the bar and the dock (the strip only)", {"bar": "strip-0: strip\n"}, True),
                ("the windows of an upright screen: the dock, no bar (Q-25)",
                 {"bar": "dock-0: dock\nclock-0: clock-big\nwsd-0: ws-dock\n"}, False),
                ("a slow main loop, answering within 6 s", {"active_empty": 25}, False)):
            with self.subTest(case=case):
                if os.path.lexists(self.mark()):
                    os.unlink(self.mark())
                flags = dict(flags)
                late = {k: flags.pop(k) for k in ("blocked", "active_empty") if k in flags}
                e.set_state({}, launcher_open=True, **flags)
                e.run("search", "zqxclose")
                e.set_flags(**late)
                e.clear_log()
                t0 = time.monotonic()
                if late:
                    # a main loop that does not answer, or answers late, gives Enter nothing of the launcher to read
                    # (it then starts nothing, R-6): the start is a click (`launch`), which reads nothing of it
                    self.assertEqual(e.run("launch", "zqxclose").returncode, 0)
                else:
                    self.assertEqual(e.enter("zqxclose").returncode, 0)
                self.assertLess(time.monotonic() - t0, 11)
                self.assertNotIn(["ping"], e.args("eww"))
                self.assertIn(["active-windows"], e.args("eww"))
                self.started_args("zqxclose")
                self.assert_closed_directly()
                self.assert_mark(marked)
        e.nothing_started(self)

    def test_a_close_counts_when_the_answer_names_the_dock(self):
        """R-50 as replaced on 2026-12-12 (Q-25): a session whose screens are all upright opens the dock and no bar. A
        close whose answer names the dock and not the launcher is carried out: no mark is left, so the session's guard
        asks no recovery, and the script starts nothing else. An answer that names the dock and the launcher, one that
        names neither the bar nor the dock, one whose windows only hold `bar` or `dock` in their names, and one that
        names them under ids the session's layout never gives, are not carried out: the mark is left."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        for case, flags, marked in (
                ("the dock, its clock and its workspace cells, no bar",
                 {"bar": "dock-0: dock\nclock-0: clock-big\nwsd-0: ws-dock\n"}, False),
                ("a landscape screen and an upright one",
                 {"bar": "bar-0: bar\nstrip-0: strip\ndock-1: dock\nclock-1: clock-big\nwsd-1: ws-dock\n"}, False),
                ("the dock and the launcher (the close refused)", {"bar": "dock-0: dock\n", "close_fail": "exit"}, True),
                ("the dock and the launcher's window under another id", {"bar": "dock-0: dock\nqx: launcher-long\n"}, True),
                ("neither the bar nor the dock",
                 {"bar": "strip-0: strip\nclock-0: clock-big\nwsd-0: ws-dock\nexpose: expose\n"}, True),
                ("windows whose names only hold bar or dock",
                 {"bar": "wsd-0: ws-dock\ntoolbar-0: toolbar\ndock-0: docker\nbar-0: bars\nbar-1: sidebar\n"}, True),
                ("the bar and the dock under ids the layout does not give",
                 {"bar": "bar: bar\ndock: dock\nbar-x: bar\ndock-0: bar\nbar-1: dock\nqxtry-dock: dock\n"}, True)):
            with self.subTest(case=case):
                if os.path.lexists(self.mark()):
                    os.unlink(self.mark())
                e.set_state({}, launcher_open=True, **flags)
                e.run("search", "zqxclose")
                e.clear_log()
                self.assertEqual(e.enter("zqxclose").returncode, 0)
                self.assertIn(["active-windows"], e.args("eww"))
                self.started_args("zqxclose")
                self.assert_closed_directly()
                self.assert_mark(marked)
        e.nothing_started(self)

    def test_a_click_is_given_the_time_of_its_close(self):
        """eww stops a button's command at the widget's :timeout: one stopped before the end of its close would leave no
        mark, and nothing would recover the session (R-50). The 2 s of the lock, the 6 s of the close, and room for the start."""
        with open(WIDGETS, encoding="utf-8") as f:
            widgets = f.read().split("(defwidget ")
        limits = [re.search(r':timeout "(\d+)s"', w) for w in widgets if "scripts/apps launch " in w]
        self.assertEqual(len(limits), 3)
        for found in limits:
            self.assertGreaterEqual(int(found[1]), 2 + load_module().CLOSE_WAIT + 4)

    def test_which_windows_show_a_carried_out_close(self):
        """R-50 as replaced on 2026-12-12: the windows that show a close was carried out are the bar and the dock of the
        session's layout as scripts/screens opens them, one per screen (the window `bar` with the id bar-N, the window
        `dock` with the id dock-N, N in ASCII digits), each matched as a whole name, never as a part of one; the
        launcher's window in the answer, under any id, makes it not carried out. The judgement itself, on the answers
        given to it (the close and the questions are stand-ins in the process, its 6 s cut to 0.3 s)."""
        mod = load_module()
        mod.CLOSE_WAIT = 0.3

        class Spawn:
            DEVNULL, SubprocessError, TimeoutExpired = subprocess.DEVNULL, subprocess.SubprocessError, subprocess.TimeoutExpired

            @staticmethod
            def run(argv, **kw):
                return subprocess.CompletedProcess(argv, 0)

        mod.subprocess = Spawn
        cases = [
            (b"bar-0: bar\n", 0, True),
            (b"bar-0: bar\nstrip-0: strip\n", 0, True),
            (b"bar-12: bar\n", 0, True),
            (b"dock-0: dock\nclock-0: clock-big\nwsd-0: ws-dock\n", 0, True),
            (b"dock-1: dock\n", 0, True),
            (b"bar-0: bar\ndock-1: dock\n", 0, True),
            (b"  dock-0:  dock  \r\n", 0, True),
            (b"dock-0: dock\nlauncher: launcher-long\n", 0, False),
            (b"dock-0: dock\nqx: launcher-wide\n", 0, False),
            (b"bar-0: bar\nlauncher: launcher-wide\n", 0, False),
            (b"strip-0: strip\nclock-0: clock-big\nwsd-0: ws-dock\n", 0, False),
            (b"expose: expose\n", 0, False),
            (b"probe: clock-big\n", 0, False),
            (b"wsd-0: ws-dock\n", 0, False),
            (b"toolbar-0: toolbar\n", 0, False),
            (b"sidebar-0: sidebar\n", 0, False),
            (b"dock-0: docker\n", 0, False),
            (b"dock-0: dock-big\n", 0, False),
            (b"bar-0: bars\n", 0, False),
            (b"bar-0: sidebar\n", 0, False),
            (b"bar: bar\n", 0, False),
            (b"dock: dock\n", 0, False),
            (b"bar-x: bar\n", 0, False),
            (b"bar-: bar\n", 0, False),
            (b"bar-0-1: bar\n", 0, False),
            (b"bar-0: dock\n", 0, False),
            (b"dock-0: bar\n", 0, False),
            ("bar-٣: bar\n".encode("utf-8"), 0, False),
            (b"Bar-0: Bar\n", 0, False),
            (b"bar-0: Bar\n", 0, False),
            (b"qxtry-dock: dock\n", 0, False),
            (b"", 0, False),
            (b"\n \n", 0, False),
            (b"\xff\n", 0, False),
            (b"bar-0: bar\n", 1, False),
            (b"dock-0: dock\n", 1, False),
        ]
        for out, code, want in cases:
            with self.subTest(answer=out, status=code):
                mod.run_quiet = lambda argv, timeout=5, _o=out, _c=code, **kw: subprocess.CompletedProcess(argv, _c, _o, b"")
                self.assertEqual(mod.close_carried_out(), want)

    def test_a_client_that_cannot_be_started_is_not_a_carried_out_close(self):
        """R-50 (finding L-4 of the re-check T-12): when the widget program's client cannot be started at all, the
        close is not carried out and the mark is left."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        e.set_state({}, launcher_open=True)
        q = e.search_q("zqxclose")
        # exists, cannot be run (PermissionError), and is the only one on the search path (the development
        # environment has an eww of its own in /usr/bin)
        os.chmod(os.path.join(e.bin, "eww-wayland"), 0o644)
        e.env["PATH"] = e.bin
        e.clear_log()
        t0 = time.monotonic()
        self.assertEqual(e.run("launch", q).returncode, 0)
        self.assertLess(time.monotonic() - t0, 11)
        self.started_args("zqxclose")
        self.assertEqual(e.calls("eww"), [])
        self.assert_mark(True)

    def test_an_empty_answer_is_not_a_closed_launcher(self):
        """R-6 and R-50: an empty list of open windows is what eww 0.6's client gives when the main loop does not
        answer; the launcher's state read from it is unknown, never closed."""
        mod = load_module()
        for out, code, want in ((b"", 0, mod.UNKNOWN), (b"\n \n", 0, mod.UNKNOWN), (b"bar-0: bar\n", 0, mod.CLOSED),
                                (b"bar-0: bar\nlauncher: launcher-wide\n", 0, mod.OPEN),
                                (b"bar-0: bar\nlauncher: launcher-wide\n", 1, mod.UNKNOWN), (b"\xff\n", 0, mod.UNKNOWN)):
            with self.subTest(out=out, code=code):
                mod.run_quiet = lambda argv, timeout=5, _o=out, _c=code, **kw: subprocess.CompletedProcess(argv, _c, _o, b"")
                self.assertEqual(mod.launcher_state(), want)

    def test_a_mark_already_there_is_left_as_it_is(self):
        """R-50: the mark is created exclusively and never through a link: a mark already there (one recovery is
        pending), a link or a folder of that name is left as it is, and nothing is written through the link."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        target = os.path.join(e.root, "target")
        for kind in ("file", "link", "dangling link", "folder"):
            with self.subTest(kind=kind):
                for p in (self.mark(), target):
                    if os.path.isdir(p) and not os.path.islink(p):
                        os.rmdir(p)
                    elif os.path.lexists(p):
                        os.unlink(p)
                if kind == "file":
                    with open(self.mark(), "w") as f:
                        f.write("kept")
                elif kind == "link":
                    with open(target, "w") as f:
                        f.write("kept")
                    os.symlink(target, self.mark())
                elif kind == "dangling link":
                    os.symlink(target, self.mark())
                else:
                    os.mkdir(self.mark())
                e.set_state({}, launcher_open=True, close_fail="hang")
                e.run("search", "zqxclose")
                e.clear_log()
                self.assertEqual(e.enter("zqxclose").returncode, 0)
                self.started_args("zqxclose")
                if kind == "file":
                    self.assertEqual(e.read(self.mark()), b"kept")
                elif kind == "link":
                    self.assertTrue(os.path.islink(self.mark()))
                    self.assertEqual(e.read(target), b"kept")
                elif kind == "dangling link":
                    self.assertTrue(os.path.islink(self.mark()))
                    self.assertFalse(os.path.exists(target))
                else:
                    self.assertTrue(os.path.isdir(self.mark()))
                    self.assertEqual(os.listdir(self.mark()), [])

    def test_no_mark_without_a_usable_runtime_folder(self):
        """R-50: the mark goes into the session's runtime folder only, never elsewhere: with no runtime folder, one that
        is a link, or one that others may write to, an unanswered close leaves no mark anywhere (the close run alone:
        no start goes that far without a usable folder since plan 0009 T-22, R-54)."""
        e = self.e
        real = e.env["XDG_RUNTIME_DIR"]
        link = os.path.join(e.root, "run-link")
        os.symlink(real, link)
        shared = os.path.join(e.root, "run-shared")
        os.mkdir(shared)
        os.chmod(shared, 0o777)
        for runtime in (None, "", "relative/run", link, shared, link + "/", link + "/.", os.path.join(real, "..")):
            with self.subTest(runtime=runtime):
                if runtime is None:
                    e.env.pop("XDG_RUNTIME_DIR", None)
                else:
                    e.env["XDG_RUNTIME_DIR"] = runtime
                e.set_state({}, launcher_open=True, close_fail="hang")
                e.clear_log()
                self.assertEqual(e.close_alone().returncode, 0)
                self.assertIn(CLOSE_ARGS, e.args("eww"))
                found = [os.path.join(d, f) for d, _, fs in os.walk(e.root) for f in fs + _ if f == STUCK_MARK]
                self.assertEqual(found, [])
                self.assertFalse(os.path.lexists(os.path.join("/tmp", STUCK_MARK)) and
                                 os.lstat(os.path.join("/tmp", STUCK_MARK)).st_mtime > time.time() - 60)
        e.env["XDG_RUNTIME_DIR"] = real

    def test_the_widget_program_is_started_without_its_shell_wrapper(self):
        """The image's /usr/bin/eww is a shell script in front of eww-wayland: the launcher's script starts eww-wayland
        itself, in every command."""
        e = self.e
        e.app("zqxclose", "Zqxclose")
        e.set_state({}, launcher_open=True)
        for args in (("search", "zqxclose"), ("nav", "next"), ("pinned",), ("toggle-pin", "zqxclose"),
                     ("dock-toggle", "zqxclose")):
            e.run(*args)
        e.enter("zqxclose")
        self.assertNotEqual(e.calls("eww"), [])
        self.assertEqual(e.calls("eww-script"), [])


if __name__ == "__main__":
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "SWAYSOCK", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
        os.environ.pop(var, None)
    if not os.path.isfile(SCRIPT):
        sys.exit(f"no script at {SCRIPT}")
    unittest.main(verbosity=2)
