#!/usr/bin/env bash
# An application started from the dock outlives the command that started it (feature 0009 R-57, plan 0009 T-24), in a
# running session: the session's own dock, drawn by the session's widget program, is clicked with a virtual pointer, so
# that the command, its time limit and the process the widget program stops at that limit are the real ones.
#
#   try-dock-start.sh
#
#   item 1   the dock's four built-in applications (browser, terminal, files, settings) and one added from a desktop entry
#            are each clicked, and each starts once; 12 seconds after it was seen (the widget's limit is 10 seconds) every
#            one still runs
#   item 2   the session's recovery (`panic`, which stops the widget program and its scripts and shows the layout again)
#            is run: every one of them still runs, beside a new widget program
#
# The terminal is the real one when alacritty is installed. The other programs (all four when it is not) are stand-ins
# first on the search path of the widget program, each of which writes its process number and then sleeps: what is judged
# is the process that `launch` starts, not what it draws.
#
# Where it may run: as try-launcher.sh (its header says how to prepare the headless session): a session with no eww
# daemon running, whose HOME is not the account's home, its watchers stopped; and with an upright output, where the dock
# is shown:
#   headless.sh sh swaymsg output HEADLESS-1 transform 90
# It replaces the session's list ~/.config/ink/dock while it runs and puts it back, and adds one desktop entry
# (qxdock-entry), which it removes; it stops the applications it started (by number) and the widget program.
# Exit status 0 when both items passed, 1 otherwise, 2 when it cannot run.
set -euo pipefail

cannot() { echo "try-dock-start: $*" >&2; exit 2; }
[[ -n ${WAYLAND_DISPLAY:-} && -n ${XDG_RUNTIME_DIR:-} ]] || cannot "no Wayland session"
[[ -n ${SWAYSOCK:-} ]] || cannot "no window manager socket (SWAYSOCK is not set)"
for t in eww swaymsg ss jq python3 getent gtk-launch; do command -v "$t" >/dev/null || cannot "$t not found"; done
daemons() { ss -xlpH 2>/dev/null | grep 'eww-server_' | grep -o 'pid=[0-9]*' | sort -u | tr '\n' ' ' || true; }
[[ -z $(daemons) ]] || cannot "an eww daemon already runs here; this test never starts a second one"
account_home=$(getent passwd "$(id -u)" | cut -d: -f6)
[[ $HOME == /* && -d $HOME && $(readlink -f "$HOME") != "$(readlink -f "${account_home:-/nonexistent}")" ]] \
    || cannot "HOME is the account's own home, or no folder: run this in a session with a throwaway home"
CFG=$HOME/.config/eww
LIST=$HOME/.config/ink/dock
ENTRY=$HOME/.local/share/applications/qxdock-entry.desktop
[[ -f $CFG/eww.yuck && -x $CFG/scripts/launch && -x $CFG/scripts/panic ]] || cannot "no session configuration in $CFG"

W=${TRY_LAUNCHER_WAIT:-45}
AFTER=12     # seconds an application is watched after it was seen: the widget's limit is 10
until_() { local end=$((SECONDS + $1)); shift; while :; do "$@" && return 0; ((SECONDS >= end)) && return 1; sleep 0.1; done; }

dir=$(mktemp -d "${TMPDIR:-/tmp}/try-dock-start.XXXXXX")
mkdir "$dir/bin" "$dir/pid"
pids=()
cleanup() {
    set +e
    for p in "${pids[@]}"; do kill "$p" 2>/dev/null; done
    timeout 5 eww kill >/dev/null 2>&1
    rm -f -- "$LIST" "$ENTRY"
    [[ -e $dir/dock ]] && mv -- "$dir/dock" "$LIST"
    rm -rf -- "$dir"
}
trap cleanup EXIT

apps=(browser terminal files settings qxdock-entry)
declare -A program=([browser]=firefox [terminal]=alacritty [files]=thunar [settings]=gnome-control-center
                    [qxdock-entry]=qxdock-program)
for a in "${apps[@]}"; do
    p=${program[$a]}
    # each start adds a line: its process number (the stand-in keeps it: exec)
    if real=$(command -v "$p") && [[ $a == terminal ]]; then
        printf '#!/bin/sh\necho $$ >>"%s/pid/%s"\nexec "%s" "$@"\n' "$dir" "$a" "$real" >"$dir/bin/$p"
        echo "the $a: $real"
    else
        printf '#!/bin/sh\necho $$ >>"%s/pid/%s"\nexec sleep 300\n' "$dir" "$a" >"$dir/bin/$p"
        echo "the $a: a stand-in for $p"
    fi
    chmod 0755 "$dir/bin/$p"
done

mkdir -p "$(dirname "$LIST")" "$(dirname "$ENTRY")"
printf '[Desktop Entry]\nType=Application\nName=Qxdock Entry\nExec=%s\n' "$dir/bin/qxdock-program" >"$ENTRY"
if [[ -e $LIST ]]; then mv -- "$LIST" "$dir/dock"; fi
printf '%s\n' "${apps[@]}" >"$LIST"

PATH="$dir/bin:$PATH" eww daemon >/dev/null 2>&1
pinged() { eww ping >/dev/null 2>&1; }
until_ "$W" pinged || cannot "the eww daemon did not answer"
"$CFG/scripts/screens" apply >/dev/null 2>&1 || cannot "the session's screens script failed"
"$CFG/scripts/apps" dock-sync >/dev/null 2>&1 || cannot "apps dock-sync failed"
listed() { [[ $(eww get dock_apps 2>/dev/null | jq -r 'map(.name) | join("|")') == "Firefox|Terminal|Files|Settings|Qxdock Entry" ]]; }
until_ "$W" listed || cannot "the dock does not list ${apps[*]}: $(eww get dock_apps 2>/dev/null | head -c 300)"

# dock_place: "X Y WIDTH LAYOUT_WIDTH LAYOUT_HEIGHT", the dock's window (76 px tall, centred on its upright output) in the
# layout; its width is that of its frame (3 px), its padding (8 px) and its 48 px buttons (eww.scss)
WIDTH=$((2 * (3 + 8) + 48 * (2 + ${#apps[@]})))
dock_place() {
    swaymsg -t get_outputs -r | jq -r --argjson w "$WIDTH" '
        (map(.rect.x + .rect.width) | max) as $lw | (map(.rect.y + .rect.height) | max) as $lh
        | [.[] | .rect as $r | .layer_shell_surfaces[]? | select(.namespace == "ink-dock" and .extent.width == $w)
           | "\($r.x + .extent.x) \($r.y + .extent.y) \(.extent.width) \($lw) \($lh)"][0] // empty'
}
placed() { [[ -n $(dock_place) ]]; }
until_ "$W" placed || cannot "no dock $WIDTH px wide is shown: $(swaymsg -t get_outputs -r | jq -c '[.[] | {name, rect, layer_shell_surfaces}]')"
read -r dx dy dw lw lh <<<"$(dock_place)"
echo "the dock: ${dw} px wide at $dx,$dy; the limit of its buttons: $(grep -A3 'defwidget dock-item' "$CFG/eww.yuck" | grep -o ':timeout "[^"]*"')"

# click X Y LAYOUT_WIDTH LAYOUT_HEIGHT: one left click there, by a virtual pointer (zwlr_virtual_pointer_v1), in the few
# messages of the Wayland protocol it takes; the pointer exists for as long as the program runs
cat >"$dir/click.py" <<'EOF'
import os, socket, struct, sys, time

x, y, w, h = map(int, sys.argv[1:])
s = socket.socket(socket.AF_UNIX)
s.settimeout(10)
s.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))


def send(obj, op, body=b""):
    s.sendall(struct.pack("=II", obj, (8 + len(body)) << 16 | op) + body)


def text(t):
    b = t.encode() + b"\0"
    return struct.pack("=I", len(b)) + b + b"\0" * (-len(b) % 4)


def exactly(n):
    b = b""
    while len(b) < n:
        part = s.recv(n - len(b))
        if not part:
            sys.exit("click: the window manager closed the connection")
        b += part
    return b


def until_done(callback):
    """Read events until that sync callback is done; the globals seen on the way."""
    found = {}
    while True:
        obj, word = struct.unpack("=II", exactly(8))
        body = exactly((word >> 16) - 8)
        if obj == 1 and word & 0xffff == 0:
            sys.exit(f"click: the window manager refused a request: {body!r}")
        if obj == callback:
            return found
        if obj == 2 and word & 0xffff == 0:
            name, n = struct.unpack("=II", body[:8])
            found[body[8:8 + n - 1].decode()] = name


send(1, 1, struct.pack("=I", 2))            # get_registry -> 2
send(1, 0, struct.pack("=I", 3))            # sync -> 3
names = until_done(3)
manager = "zwlr_virtual_pointer_manager_v1"
if manager not in names:
    sys.exit("click: the window manager has no virtual pointer")
send(2, 0, struct.pack("=I", names[manager]) + text(manager) + struct.pack("=II", 1, 4))
send(4, 0, struct.pack("=II", 0, 5))        # create_virtual_pointer (any seat) -> 5


def now():
    return int(time.monotonic() * 1000) & 0xffffffff


# the widget program takes the pointer when the first one appears: the moves are spread over a second for it
for step in range(10):
    send(5, 1, struct.pack("=IIIII", now(), x + step % 2, y, w, h))
    send(5, 4)
    time.sleep(0.1)
for state in (1, 0):
    send(5, 2, struct.pack("=III", now(), 0x110, state))    # BTN_LEFT pressed, then released
    send(5, 4)
    time.sleep(0.1)
send(1, 0, struct.pack("=I", 6))
until_done(6)
EOF

fails=0
result() {
    local item=$1; shift
    if (($#)); then fails=$((fails + 1)); printf 'FAIL item %s: %s\n' "$item" "$(IFS=';'; echo "$*")"
    else printf 'ok   item %s\n' "$item"; fi
}
# runs PID: the process runs (a process that ended and was not collected yet does not)
runs() { local st; st=$(sed 's/^.*) //' "/proc/$1/stat" 2>/dev/null) && [[ -n $st && ${st%% *} != [ZX] ]]; }
started() { [[ -s $dir/pid/$1 ]]; }

# ── item 1: each application clicked, watched past the limit of its command ──
why=()
declare -A pid seen
for i in "${!apps[@]}"; do
    a=${apps[$i]}
    # the buttons from the left: the launcher, the dashboard, then the applications of the list
    python3 -I "$dir/click.py" $((dx + 3 + 8 + 48 * (2 + i) + 24)) $((dy + 38)) "$lw" "$lh" || why+=("the click on the $a failed")
    if until_ "$W" started "$a"; then
        pid[$a]=$(head -n1 "$dir/pid/$a")
        pids+=("${pid[$a]}")
        seen[$a]=$SECONDS
        runs "${pid[$a]}" || why+=("the $a ended at once")
    else
        why+=("a click on the $a started nothing")
    fi
done
declare -A ended
all_past() {
    local a past=0
    for a in "${!pid[@]}"; do
        [[ -n ${ended[$a]:-} ]] || runs "${pid[$a]}" || ended[$a]=$((SECONDS - seen[$a]))
        ((SECONDS - seen[$a] > AFTER)) || past=1
    done
    return "$past"
}
until_ $((AFTER + 5)) all_past || why+=("the applications were not watched for $AFTER s")
for a in "${!pid[@]}"; do
    [[ -z ${ended[$a]:-} ]] || why+=("the $a no longer ran ${ended[$a]} s after its start")
    [[ $(wc -l <"$dir/pid/$a") == 1 ]] || why+=("one click started the $a $(wc -l <"$dir/pid/$a") times")
done
result "1 (each application clicked in the dock still runs $AFTER s after its start)" "${why[@]}"

# ── item 2: the recovery stops the widget program ──
why=()
alive=()
for a in "${!pid[@]}"; do if runs "${pid[$a]}"; then alive+=("$a"); fi; done
((${#alive[@]} == ${#apps[@]})) || why+=("only ${#alive[@]} of the ${#apps[@]} applications ran before the recovery")
old=$(daemons)
"$CFG/scripts/panic" >/dev/null 2>&1 || why+=("the recovery failed")
back() { [[ $(daemons) =~ ^pid=[0-9]+\ $ && $(daemons) != "$old" ]] && [[ -n $(swaymsg -t get_outputs -r | jq '.[].layer_shell_surfaces[]? | select(.namespace == "ink-dock") | 1') ]]; }
until_ "$W" back || why+=("the recovery did not show the dock again by a new widget program (before [$old], after [$(daemons)])")
for a in "${alive[@]}"; do runs "${pid[$a]}" || why+=("the recovery stopped the $a"); done
result "2 (each of them still runs after the recovery restarted the widget program)" "${why[@]}"

if ((fails)); then echo "$fails of 2 items failed"; exit 1; fi
echo "both items passed"
