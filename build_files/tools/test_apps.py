#!/usr/bin/python3 -I
"""Tests of the launcher's script, scripts/apps of the widget configuration (feature 0009).

    python3 -I build_files/tools/test_apps.py [--script PATH] [unittest arguments]

Standard library only. Every test runs the script as a program of its own, in a throwaway home with a throwaway data
folder and runtime folder, with an environment built from nothing: no display, no window manager socket, no session
bus (one test starts a private bus of its own). The programs the script calls (eww, swaymsg, notify-send, sh, the dash
script, gtk-launch, gtk4-launch) are replaced by recorders that write their arguments to a log and exit. In the entry
tests gtk-launch is a stand-in that finds the entry by its identifier in the throwaway data folder and hands it to the
system's GLib (`gio launch`), which interprets its command; the real gtk-launch needs a display, which a test must not
open. Every entry a test can start runs only the recorder `zrec`.

--script runs the same tests against another copy of the script (used to see them fail on the old one).
"""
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

sys.dont_write_bytecode = True     # importing the script must leave no __pycache__ beside it
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "system_files", "etc", "skel", ".config", "eww", "scripts", "apps")
if len(sys.argv) > 2 and sys.argv[1] == "--script":
    SCRIPT = os.path.abspath(sys.argv[2])
    del sys.argv[1:3]
SCRIPT = os.path.abspath(SCRIPT)

PY = "/usr/bin/python3"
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
LOG, STATE = %r, %r
args = sys.argv[1:]
with open(LOG, "a") as f:
    f.write(json.dumps({"prog": "eww", "argv": [os.fsencode(a).hex() for a in args]}) + "\n")
try:
    with open(STATE) as f:
        st = json.load(f)
except OSError:
    st = {"vars": {}, "active": ""}
if args[:1] == ["update"]:
    for kv in args[1:]:
        k, _, v = kv.partition("=")
        st["vars"][k] = v
    with open(STATE + ".tmp", "w") as f:
        json.dump(st, f)
    os.replace(STATE + ".tmp", STATE)
elif args[:1] == ["get"] and len(args) == 2:
    sys.stdout.buffer.write(os.fsencode(st["vars"].get(args[1], "")) + b"\n")
elif args[:1] == ["active-windows"]:
    sys.stdout.write(st["active"])
'''

# The stand-in for gtk-launch in the entry tests: the same lookup by identifier, then GLib's own desktop-entry code.
GLIB_LAUNCH = r'''#!/usr/bin/python3 -I
import json, os, subprocess, sys
LOG = %r
a = sys.argv[1:]
with open(LOG, "a") as f:
    f.write(json.dumps({"prog": "gtk-launch", "argv": [os.fsencode(x).hex() for x in a]}) + "\n")
if len(a) != 2 or a[0] != "--":
    sys.stderr.write("Unknown option\n")
    sys.exit(1)
dirs = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")]
dirs += [d for d in os.environ.get("XDG_DATA_DIRS", "").split(":") if d]
for d in dirs:
    p = os.path.join(d, "applications", a[1] + ".desktop")
    if os.path.isfile(p):
        break
else:
    sys.stderr.write("no such application %%s\n" %% a[1])
    sys.exit(2)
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
        shutil.copyfile(SCRIPT, self.script)
        os.chmod(self.script, 0o755)
        self._exe(os.path.join(self.scripts, "dash"), RECORDER % ("dash", self.log, self.exits))
        for name in ("swaymsg", "notify-send", "sh", "gtk4-launch", "zrec", "zsvc"):
            self.recorder(name)
        if glib:
            self._exe(os.path.join(self.bin, "gtk-launch"), GLIB_LAUNCH % self.log)
        else:
            self.recorder("gtk-launch")
        self._exe(os.path.join(self.bin, "eww"), FAKE_EWW % (self.log, self.state))
        self.set_state({}, launcher_open=False)
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": self.home, "LANG": "C.UTF-8",
                    "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_DATA_DIRS": os.path.join(r, "nodata"), "XDG_CONFIG_DIRS": os.path.join(r, "nodata"),
                    "XDG_RUNTIME_DIR": os.path.join(r, "run"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}

    def close(self):
        time.sleep(0.2)     # the detached recorder of the clearing shell writes its record and ends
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

    def set_state(self, variables, launcher_open):
        with open(self.state, "w") as f:
            json.dump({"vars": variables, "active": "launcher: launcher-wide\n" if launcher_open else ""}, f)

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
                self.assertEqual(e.args("dash"), [["close"]])
                e.clear_log()
                self.assertEqual(e.run("toggle-pin", q).returncode, 0)
                self.assertIn(ident.encode(), e.read(e.pins).split(b"\n"))
                msg = f"pinned {name} to the launcher"
                self.assertEqual(e.var("lmsg"), msg)
                fixed = 'sleep 2.5; [ "$(eww get lmsg)" = "$1" ] && eww update lmsg=""'
                # the clearing shell is started detached: wait for its record
                self.assertEqual([c["args"] for c in e.wait_started(prog="sh")], [["-c", fixed, "sh", msg]])
                self.assertEqual(e.run("toggle-pin", q).returncode, 0)
                self.assertNotIn(ident.encode(), e.read(e.pins).split(b"\n"))
                self.assertEqual(e.run("dock-toggle", q).returncode, 0)
                self.assertIn(ident.encode(), e.read(e.dock).split(b"\n"))
                self.assertEqual(e.var("lmsg"), f"added {name} to the dock")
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
                        self.assertEqual(e.var("lmsg"), NOT_FOUND)
                        self.assertEqual(e.calls("notify-send"), [])
                    else:
                        self.assertEqual(e.args("notify-send"), [["--app-name=Launcher", "--", NOT_FOUND]])
                        self.assertIsNone(e.var("lmsg"))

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
                self.assertEqual(e.var("lmsg"), NOT_FOUND)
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
        self.assertEqual(e.var("lmsg"), NOT_FOUND)
        # Enter on the stale list: the selected place shows `one`, which is gone: nothing starts
        e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": "0"}, launcher_open=True)
        e.clear_log()
        e.run("accept")
        self.assertEqual(e.calls("gtk-launch"), [])
        self.assertEqual(e.var("lmsg"), NOT_FOUND)
        # the second place still shows `two`: it starts, not what the index now holds at that place
        e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": "1"}, launcher_open=True)
        e.clear_log()
        e.run("accept")
        self.started_args("zqxtwo")
        e.clear_log()
        e.run("launch", q_two)
        self.started_args("zqxtwo")
        # a selection that is not a plain number, or out of range, starts nothing
        for sel in ("1; touch M", "x", "", "7", "-9", "1.0"):
            with self.subTest(sel=sel):
                e.set_state({"query": "zqxlist", "results": json.dumps(shown), "sel": sel}, launcher_open=True)
                e.clear_log()
                e.run("accept")
                self.assertEqual(e.calls("gtk-launch"), [])
        # a shown element whose token was tampered with is refused
        for bad in ("zqx a'$(touch M)", 5, None, "-zqxtwo"):
            with self.subTest(bad=bad):
                el = dict(shown[1], q=bad)
                e.set_state({"query": "zqxlist", "results": json.dumps([el]), "sel": "0"}, launcher_open=True)
                e.clear_log()
                e.run("accept")
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.var("lmsg"), NOT_FOUND)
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

    def test_run_starts_best_match_or_nothing(self):
        """R-6: Enter in the field starts the best match for the text as typed, or nothing."""
        e = self.e
        e.app("zqxbest", "Zqxbest")
        e.app("zqxother", "Other zqxbest")
        e.clear_log()
        e.run("run", "zqxbest")
        self.started_args("zqxbest")
        e.clear_log()
        e.run("run", "other zqx")
        self.started_args("zqxother")
        for text in ("zqxnomatch", "zqx'best", "", "   ", "$(touch M)"):
            with self.subTest(text=text):
                e.clear_log()
                self.assertEqual(e.run("run", text).returncode, 0)
                self.assertEqual(e.calls("gtk-launch"), [])
                self.assertEqual(e.calls("notify-send"), [])
        e.nothing_started(self)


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
        self.assertEqual(e.var("lmsg"), f"pinned {name} to the launcher")
        e.run("pinned")
        self.assertIn(name, [p["name"] for p in e.json_var("pinned")])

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
        self.assertEqual(e.var("lmsg"), "pinned Zqxctl ��[31m� end to the launcher")
        for i in range(8):
            e.app(f"zqxlong{i}", f"Zqxlong{i} " + "\U0001F600" * 20000)
        r = e.run("search", "zqxlong")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        res = e.json_var("results")
        self.assertEqual(len(res), 7)
        self.assertTrue(all(len(x["name"]) == 256 for x in res))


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
        for bad in ([{"id": "$(touch M)", "name": "Zqxcache"}],
                    [{"id": "zqx\nbad", "name": "Zqxcache", "icon": "", "initial": "Z", "keywords": ""}],
                    [{"id": 5, "name": "Zqxcache", "icon": "", "initial": "Z", "keywords": ""}],
                    {"id": "x"}, "not a list"):
            with self.subTest(cache=bad):
                e.write(cache, json.dumps(bad).encode())
                os.utime(cache, (future, future))
                e.run("search", "zqxcache")
                self.assertEqual(e.json_var("results"), [])
                e.run("search", "zqxone")
                self.assertEqual([r["name"] for r in e.json_var("results")], ["Zqxone"])
        hostile = "zqx`touch M`$(touch M);x"
        e.write(cache, json.dumps([{"id": hostile, "name": "Zqxcache", "icon": "", "initial": "Z",
                                    "keywords": ""}]).encode())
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
                    self.assertEqual(e.var("lmsg"), NOT_FOUND)
        e.run("dock-toggle", "browser")
        self.assertEqual(e.read(e.dock), b"terminal\nbrowser\n")
        e.run("dock-toggle", "terminal")
        self.assertEqual(e.read(e.dock), b"browser\n")
        e.run("toggle-pin", "browser")          # a built-in name is a dock name only
        self.assertEqual(e.read(e.pins), pins)
        self.assertEqual(e.var("lmsg"), NOT_FOUND)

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


if __name__ == "__main__":
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "SWAYSOCK", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
        os.environ.pop(var, None)
    if not os.path.isfile(SCRIPT):
        sys.exit(f"no script at {SCRIPT}")
    unittest.main(verbosity=2)
