#!/usr/bin/python3 -I
"""Tests of the lock command and of the unit of the game mode (feature 0017 R-2, R-17, R-38).

    python3 -I build_files/tools/test_game_lock.py [unittest arguments]

The throwaway home, runtime folder and stand-ins are those of test_game_mode.py, with the same isolation: no program of
a real session can be found. Here `ink-lock` runs with the search path of the stand-ins, its `swaylock` one records when
it started and in which layouts the keyboards then were, moves to the background as the real one does, and keeps what it
inherited until the test unlocks. The copy of `ink-lock` that runs writes to a journal of the test's own. The game mode is the real `ink-game-mode run`, or something that misbehaves in its place.
"""
import configparser
import fcntl
import json
import os
import re
import shlex
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_game_mode as game  # noqa: E402

FILES = os.path.join(HERE, "..", "system_files")
INK_LOCK = os.path.abspath(os.path.join(FILES, "usr", "bin", "ink-lock"))
UNITS = os.path.join(FILES, "usr", "lib", "systemd", "user")
UNIT = "ink-game-mode.service"
OWN = [("us", ""), ("fr", ""), ("fr", "bepo")]

SWAYLOCK = r'''#!/usr/bin/python3 -I
import json, os, sys, time
ROOT = %r
started = time.monotonic()
with open(ROOT + "/state") as f:
    state = json.load(f)
held = []
with_proc = os.path.isdir("/proc/self/fd")
signals = {}
if with_proc:
    with open("/proc/self/status") as f:
        signals = {k: v.strip() for k, v in (line.split(":", 1) for line in f) if k in ("SigBlk", "SigIgn")}
for n in os.listdir("/proc/self/fd") if with_proc else ():
    try:
        if os.readlink("/proc/self/fd/" + n).endswith("/ink-game-mode.locked"):
            held.append(int(n))
    except OSError:
        pass
with open(ROOT + "/locks", "a") as f:
    f.write(json.dumps({"at": started, "argv": sys.argv[1:], "keyboards": state["keyboards"], "held": held,
                        "signals": signals}) + "\n")
# as `swaylock -f`: the caller gets its status once a child has taken over, and that child keeps the descriptors
if os.fork():
    os._exit(0)
os.setsid()
null = os.open("/dev/null", os.O_RDWR)
for n in (0, 1, 2):
    os.dup2(null, n)
end = time.monotonic() + 30
while not os.path.exists(ROOT + "/unlock") and time.monotonic() < end:
    time.sleep(0.02)
'''

# one screen for `ink-lock`, everything else as the window manager of test_game_mode.py
SWAYMSG = r'''#!/usr/bin/python3 -I
import json, os, sys
if "get_outputs" in sys.argv:
    if os.path.exists(%r):
        import time; time.sleep(30)
    print(json.dumps([{"name": n, "active": True} for n in %r])); sys.exit(0)
os.execv(%r, [%r, *sys.argv[1:]])
'''

# A disk that stopped answering. The kernel holds the reader of a file system whose server has taken the request and says
# nothing, and a kill does not end that wait. Run in a mount namespace of its own: DEAF is `lookup` or `read`, the request
# that the server takes and leaves; after LAST seconds the server ends, which frees whoever is held.
SILENT_DISK = r'''
import ctypes, os, struct, sys, time
WHERE, DEAF, LAST, READY = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
S_IFDIR, S_IFREG, SIZE = 0o40000, 0o100000, 100000
fuse = os.open("/dev/fuse", os.O_RDWR)
libc = ctypes.CDLL(None, use_errno=True)
options = f"fd={fuse},rootmode={S_IFDIR:o},user_id={os.getuid()},group_id={os.getgid()}"
if libc.mount(b"silent", WHERE.encode(), b"fuse", 0, options.encode()):
    sys.exit(f"mount: {os.strerror(ctypes.get_errno())}")
if os.fork():
    os.close(fuse)
    os.execv(sys.argv[5], sys.argv[5:])
null = os.open("/dev/null", os.O_RDWR)
for n in (0, 1, 2):
    os.dup2(null, n)
def attr(node):
    mode = S_IFDIR | 0o755 if node == 1 else S_IFREG | 0o644
    return struct.pack("<6Q3I7I", node, 0 if node == 1 else SIZE, 1, 0, 0, 0, 0, 0, 0, mode, 1, os.getuid(), os.getgid(), 0, 4096, 0)
end = time.monotonic() + LAST
os.set_blocking(fuse, False)
while time.monotonic() < end:
    try:
        ask = os.read(fuse, 1 << 20)
    except BlockingIOError:
        time.sleep(0.002)
        continue
    _, what, number, node = struct.unpack_from("<IIQQ", ask)
    error, answer = 0, b""
    if what == 26:                                  # init
        answer = struct.pack("<4I2H2I2HI7I", 7, 31, 1 << 16, 0, 16, 12, 1 << 16, 1, 0, 0, 0, *[0] * 7)
    elif what == 1 and DEAF != "lookup":
        answer = struct.pack("<4Q2I", 2, 0, 0, 0, 0, 0) + attr(2)
    elif what == 3:                                 # attributes
        answer = struct.pack("<Q2I", 0, 0, 0) + attr(node)
    elif what in (14, 27):                          # open
        answer = struct.pack("<Q2I", 1, 0, 0)
    elif what in (1, 15):                           # the look-up, or the reading, that is never answered
        open(READY, "a").write(DEAF)
        continue
    elif what in (2, 36, 42):                       # no answer is expected
        continue
    elif what not in (18, 25, 29):
        error = -38
    try:
        os.write(fuse, struct.pack("<IiQ", 16 + len(answer), error, number) + answer)
    except OSError:
        pass
'''


class Lock(game.Case):
    def setUp(self):
        super().setUp()
        manager = os.path.join(self.root, "window-manager")
        os.rename(os.path.join(self.bin, "swaymsg"), manager)
        self.screens = lambda *names: self.put(os.path.join(self.bin, "swaymsg"), SWAYMSG % (
            os.path.join(self.root, "stuck"), names, manager, manager), 0o755)
        self.screens("DP-1")
        self.before_lock = []       # what the lock command is started through
        self.lock_program = self.lock_copy()
        folder = os.open(self.root, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        self.journal_socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK)
        self.addCleanup(self.journal_socket.close)
        self.journal_socket.bind(f"/proc/self/fd/{folder}/journal.sock")
        self.put(os.path.join(self.bin, "swaylock"), SWAYLOCK % self.root, 0o755)
        self.picture = os.path.join(self.root, "wall.png")
        self.put(self.picture, "")
        self.put(os.path.join(self.home, ".config/sway/config"), f"output * bg {self.picture} fill\n")

    # helpers

    def lock_copy(self, **changes):
        text = self.read(INK_LOCK)
        # relative to its working folder: the path of a throwaway folder can be too long for a socket
        for old, new in {'"/run/systemd/journal/socket"': '"journal.sock"', **changes}.items():
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        path = os.path.join(self.root, "ink-lock")
        self.put(path, text, 0o755)
        return path

    def said(self):
        """The lines sent to the journal since the last call."""
        out = []
        while True:
            try:
                fields = dict(line.split("=", 1) for line in self.journal_socket.recv(65536).decode().splitlines())
            except BlockingIOError:
                return out
            self.assertEqual(fields["SYSLOG_IDENTIFIER"], "ink-lock")
            out.append(fields["MESSAGE"])

    def locks(self):
        try:
            return [json.loads(line) for line in self.read(os.path.join(self.root, "locks")).splitlines()]
        except FileNotFoundError:
            return []

    def lock(self, env=None):
        """Run ink-lock; returns what the lock program saw, with `after`, the seconds since the request."""
        before, count = time.monotonic(), len(self.locks())
        done = subprocess.run([*self.before_lock, self.lock_program], env={**self.env, **(env or {})}, cwd=self.root, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        seen = self.locks()[count:]
        self.assertEqual(len(seen), 1, "the lock program started once")
        return {**seen[0], "after": seen[0]["at"] - before}

    def assert_locks(self, env=None):
        seen = self.lock(env)
        self.assertLess(seen["after"], 1.0)
        self.assertEqual(seen["argv"], ["-f", "--show-keyboard-layout", "-i", f"DP-1:{self.picture}", "-s", "fill"])
        return seen

    def unlock(self):
        self.put(os.path.join(self.root, "unlock"), "")
        self.wait(self.free, "the lock is over")
        os.unlink(os.path.join(self.root, "unlock"))

    def free(self):
        with open(os.path.join(self.rt, game.LOCKED), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False

    def wait(self, what, say, span=10):
        end = time.monotonic() + span
        while not what():
            self.assertLess(time.monotonic(), end, say)
            time.sleep(0.02)

    def english(self):
        return set(self.active().values()) == {("us", "")}

    def own(self):
        return [self.layouts_of(k) for k in self.keyboards()] == [("fr", "bepo"), ("fr", "")]

    @staticmethod
    def layouts_of(k):
        variants = k["variant"].split(",")
        return k["layout"].split(",")[k["index"]], variants[k["index"]] if k["index"] < len(variants) else ""

    def in_a_game(self):
        """The real program, with a game focused and two keyboards of the person's in English (US)."""
        self.change(keyboards=[game.keyboard("1:1:one", index=2), game.keyboard("2:2:two", index=1)])
        self.choose()
        with open(os.path.join(self.root, "journal"), "a") as journal:
            p = subprocess.Popen([self.script, "run"], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL,
                                 stdout=journal, stderr=journal)
        self.procs.append(p)
        self.wait(lambda: os.path.exists(os.path.join(self.rt, game.SOCK)), "the program listens")
        self.focus(game.GAME)
        self.wait(self.english, "in a game")
        return p

    def serve(self, answer):
        """A game mode that is not the program: `answer(connection)` for each request."""
        path = os.path.join(self.rt, game.SOCK)
        folder = os.open(self.rt, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        server = socket.socket(socket.AF_UNIX)
        server.bind(f"/proc/self/fd/{folder}/{game.SOCK}")
        server.listen(4)
        self.addCleanup(server.close)

        def follow():
            try:
                while True:
                    connection, _ = server.accept()
                    with connection:
                        answer(connection)
            except OSError:
                pass
        threading.Thread(target=follow, daemon=True).start()

    def remove_socket(self):
        try:
            os.unlink(os.path.join(self.rt, game.SOCK))
        except FileNotFoundError:
            pass

    def assert_back(self, seen, *others):
        """The keyboards have their own layouts when the lock program starts, or, on a machine too busy for the game mode to
        answer in time, soon after it, and the journal has the line. `others`: the start of other lines expected."""
        lines = [line for line in self.said() if not line.removeprefix("ink-lock: ").startswith(others)]
        before = [self.layouts_of(k) for k in seen["keyboards"]] == [("fr", "bepo"), ("fr", "")]
        if lines or not before:
            self.assertEqual(len(lines), 1, lines)
            self.assertIn("did not answer in time", lines[0])
        self.wait(self.own, "the layouts are back")

    # R-17

    def test_layouts_back_before_the_lock_and_lock_never_held(self):
        program = self.in_a_game()
        self.assert_back(self.assert_locks())
        # behind the lock screen, the game keeps the focus of the window manager and nothing takes the keyboards again
        self.focus(game.GAME)
        self.edit("2:2:two", index=1)
        time.sleep(0.5)
        self.assertTrue(self.own())
        self.unlock()
        self.wait(self.english, "in the game again")
        # a program that is stuck does not hold the screen open, and gives the layouts back when it goes on
        program.send_signal(signal.SIGSTOP)
        try:
            seen = self.assert_locks()
            self.assertEqual({self.layouts_of(k) for k in seen["keyboards"]}, {("us", "")})
            said = self.said()
            self.assertEqual(len(said), 1, said)
            self.assertIn("did not answer in time", said[0])
        finally:
            program.send_signal(signal.SIGCONT)
        self.wait(self.own, "the request that waited is carried out")
        time.sleep(0.3)
        self.assertTrue(self.own())

    def test_lock_program_keeps_the_mark_in_the_background(self):
        seen = self.assert_locks()
        self.assertEqual(len(seen["held"]), 1)
        self.assertGreater(seen["held"][0], 2)
        self.assertFalse(self.free(), "ink-lock has ended, the lock program holds the mark")
        self.unlock()

    def test_second_lock_while_locked(self):
        self.assertEqual(len(self.assert_locks()["held"]), 1)
        self.assertEqual(len(self.assert_locks()["held"]), 1)

    def test_game_mode_off(self):
        seen = self.assert_locks()
        self.assertEqual(self.commands(), [])
        self.assertLess(seen["after"], 0.5)
        self.assertEqual(self.said(), [])

    def test_window_manager_that_does_not_answer(self):
        """Nothing that the lock asks for may hold it, together or apart; what is not known is the plain colour."""
        self.put(os.path.join(self.root, "stuck"), "")
        seen = self.lock()
        self.assertLess(seen["after"], 1.0)
        self.assertEqual((seen["argv"], self.said()), (["-f", "--show-keyboard-layout"], []))
        self.serve(lambda c: time.sleep(3))
        seen = self.lock()
        self.assertLess(seen["after"], 1.0)
        self.assertEqual((seen["argv"], len(self.said())), (["-f", "--show-keyboard-layout"], 1))
        # a configuration that cannot be read to its end, as one on a disk that does not answer
        config = os.path.join(self.home, ".config/sway/config")
        os.unlink(config)
        os.mkfifo(config)
        self.assertLess(self.lock()["after"], 1.0)

    PLAIN = ["-f", "--show-keyboard-layout"]

    def test_disk_that_does_not_answer(self):
        """An image, or the configuration, on a disk whose reader cannot be ended, not even by a kill. The lock starts,
        and the lock program is given no file of that disk."""
        disk, ready = os.path.join(self.root, "disk"), os.path.join(self.root, "asked")
        os.mkdir(disk)
        self.screens("DP-1", "DP-2")
        config, more = (os.path.join(self.home, ".config", p) for p in ("sway/config", "ink/sway.d/x.conf"))
        os.makedirs(os.path.dirname(more))
        good = ["-i", f"DP-1:{self.picture}", "-s", "fill"]
        for deaf in ("lookup", "read"):
            self.before_lock = ["/usr/bin/unshare", "--user", "--map-current-user", "--keep-caps", "--mount",
                                "/usr/bin/python3", "-I", "-c", SILENT_DISK, disk, deaf, "6", ready]
            for name, there, wanted in (("an image", f"output DP-1 bg {self.picture} fill\noutput DP-2 bg {disk}/a.png fill\n",
                                         [] if deaf == "lookup" else good),
                                        ("the configuration", None, [])):
                with self.subTest(name, deaf=deaf):
                    if there:
                        self.put(config, there)
                    else:
                        self.put(config, f"output * bg {self.picture} fill\n")
                        os.symlink(f"{disk}/x.conf", more)
                    seen = self.lock()
                    self.assertTrue(os.path.exists(ready), "nobody asked the disk for anything: the case shows nothing")
                    self.assertEqual(seen["argv"], [*self.PLAIN, *wanted])
                    self.assertLess(seen["after"], 1.0)
                    os.unlink(ready)
                    os.path.lexists(more) and os.unlink(more)

    def test_every_step_that_fails_still_locks(self):
        """Whatever fails before the lock program starts, with whatever exception, ends in the plain colour at worst."""
        steps = {"started": 1, "look_up": 1, "layouts_back": 1, "pictures_in_time": 1, "leave_behind": 1, "options": 1,
                 "runtime_folder": 1, "mark_locked": 1, "ask_release": 1, "wallpapers": 1, "outputs": 1, "readable": 1,
                 "signals_back": 1, "readable_in_time": 1}
        text = self.read(INK_LOCK)
        for step in steps:
            for error in ("OSError(5, 'x')", "MemoryError()", "KeyboardInterrupt()", "SystemExit(3)", "UnicodeError()"):
                with self.subTest(step, error=error):
                    head = re.search(rf"^def {step}\(.*\):\n", text, re.M)[0]
                    self.lock_program = self.lock_copy(**{head: f"{head}    raise {error}\n"})
                    seen = self.lock()
                    self.assertEqual(seen["argv"][:2], self.PLAIN)
                    self.assertLess(seen["after"], 1.0)

    def test_unexpected_failure_before_the_lock_is_said(self):
        text = self.read(INK_LOCK)
        for step in ("layouts_back", "runtime_folder", "mark_locked", "ask_release"):
            with self.subTest(step):
                head = re.search(rf"^def {step}\(.*\):\n", text, re.M)[0]
                self.lock_program = self.lock_copy(**{head: f"{head}    raise ValueError('x')\n"})
                self.assert_locks()
                said = self.said()
                self.assertEqual(len(said), 1, said)
                self.assertIn("the game mode could not be asked", said[0])

    def test_many_open_descriptors(self):
        """More than `select` takes: the answers of both processes are waited for all the same."""
        self.before_lock = ["/usr/bin/python3", "-I", "-c", """if True:
            import os, resource, sys
            resource.setrlimit(resource.RLIMIT_NOFILE, (4096, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
            for n in range(3, 1200):
                os.dup2(0, n)
            os.execv(sys.argv[1], sys.argv[1:])"""]
        answered = []
        self.serve(lambda c: (c.recv(64), time.sleep(0.2), c.send(b"released\n"), answered.append(time.monotonic())))
        seen = self.assert_locks()
        self.assertEqual(self.said(), [])
        self.assertLess(answered[0], seen["at"])

    def test_signal_during_the_wait(self):
        """R-17: a signal that ends a program does not end this one; the lock program receives its signals."""
        plain = self.lock()["signals"]
        self.assertEqual(int(plain["SigBlk"], 16), 0)
        ends = (signal.SIGTERM, signal.SIGHUP, signal.SIGALRM, signal.SIGUSR1, signal.SIGUSR2, signal.SIGINT, signal.SIGQUIT,
                signal.SIGTSTP, signal.SIGPROF, signal.SIGRTMIN)
        sent = []

        def answer(connection):
            pid = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
            for number in sent:
                os.kill(pid, number)
            try:
                connection.recv(64)
                connection.send(b"released\n")
            except OSError:
                pass
        self.serve(answer)
        for numbers in (*((n,) for n in ends), ends):
            with self.subTest(numbers):
                sent[:] = numbers
                self.assertEqual(self.assert_locks()["signals"], plain)
        # between the moment when they are let through and the start of the lock program
        sent.clear()
        start = "    os.execvp(args[0], args)\n"
        self.lock_program = self.lock_copy(**{start: f"    for n in {[int(n) for n in ends]}:\n        os.kill(os.getpid(), n)\n{start}"})
        self.assertEqual(self.assert_locks()["signals"], plain)

    def test_signals_of_the_programs_that_are_started(self):
        """What the caller had blocked or ignored stays so, for the lock program and for the window manager's client."""
        client, seen = os.path.join(self.bin, "swaymsg"), os.path.join(self.root, "client-signals")
        os.rename(client, client + "-1")
        self.put(client, f"#!/bin/sh\n/usr/bin/grep SigBlk /proc/self/status >{seen}\nexec {client}-1 \"$@\"\n", 0o755)
        blocked, ignored = (1 << signal.SIGUSR2 - 1, 1 << signal.SIGHUP - 1)
        for change, mask in ("", 0), ("signal.pthread_sigmask(0, {signal.SIGUSR2}); signal.signal(signal.SIGHUP, signal.SIG_IGN)", blocked):
            with self.subTest(change):
                self.before_lock = ["/usr/bin/python3", "-I", "-c", f"import os, signal, sys\n{change}\nos.execv(sys.argv[1], sys.argv[1:])"]
                signals = self.assert_locks()["signals"]
                self.assertEqual(int(signals["SigBlk"], 16), mask)
                self.assertEqual(bool(int(signals["SigIgn"], 16) & ignored), bool(change))
                self.assertEqual(int(self.read(seen).split()[1], 16), mask)

    def test_without_proc(self):
        """The game mode cannot be reached: nothing says that it has ended."""
        self.in_a_game()
        self.before_lock = ["/usr/bin/unshare", "--user", "--map-current-user", "--keep-caps", "--mount",
                            "/usr/bin/bash", "-c", '/usr/bin/mount -t tmpfs none /proc && exec "$@"', "_"]
        self.assert_locks()
        said = self.said()
        self.assertEqual(len(said), 1, said)
        self.assertIn("the game mode could not be asked", said[0])

    def test_no_process_can_be_created(self):
        self.lock_program = self.lock_copy(**{"    pid = os.fork()\n": "    raise BlockingIOError(11, 'no process')\n"})
        self.assertEqual(self.lock()["argv"], self.PLAIN)

    def test_lock_program_that_does_not_start_with_these_words(self):
        """The first start is refused: a name with a NUL or half a character, words that are too long."""
        for word in ("a\\0b", "\\ud800", "x' * (1 << 22) + 'x"):
            with self.subTest(word[:12]):
                self.lock_program = self.lock_copy(**{"chosen = attempt(lambda: options(found), [])": f"chosen = ['{word}']"})
                self.assertEqual(self.lock()["argv"], self.PLAIN)
        # not there at all: said, and the status tells the caller
        self.lock_program = self.lock_copy()
        os.unlink(os.path.join(self.bin, "swaylock"))
        done = subprocess.run([self.lock_program], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL, timeout=20)
        self.assertEqual(done.returncode, 1)
        self.assertIn("the screen is not locked", self.said()[-1])

    def test_answer_of_the_look_up_is_data(self):
        """What the other process sends is held to a screen's name and an absolute path."""
        good = f"b'DP-1\\0{self.picture}'"
        for sent in ("b''", "b'x' * 9000", "b'DP-1'", "b'\\0/x'", "b'DP-1\\0x'", "b'-i\\0/x'", "b'DP-1\\0/a\\nb'", "b'DP 1\\0/x'",
                     "b'DP-1:\\0/x'", "b'\\xff\\0/x'"):
            with self.subTest(sent):
                self.lock_program = self.lock_copy(**{"            for name, path in pictures():\n":
                    f"            its.send({sent}); its.send({good}); its.send({good})\n            for name, path in ():\n"})
                # an empty message is the end of the answer
                self.assertEqual(self.lock()["argv"], [*self.PLAIN] if sent == "b''" else
                                 [*self.PLAIN, "-i", f"DP-1:{self.picture}", "-s", "fill"])
        many = "            for n in range(200):\n                its.send(b'D%d\\0/x' % n)\n            for name, path in ():\n"
        self.lock_program = self.lock_copy(**{"            for name, path in pictures():\n": many})
        self.assertEqual(self.lock()["argv"].count("-i"), 32)

    def test_images_that_are_not_given(self):
        config = os.path.join(self.home, ".config/sway/config")
        big, pipe, folder = (os.path.join(self.root, n) for n in ("big.png", "pipe.png", "folder.png"))
        with open(big, "wb") as f:
            f.truncate((64 << 20) + 1)
        os.mkfifo(pipe)
        os.mkdir(folder)
        for path in (big, pipe, folder, os.path.join(self.root, "none.png")):
            with self.subTest(path):
                self.put(config, f"output * bg {path} fill\n")
                seen = self.lock()
                self.assertEqual(seen["argv"], self.PLAIN)
                self.assertLess(seen["after"], 1.0)
        # the lock program expands a path as a shell does: what it would read otherwise is quoted
        self.put(config, b"output * bg \"$HOME/x $(touch bad) `a`;*.png\" fill\n".replace(b"$HOME", self.root.encode()).decode())
        name = os.path.join(self.root, "x $(touch bad) `a`;*.png")
        self.put(name, "")
        word = self.lock()["argv"][3].partition(":")[2]
        self.assertEqual(shlex.split(word), [name])
        self.assertEqual(re.sub(r"\\.", "", word), re.sub(r"[^\w/.-]", "", name))

    def test_nothing_is_left_running(self):
        """The process that looks up, and the window manager's client that it waits for, end with the lock's start."""
        self.put(os.path.join(self.bin, "swaymsg"), f"#!/bin/sh\necho $$ $PPID >{self.root}/pids\nexec /usr/bin/sleep 30\n", 0o755)
        self.lock()
        pids = self.read(os.path.join(self.root, "pids")).split()
        self.assertEqual(len(pids), 2)

        def ended():
            for pid in pids:
                try:
                    if self.read(f"/proc/{pid}/stat").rpartition(")")[2].split()[0] != "Z":
                        return False
                except OSError:
                    pass
            return True
        self.wait(ended, "they end", 2)

    def test_slow_start_is_counted(self):
        """The second runs from the request, not from the first line of the program, which a busy machine starts late."""
        self.lock_program = self.lock_copy(**{"\nPLAIN = ": "\ntime.sleep(0.45)\nPLAIN = "})
        self.put(os.path.join(self.root, "stuck"), "")
        self.serve(lambda c: time.sleep(3))
        self.assertLess(self.lock()["after"], 1.0)

    def test_start_that_took_the_whole_second(self):
        """Nothing is left: the lock starts at once, and the layouts are asked for all the same, without waiting."""
        asked = []
        self.serve(lambda c: (asked.append(c.recv(64)), time.sleep(3)))
        self.before_lock = ["/usr/bin/bash", "-c", '/usr/bin/sleep 2; exec "$1"', "_"]
        seen = self.lock()
        self.assertLess(seen["after"], 2.4)
        self.assertEqual(seen["argv"], self.PLAIN)
        self.assertEqual(asked, [b"release\n"])
        self.assertEqual(len(self.said()), 1)

    def test_process_that_was_another_program(self):
        """`exec ink-lock` in a shell that has been there for a while: the request is the exec, not the start of the shell."""
        self.before_lock = ["/usr/bin/bash", "-c", '/usr/bin/sleep 5.5; exec "$1"', "_"]
        seen = self.lock()
        self.assertIn(f"DP-1:{self.picture}", seen["argv"])
        self.assertLess(seen["after"], 6.5)

    def test_screens_that_are_no_screens(self):
        for answer in ('{"name": 3}', '[3, null, {"active": true}]', "[" * 5000, '"x"', "", '[{"name": "DP-1", "active": true, "make": 3}]'):
            with self.subTest(answer[:40]):
                self.put(os.path.join(self.bin, "swaymsg"), f"#!/bin/sh\nprintf '%s' '{answer}'\n", 0o755)
                self.assertEqual(self.lock()["argv"][:2], ["-f", "--show-keyboard-layout"])

    def test_layout_shown_while_typing(self):
        """swaylock's hide-keyboard-layout wins over the option to show it: no configuration of the image may have it."""
        with open(os.path.join(FILES, "etc/skel/.config/swaylock/config"), encoding="utf-8") as f:
            keys = [line.partition("=")[0].strip() for line in f]
        self.assertNotIn("hide-keyboard-layout", keys)
        found = [os.path.join(d, n) for d, _, names in os.walk(FILES) for n in names
                 if "swaylock" in os.path.join(d, n) and not os.path.join(d, n).endswith("etc/skel/.config/swaylock/config")]
        self.assertEqual(found, [], "another configuration of swaylock in the image: look at it here too")
        with open(os.path.join(FILES, "etc/skel/.config/eww/scripts/power"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"lock\) eww close quick >/dev/null 2>&1 & exec ink-lock ;;")

    def test_journal_that_does_not_read(self):
        self.serve(lambda c: (c.recv(64), c.send(b"failed\n")))
        folder = os.open(self.root, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        sent = 1
        while sent:         # until its queue is full, not only what one sender may have in flight
            sent = 0
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK) as s:
                try:
                    while True:
                        s.sendto(b"x", f"/proc/self/fd/{folder}/journal.sock")
                        sent += 1
                except BlockingIOError:
                    pass
        self.assert_locks()

    def test_dry_run_asks_and_marks_nothing(self):
        asked = []
        self.serve(lambda c: asked.append(c.recv(64)))
        done = subprocess.run([self.lock_program], env={**self.env, "INK_LOCK_DRY": "1"}, cwd=self.root, capture_output=True,
                              text=True, timeout=20)
        self.assertEqual(done.stdout, f"swaylock -f --show-keyboard-layout -i DP-1:{self.picture} -s fill\n")
        self.assertEqual((asked, self.locks()), ([], []))
        self.assertFalse(os.path.exists(os.path.join(self.rt, game.LOCKED)))

    def test_answers_that_are_wrong_or_late(self):
        def silent(c):
            c.recv(64)
            time.sleep(3)

        def trickle(c):
            c.recv(64)
            for _ in range(20):
                c.send(b"r")
                time.sleep(0.2)

        self.assertEqual(self.said(), [])
        for name, answer in {"never answers": silent, "one byte at a time": trickle,
                             "closes at once": lambda c: None, "garbage": lambda c: c.send(os.urandom(4096)),
                             "failed": lambda c: (c.recv(64), c.send(b"failed\n"))}.items():
            with self.subTest(name):
                self.serve(answer)
                try:
                    self.assertEqual(len(self.assert_locks()["held"]), 1)
                    said = self.said()
                    self.assertEqual(len(said), 1, said)
                    self.assertIn("could not give" if name == "failed" else "did not answer in time", said[0])
                finally:
                    self.remove_socket()

    def test_answer_waited_for(self):
        def slow(c):
            c.recv(64)
            time.sleep(0.3)
            self.put(os.path.join(self.root, "answered"), str(time.monotonic()))
            c.send(b"released\n")
        self.serve(slow)
        seen = self.assert_locks()
        self.assertGreater(seen["at"], float(self.read(os.path.join(self.root, "answered"))))

    def test_socket_never_accepted(self):
        """A full queue of connections: nobody accepts any more."""
        folder = os.open(self.rt, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(f"/proc/self/fd/{folder}/{game.SOCK}")
            server.listen(0)
            waiting = []
            for _ in range(3):
                s = socket.socket(socket.AF_UNIX)
                s.setblocking(False)
                s.connect_ex(f"/proc/self/fd/{folder}/{game.SOCK}")
                waiting.append(s)
                self.assert_locks()
            for s in waiting:
                s.close()

    def test_socket_path_that_is_no_socket(self):
        path = os.path.join(self.rt, game.SOCK)
        dead = os.open(self.rt, os.O_RDONLY)
        self.addCleanup(os.close, dead)

        def left_by_a_killed_program():
            with socket.socket(socket.AF_UNIX) as s:
                s.bind(f"/proc/self/fd/{dead}/{game.SOCK}")

        for name, make, remove in (("a file", lambda: self.put(path, "x"), os.unlink),
                                   ("a folder", lambda: os.mkdir(path), os.rmdir),
                                   ("a pipe", lambda: os.mkfifo(path), os.unlink),
                                   ("nobody listens", left_by_a_killed_program, os.unlink)):
            with self.subTest(name):
                make()
                try:
                    self.assert_locks()
                finally:
                    remove(path)

    def test_mark_that_cannot_be_taken(self):
        path = os.path.join(self.rt, game.LOCKED)
        elsewhere = os.path.join(self.root, "elsewhere")

        def shared_file():
            self.put(path, "", 0o666)

        for name, make, remove in (("a folder", lambda: os.mkdir(path), os.rmdir),
                                   ("a pipe", lambda: os.mkfifo(path), os.unlink),
                                   ("a link", lambda: os.symlink(elsewhere, path), os.unlink),
                                   ("a file that others write", shared_file, os.unlink)):
            with self.subTest(name):
                make()
                asked = []
                self.serve(lambda c: (asked.append(c.recv(64)), c.send(b"released\n")))
                try:
                    self.assertEqual(self.assert_locks()["held"], [])
                    self.assertEqual(asked, [b"release-until-closed\n"])    # the layouts are asked for all the same
                    said = self.said()
                    self.assertEqual(len(said), 1, said)
                    self.assertIn("the mark of the lock could not be taken", said[0])
                    self.assertFalse(os.path.exists(elsewhere))
                finally:
                    self.remove_socket()
                    remove(path)

    def test_mark_held_by_another_for_ever(self):
        asked = []
        self.serve(lambda c: (asked.append(c.recv(64)), c.send(b"released\n")))
        with open(os.path.join(self.rt, game.LOCKED), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assert_locks()
        self.assertEqual(asked, [b"release-until-closed\n"])

    def test_no_mark_and_the_real_program(self):
        """The keyboards are not taken again behind the lock, and are once it is over."""
        path = os.path.join(self.rt, game.LOCKED)
        self.in_a_game()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        os.mkdir(path)
        for _ in range(2):
            for _ in range(2):          # the second command comes while the screen is locked
                self.assert_back(self.assert_locks(), "the mark of the lock could not be taken")
            self.focus(game.GAME)
            self.edit("2:2:two", index=1)
            time.sleep(2.5)             # longer than a client that says nothing is kept
            self.assertTrue(self.own())
            self.put(os.path.join(self.root, "unlock"), "")
            self.wait(self.english, "in the game again")
            os.unlink(os.path.join(self.root, "unlock"))
        # the mark can be taken again while such a lock lasts
        self.assert_back(self.assert_locks(), "the mark of the lock could not be taken")
        os.rmdir(path)
        seen = self.assert_locks()
        self.assertEqual(len(seen["held"]), 1)
        self.assert_back(seen)
        time.sleep(0.5)
        self.assertTrue(self.own())
        self.unlock()
        self.wait(self.english, "in the game again")

    def test_program_killed_before_the_lock(self):
        """Nobody listens, and the record says that the keyboards are still in English (US)."""
        p = self.in_a_game()
        p.kill()
        p.wait()
        self.assert_locks()
        said = self.said()
        self.assertEqual(len(said), 1, said)
        self.assertIn("the game mode has ended without giving the keyboards", said[0])
        self.assertEqual(self.tool("restore").returncode, 0)
        self.assert_locks()
        self.assertEqual(self.said(), [])
        record = os.path.join(self.rt, game.RECORD)
        for text in ("", "[" * 5000, "[]", '{"parts": {"keyboards": 3}}', '{"parts": {"power profile": {}}}'):
            self.put(record, text)
            self.assert_locks()
            self.assertEqual(self.said(), [], text[:20])
        os.unlink(record)
        os.mkfifo(record)
        self.assert_locks()

    def test_broken_runtime_folder(self):
        asked = []
        self.serve(lambda c: asked.append(c.recv(64)))
        link = os.path.join(self.root, "link")
        os.symlink(self.rt, link)
        for name, value in {"unset": None, "empty": "", "relative": "rt", "absent": self.rt + "-none", "a link": link,
                            "a file": self.picture, "a last part of dots": self.rt + "/."}.items():
            with self.subTest(name):
                env = dict(self.env)
                env.pop("XDG_RUNTIME_DIR")
                if value is not None:
                    env["XDG_RUNTIME_DIR"] = value
                self.env, kept = env, self.env
                try:
                    self.assertEqual(self.assert_locks()["held"], [])
                finally:
                    self.env = kept
        for mode in (0o777, 0o770, 0o720, 0o702):
            with self.subTest("others may write to it", mode=oct(mode)):
                os.chmod(self.rt, mode)
                self.assertEqual(self.assert_locks()["held"], [])
                os.chmod(self.rt, 0o700)
        with self.subTest("of another user"):       # a copy that takes itself for another one stands for it
            self.lock_program = self.lock_copy(**{"st.st_uid == os.getuid()": "st.st_uid == os.getuid() + 1"})
            self.assertEqual(self.assert_locks()["held"], [])
        self.assertEqual(asked, [])


class Unit(game.Case):
    """R-2 and R-38: what the image ships to start the program with the session and after a kill. No service manager
    runs here: the file is read, and a kill is followed by hand in the order it declares."""

    def unit(self):
        parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
        parser.optionxform = str
        with open(os.path.join(UNITS, UNIT), encoding="utf-8") as f:
            parser.read_file(f)
        return parser

    def test_choice_holds_after_a_restart(self):
        unit = self.unit()
        link = os.path.join(UNITS, "sway-session.target.wants", UNIT)
        self.assertEqual(os.readlink(link), f"../{UNIT}")
        # the file that `on` writes is the one that lets the unit start
        self.env["PATH"] = self.bin
        self.put(os.path.join(self.bin, "systemctl"), "#!/usr/bin/python3 -I\n", 0o755)
        self.assertEqual(self.tool("on").returncode, 0)
        condition = unit["Unit"]["ConditionPathExists"].replace("%h", self.home)
        self.assertTrue(os.path.exists(condition))
        self.assertEqual(self.tool("off").returncode, 0)
        self.assertFalse(os.path.exists(condition))
        self.assertEqual(unit["Unit"]["PartOf"], "sway-session.target")
        self.assertEqual(unit["Unit"]["After"], "sway-session.target")

    def test_back_within_ten_seconds_of_a_kill(self):
        unit = self.unit()
        service = unit["Service"]
        self.assertEqual(unit["Unit"]["StartLimitIntervalSec"], "0")
        self.assertEqual(service["Restart"], "always")
        self.assertEqual(int(service["RestartSec"]), 2)
        # but not once the program says that no window manager is left (test_game_mode.py,
        # test_end_without_a_window_manager), and that end is no failure of the unit
        self.assertIn("\nGONE = 69 ", self.read(self.script))
        self.assertEqual((service["SuccessExitStatus"], service["RestartPreventExitStatus"]), ("69", "69"))
        # the delay is the same, or bounded, however many starts the session has seen: what is left of the ten seconds is
        # for the program that puts back (2 s) and the one that holds again (6 s, seen below)
        longest = max(int(service[key]) for key in ("RestartSec", "RestartMaxDelaySec") if key in service)
        self.assertLessEqual(longest + 2 + 6, 10)
        start, after = (service[key].split() for key in ("ExecStart", "ExecStopPost"))
        self.assertEqual((start, after), (["/usr/bin/ink-game-mode", "run"], ["/usr/bin/ink-game-mode", "restore"]))
        self.change(keyboards=[game.keyboard("1:1:one", index=2)])
        self.choose()
        self.focus(game.GAME)
        p = subprocess.Popen([self.script, start[1]], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL)
        self.procs.append(p)
        end = time.monotonic() + 10
        while self.active() != {"1:1:one": ("us", "")}:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        p.kill()
        p.wait()
        killed = time.monotonic()
        self.assertEqual(self.tool(after[1]).returncode, 0)
        self.assertEqual(self.active(), {"1:1:one": ("fr", "bepo")})
        self.assertLess(time.monotonic() - killed, 10)
        self.procs.append(subprocess.Popen([self.script, start[1]], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL))
        self.until(lambda: self.active() == {"1:1:one": ("us", "")}, 6, own=True)


if __name__ == "__main__":
    unittest.main()
